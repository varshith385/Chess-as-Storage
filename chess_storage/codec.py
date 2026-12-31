"""Pure encoding/decoding logic converting raw bytes to legal chess PGNs."""

from __future__ import annotations

import io
from operator import itemgetter
import re
import chess
import chess.pgn

# Fixed 4-byte big-endian unsigned integer header (~4 GiB max payload).
LENGTH_PREFIX_BYTES = 4
_MAX_PAYLOAD_BYTES = (1 << (LENGTH_PREFIX_BYTES * 8)) - 1

_TAG_LINE_RE = re.compile(r'^\s*(?:\[[A-Za-z0-9_]+\s+"(?:\\.|[^"\\])*"\]\s*)+$')
_MOVETEXT_TOKEN_RE = re.compile(
    r"""
    (?P<comment>\{[^}]*\})
    | (?P<open_comment>\{)
    | (?P<line_comment>;[^\n]*)
    | (?P<result>1-0|0-1|1/2-1/2|\*)
    | (?P<move_num>\d+\.+)
    | (?P<san>(?:[O0]-[O0](?:-[O0])?|[PNBRQK]?[a-h]?[1-8]?x?[a-h][1-8](?:=[NBRQK])?)[+#]?)
    | (?P<nag>\$\d+|[!?]{1,2})
    | (?P<paren>[()])
    | (?P<ws>\s+)
    | (?P<bad>\S+)
    """,
    re.VERBOSE,
)


class ChessStorageError(ValueError):
    """Base exception for chess-storage encoding and decoding errors."""


class _SilentGameBuilder(chess.pgn.GameBuilder):
    """Collect parse errors in game.errors without logging user PGN headers."""

    def handle_error(self, error: Exception) -> None:
        self.game.errors.append(error)


def read_game_silent(stream: io.TextIOBase) -> chess.pgn.Game | None:
    """Wrapper around chess.pgn.read_game that never logs game headers."""
    return chess.pgn.read_game(stream, Visitor=_SilentGameBuilder)


class CorruptedPGNError(ChessStorageError):
    """Raised when PGN text is malformed, has illegal moves, or invalid indices."""


class IncompletePGNError(ChessStorageError):
    """Raised when PGN text ends before all declared bytes can be decoded."""


class _BitReader:
    """Reads variable-width MSB-first bit chunks lazily from a byte buffer."""

    def __init__(self, data: bytes) -> None:
        self._data = data
        self._byte_index = 0
        self._buffer = 0
        self._bit_count = 0

    def has_more(self) -> bool:
        return self._bit_count > 0 or self._byte_index < len(self._data)

    def read_bits(self, count: int) -> int:
        if count == 0:
            return 0

        while self._bit_count < count and self._byte_index < len(self._data):
            self._buffer = (self._buffer << 8) | self._data[self._byte_index]
            self._byte_index += 1
            self._bit_count += 8

        if self._bit_count >= count:
            self._bit_count -= count
            value = (self._buffer >> self._bit_count) & ((1 << count) - 1)
            self._buffer &= (1 << self._bit_count) - 1
            return value

        # Final move: fewer than `count` bits remain, so right-pad with zeros.
        # The decoder ignores these padding bits using the stored byte length.
        padding = count - self._bit_count
        value = self._buffer << padding
        self._buffer = 0
        self._bit_count = 0
        return value


class _BitWriter:
    """Accumulates variable-width MSB-first bit chunks into whole bytes."""

    def __init__(self) -> None:
        self._buffer = 0
        self._bit_count = 0
        self._bytes = bytearray()

    def write_bits(self, value: int, count: int) -> None:
        if count == 0:
            return

        self._buffer = (self._buffer << count) | value
        self._bit_count += count

        while self._bit_count >= 8:
            self._bit_count -= 8
            self._bytes.append((self._buffer >> self._bit_count) & 0xFF)
            self._buffer &= (1 << self._bit_count) - 1

    @property
    def byte_count(self) -> int:
        return len(self._bytes)

    def slice_bytes(self, start: int, end: int | None = None) -> bytes:
        return bytes(self._bytes[start:end])


def _sorted_legal_moves(board: chess.Board) -> list[chess.Move]:
    # Sorting (uci_str, move) avoids Python lambda overhead per legal move.
    pairs = [(move.uci(), move) for move in board.legal_moves]
    pairs.sort(key=itemgetter(0))
    return [pair[1] for pair in pairs]


def _bits_for_move_count(move_count: int) -> int:
    # For any positive integer n, n.bit_length() - 1 == floor(log2(n)).
    return move_count.bit_length() - 1


def _new_game(round_number: int) -> chess.pgn.Game:
    game = chess.pgn.Game()
    game.headers["Event"] = "Chess as Storage"
    game.headers["Site"] = "?"
    game.headers["Round"] = str(round_number)
    game.headers["Result"] = "*"
    return game


def encode_bytes(data: bytes) -> str:
    """Encode arbitrary raw bytes into one or more legal chess games (PGN)."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"Expected bytes-like object, got {type(data).__name__}.")

    raw = bytes(data)
    if len(raw) > _MAX_PAYLOAD_BYTES:
        raise ChessStorageError(
            f"Payload too large: {len(raw)} bytes exceeds {LENGTH_PREFIX_BYTES}-byte length limit."
        )

    framed = len(raw).to_bytes(LENGTH_PREFIX_BYTES, "big") + raw
    reader = _BitReader(framed)

    games: list[str] = []
    round_number = 1
    board = chess.Board()
    game: chess.pgn.Game | None = _new_game(round_number)
    node: chess.pgn.GameNode = game

    while reader.has_more():
        legal_moves = _sorted_legal_moves(board)
        bits = _bits_for_move_count(len(legal_moves))
        index = reader.read_bits(bits)
        move = legal_moves[index]

        board.push(move)
        node = node.add_variation(move)

        if board.is_game_over():
            game.headers["Result"] = board.result()
            games.append(str(game))
            if reader.has_more():
                round_number += 1
                board = chess.Board()
                game = _new_game(round_number)
                node = game
            else:
                game = None

    if game is not None:
        game.headers["Result"] = board.result() if board.is_game_over() else "*"
        games.append(str(game))

    return "\n\n".join(games) + "\n"


def _game_to_pgn_from_moves(moves: list[chess.Move], result: str, round_number: int = 1) -> str:
    game = _new_game(round_number)
    node: chess.pgn.GameNode = game
    for move in moves:
        node = node.add_variation(move)
    game.headers["Result"] = result
    return str(game)


def encode_bytes_single_game_with_stats(
    data: bytes, round_number: int = 1
) -> tuple[str, int] | None:
    """Encode bytes into one game, returning (pgn, ply_count) or None on overflow."""
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise TypeError(f"Expected bytes-like object, got {type(data).__name__}.")

    raw = bytes(data)
    if len(raw) > _MAX_PAYLOAD_BYTES:
        raise ChessStorageError(
            f"Payload too large: {len(raw)} bytes exceeds {LENGTH_PREFIX_BYTES}-byte length limit."
        )

    framed = len(raw).to_bytes(LENGTH_PREFIX_BYTES, "big") + raw
    reader = _BitReader(framed)
    board = chess.Board()
    moves: list[chess.Move] = []

    while reader.has_more():
        legal_moves = _sorted_legal_moves(board)
        bits = _bits_for_move_count(len(legal_moves))
        index = reader.read_bits(bits)
        move = legal_moves[index]

        board.push(move)
        moves.append(move)

        if board.is_game_over() and reader.has_more():
            return None

    result = board.result() if board.is_game_over() else "*"
    return _game_to_pgn_from_moves(moves, result, round_number=round_number), len(moves)


def encode_bytes_single_game(data: bytes, round_number: int = 1) -> str | None:
    """Encode bytes into exactly one game, returning None immediately on overflow."""
    res = encode_bytes_single_game_with_stats(data, round_number=round_number)
    return res[0] if res is not None else None


def decode_single_game_obj(game: chess.pgn.Game, game_number: int = 1) -> bytes:
    """Decode one already-parsed chess.pgn.Game object back into its raw bytes."""
    if game.errors:
        raise CorruptedPGNError(f"Damaged PGN in game {game_number}: {game.errors[0]}")

    writer = _BitWriter()
    expected_length: int | None = None
    board = game.board()
    game_moves = 0

    for move in game.mainline_moves():
        game_moves += 1
        legal_moves = _sorted_legal_moves(board)
        bits = _bits_for_move_count(len(legal_moves))

        try:
            index = legal_moves.index(move)
        except ValueError as exc:
            raise CorruptedPGNError(
                f"Illegal move '{move.uci()}' at ply {game_moves} in game {game_number}."
            ) from exc

        if bits > 0 and index >= (1 << bits):
            raise CorruptedPGNError(
                f"Move '{move.uci()}' at ply {game_moves} in game {game_number} "
                f"has index {index}, which is outside the encodable range 0..{(1 << bits) - 1}."
            )

        writer.write_bits(index, bits)
        board.push(move)

        if expected_length is None and writer.byte_count >= LENGTH_PREFIX_BYTES:
            expected_length = int.from_bytes(
                writer.slice_bytes(0, LENGTH_PREFIX_BYTES), "big"
            )

        if (
            expected_length is not None
            and writer.byte_count >= LENGTH_PREFIX_BYTES + expected_length
        ):
            return writer.slice_bytes(
                LENGTH_PREFIX_BYTES, LENGTH_PREFIX_BYTES + expected_length
            )

    if game_moves == 0:
        raise CorruptedPGNError(f"Game {game_number} contains no moves.")

    if expected_length is None:
        raise IncompletePGNError(
            f"PGN ended before the {LENGTH_PREFIX_BYTES}-byte length header was complete "
            f"(decoded {writer.byte_count} header bytes)."
        )

    decoded_payload_bytes = writer.byte_count - LENGTH_PREFIX_BYTES
    raise IncompletePGNError(
        f"PGN is incomplete: expected {expected_length} data bytes, "
        f"but only decoded {decoded_payload_bytes}."
    )


def _validate_pgn_lines(lines: io.TextIOBase | list[str]) -> None:
    """Catch unparseable tokens that python-chess's forgiving parser skips silently."""
    in_comment = False

    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.lstrip("\ufeff") if line_number == 1 else raw_line
        line = line.rstrip("\r\n")
        if in_comment:
            close_index = line.find("}")
            if close_index == -1:
                continue
            in_comment = False
            line = line[close_index + 1 :]
            if not line.strip():
                continue
        elif line.startswith("%") or line.startswith(";"):
            continue
        elif not line.strip():
            continue
        elif _TAG_LINE_RE.match(line):
            continue

        for match in _MOVETEXT_TOKEN_RE.finditer(line):
            kind = match.lastgroup
            if kind == "open_comment":
                in_comment = True
                break
            if kind == "line_comment":
                break
            if kind == "bad":
                raise CorruptedPGNError(
                    f"Damaged PGN on line {line_number}: unexpected token {match.group(0)!r}."
                )

    if in_comment:
        raise CorruptedPGNError("Damaged PGN: unclosed '{' comment.")


def _validate_pgn_syntax(pgn_text: str) -> None:
    _validate_pgn_lines(pgn_text.splitlines())


def decode_pgn(pgn_text: str) -> bytes:
    """Decode one or more legal chess PGN games back into the original bytes."""
    if not isinstance(pgn_text, str):
        raise TypeError(f"Expected PGN text as str, got {type(pgn_text).__name__}.")

    if not pgn_text.strip():
        raise IncompletePGNError("PGN text is empty.")

    _validate_pgn_syntax(pgn_text)

    stream = io.StringIO(pgn_text)
    writer = _BitWriter()
    expected_length: int | None = None
    games_seen = 0
    total_moves = 0
    previous_game_over = True

    while True:
        game = read_game_silent(stream)
        if game is None:
            break

        games_seen += 1

        # python-chess records syntax and illegal-move issues in game.errors
        # instead of raising during read_game().
        if game.errors:
            first_error = game.errors[0]
            raise CorruptedPGNError(
                f"Damaged PGN in game {games_seen}: {first_error}"
            )

        if not previous_game_over:
            raise CorruptedPGNError(
                f"Game {games_seen - 1} ended before reaching a game-over position, "
                f"so game {games_seen} cannot continue the bitstream."
            )

        board = game.board()
        game_moves = 0

        for move in game.mainline_moves():
            game_moves += 1
            total_moves += 1
            legal_moves = _sorted_legal_moves(board)
            bits = _bits_for_move_count(len(legal_moves))

            try:
                index = legal_moves.index(move)
            except ValueError as exc:
                raise CorruptedPGNError(
                    f"Illegal move '{move.uci()}' at ply {game_moves} in game {games_seen}."
                ) from exc

            # Indices >= 2**bits are never produced by the encoder.
            if bits > 0 and index >= (1 << bits):
                raise CorruptedPGNError(
                    f"Move '{move.uci()}' at ply {game_moves} in game {games_seen} "
                    f"has index {index}, which is outside the encodable range 0..{(1 << bits) - 1}."
                )

            writer.write_bits(index, bits)
            board.push(move)

            if expected_length is None and writer.byte_count >= LENGTH_PREFIX_BYTES:
                expected_length = int.from_bytes(
                    writer.slice_bytes(0, LENGTH_PREFIX_BYTES), "big"
                )

            if (
                expected_length is not None
                and writer.byte_count >= LENGTH_PREFIX_BYTES + expected_length
            ):
                return writer.slice_bytes(
                    LENGTH_PREFIX_BYTES, LENGTH_PREFIX_BYTES + expected_length
                )

        if game_moves == 0:
            raise CorruptedPGNError(f"Game {games_seen} contains no moves.")

        previous_game_over = board.is_game_over()

    if games_seen == 0 or total_moves == 0:
        raise IncompletePGNError("PGN contains no chess moves to decode.")

    if expected_length is None:
        raise IncompletePGNError(
            f"PGN ended before the {LENGTH_PREFIX_BYTES}-byte length header was complete "
            f"(decoded {writer.byte_count} header bytes)."
        )

    decoded_payload_bytes = writer.byte_count - LENGTH_PREFIX_BYTES
    raise IncompletePGNError(
        f"PGN is incomplete: expected {expected_length} data bytes, "
        f"but only decoded {decoded_payload_bytes}."
    )
