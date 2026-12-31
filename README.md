# Chess as Storage

Convert any text or file into **100% legal chess games (PGN)** and decode them back **byte-for-byte** — with optional encryption, SHA-256 checksums, out-of-order multi-game reassembly, optional Reed-Solomon recovery games, a move-by-move board viewer, and an interactive **How it works** step-by-step visualizer.

> Every piece of metadata (filename, file type, checksum, multi-game ordering, and recovery info) is stored **inside the chess moves themselves** — never just in PGN headers — so sites that rewrite headers or add comments won't break decoding.

## Demo & Screenshots

<!-- Replace these placeholder paths with your own captures when ready. -->

![Chess as Storage demo GIF](docs/demo.gif)
*Placeholder: animated walkthrough showing Encode → Board Viewer → Decode with missing game recovery.*

| Encode & Recovery | Decode & Image Preview | How it works |
| :---: | :---: | :---: |
| ![Encode tab screenshot](docs/encode-tab.png) | ![Decode tab screenshot](docs/decode-tab.png) | ![How it works tab screenshot](docs/how-it-works.png) |
| *Placeholder: text/file input, clipboard paste, password strength, recovery option.* | *Placeholder: decoded image preview, recovery banner, stats.* | *Placeholder: bit-by-bit byte chips, numbered legal moves, live board.* |

## Features

### Encoding & Decoding
- **Any text or file type** up to **3 MB** (`MAX_UPLOAD_BYTES`) — supports any language, emoji, images, PDFs, and raw binary.
- **Metadata inside moves:** filename and MIME type survive rewritten PGN headers and added comments.
- **Smart compression:** compresses with `zlib` (level 9) **only** when the compressed output is strictly smaller.
- **Optional encryption:** AES-256-GCM via [`cryptography`](https://pypi.org/project/cryptography/) with PBKDF2-HMAC-SHA256 (**600,000 iterations**). New encrypted files use a compact 53-byte `CHS3` header with a separate keyed 16-byte password-check value inside Game 1 so wrong passwords fail immediately.
- **Integrity verification:** embeds a **SHA-256** checksum inside the envelope to catch tampering or corruption.
- **Out-of-order multi-game assembly:** every game carries its own file ID and position inside its moves, so pasted games work in **any order** while missing or foreign-file games are clearly reported.
- **Optional recovery games (off by default):** powered by [`reedsolo`](https://pypi.org/project/reedsolo/) (`GF(2⁸)` Reed-Solomon erasure coding). Choose **1, 2, or 5** recovery games per block to survive missing or damaged games — including **Game 1**, even for encrypted files.
- **Full backward compatibility:** decodes every earlier format (`CHP4`, `CHP3`, `CHP2`, `CHP1`, `CHS3`, `CHS2`, `CHS1`, and raw Step 1 `encode_bytes()` PGNs).

### Web UI (No External Libraries)
- **Three sliding tabs:** **Encode**, **Decode**, and **How it works**, with a calm warm ivory/green theme, smooth transitions, reduced-motion support, and strict Content Security Policy headers.
- **Input polish:** drag-and-drop, **Ctrl+V** paste for screenshots/copied files, a **Paste from clipboard** button for images, live UTF-8 byte checks, empty-input rejection (while preserving exact spaces in valid messages), and inline image previews before encoding.
- **Password UX:** show/hide eye toggles on all password fields, confirm-password + minimum 8-character rule + strength meter on Encode only (never enforced on Decode).
- **Large-file ergonomics:** background jobs with live progress bar, pre-run time estimate, live ETA, and cancel button; 4 KB PGN preview cap for huge outputs; **Copy PGN** fetches full output up to 1 MB and disables gracefully above 1 MB.
- **Image previews & downloads:** inline previews for verified PNG, JPEG, GIF, and WebP files (never SVG) above the Download button.
- **Board Viewer:** inline-SVG move-by-move replay with last-move highlights, clickable move list, slider scrubber, speed selector (`0.5×`–`4×`), and keyboard shortcuts (`←`, `→`, `Home`, `End`, `Space`).
- **Save to Chess.com helper:** copies single games (or numbered games one by one up to 20 games) and opens `https://www.chess.com/analysis` with short instructions. Hidden above 20 games with a note to use **Download .pgn** instead.
- **Interactive "How it works" tab:** enter **1–8 UTF-8 bytes** (default `"Hi"`) and step through the **real codec functions** move by move — showing each byte as bits, `floor(log₂(n))` bits available, the UCI-sorted numbered legal moves, the chosen move, the live board updating, and decoding back to the exact bytes. Includes **Back**, **Next**, calm **Autoplay** (`1.4s` default, plus `2.2s` and `0.8s`), and quick jumps between Encoding and Decoding.

## Architecture & Flow Diagram

```mermaid
flowchart TD
    A["Input: text or file (up to 3 MB)"] --> B["Envelope (CHS2 / CHS3)<br/>chess_storage/envelope.py<br/>• Kind, filename, MIME type, SHA-256<br/>• Optional zlib compression (if smaller)<br/>• Optional AES-256-GCM + PBKDF2-SHA256"]
    B --> C{"Recovery games?"}
    C -- "Off (default)" --> D["Packets (CHP3)<br/>chess_storage/packets.py<br/>• 13 B header: attempt, file ID, index, total<br/>• 128 B target chunk/game"]
    C -- "1, 2, or 5 / block" --> E["Recovery Packets (CHP4)<br/>chess_storage/recovery.py<br/>• Splits into blocks (≤ 255 shards each)<br/>• Adds Reed-Solomon parity games<br/>• 22 B self-describing header + CRC32"]
    D --> F["Legal-Move Codec<br/>chess_storage/codec.py<br/>• 4 B big-endian length prefix<br/>• Legal moves sorted by UCI<br/>• Stores floor(log₂(n)) bits per move"]
    E --> F
    F --> G["Legal Chess Games (PGN)<br/>Parallel encoding via ProcessPoolExecutor"]
    G --> H["Decode (any order)<br/>• Isolates & drops damaged CHP4 games<br/>• Rebuilds missing data via Reed-Solomon<br/>• Checks password early on Block 1<br/>• Verifies SHA-256 checksum"]
    H --> I["Exact Original Bytes + Filename"]
```

## How Encoding & Recovery Work

### 1. Legal-move encoding (`chess_storage/codec.py`)
1. Prepend a **4-byte big-endian length** so the decoder knows exactly where the data ends and ignores padding bits.
2. At each board position, list all legal moves and sort them alphabetically by **UCI notation** (`a2a3`, `a2a4`, ...).
3. With `n` legal moves, store `floor(log₂(n))` bits by choosing the legal move at that index (`0` bits if a move is forced, `1` possible move). Moves at indices `≥ 2^bits` are skipped so every bit sequence maps cleanly and uniquely.
4. On the final move, any remaining tail bits are right-padded with `0`s. The decoder replays the moves, rebuilds the bits, and stops once `4 + length` bytes are recovered.

### 2. Multi-game packets (`chess_storage/packets.py`)
Because a chess game can end in checkmate, stalemate, or draw before a file finishes, data is packed into independent single-game packets:
- **`CHP3` (default, 13-byte header):** stores a 1-byte retry `attempt` right after the magic bytes (so retries diverge on move 1), 4-byte `file_id`, 2-byte `game_index`, and 2-byte `total_games`. Target chunk is **128 bytes/game**.
- Encoding and decoding run in parallel across up to 12 worker processes (`max(2, min(12, cpus - 2))`) when a job has **24 or more games**.

### 3. Optional Reed-Solomon recovery (`chess_storage/recovery.py`)
When enabled (`1`, `2`, or `5` recovery games per block):
- The payload is split into balanced blocks so each block stays within GF(2⁸) Reed-Solomon's **255 shards per block** limit (`data_shards + parity_shards ≤ 255`), using [`reedsolo`](https://pypi.org/project/reedsolo/) (`1.7.0`).
- Every `CHP4` game (target chunk **119 bytes/game**) carries a **22-byte self-describing header** (`attempt`, `file_id`, `block_index`, `total_blocks`, `shard_index`, `data_shards`, `parity_shards`, `block_data_len`, and a **CRC32** checksum over header + shard payload).
- Because every game describes itself, recovery works **even if Game 1 is missing or damaged** — including for encrypted files (Block 1 is rebuilt first, and then the `CHS3` password check runs on the recovered header).
- Any game that fails PGN syntax validation, has an illegal move, is truncated, or fails its CRC32 check is treated as **damaged/missing** and rebuilt from the remaining games in its block.
- If too many games in a block are lost, decoding fails with a clear error showing **which block failed** and **how many more games are needed**.

### Backward compatibility

| Format | Description | Status |
| :--- | :--- | :--- |
| **`CHP4` + `CHS3` / `CHS2`** | Self-describing Reed-Solomon recovery blocks with CRC32 | Current (when recovery is `1`, `2`, or `5`) |
| **`CHP3` + `CHS3` / `CHS2`** | Single-game packets with early retry divergence & `CHS3` early password check | Current (default, recovery off) |
| **`CHP2` / `CHP1`** | Earlier multi-game packet layouts | Read-only (fully decodable) |
| **`CHS2` / `CHS1`** | Earlier envelope formats (JSON encryption header / no compression) | Read-only (fully decodable) |
| **Raw Step 1 `encode_bytes()`** | Plain length-prefixed bitstream with no envelope | Read-only (fully decodable) |

## Project Structure

```text
chess-storage/
├── chess_storage/
│   ├── __init__.py      # Public codec exports
│   ├── codec.py         # Pure bytes <-> PGN legal-move encoder/decoder
│   ├── envelope.py      # CHS3/CHS2/CHS1 metadata, zlib, AES-256-GCM, SHA-256
│   ├── packets.py       # CHP3/CHP2/CHP1 framing, CHP4 orchestration, streaming I/O
│   ├── recovery.py      # CHP4 Reed-Solomon block coding (reedsolo) & CRC32
│   └── trace.py         # Real-codec step tracer for the 'How it works' tab (≤ 8 B)
├── app/
│   ├── main.py          # FastAPI routes, limits, security headers, validation
│   ├── jobs.py          # Background job runner, progress/ETA, cancel, downloads
│   └── static/
│       ├── index.html   # Encode, Decode, and How it works UI
│       ├── styles.css   # Warm ivory/green responsive styles & transitions
│       ├── app.js       # API client, clipboard paste, board viewer, How it works
│       ├── intro.js     # Optional once-per-session canvas intro (Skip / Esc / Replay)
│       └── processing.js# Canvas animation shown while encoding/decoding
├── tests/
│   ├── test_codec.py        # Core codec round-trips and error checks
│   ├── test_api.py          # API, envelopes, encryption, security, jobs, input UX
│   ├── test_recovery.py     # CHP4 recovery, damage, encryption, multi-block tests
│   └── test_how_it_works.py # Real-codec trace verification & UI checks
└── requirements.txt     # Pinned Python dependencies (UTF-8)
```

## How to Run

### 1. Set up the virtual environment

**Windows (PowerShell):**
```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### 2. Run all tests (75 tests)

**Windows (PowerShell):**
```powershell
.venv\Scripts\python -m pytest -v
```

**macOS / Linux:**
```bash
.venv/bin/python -m pytest -v
```

### 3. Start the web app

**Windows (PowerShell):**
```powershell
.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**macOS / Linux:**
```bash
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Then open `http://127.0.0.1:8000` in your browser. (Add `--reload` during development.)

### 4. Use the core codec directly from Python

```python
from chess_storage import decode_pgn, encode_bytes

pgn = encode_bytes(b"hello world!")
assert decode_pgn(pgn) == b"hello world!"
```

## Measured Performance (3 MB Random Binary)

Tested locally on Python 3.12 with up to 12 worker processes (`incompressible` random bytes, no compression savings):

| Mode | Blocks | Total Games | PGN Size | Ratio | Encode Time | Decode Time |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Recovery off (`CHP3`) | — | 24,578 | 50.6 MB | 16.08× | 262.9 s | 203.2 s |
| Recovery = 5/block (`CHP4`) | 133 | 33,782 *(33,117 data + 665 recovery)* | 55.1 MB | 17.51× | 276.0 s | 218.8 s *(7 missing, 1 damaged, shuffled)* |

*(Compressible text/logs/JSON are much smaller and faster because `zlib` shrinks them before encoding.)*

## Deploy on Render (Free Tier)

This repository includes [render.yaml](render.yaml) configured for Render's free tier (`0.1 CPU`, `512 MB` RAM):

- **Upload / PGN / decompression limits:** `16 KB` uploads (`CHESS_STORAGE_MAX_UPLOAD_BYTES=16384`), `512 KB` PGN limit (`~293 KB` worst-case for 16 KB encrypted with 5 recovery games), `256 KB` decompressed limit.
- **Resource bounds:** `CHESS_STORAGE_MAX_WORKERS=1` (no subprocess spawning), `CHESS_STORAGE_MAX_CONCURRENT_JOBS=1`, `CHESS_STORAGE_MAX_JOBS_KEPT=4`, `CHESS_STORAGE_JOB_TTL_SECONDS=300` with automatic background cleanup of temporary files.
- **Rate limiting:** per-visitor sliding window (`10` requests / `60s`) respecting Render's proxy headers (`True-Client-Ip`, `CF-Connecting-Ip`, `X-Forwarded-For`).
- **Public banner:** `CHESS_STORAGE_PUBLIC_SITE=true` displays the public size limit and a reminder not to upload private files.

All settings fall back to the larger local defaults (`3 MB` upload, `96 MB` PGN, `32 MB` decompressed, parallel workers, rate limiting off) when those environment variables are unset.

## License

Licensed under the **GNU General Public License v3.0 (GPL-3.0)** — see [LICENSE](LICENSE). This project depends on [`python-chess`](https://github.com/niklasf/python-chess), which is licensed under GPL-3.0+.

## Honest Limitations

- **Large expansion ratio:** raw binary data expands by roughly **16×** (`~17.5×` with `5` recovery games per block), and even more for tiny inputs due to metadata, SHA-256, and packet headers. Compression only helps compressible data (text, JSON, logs); PNG, JPEG, ZIP, and random binary do not shrink.
- **Slow for large files:** pure-Python legal-move generation (`python-chess`) makes a full **3 MB** incompressible file take **~4–5 minutes to encode** and **~3.5 minutes to decode**, producing **50–55 MB** of PGN text.
- **Bounded limits:** uploads are capped at **3 MB** (`MAX_UPLOAD_BYTES`), PGN inputs at **96 MB** (`MAX_PGN_BYTES`), HTTP bodies at **96.25 MB**, decompressed output at **32 MB**, and inline text previews at **64 KB**. **How it works** is capped at **8 UTF-8 bytes**.
- **Manual Chess.com saving:** this app does not log into Chess.com or call private APIs. You copy games one at a time and save them yourself. For **more than 20 games**, the Save to Chess.com button is hidden because saving manually is practically impossible — use **Download .pgn** instead.
- **Recovery limits are per block:** choosing `1`, `2`, or `5` recovery games protects against losing that many games **within each block** (up to 255 total games per block). Losing more than that inside a single block — or losing every game of a block — makes that block unrecoverable.
- **Board viewer & preview caps:** to keep the browser responsive, the Board Viewer displays the **first 20 games**, the PGN preview shows the **first 4 KB**, and **Copy PGN** is disabled above **1 MB** (all games are still inside the downloadable `.pgn`).
- **Not stealthy steganography:** every generated game is 100% legal chess, but move choices look random and unnatural to players or chess engines.
- **No password recovery:** AES-256-GCM encryption cannot be bypassed; a forgotten password means the data cannot be recovered.
- **No SVG previews:** inline image previews only render verified PNG, JPEG, GIF, and WebP files to avoid active SVG content.
- **Single-game packet packing retries:** if a game hits an early checkmate/stalemate before its chunk finishes, the packer tries up to **256** opening-diverging attempts per game and, if needed, splits into smaller chunks (up to **16** split retries).
