"""FastAPI backend serving the Chess as Storage web UI and API."""

from __future__ import annotations

import asyncio
import base64
import io
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from chess_storage import ChessStorageError
from chess_storage.codec import read_game_silent
from chess_storage.envelope import (
    MAX_PASSWORD_BYTES,
    DecryptionError,
    PasswordRequiredError,
    inspect_pgn,
    is_previewable_utf8,
    sanitize_content_type,
    sanitize_filename,
    unwrap_payload,
    wrap_payload_with_info,
)
from chess_storage.packets import decode_packet_pgn, encode_to_packet_pgn

logger = logging.getLogger(__name__)

# ~15.5x expansion and ~0.16s/KB in pure Python: 64 KB keeps requests responsive.
MAX_UPLOAD_BYTES = 64 * 1024
# Headroom above ~1 MB PGN for comments/headers added externally.
MAX_PGN_BYTES = 2 * 1024 * 1024
# Reject oversized HTTP request bodies before multipart parsing/spooling starts.
MAX_HTTP_BODY_BYTES = MAX_PGN_BYTES + 128 * 1024
MAX_TEXT_PREVIEW_BYTES = 256 * 1024

# Limit concurrent CPU-bound encode/decode tasks so bursts don't starve the server.
_CPU_SEMAPHORE = asyncio.Semaphore(4)

_SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; "
        "img-src 'self' blob:; "
        "script-src 'self'; "
        "style-src 'self'; "
        "connect-src 'self'; "
        "base-uri 'none'; "
        "frame-ancestors 'none'; "
        "form-action 'self'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="Chess as Storage",
    version="1.0.0",
    max_body_size=MAX_HTTP_BODY_BYTES,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    for header, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    return response


def _format_bytes(num_bytes: int) -> str:
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.0f} KB"
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _pgn_download_name(source_filename: str, kind: str) -> str:
    if kind == "text":
        return "message.pgn"
    stem = Path(source_filename).stem or "encoded"
    return sanitize_filename(f"{stem}.pgn", default="encoded.pgn")


def _detect_previewable_image_type(data: bytes) -> str | None:
    """Detect PNG, JPEG, GIF, or WebP from file signatures (never SVG)."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


MAX_REPLAY_GAMES = 20


def _extract_game_replays(
    pgn_text: str, max_games: int = MAX_REPLAY_GAMES
) -> tuple[list[dict[str, object]], bool]:
    """Build compact board-viewer replay data (piece-placement FEN per ply)."""
    stream = io.StringIO(pgn_text)
    replays: list[dict[str, object]] = []
    truncated = False
    game_number = 0

    while (game := read_game_silent(stream)) is not None:
        game_number += 1
        if game_number > max_games:
            truncated = True
            break

        board = game.board()
        initial_fen = board.board_fen()
        moves: list[dict[str, str]] = []
        for move in game.mainline_moves():
            san = board.san(move)
            uci = move.uci()
            board.push(move)
            moves.append({"san": san, "uci": uci, "fen": board.board_fen()})

        replays.append(
            {
                "game_number": game_number,
                "result": game.headers.get("Result", "*"),
                "initial_fen": initial_fen,
                "moves": moves,
            }
        )

    return replays, truncated


@app.exception_handler(PasswordRequiredError)
async def handle_password_required(
    _request: Request, exc: PasswordRequiredError
) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content={"detail": str(exc), "error_code": "password_required"},
    )


@app.exception_handler(DecryptionError)
async def handle_decryption_error(
    _request: Request, exc: DecryptionError
) -> JSONResponse:
    return JSONResponse(
        status_code=400,
        content={"detail": str(exc), "error_code": "wrong_password"},
    )


@app.exception_handler(ChessStorageError)
async def handle_chess_storage_error(
    _request: Request, exc: ChessStorageError
) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(
    _request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc.detail)})


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    first = exc.errors()[0] if exc.errors() else None
    msg = first.get("msg", "Invalid request.") if first else "Invalid request."
    return JSONResponse(status_code=422, content={"detail": f"Invalid input: {msg}"})


@app.exception_handler(Exception)
async def handle_unexpected_error(
    _request: Request, _exc: Exception
) -> JSONResponse:
    logger.exception("Unhandled error in Chess as Storage API")
    return JSONResponse(
        status_code=500,
        content={"detail": "Something went wrong while processing your request."},
    )


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/config")
async def get_config() -> dict[str, int]:
    return {
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "max_pgn_bytes": MAX_PGN_BYTES,
    }


@app.post("/api/encode")
async def encode_endpoint(request: Request) -> dict[str, object]:
    # Raise max_part_size check at parse time so huge text fields fail fast with 413.
    try:
        form = await request.form(
            max_files=2,
            max_fields=10,
            max_part_size=MAX_UPLOAD_BYTES + 1,
        )
    except StarletteHTTPException as exc:
        if "exceeded maximum size" in str(exc.detail).lower():
            raise HTTPException(
                status_code=413,
                detail=(
                    f"Input exceeds the {_format_bytes(MAX_UPLOAD_BYTES)} upload limit."
                ),
            ) from exc
        raise

    try:
        mode = str(form.get("mode") or "text")
        password_field = form.get("password")
        if isinstance(password_field, StarletteUploadFile):
            raise HTTPException(status_code=400, detail="Password must be plain text.")
        password = password_field if password_field else None
        if password and len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"Password is too long. Maximum is {MAX_PASSWORD_BYTES} bytes.",
            )

        if mode == "text":
            text_field = form.get("text")
            if isinstance(text_field, StarletteUploadFile):
                raise HTTPException(status_code=400, detail="Text input must be plain text.")
            raw = (text_field or "").encode("utf-8")
            if len(raw) > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"Text is too large ({_format_bytes(len(raw))}). "
                        f"Maximum allowed size is {_format_bytes(MAX_UPLOAD_BYTES)}."
                    ),
                )
            filename = "message.txt"
            content_type = "text/plain; charset=utf-8"
        elif mode == "file":
            uploaded = form.get("file")
            if not isinstance(uploaded, StarletteUploadFile) or not uploaded.filename:
                raise HTTPException(status_code=400, detail="Please choose a file to encode.")

            # Read one byte past the limit so oversized uploads fail without loading everything.
            raw = await uploaded.read(MAX_UPLOAD_BYTES + 1)
            if len(raw) > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"File exceeds the {_format_bytes(MAX_UPLOAD_BYTES)} upload limit."
                    ),
                )
            filename = sanitize_filename(uploaded.filename, default="file.bin")
            content_type = sanitize_content_type(
                uploaded.content_type or "application/octet-stream"
            )
        else:
            raise HTTPException(
                status_code=400,
                detail="Invalid encode mode. Expected 'text' or 'file'.",
            )
    finally:
        await form.close()

    # PBKDF2 key derivation + encoding are CPU-bound; limit concurrency & run off event loop.
    async with _CPU_SEMAPHORE:
        wrapped = await run_in_threadpool(
            wrap_payload_with_info,
            kind=mode,
            filename=filename,
            content_type=content_type,
            data=raw,
            password=password,
        )

        pgn, games, file_id = await run_in_threadpool(
            encode_to_packet_pgn, wrapped.bytes_data
        )
        stats = await run_in_threadpool(inspect_pgn, pgn, original_size=len(raw))
        replays, replays_truncated = await run_in_threadpool(_extract_game_replays, pgn)

    return {
        "pgn": pgn,
        "games": games,
        "file_id": file_id,
        "pgn_filename": _pgn_download_name(filename, mode),
        "filename": filename,
        "content_type": content_type,
        "kind": mode,
        "compressed": wrapped.compressed,
        "encrypted": wrapped.encrypted,
        "sha256": wrapped.sha256,
        "stored_size": wrapped.stored_size,
        "replays": replays,
        "replays_truncated": replays_truncated,
        "stats": stats.to_dict(),
    }


@app.post("/api/decode")
async def decode_endpoint(request: Request) -> dict[str, object]:
    # Starlette defaults max_part_size to 1 MB, which is smaller than MAX_PGN_BYTES (2 MB).
    try:
        form = await request.form(
            max_files=2,
            max_fields=10,
            max_part_size=MAX_PGN_BYTES + 1,
        )
    except StarletteHTTPException as exc:
        if "exceeded maximum size" in str(exc.detail).lower():
            raise HTTPException(
                status_code=413,
                detail=(
                    f"PGN text exceeds the {_format_bytes(MAX_PGN_BYTES)} limit."
                ),
            ) from exc
        raise

    try:
        password_field = form.get("password")
        if isinstance(password_field, StarletteUploadFile):
            raise HTTPException(status_code=400, detail="Password must be plain text.")
        password = password_field if password_field else None
        if password and len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise HTTPException(
                status_code=400,
                detail=f"Password is too long. Maximum is {MAX_PASSWORD_BYTES} bytes.",
            )

        pgn_file = form.get("pgn_file")
        if isinstance(pgn_file, StarletteUploadFile) and pgn_file.filename:
            pgn_bytes = await pgn_file.read(MAX_PGN_BYTES + 1)
            if len(pgn_bytes) > MAX_PGN_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"PGN file exceeds the {_format_bytes(MAX_PGN_BYTES)} upload limit."
                    ),
                )
            try:
                source_pgn = pgn_bytes.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise HTTPException(
                    status_code=400,
                    detail="Uploaded PGN file is not valid UTF-8 text.",
                ) from exc
        else:
            pgn_text = form.get("pgn_text")
            if isinstance(pgn_text, StarletteUploadFile):
                raise HTTPException(status_code=400, detail="PGN text input must be plain text.")
            source_pgn = pgn_text or ""
            if len(source_pgn.encode("utf-8")) > MAX_PGN_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"PGN text exceeds the {_format_bytes(MAX_PGN_BYTES)} limit."
                    ),
                )
    finally:
        await form.close()

    if not source_pgn.strip():
        raise HTTPException(
            status_code=400,
            detail="Please paste PGN text or upload a .pgn file to decode.",
        )

    async with _CPU_SEMAPHORE:
        decoded_raw, packet_info = await run_in_threadpool(decode_packet_pgn, source_pgn)
        envelope = await run_in_threadpool(unwrap_payload, decoded_raw, password=password)
        stats = await run_in_threadpool(
            inspect_pgn, source_pgn, original_size=len(envelope.data)
        )

    image_media_type = _detect_previewable_image_type(envelope.data)
    is_image = image_media_type is not None
    # Skip inline preview for very large decompressed text so JSON responses stay bounded.
    is_text = (
        (not is_image)
        and len(envelope.data) <= MAX_TEXT_PREVIEW_BYTES
        and is_previewable_utf8(envelope.data)
    )
    text_preview = envelope.data.decode("utf-8") if is_text else None

    return {
        "kind": envelope.kind,
        "filename": envelope.filename,
        "content_type": envelope.content_type,
        "has_envelope": envelope.has_envelope,
        "compressed": envelope.compressed,
        "encrypted": envelope.encrypted,
        "checksum_verified": envelope.checksum_verified,
        "sha256": envelope.sha256,
        "file_id": packet_info.file_id if packet_info else None,
        "reordered": packet_info.reordered if packet_info else False,
        "stored_size": envelope.stored_size,
        "envelope_version": envelope.envelope_version,
        "is_image": is_image,
        "image_media_type": image_media_type,
        "is_text": is_text,
        "text_preview": text_preview,
        "data_base64": base64.b64encode(envelope.data).decode("ascii"),
        "stats": stats.to_dict(),
    }
