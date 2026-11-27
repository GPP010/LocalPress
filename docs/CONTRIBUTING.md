# Contributing to LocalPress

Thank you for your interest in improving **LocalPress**!

## Development Setup

```bash
git clone https://github.com/<your-username>/LocalPress.git
cd LocalPress
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[full,dev]"
```

### Recommended Native Tools

On **macOS (Homebrew)**:
```bash
brew install xz zstd brotli ffmpeg webp jpeg-turbo ghostscript
```

On **Ubuntu / Debian**:
```bash
sudo apt-get install xz-utils zstd brotli bzip2 ffmpeg webp libjpeg-turbo-progs ghostscript
```

## Running Tests

```bash
pytest -v
```

## Guidelines
- Keep the lossless core (`localpress/core/`) 100% deterministic, bit-exact reversible, and verified with `SHA-256`.
- Any new preprocessor must include exact round-trip tests (`apply_pipeline` / `invert_pipeline`) on empty, odd-length, and random buffers.
- Ensure the full test suite passes before opening a Pull Request.
