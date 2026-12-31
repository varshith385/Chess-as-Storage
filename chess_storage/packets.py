"""Self-contained per-game packet framing (CHP2/CHP1) stored inside chess moves."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import io
import math
import os

from .codec import (
    CorruptedPGNError,
    IncompletePGNError,
    _validate_pgn_syntax,
    decode_pgn,
    encode_bytes_single_game,
    read_game_silent,
)

# CHP1 (12-byte header) is kept read-only for backward compatibility.
# CHP2 adds a 1-byte per-game attempt nonce so a rare early checkmate/draw
# only retries that single game instead of re-encoding every game in the file.
LEGACY_PACKET_MAGIC = b"CHP1"
PACKET_MAGIC = b"CHP2"
_FILE_ID_BYTES = 4
_INDEX_BYTES = 2
_TOTAL_BYTES = 2
_ATTEMPT_BYTES = 1
_LEGACY_HEADER_BYTES = len(LEGACY_PACKET_MAGIC) + _FILE_ID_BYTES + _INDEX_BYTES + _TOTAL_BYTES
PACKET_HEADER_BYTES = _LEGACY_HEADER_BYTES + _ATTEMPT_BYTES

# Typical random games fit ~200+ bytes; 160 keeps almost every game in 1–2 attempts.
DEFAULT_TARGET_CHUNK_BYTES = 160
_MAX_GAMES = (1 << (_TOTAL_BYTES * 8)) - 1
_MAX_ATTEMPTS_PER_GAME = 256
_MAX_SPLIT_RETRIES = 16


@dataclass(frozen=True)
class PacketDecodeInfo:
    file_id: str
    total_games: int
    received_order: list[int]
    reordered: bool


@dataclass(frozen=True)
class _ParsedPacket:
    file_id: str
    game_index: int
    total_games: int
    chunk: bytes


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
        header_len = PACKET_HEADER_BYTES
    elif raw.startswith(LEGACY_PACKET_MAGIC) and len(raw) >= _LEGACY_HEADER_BYTES:
        header_len = _LEGACY_HEADER_BYTES
    else:
        return None

    offset = len(PACKET_MAGIC)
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


def _split_pgn_blocks(pgn_text: str) -> list[str]:
    stream = io.StringIO(pgn_text)
    blocks: list[str] = []
    game_number = 0
    while (game := read_game_silent(stream)) is not None:
        game_number += 1
        if game.errors:
            raise CorruptedPGNError(
                f"Damaged PGN in game {game_number}: {game.errors[0]}"
            )
        blocks.append(str(game))
    return blocks


def _encode_single_chunk(
    fid: bytes, game_index: int, total_games: int, chunk: bytes
) -> str | None:
    prefix = (
        PACKET_MAGIC
        + fid
        + game_index.to_bytes(_INDEX_BYTES, "big")
        + total_games.to_bytes(_TOTAL_BYTES, "big")
    )
    for attempt in range(_MAX_ATTEMPTS_PER_GAME):
        packet = prefix + attempt.to_bytes(_ATTEMPT_BYTES, "big") + chunk
        single_pgn = encode_bytes_single_game(packet)
        if single_pgn is not None:
            # Set Round header for readability only; decoder reads game_index from moves.
            return single_pgn.replace('[Round "1"]', f'[Round "{game_index}"]', 1)
    return None


def encode_to_packet_pgn(
    envelope_bytes: bytes,
    *,
    file_id: bytes | None = None,
    target_chunk_bytes: int = DEFAULT_TARGET_CHUNK_BYTES,
) -> tuple[str, list[str], str]:
    """Split envelope bytes into self-contained single-game CHP2 PGNs in O(N) time."""
    if file_id is None:
        fid = os.urandom(_FILE_ID_BYTES)
    elif len(file_id) == _FILE_ID_BYTES:
        fid = file_id
    else:
        raise ValueError(f"file_id must be exactly {_FILE_ID_BYTES} bytes.")

    total_games = max(1, math.ceil(len(envelope_bytes) / max(1, target_chunk_bytes)))

    for _ in range(_MAX_SPLIT_RETRIES):
        if total_games > _MAX_GAMES:
            raise CorruptedPGNError("Payload requires too many games to encode.")

        chunks = _split_even(envelope_bytes, total_games)
        game_pgns: list[str] = []
        failed_chunk = False

        for game_index, chunk in enumerate(chunks, start=1):
            single_pgn = _encode_single_chunk(fid, game_index, total_games, chunk)
            if single_pgn is None:
                failed_chunk = True
                break
            game_pgns.append(single_pgn)

        if not failed_chunk:
            return "\n\n".join(game_pgns) + "\n", game_pgns, fid.hex()

        # Fallback only if all 256 per-game attempts overflowed: shrink chunks slightly.
        total_games = max(total_games + 1, math.ceil(total_games * 1.25))

    raise CorruptedPGNError("Could not pack payload into single-game packets.")


def decode_packet_pgn(pgn_text: str) -> tuple[bytes, PacketDecodeInfo | None]:
    """Decode CHP2/CHP1 packet games in any order, or fall back to legacy multi-game PGNs."""
    if not isinstance(pgn_text, str):
        raise TypeError(f"Expected PGN text as str, got {type(pgn_text).__name__}.")
    if not pgn_text.strip():
        raise IncompletePGNError("PGN text is empty.")

    _validate_pgn_syntax(pgn_text)
    blocks = _split_pgn_blocks(pgn_text)
    if not blocks:
        raise IncompletePGNError("PGN contains no chess moves to decode.")

    # Probe the first game: legacy continuous multi-game PGNs fail single-game
    # decoding with IncompletePGNError, signaling us to fall back cleanly.
    try:
        first_raw = decode_pgn(blocks[0])
    except IncompletePGNError:
        return decode_pgn(pgn_text), None

    first_packet = _parse_packet(first_raw)
    if first_packet is None:
        return decode_pgn(pgn_text), None

    packets_with_pos: list[tuple[int, _ParsedPacket]] = [(1, first_packet)]
    non_packet_positions: list[int] = []

    for pos, block in enumerate(blocks[1:], start=2):
        try:
            raw = decode_pgn(block)
        except (IncompletePGNError, CorruptedPGNError) as exc:
            raise CorruptedPGNError(
                f"Game {pos} is damaged or does not match the multi-game format: {exc}"
            ) from exc

        parsed = _parse_packet(raw)
        if parsed is None:
            non_packet_positions.append(pos)
        else:
            packets_with_pos.append((pos, parsed))

    if non_packet_positions:
        bad_list = ", ".join(str(p) for p in non_packet_positions)
        raise CorruptedPGNError(
            f"Game(s) {bad_list} do not belong to file ID {first_packet.file_id}."
        )

    by_file: dict[str, list[_ParsedPacket]] = defaultdict(list)
    for _, packet in packets_with_pos:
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

    file_id_hex, packets = next(iter(by_file.items()))
    totals = {p.total_games for p in packets}
    if len(totals) > 1:
        raise CorruptedPGNError(
            f"Conflicting total game counts for file ID {file_id_hex}: {sorted(totals)}."
        )
    total_games = next(iter(totals))

    by_index: dict[int, bytes] = {}
    received_order: list[int] = []
    for packet in packets:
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
    return assembled, info
