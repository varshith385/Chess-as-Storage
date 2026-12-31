"""Tests for optional Reed-Solomon recovery games (CHP4)."""

from __future__ import annotations

import base64
import io
import os
import random
import time

import chess
import chess.pgn
import pytest
from fastapi.testclient import TestClient

from app.main import app
from chess_storage.codec import IncompletePGNError, read_game_silent
from chess_storage.envelope import wrap_payload_with_info
from chess_storage.packets import decode_packet_pgn, encode_to_packet_pgn
from chess_storage.recovery import (
    DEFAULT_RS_TARGET_CHUNK_BYTES,
    MAX_SHARDS_PER_BLOCK,
    RS_PACKET_MAGIC,
    parse_rs_packet,
    split_into_rs_blocks,
)

client = TestClient(app)


def _tamper_one_legal_move(game_pgn: str) -> str:
    """Replace one move with a DIFFERENT legal move so syntax stays valid but CRC fails."""
    game = read_game_silent(io.StringIO(game_pgn))
    assert game is not None
    moves = list(game.mainline_moves())
    assert len(moves) >= 2

    board = game.board()
    new_game = chess.pgn.Game()
    node = new_game
    replaced = False
    for idx, move in enumerate(moves):
        if not replaced and idx == min(2, len(moves) - 1):
            legal = sorted(board.legal_moves, key=lambda m: m.uci())
            alt = next((m for m in legal if m != move), None)
            if alt is not None:
                board.push(alt)
                node = node.add_variation(alt)
                replaced = True
                continue
        if not replaced and move in board.legal_moves:
            board.push(move)
            node = node.add_variation(move)
        else:
            # After changing a move earlier, keep remaining moves legal from new position.
            legal = sorted(board.legal_moves, key=lambda m: m.uci())
            if not legal:
                break
            pick = legal[0]
            board.push(pick)
            node = node.add_variation(pick)
    assert replaced
    return str(new_game)


def _wait_for_job(job_id: str, timeout_s: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        res = client.get(f"/api/jobs/{job_id}")
        assert res.status_code == 200
        data = res.json()
        if data["status"] in ("done", "error", "cancelled"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} timed out.")


def test_recovery_default_is_off_and_invalid_levels_rejected() -> None:
    enc = client.post("/api/encode", data={"mode": "text", "text": "no recovery by default"})
    assert enc.status_code == 200
    assert enc.json()["recovery_per_block"] == 0

    for bad in ("-1", "3", "4", "10", "abc"):
        res = client.post(
            "/api/encode",
            data={"mode": "text", "text": "hello", "recovery_per_block": bad},
        )
        assert res.status_code == 400
        detail = res.json()["detail"]
        assert "0, 1, 2" in detail and "5" in detail

        job_res = client.post(
            "/api/jobs/encode",
            data={"mode": "text", "text": "hello", "recovery_per_block": bad},
        )
        assert job_res.status_code == 400


@pytest.mark.parametrize("recovery_level", [1, 2, 5])
def test_recovery_survives_missing_games_including_game_one_and_shuffled(
    recovery_level: int,
) -> None:
    payload = os.urandom(950)  # ~9 data games + recovery_level recovery games
    enc = client.post(
        "/api/encode",
        data={"mode": "file", "recovery_per_block": str(recovery_level)},
        files={"file": ("secret.bin", payload, "application/octet-stream")},
    )
    assert enc.status_code == 200
    games = enc.json()["games"]
    assert enc.json()["recovery_per_block"] == recovery_level
    assert len(games) >= recovery_level + 2

    # 1. Remove Game 1 (and up to recovery_level - 1 other data games).
    drop_indices = {0}
    if recovery_level >= 2:
        drop_indices.add(2)
    if recovery_level == 5:
        drop_indices.update({1, 3, 4})

    remaining = [g for idx, g in enumerate(games) if idx not in drop_indices]
    rng = random.Random(42 + recovery_level)
    rng.shuffle(remaining)

    dec = client.post("/api/decode", data={"pgn_text": "\n\n".join(remaining)})
    assert dec.status_code == 200
    j = dec.json()
    assert base64.b64decode(j["data_base64"]) == payload
    assert j["filename"] == "secret.bin"
    assert j["checksum_verified"] is True
    assert j["recovery_per_block"] == recovery_level
    assert j["recovered_games"] == recovery_level
    assert j["missing_games"] == recovery_level
    assert j["damaged_games"] == 0
    assert j["reordered"] is True

    # 2. Remove the LAST data game (tests unpadded block_data_len recovery) + recovery games.
    data_count = j["data_game_count"]
    drop_tail = {data_count - 1}
    remaining_tail = [g for idx, g in enumerate(games) if idx not in drop_tail]
    dec_tail = client.post("/api/decode", data={"pgn_text": "\n\n".join(remaining_tail)})
    assert dec_tail.status_code == 200
    assert base64.b64decode(dec_tail.json()["data_base64"]) == payload
    assert dec_tail.json()["recovered_games"] == 1

    # 3. Remove one recovery-only game: all data games remain intact.
    drop_rec_only = games[:-1]
    dec_rec_only = client.post("/api/decode", data={"pgn_text": "\n\n".join(drop_rec_only)})
    assert dec_rec_only.status_code == 200
    assert base64.b64decode(dec_rec_only.json()["data_base64"]) == payload
    assert dec_rec_only.json()["recovered_games"] == 0
    assert dec_rec_only.json()["missing_games"] == 1


def test_recovery_detects_damaged_games_as_missing() -> None:
    # Incompressible payload so it spans 4+ data games + 2 recovery games.
    payload = os.urandom(550)
    enc = client.post(
        "/api/encode",
        data={"mode": "file", "recovery_per_block": "2"},
        files={"file": ("notes.txt", payload, "text/plain")},
    )
    assert enc.status_code == 200
    games = enc.json()["games"]
    assert len(games) >= 5

    # Case A: one legal-move-tampered game (CRC fails) + one missing game = 2 total -> recovers!
    mod_a = list(games)
    mod_a[0] = _tamper_one_legal_move(mod_a[0])
    del mod_a[2]
    dec_a = client.post("/api/decode", data={"pgn_text": "\n\n".join(mod_a)})
    assert dec_a.status_code == 200
    ja = dec_a.json()
    assert base64.b64decode(ja["data_base64"]) == payload
    assert ja["damaged_games"] == 1
    assert ja["missing_games"] == 2
    assert ja["recovered_games"] == 2

    # Case B: syntax error (Zz99) in Game 1 + illegal move (Ke8) in Game 2 -> recovers!
    mod_b = list(games)
    mod_b[0] = '[Event "Broken"]\n\n1. e4 Zz99 *'
    mod_b[1] = '[Event "Illegal"]\n\n1. e4 e5 2. Ke8 *'
    dec_b = client.post("/api/decode", data={"pgn_text": "\n\n".join(mod_b)})
    assert dec_b.status_code == 200
    jb = dec_b.json()
    assert base64.b64decode(jb["data_base64"]) == payload
    assert jb["damaged_games"] == 2
    assert jb["recovered_games"] == 2


def test_too_many_missing_games_reports_exact_shortfall() -> None:
    payload = os.urandom(900)
    enc = client.post(
        "/api/encode",
        data={"mode": "file", "recovery_per_block": "2"},
        files={"file": ("short.bin", payload, "application/octet-stream")},
    )
    assert enc.status_code == 200
    games = enc.json()["games"]

    # Remove 4 games when recovery only covers 2 -> needs 2 more games!
    trimmed = games[4:]
    dec = client.post("/api/decode", data={"pgn_text": "\n\n".join(trimmed)})
    assert dec.status_code == 400
    detail = dec.json()["detail"].lower()
    assert "2 more game(s) needed" in detail
    assert "block 1" in detail

    # 2 missing + 1 damaged = 3 lost when recovery covers 2 -> needs 1 more game!
    mixed = list(games[2:])
    mixed[0] = _tamper_one_legal_move(mixed[0])
    dec_mix = client.post("/api/decode", data={"pgn_text": "\n\n".join(mixed)})
    assert dec_mix.status_code == 400
    detail_mix = dec_mix.json()["detail"].lower()
    assert "1 more game(s) needed" in detail_mix
    assert "1 damaged game(s)" in detail_mix


def test_encrypted_recovery_works_without_game_one_and_rejects_wrong_password() -> None:
    payload = b"top secret chess archive " * 30
    enc = client.post(
        "/api/encode",
        data={
            "mode": "file",
            "password": "my-secret-passphrase",
            "password_confirm": "my-secret-passphrase",
            "recovery_per_block": "2",
        },
        files={"file": ("vault.txt", payload, "text/plain")},
    )
    assert enc.status_code == 200
    games = enc.json()["games"]
    assert len(games) >= 5

    # Drop Game 1 (which carries the CHS3 header!) and shuffle the rest.
    without_g1 = games[1:]
    random.Random(99).shuffle(without_g1)
    pgn_missing_g1 = "\n\n".join(without_g1)

    # Missing password still fails with password_required.
    no_pw = client.post("/api/decode", data={"pgn_text": pgn_missing_g1})
    assert no_pw.status_code == 400
    assert no_pw.json()["error_code"] == "password_required"

    # Wrong password stops cleanly and never returns data/download.
    bad_pw = client.post(
        "/api/decode",
        data={"pgn_text": pgn_missing_g1, "password": "wrong-passphrase-123"},
    )
    assert bad_pw.status_code == 400
    assert bad_pw.json()["error_code"] == "wrong_password"
    assert "data_base64" not in bad_pw.json()

    # Correct password recovers Game 1, decrypts, verifies SHA-256, and restores exact file.
    ok = client.post(
        "/api/decode",
        data={"pgn_text": pgn_missing_g1, "password": "my-secret-passphrase"},
    )
    assert ok.status_code == 200
    j = ok.json()
    assert j["encrypted"] is True
    assert j["checksum_verified"] is True
    assert j["filename"] == "vault.txt"
    assert j["recovered_games"] == 1
    assert j["reordered"] is True
    assert base64.b64decode(j["data_base64"]) == payload


def test_multi_block_splitting_and_independent_block_recovery() -> None:
    # 40 KB random binary forces 2 blocks (each block well under GF(2^8) 255-shard cap).
    payload = os.urandom(40 * 1024)
    blocks_plan = split_into_rs_blocks(payload, recovery_per_block=2)
    assert len(blocks_plan) == 2
    for _idx, _bytes, k, m in blocks_plan:
        assert k + m <= MAX_SHARDS_PER_BLOCK

    wrapped = wrap_payload_with_info(
        kind="file",
        filename="multi.bin",
        content_type="application/octet-stream",
        data=payload,
    )
    pgn, games, _fid = encode_to_packet_pgn(wrapped.bytes_data, recovery_per_block=2)
    assert RS_PACKET_MAGIC.decode("ascii") not in pgn  # binary magic stays inside moves
    assert len(games) == sum(k + m for _, _, k, m in blocks_plan)

    # Drop 2 games from Block 1 (including Game 1!) AND 2 games from Block 2 simultaneously!
    b1_total = blocks_plan[0][2] + blocks_plan[0][3]
    drop = {0, 3, b1_total + 1, b1_total + 5}
    remaining = [g for idx, g in enumerate(games) if idx not in drop]
    random.Random(7).shuffle(remaining)

    raw_out, info = decode_packet_pgn("\n\n".join(remaining))
    assert raw_out == wrapped.bytes_data
    assert info is not None
    assert info.total_blocks == 2
    assert info.recovered_games == 4
    assert info.missing_games == 4
    assert info.reordered is True

    # Dropping ALL games of Block 2 must clearly report Block 2 is completely missing.
    only_block_1 = games[:b1_total]
    with pytest.raises(IncompletePGNError, match="block\\(s\\) 2 are completely missing"):
        decode_packet_pgn("\n\n".join(only_block_1))


def test_foreign_chp4_games_rejected() -> None:
    enc_a = client.post(
        "/api/encode", data={"mode": "text", "text": "file alpha " * 20, "recovery_per_block": "1"}
    )
    enc_b = client.post(
        "/api/encode", data={"mode": "text", "text": "file bravo " * 20, "recovery_per_block": "1"}
    )
    mixed = enc_a.json()["games"][:2] + enc_b.json()["games"][:2]
    dec = client.post("/api/decode", data={"pgn_text": "\n\n".join(mixed)})
    assert dec.status_code == 400
    assert "different files" in dec.json()["detail"].lower()


def test_recovery_job_api_and_ui_elements() -> None:
    cfg = client.get("/api/config").json()
    assert cfg["recovery_levels"] == [0, 1, 2, 5]

    html = client.get("/").text
    assert 'id="encode-recovery"' in html
    assert 'id="encode-recovery-note"' in html
    assert 'id="decode-recovery-note"' in html
    assert 'Survive 1 missing game per block' in html
    assert 'Survive 2 missing games per block' in html
    assert 'Survive 5 missing games per block' in html

    start = client.post(
        "/api/jobs/encode",
        data={"mode": "text", "text": "hello recovery world!", "recovery_per_block": "2"},
    )
    assert start.status_code == 202
    job = _wait_for_job(start.json()["job_id"])
    assert job["status"] == "done"
    res = job["result"]
    assert res["recovery_per_block"] == 2
    assert res["recovery_game_count"] == 2
    assert res["game_labels"].count("recovery") == 2
    assert res["game_labels"].count("data") == res["data_game_count"]

    # Decode job with Game 1 removed!
    remaining = "\n\n".join(res["games"][1:])
    dec_start = client.post("/api/jobs/decode", data={"pgn_text": remaining})
    assert dec_start.status_code == 202
    dec_job = _wait_for_job(dec_start.json()["job_id"])
    assert dec_job["status"] == "done"
    dec_res = dec_job["result"]
    assert dec_res["text_preview"] == "hello recovery world!"
    assert dec_res["recovered_games"] == 1
    assert dec_res["missing_games"] == 1
    assert dec_res["recovery_per_block"] == 2
