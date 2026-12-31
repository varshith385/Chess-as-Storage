"""Tests for chess_storage encoding, decoding, and error handling."""

from __future__ import annotations

import io
import os
import re

import chess.pgn
import pytest

from chess_storage import (
    CorruptedPGNError,
    IncompletePGNError,
    decode_pgn,
    encode_bytes,
)


def _count_games(pgn_text: str) -> int:
    stream = io.StringIO(pgn_text)
    count = 0
    while chess.pgn.read_game(stream) is not None:
        count += 1
    return count


@pytest.mark.parametrize(
    "label,payload",
    [
        ("empty", b""),
        ("single_char", b"A"),
        ("hello_world", b"hello world!"),
        ("telugu_with_emoji", "నమస్కారం ప్రపంచం! ♟️🎉🚀".encode("utf-8")),
    ],
)
def test_round_trip_known_inputs(label: str, payload: bytes) -> None:
    pgn = encode_bytes(payload)
    assert decode_pgn(pgn) == payload, f"Mismatch for case: {label}"


def test_round_trip_random_binary() -> None:
    payload = os.urandom(256)
    pgn = encode_bytes(payload)
    assert decode_pgn(pgn) == payload


def test_round_trip_multiple_games() -> None:
    # 2048 random bytes (~16,384 bits) requires many full chess games.
    payload = os.urandom(2048)
    pgn = encode_bytes(payload)
    game_count = _count_games(pgn)
    assert game_count >= 5, f"Expected several games, got {game_count}"
    assert decode_pgn(pgn) == payload


def test_all_encoded_moves_are_legal() -> None:
    payload = b"Verify every single move is legal!" + os.urandom(512)
    pgn = encode_bytes(payload)
    stream = io.StringIO(pgn)
    games_checked = 0
    while (game := chess.pgn.read_game(stream)) is not None:
        games_checked += 1
        assert not game.errors
        board = game.board()
        for move in game.mainline_moves():
            assert move in board.legal_moves
            board.push(move)
    assert games_checked >= 1


def test_decoder_ignores_headers_comments_and_variations() -> None:
    payload = b"hello world!"
    pgn = encode_bytes(payload)

    # Replace headers and insert comments/variations/NAGs into the movetext.
    body = pgn.split("\n\n", 1)[1]
    body_with_comments = re.sub(
        r"(1\.\s+\S+)",
        r"\1 {opening note} !",
        body,
        count=1,
    )
    body_with_comments = re.sub(
        r"(2\.\s+\S+)",
        r"\1 (2. h4 h5) {side line ignored}",
        body_with_comments,
        count=1,
    )
    modified_pgn = (
        '[Event "Custom Header"]\n'
        '[Site "Somewhere"]\n'
        '[White "Alice"]\n'
        '[Black "Bob"]\n'
        '[Result "*"]\n\n'
        f"{body_with_comments}"
    )

    assert decode_pgn(modified_pgn) == payload


def test_error_on_empty_or_whitespace_pgn() -> None:
    with pytest.raises(IncompletePGNError, match="empty"):
        decode_pgn("")
    with pytest.raises(IncompletePGNError, match="empty"):
        decode_pgn("   \n\t  ")


def test_error_on_truncated_pgn() -> None:
    pgn = encode_bytes(b"This message is definitely truncated before the end.")
    # Keep headers and only the first two full moves.
    headers, movetext = pgn.split("\n\n", 1)
    tokens = movetext.split()
    truncated = f"{headers}\n\n{' '.join(tokens[:4])} *"
    with pytest.raises(IncompletePGNError, match="incomplete|length header"):
        decode_pgn(truncated)


def test_error_on_header_only_pgn() -> None:
    with pytest.raises(CorruptedPGNError, match="no moves"):
        decode_pgn('[Event "Empty"]\n[Result "*"]\n\n*')


def test_error_on_illegal_move() -> None:
    pgn = '[Event "Broken"]\n[Result "*"]\n\n1. e4 e5 2. Ke8 *'
    with pytest.raises(CorruptedPGNError, match="Damaged PGN"):
        decode_pgn(pgn)


def test_error_on_unparseable_garbage() -> None:
    with pytest.raises(CorruptedPGNError, match="unexpected token 'Zz99'"):
        decode_pgn("1. e4 Zz99 not-a-move *")


def test_error_on_unclosed_comment() -> None:
    with pytest.raises(CorruptedPGNError, match="unclosed"):
        decode_pgn("1. e4 {this comment never ends")


def test_error_on_non_encodable_move_index() -> None:
    # From the starting position (20 legal moves, bits=4), the last sorted UCI
    # moves (e.g. h2h4, index 19) are outside 0..15 and must be rejected.
    pgn = '[Event "OutOfRange"]\n[Result "*"]\n\n1. h4 *'
    with pytest.raises(CorruptedPGNError, match="outside the encodable range"):
        decode_pgn(pgn)


def test_type_validation() -> None:
    with pytest.raises(TypeError, match="bytes-like"):
        encode_bytes("hello")  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="str"):
        decode_pgn(b"1. e4 *")  # type: ignore[arg-type]
