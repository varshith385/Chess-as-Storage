"""Metadata envelope stored inside the encoded bytes, plus PGN statistics."""

from __future__ import annotations

from dataclasses import dataclass
import io
import json
from pathlib import PurePosixPath, PureWindowsPath
import re

import chess.pgn

# Fixed prefix so the decoder can tell wrapped payloads (with filename/MIME
# stored inside the bitstream) apart from raw Step 1 encode_bytes() outputs.
ENVELOPE_MAGIC = b"CHS1"
_META_LENGTH_BYTES = 4
_HEADER_BYTES = len(ENVELOPE_MAGIC) + _META_LENGTH_BYTES


@dataclass(frozen=True)
class EnvelopeData:
    kind: str  # "text" or "file"
    filename: str
    content_type: str
    data: bytes
    has_envelope: bool


@dataclass(frozen=True)
class PgnStats:
    original_size: int
    pgn_size: int
    expansion_ratio: float | None
    move_count: int
    full_moves: int
    game_count: int

    def to_dict(self) -> dict[str, int | float | None]:
        return {
            "original_size": self.original_size,
            "pgn_size": self.pgn_size,
            "expansion_ratio": self.expansion_ratio,
            "move_count": self.move_count,
            "full_moves": self.full_moves,
            "game_count": self.game_count,
        }


def sanitize_filename(filename: str, default: str = "file.bin") -> str:
    """Strip any directory components and unsafe characters from a filename."""
    # Handle both Windows and POSIX paths regardless of host OS.
    name = PureWindowsPath(filename).name
    name = PurePosixPath(name).name
    name = re.sub(r'[\x00-\x1f\x7f"\\/:*?<>|]+', "_", name).strip(" .")
    return name[:200] if name else default


def is_previewable_utf8(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def wrap_payload(
    *,
    kind: str,
    filename: str,
    content_type: str,
    data: bytes,
) -> bytes:
    """Pack file/text metadata inside the bytes passed to encode_bytes()."""
    if kind not in ("text", "file"):
        raise ValueError(f"Unsupported payload kind: {kind!r}.")

    safe_name = sanitize_filename(
        filename, default="message.txt" if kind == "text" else "file.bin"
    )
    safe_type = (content_type or "application/octet-stream").strip() or "application/octet-stream"

    metadata = json.dumps(
        {
            "kind": kind,
            "filename": safe_name,
            "content_type": safe_type,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")

    return (
        ENVELOPE_MAGIC
        + len(metadata).to_bytes(_META_LENGTH_BYTES, "big")
        + metadata
        + data
    )


def unwrap_payload(decoded_bytes: bytes) -> EnvelopeData:
    """Extract embedded metadata if present, else fall back to raw payload."""
    if decoded_bytes.startswith(ENVELOPE_MAGIC) and len(decoded_bytes) >= _HEADER_BYTES:
        meta_len = int.from_bytes(
            decoded_bytes[len(ENVELOPE_MAGIC) : _HEADER_BYTES], "big"
        )
        meta_end = _HEADER_BYTES + meta_len
        if meta_end <= len(decoded_bytes):
            try:
                parsed = json.loads(decoded_bytes[_HEADER_BYTES:meta_end].decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = None

            if (
                isinstance(parsed, dict)
                and parsed.get("kind") in ("text", "file")
                and isinstance(parsed.get("filename"), str)
                and isinstance(parsed.get("content_type"), str)
            ):
                kind = parsed["kind"]
                default_name = "message.txt" if kind == "text" else "file.bin"
                return EnvelopeData(
                    kind=kind,
                    filename=sanitize_filename(parsed["filename"], default=default_name),
                    content_type=parsed["content_type"] or "application/octet-stream",
                    data=decoded_bytes[meta_end:],
                    has_envelope=True,
                )

    # Graceful fallback for PGNs produced directly by chess_storage.encode_bytes().
    if is_previewable_utf8(decoded_bytes):
        return EnvelopeData(
            kind="text",
            filename="decoded.txt",
            content_type="text/plain; charset=utf-8",
            data=decoded_bytes,
            has_envelope=False,
        )

    return EnvelopeData(
        kind="file",
        filename="decoded.bin",
        content_type="application/octet-stream",
        data=decoded_bytes,
        has_envelope=False,
    )


def inspect_pgn(pgn_text: str, *, original_size: int) -> PgnStats:
    """Count games, plies, full moves, and byte expansion ratio for a PGN."""
    stream = io.StringIO(pgn_text)
    game_count = 0
    move_count = 0
    full_moves = 0

    while (game := chess.pgn.read_game(stream)) is not None:
        game_count += 1
        plies = sum(1 for _ in game.mainline_moves())
        move_count += plies
        full_moves += (plies + 1) // 2

    pgn_size = len(pgn_text.encode("utf-8"))
    expansion_ratio = round(pgn_size / original_size, 2) if original_size > 0 else None

    return PgnStats(
        original_size=original_size,
        pgn_size=pgn_size,
        expansion_ratio=expansion_ratio,
        move_count=move_count,
        full_moves=full_moves,
        game_count=game_count,
    )
