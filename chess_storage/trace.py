"""Step-by-step trace of the real codec for the 'How it works' visualizer."""

from __future__ import annotations

import io
import chess

from .codec import (
    LENGTH_PREFIX_BYTES,
    _BitReader,
    _BitWriter,
    _bits_for_move_count,
    _sorted_legal_moves,
    decode_pgn,
    encode_bytes,
    read_game_silent,
)

MAX_TRACE_BYTES = 8


def _section_for_bit_range(start: int, end: int, header_bits: int) -> str:
    if end <= header_bits:
        return "length"
    if start >= header_bits:
        return "data"
    return "mixed"


def _describe_byte_label(raw_text_bytes: bytes, data_index: int) -> str:
    try:
        ch = raw_text_bytes[data_index : data_index + 1].decode("ascii")
    except UnicodeDecodeError:
        return f"0x{raw_text_bytes[data_index]:02X}"
    if ch == " ":
        return "space"
    if ch == "\n":
        return "\\n"
    if ch == "\t":
        return "\\t"
    if ch == "\r":
        return "\\r"
    if ch.isprintable():
        return f"'{ch}'"
    return f"0x{raw_text_bytes[data_index]:02X}"


def trace_codec(text: str) -> dict[str, object]:
    """Encode and decode up to 8 UTF-8 bytes using the real codec, capturing every step."""
    if not isinstance(text, str):
        raise TypeError(f"Expected str, got {type(text).__name__}.")

    raw = text.encode("utf-8")
    if len(raw) == 0:
        raise ValueError("Enter a short message (1 to 8 bytes) to step through.")
    if len(raw) > MAX_TRACE_BYTES:
        raise ValueError(
            f"Please use at most {MAX_TRACE_BYTES} bytes of text (yours is {len(raw)} bytes)."
        )

    framed = len(raw).to_bytes(LENGTH_PREFIX_BYTES, "big") + raw
    header_bits = LENGTH_PREFIX_BYTES * 8
    total_bits = len(framed) * 8

    # Describe every byte (4-byte big-endian length prefix + raw UTF-8 bytes).
    bytes_info: list[dict[str, object]] = []
    for idx, b in enumerate(framed):
        is_length = idx < LENGTH_PREFIX_BYTES
        bytes_info.append(
            {
                "index": idx,
                "kind": "length" if is_length else "data",
                "label": f"Len {idx + 1}" if is_length else _describe_byte_label(raw, idx - LENGTH_PREFIX_BYTES),
                "value": b,
                "hex": f"{b:02X}",
                "bits": f"{b:08b}",
                "bit_start": idx * 8,
                "bit_end": (idx + 1) * 8,
            }
        )

    # Trace encoding using the exact codec primitives (_BitReader, _sorted_legal_moves, _bits_for_move_count).
    reader = _BitReader(framed)
    board = chess.Board()
    encode_steps: list[dict[str, object]] = []
    bit_cursor = 0
    ply = 0

    while reader.has_more():
        ply += 1
        fen_before = board.board_fen()
        turn = "white" if board.turn == chess.WHITE else "black"
        legal_moves = _sorted_legal_moves(board)
        move_count = len(legal_moves)
        bits_fit = _bits_for_move_count(move_count)
        usable_count = 1 << bits_fit

        remaining_real = max(0, total_bits - bit_cursor)
        consumed_real = min(bits_fit, remaining_real)
        padding_bits = bits_fit - consumed_real
        index = reader.read_bits(bits_fit)
        chosen_move = legal_moves[index]
        chosen_san = board.san(chosen_move)
        chosen_uci = chosen_move.uci()
        chunk_bits = format(index, f"0{bits_fit}b") if bits_fit > 0 else ""
        raw_bits = chunk_bits[:consumed_real]

        move_list = [
            {
                "index": i,
                "uci": m.uci(),
                "san": board.san(m),
                "usable": i < usable_count,
                "chosen": i == index,
            }
            for i, m in enumerate(legal_moves)
        ]

        board.push(chosen_move)
        encode_steps.append(
            {
                "phase": "encode",
                "ply": ply,
                "move_number": (ply + 1) // 2,
                "turn": turn,
                "fen_before": fen_before,
                "fen_after": board.board_fen(),
                "san": chosen_san,
                "uci": chosen_uci,
                "from_sq": chosen_uci[:2],
                "to_sq": chosen_uci[2:4],
                "legal_move_count": move_count,
                "bits_fit": bits_fit,
                "usable_count": usable_count,
                "bit_start": bit_cursor,
                "bit_end": bit_cursor + consumed_real,
                "raw_bits": raw_bits,
                "padding_bits": padding_bits,
                "chunk_bits": chunk_bits,
                "chosen_index": index,
                "section": _section_for_bit_range(
                    bit_cursor, bit_cursor + consumed_real, header_bits
                ),
                "legal_moves": move_list,
            }
        )
        bit_cursor += consumed_real

    # Produce the canonical PGN via the real encode_bytes() and verify decode_pgn() matches.
    pgn = encode_bytes(raw)
    verified_bytes = decode_pgn(pgn)
    verified_text = verified_bytes.decode("utf-8")

    # Trace decoding directly from that canonical PGN using the real _BitWriter & codec helpers.
    game = read_game_silent(io.StringIO(pgn))
    assert game is not None
    decode_board = game.board()
    writer = _BitWriter()
    decode_steps: list[dict[str, object]] = []
    expected_length: int | None = None
    dec_bit_cursor = 0
    dec_ply = 0

    for move in game.mainline_moves():
        dec_ply += 1
        fen_before = decode_board.board_fen()
        turn = "white" if decode_board.turn == chess.WHITE else "black"
        legal_moves = _sorted_legal_moves(decode_board)
        move_count = len(legal_moves)
        bits_fit = _bits_for_move_count(move_count)
        usable_count = 1 << bits_fit
        index = legal_moves.index(move)
        move_san = decode_board.san(move)
        move_uci = move.uci()
        chunk_bits = format(index, f"0{bits_fit}b") if bits_fit > 0 else ""

        move_list = [
            {
                "index": i,
                "uci": m.uci(),
                "san": decode_board.san(m),
                "usable": i < usable_count,
                "chosen": i == index,
            }
            for i, m in enumerate(legal_moves)
        ]

        writer.write_bits(index, bits_fit)
        decode_board.push(move)

        just_read_length = False
        if expected_length is None and writer.byte_count >= LENGTH_PREFIX_BYTES:
            expected_length = int.from_bytes(
                writer.slice_bytes(0, LENGTH_PREFIX_BYTES), "big"
            )
            just_read_length = True

        used_real = min(bits_fit, max(0, total_bits - dec_bit_cursor))
        padding_ignored = bits_fit - used_real
        done_now = (
            expected_length is not None
            and writer.byte_count >= LENGTH_PREFIX_BYTES + expected_length
        )

        # Keep running decoded bytes capped to the declared length (ignore padding bits).
        limit_bytes = (
            LENGTH_PREFIX_BYTES + expected_length
            if expected_length is not None
            else writer.byte_count
        )
        completed_count = min(writer.byte_count, limit_bytes)
        decoded_partial_bytes = writer.slice_bytes(LENGTH_PREFIX_BYTES, completed_count)

        decode_steps.append(
            {
                "phase": "decode",
                "ply": dec_ply,
                "move_number": (dec_ply + 1) // 2,
                "turn": turn,
                "fen_before": fen_before,
                "fen_after": decode_board.board_fen(),
                "san": move_san,
                "uci": move_uci,
                "from_sq": move_uci[:2],
                "to_sq": move_uci[2:4],
                "legal_move_count": move_count,
                "bits_fit": bits_fit,
                "usable_count": usable_count,
                "bit_start": dec_bit_cursor,
                "bit_end": dec_bit_cursor + used_real,
                "chunk_bits": chunk_bits,
                "raw_bits": chunk_bits[:used_real],
                "padding_bits": padding_ignored,
                "chosen_index": index,
                "completed_bytes": completed_count,
                "expected_length": expected_length,
                "just_read_length": just_read_length,
                "decoded_hex_so_far": " ".join(f"{b:02X}" for b in decoded_partial_bytes),
                "stopped_after_len": done_now,
                "legal_moves": move_list,
            }
        )
        dec_bit_cursor += used_real
        if done_now:
            break

    return {
        "text": text,
        "byte_length": len(raw),
        "max_bytes": MAX_TRACE_BYTES,
        "length_prefix_bytes": LENGTH_PREFIX_BYTES,
        "total_bits": total_bits,
        "initial_fen": chess.Board().board_fen(),
        "bytes": bytes_info,
        "bitstream": "".join(info["bits"] for info in bytes_info),
        "pgn": pgn,
        "encode_steps": encode_steps,
        "decode_steps": decode_steps,
        "decoded_text": verified_text,
        "decoded_match": verified_bytes == raw,
    }
