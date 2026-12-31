"""API and envelope tests for the Chess as Storage FastAPI app."""

from __future__ import annotations

import base64
import os

import pytest
from fastapi.testclient import TestClient

from app.main import MAX_PGN_BYTES, MAX_UPLOAD_BYTES, app
from chess_storage import encode_bytes
from chess_storage.envelope import sanitize_filename

client = TestClient(app)


def test_index_and_config() -> None:
    res = client.get("/")
    assert res.status_code == 200
    assert "Chess as Storage" in res.text

    cfg = client.get("/api/config")
    assert cfg.status_code == 200
    data = cfg.json()
    assert data["max_upload_bytes"] == MAX_UPLOAD_BYTES
    assert data["max_pgn_bytes"] == MAX_PGN_BYTES


def test_encode_and_decode_text_round_trip() -> None:
    message = "నమస్కారం! hello world ♟️🎉"
    enc = client.post("/api/encode", data={"mode": "text", "text": message})
    assert enc.status_code == 200
    enc_json = enc.json()
    assert enc_json["kind"] == "text"
    assert enc_json["pgn_filename"] == "message.pgn"
    stats = enc_json["stats"]
    assert stats["original_size"] == len(message.encode("utf-8"))
    assert stats["pgn_size"] == len(enc_json["pgn"].encode("utf-8"))
    assert stats["expansion_ratio"] > 0
    assert stats["move_count"] > 0
    assert stats["full_moves"] >= 1
    assert stats["game_count"] >= 1

    dec = client.post("/api/decode", data={"pgn_text": enc_json["pgn"]})
    assert dec.status_code == 200
    dec_json = dec.json()
    assert dec_json["has_envelope"] is True
    assert dec_json["kind"] == "text"
    assert dec_json["filename"] == "message.txt"
    assert dec_json["content_type"] == "text/plain; charset=utf-8"
    assert dec_json["is_text"] is True
    assert dec_json["text_preview"] == message
    assert base64.b64decode(dec_json["data_base64"]) == message.encode("utf-8")


def test_encode_rejects_empty_and_preserves_spaces_and_legacy_empty_decodes() -> None:
    from chess_storage.envelope import wrap_payload_with_info

    for bad_text in ("", "   ", "\n\t  "):
        enc = client.post("/api/encode", data={"mode": "text", "text": bad_text})
        assert enc.status_code == 400
        assert "add a message or file first" in enc.json()["detail"].lower()

        job_enc = client.post(
            "/api/jobs/encode", data={"mode": "text", "text": bad_text}
        )
        assert job_enc.status_code == 400
        assert "add a message or file first" in job_enc.json()["detail"].lower()

    empty_file_enc = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert empty_file_enc.status_code == 400
    assert "empty" in empty_file_enc.json()["detail"].lower()

    empty_file_job = client.post(
        "/api/jobs/encode",
        data={"mode": "file"},
        files={"file": ("empty.txt", b"", "text/plain")},
    )
    assert empty_file_job.status_code == 400
    assert "empty" in empty_file_job.json()["detail"].lower()

    # Exact leading/trailing spaces and newlines must be preserved for valid messages.
    spaced = "  keep my spaces!\n  "
    enc_spaced = client.post("/api/encode", data={"mode": "text", "text": spaced})
    assert enc_spaced.status_code == 200
    dec_spaced = client.post("/api/decode", data={"pgn_text": enc_spaced.json()["pgn"]})
    assert dec_spaced.status_code == 200
    assert dec_spaced.json()["text_preview"] == spaced

    # Previously encoded empty PGNs must still decode cleanly.
    wrapped = wrap_payload_with_info(
        kind="text",
        filename="message.txt",
        content_type="text/plain; charset=utf-8",
        data=b"",
    )
    legacy_empty_pgn = encode_bytes(wrapped.bytes_data)
    dec_legacy = client.post("/api/decode", data={"pgn_text": legacy_empty_pgn})
    assert dec_legacy.status_code == 200
    dec_json = dec_legacy.json()
    assert dec_json["text_preview"] == ""
    assert dec_json["stats"]["original_size"] == 0
    assert dec_json["stats"]["expansion_ratio"] is None


def test_input_ux_and_clipboard_elements_present() -> None:
    html = client.get("/").text
    assert 'placeholder="Write your message here…"' in html
    assert "Supports any language and emoji" in html
    assert 'id="encode-text-hint"' in html
    assert html.index("Supports any language and emoji") > html.index('id="encode-text-hint"')
    assert 'id="encode-paste-clipboard"' in html
    assert 'id="encode-file-preview"' in html
    assert 'id="encode-empty-hint"' in html
    assert 'Add a message or file first' in html
    assert 'id="encode-submit" class="btn btn-primary" type="submit" disabled' in html


def test_file_metadata_survives_rewritten_pgn_headers() -> None:
    payload = b"\x89PNG\r\n\x1a\n" + os.urandom(300)
    original_name = "secret-diagram.png"
    original_type = "image/png"

    enc = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": (original_name, payload, original_type)},
    )
    assert enc.status_code == 200
    pgn = enc.json()["pgn"]
    assert enc.json()["pgn_filename"] == "secret-diagram.pgn"

    # Confirm filename and MIME type are NOT leaked into the PGN text/headers.
    assert original_name not in pgn
    assert original_type not in pgn

    # Replace every header line with completely different headers (as chess sites do).
    rewritten_games = []
    for block in pgn.strip().split("\n\n[Event"):
        if not block.startswith("[Event"):
            block = "[Event" + block
        _, movetext = block.split("\n\n", 1)
        rewritten_games.append(
            '[Event "Rewritten Elsewhere"]\n'
            '[White "Player One"]\n'
            '[Black "Player Two"]\n'
            '[Result "*"]\n\n'
            f"{movetext} {{added comment}}"
        )
    rewritten_pgn = "\n\n".join(rewritten_games)

    dec = client.post(
        "/api/decode",
        files={"pgn_file": ("renamed.pgn", rewritten_pgn.encode("utf-8"), "text/plain")},
    )
    assert dec.status_code == 200
    dec_json = dec.json()
    assert dec_json["has_envelope"] is True
    assert dec_json["kind"] == "file"
    assert dec_json["filename"] == original_name
    assert dec_json["content_type"] == original_type
    assert dec_json["is_image"] is True
    assert dec_json["image_media_type"] == "image/png"
    assert dec_json["is_text"] is False
    assert dec_json["text_preview"] is None
    assert base64.b64decode(dec_json["data_base64"]) == payload


def test_decode_raw_step1_pgn_without_envelope() -> None:
    pgn = encode_bytes(b"hello world!")
    dec = client.post("/api/decode", data={"pgn_text": pgn})
    assert dec.status_code == 200
    dec_json = dec.json()
    assert dec_json["has_envelope"] is False
    assert dec_json["is_text"] is True
    assert dec_json["text_preview"] == "hello world!"
    assert dec_json["filename"] == "decoded.txt"


def test_filename_sanitization() -> None:
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename(r"C:\secret\folder\report.pdf") == "report.pdf"
    assert sanitize_filename('bad:"name"?.txt') == "bad_name_.txt"
    assert sanitize_filename("   ", default="fallback.bin") == "fallback.bin"


def test_upload_and_pgn_limits() -> None:
    too_big = b"x" * (MAX_UPLOAD_BYTES + 1)
    res_file = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": ("big.bin", too_big, "application/octet-stream")},
    )
    assert res_file.status_code == 413
    assert "Traceback" not in res_file.text
    assert "limit" in res_file.json()["detail"].lower()

    res_text = client.post(
        "/api/encode",
        data={"mode": "text", "text": "a" * (MAX_UPLOAD_BYTES + 1)},
    )
    assert res_text.status_code == 413
    assert "Traceback" not in res_text.text

    res_pgn = client.post(
        "/api/decode",
        data={"pgn_text": " " * (MAX_PGN_BYTES + 1)},
    )
    assert res_pgn.status_code == 413
    assert "Traceback" not in res_pgn.text

    res_pgn_file = client.post(
        "/api/decode",
        files={"pgn_file": ("huge.pgn", b"a" * (MAX_PGN_BYTES + 1), "text/plain")},
    )
    assert res_pgn_file.status_code == 413
    assert "Traceback" not in res_pgn_file.text


def test_readable_error_responses() -> None:
    missing_file = client.post("/api/encode", data={"mode": "file"})
    assert missing_file.status_code == 400
    assert "choose a file" in missing_file.json()["detail"].lower()

    bad_mode = client.post("/api/encode", data={"mode": "invalid"})
    assert bad_mode.status_code == 400

    empty_pgn = client.post("/api/decode", data={"pgn_text": "   "})
    assert empty_pgn.status_code == 400
    assert "paste pgn" in empty_pgn.json()["detail"].lower()

    corrupt_pgn = client.post("/api/decode", data={"pgn_text": "1. e4 Zz99 *"})
    assert corrupt_pgn.status_code == 400
    assert "unexpected token" in corrupt_pgn.json()["detail"].lower()
    assert "Traceback" not in corrupt_pgn.text

    illegal_pgn = client.post("/api/decode", data={"pgn_text": "1. e4 e5 2. Ke8 *"})
    assert illegal_pgn.status_code == 400
    assert "damaged pgn" in illegal_pgn.json()["detail"].lower()
    assert "Traceback" not in illegal_pgn.text

    bad_utf8 = client.post(
        "/api/decode",
        files={"pgn_file": ("bad.pgn", b"\xff\xfe\x00\x80", "text/plain")},
    )
    assert bad_utf8.status_code == 400
    assert "utf-8" in bad_utf8.json()["detail"].lower()


@pytest.mark.parametrize(
    "filename,content_type,payload,expected_type",
    [
        ("pic.png", "image/png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 16, "image/png"),
        ("pic.jpg", "image/jpeg", b"\xff\xd8\xff\xe0" + b"\x00" * 16, "image/jpeg"),
        ("pic.gif", "image/gif", b"GIF89a\x01\x00\x01\x00\x00\x00\x00;", "image/gif"),
        ("pic.webp", "image/webp", b"RIFF\x10\x00\x00\x00WEBPVP8 ", "image/webp"),
    ],
)
def test_decode_detects_previewable_images(
    filename: str, content_type: str, payload: bytes, expected_type: str
) -> None:
    enc = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": (filename, payload, content_type)},
    )
    assert enc.status_code == 200
    dec = client.post("/api/decode", data={"pgn_text": enc.json()["pgn"]})
    assert dec.status_code == 200
    data = dec.json()
    assert data["is_image"] is True
    assert data["image_media_type"] == expected_type
    assert data["is_text"] is False
    assert base64.b64decode(data["data_base64"]) == payload


def test_decode_does_not_preview_svg_or_text_as_image() -> None:
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'
    enc_svg = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": ("icon.svg", svg, "image/svg+xml")},
    )
    dec_svg = client.post("/api/decode", data={"pgn_text": enc_svg.json()["pgn"]})
    assert dec_svg.status_code == 200
    assert dec_svg.json()["is_image"] is False
    assert dec_svg.json()["image_media_type"] is None
    assert dec_svg.json()["is_text"] is True

    # A fake PNG (plain text renamed to .png) should not be flagged as a previewable image.
    enc_fake = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": ("not-a-pic.png", b"actually just text", "image/png")},
    )
    dec_fake = client.post("/api/decode", data={"pgn_text": enc_fake.json()["pgn"]})
    assert dec_fake.status_code == 200
    assert dec_fake.json()["is_image"] is False
    assert dec_fake.json()["image_media_type"] is None


def test_multi_game_list_and_rejoin_round_trip() -> None:
    payload = os.urandom(900)
    enc = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": ("bundle.bin", payload, "application/octet-stream")},
    )
    assert enc.status_code == 200
    enc_json = enc.json()
    games = enc_json["games"]
    assert isinstance(games, list)
    assert len(games) >= 3
    assert len(games) == enc_json["stats"]["game_count"]

    # Simulate copying games 1..N from Chess.com and pasting back in order.
    for separator in ("\n\n", "\n"):
        rejoined = separator.join(games)
        dec = client.post("/api/decode", data={"pgn_text": rejoined})
        assert dec.status_code == 200
        dec_json = dec.json()
        assert dec_json["filename"] == "bundle.bin"
        assert dec_json["content_type"] == "application/octet-stream"
        assert base64.b64decode(dec_json["data_base64"]) == payload


def test_ui_contains_image_preview_above_download_and_chesscom_button() -> None:
    html = client.get("/").text
    preview_pos = html.index('id="decode-image-preview"')
    download_pos = html.index('id="download-decoded"')
    assert preview_pos < download_pos
    assert 'id="save-chesscom"' in html
    assert 'id="encode-games-list"' in html


def test_compression_used_only_when_smaller() -> None:
    repetitive = "chess " * 200
    enc_comp = client.post("/api/encode", data={"mode": "text", "text": repetitive})
    assert enc_comp.status_code == 200
    j_comp = enc_comp.json()
    assert j_comp["compressed"] is True
    assert j_comp["stored_size"] < j_comp["stats"]["original_size"]

    dec_comp = client.post("/api/decode", data={"pgn_text": j_comp["pgn"]})
    assert dec_comp.status_code == 200
    assert dec_comp.json()["compressed"] is True
    assert dec_comp.json()["text_preview"] == repetitive

    # Random binary is incompressible, so compression must be skipped.
    random_bytes = os.urandom(256)
    enc_raw = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": ("rand.bin", random_bytes, "application/octet-stream")},
    )
    assert enc_raw.status_code == 200
    j_raw = enc_raw.json()
    assert j_raw["compressed"] is False
    assert j_raw["stored_size"] == len(random_bytes)

    dec_raw = client.post("/api/decode", data={"pgn_text": j_raw["pgn"]})
    assert dec_raw.status_code == 200
    assert dec_raw.json()["compressed"] is False
    assert base64.b64decode(dec_raw.json()["data_base64"]) == random_bytes


def test_legacy_chs1_envelope_still_decodes() -> None:
    import json

    meta = json.dumps(
        {
            "kind": "text",
            "filename": "old.txt",
            "content_type": "text/plain; charset=utf-8",
        }
    ).encode("utf-8")
    payload = b"legacy v1 message!"
    legacy_bytes = b"CHS1" + len(meta).to_bytes(4, "big") + meta + payload
    pgn = encode_bytes(legacy_bytes)

    dec = client.post("/api/decode", data={"pgn_text": pgn})
    assert dec.status_code == 200
    j = dec.json()
    assert j["has_envelope"] is True
    assert j["envelope_version"] == 1
    assert j["compressed"] is False
    assert j["filename"] == "old.txt"
    assert j["text_preview"] == "legacy v1 message!"


def test_corrupted_compressed_payload_raises_error() -> None:
    import json

    meta = json.dumps(
        {
            "kind": "file",
            "filename": "bad.bin",
            "content_type": "application/octet-stream",
            "compressed": True,
        }
    ).encode("utf-8")
    bad_bytes = b"CHS2" + len(meta).to_bytes(4, "big") + meta + b"not-valid-zlib"
    pgn = encode_bytes(bad_bytes)

    dec = client.post("/api/decode", data={"pgn_text": pgn})
    assert dec.status_code == 400
    assert "corrupted" in dec.json()["detail"].lower()


def test_encryption_round_trip_hides_metadata_and_checks_password() -> None:
    from chess_storage.packets import decode_packet_pgn

    secret_name = "top-secret-notes.txt"
    secret_body = ("very secret " * 60).encode("utf-8")
    password = " correct horse battery staple "  # spaces preserved

    enc = client.post(
        "/api/encode",
        data={"mode": "file", "password": password},
        files={"file": (secret_name, secret_body, "text/plain")},
    )
    assert enc.status_code == 200
    j_enc = enc.json()
    assert j_enc["encrypted"] is True
    assert j_enc["compressed"] is True

    # Decoded raw bytes must NOT reveal the filename or plaintext before decryption.
    raw_decoded, _ = decode_packet_pgn(j_enc["pgn"], password=password)
    assert secret_name.encode("utf-8") not in raw_decoded
    assert b"very secret" not in raw_decoded

    # Missing password
    no_pw = client.post("/api/decode", data={"pgn_text": j_enc["pgn"]})
    assert no_pw.status_code == 400
    assert no_pw.json()["error_code"] == "password_required"

    # Wrong password (including trimmed password, proving spaces are respected)
    wrong_pw = client.post(
        "/api/decode",
        data={"pgn_text": j_enc["pgn"], "password": password.strip()},
    )
    assert wrong_pw.status_code == 400
    assert wrong_pw.json()["error_code"] == "wrong_password"

    # Right password recovers exact bytes, metadata, and compression flag.
    ok = client.post(
        "/api/decode",
        data={"pgn_text": j_enc["pgn"], "password": password},
    )
    assert ok.status_code == 200
    j_ok = ok.json()
    assert j_ok["encrypted"] is True
    assert j_ok["compressed"] is True
    assert j_ok["filename"] == secret_name
    assert base64.b64decode(j_ok["data_base64"]) == secret_body


def test_encrypted_envelope_rejects_tampered_ciphertext_or_header() -> None:
    from chess_storage.packets import decode_packet_pgn

    enc = client.post(
        "/api/encode",
        data={"mode": "text", "text": "tamper test", "password": "strongpassword1"},
    )
    raw_bytes, _ = decode_packet_pgn(enc.json()["pgn"], password="strongpassword1")
    raw = bytearray(raw_bytes)
    # Flip the last byte of the AES-GCM ciphertext/tag.
    raw[-1] ^= 0x01
    tampered_pgn = encode_bytes(bytes(raw))

    res = client.post(
        "/api/decode",
        data={"pgn_text": tampered_pgn, "password": "strongpassword1"},
    )
    assert res.status_code == 400
    assert res.json()["error_code"] == "wrong_password"


def test_checksum_verified_and_detects_tampering() -> None:
    import hashlib
    from chess_storage.packets import decode_packet_pgn

    payload = b"Integrity matters!"
    enc = client.post("/api/encode", data={"mode": "text", "text": payload.decode()})
    assert enc.status_code == 200
    expected_sha = hashlib.sha256(payload).hexdigest()
    assert enc.json()["sha256"] == expected_sha

    dec = client.post("/api/decode", data={"pgn_text": enc.json()["pgn"]})
    assert dec.status_code == 200
    assert dec.json()["checksum_verified"] is True
    assert dec.json()["sha256"] == expected_sha

    # Flip one byte inside the decoded CHS2 payload while keeping syntax/lengths valid.
    raw_bytes, _ = decode_packet_pgn(enc.json()["pgn"])
    raw = bytearray(raw_bytes)
    raw[-1] ^= 0x01
    tampered_pgn = encode_bytes(bytes(raw))

    bad = client.post("/api/decode", data={"pgn_text": tampered_pgn})
    assert bad.status_code == 400
    assert "checksum mismatch" in bad.json()["detail"].lower()


def test_multi_game_packets_any_order_missing_and_foreign() -> None:
    payload_a = os.urandom(600)
    enc_a = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": ("alpha.bin", payload_a, "application/octet-stream")},
    )
    assert enc_a.status_code == 200
    games_a = enc_a.json()["games"]
    file_id_a = enc_a.json()["file_id"]
    assert len(games_a) >= 3
    assert len(file_id_a) == 8

    # Scrub Round headers to prove ordering comes strictly from inside the moves.
    scrambled = [
        g.replace(f'[Round "{i}"]', '[Round "99"]', 1)
        for i, g in enumerate(games_a, start=1)
    ]
    scrambled.reverse()

    dec_ok = client.post("/api/decode", data={"pgn_text": "\n\n".join(scrambled)})
    assert dec_ok.status_code == 200
    j_ok = dec_ok.json()
    assert j_ok["file_id"] == file_id_a
    assert j_ok["reordered"] is True
    assert j_ok["checksum_verified"] is True
    assert base64.b64decode(j_ok["data_base64"]) == payload_a

    # Missing game 2 should be reported explicitly by number.
    missing_one = [games_a[0]] + games_a[2:]
    dec_missing = client.post(
        "/api/decode", data={"pgn_text": "\n\n".join(missing_one)}
    )
    assert dec_missing.status_code == 400
    detail_missing = dec_missing.json()["detail"].lower()
    assert "missing game" in detail_missing
    assert "2" in detail_missing
    assert file_id_a in detail_missing

    # Duplicate identical game should still succeed cleanly.
    with_dup = [games_a[0], games_a[0]] + games_a[1:]
    dec_dup = client.post("/api/decode", data={"pgn_text": "\n\n".join(with_dup)})
    assert dec_dup.status_code == 200
    assert base64.b64decode(dec_dup.json()["data_base64"]) == payload_a

    # Mixing in a game from a different file must be rejected clearly.
    enc_b = client.post(
        "/api/encode",
        data={"mode": "text", "text": "different file"},
    )
    file_id_b = enc_b.json()["file_id"]
    mixed = [games_a[0], enc_b.json()["games"][0]] + games_a[1:]
    dec_mixed = client.post("/api/decode", data={"pgn_text": "\n\n".join(mixed)})
    assert dec_mixed.status_code == 400
    detail_mixed = dec_mixed.json()["detail"].lower()
    assert "different files" in detail_mixed
    assert file_id_a in detail_mixed
    assert file_id_b in detail_mixed


def test_legacy_continuous_multi_game_pgn_still_decodes() -> None:
    payload = os.urandom(900)
    legacy_pgn = encode_bytes(payload)
    dec = client.post("/api/decode", data={"pgn_text": legacy_pgn})
    assert dec.status_code == 200
    assert dec.json()["file_id"] is None
    assert base64.b64decode(dec.json()["data_base64"]) == payload


def test_encode_returns_board_viewer_replays() -> None:
    enc = client.post("/api/encode", data={"mode": "text", "text": "hello world!"})
    assert enc.status_code == 200
    j = enc.json()
    assert j["replays_truncated"] is False
    assert len(j["replays"]) == j["stats"]["game_count"]

    first_game = j["replays"][0]
    assert first_game["game_number"] == 1
    assert first_game["initial_fen"] == "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR"
    assert sum(len(g["moves"]) for g in j["replays"]) == j["stats"]["move_count"]
    assert all({"san", "uci", "fen"} == set(m.keys()) for m in first_game["moves"])

    html = client.get("/").text
    assert 'id="board-viewer"' in html
    assert 'id="viewer-board"' in html
    assert 'id="viewer-play"' in html


def test_legacy_chp1_packets_still_decode() -> None:
    import json

    meta = json.dumps(
        {
            "kind": "text",
            "filename": "old-packet.txt",
            "content_type": "text/plain; charset=utf-8",
            "compressed": False,
        }
    ).encode("utf-8")
    payload = b"legacy CHP1 packet round-trip!"
    env = b"CHS2" + len(meta).to_bytes(4, "big") + meta + payload
    fid = b"\xde\xad\xbe\xef"
    mid = len(env) // 2
    p1 = b"CHP1" + fid + (1).to_bytes(2, "big") + (2).to_bytes(2, "big") + env[:mid]
    p2 = b"CHP1" + fid + (2).to_bytes(2, "big") + (2).to_bytes(2, "big") + env[mid:]

    # Feed in reverse order (game 2, then game 1).
    rejoined = encode_bytes(p2).strip() + "\n\n" + encode_bytes(p1).strip()
    dec = client.post("/api/decode", data={"pgn_text": rejoined})
    assert dec.status_code == 200
    j = dec.json()
    assert j["file_id"] == "deadbeef"
    assert j["reordered"] is True
    assert j["text_preview"] == payload.decode("utf-8")


def test_legacy_chp2_packets_still_decode() -> None:
    import json

    meta = json.dumps(
        {
            "kind": "text",
            "filename": "old-v2.txt",
            "content_type": "text/plain; charset=utf-8",
            "compressed": False,
        }
    ).encode("utf-8")
    payload = b"legacy CHP2 packet round-trip!"
    env = b"CHS2" + len(meta).to_bytes(4, "big") + meta + payload
    fid = b"\xca\xfe\xba\xbe"
    mid = len(env) // 2
    p1 = b"CHP2" + fid + (1).to_bytes(2, "big") + (2).to_bytes(2, "big") + b"\x00" + env[:mid]
    p2 = b"CHP2" + fid + (2).to_bytes(2, "big") + (2).to_bytes(2, "big") + b"\x01" + env[mid:]

    rejoined = encode_bytes(p2).strip() + "\n\n" + encode_bytes(p1).strip()
    dec = client.post("/api/decode", data={"pgn_text": rejoined})
    assert dec.status_code == 200
    j = dec.json()
    assert j["file_id"] == "cafebabe"
    assert j["reordered"] is True
    assert j["text_preview"] == payload.decode("utf-8")


def test_large_random_payload_packs_reliably_in_chp2() -> None:
    payload = os.urandom(8192)
    enc = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": ("eight-kb.bin", payload, "application/octet-stream")},
    )
    assert enc.status_code == 200
    j = enc.json()
    assert len(j["games"]) >= 40
    dec = client.post("/api/decode", data={"pgn_text": j["pgn"]})
    assert dec.status_code == 200
    assert base64.b64decode(dec.json()["data_base64"]) == payload


def test_security_headers_present() -> None:
    for path in ("/", "/api/config"):
        res = client.get(path)
        assert res.status_code == 200
        assert "default-src 'self'" in res.headers["content-security-policy"]
        assert "img-src 'self' blob:" in res.headers["content-security-policy"]
        assert "script-src 'self'" in res.headers["content-security-policy"]
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["x-frame-options"] == "DENY"
        assert res.headers["referrer-policy"] == "no-referrer"


def test_decompression_bomb_rejected_and_large_text_skips_preview() -> None:
    import json
    import zlib
    from chess_storage.envelope import MAX_DECOMPRESSED_BYTES

    bomb = zlib.compress(b"\x00" * (MAX_DECOMPRESSED_BYTES + 1024), level=9)
    meta = json.dumps(
        {
            "kind": "file",
            "filename": "bomb.bin",
            "content_type": "application/octet-stream",
            "compressed": True,
        }
    ).encode("utf-8")
    env = b"CHS2" + len(meta).to_bytes(4, "big") + meta + bomb
    pgn = encode_bytes(env)
    res = client.post("/api/decode", data={"pgn_text": pgn})
    assert res.status_code == 400
    assert "safety limit" in res.json()["detail"].lower()

    # Valid text larger than MAX_TEXT_PREVIEW_BYTES (64 KB) still decodes safely without text_preview.
    big_text = b"A" * (128 * 1024)
    big_z = zlib.compress(big_text, level=9)
    meta_text = json.dumps(
        {
            "kind": "text",
            "filename": "big.txt",
            "content_type": "text/plain; charset=utf-8",
            "compressed": True,
        }
    ).encode("utf-8")
    env_text = b"CHS2" + len(meta_text).to_bytes(4, "big") + meta_text + big_z
    res_text = client.post("/api/decode", data={"pgn_text": encode_bytes(env_text)})
    assert res_text.status_code == 200
    j_text = res_text.json()
    assert j_text["is_text"] is False
    assert j_text["text_preview"] is None
    assert base64.b64decode(j_text["data_base64"]) == big_text


def test_kdf_iteration_cap_and_password_length_limit() -> None:
    import json
    from chess_storage.envelope import MAX_PASSWORD_BYTES

    bad_meta = json.dumps(
        {
            "encrypted": True,
            "kdf": "pbkdf2-sha256",
            "kdf_iters": 5_000_000,
            "salt": base64.b64encode(b"\x01" * 16).decode("ascii"),
            "nonce": base64.b64encode(b"\x02" * 12).decode("ascii"),
        }
    ).encode("utf-8")
    env = b"CHS2" + len(bad_meta).to_bytes(4, "big") + bad_meta + b"\x00" * 32
    res = client.post("/api/decode", data={"pgn_text": encode_bytes(env), "password": "pw"})
    assert res.status_code == 400
    assert "iteration count" in res.json()["detail"].lower()

    long_pw = "x" * (MAX_PASSWORD_BYTES + 1)
    enc_res = client.post("/api/encode", data={"mode": "text", "text": "hi", "password": long_pw})
    assert enc_res.status_code == 400
    assert "password is too long" in enc_res.json()["detail"].lower()

    dec_res = client.post("/api/decode", data={"pgn_text": "1. e4 *", "password": long_pw})
    assert dec_res.status_code == 400
    assert "password is too long" in dec_res.json()["detail"].lower()


def test_multipart_field_flood_and_body_limit() -> None:
    from app.main import MAX_HTTP_BODY_BYTES

    # Too many fields in a single multipart form request
    many_fields = {f"extra_{i}": "v" for i in range(15)}
    many_fields["mode"] = "text"
    many_fields["text"] = "hi"
    res_flood = client.post("/api/encode", data=many_fields)
    assert res_flood.status_code == 400

    # Raw HTTP body exceeding MAX_HTTP_BODY_BYTES rejected before parsing
    res_big = client.post(
        "/api/encode",
        content=b"x" * (MAX_HTTP_BODY_BYTES + 1024),
        headers={"content-type": "application/octet-stream"},
    )
    assert res_big.status_code == 413


def test_chess_pgn_does_not_log_sensitive_headers_on_error() -> None:
    import logging

    captured: list[str] = []

    class CaptureHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record.getMessage())

    pgn_logger = logging.getLogger("chess.pgn")
    handler = CaptureHandler()
    pgn_logger.addHandler(handler)
    old_level = pgn_logger.level
    pgn_logger.setLevel(logging.DEBUG)
    try:
        res = client.post(
            "/api/decode",
            data={
                "pgn_text": '[Event "SecretEvent"]\n[White "super-secret-header"]\n\n1. e4 e5 2. Ke8 *'
            },
        )
        assert res.status_code == 400
        assert not any("super-secret-header" in msg for msg in captured)
        assert not captured
    finally:
        pgn_logger.removeHandler(handler)
        pgn_logger.setLevel(old_level)


def test_content_type_sanitization() -> None:
    from chess_storage.envelope import sanitize_content_type

    assert sanitize_content_type("image/png") == "image/png"
    assert sanitize_content_type("text/plain; charset=utf-8") == "text/plain; charset=utf-8"
    assert sanitize_content_type("text/html\r\nX-Injected: 1") == "application/octet-stream"
    assert sanitize_content_type("not-a-mime-type") == "application/octet-stream"
    assert sanitize_content_type("image/" + "a" * 200) == "application/octet-stream"

    # httpx2 itself blocks CRLF in outgoing multipart headers, so send an invalid MIME token.
    enc = client.post(
        "/api/encode",
        data={"mode": "file"},
        files={"file": ("weird.bin", b"abc", "not-a-valid-mime; foo=bar")},
    )
    assert enc.status_code == 200
    assert enc.json()["content_type"] == "application/octet-stream"


def _wait_for_job(job_id: str, timeout_s: float = 30.0) -> dict[str, object]:
    import time

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        res = client.get(f"/api/jobs/{job_id}")
        assert res.status_code == 200
        body = res.json()
        if body["status"] in ("done", "error", "cancelled"):
            return body
        time.sleep(0.05)
    raise AssertionError(f"Job {job_id} did not finish within {timeout_s}s.")


def test_background_jobs_encode_decode_download_and_preview() -> None:
    png_bytes = b"\x89PNG\r\n\x1a\n" + os.urandom(64)
    start_enc = client.post(
        "/api/jobs/encode",
        data={"mode": "file"},
        files={"file": ("sprite.png", png_bytes, "image/png")},
    )
    assert start_enc.status_code == 202
    enc_job = _wait_for_job(start_enc.json()["job_id"])
    assert enc_job["status"] == "done"
    assert enc_job["progress"] == 1.0
    enc_res = enc_job["result"]
    assert enc_res["pgn_filename"] == "sprite.pgn"
    assert enc_res["download_url"].endswith("/download")

    pgn_dl = client.get(enc_res["download_url"])
    assert pgn_dl.status_code == 200
    assert "attachment" in pgn_dl.headers["content-disposition"]

    start_dec = client.post(
        "/api/jobs/decode",
        files={"pgn_file": ("sprite.pgn", pgn_dl.content, "text/plain")},
    )
    assert start_dec.status_code == 202
    dec_job = _wait_for_job(start_dec.json()["job_id"])
    assert dec_job["status"] == "done"
    dec_res = dec_job["result"]
    assert dec_res["is_image"] is True
    assert dec_res["preview_url"].endswith("/preview")
    assert dec_res["filename"] == "sprite.png"
    assert dec_res["checksum_verified"] is True

    preview = client.get(dec_res["preview_url"])
    assert preview.status_code == 200
    assert preview.headers["content-type"] == "image/png"
    assert preview.content == png_bytes

    file_dl = client.get(dec_res["download_url"])
    assert file_dl.status_code == 200
    assert file_dl.content == png_bytes


def test_background_job_truncates_preview_and_omits_thousands_of_games() -> None:
    payload = os.urandom(5000)  # > 20 games (~32 games)
    start_enc = client.post(
        "/api/jobs/encode",
        data={"mode": "file"},
        files={"file": ("many.bin", payload, "application/octet-stream")},
    )
    assert start_enc.status_code == 202
    enc_job = _wait_for_job(start_enc.json()["job_id"], timeout_s=60.0)
    assert enc_job["status"] == "done"
    res = enc_job["result"]
    assert res["stats"]["game_count"] > 20
    assert res["pgn_truncated"] is True
    assert len(res["pgn_preview"].encode("utf-8")) <= 4096
    assert res["games"] == []
    assert len(res["replays"]) == 20
    assert res["replays_truncated"] is True

    html = client.get("/").text
    assert (
        "Saving this many games to Chess.com by hand is practically impossible. "
        "Use Download .pgn and decode that file."
    ) in html
    assert 'id="encode-progress-bar"' in html
    assert 'id="encode-cancel"' in html
    assert 'id="decode-progress-bar"' in html
    assert 'id="decode-cancel"' in html


def test_background_job_cancel_endpoint() -> None:
    payload = os.urandom(16 * 1024)
    start = client.post(
        "/api/jobs/encode",
        data={"mode": "file"},
        files={"file": ("cancel-me.bin", payload, "application/octet-stream")},
    )
    assert start.status_code == 202
    job_id = start.json()["job_id"]
    cancel_res = client.post(f"/api/jobs/{job_id}/cancel")
    assert cancel_res.status_code == 200
    final = _wait_for_job(job_id, timeout_s=30.0)
    assert final["status"] in ("cancelled", "done")


def test_encode_password_rules_never_applied_to_decode() -> None:
    from chess_storage.envelope import wrap_payload_with_info
    from chess_storage.packets import encode_to_packet_pgn

    # Encoding rejects < 8 chars and mismatched confirmation.
    short_res = client.post(
        "/api/encode", data={"mode": "text", "text": "secret", "password": "short"}
    )
    assert short_res.status_code == 400
    assert "8 characters" in short_res.json()["detail"].lower()

    mismatch_res = client.post(
        "/api/encode",
        data={
            "mode": "text",
            "text": "secret",
            "password": "longpassword1",
            "password_confirm": "longpassword2",
        },
    )
    assert mismatch_res.status_code == 400
    assert "match" in mismatch_res.json()["detail"].lower()

    # An older encrypted PGN using a 5-char password must STILL decode!
    wrapped = wrap_payload_with_info(
        kind="text",
        filename="old.txt",
        content_type="text/plain; charset=utf-8",
        data=b"legacy short pw ok",
        password="short",
    )
    pgn, _, _ = encode_to_packet_pgn(wrapped.bytes_data)
    dec = client.post("/api/decode", data={"pgn_text": pgn, "password": "short"})
    assert dec.status_code == 200
    assert dec.json()["text_preview"] == "legacy short pw ok"


def test_chs3_early_password_check_stops_at_game_one() -> None:
    payload = os.urandom(5000)  # ~40 games
    enc = client.post(
        "/api/encode",
        data={
            "mode": "file",
            "password": "correct-password-99",
            "password_confirm": "correct-password-99",
        },
        files={"file": ("locked.bin", payload, "application/octet-stream")},
    )
    assert enc.status_code == 200
    pgn = enc.json()["pgn"]
    assert len(enc.json()["games"]) > 20

    # Wrong password must stop immediately at Game 1 and never expose downloads.
    start_bad = client.post(
        "/api/jobs/decode",
        data={"pgn_text": pgn, "password": "wrong-password-99"},
    )
    assert start_bad.status_code == 202
    bad_job = _wait_for_job(start_bad.json()["job_id"], timeout_s=30.0)
    assert bad_job["status"] == "error"
    assert bad_job["error_code"] == "wrong_password"
    assert bad_job["completed_games"] <= 1
    assert bad_job["result"] is None
    assert client.get(f"/api/jobs/{bad_job['job_id']}/download").status_code == 404

    # Missing password also fails immediately without exposing any download.
    no_pw = client.post("/api/decode", data={"pgn_text": pgn})
    assert no_pw.status_code == 400
    assert no_pw.json()["error_code"] == "password_required"

    # Right password succeeds and returns exact bytes.
    ok = client.post(
        "/api/decode", data={"pgn_text": pgn, "password": "correct-password-99"}
    )
    assert ok.status_code == 200
    assert ok.json()["envelope_version"] == 3
    assert base64.b64decode(ok.json()["data_base64"]) == payload


def test_legacy_chs2_encrypted_envelope_still_decodes() -> None:
    import json
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from chess_storage.envelope import _derive_key

    inner_meta = json.dumps(
        {
            "kind": "text",
            "filename": "legacy-enc.txt",
            "content_type": "text/plain; charset=utf-8",
            "compressed": False,
        }
    ).encode("utf-8")
    inner_env = b"CHS2" + len(inner_meta).to_bytes(4, "big") + inner_meta + b"old secret!"

    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive_key("oldpass", salt, 100_000, length=32)
    outer_meta = json.dumps(
        {
            "encrypted": True,
            "kdf": "pbkdf2-sha256",
            "kdf_iters": 100_000,
            "salt": base64.b64encode(salt).decode("ascii"),
            "nonce": base64.b64encode(nonce).decode("ascii"),
        },
        separators=(",", ":"),
    ).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, inner_env, outer_meta)
    outer_env = b"CHS2" + len(outer_meta).to_bytes(4, "big") + outer_meta + ciphertext
    pgn = encode_bytes(outer_env)

    ok = client.post("/api/decode", data={"pgn_text": pgn, "password": "oldpass"})
    assert ok.status_code == 200
    assert ok.json()["envelope_version"] == 2
    assert ok.json()["text_preview"] == "old secret!"

    bad = client.post("/api/decode", data={"pgn_text": pgn, "password": "nope"})
    assert bad.status_code == 400
    assert bad.json()["error_code"] == "wrong_password"


def test_config_speed_estimate_and_password_ui_elements() -> None:
    cfg = client.get("/api/config").json()
    assert cfg["min_password_length"] == 8
    speed = cfg["speed"]
    assert speed["bytes_per_game"] > 0
    assert speed["encode_games_per_sec"] > 0
    assert speed["decode_games_per_sec"] > 0

    html = client.get("/").text
    assert html.count("data-toggle-password=") == 3
    assert 'id="encode-password-confirm"' in html
    assert 'id="password-strength-bar"' in html
    assert 'id="encode-estimate"' in html
    assert 'id="decode-estimate"' in html


def test_small_result_not_truncated_and_copy_pgn_present() -> None:
    # A 2-game (~3.1 KB) encode must NOT be flagged truncated and must expose full PGN preview.
    start = client.post("/api/jobs/encode", data={"mode": "text", "text": "hello world!"})
    assert start.status_code == 202
    job = _wait_for_job(start.json()["job_id"])
    assert job["status"] == "done"
    res = job["result"]

    assert res["stats"]["game_count"] == 2
    assert res["stats"]["pgn_size"] < 4096
    assert res["pgn_truncated"] is False

    dl = client.get(res["download_url"])
    assert dl.status_code == 200
    assert res["pgn_preview"] == dl.text
    assert res["pgn_preview"].count("[Event ") == 2

    html = client.get("/").text
    copy_pos = html.index('id="copy-pgn"')
    dl_pos = html.index('id="download-pgn"')
    assert copy_pos < dl_pos


def test_intro_elements_and_script_served_with_csp() -> None:
    res = client.get("/")
    assert res.status_code == 200
    assert "content-security-policy" in res.headers
    html = res.text
    for marker in (
        'id="intro-overlay"',
        'id="intro-canvas"',
        'id="intro-skip"',
        'id="replay-intro"',
        'id="encode-processing-canvas"',
        'id="decode-processing-canvas"',
        'src="/static/intro.js"',
        'src="/static/processing.js"',
    ):
        assert marker in html

    js_res = client.get("/static/intro.js")
    assert js_res.status_code == 200
    assert "What if a chess game could remember?" in js_res.text
    assert "Chess as Storage" in js_res.text

    proc_res = client.get("/static/processing.js")
    assert proc_res.status_code == 200
    assert "ChessProcessingAnim" in proc_res.text











