# LocalPress

[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-22c55e.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-111827)](#installation)

**LocalPress** is a 100% local, offline-first universal compression tool (no cloud uploads, no file size limits) engineered to shrink **any file or folder as much as possible**, combining:

1. **Ultra Lossless Mode (`.lpress`)** — **100% bit-exact reversible** compression verified with **SHA-256**. It automatically races multiple native engines (`XZ/LZMA2 Extreme`, `XZ Large Dictionary`, executable filters `BCJ ARM64/x86`, `XZ Delta-4`, `Zstandard Ultra -22`, `Brotli -q 11`, `Bzip2 -9`, `Zlib`, `store`) paired with reversible byte preprocessors (`delta`, `transpose`) and extension-sorted solid TAR bundling.
2. **Extreme Format Mode (`--media`)** — Format-aware optimization achieving **60% to 95%+** size reductions while keeping standard playable/editable formats:
   - **Images** (`.png`, `.jpg`, `.webp`, `.bmp`, `.tiff`): automatic **AVIF vs WebP** race, progressive JPEG, PNG palette quantization, or lossless `jpegtran`.
   - **Videos** (`.mp4`, `.mov`, `.mkv`, `.avi`, `.webm`): `ffmpeg` transcoding to **HEVC (`libx265`)** and **AV1 (`libsvtav1`)**.
   - **Audio** (`.wav`, `.flac`, `.mp3`, `.m4a`): high-efficiency **Opus VBR (`libopus`)** encoding.
   - **Office & ZIP** (`.docx`, `.pptx`, `.xlsx`, `.epub`, `.zip`): `Deflate-9` repacking + automatic optimization of embedded images while keeping documents valid.
   - **PDF** (`.pdf`): native optimization via Ghostscript (`gs`) when installed, or lossless `.lpress`.

---

## Quick Start

### 1. Launch the Local Web UI
```bash
./start.sh
```
This automatically opens **`http://127.0.0.1:8420`** in your browser (on macOS, you can also double-click `scripts/LocalPress.command`).

From the UI you can:
- Drag and drop **one or multiple files** (multiple files are bundled into a single solid `.lpress` archive).
- Pick files or **entire folders** using the native macOS Finder dialog (zero HTTP upload overhead for multi-GB files).
- Inspect instant **Shannon entropy** analysis, a live leaderboard of all evaluated engines, and a session savings history.

### 2. Command-Line Interface (CLI)
Pass any subcommand directly to `./start.sh` (or `localpress` after `pip install -e .`):

```bash
# Analyze entropy and recommended strategy
./start.sh analyze path/to/file

# Benchmark all lossless engines on a file
./start.sh benchmark data.csv

# Compress any file or folder with maximum lossless compression (.lpress)
./start.sh compress my_folder_or_file

# Bundle multiple files into a single solid .lpress archive
./start.sh compress a.json b.csv c.log --bundle -o backup.lpress

# Decompress and verify SHA-256 bit-for-bit integrity
./start.sh decompress backup.lpress

# Inspect .lpress metadata without decompressing
./start.sh inspect backup.lpress

# Extreme media / Office / PDF compression
./start.sh compress video.mp4 --media --preset extreme
./start.sh compress photo.png --media --preset extreme --format auto
./start.sh compress audio.wav --media --preset high
./start.sh compress deck.pptx --media --preset high
```

---

## Installation

The core CLI runs with Python's standard library alone (`>= 3.9`). To enable the Web UI, AVIF/WebP image codecs, NumPy-accelerated preprocessing, and `rich` terminal tables:

```bash
pip install -e ".[full]"
# or:
pip install -r requirements.txt
```

### Recommended Native Engines
LocalPress automatically detects available system binaries (`PATH`, `/opt/homebrew/bin`, `/usr/local/bin`):

- **macOS (Homebrew):**
  ```bash
  brew install xz zstd brotli ffmpeg webp jpeg-turbo ghostscript
  ```
- **Ubuntu / Debian:**
  ```bash
  sudo apt-get install xz-utils zstd brotli bzip2 ffmpeg webp libjpeg-turbo-progs ghostscript
  ```

---

## Measured Benchmarks

Real results measured on reproducible synthetic test inputs with LocalPress v1.1.0:

| Test Scenario | Mode | Original | Compressed | Reduction | Winning Engine |
| :--- | :--- | ---: | ---: | ---: | :--- |
| Structured CSV logs (25k rows) | Lossless (`.lpress`) | 1.36 MB | 1.37 KB | **99.90%** (994x) | `brotli-max` |
| Structured `int32` binary (100k values) | Lossless (`.lpress`) | 400 KB | 417 B | **99.90%** (959x) | `transpose:4+delta:1 -> zstd-ultra` |
| 1080p PNG image (gradient + noise) | Extreme Format | 4.61 MB | 7.75 KB | **99.83%** (594x) | `pillow-avif-q36` (AVIF vs WebP auto) |
| Uncompressed WAV audio (5s) | Extreme Format | 441 KB | 47.9 KB | **89.14%** (9.2x) | `opus-64k` |

> **Note on real-world files:** Actual savings depend on Shannon entropy: text, code, JSON, and backups typically shrink **70%–95%** losslessly; already-compressed video, photos, audio, and Office files shrink **50%–90%** in `--media` mode; encrypted or random data (~8.0 bits/byte) automatically fall back to `store` so the payload never bloats.

---

## `.lpress` Container Format

```text
+------------+-------------------+------------------------+----------------------+
| MAGIC (8B) | HEADER_LEN (4B BE)| JSON METADATA (UTF-8)  | COMPRESSED PAYLOAD   |
| "LPRESS01" | uint32            | version, name, is_dir, | (raw stream from the |
|            |                   | original_size, sha256, |  winning engine)     |
|            |                   | engine, preprocessors  |                      |
+------------+-------------------+------------------------+----------------------+
```

- On decompression, LocalPress reads exact `payload_size` bytes, reverses the preprocessor pipeline, and **verifies the original SHA-256 digest before writing the restored output**.
- TAR extraction validates every entry against path traversal (`../` and escaping symlinks).

---

## Project Architecture

```text
LocalPress/
├── .github/workflows/ci.yml       # GitHub Actions CI (Python 3.10–3.12)
├── docs/
│   ├── CHANGELOG.md               # Release history
│   └── CONTRIBUTING.md            # Contributor guide
├── scripts/
│   └── LocalPress.command         # macOS double-click launcher
├── src/
│   └── localpress/
│       ├── cli.py                 # Full CLI with Rich tables
│       ├── core/
│       │   ├── analyzer.py        # Shannon entropy & magic-byte detection
│       │   ├── binaries.py        # Native engine discovery
│       │   ├── engines.py         # Multi-engine lossless racer (.lpress)
│       │   ├── format.py          # .lpress container + sorted solid TAR
│       │   ├── media.py           # AVIF/WebP/x265/AV1/Opus/Office/PDF
│       │   └── preprocessors.py   # Reversible delta & transpose filters
│       └── web/
│           ├── server.py          # FastAPI backend & background job queue
│           └── static/            # Zero-framework HTML/CSS/JS Web UI
├── tests/
│   ├── test_preprocessors.py      # Byte preprocessor round-trip tests
│   ├── test_lossless_engines.py   # .lpress engine, folder & corruption tests
│   ├── test_media.py              # Image, Office/ZIP & FFmpeg media tests
│   └── test_cli_and_web.py        # CLI & FastAPI endpoint tests
├── start.sh                       # Quick launcher (Web UI or CLI)
├── pyproject.toml                 # Packaging & `localpress` entry point
├── requirements.txt               # Optional full-stack dependencies
└── LICENSE                        # MIT License
```

---

## Development & Testing

```bash
pip install -e ".[full,dev]"
pytest -v
```

See [CONTRIBUTING.md](docs/CONTRIBUTING.md) and [CHANGELOG.md](docs/CHANGELOG.md) for more details.

## License

Released under the **MIT** License. See [LICENSE](LICENSE).
