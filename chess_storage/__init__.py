"""Core package for encoding raw bytes as legal chess PGN games and back."""

from .codec import (
    LENGTH_PREFIX_BYTES,
    ChessStorageError,
    CorruptedPGNError,
    IncompletePGNError,
    decode_pgn,
    encode_bytes,
)

__all__ = [
    "LENGTH_PREFIX_BYTES",
    "ChessStorageError",
    "CorruptedPGNError",
    "IncompletePGNError",
    "encode_bytes",
    "decode_pgn",
]
