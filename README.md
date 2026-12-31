# Chess as Storage

Encode any text or file into legal chess games (PGN) and decode them back byte-for-byte — complete with a FastAPI web UI, image previews, optional password encryption, integrity checks, out-of-order multi-game reassembly, and a move-by-move board viewer.

## How it works

Chess as Storage stacks four small, versioned layers. Every piece of metadata lives **inside the chess moves**, never just in PGN headers, so renaming games, editing headers, or adding comments on other sites (like Chess.com or Lichess) will not break decoding.

```
Original bytes (text or file)
        │
        ▼  1. Envelope (CHS2)        chess_storage/envelope.py
           • Metadata: kind, filename, MIME type
           • SHA-256 checksum of original bytes
           • Optional zlib compression (only if strictly smaller)
           • Optional AES-256-GCM encryption (PBKDF2-SHA256, 600,000 iterations)
        │
        ▼  2. Packet framing (CHP1)  chess_storage/packets.py
           • Splits the envelope into self-contained single-game packets
           • Stores file ID (4 B), game index (2 B), and total games (2 B)
        │
        ▼  3. Legal-move codec       chess_storage/codec.py
           • 4-byte big-endian byte length prefix
           • Legal moves sorted by UCI notation
           • Each move stores floor(log2(n)) bits (0 bits for a forced move)
           • Unused tail bits are zero-padded and ignored using stored length
        │
        ▼  One or more legal chess games (PGN)
```

### Backward compatibility

The decoder keeps full read support for older formats without changing the legal-move indexing:

- **`CHP1` + `CHS2`** (current): out-of-order reassembly, missing/foreign game detection, compression, optional encryption, SHA-256 checksum.
- **`CHS2` without `CHP1`**: single- or continuous multi-game streams with compression, optional encryption, and optional checksum.
- **`CHS1` (legacy Step 2)**: filename/type envelope without compression, encryption, or checksum.
- **Raw bytes (legacy Step 1)**: plain `encode_bytes()` output with no envelope at all.

## Project structure

```text
chess-storage/
├── chess_storage/
│   ├── __init__.py     # Public exports for the core codec
│   ├── codec.py        # Pure bytes <-> PGN legal-move encoder/decoder
│   ├── envelope.py     # CHS2/CHS1 metadata, zlib compression, AES-256-GCM, SHA-256
│   └── packets.py      # CHP1 per-game framing and out-of-order reassembly
├── app/
│   ├── main.py         # FastAPI server, API routes, error handlers, replay extraction
│   └── static/
│       ├── index.html  # Single-page Encode/Decode UI + Board Viewer
│       ├── styles.css  # Responsive styling
│       └── app.js      # Fetch API client, image preview, Chess.com helper, SVG viewer
├── tests/
│   ├── test_codec.py   # Core codec round-trips and error handling
│   └── test_api.py     # Envelope, compression, encryption, checksum, packets, API
└── requirements.txt    # Pinned Python dependencies
```

## How to run

### 1. Set up the environment

```powershell
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

### 2. Run all tests

```powershell
.venv\Scripts\python -m pytest -v
```

### 3. Start the web app

```powershell
.venv\Scripts\python -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` in your browser.

### 4. Use the core codec directly from Python

```python
from chess_storage import encode_bytes, decode_pgn

pgn = encode_bytes(b"hello world!")
assert decode_pgn(pgn) == b"hello world!"
```

## Web UI features

- **Encode tab:** type text or drop/upload any file, optionally set a password, then preview, copy, download `.pgn`, or click **Save to Chess.com** (copies the PGN, opens `https://www.chess.com/analysis` in a new tab, and walks through paste → load → save → choose a collection; multi-game outputs provide numbered per-game copy buttons).
- **Board Viewer:** replay encoded games move by move with an inline-SVG board, last-move highlights, clickable move list, slider scrubber, speed selector (`0.5×`–`4×`), and keyboard shortcuts (`←`, `→`, `Home`, `End`, `Space`).
- **Decode tab:** paste PGN text or upload a `.pgn` file (games can be in **any order**), enter a password if encrypted, view inline previews for text or PNG/JPEG/GIF/WebP images, and download the exact original file with its recovered name and MIME type.
- **Readable errors:** invalid PGN, illegal moves, out-of-range move indices, missing games, mixed files, wrong passwords, checksum failures, and oversized uploads all return clear messages — never raw tracebacks.

## Limitations

- **High expansion ratio:** encoding arbitrary bytes into legal chess moves expands size by roughly **15–16×** (more for very small inputs because of the envelope, SHA-256 checksum, and packet header overhead). Compression only helps compressible data (text, JSON, logs); random binary, PNG, JPG, and ZIP files do not shrink.
- **Upload limits:** web uploads are capped at **64 KB** (`MAX_UPLOAD_BYTES`) and PGN inputs at **2 MB** (`MAX_PGN_BYTES`) because pure-Python move generation takes roughly `0.16 s/KB` and expands to ~1 MB of PGN at 64 KB.
- **Board viewer cap:** for very large multi-game outputs, the interactive viewer displays the **first 20 games** to keep browser payloads fast (all games are still encoded, downloadable, and listed for copying).
- **Not stealthy steganography:** the generated games are 100% legal, but the move choices look random/unnatural to human players or chess engines.
- **No password recovery:** encryption uses AES-256-GCM with PBKDF2-HMAC-SHA256 (`600,000` iterations). If you lose the password, the data cannot be recovered.
- **No SVG image preview:** only PNG, JPEG, GIF, and WebP are previewed inline (detected by file signature) to avoid rendering potentially active SVG content.
- **Manual Chess.com saving:** the app cannot sign into Chess.com or call private APIs; it copies games one at a time and opens Chess.com's Analysis board so you can save them to a collection yourself.
- **Single-game packet retries:** in rare cases where a packet happens to hit an early checkmate/stalemate before its bytes finish, the packer splits into one extra smaller game and retries automatically (up to 64 attempts).
