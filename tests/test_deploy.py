"""Tests for environment-configurable limits, rate limiting, temp cleanup, and Render config."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient

from app.main import app


def test_healthz_and_render_files_present() -> None:
    client = TestClient(app)
    res = client.get("/healthz")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}

    root = Path(__file__).resolve().parent.parent
    render_yaml = (root / "render.yaml").read_text(encoding="utf-8")
    assert "plan: free" in render_yaml
    assert 'PYTHON_VERSION' in render_yaml
    assert 'value: "16384"' in render_yaml
    assert 'value: "524288"' in render_yaml
    assert 'value: "262144"' in render_yaml
    assert 'value: "1"' in render_yaml
    assert "CHESS_STORAGE_RATE_LIMIT_ENABLED" in render_yaml
    assert "CHESS_STORAGE_PUBLIC_SITE" in render_yaml
    assert "healthCheckPath: /healthz" in render_yaml

    license_text = (root / "LICENSE").read_text(encoding="utf-8")
    assert "GNU GENERAL PUBLIC LICENSE" in license_text
    assert "Version 3, 29 June 2007" in license_text

    html = client.get("/").text
    assert 'id="public-site-banner"' in html


def test_public_render_settings_enforced_in_subprocess() -> None:
    """Verify public Render env vars (16 KB limit, enc+RS5, 1 worker, 1 job, rate limit, cleanup)."""
    env = os.environ.copy()
    env.update(
        {
            "CHESS_STORAGE_MAX_UPLOAD_BYTES": "16384",
            "CHESS_STORAGE_MAX_PGN_BYTES": "524288",
            "CHESS_STORAGE_MAX_DECOMPRESSED_BYTES": "262144",
            "CHESS_STORAGE_MAX_WORKERS": "1",
            "CHESS_STORAGE_MAX_CONCURRENT_JOBS": "1",
            "CHESS_STORAGE_MAX_JOBS_KEPT": "2",
            "CHESS_STORAGE_JOB_TTL_SECONDS": "1",
            "CHESS_STORAGE_RATE_LIMIT_ENABLED": "true",
            "CHESS_STORAGE_RATE_LIMIT_MAX_REQUESTS": "3",
            "CHESS_STORAGE_RATE_LIMIT_WINDOW_SECONDS": "60",
            "CHESS_STORAGE_TRUST_PROXY_HEADERS": "true",
            "CHESS_STORAGE_PUBLIC_SITE": "true",
        }
    )

    script = r"""
import base64, json, os, time, zlib
from fastapi.testclient import TestClient
from app.main import app, MAX_UPLOAD_BYTES, MAX_PGN_BYTES
from app.jobs import job_manager, MAX_CONCURRENT_JOBS, JOB_TTL_SECONDS
from chess_storage.envelope import MAX_DECOMPRESSED_BYTES, unwrap_payload
from chess_storage.packets import _worker_count, _should_parallelize

assert MAX_UPLOAD_BYTES == 16384
assert MAX_PGN_BYTES == 524288
assert MAX_DECOMPRESSED_BYTES == 262144
assert MAX_CONCURRENT_JOBS == 1
assert JOB_TTL_SECONDS == 1
assert _worker_count() == 1
assert _should_parallelize(500) is False

client = TestClient(app)

# Config exposes public settings accurately.
cfg = client.get('/api/config').json()
assert cfg['max_upload_bytes'] == 16384
assert cfg['max_pgn_bytes'] == 524288
assert cfg['max_decompressed_bytes'] == 262144
assert cfg['max_concurrent_jobs'] == 1
assert cfg['public_site'] is True
assert cfg['rate_limit_enabled'] is True

# Oversized upload (> 16 KB) is rejected with 413.
too_big = client.post(
    '/api/encode',
    data={'mode': 'file'},
    files={'file': ('big.bin', os.urandom(16385), 'application/octet-stream')},
    headers={'True-Client-Ip': '203.0.113.10'},
)
assert too_big.status_code == 413

# Worst-case 16 KB random binary + encryption + 5 recovery games fits inside 512 KB PGN
# and recovers cleanly even with Game 1 removed (1 worker, no ProcessPool).
payload_16k = os.urandom(16384)
enc = client.post(
    '/api/encode',
    data={
        'mode': 'file',
        'password': 'strong-render-password',
        'password_confirm': 'strong-render-password',
        'recovery_per_block': '5',
    },
    files={'file': ('exact16k.bin', payload_16k, 'application/octet-stream')},
    headers={'True-Client-Ip': '203.0.113.10'},
)
assert enc.status_code == 200
pgn_bytes = len(enc.json()['pgn'].encode('utf-8'))
assert pgn_bytes < MAX_PGN_BYTES
games_missing_g1 = enc.json()['games'][1:]
dec = client.post(
    '/api/decode',
    data={'pgn_text': '\n\n'.join(games_missing_g1), 'password': 'strong-render-password'},
    headers={'True-Client-Ip': '203.0.113.10'},
)
assert dec.status_code == 200
assert dec.json()['encrypted'] is True
assert dec.json()['recovered_games'] == 1
assert base64.b64decode(dec.json()['data_base64']) == payload_16k

# 4th request from SAME visitor IP hits rate limit (429 + Retry-After).
rl = client.post(
    '/api/encode',
    data={'mode': 'text', 'text': 'blocked'},
    headers={'True-Client-Ip': '203.0.113.10'},
)
assert rl.status_code == 429
assert 'Retry-After' in rl.headers

# Different visitor IP behind Render proxy is NOT blocked.
other = client.post(
    '/api/encode',
    data={'mode': 'text', 'text': 'allowed!'},
    headers={'X-Forwarded-For': '198.51.100.7, 172.71.0.1'},
)
assert other.status_code == 200

# Temp directory created by a job is automatically removed after TTL expires.
start = client.post(
    '/api/jobs/encode',
    data={'mode': 'text', 'text': 'temp cleanup test'},
    headers={'CF-Connecting-Ip': '192.0.2.55'},
)
assert start.status_code == 202
job_id = start.json()['job_id']
job = job_manager.get(job_id)
temp_dir = job.temp_dir
deadline = time.monotonic() + 10.0
while time.monotonic() < deadline:
    st = client.get(f'/api/jobs/{job_id}').json()
    if st['status'] == 'done':
        break
    time.sleep(0.05)
assert st['status'] == 'done'
assert temp_dir.exists()
time.sleep(1.5)
job_manager.prune_expired()
assert not temp_dir.exists()

# Decompression limit (256 KB) blocks a 300 KB zero-filled compressed payload.
meta = json.dumps({'kind': 'file', 'filename': 'bomb.bin', 'content_type': 'application/octet-stream', 'compressed': True}).encode('utf-8')
env_bytes = b'CHS2' + len(meta).to_bytes(4, 'big') + meta + zlib.compress(b'\x00' * (300 * 1024), 9)
try:
    unwrap_payload(env_bytes)
    raise AssertionError('Expected decompression limit error')
except Exception as exc:
    assert 'limit' in str(exc).lower() or 'large' in str(exc).lower()

print(f'PUBLIC_SETTINGS_OK pgn_bytes={pgn_bytes}')
"""
    root = Path(__file__).resolve().parent.parent
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, f"STDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    assert "PUBLIC_SETTINGS_OK" in result.stdout
