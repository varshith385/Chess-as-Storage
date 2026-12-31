"""Tests for the 'How it works' real-codec step-by-step visualizer."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from chess_storage.codec import decode_pgn, encode_bytes

client = TestClient(app)


@pytest.mark.parametrize("sample", ["Hi", " ", "♟!", "12345678"])
def test_how_it_works_matches_real_codec(sample: str) -> None:
    res = client.post("/api/how-it-works", data={"text": sample})
    assert res.status_code == 200
    data = res.json()

    raw = sample.encode("utf-8")
    assert data["byte_length"] == len(raw)
    assert data["max_bytes"] == 8
    assert data["length_prefix_bytes"] == 4
    assert data["decoded_match"] is True
    assert data["decoded_text"] == sample

    # Verify byte breakdown matches 4-byte BE length prefix + raw UTF-8 bytes.
    framed = len(raw).to_bytes(4, "big") + raw
    assert len(data["bytes"]) == len(framed)
    for b_info, expected_byte in zip(data["bytes"], framed):
        assert b_info["bits"] == f"{expected_byte:08b}"
        assert b_info["hex"] == f"{expected_byte:02X}"

    # Verify canonical PGN and round-trip come from the real codec.
    assert data["pgn"] == encode_bytes(raw)
    assert decode_pgn(data["pgn"]) == raw

    # Verify every encode step matches UCI-sorted legal moves and floor(log2(n)) bits.
    enc_steps = data["encode_steps"]
    dec_steps = data["decode_steps"]
    assert len(enc_steps) == len(dec_steps)
    assert len(enc_steps) > 0

    for enc, dec in zip(enc_steps, dec_steps):
        ucis = [m["uci"] for m in enc["legal_moves"]]
        assert ucis == sorted(ucis)
        assert [m["index"] for m in enc["legal_moves"]] == list(range(len(ucis)))
        assert enc["bits_fit"] == len(ucis).bit_length() - 1
        assert enc["legal_moves"][enc["chosen_index"]]["chosen"] is True
        assert enc["uci"] == dec["uci"]
        assert enc["chosen_index"] == dec["chosen_index"]
        assert enc["bits_fit"] == dec["bits_fit"]

    assert dec_steps[-1]["stopped_after_len"] is True
    assert dec_steps[-1]["expected_length"] == len(raw)


def test_how_it_works_rejects_empty_and_over_8_bytes() -> None:
    cfg = client.get("/api/config").json()
    assert cfg["max_trace_bytes"] == 8

    empty = client.post("/api/how-it-works", data={"text": ""})
    assert empty.status_code == 400
    assert "1 to 8 bytes" in empty.json()["detail"].lower()

    too_long_ascii = client.post("/api/how-it-works", data={"text": "123456789"})
    assert too_long_ascii.status_code == 400
    assert "at most 8 bytes" in too_long_ascii.json()["detail"].lower()

    # 3 emojis = 12 UTF-8 bytes even though len(str) == 3.
    too_long_utf8 = client.post("/api/how-it-works", data={"text": "🎉🎉🎉"})
    assert too_long_utf8.status_code == 400
    assert "12 bytes" in too_long_utf8.json()["detail"].lower()


def test_how_it_works_ui_elements_and_disclaimer() -> None:
    html = client.get("/").text
    for marker in (
        'id="tab-learn"',
        'How it works',
        'id="panel-learn"',
        'id="learn-text"',
        'id="learn-back"',
        'id="learn-play"',
        'id="learn-next"',
        'id="learn-bytes-grid"',
        'id="learn-board"',
        'id="learn-moves-grid"',
        'id="learn-decoded-box"',
        'metadata headers',
        'recovery games',
    ):
        assert marker in html
