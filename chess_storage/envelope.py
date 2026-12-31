"""Versioned metadata envelope stored inside the encoded bytes, plus PGN statistics."""

from __future__ import annotations

from dataclasses import dataclass
import io
import json
from pathlib import PurePosixPath, PureWindowsPath
import re
import zlib

import chess.pgn

from .codec import CorruptedPGNError

# CHS1 is kept read-only for backward compatibility; CHS2 adds compression metadata.
LEGACY_ENVELOPE_MAGIC = b"CHS1"
ENVELOPE_MAGIC = b"CHS2"
_META_LENGTH_BYTES = 4
_HEADER_BYTES = len(ENVELOPE_MAGIC) + _META_LENGTH_BYTES

# Protects the decoder against zip/zlib decompression bombs.
MAX_DECOMPRESSED_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class EnvelopeData:
    kind: str  # "text" or "file"
    filename: str
    content_type: str
    data: bytes
    has_envelope: bool
    compressed: bool = False
    stored_size: int = 0
    envelope_version: int = 0


@dataclass(frozen=True)
class WrappedEnvelope:
    bytes_data: bytes
    compressed: bool
    stored_size: int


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


def _decompress_safely(body: bytes) -> bytes:
    decompressor = zlib.decompressobj()
    try:
        decompressed = decompressor.decompress(body, MAX_DECOMPRESSED_BYTES + 1)
    except zlib.error as exc:
        raise CorruptedPGNError(
            "Compressed data inside the PGN is corrupted and could not be decompressed."
        ) from exc

    if len(decompressed) > MAX_DECOMPRESSED_BYTES or decompressor.unconsumed_tail:
        raise CorruptedPGNError(
            "Decompressed data exceeds the safety limit and was rejected."
        )
    if not decompressor.eof:
        raise CorruptedPGNError(
            "Compressed data inside the PGN is truncated or incomplete."
        )
    return decompressed


def wrap_payload_with_info(
    *,
    kind: str,
    filename: str,
    content_type: str,
    data: bytes,
) -> WrappedEnvelope:
    """Pack metadata and optionally compress payload (only if strictly smaller)."""
    if kind not in ("text", "file"):
        raise ValueError(f"Unsupported payload kind: {kind!r}.")

    safe_name = sanitize_filename(
        filename, default="message.txt" if kind == "text" else "file.bin"
    )
    safe_type = (
        (content_type or "application/octet-stream").strip()
        or "application/octet-stream"
    )

    candidate = zlib.compress(data, level=9)
    if len(candidate) < len(data):
        body = candidate
        compressed = True
    else:
        body = data
        compressed = False

    metadata = json.dumps(
        {
            "kind": kind,
            "filename": safe_name,
            "content_type": safe_type,
            "compressed": compressed,
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")

    wrapped = (
        ENVELOPE_MAGIC
        + len(metadata).to_bytes(_META_LENGTH_BYTES, "big")
        + metadata
        + body
    )
    return WrappedEnvelope(bytes_data=wrapped, compressed=compressed, stored_size=len(body))


def wrap_payload(
    *,
    kind: str,
    filename: str,
    content_type: str,
    data: bytes,
) -> bytes:
    """Backward-compatible helper returning only the wrapped bytes."""
    return wrap_payload_with_info(
        kind=kind,
        filename=filename,
        content_type=content_type,
        data=data,
    ).bytes_data


def _parse_envelope_header(
    decoded_bytes: bytes, magic: bytes
) -> tuple[dict[str, object], bytes] | None:
    if not decoded_bytes.startswith(magic) or len(decoded_bytes) < _HEADER_BYTES:
        return None
    meta_len = int.from_bytes(decoded_bytes[len(magic) : _HEADER_BYTES], "big")
    meta_end = _HEADER_BYTES + meta_len
    if meta_end > len(decoded_bytes):
        return None
    try:
        parsed = json.loads(decoded_bytes[_HEADER_BYTES:meta_end].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if (
        not isinstance(parsed, dict)
        or parsed.get("kind") not in ("text", "file")
        or not isinstance(parsed.get("filename"), str)
        or not isinstance(parsed.get("content_type"), str)
    ):
        return None
    return parsed, decoded_bytes[meta_end:]


def unwrap_payload(decoded_bytes: bytes) -> EnvelopeData:
    """Extract metadata from CHS2 or legacy CHS1 envelopes, or fall back to raw."""
    parsed_v2 = _parse_envelope_header(decoded_bytes, ENVELOPE_MAGIC)
    if parsed_v2 is not None:
        meta, body = parsed_v2
        compressed = bool(meta.get("compressed", False))
        stored_size = len(body)
        if compressed:
            if not isinstance(meta.get("compressed"), bool):
                raise CorruptedPGNError("Invalid compression flag in envelope metadata.")
            payload = _decompress_safely(body)
        else:
            payload = body

        kind = str(meta["kind"])
        default_name = "message.txt" if kind == "text" else "file.bin"
        return EnvelopeData(
            kind=kind,
            filename=sanitize_filename(str(meta["filename"]), default=default_name),
            content_type=str(meta["content_type"]) or "application/octet-stream",
            data=payload,
            has_envelope=True,
            compressed=compressed,
            stored_size=stored_size,
            envelope_version=2,
        )

    parsed_v1 = _parse_envelope_header(decoded_bytes, LEGACY_ENVELOPE_MAGIC)
    if parsed_v1 is not None:
        meta, body = parsed_v1
        kind = str(meta["kind"])
        default_name = "message.txt" if kind == "text" else "file.bin"
        return EnvelopeData(
            kind=kind,
            filename=sanitize_filename(str(meta["filename"]), default=default_name),
            content_type=str(meta["content_type"]) or "application/octet-stream",
            data=body,
            has_envelope=True,
            compressed=False,
            stored_size=len(body),
            envelope_version=1,
        )

    if is_previewable_utf8(decoded_bytes):
        return EnvelopeData(
            kind="text",
            filename="decoded.txt",
            content_type="text/plain; charset=utf-8",
            data=decoded_bytes,
            has_envelope=False,
            compressed=False,
            stored_size=len(decoded_bytes),
            envelope_version=0,
        )

    return EnvelopeData(
        kind="file",
        filename="decoded.bin",
        content_type="application/octet-stream",
        data=decoded_bytes,
        has_envelope=False,
        compressed=False,
        stored_size=len(decoded_bytes),
        envelope_version=0,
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
