"""Background job manager for long-running encode and decode requests."""

from __future__ import annotations

import atexit
from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import uuid

from chess_storage import ChessStorageError
from chess_storage.codec import encode_bytes_single_game_with_stats, read_game_silent, decode_single_game_obj
from chess_storage.envelope import (
    DecryptionError,
    PasswordRequiredError,
    is_previewable_utf8,
    unwrap_payload,
    wrap_payload_with_info,
)
from chess_storage.packets import (
    DEFAULT_TARGET_CHUNK_BYTES,
    JobCancelledError,
    _worker_count,
    decode_packet_file,
    encode_to_packet_file,
)

def _env_int(name: str, default: int, *, min_value: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = int(raw.strip())
    if value < min_value:
        raise ValueError(f"{name} must be >= {min_value} (got {raw!r}).")
    return value


MAX_JOBS_KEPT = _env_int("CHESS_STORAGE_MAX_JOBS_KEPT", 8)
JOB_TTL_SECONDS = _env_int("CHESS_STORAGE_JOB_TTL_SECONDS", 30 * 60)
MAX_CONCURRENT_JOBS = _env_int("CHESS_STORAGE_MAX_CONCURRENT_JOBS", 2)
MAX_TEXT_PREVIEW_BYTES = _env_int("CHESS_STORAGE_MAX_TEXT_PREVIEW_BYTES", 64 * 1024)

_speed_lock = threading.Lock()
_cached_speed: dict[str, float | int] | None = None


def get_speed_estimate() -> dict[str, float | int]:
    """Quick one-time micro-benchmark (~0.15s) to estimate encode/decode throughput."""
    global _cached_speed
    with _speed_lock:
        if _cached_speed is not None:
            return _cached_speed

        import io
        import os

        sample_packets = [
            b"CHP3\x00\x01\x02\x03\x04\x00\x01\x00\x04" + os.urandom(DEFAULT_TARGET_CHUNK_BYTES)
            for _ in range(4)
        ]

        encoded_pgns: list[str] = []
        t0 = time.perf_counter()
        for pkt in sample_packets:
            res = encode_bytes_single_game_with_stats(pkt)
            if res is not None:
                encoded_pgns.append(res[0])
        enc_dt = max(0.01, time.perf_counter() - t0)

        t1 = time.perf_counter()
        for pgn in encoded_pgns:
            g = read_game_silent(io.StringIO(pgn))
            if g is not None:
                decode_single_game_obj(g)
        dec_dt = max(0.01, time.perf_counter() - t1)

        count = max(1, len(encoded_pgns))
        # Account for practical multi-process efficiency (~75% of linear scaling).
        workers = max(1.0, _worker_count() * 0.75)
        enc_single = count / enc_dt
        dec_single = count / dec_dt

        _cached_speed = {
            "bytes_per_game": DEFAULT_TARGET_CHUNK_BYTES,
            "encode_games_per_sec": round(enc_single, 1),
            "decode_games_per_sec": round(dec_single, 1),
            "encode_games_per_sec_parallel": round(enc_single * workers, 1),
            "decode_games_per_sec_parallel": round(dec_single * workers, 1),
            "parallel_threshold_games": 24,
        }
        return _cached_speed


def detect_previewable_image_type(data: bytes) -> str | None:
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


@dataclass
class JobState:
    job_id: str
    job_kind: str  # "encode" or "decode"
    temp_dir: Path
    status: str = "queued"  # queued | running | done | error | cancelled
    progress: float = 0.0
    completed_games: int = 0
    total_games: int = 0
    message: str = "Queued…"
    error: str | None = None
    error_code: str | None = None
    result: dict[str, object] | None = None
    output_path: Path | None = None
    download_filename: str = "output.bin"
    download_media_type: str = "application/octet-stream"
    image_media_type: str | None = None
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    work_started_at: float | None = None
    finished_at: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)

    def to_dict(self) -> dict[str, object]:
        elapsed_seconds: float | None = None
        eta_seconds: int | None = None
        if self.status == "running" and self.started_at is not None:
            now = time.monotonic()
            elapsed_seconds = round(max(0.0, now - self.started_at), 1)
            if (
                self.work_started_at is not None
                and self.total_games > 0
                and self.completed_games > 0
                and self.completed_games < self.total_games
            ):
                work_elapsed = now - self.work_started_at
                # Wait briefly before showing ETA so startup jitter doesn't distort it.
                min_samples = min(self.total_games, max(2, int(self.total_games * 0.02)))
                if self.completed_games >= min_samples and work_elapsed > 0.1:
                    rate = self.completed_games / work_elapsed
                    eta_seconds = max(0, round((self.total_games - self.completed_games) / rate))
        elif self.status == "done" and self.started_at is not None:
            eta_seconds = 0

        return {
            "job_id": self.job_id,
            "kind": self.job_kind,
            "status": self.status,
            "progress": round(min(1.0, max(0.0, self.progress)), 4),
            "completed_games": self.completed_games,
            "total_games": self.total_games,
            "elapsed_seconds": elapsed_seconds,
            "eta_seconds": eta_seconds,
            "message": self.message,
            "error": self.error,
            "error_code": self.error_code,
            "result": self.result if self.status == "done" else None,
        }


class JobManager:
    """In-memory job registry storing large outputs on temporary disk files."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, JobState] = {}
        self._job_semaphore = threading.Semaphore(MAX_CONCURRENT_JOBS)
        self._stop_sweeper = threading.Event()
        self._sweeper_thread: threading.Thread | None = None

    def _start_sweeper_locked(self) -> None:
        if self._sweeper_thread is not None and self._sweeper_thread.is_alive():
            return
        interval = min(30.0, max(1.0, JOB_TTL_SECONDS / 4))

        def _sweep() -> None:
            while not self._stop_sweeper.wait(timeout=interval):
                with self._lock:
                    self._prune_locked()

        self._stop_sweeper.clear()
        self._sweeper_thread = threading.Thread(
            target=_sweep, daemon=True, name="job-temp-sweeper"
        )
        self._sweeper_thread.start()

    def cleanup_all(self) -> None:
        self._stop_sweeper.set()
        with self._lock:
            for job in self._jobs.values():
                self._cleanup_dir(job.temp_dir)
            self._jobs.clear()

    def prune_expired(self) -> int:
        with self._lock:
            before = len(self._jobs)
            self._prune_locked()
            return before - len(self._jobs)

    def _cleanup_dir(self, path: Path) -> None:
        shutil.rmtree(path, ignore_errors=True)

    def _prune_locked(self) -> None:
        now = time.time()
        expired = [
            jid
            for jid, job in self._jobs.items()
            if job.finished_at is not None and (now - job.finished_at) > JOB_TTL_SECONDS
        ]
        for jid in expired:
            job = self._jobs.pop(jid)
            self._cleanup_dir(job.temp_dir)

        finished = sorted(
            (job for job in self._jobs.values() if job.finished_at is not None),
            key=lambda j: j.finished_at or 0.0,
        )
        while len(self._jobs) > MAX_JOBS_KEPT and finished:
            oldest = finished.pop(0)
            self._jobs.pop(oldest.job_id, None)
            self._cleanup_dir(oldest.temp_dir)

    def create_job(self, job_kind: str) -> JobState:
        job_id = uuid.uuid4().hex
        temp_dir = Path(tempfile.mkdtemp(prefix=f"chess-storage-{job_kind}-"))
        job = JobState(job_id=job_id, job_kind=job_kind, temp_dir=temp_dir)
        with self._lock:
            self._prune_locked()
            self._jobs[job_id] = job
            self._start_sweeper_locked()
        return job

    def get(self, job_id: str) -> JobState | None:
        with self._lock:
            self._prune_locked()
            return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> JobState | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            job.cancel_event.set()
            if job.status in ("queued", "running"):
                job.message = "Cancelling…"
            return job

    def start_encode_job(
        self,
        job: JobState,
        *,
        mode: str,
        filename: str,
        pgn_filename: str,
        content_type: str,
        input_path: Path,
        original_size: int,
        password: str | None,
        recovery_per_block: int = 0,
    ) -> None:
        def runner() -> None:
            acquired = False
            try:
                while not acquired:
                    if job.cancel_event.is_set():
                        raise JobCancelledError("Job cancelled.")
                    acquired = self._job_semaphore.acquire(blocking=False)
                    if not acquired:
                        with self._lock:
                            if job.status == "queued":
                                job.message = "Waiting for another job to finish…"
                        time.sleep(0.2)

                with self._lock:
                    if job.cancel_event.is_set():
                        raise JobCancelledError("Job cancelled.")
                    job.status = "running"
                    job.started_at = time.monotonic()
                    job.message = "Preparing data (compressing / encrypting)…"

                raw = input_path.read_bytes()
                input_path.unlink(missing_ok=True)

                wrapped = wrap_payload_with_info(
                    kind=mode,
                    filename=filename,
                    content_type=content_type,
                    data=raw,
                    password=password,
                )
                del raw

                output_path = job.temp_dir / "encoded.pgn"

                def on_progress(done: int, total: int) -> None:
                    with self._lock:
                        if job.cancel_event.is_set():
                            return
                        if job.work_started_at is None:
                            job.work_started_at = time.monotonic()
                        job.completed_games = done
                        job.total_games = total
                        job.progress = done / total if total > 0 else 0.0
                        job.message = f"Encoding game {done:,} / {total:,}…"

                res = encode_to_packet_file(
                    wrapped.bytes_data,
                    output_path,
                    recovery_per_block=recovery_per_block,
                    progress_cb=on_progress,
                    cancel_event=job.cancel_event,
                )

                ratio = (
                    round(res.pgn_size / original_size, 2)
                    if original_size > 0
                    else None
                )
                with self._lock:
                    if job.cancel_event.is_set():
                        raise JobCancelledError("Job cancelled.")
                    job.output_path = output_path
                    job.download_filename = pgn_filename
                    job.download_media_type = "application/x-chess-pgn; charset=utf-8"
                    job.status = "done"
                    job.progress = 1.0
                    job.completed_games = res.game_count
                    job.total_games = res.game_count
                    job.message = "Encoding complete."
                    job.finished_at = time.time()
                    job.result = {
                        "file_id": res.file_id,
                        "filename": filename,
                        "pgn_filename": pgn_filename,
                        "content_type": content_type,
                        "kind": mode,
                        "compressed": wrapped.compressed,
                        "encrypted": wrapped.encrypted,
                        "sha256": wrapped.sha256,
                        "stored_size": wrapped.stored_size,
                        "pgn_preview": res.pgn_preview,
                        "pgn_truncated": res.pgn_truncated,
                        "games": res.games,
                        "game_labels": res.game_labels,
                        "recovery_per_block": res.recovery_per_block,
                        "block_count": res.block_count,
                        "data_game_count": res.data_game_count,
                        "recovery_game_count": res.recovery_game_count,
                        "replays": res.replays,
                        "replays_truncated": res.replays_truncated,
                        "download_url": f"/api/jobs/{job.job_id}/download",
                        "stats": {
                            "original_size": original_size,
                            "pgn_size": res.pgn_size,
                            "expansion_ratio": ratio,
                            "move_count": res.move_count,
                            "full_moves": res.full_moves,
                            "game_count": res.game_count,
                        },
                    }
            except JobCancelledError:
                with self._lock:
                    job.status = "cancelled"
                    job.message = "Encoding cancelled."
                    job.error = None
                    job.finished_at = time.time()
                self._cleanup_dir(job.temp_dir)
            except ChessStorageError as exc:
                with self._lock:
                    job.status = "error"
                    job.error = str(exc)
                    job.message = "Encoding failed."
                    job.finished_at = time.time()
                self._cleanup_dir(job.temp_dir)
            except Exception:
                with self._lock:
                    job.status = "error"
                    job.error = "Something went wrong while encoding your data."
                    job.message = "Encoding failed."
                    job.finished_at = time.time()
                self._cleanup_dir(job.temp_dir)
            finally:
                if acquired:
                    self._job_semaphore.release()

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()

    def start_decode_job(
        self,
        job: JobState,
        *,
        pgn_path: Path,
        pgn_size: int,
        password: str | None,
    ) -> None:
        def runner() -> None:
            acquired = False
            try:
                while not acquired:
                    if job.cancel_event.is_set():
                        raise JobCancelledError("Job cancelled.")
                    acquired = self._job_semaphore.acquire(blocking=False)
                    if not acquired:
                        with self._lock:
                            if job.status == "queued":
                                job.message = "Waiting for another job to finish…"
                        time.sleep(0.2)

                with self._lock:
                    if job.cancel_event.is_set():
                        raise JobCancelledError("Job cancelled.")
                    job.status = "running"
                    job.started_at = time.monotonic()
                    job.message = "Checking PGN and decoding games…"

                def on_progress(done: int, total: int) -> None:
                    with self._lock:
                        if job.cancel_event.is_set():
                            return
                        if job.work_started_at is None:
                            job.work_started_at = time.monotonic()
                        job.completed_games = done
                        job.total_games = total
                        job.progress = min(0.95, (done / total) * 0.95) if total > 0 else 0.0
                        job.message = f"Decoding game {done:,} / {total:,}…"

                res = decode_packet_file(
                    pgn_path,
                    password=password,
                    progress_cb=on_progress,
                    cancel_event=job.cancel_event,
                )
                pgn_path.unlink(missing_ok=True)

                with self._lock:
                    if job.cancel_event.is_set():
                        raise JobCancelledError("Job cancelled.")
                    job.message = "Unwrapping, verifying checksum / decrypting…"
                    job.progress = 0.97

                envelope = unwrap_payload(res.decoded_bytes, password=password)
                output_path = job.temp_dir / "decoded.bin"
                output_path.write_bytes(envelope.data)

                image_media_type = detect_previewable_image_type(envelope.data)
                is_image = image_media_type is not None
                is_text = (
                    (not is_image)
                    and len(envelope.data) <= MAX_TEXT_PREVIEW_BYTES
                    and is_previewable_utf8(envelope.data)
                )
                text_preview = envelope.data.decode("utf-8") if is_text else None
                orig_size = len(envelope.data)
                ratio = round(pgn_size / orig_size, 2) if orig_size > 0 else None

                with self._lock:
                    if job.cancel_event.is_set():
                        raise JobCancelledError("Job cancelled.")
                    job.output_path = output_path
                    job.download_filename = envelope.filename
                    job.download_media_type = envelope.content_type
                    job.image_media_type = image_media_type
                    job.status = "done"
                    job.progress = 1.0
                    job.completed_games = res.game_count
                    job.total_games = res.game_count
                    job.message = "Decoding complete."
                    job.finished_at = time.time()
                    job.result = {
                        "kind": envelope.kind,
                        "filename": envelope.filename,
                        "content_type": envelope.content_type,
                        "has_envelope": envelope.has_envelope,
                        "compressed": envelope.compressed,
                        "encrypted": envelope.encrypted,
                        "checksum_verified": envelope.checksum_verified,
                        "sha256": envelope.sha256,
                        "file_id": res.packet_info.file_id if res.packet_info else None,
                        "reordered": res.packet_info.reordered if res.packet_info else False,
                        "recovery_per_block": res.packet_info.recovery_per_block if res.packet_info else 0,
                        "block_count": res.packet_info.total_blocks if res.packet_info else 1,
                        "data_game_count": res.packet_info.data_game_count if res.packet_info else res.game_count,
                        "recovery_game_count": res.packet_info.recovery_game_count if res.packet_info else 0,
                        "recovered_games": res.packet_info.recovered_games if res.packet_info else 0,
                        "missing_games": res.packet_info.missing_games if res.packet_info else 0,
                        "damaged_games": res.packet_info.damaged_games if res.packet_info else 0,
                        "stored_size": envelope.stored_size,
                        "envelope_version": envelope.envelope_version,
                        "is_image": is_image,
                        "image_media_type": image_media_type,
                        "is_text": is_text,
                        "text_preview": text_preview,
                        "download_url": f"/api/jobs/{job.job_id}/download",
                        "preview_url": f"/api/jobs/{job.job_id}/preview" if is_image else None,
                        "stats": {
                            "original_size": orig_size,
                            "pgn_size": pgn_size,
                            "expansion_ratio": ratio,
                            "move_count": res.move_count,
                            "full_moves": res.full_moves,
                            "game_count": res.game_count,
                        },
                    }
            except JobCancelledError:
                with self._lock:
                    job.status = "cancelled"
                    job.message = "Decoding cancelled."
                    job.error = None
                    job.finished_at = time.time()
                self._cleanup_dir(job.temp_dir)
            except PasswordRequiredError as exc:
                with self._lock:
                    job.status = "error"
                    job.error = str(exc)
                    job.error_code = "password_required"
                    job.message = "Password required."
                    job.finished_at = time.time()
                self._cleanup_dir(job.temp_dir)
            except DecryptionError as exc:
                with self._lock:
                    job.status = "error"
                    job.error = str(exc)
                    job.error_code = "wrong_password"
                    job.message = "Decryption failed."
                    job.finished_at = time.time()
                self._cleanup_dir(job.temp_dir)
            except ChessStorageError as exc:
                with self._lock:
                    job.status = "error"
                    job.error = str(exc)
                    job.message = "Decoding failed."
                    job.finished_at = time.time()
                self._cleanup_dir(job.temp_dir)
            except Exception:
                with self._lock:
                    job.status = "error"
                    job.error = "Something went wrong while decoding your PGN."
                    job.message = "Decoding failed."
                    job.finished_at = time.time()
                self._cleanup_dir(job.temp_dir)
            finally:
                if acquired:
                    self._job_semaphore.release()

        thread = threading.Thread(target=runner, daemon=True)
        thread.start()


job_manager = JobManager()
atexit.register(job_manager.cleanup_all)
