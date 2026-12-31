"""Self-contained per-game packet framing (CHP2/CHP1) stored inside chess moves."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import dataclass, field
import io
import math
import os
from pathlib import Path
import threading

import chess.pgn

from .codec import (
    CorruptedPGNError,
    IncompletePGNError,
    _validate_pgn_lines,
    decode_pgn,
    decode_single_game_obj,
    encode_bytes_single_game_with_stats,
    read_game_silent,
)
from .envelope import verify_early_password_check
from .recovery import (
    DEFAULT_RS_TARGET_CHUNK_BYTES,
    RS_PACKET_MAGIC,
    RSBlockSpec,
    RSPacket,
    build_rs_packet,
    decode_rs_block,
    encode_rs_block_shards,
    parse_rs_packet,
    split_into_rs_blocks,
    validate_recovery_level,
)

# CHP1 (12B) and CHP2 (13B, attempt after total_games) stay read-only for backward compat.
# CHP3 places the 1-byte attempt nonce immediately after the magic bytes so every
# retry diverges in the opening instead of repeating an early mate caused by file_id.
LEGACY_PACKET_MAGIC = b"CHP1"
LEGACY_V2_PACKET_MAGIC = b"CHP2"
PACKET_MAGIC = b"CHP3"
_FILE_ID_BYTES = 4
_INDEX_BYTES = 2
_TOTAL_BYTES = 2
_ATTEMPT_BYTES = 1
_LEGACY_HEADER_BYTES = len(LEGACY_PACKET_MAGIC) + _FILE_ID_BYTES + _INDEX_BYTES + _TOTAL_BYTES
PACKET_HEADER_BYTES = _LEGACY_HEADER_BYTES + _ATTEMPT_BYTES

# 128 B/game fits reliably on attempt 0–1 (avoids full-file split retries).
DEFAULT_TARGET_CHUNK_BYTES = 128
_MAX_GAMES = (1 << (_TOTAL_BYTES * 8)) - 1
_MAX_ATTEMPTS_PER_GAME = 256
_MAX_SPLIT_RETRIES = 16
_PARALLEL_THRESHOLD_GAMES = 24
_BATCH_SIZE = 64
_PREVIEW_MAX_BYTES = 4096
_MAX_REPLAY_GAMES = 20


class JobCancelledError(RuntimeError):
    """Raised internally when a background encode/decode job is cancelled."""


@dataclass(frozen=True)
class PacketDecodeInfo:
    file_id: str
    total_games: int
    received_order: list[int]
    reordered: bool
    recovery_per_block: int = 0
    total_blocks: int = 1
    data_game_count: int = 0
    recovery_game_count: int = 0
    recovered_games: int = 0
    missing_games: int = 0
    damaged_games: int = 0


@dataclass(frozen=True)
class StreamEncodeResult:
    file_id: str
    game_count: int
    move_count: int
    full_moves: int
    pgn_size: int
    pgn_preview: str
    pgn_truncated: bool
    games: list[str]
    replays: list[dict[str, object]]
    replays_truncated: bool
    recovery_per_block: int = 0
    block_count: int = 1
    data_game_count: int = 0
    recovery_game_count: int = 0
    game_labels: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class StreamDecodeResult:
    decoded_bytes: bytes
    packet_info: PacketDecodeInfo | None
    game_count: int
    move_count: int
    full_moves: int


@dataclass(frozen=True)
class _ParsedPacket:
    file_id: str
    game_index: int
    total_games: int
    chunk: bytes


def _worker_count() -> int:
    raw = os.environ.get("CHESS_STORAGE_MAX_WORKERS")
    if raw is not None and raw.strip() != "":
        value = int(raw.strip())
        if value < 1:
            raise ValueError(f"CHESS_STORAGE_MAX_WORKERS must be >= 1 (got {raw!r}).")
        return value
    cpus = os.cpu_count() or 2
    return max(2, min(12, cpus - 2))


def _should_parallelize(item_count: int) -> bool:
    return _worker_count() > 1 and item_count >= _PARALLEL_THRESHOLD_GAMES


def _check_cancel(cancel_event: threading.Event | None) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise JobCancelledError("Job was cancelled.")


def _split_even(data: bytes, parts: int) -> list[bytes]:
    if parts == 1:
        return [data]
    base, extra = divmod(len(data), parts)
    chunks: list[bytes] = []
    offset = 0
    for i in range(parts):
        size = base + (1 if i < extra else 0)
        chunks.append(data[offset : offset + size])
        offset += size
    return chunks


def _parse_packet(raw: bytes) -> _ParsedPacket | None:
    if raw.startswith(PACKET_MAGIC) and len(raw) >= PACKET_HEADER_BYTES:
        # CHP3 layout: magic(4) + attempt(1) + file_id(4) + game_index(2) + total_games(2)
        offset = len(PACKET_MAGIC) + _ATTEMPT_BYTES
        header_len = PACKET_HEADER_BYTES
    elif raw.startswith(LEGACY_V2_PACKET_MAGIC) and len(raw) >= PACKET_HEADER_BYTES:
        # CHP2 layout: magic(4) + file_id(4) + game_index(2) + total_games(2) + attempt(1)
        offset = len(LEGACY_V2_PACKET_MAGIC)
        header_len = PACKET_HEADER_BYTES
    elif raw.startswith(LEGACY_PACKET_MAGIC) and len(raw) >= _LEGACY_HEADER_BYTES:
        # CHP1 layout: magic(4) + file_id(4) + game_index(2) + total_games(2)
        offset = len(LEGACY_PACKET_MAGIC)
        header_len = _LEGACY_HEADER_BYTES
    else:
        return None

    file_id = raw[offset : offset + _FILE_ID_BYTES].hex()
    offset += _FILE_ID_BYTES
    game_index = int.from_bytes(raw[offset : offset + _INDEX_BYTES], "big")
    offset += _INDEX_BYTES
    total_games = int.from_bytes(raw[offset : offset + _TOTAL_BYTES], "big")

    if total_games < 1 or not (1 <= game_index <= total_games):
        return None
    return _ParsedPacket(
        file_id=file_id,
        game_index=game_index,
        total_games=total_games,
        chunk=raw[header_len:],
    )


def _encode_single_chunk(
    fid: bytes, game_index: int, total_games: int, chunk: bytes
) -> tuple[str, int, int] | None:
    tail = (
        fid
        + game_index.to_bytes(_INDEX_BYTES, "big")
        + total_games.to_bytes(_TOTAL_BYTES, "big")
        + chunk
    )
    for attempt in range(_MAX_ATTEMPTS_PER_GAME):
        packet = PACKET_MAGIC + attempt.to_bytes(_ATTEMPT_BYTES, "big") + tail
        res = encode_bytes_single_game_with_stats(packet, round_number=game_index)
        if res is not None:
            single_pgn, plies = res
            return single_pgn, plies, (plies + 1) // 2
    return None


def _decode_block_batch(
    items: list[tuple[int, str]]
) -> list[tuple[int, bytes | None, int, int, str | None]]:
    """Top-level worker for parallel decoding of standalone game PGN blocks."""
    results: list[tuple[int, bytes | None, int, int, str | None]] = []
    for game_number, block_text in items:
        game = read_game_silent(io.StringIO(block_text))
        if game is None:
            results.append((game_number, None, 0, 0, f"Game {game_number} could not be parsed."))
            continue
        if game.errors:
            results.append((game_number, None, 0, 0, f"Damaged PGN in game {game_number}: {game.errors[0]}"))
            continue
        plies = sum(1 for _ in game.mainline_moves())
        full_moves = (plies + 1) // 2
        try:
            raw = decode_single_game_obj(game, game_number=game_number)
        except (IncompletePGNError, CorruptedPGNError) as exc:
            results.append((
                game_number,
                None,
                plies,
                full_moves,
                f"Game {game_number} is damaged or does not match the multi-game format: {exc}",
            ))
            continue
        results.append((game_number, raw, plies, full_moves, None))
    return results


def _iter_pgn_game_blocks(handle: io.TextIOBase):
    """Yield raw PGN text blocks separated by blank lines outside comments."""
    lines: list[str] = []
    in_header = False
    saw_movetext = False
    in_comment = False

    for line in handle:
        stripped = line.strip()
        if not in_comment and not stripped:
            if saw_movetext:
                yield "".join(lines)
                lines = []
                in_header = False
                saw_movetext = False
            elif lines:
                lines.append(line)
            continue

        if not in_comment and stripped.startswith("[") and not saw_movetext:
            in_header = True
        elif not in_comment and not stripped.startswith(("%", ";")):
            saw_movetext = True

        # Track multiline {} comments without scanning inside quotes of headers.
        if not (in_header and not saw_movetext):
            pos = 0
            while pos < len(line):
                if in_comment:
                    close = line.find("}", pos)
                    if close == -1:
                        break
                    in_comment = False
                    pos = close + 1
                else:
                    semi = line.find(";", pos)
                    brace = line.find("{", pos)
                    if semi != -1 and (brace == -1 or semi < brace):
                        break
                    if brace == -1:
                        break
                    in_comment = True
                    pos = brace + 1

        lines.append(line)

    if lines and any(l.strip() for l in lines):
        yield "".join(lines)


def _encode_chunk_batch(
    args: tuple[bytes, int, list[tuple[int, bytes]]]
) -> tuple[int, list[tuple[int, str, int, int]] | None]:
    """Top-level worker function for ProcessPoolExecutor (picklable on Windows)."""
    fid, total_games, items = args
    results: list[tuple[int, str, int, int]] = []
    for game_index, chunk in items:
        encoded = _encode_single_chunk(fid, game_index, total_games, chunk)
        if encoded is None:
            return items[0][0], None
        single_pgn, plies, full_moves = encoded
        results.append((game_index, single_pgn, plies, full_moves))
    return items[0][0], results


def _build_replay_from_pgn(game_pgn: str, game_number: int) -> dict[str, object] | None:
    game = read_game_silent(io.StringIO(game_pgn))
    if game is None:
        return None
    board = game.board()
    initial_fen = board.board_fen()
    moves: list[dict[str, str]] = []
    for move in game.mainline_moves():
        san = board.san(move)
        uci = move.uci()
        board.push(move)
        moves.append({"san": san, "uci": uci, "fen": board.board_fen()})
    return {
        "game_number": game_number,
        "result": game.headers.get("Result", "*"),
        "initial_fen": initial_fen,
        "moves": moves,
    }


def _encode_all_games(
    envelope_bytes: bytes,
    *,
    file_id: bytes | None = None,
    target_chunk_bytes: int = DEFAULT_TARGET_CHUNK_BYTES,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[bytes, list[tuple[str, int, int]]]:
    if file_id is None:
        fid = os.urandom(_FILE_ID_BYTES)
    elif len(file_id) == _FILE_ID_BYTES:
        fid = file_id
    else:
        raise ValueError(f"file_id must be exactly {_FILE_ID_BYTES} bytes.")

    total_games = max(1, math.ceil(len(envelope_bytes) / max(1, target_chunk_bytes)))

    for _ in range(_MAX_SPLIT_RETRIES):
        _check_cancel(cancel_event)
        if total_games > _MAX_GAMES:
            raise CorruptedPGNError("Payload requires too many games to encode.")

        chunks = _split_even(envelope_bytes, total_games)
        indexed_items = list(enumerate(chunks, start=1))
        encoded_by_index: dict[int, tuple[str, int, int]] = {}
        failed = False

        if not _should_parallelize(total_games):
            for done, (game_index, chunk) in enumerate(indexed_items, start=1):
                _check_cancel(cancel_event)
                res = _encode_single_chunk(fid, game_index, total_games, chunk)
                if res is None:
                    failed = True
                    break
                encoded_by_index[game_index] = res
                if progress_cb is not None:
                    progress_cb(done, total_games)
        else:
            batches = [
                (fid, total_games, indexed_items[i : i + _BATCH_SIZE])
                for i in range(0, total_games, _BATCH_SIZE)
            ]
            completed = 0
            executor = ProcessPoolExecutor(max_workers=_worker_count())
            try:
                futures = {executor.submit(_encode_chunk_batch, b) for b in batches}
                while futures:
                    _check_cancel(cancel_event)
                    done_set, futures = wait(
                        futures, timeout=0.25, return_when=FIRST_COMPLETED
                    )
                    for fut in done_set:
                        _, batch_results = fut.result()
                        if batch_results is None:
                            failed = True
                            break
                        for game_index, single_pgn, plies, full_moves in batch_results:
                            encoded_by_index[game_index] = (single_pgn, plies, full_moves)
                        completed += len(batch_results)
                        if progress_cb is not None:
                            progress_cb(completed, total_games)
                    if failed:
                        break
            finally:
                # Cancel queued batches immediately on failure or user cancellation.
                executor.shutdown(wait=not (failed or (cancel_event and cancel_event.is_set())), cancel_futures=True)

        if not failed:
            ordered = [encoded_by_index[i] for i in range(1, total_games + 1)]
            return fid, ordered

        total_games = max(total_games + 1, math.ceil(total_games * 1.25))

    raise CorruptedPGNError("Could not pack payload into single-game packets.")


def _encode_single_rs_shard(
    fid: bytes,
    block_index: int,
    total_blocks: int,
    shard_index: int,
    data_shards: int,
    parity_shards: int,
    block_data_len: int,
    shard_data: bytes,
    round_number: int,
) -> tuple[str, int, int] | None:
    for attempt in range(_MAX_ATTEMPTS_PER_GAME):
        packet = build_rs_packet(
            attempt=attempt,
            file_id=fid,
            block_index=block_index,
            total_blocks=total_blocks,
            shard_index=shard_index,
            data_shards=data_shards,
            parity_shards=parity_shards,
            block_data_len=block_data_len,
            shard_data=shard_data,
        )
        res = encode_bytes_single_game_with_stats(packet, round_number=round_number)
        if res is not None:
            single_pgn, plies = res
            return single_pgn, plies, (plies + 1) // 2
    return None


def _encode_rs_chunk_batch(
    args: tuple[bytes, list[tuple[int, int, int, int, int, int, int, bytes]]]
) -> tuple[int, list[tuple[int, str, int, int]] | None]:
    """Top-level worker function for parallel CHP4 Reed-Solomon shard encoding."""
    fid, items = args
    results: list[tuple[int, str, int, int]] = []
    for (
        round_num,
        block_index,
        total_blocks,
        shard_index,
        data_shards,
        parity_shards,
        block_data_len,
        shard_data,
    ) in items:
        encoded = _encode_single_rs_shard(
            fid,
            block_index,
            total_blocks,
            shard_index,
            data_shards,
            parity_shards,
            block_data_len,
            shard_data,
            round_num,
        )
        if encoded is None:
            return items[0][0], None
        single_pgn, plies, full_moves = encoded
        results.append((round_num, single_pgn, plies, full_moves))
    return items[0][0], results


def _decode_rs_block_batch(
    items: list[tuple[int, str]]
) -> list[tuple[int, bytes | None, int, int, str | None]]:
    """Resilient worker: validates each block independently so damaged games are isolated."""
    results: list[tuple[int, bytes | None, int, int, str | None]] = []
    for game_number, block_text in items:
        try:
            _validate_pgn_lines(io.StringIO(block_text))
        except (IncompletePGNError, CorruptedPGNError) as exc:
            results.append((game_number, None, 0, 0, str(exc)))
            continue
        game = read_game_silent(io.StringIO(block_text))
        if game is None:
            results.append((game_number, None, 0, 0, f"Game {game_number} could not be parsed."))
            continue
        if game.errors:
            results.append((game_number, None, 0, 0, f"Damaged PGN in game {game_number}: {game.errors[0]}"))
            continue
        plies = sum(1 for _ in game.mainline_moves())
        full_moves = (plies + 1) // 2
        try:
            raw = decode_single_game_obj(game, game_number=game_number)
        except (IncompletePGNError, CorruptedPGNError) as exc:
            results.append((game_number, None, plies, full_moves, str(exc)))
            continue
        results.append((game_number, raw, plies, full_moves, None))
    return results


def _encode_all_rs_games(
    envelope_bytes: bytes,
    *,
    recovery_per_block: int,
    file_id: bytes | None = None,
    target_chunk_bytes: int = DEFAULT_RS_TARGET_CHUNK_BYTES,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[bytes, list[tuple[str, int, int]], int, int, int, list[str]]:
    validate_recovery_level(recovery_per_block)
    if file_id is None:
        fid = os.urandom(_FILE_ID_BYTES)
    elif len(file_id) == _FILE_ID_BYTES:
        fid = file_id
    else:
        raise ValueError(f"file_id must be exactly {_FILE_ID_BYTES} bytes.")

    chunk_target = max(1, target_chunk_bytes)
    for _ in range(_MAX_SPLIT_RETRIES):
        _check_cancel(cancel_event)
        block_plans = split_into_rs_blocks(
            envelope_bytes,
            recovery_per_block=recovery_per_block,
            target_chunk_bytes=chunk_target,
        )
        total_blocks = len(block_plans)
        items: list[tuple[int, int, int, int, int, int, int, bytes]] = []
        labels: list[str] = []
        data_game_count = 0
        recovery_game_count = 0
        round_num = 0

        for block_index, block_bytes, data_shards, parity_shards in block_plans:
            _check_cancel(cancel_event)
            shards = encode_rs_block_shards(
                block_bytes,
                data_shards=data_shards,
                parity_shards=parity_shards,
            )
            block_data_len = len(block_bytes)
            for shard_index, shard_data in enumerate(shards):
                round_num += 1
                items.append(
                    (
                        round_num,
                        block_index,
                        total_blocks,
                        shard_index,
                        data_shards,
                        parity_shards,
                        block_data_len,
                        shard_data,
                    )
                )
                if shard_index < data_shards:
                    labels.append("data")
                    data_game_count += 1
                else:
                    labels.append("recovery")
                    recovery_game_count += 1

        total_games = len(items)
        encoded_by_round: dict[int, tuple[str, int, int]] = {}
        failed = False

        if not _should_parallelize(total_games):
            for done, item in enumerate(items, start=1):
                _check_cancel(cancel_event)
                rnum, b_idx, t_blk, s_idx, k, m, b_len, s_data = item
                res = _encode_single_rs_shard(
                    fid, b_idx, t_blk, s_idx, k, m, b_len, s_data, rnum
                )
                if res is None:
                    failed = True
                    break
                encoded_by_round[rnum] = res
                if progress_cb is not None:
                    progress_cb(done, total_games)
        else:
            batches = [
                (fid, items[i : i + _BATCH_SIZE])
                for i in range(0, total_games, _BATCH_SIZE)
            ]
            completed = 0
            executor = ProcessPoolExecutor(max_workers=_worker_count())
            try:
                futures = {executor.submit(_encode_rs_chunk_batch, b) for b in batches}
                while futures:
                    _check_cancel(cancel_event)
                    done_set, futures = wait(
                        futures, timeout=0.25, return_when=FIRST_COMPLETED
                    )
                    for fut in done_set:
                        _, batch_results = fut.result()
                        if batch_results is None:
                            failed = True
                            break
                        for rnum, single_pgn, plies, full_moves in batch_results:
                            encoded_by_round[rnum] = (single_pgn, plies, full_moves)
                        completed += len(batch_results)
                        if progress_cb is not None:
                            progress_cb(completed, total_games)
                    if failed:
                        break
            finally:
                executor.shutdown(
                    wait=not (failed or (cancel_event and cancel_event.is_set())),
                    cancel_futures=True,
                )

        if not failed:
            ordered = [encoded_by_round[i] for i in range(1, total_games + 1)]
            return fid, ordered, total_blocks, data_game_count, recovery_game_count, labels

        if chunk_target <= 16:
            break
        chunk_target = max(16, math.floor(chunk_target * 0.8))

    raise CorruptedPGNError("Could not pack payload into recovery-protected game packets.")


def encode_to_packet_pgn(
    envelope_bytes: bytes,
    *,
    file_id: bytes | None = None,
    target_chunk_bytes: int = DEFAULT_TARGET_CHUNK_BYTES,
    recovery_per_block: int = 0,
) -> tuple[str, list[str], str]:
    """Split envelope bytes into self-contained single-game CHP3 (or CHP4 RS) PGNs."""
    validate_recovery_level(recovery_per_block)
    if recovery_per_block > 0:
        rs_target = (
            DEFAULT_RS_TARGET_CHUNK_BYTES
            if target_chunk_bytes == DEFAULT_TARGET_CHUNK_BYTES
            else target_chunk_bytes
        )
        fid, ordered, _blocks, _data_n, _rec_n, _labels = _encode_all_rs_games(
            envelope_bytes,
            recovery_per_block=recovery_per_block,
            file_id=file_id,
            target_chunk_bytes=rs_target,
        )
    else:
        fid, ordered = _encode_all_games(
            envelope_bytes, file_id=file_id, target_chunk_bytes=target_chunk_bytes
        )
    game_pgns = [entry[0] for entry in ordered]
    return "\n\n".join(game_pgns) + "\n", game_pgns, fid.hex()


def encode_to_packet_file(
    envelope_bytes: bytes,
    out_path: Path,
    *,
    recovery_per_block: int = 0,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> StreamEncodeResult:
    """Stream encoded CHP3 (or CHP4 RS) games directly to out_path and return UI metadata."""
    validate_recovery_level(recovery_per_block)
    if recovery_per_block > 0:
        (
            fid,
            ordered,
            block_count,
            data_game_count,
            recovery_game_count,
            labels,
        ) = _encode_all_rs_games(
            envelope_bytes,
            recovery_per_block=recovery_per_block,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
    else:
        fid, ordered = _encode_all_games(
            envelope_bytes, progress_cb=progress_cb, cancel_event=cancel_event
        )
        block_count = 1
        data_game_count = len(ordered)
        recovery_game_count = 0
        labels = ["data"] * data_game_count if data_game_count <= _MAX_REPLAY_GAMES else []

    total_games = len(ordered)
    total_plies = 0
    total_full_moves = 0
    pgn_size = 0
    preview_chunks: list[str] = []
    preview_bytes = 0
    replays: list[dict[str, object]] = []
    small_games: list[str] = []

    with out_path.open("w", encoding="utf-8", newline="\n") as handle:
        for idx, (game_pgn, plies, full_moves) in enumerate(ordered, start=1):
            sep = "\n\n" if idx > 1 else ""
            chunk_text = f"{sep}{game_pgn}"
            handle.write(chunk_text)
            pgn_size += len(chunk_text.encode("utf-8"))
            total_plies += plies
            total_full_moves += full_moves

            if preview_bytes < _PREVIEW_MAX_BYTES:
                remaining = _PREVIEW_MAX_BYTES - preview_bytes
                piece = chunk_text[:remaining]
                preview_chunks.append(piece)
                preview_bytes += len(piece.encode("utf-8"))

            if total_games <= _MAX_REPLAY_GAMES:
                small_games.append(game_pgn)
            if idx <= _MAX_REPLAY_GAMES:
                replay = _build_replay_from_pgn(game_pgn, idx)
                if replay is not None:
                    replays.append(replay)

        handle.write("\n")
        pgn_size += 1
        if preview_bytes < _PREVIEW_MAX_BYTES:
            preview_chunks.append("\n")
            preview_bytes += 1

    pgn_preview = "".join(preview_chunks)
    pgn_truncated = pgn_size > len(pgn_preview.encode("utf-8"))

    return StreamEncodeResult(
        file_id=fid.hex(),
        game_count=total_games,
        move_count=total_plies,
        full_moves=total_full_moves,
        pgn_size=pgn_size,
        pgn_preview=pgn_preview,
        pgn_truncated=pgn_truncated,
        games=small_games,
        replays=replays,
        replays_truncated=total_games > _MAX_REPLAY_GAMES,
        recovery_per_block=recovery_per_block,
        block_count=block_count,
        data_game_count=data_game_count,
        recovery_game_count=recovery_game_count,
        game_labels=labels if total_games <= _MAX_REPLAY_GAMES else [],
    )


def _try_decode_resilient_rs_stream(
    handle: io.TextIOBase,
    *,
    password: str | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> StreamDecodeResult | None:
    """Decode a CHP4 Reed-Solomon PGN stream, treating damaged games as missing.

    Returns None if the stream contains no valid CHP4 packets so callers can
    fall back to strict legacy CHP3/CHP2/CHP1/Step-1 error handling.
    """
    handle.seek(0)
    raw_blocks: list[tuple[int, str]] = []
    # Collect game blocks first so we can parallelize large 3 MB files.
    for idx, block_text in enumerate(_iter_pgn_game_blocks(handle), start=1):
        _check_cancel(cancel_event)
        if block_text.strip():
            raw_blocks.append((idx, block_text))

    if not raw_blocks:
        return None

    # Quick probe on small/large streams: check if any game is CHP4 before spawning workers.
    # For large streams (>= parallel threshold), check up to 16 blocks first so a broken
    # legacy file fails fast without spinning up a process pool.
    probe_limit = min(len(raw_blocks), 16)
    has_chp4 = False
    for gnum, block_text in raw_blocks[:probe_limit]:
        _check_cancel(cancel_event)
        try:
            _validate_pgn_lines(io.StringIO(block_text))
            g = read_game_silent(io.StringIO(block_text))
            if g is None or g.errors:
                continue
            raw = decode_single_game_obj(g, game_number=gnum)
        except (IncompletePGNError, CorruptedPGNError):
            continue
        if parse_rs_packet(raw) is not None:
            has_chp4 = True
            break

    if not has_chp4 and len(raw_blocks) > probe_limit:
        # Rare edge case: first 16 games were all damaged in a larger CHP4 file.
        for gnum, block_text in raw_blocks[probe_limit:]:
            _check_cancel(cancel_event)
            try:
                _validate_pgn_lines(io.StringIO(block_text))
                g = read_game_silent(io.StringIO(block_text))
                if g is None or g.errors:
                    continue
                raw = decode_single_game_obj(g, game_number=gnum)
            except (IncompletePGNError, CorruptedPGNError):
                continue
            if parse_rs_packet(raw) is not None:
                has_chp4 = True
                break

    if not has_chp4:
        return None

    game_count = len(raw_blocks)
    rs_packets: list[tuple[int, RSPacket]] = []
    damaged_games = 0
    total_plies = 0
    total_full_moves = 0
    early_checked = False
    completed = 0

    def _consume_decoded(
        gnum: int,
        raw: bytes | None,
        plies: int,
        full_moves: int,
        err: str | None,
    ) -> None:
        nonlocal damaged_games, total_plies, total_full_moves, early_checked
        total_plies += plies
        total_full_moves += full_moves
        if err is not None or raw is None:
            damaged_games += 1
            return
        parsed = parse_rs_packet(raw)
        if parsed is None:
            damaged_games += 1
            return
        if not early_checked and parsed.block_index == 1 and parsed.shard_index == 0:
            early_checked = verify_early_password_check(parsed.shard_data, password)
        rs_packets.append((gnum, parsed))

    if not _should_parallelize(game_count):
        for batch_res in _decode_rs_block_batch(raw_blocks):
            _check_cancel(cancel_event)
            _consume_decoded(*batch_res)
            completed += 1
            if progress_cb is not None and (completed % 8 == 0 or completed == game_count):
                progress_cb(completed, game_count)
    else:
        batches = [
            raw_blocks[i : i + _BATCH_SIZE]
            for i in range(0, game_count, _BATCH_SIZE)
        ]
        early_auth_error: Exception | None = None
        executor = ProcessPoolExecutor(max_workers=_worker_count())
        try:
            futures = {executor.submit(_decode_rs_block_batch, b) for b in batches}
            while futures:
                _check_cancel(cancel_event)
                done_set, futures = wait(
                    futures, timeout=0.25, return_when=FIRST_COMPLETED
                )
                for fut in done_set:
                    for item in fut.result():
                        try:
                            _consume_decoded(*item)
                        except Exception as auth_exc:
                            early_auth_error = auth_exc
                            break
                        completed += 1
                    if early_auth_error is not None:
                        break
                    if progress_cb is not None:
                        progress_cb(completed, game_count)
                if early_auth_error is not None:
                    break
        finally:
            executor.shutdown(
                wait=not (
                    early_auth_error is not None
                    or (cancel_event and cancel_event.is_set())
                ),
                cancel_futures=True,
            )
        if early_auth_error is not None:
            raise early_auth_error

    by_file: dict[str, list[tuple[int, RSPacket]]] = defaultdict(list)
    for gnum, pkt in rs_packets:
        by_file[pkt.file_id].append((gnum, pkt))

    if len(by_file) > 1:
        summary_parts = []
        for fid, items in by_file.items():
            blocks_seen = sorted({p.block_index for _, p in items})
            summary_parts.append(f"file {fid} ({len(items)} game(s), block(s) {blocks_seen[:5]})")
        raise CorruptedPGNError(
            "Games belong to different files: "
            + "; ".join(summary_parts)
            + ". Please paste games from only one file."
        )

    file_id_hex, file_items = next(iter(by_file.items()))
    # Preserve original input order for reordered detection.
    file_items.sort(key=lambda pair: pair[0])

    total_blocks_set = {p.total_blocks for _, p in file_items}
    if len(total_blocks_set) > 1:
        raise CorruptedPGNError(
            f"Conflicting total block counts for file ID {file_id_hex}: {sorted(total_blocks_set)}."
        )
    total_blocks = next(iter(total_blocks_set))

    block_specs: dict[int, RSBlockSpec] = {}
    block_shards: dict[int, dict[int, bytes]] = defaultdict(dict)
    received_keys: list[tuple[int, int]] = []

    for _gnum, pkt in file_items:
        spec = RSBlockSpec(
            block_index=pkt.block_index,
            total_blocks=pkt.total_blocks,
            data_shards=pkt.data_shards,
            parity_shards=pkt.parity_shards,
            block_data_len=pkt.block_data_len,
        )
        existing_spec = block_specs.get(pkt.block_index)
        if existing_spec is not None and existing_spec != spec:
            raise CorruptedPGNError(
                f"Conflicting metadata in block {pkt.block_index} for file ID {file_id_hex}."
            )
        block_specs[pkt.block_index] = spec

        existing_shard = block_shards[pkt.block_index].get(pkt.shard_index)
        if existing_shard is not None:
            if existing_shard != pkt.shard_data:
                # Conflicting copies mean corruption; treat the shard as damaged/missing.
                block_shards[pkt.block_index].pop(pkt.shard_index, None)
                damaged_games += 1
            continue
        block_shards[pkt.block_index][pkt.shard_index] = pkt.shard_data
        received_keys.append((pkt.block_index, pkt.shard_index))

    # First check unrecoverable or completely missing blocks so the error reports exact shortfall.
    unrecoverable: list[str] = []
    missing_blocks = [b for b in range(1, total_blocks + 1) if b not in block_specs]
    if missing_blocks:
        shown = ", ".join(str(b) for b in missing_blocks[:5])
        extra = f" (+{len(missing_blocks) - 5} more)" if len(missing_blocks) > 5 else ""
        unrecoverable.append(f"block(s) {shown}{extra} are completely missing")

    for b_idx in range(1, total_blocks + 1):
        spec = block_specs.get(b_idx)
        if spec is None:
            continue
        present = len(block_shards[b_idx])
        missing_count = spec.total_shards - present
        if missing_count > spec.parity_shards:
            needed = missing_count - spec.parity_shards
            unrecoverable.append(
                f"block {b_idx} has {present} of {spec.total_shards} games "
                f"(needs at least {spec.data_shards} — {needed} more game(s) needed)"
            )

    if unrecoverable:
        shown_errs = "; ".join(unrecoverable[:5])
        if len(unrecoverable) > 5:
            shown_errs += f"; and {len(unrecoverable) - 5} more block(s)"
        dmg_note = (
            f" {damaged_games} damaged game(s) were detected and treated as missing."
            if damaged_games > 0
            else ""
        )
        raise IncompletePGNError(
            f"Cannot recover file ID {file_id_hex}: {shown_errs}.{dmg_note}"
        )

    # Reconstruct Block 1 first so encrypted CHS3 files fail early on wrong password
    # even when Game 1 itself was missing or damaged.
    block_outputs: dict[int, bytes] = {}
    recovered_data_games = 0
    total_data_games = 0
    total_recovery_games = 0
    total_expected_games = 0
    valid_unique_games = 0
    max_parity = 0

    for b_idx in range(1, total_blocks + 1):
        _check_cancel(cancel_event)
        spec = block_specs[b_idx]
        total_data_games += spec.data_shards
        total_recovery_games += spec.parity_shards
        total_expected_games += spec.total_shards
        valid_unique_games += len(block_shards[b_idx])
        max_parity = max(max_parity, spec.parity_shards)

        block_bytes, rec_count = decode_rs_block(spec, block_shards[b_idx])
        block_outputs[b_idx] = block_bytes
        recovered_data_games += rec_count

        if b_idx == 1 and not early_checked:
            early_checked = verify_early_password_check(block_bytes, password)

    assembled = b"".join(block_outputs[b_idx] for b_idx in range(1, total_blocks + 1))
    missing_games = total_expected_games - valid_unique_games

    # Map valid keys to global 1-based positions for reordered display.
    ordered_positions: list[int] = []
    block_base: dict[int, int] = {}
    cursor = 0
    for b_idx in range(1, total_blocks + 1):
        block_base[b_idx] = cursor
        cursor += block_specs[b_idx].total_shards
    for b_idx, s_idx in received_keys:
        ordered_positions.append(block_base[b_idx] + s_idx + 1)

    info = PacketDecodeInfo(
        file_id=file_id_hex,
        total_games=total_expected_games,
        received_order=ordered_positions,
        reordered=ordered_positions != sorted(ordered_positions),
        recovery_per_block=max_parity,
        total_blocks=total_blocks,
        data_game_count=total_data_games,
        recovery_game_count=total_recovery_games,
        recovered_games=recovered_data_games,
        missing_games=missing_games,
        damaged_games=damaged_games,
    )
    return StreamDecodeResult(
        decoded_bytes=assembled,
        packet_info=info,
        game_count=game_count,
        move_count=total_plies,
        full_moves=total_full_moves,
    )


def _decode_packet_stream(
    handle: io.TextIOBase,
    *,
    password: str | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> StreamDecodeResult:
    """Single-pass streaming decoder supporting CHP4 (RS), CHP3/CHP2/CHP1, and legacy PGNs."""
    # Validate syntax line-by-line in O(1) memory first. If a CHP4 recovery file has a
    # syntax-damaged game, fall back to per-game resilient recovery before failing.
    handle.seek(0)
    try:
        _validate_pgn_lines(handle)
    except (IncompletePGNError, CorruptedPGNError) as syntax_exc:
        rs_result = _try_decode_resilient_rs_stream(
            handle,
            password=password,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        if rs_result is not None:
            return rs_result
        raise syntax_exc

    handle.seek(0)
    first_game = read_game_silent(handle)
    if first_game is None:
        raise IncompletePGNError("PGN contains no chess moves to decode.")
    if first_game.errors:
        rs_result = _try_decode_resilient_rs_stream(
            handle,
            password=password,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        if rs_result is not None:
            return rs_result
        raise CorruptedPGNError(f"Damaged PGN in game 1: {first_game.errors[0]}")

    first_plies = sum(1 for _ in first_game.mainline_moves())
    first_full = (first_plies + 1) // 2

    # Probe game 1: legacy continuous multi-game PGNs fail single-game decoding
    # with IncompletePGNError, signaling us to fall back cleanly.
    try:
        first_raw = decode_single_game_obj(first_game, game_number=1)
    except (IncompletePGNError, CorruptedPGNError):
        rs_result = _try_decode_resilient_rs_stream(
            handle,
            password=password,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        if rs_result is not None:
            return rs_result
        handle.seek(0)
        legacy_text = handle.read()
        legacy_bytes = decode_pgn(legacy_text)
        g_count, m_count, f_count = _count_stats_stream(io.StringIO(legacy_text))
        return StreamDecodeResult(
            decoded_bytes=legacy_bytes,
            packet_info=None,
            game_count=g_count,
            move_count=m_count,
            full_moves=f_count,
        )

    if first_raw.startswith(RS_PACKET_MAGIC):
        rs_result = _try_decode_resilient_rs_stream(
            handle,
            password=password,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        if rs_result is not None:
            return rs_result

    first_packet = _parse_packet(first_raw)
    if first_packet is None:
        # Game 1 might be damaged (flipped moves scrambling magic) in a CHP4 file.
        rs_result = _try_decode_resilient_rs_stream(
            handle,
            password=password,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        if rs_result is not None:
            return rs_result
        handle.seek(0)
        legacy_text = handle.read()
        legacy_bytes = decode_pgn(legacy_text)
        g_count, m_count, f_count = _count_stats_stream(io.StringIO(legacy_text))
        return StreamDecodeResult(
            decoded_bytes=legacy_bytes,
            packet_info=None,
            game_count=g_count,
            move_count=m_count,
            full_moves=f_count,
        )

    # Early password verification: if Game 1 carries a CHS3 header, verify before
    # spawning workers or decoding Games 2..N.
    early_checked = False
    if first_packet.game_index == 1:
        early_checked = verify_early_password_check(first_packet.chunk, password)

    packets: list[_ParsedPacket] = [first_packet]
    non_packet_positions: list[int] = []
    game_count = 1
    total_plies = first_plies
    total_full_moves = first_full

    if progress_cb is not None:
        progress_cb(1, first_packet.total_games)

    if _should_parallelize(first_packet.total_games):
        # Parallel decode path for large multi-game CHP3/CHP2/CHP1 files.
        block_iter = _iter_pgn_game_blocks(handle)
        game_idx = 1
        batch: list[tuple[int, str]] = []
        batches: list[list[tuple[int, str]]] = []
        for raw_block in block_iter:
            _check_cancel(cancel_event)
            if not raw_block.strip():
                continue
            game_idx += 1
            batch.append((game_idx, raw_block))
            if len(batch) >= _BATCH_SIZE:
                batches.append(batch)
                batch = []
        if batch:
            batches.append(batch)

        game_count = game_idx
        est_total = max(first_packet.total_games, game_count)
        completed = 1

        if batches:
            executor = ProcessPoolExecutor(max_workers=_worker_count())
            error_msg: str | None = None
            early_auth_error: Exception | None = None
            try:
                futures = {executor.submit(_decode_block_batch, b) for b in batches}
                while futures:
                    _check_cancel(cancel_event)
                    done_set, futures = wait(
                        futures, timeout=0.25, return_when=FIRST_COMPLETED
                    )
                    for fut in done_set:
                        for gnum, raw, plies, full_moves, err in fut.result():
                            if err is not None:
                                error_msg = err
                                break
                            total_plies += plies
                            total_full_moves += full_moves
                            parsed = _parse_packet(raw) if raw is not None else None
                            if parsed is None:
                                non_packet_positions.append(gnum)
                            else:
                                if not early_checked and parsed.game_index == 1:
                                    try:
                                        early_checked = verify_early_password_check(
                                            parsed.chunk, password
                                        )
                                    except Exception as auth_exc:
                                        early_auth_error = auth_exc
                                        break
                                packets.append(parsed)
                            completed += 1
                        if error_msg is not None or early_auth_error is not None:
                            break
                        if progress_cb is not None:
                            progress_cb(completed, est_total)
                    if error_msg is not None or early_auth_error is not None:
                        break
            finally:
                executor.shutdown(
                    wait=not (
                        error_msg is not None
                        or early_auth_error is not None
                        or (cancel_event and cancel_event.is_set())
                    ),
                    cancel_futures=True,
                )
            if early_auth_error is not None:
                raise early_auth_error
            if error_msg is not None:
                raise CorruptedPGNError(error_msg)
    else:
        while True:
            _check_cancel(cancel_event)
            game = read_game_silent(handle)
            if game is None:
                break
            game_count += 1
            if game.errors:
                raise CorruptedPGNError(
                    f"Damaged PGN in game {game_count}: {game.errors[0]}"
                )

            plies = sum(1 for _ in game.mainline_moves())
            total_plies += plies
            total_full_moves += (plies + 1) // 2

            try:
                raw = decode_single_game_obj(game, game_number=game_count)
            except (IncompletePGNError, CorruptedPGNError) as exc:
                raise CorruptedPGNError(
                    f"Game {game_count} is damaged or does not match the multi-game format: {exc}"
                ) from exc

            parsed = _parse_packet(raw)
            if parsed is None:
                non_packet_positions.append(game_count)
            else:
                if not early_checked and parsed.game_index == 1:
                    early_checked = verify_early_password_check(parsed.chunk, password)
                packets.append(parsed)

            if progress_cb is not None and (
                game_count % 16 == 0 or game_count >= first_packet.total_games
            ):
                progress_cb(game_count, max(first_packet.total_games, game_count))

    if non_packet_positions:
        bad_list = ", ".join(str(p) for p in non_packet_positions)
        raise CorruptedPGNError(
            f"Game(s) {bad_list} do not belong to file ID {first_packet.file_id}."
        )

    by_file: dict[str, list[_ParsedPacket]] = defaultdict(list)
    for packet in packets:
        by_file[packet.file_id].append(packet)

    if len(by_file) > 1:
        summary_parts = []
        for fid, items in by_file.items():
            nums = ", ".join(str(i) for i in sorted({p.game_index for p in items}))
            summary_parts.append(f"file {fid} (game(s) {nums})")
        raise CorruptedPGNError(
            "Games belong to different files: "
            + "; ".join(summary_parts)
            + ". Please paste games from only one file."
        )

    file_id_hex, file_packets = next(iter(by_file.items()))
    totals = {p.total_games for p in file_packets}
    if len(totals) > 1:
        raise CorruptedPGNError(
            f"Conflicting total game counts for file ID {file_id_hex}: {sorted(totals)}."
        )
    total_games = next(iter(totals))

    by_index: dict[int, bytes] = {}
    received_order: list[int] = []
    for packet in file_packets:
        existing = by_index.get(packet.game_index)
        if existing is not None:
            if existing != packet.chunk:
                raise CorruptedPGNError(
                    f"Conflicting copies of game {packet.game_index} for file ID {file_id_hex}."
                )
            continue
        by_index[packet.game_index] = packet.chunk
        received_order.append(packet.game_index)

    missing = [i for i in range(1, total_games + 1) if i not in by_index]
    if missing:
        missing_str = ", ".join(str(i) for i in missing)
        raise IncompletePGNError(
            f"Missing game(s) {missing_str} of {total_games} for file ID {file_id_hex}."
        )

    assembled = b"".join(by_index[i] for i in range(1, total_games + 1))
    info = PacketDecodeInfo(
        file_id=file_id_hex,
        total_games=total_games,
        received_order=received_order,
        reordered=received_order != list(range(1, total_games + 1)),
    )
    return StreamDecodeResult(
        decoded_bytes=assembled,
        packet_info=info,
        game_count=game_count,
        move_count=total_plies,
        full_moves=total_full_moves,
    )


def _count_stats_stream(handle: io.TextIOBase) -> tuple[int, int, int]:
    game_count = 0
    move_count = 0
    full_moves = 0
    while (game := read_game_silent(handle)) is not None:
        game_count += 1
        plies = sum(1 for _ in game.mainline_moves())
        move_count += plies
        full_moves += (plies + 1) // 2
    return game_count, move_count, full_moves


def decode_packet_file(
    pgn_path: Path,
    *,
    password: str | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> StreamDecodeResult:
    """Decode a PGN file on disk in a single streaming pass with progress/cancel."""
    with pgn_path.open("r", encoding="utf-8-sig") as handle:
        return _decode_packet_stream(
            handle,
            password=password,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )


def decode_packet_pgn(
    pgn_text: str, *, password: str | None = None
) -> tuple[bytes, PacketDecodeInfo | None]:
    """Decode CHP3/CHP2/CHP1 packet games in any order, or fall back to legacy multi-game PGNs."""
    if not isinstance(pgn_text, str):
        raise TypeError(f"Expected PGN text as str, got {type(pgn_text).__name__}.")
    if not pgn_text.strip():
        raise IncompletePGNError("PGN text is empty.")

    res = _decode_packet_stream(io.StringIO(pgn_text), password=password)
    return res.decoded_bytes, res.packet_info
