"""Versioned metadata envelope stored inside the encoded bytes, plus PGN statistics."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import hmac
import io
import json
import os
from pathlib import PurePosixPath, PureWindowsPath
import re
import zlib

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .codec import ChessStorageError, CorruptedPGNError, read_game_silent

# CHS1: legacy metadata envelope (read-only).
# CHS2: adds compression, checksum, and JSON-header encryption (read-only for encryption).
# CHS3: compact 53-byte binary outer encrypted header with a keyed 16-byte pw_check
#       so it ALWAYS fits inside Game 1 and rejects wrong passwords immediately.
LEGACY_ENVELOPE_MAGIC = b"CHS1"
ENVELOPE_MAGIC = b"CHS2"
ENCRYPTED_V3_MAGIC = b"CHS3"
_META_LENGTH_BYTES = 4
_HEADER_BYTES = len(ENVELOPE_MAGIC) + _META_LENGTH_BYTES

def _env_positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = int(raw.strip())
    if value < 1:
        raise ValueError(f"{name} must be a positive integer (got {raw!r}).")
    return value


# 32 MB covers ~10.7x compression on a 3 MB upload while bounding bomb amplification.
MAX_DECOMPRESSED_BYTES = _env_positive_int(
    "CHESS_STORAGE_MAX_DECOMPRESSED_BYTES", 32 * 1024 * 1024
)

# OWASP-recommended iteration count for PBKDF2-HMAC-SHA256.
_KDF_NAME = "pbkdf2-sha256"
_KDF_ID_PBKDF2_SHA256 = 1
_KDF_ITERATIONS = 600_000
_MIN_KDF_ITERATIONS = 10_000
_MAX_KDF_ITERATIONS = 1_000_000
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 1024
_SALT_BYTES = 16
_NONCE_BYTES = 12
_PW_CHECK_BYTES = 16
_PW_CHECK_LABEL = b"chess-storage-pw-check-v1"
# magic(4) + kdf_id(1) + iters(4) + salt(16) + nonce(12) + pw_check(16) = 53 bytes
ENCRYPTED_V3_HEADER_BYTES = 4 + 1 + 4 + _SALT_BYTES + _NONCE_BYTES + _PW_CHECK_BYTES

_MAX_CONTENT_TYPE_LEN = 128
_CONTENT_TYPE_RE = re.compile(
    r"^[a-zA-Z0-9][a-zA-Z0-9!#$&^_.+-]{0,63}/[a-zA-Z0-9][a-zA-Z0-9!#$&^_.+-]{0,63}"
    r"(?:\s*;\s*charset=[a-zA-Z0-9._-]{1,32})?$"
)


class PasswordRequiredError(ChessStorageError):
    """Raised when decoding an encrypted PGN without supplying a password."""


class DecryptionError(ChessStorageError):
    """Raised when decryption fails due to a wrong password or tampered data."""


@dataclass(frozen=True)
class EnvelopeData:
    kind: str  # "text" or "file"
    filename: str
    content_type: str
    data: bytes
    has_envelope: bool
    compressed: bool = False
    encrypted: bool = False
    checksum_verified: bool = False
    sha256: str | None = None
    stored_size: int = 0
    envelope_version: int = 0


@dataclass(frozen=True)
class WrappedEnvelope:
    bytes_data: bytes
    compressed: bool
    encrypted: bool
    sha256: str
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


def sanitize_content_type(content_type: str) -> str:
    """Validate and bound MIME type metadata to a safe type/subtype token."""
    cleaned = (content_type or "").strip()
    if not cleaned or len(cleaned) > _MAX_CONTENT_TYPE_LEN:
        return "application/octet-stream"
    if not _CONTENT_TYPE_RE.match(cleaned):
        return "application/octet-stream"
    return cleaned


def is_previewable_utf8(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _validate_password_length(password: str) -> bytes:
    pw_bytes = password.encode("utf-8")
    if len(pw_bytes) > MAX_PASSWORD_BYTES:
        raise ChessStorageError(
            f"Password is too long ({len(pw_bytes)} bytes). Maximum is {MAX_PASSWORD_BYTES} bytes."
        )
    return pw_bytes


def _derive_key(password: str, salt: bytes, iterations: int, length: int = 32) -> bytes:
    pw_bytes = _validate_password_length(password)
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=length,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(pw_bytes)


def _compute_pw_check(check_key: bytes) -> bytes:
    # Separate key from AES-GCM encryption key for clean domain separation.
    return hmac.new(check_key, _PW_CHECK_LABEL, hashlib.sha256).digest()[:_PW_CHECK_BYTES]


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


def _build_envelope_bytes(meta: dict[str, object], body: bytes) -> tuple[bytes, bytes]:
    meta_bytes = json.dumps(meta, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    envelope = (
        ENVELOPE_MAGIC
        + len(meta_bytes).to_bytes(_META_LENGTH_BYTES, "big")
        + meta_bytes
        + body
    )
    return envelope, meta_bytes


def _parse_v3_header(
    data: bytes,
) -> tuple[int, int, bytes, bytes, bytes, bytes] | None:
    if not data.startswith(ENCRYPTED_V3_MAGIC) or len(data) < ENCRYPTED_V3_HEADER_BYTES:
        return None
    offset = len(ENCRYPTED_V3_MAGIC)
    kdf_id = data[offset]
    offset += 1
    iterations = int.from_bytes(data[offset : offset + 4], "big")
    offset += 4
    salt = data[offset : offset + _SALT_BYTES]
    offset += _SALT_BYTES
    nonce = data[offset : offset + _NONCE_BYTES]
    offset += _NONCE_BYTES
    pw_check = data[offset : offset + _PW_CHECK_BYTES]
    header_bytes = data[:ENCRYPTED_V3_HEADER_BYTES]
    return kdf_id, iterations, salt, nonce, pw_check, header_bytes


def verify_early_password_check(chunk: bytes, password: str | None) -> bool:
    """Check password against a CHS3 header inside Game 1 before decoding all games.

    Returns True if chunk contains a verified CHS3 header, False if it is not CHS3.
    Raises PasswordRequiredError or DecryptionError on missing/wrong password.
    """
    parsed = _parse_v3_header(chunk)
    if parsed is None:
        return False

    kdf_id, iterations, salt, _nonce, expected_check, _header = parsed
    if not password:
        raise PasswordRequiredError(
            "This PGN is password-protected. Enter the password to decode it."
        )
    if kdf_id != _KDF_ID_PBKDF2_SHA256:
        raise CorruptedPGNError(f"Unsupported encryption KDF ID: {kdf_id}.")
    if not (_MIN_KDF_ITERATIONS <= iterations <= _MAX_KDF_ITERATIONS):
        raise CorruptedPGNError("Invalid key derivation iteration count in PGN metadata.")

    derived = _derive_key(password, salt, iterations, length=64)
    check_key = derived[32:]
    actual_check = _compute_pw_check(check_key)
    if not hmac.compare_digest(actual_check, expected_check):
        raise DecryptionError(
            "Wrong password or the encrypted data was modified."
        )
    return True


def wrap_payload_with_info(
    *,
    kind: str,
    filename: str,
    content_type: str,
    data: bytes,
    password: str | None = None,
) -> WrappedEnvelope:
    """Pack metadata, optionally compress (if smaller), and optionally encrypt (CHS3)."""
    if kind not in ("text", "file"):
        raise ValueError(f"Unsupported payload kind: {kind!r}.")

    safe_name = sanitize_filename(
        filename, default="message.txt" if kind == "text" else "file.bin"
    )
    safe_type = sanitize_content_type(content_type)

    if password:
        _validate_password_length(password)

    checksum = hashlib.sha256(data).hexdigest()

    # Always compress BEFORE encrypting, because ciphertext is incompressible.
    candidate = zlib.compress(data, level=9)
    if len(candidate) < len(data):
        body = candidate
        compressed = True
    else:
        body = data
        compressed = False

    inner_envelope, _ = _build_envelope_bytes(
        {
            "kind": kind,
            "filename": safe_name,
            "content_type": safe_type,
            "compressed": compressed,
            "sha256": checksum,
        },
        body,
    )

    if not password:
        return WrappedEnvelope(
            bytes_data=inner_envelope,
            compressed=compressed,
            encrypted=False,
            sha256=checksum,
            stored_size=len(body),
        )

    # Derive 64 bytes: first 32 for AES-256-GCM, last 32 for the Game 1 password verifier.
    salt = os.urandom(_SALT_BYTES)
    nonce = os.urandom(_NONCE_BYTES)
    derived = _derive_key(password, salt, _KDF_ITERATIONS, length=64)
    enc_key, check_key = derived[:32], derived[32:]
    pw_check = _compute_pw_check(check_key)

    header = (
        ENCRYPTED_V3_MAGIC
        + bytes([_KDF_ID_PBKDF2_SHA256])
        + _KDF_ITERATIONS.to_bytes(4, "big")
        + salt
        + nonce
        + pw_check
    )
    # Bind the entire 53-byte CHS3 header (including pw_check) as AES-GCM AAD.
    ciphertext = AESGCM(enc_key).encrypt(nonce, inner_envelope, header)
    return WrappedEnvelope(
        bytes_data=header + ciphertext,
        compressed=compressed,
        encrypted=True,
        sha256=checksum,
        stored_size=len(ciphertext),
    )


def wrap_payload(
    *,
    kind: str,
    filename: str,
    content_type: str,
    data: bytes,
    password: str | None = None,
) -> bytes:
    """Backward-compatible helper returning only the wrapped bytes."""
    return wrap_payload_with_info(
        kind=kind,
        filename=filename,
        content_type=content_type,
        data=data,
        password=password,
    ).bytes_data


def _parse_raw_envelope(
    decoded_bytes: bytes, magic: bytes
) -> tuple[dict[str, object], bytes, bytes] | None:
    if not decoded_bytes.startswith(magic) or len(decoded_bytes) < _HEADER_BYTES:
        return None
    meta_len = int.from_bytes(decoded_bytes[len(magic) : _HEADER_BYTES], "big")
    meta_end = _HEADER_BYTES + meta_len
    if meta_end > len(decoded_bytes):
        return None
    meta_bytes = decoded_bytes[_HEADER_BYTES:meta_end]
    try:
        parsed = json.loads(meta_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(parsed, dict):
        return None
    return parsed, meta_bytes, decoded_bytes[meta_end:]


def _decrypt_v3_envelope(decoded_bytes: bytes, password: str | None) -> tuple[bytes, int]:
    parsed = _parse_v3_header(decoded_bytes)
    if parsed is None:
        raise CorruptedPGNError("Encrypted CHS3 header is truncated or malformed.")
    kdf_id, iterations, salt, nonce, expected_check, header = parsed
    ciphertext = decoded_bytes[ENCRYPTED_V3_HEADER_BYTES:]

    if not password:
        raise PasswordRequiredError(
            "This PGN is password-protected. Enter the password to decode it."
        )
    if kdf_id != _KDF_ID_PBKDF2_SHA256:
        raise CorruptedPGNError(f"Unsupported encryption KDF ID: {kdf_id}.")
    if not (_MIN_KDF_ITERATIONS <= iterations <= _MAX_KDF_ITERATIONS):
        raise CorruptedPGNError("Invalid key derivation iteration count in PGN metadata.")

    derived = _derive_key(password, salt, iterations, length=64)
    enc_key, check_key = derived[:32], derived[32:]
    if not hmac.compare_digest(_compute_pw_check(check_key), expected_check):
        raise DecryptionError(
            "Wrong password or the encrypted data was modified."
        )

    try:
        inner_bytes = AESGCM(enc_key).decrypt(nonce, ciphertext, header)
    except InvalidTag as exc:
        raise DecryptionError(
            "Wrong password or the encrypted data was modified."
        ) from exc
    return inner_bytes, len(ciphertext)


def _decrypt_outer_envelope(
    meta: dict[str, object], meta_bytes: bytes, ciphertext: bytes, password: str | None
) -> bytes:
    if not password:
        raise PasswordRequiredError(
            "This PGN is password-protected. Enter the password to decode it."
        )

    if meta.get("kdf") != _KDF_NAME:
        raise CorruptedPGNError(f"Unsupported encryption KDF: {meta.get('kdf')!r}.")

    iterations = meta.get("kdf_iters")
    if (
        not isinstance(iterations, int)
        or isinstance(iterations, bool)
        or not (_MIN_KDF_ITERATIONS <= iterations <= _MAX_KDF_ITERATIONS)
    ):
        raise CorruptedPGNError("Invalid key derivation iteration count in PGN metadata.")

    try:
        salt = base64.b64decode(str(meta["salt"]), validate=True)
        nonce = base64.b64decode(str(meta["nonce"]), validate=True)
    except (KeyError, ValueError) as exc:
        raise CorruptedPGNError("Invalid salt or nonce in encrypted PGN metadata.") from exc

    if len(salt) != _SALT_BYTES or len(nonce) != _NONCE_BYTES:
        raise CorruptedPGNError("Unexpected salt or nonce length in encrypted PGN metadata.")

    key = _derive_key(password, salt, iterations)
    try:
        return AESGCM(key).decrypt(nonce, ciphertext, meta_bytes)
    except InvalidTag as exc:
        raise DecryptionError(
            "Wrong password or the encrypted data was modified."
        ) from exc


def _verify_checksum(meta: dict[str, object], payload: bytes) -> tuple[bool, str | None]:
    expected = meta.get("sha256")
    if expected is None:
        return False, None
    if not isinstance(expected, str) or len(expected) != 64:
        raise CorruptedPGNError("Invalid SHA-256 checksum format in PGN metadata.")
    actual = hashlib.sha256(payload).hexdigest()
    if not hmac.compare_digest(actual, expected.lower()):
        raise CorruptedPGNError(
            "Checksum mismatch: the decoded data was changed or corrupted."
        )
    return True, actual


def _unwrap_inner_v2(
    meta: dict[str, object],
    body: bytes,
    *,
    encrypted: bool,
    stored_size: int,
    envelope_version: int = 2,
) -> EnvelopeData:
    if (
        meta.get("kind") not in ("text", "file")
        or not isinstance(meta.get("filename"), str)
        or not isinstance(meta.get("content_type"), str)
    ):
        raise CorruptedPGNError("Envelope metadata is invalid.")

    compressed = meta.get("compressed", False)
    if not isinstance(compressed, bool):
        raise CorruptedPGNError("Invalid compression flag in envelope metadata.")

    payload = _decompress_safely(body) if compressed else body
    checksum_verified, sha256 = _verify_checksum(meta, payload)

    kind = str(meta["kind"])
    default_name = "message.txt" if kind == "text" else "file.bin"
    return EnvelopeData(
        kind=kind,
        filename=sanitize_filename(str(meta["filename"]), default=default_name),
        content_type=sanitize_content_type(str(meta["content_type"])),
        data=payload,
        has_envelope=True,
        compressed=compressed,
        encrypted=encrypted,
        checksum_verified=checksum_verified,
        sha256=sha256,
        stored_size=stored_size,
        envelope_version=envelope_version,
    )


def unwrap_payload(
    decoded_bytes: bytes, *, password: str | None = None
) -> EnvelopeData:
    """Extract metadata from CHS3, CHS2, or legacy CHS1 envelopes, or fall back to raw."""
    if decoded_bytes.startswith(ENCRYPTED_V3_MAGIC):
        inner_bytes, ciphertext_len = _decrypt_v3_envelope(decoded_bytes, password)
        inner = _parse_raw_envelope(inner_bytes, ENVELOPE_MAGIC)
        if inner is None:
            raise CorruptedPGNError("Decrypted data does not contain a valid envelope.")
        inner_meta, _, inner_body = inner
        return _unwrap_inner_v2(
            inner_meta,
            inner_body,
            encrypted=True,
            stored_size=ciphertext_len,
            envelope_version=3,
        )

    parsed_v2 = _parse_raw_envelope(decoded_bytes, ENVELOPE_MAGIC)
    if parsed_v2 is not None:
        meta, meta_bytes, body = parsed_v2
        if meta.get("encrypted") is True:
            inner_bytes = _decrypt_outer_envelope(meta, meta_bytes, body, password)
            inner = _parse_raw_envelope(inner_bytes, ENVELOPE_MAGIC)
            if inner is None:
                raise CorruptedPGNError("Decrypted data does not contain a valid envelope.")
            inner_meta, _, inner_body = inner
            return _unwrap_inner_v2(
                inner_meta, inner_body, encrypted=True, stored_size=len(body)
            )

        if (
            meta.get("kind") in ("text", "file")
            and isinstance(meta.get("filename"), str)
            and isinstance(meta.get("content_type"), str)
        ):
            return _unwrap_inner_v2(meta, body, encrypted=False, stored_size=len(body))

    parsed_v1 = _parse_raw_envelope(decoded_bytes, LEGACY_ENVELOPE_MAGIC)
    if parsed_v1 is not None:
        meta, _, body = parsed_v1
        if (
            meta.get("kind") in ("text", "file")
            and isinstance(meta.get("filename"), str)
            and isinstance(meta.get("content_type"), str)
        ):
            kind = str(meta["kind"])
            default_name = "message.txt" if kind == "text" else "file.bin"
            return EnvelopeData(
                kind=kind,
                filename=sanitize_filename(str(meta["filename"]), default=default_name),
                content_type=sanitize_content_type(str(meta["content_type"])),
                data=body,
                has_envelope=True,
                compressed=False,
                encrypted=False,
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
            encrypted=False,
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
        encrypted=False,
        stored_size=len(decoded_bytes),
        envelope_version=0,
    )


def inspect_pgn(pgn_text: str, *, original_size: int) -> PgnStats:
    """Count games, plies, full moves, and byte expansion ratio for a PGN."""
    stream = io.StringIO(pgn_text)
    game_count = 0
    move_count = 0
    full_moves = 0

    while (game := read_game_silent(stream)) is not None:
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
