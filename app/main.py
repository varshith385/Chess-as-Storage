"""FastAPI backend serving the Chess as Storage web UI and API."""

from __future__ import annotations

import asyncio
import base64
import codecs
from collections import deque
from contextlib import asynccontextmanager
import io
import logging
import math
import os
from pathlib import Path
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.jobs import (
    MAX_CONCURRENT_JOBS,
    MAX_TEXT_PREVIEW_BYTES,
    detect_previewable_image_type,
    get_speed_estimate,
    job_manager,
)
from chess_storage import ChessStorageError
from chess_storage.codec import read_game_silent
from chess_storage.envelope import (
    MAX_DECOMPRESSED_BYTES,
    MAX_PASSWORD_BYTES,
    MIN_PASSWORD_LENGTH,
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
from chess_storage.recovery import ALLOWED_RECOVERY_LEVELS, DEFAULT_RS_TARGET_CHUNK_BYTES
from chess_storage.trace import MAX_TRACE_BYTES, trace_codec

logger = logging.getLogger(__name__)

def _env_int(name: str, default: int, *, min_value: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = int(raw.strip())
    if value < min_value:
        raise ValueError(f"{name} must be >= {min_value} (got {raw!r}).")
    return value


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    normalized = raw.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be a boolean value (got {raw!r}).")


# Local defaults: 3 MB upload / 96 MB PGN / 96.25 MB body. Public Render overrides via env.
MAX_UPLOAD_BYTES = _env_int("CHESS_STORAGE_MAX_UPLOAD_BYTES", 3 * 1024 * 1024)
MAX_PGN_BYTES = _env_int("CHESS_STORAGE_MAX_PGN_BYTES", 96 * 1024 * 1024)
MAX_HTTP_BODY_BYTES = _env_int(
    "CHESS_STORAGE_MAX_HTTP_BODY_BYTES", MAX_PGN_BYTES + 256 * 1024
)
RATE_LIMIT_ENABLED = _env_bool("CHESS_STORAGE_RATE_LIMIT_ENABLED", False)
RATE_LIMIT_MAX_REQUESTS = _env_int("CHESS_STORAGE_RATE_LIMIT_MAX_REQUESTS", 10)
RATE_LIMIT_WINDOW_SECONDS = _env_int("CHESS_STORAGE_RATE_LIMIT_WINDOW_SECONDS", 60)
TRUST_PROXY_HEADERS = _env_bool("CHESS_STORAGE_TRUST_PROXY_HEADERS", False)
PUBLIC_SITE = _env_bool("CHESS_STORAGE_PUBLIC_SITE", False)
_MAX_RATE_LIMIT_KEYS = 10_000
_READ_CHUNK_BYTES = 64 * 1024

# Limit concurrent CPU-bound encode/decode tasks so bursts don't starve the server.
_CPU_SEMAPHORE = asyncio.Semaphore(1 if MAX_CONCURRENT_JOBS == 1 else 4)


class _SlidingWindowRateLimiter:
    """Bounded in-memory per-visitor sliding-window rate limiter."""

    def __init__(self, max_requests: int, window_seconds: int) -> None:
        self._max_requests = max_requests
        self._window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def check(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self._window_seconds
        with self._lock:
            if len(self._hits) >= _MAX_RATE_LIMIT_KEYS and key not in self._hits:
                stale = [k for k, dq in self._hits.items() if not dq or dq[-1] <= cutoff]
                for k in stale:
                    self._hits.pop(k, None)
                if len(self._hits) >= _MAX_RATE_LIMIT_KEYS:
                    oldest_key = min(
                        self._hits.items(), key=lambda kv: kv[1][-1] if kv[1] else 0.0
                    )[0]
                    self._hits.pop(oldest_key, None)

            dq = self._hits.get(key)
            if dq is None:
                dq = deque()
                self._hits[key] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= self._max_requests:
                retry_after = max(1, math.ceil(dq[0] + self._window_seconds - now))
                return False, retry_after
            dq.append(now)
            return True, 0


_rate_limiter = _SlidingWindowRateLimiter(
    RATE_LIMIT_MAX_REQUESTS, RATE_LIMIT_WINDOW_SECONDS
)


def _get_client_ip(request: Request) -> str:
    if TRUST_PROXY_HEADERS:
        # Render sits behind Cloudflare; prefer edge-guaranteed single-IP headers first.
        for header in ("true-client-ip", "cf-connecting-ip"):
            val = request.headers.get(header)
            if val and val.strip():
                return val.strip()[:64]
        xff = request.headers.get("x-forwarded-for")
        if xff:
            first_ip = xff.split(",")[0].strip()
            if first_ip:
                return first_ip[:64]
    if request.client and request.client.host:
        return request.client.host[:64]
    return "unknown"


def _enforce_rate_limit(request: Request) -> None:
    if not RATE_LIMIT_ENABLED:
        return
    allowed, retry_after = _rate_limiter.check(_get_client_ip(request))
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Too many requests. Please wait {retry_after} seconds and try again.",
            headers={"Retry-After": str(retry_after)},
        )


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    try:
        yield
    finally:
        job_manager.cleanup_all()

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
    lifespan=_lifespan,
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
    return detect_previewable_image_type(data)


async def _save_upload_limited(
    uploaded: StarletteUploadFile, dest_path: Path, limit: int, *, validate_utf8: bool = False
) -> int:
    total = 0
    decoder = codecs.getincrementaldecoder("utf-8")() if validate_utf8 else None
    with dest_path.open("wb") as out:
        while True:
            chunk = await uploaded.read(_READ_CHUNK_BYTES)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                dest_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=413,
                    detail=f"Upload exceeds the {_format_bytes(limit)} limit.",
                )
            if decoder is not None:
                try:
                    decoder.decode(chunk, final=False)
                except UnicodeDecodeError as exc:
                    dest_path.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=400,
                        detail="Uploaded PGN file is not valid UTF-8 text.",
                    ) from exc
            out.write(chunk)
    if decoder is not None:
        try:
            decoder.decode(b"", final=True)
        except UnicodeDecodeError as exc:
            dest_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=400,
                detail="Uploaded PGN file is not valid UTF-8 text.",
            ) from exc
    return total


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
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": str(exc.detail)},
        headers=exc.headers,
    )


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


def _validate_encode_password(
    password: str | None, password_confirm: str | None
) -> None:
    if not password:
        return
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise HTTPException(
            status_code=400,
            detail=f"Password is too long. Maximum is {MAX_PASSWORD_BYTES} bytes.",
        )
    if len(password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
        )
    if password_confirm is not None and password != password_confirm:
        raise HTTPException(
            status_code=400,
            detail="Passwords do not match.",
        )


def _parse_recovery_per_block(raw_value: object) -> int:
    if raw_value is None or raw_value == "":
        return 0
    if isinstance(raw_value, StarletteUploadFile):
        raise HTTPException(
            status_code=400, detail="Recovery level must be a number (0, 1, 2, or 5)."
        )
    try:
        level = int(str(raw_value).strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail="Recovery level must be 0, 1, 2, or 5."
        ) from exc
    if level not in ALLOWED_RECOVERY_LEVELS:
        allowed = ", ".join(str(x) for x in ALLOWED_RECOVERY_LEVELS)
        raise HTTPException(
            status_code=400,
            detail=f"Recovery games per block must be one of {allowed}.",
        )
    return level


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/config")
async def get_config() -> dict[str, object]:
    speed = await run_in_threadpool(get_speed_estimate)
    return {
        "max_upload_bytes": MAX_UPLOAD_BYTES,
        "max_pgn_bytes": MAX_PGN_BYTES,
        "max_decompressed_bytes": MAX_DECOMPRESSED_BYTES,
        "min_password_length": MIN_PASSWORD_LENGTH,
        "recovery_levels": list(ALLOWED_RECOVERY_LEVELS),
        "rs_bytes_per_game": DEFAULT_RS_TARGET_CHUNK_BYTES,
        "max_trace_bytes": MAX_TRACE_BYTES,
        "max_concurrent_jobs": MAX_CONCURRENT_JOBS,
        "public_site": PUBLIC_SITE,
        "rate_limit_enabled": RATE_LIMIT_ENABLED,
        "rate_limit_max_requests": RATE_LIMIT_MAX_REQUESTS,
        "rate_limit_window_seconds": RATE_LIMIT_WINDOW_SECONDS,
        "speed": speed,
    }


@app.post("/api/how-it-works")
async def how_it_works_endpoint(request: Request) -> dict[str, object]:
    _enforce_rate_limit(request)
    try:
        form = await request.form(max_files=0, max_fields=4, max_part_size=256)
    except StarletteHTTPException as exc:
        if "exceeded maximum size" in str(exc.detail).lower():
            raise HTTPException(
                status_code=400,
                detail=f"Please use at most {MAX_TRACE_BYTES} bytes of text.",
            ) from exc
        raise

    try:
        text_field = form.get("text")
        if isinstance(text_field, StarletteUploadFile):
            raise HTTPException(status_code=400, detail="Input must be plain text.")
        text = "" if text_field is None else str(text_field)
    finally:
        await form.close()

    try:
        trace = await run_in_threadpool(trace_codec, text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return trace


@app.post("/api/jobs/encode", status_code=202)
async def start_encode_job(request: Request) -> dict[str, object]:
    _enforce_rate_limit(request)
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
                detail=f"Input exceeds the {_format_bytes(MAX_UPLOAD_BYTES)} upload limit.",
            ) from exc
        raise

    job = job_manager.create_job("encode")
    input_path = job.temp_dir / "input.bin"
    try:
        mode = str(form.get("mode") or "text")
        password_field = form.get("password")
        if isinstance(password_field, StarletteUploadFile):
            raise HTTPException(status_code=400, detail="Password must be plain text.")
        password = password_field if password_field else None
        confirm_field = form.get("password_confirm")
        if isinstance(confirm_field, StarletteUploadFile):
            raise HTTPException(status_code=400, detail="Confirm password must be plain text.")
        password_confirm = confirm_field if "password_confirm" in form else None
        _validate_encode_password(password, password_confirm)
        recovery_per_block = _parse_recovery_per_block(form.get("recovery_per_block"))

        if mode == "text":
            text_field = form.get("text")
            if isinstance(text_field, StarletteUploadFile):
                raise HTTPException(status_code=400, detail="Text input must be plain text.")
            text_value = text_field or ""
            if not text_value.strip():
                raise HTTPException(status_code=400, detail="Add a message or file first.")
            # Preserve exact leading/trailing spaces and newlines for valid text.
            raw = text_value.encode("utf-8")
            if len(raw) > MAX_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"Text is too large ({_format_bytes(len(raw))}). "
                        f"Maximum allowed size is {_format_bytes(MAX_UPLOAD_BYTES)}."
                    ),
                )
            input_path.write_bytes(raw)
            original_size = len(raw)
            filename = "message.txt"
            content_type = "text/plain; charset=utf-8"
        elif mode == "file":
            uploaded = form.get("file")
            if not isinstance(uploaded, StarletteUploadFile) or not uploaded.filename:
                raise HTTPException(status_code=400, detail="Please choose a file to encode.")
            original_size = await _save_upload_limited(
                uploaded, input_path, MAX_UPLOAD_BYTES
            )
            if original_size == 0:
                input_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=400,
                    detail="The selected file is empty. Please choose a non-empty file.",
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
    except Exception:
        job_manager._cleanup_dir(job.temp_dir)
        job_manager._jobs.pop(job.job_id, None)
        raise
    finally:
        await form.close()

    job_manager.start_encode_job(
        job,
        mode=mode,
        filename=filename,
        pgn_filename=_pgn_download_name(filename, mode),
        content_type=content_type,
        input_path=input_path,
        original_size=original_size,
        password=password,
        recovery_per_block=recovery_per_block,
    )
    return job.to_dict()


@app.post("/api/jobs/decode", status_code=202)
async def start_decode_job(request: Request) -> dict[str, object]:
    _enforce_rate_limit(request)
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
                detail=f"PGN text exceeds the {_format_bytes(MAX_PGN_BYTES)} limit.",
            ) from exc
        raise

    job = job_manager.create_job("decode")
    pgn_path = job.temp_dir / "input.pgn"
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
            pgn_size = await _save_upload_limited(
                pgn_file, pgn_path, MAX_PGN_BYTES, validate_utf8=True
            )
            if pgn_size == 0:
                raise HTTPException(
                    status_code=400,
                    detail="Please paste PGN text or upload a .pgn file to decode.",
                )
        else:
            pgn_text = form.get("pgn_text")
            if isinstance(pgn_text, StarletteUploadFile):
                raise HTTPException(status_code=400, detail="PGN text input must be plain text.")
            source_pgn = pgn_text or ""
            raw_pgn = source_pgn.encode("utf-8")
            if len(raw_pgn) > MAX_PGN_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail=f"PGN text exceeds the {_format_bytes(MAX_PGN_BYTES)} limit.",
                )
            if not source_pgn.strip():
                raise HTTPException(
                    status_code=400,
                    detail="Please paste PGN text or upload a .pgn file to decode.",
                )
            pgn_path.write_bytes(raw_pgn)
            pgn_size = len(raw_pgn)
    except Exception:
        job_manager._cleanup_dir(job.temp_dir)
        job_manager._jobs.pop(job.job_id, None)
        raise
    finally:
        await form.close()

    job_manager.start_decode_job(
        job,
        pgn_path=pgn_path,
        pgn_size=pgn_size,
        password=password,
    )
    return job.to_dict()


@app.get("/api/jobs/{job_id}")
async def get_job_status(job_id: str) -> dict[str, object]:
    job = job_manager.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found or expired.")
    return job.to_dict()


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str) -> dict[str, object]:
    job = job_manager.cancel(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found or expired.")
    return job.to_dict()


@app.get("/api/jobs/{job_id}/download")
async def download_job_output(job_id: str) -> FileResponse:
    job = job_manager.get(job_id)
    if job is None or job.status != "done" or job.output_path is None:
        raise HTTPException(status_code=404, detail="Download is not available or expired.")
    if not job.output_path.exists():
        raise HTTPException(status_code=404, detail="Download file is no longer available.")
    return FileResponse(
        path=job.output_path,
        media_type=job.download_media_type,
        filename=job.download_filename,
        content_disposition_type="attachment",
    )


@app.get("/api/jobs/{job_id}/preview")
async def preview_job_image(job_id: str) -> FileResponse:
    job = job_manager.get(job_id)
    if (
        job is None
        or job.status != "done"
        or job.output_path is None
        or not job.image_media_type
        or not job.output_path.exists()
    ):
        raise HTTPException(status_code=404, detail="Image preview is not available.")
    return FileResponse(
        path=job.output_path,
        media_type=job.image_media_type,
        content_disposition_type="inline",
    )


@app.post("/api/encode")
async def encode_endpoint(request: Request) -> dict[str, object]:
    _enforce_rate_limit(request)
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
        confirm_field = form.get("password_confirm")
        if isinstance(confirm_field, StarletteUploadFile):
            raise HTTPException(status_code=400, detail="Confirm password must be plain text.")
        password_confirm = confirm_field if "password_confirm" in form else None
        _validate_encode_password(password, password_confirm)
        recovery_per_block = _parse_recovery_per_block(form.get("recovery_per_block"))

        if mode == "text":
            text_field = form.get("text")
            if isinstance(text_field, StarletteUploadFile):
                raise HTTPException(status_code=400, detail="Text input must be plain text.")
            text_value = text_field or ""
            if not text_value.strip():
                raise HTTPException(status_code=400, detail="Add a message or file first.")
            raw = text_value.encode("utf-8")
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
            if len(raw) == 0:
                raise HTTPException(
                    status_code=400,
                    detail="The selected file is empty. Please choose a non-empty file.",
                )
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
            encode_to_packet_pgn,
            wrapped.bytes_data,
            recovery_per_block=recovery_per_block,
        )
        stats = await run_in_threadpool(inspect_pgn, pgn, original_size=len(raw))
        replays, replays_truncated = await run_in_threadpool(_extract_game_replays, pgn)

    return {
        "pgn": pgn,
        "games": games,
        "file_id": file_id,
        "recovery_per_block": recovery_per_block,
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
    _enforce_rate_limit(request)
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
        decoded_raw, packet_info = await run_in_threadpool(
            decode_packet_pgn, source_pgn, password=password
        )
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
        "recovery_per_block": packet_info.recovery_per_block if packet_info else 0,
        "block_count": packet_info.total_blocks if packet_info else 1,
        "data_game_count": packet_info.data_game_count if packet_info else stats.game_count,
        "recovery_game_count": packet_info.recovery_game_count if packet_info else 0,
        "recovered_games": packet_info.recovered_games if packet_info else 0,
        "missing_games": packet_info.missing_games if packet_info else 0,
        "damaged_games": packet_info.damaged_games if packet_info else 0,
        "stored_size": envelope.stored_size,
        "envelope_version": envelope.envelope_version,
        "is_image": is_image,
        "image_media_type": image_media_type,
        "is_text": is_text,
        "text_preview": text_preview,
        "data_base64": base64.b64encode(envelope.data).decode("ascii"),
        "stats": stats.to_dict(),
    }
