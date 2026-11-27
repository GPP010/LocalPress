# Changelog

## [1.1.0] - 2026-11-27
### Added
- **AVIF** image compression with an automatic **AVIF vs WebP** race in `auto` mode (`high`/`extreme`).
- Native streaming **BCJ (`xz-arm64`, `xz-x86`)** filters for executables/libraries and **`xz-delta4`** for large binary/RAW files.
- **Extension- and size-sorted** solid TAR bundling to improve cross-file compression in folders and multi-file bundles.
- Multi-file bundling in CLI (`--bundle`) and Web UI (drop multiple files to create a solid `.lpress` archive).
- **PDF** optimization via Ghostscript (`gs`) when available.
- Rich-formatted CLI tables and panels (with automatic stdlib fallback).
- Session compression history with cumulative bytes saved and `Cmd/Ctrl + Enter` shortcut in the Web UI.
- `./start.sh` launcher, MIT license, GitHub Actions CI workflow, and documentation.

## [1.0.0] - 2026-11-27
### Initial Release
- Lossless `.lpress` container with SHA-256 integrity verification.
- Multi-engine racer (`xz-extreme`, `xz-dict`, `zstd-ultra`, `brotli-max`, `bzip2-max`, `zlib-max`, `store`) + reversible preprocessors (`delta`, `transpose`).
- Format-aware media optimization for images, video (`x265`/`SVT-AV1`), audio (`Opus`), and Office/ZIP containers.
- Local FastAPI Web UI with native macOS Finder picker and full CLI.
