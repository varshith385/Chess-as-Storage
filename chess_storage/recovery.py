"""Self-describing Reed-Solomon recovery packets (CHP4) stored inside chess moves."""

from __future__ import annotations

from dataclasses import dataclass
import math
import zlib

from reedsolo import RSCodec, ReedSolomonError

from .codec import CorruptedPGNError, IncompletePGNError

# CHP4 layout (22 bytes total, before shard payload):
#   magic(4) + attempt(1) + file_id(4) + block_index(2) + total_blocks(2)
#   + shard_index(1) + data_shards(1) + parity_shards(1) + block_data_len(2)
#   + crc32(4)
# Placing attempt right after magic lets retry games diverge on move 1.
# Every game carries full block/file metadata so recovery works even if Game 1 is missing.
RS_PACKET_MAGIC = b"CHP4"
ALLOWED_RECOVERY_LEVELS = (0, 1, 2, 5)
# GF(2^8) Reed-Solomon caps total shards per block (data + parity) at 255.
MAX_SHARDS_PER_BLOCK = 255
# 22-byte header + 119-byte shard = 141 bytes, matching CHP3's packing target.
DEFAULT_RS_TARGET_CHUNK_BYTES = 119

_ATTEMPT_BYTES = 1
_FILE_ID_BYTES = 4
_BLOCK_INDEX_BYTES = 2
_TOTAL_BLOCKS_BYTES = 2
_SHARD_INDEX_BYTES = 1
_DATA_SHARDS_BYTES = 1
_PARITY_SHARDS_BYTES = 1
_BLOCK_LEN_BYTES = 2
_CRC_BYTES = 4
_CRC_OFFSET = (
    len(RS_PACKET_MAGIC)
    + _ATTEMPT_BYTES
    + _FILE_ID_BYTES
    + _BLOCK_INDEX_BYTES
    + _TOTAL_BLOCKS_BYTES
    + _SHARD_INDEX_BYTES
    + _DATA_SHARDS_BYTES
    + _PARITY_SHARDS_BYTES
    + _BLOCK_LEN_BYTES
)
RS_HEADER_BYTES = _CRC_OFFSET + _CRC_BYTES
MAX_RS_BLOCKS = 4096


@dataclass(frozen=True)
class RSPacket:
    file_id: str
    block_index: int
    total_blocks: int
    shard_index: int
    data_shards: int
    parity_shards: int
    block_data_len: int
    shard_data: bytes

    @property
    def is_recovery(self) -> bool:
        return self.shard_index >= self.data_shards


@dataclass(frozen=True)
class RSBlockSpec:
    block_index: int
    total_blocks: int
    data_shards: int
    parity_shards: int
    block_data_len: int

    @property
    def total_shards(self) -> int:
        return self.data_shards + self.parity_shards

    @property
    def shard_size(self) -> int:
        return math.ceil(self.block_data_len / self.data_shards)


def validate_recovery_level(recovery_per_block: int) -> int:
    if recovery_per_block not in ALLOWED_RECOVERY_LEVELS:
        allowed = ", ".join(str(x) for x in ALLOWED_RECOVERY_LEVELS)
        raise ValueError(
            f"Recovery games per block must be one of {allowed} (got {recovery_per_block})."
        )
    return recovery_per_block


def build_rs_packet(
    *,
    attempt: int,
    file_id: bytes,
    block_index: int,
    total_blocks: int,
    shard_index: int,
    data_shards: int,
    parity_shards: int,
    block_data_len: int,
    shard_data: bytes,
) -> bytes:
    prefix = (
        RS_PACKET_MAGIC
        + attempt.to_bytes(_ATTEMPT_BYTES, "big")
        + file_id
        + block_index.to_bytes(_BLOCK_INDEX_BYTES, "big")
        + total_blocks.to_bytes(_TOTAL_BLOCKS_BYTES, "big")
        + shard_index.to_bytes(_SHARD_INDEX_BYTES, "big")
        + data_shards.to_bytes(_DATA_SHARDS_BYTES, "big")
        + parity_shards.to_bytes(_PARITY_SHARDS_BYTES, "big")
        + block_data_len.to_bytes(_BLOCK_LEN_BYTES, "big")
    )
    crc = zlib.crc32(prefix + shard_data) & 0xFFFFFFFF
    return prefix + crc.to_bytes(_CRC_BYTES, "big") + shard_data


def parse_rs_packet(raw: bytes) -> RSPacket | None:
    """Parse and CRC-verify a CHP4 packet; return None if damaged or not CHP4."""
    if not raw.startswith(RS_PACKET_MAGIC) or len(raw) < RS_HEADER_BYTES:
        return None

    offset = len(RS_PACKET_MAGIC) + _ATTEMPT_BYTES
    file_id = raw[offset : offset + _FILE_ID_BYTES].hex()
    offset += _FILE_ID_BYTES
    block_index = int.from_bytes(raw[offset : offset + _BLOCK_INDEX_BYTES], "big")
    offset += _BLOCK_INDEX_BYTES
    total_blocks = int.from_bytes(raw[offset : offset + _TOTAL_BLOCKS_BYTES], "big")
    offset += _TOTAL_BLOCKS_BYTES
    shard_index = raw[offset]
    offset += _SHARD_INDEX_BYTES
    data_shards = raw[offset]
    offset += _DATA_SHARDS_BYTES
    parity_shards = raw[offset]
    offset += _PARITY_SHARDS_BYTES
    block_data_len = int.from_bytes(raw[offset : offset + _BLOCK_LEN_BYTES], "big")
    offset += _BLOCK_LEN_BYTES
    expected_crc = int.from_bytes(raw[offset : offset + _CRC_BYTES], "big")
    shard_data = raw[RS_HEADER_BYTES:]

    if (
        total_blocks < 1
        or total_blocks > MAX_RS_BLOCKS
        or not (1 <= block_index <= total_blocks)
        or data_shards < 1
        or parity_shards < 1
        or data_shards + parity_shards > MAX_SHARDS_PER_BLOCK
        or shard_index >= data_shards + parity_shards
        or block_data_len < 1
    ):
        return None

    expected_shard_size = math.ceil(block_data_len / data_shards)
    if len(shard_data) != expected_shard_size:
        return None

    actual_crc = zlib.crc32(raw[:_CRC_OFFSET] + shard_data) & 0xFFFFFFFF
    if actual_crc != expected_crc:
        return None

    return RSPacket(
        file_id=file_id,
        block_index=block_index,
        total_blocks=total_blocks,
        shard_index=shard_index,
        data_shards=data_shards,
        parity_shards=parity_shards,
        block_data_len=block_data_len,
        shard_data=shard_data,
    )


def split_into_rs_blocks(
    envelope_bytes: bytes,
    *,
    recovery_per_block: int,
    target_chunk_bytes: int = DEFAULT_RS_TARGET_CHUNK_BYTES,
) -> list[tuple[int, bytes, int, int]]:
    """Split payload into balanced RS blocks staying within GF(2^8)'s 255-shard cap."""
    validate_recovery_level(recovery_per_block)
    if recovery_per_block == 0:
        raise ValueError("Use CHP3 packet encoding when recovery_per_block is 0.")

    chunk_target = max(1, target_chunk_bytes)
    max_data_shards = MAX_SHARDS_PER_BLOCK - recovery_per_block
    max_block_bytes = max_data_shards * chunk_target
    total_len = len(envelope_bytes)
    total_blocks = max(1, math.ceil(total_len / max_block_bytes))
    if total_blocks > MAX_RS_BLOCKS:
        raise CorruptedPGNError("Payload requires too many recovery blocks to encode.")

    base, extra = divmod(total_len, total_blocks)
    blocks: list[tuple[int, bytes, int, int]] = []
    offset = 0
    for idx in range(total_blocks):
        size = base + (1 if idx < extra else 0)
        block_bytes = envelope_bytes[offset : offset + size]
        offset += size
        data_shards = min(
            max_data_shards, max(1, math.ceil(len(block_bytes) / chunk_target))
        )
        blocks.append((idx + 1, block_bytes, data_shards, recovery_per_block))
    return blocks


def encode_rs_block_shards(
    block_bytes: bytes, *, data_shards: int, parity_shards: int
) -> list[bytes]:
    """Return data_shards + parity_shards equal-length byte shards using Reed-Solomon."""
    if data_shards < 1 or parity_shards < 1:
        raise ValueError("data_shards and parity_shards must both be >= 1.")
    if data_shards + parity_shards > MAX_SHARDS_PER_BLOCK:
        raise ValueError(
            f"Block has {data_shards + parity_shards} shards, exceeding GF(2^8) limit {MAX_SHARDS_PER_BLOCK}."
        )

    shard_size = math.ceil(len(block_bytes) / data_shards)
    padded_len = data_shards * shard_size
    padded = block_bytes + (b"\x00" * (padded_len - len(block_bytes)))
    data_list = [
        padded[i * shard_size : (i + 1) * shard_size] for i in range(data_shards)
    ]

    rs = RSCodec(parity_shards, nsize=MAX_SHARDS_PER_BLOCK)
    parity_bufs = [bytearray(shard_size) for _ in range(parity_shards)]

    # Encode one byte column across all data shards at a time to produce parity shards.
    for col in range(shard_size):
        column = bytes(shard[col] for shard in data_list)
        encoded = rs.encode(column)
        for p in range(parity_shards):
            parity_bufs[p][col] = encoded[data_shards + p]

    return data_list + [bytes(buf) for buf in parity_bufs]


def decode_rs_block(
    spec: RSBlockSpec, shards_by_index: dict[int, bytes]
) -> tuple[bytes, int]:
    """Reconstruct exact block bytes from available shards; return (bytes, recovered_data_games)."""
    k = spec.data_shards
    m = spec.parity_shards
    n = spec.total_shards
    shard_size = spec.shard_size

    missing_data = [i for i in range(k) if i not in shards_by_index]
    if not missing_data:
        assembled = b"".join(shards_by_index[i] for i in range(k))
        return assembled[: spec.block_data_len], 0

    erase_pos = [i for i in range(n) if i not in shards_by_index]
    if len(erase_pos) > m:
        needed = len(erase_pos) - m
        raise IncompletePGNError(
            f"Block {spec.block_index} has {n - len(erase_pos)} of {n} games "
            f"(needs at least {k} — {needed} more game(s) needed)."
        )

    rs = RSCodec(m, nsize=MAX_SHARDS_PER_BLOCK)
    recovered_data = [bytearray(shard_size) for _ in range(k)]
    for i in range(k):
        if i in shards_by_index:
            recovered_data[i][:] = shards_by_index[i]

    empty_shard = b"\x00" * shard_size
    available = [shards_by_index.get(i, empty_shard) for i in range(n)]

    try:
        for col in range(shard_size):
            codeword = bytearray(shard[col] for shard in available)
            decoded_msg, _ecc, _errata = rs.decode(codeword, erase_pos=erase_pos)
            for i in missing_data:
                recovered_data[i][col] = decoded_msg[i]
    except ReedSolomonError as exc:
        raise CorruptedPGNError(
            f"Reed-Solomon recovery failed for block {spec.block_index}."
        ) from exc

    assembled = b"".join(bytes(s) for s in recovered_data)
    return assembled[: spec.block_data_len], len(missing_data)
