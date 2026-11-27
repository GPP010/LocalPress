"""File and directory analyzer: Shannon entropy, file type detection, and strategy recommendations."""

from __future__ import annotations

import math
import os
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Tuple

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif", ".gif", ".heic"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".ts", ".flv"}
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".m4a", ".aac", ".ogg", ".opus", ".aiff", ".wma"}
OFFICE_ZIP_EXTS = {".zip", ".docx", ".xlsx", ".pptx", ".epub", ".odt", ".ods", ".odp", ".jar"}
TEXT_EXTS = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".html", ".htm",
    ".css", ".js", ".ts", ".tsx", ".jsx", ".py", ".rs", ".go", ".c", ".cpp",
    ".h", ".hpp", ".java", ".swift", ".kt", ".sql", ".yaml", ".yml", ".toml",
    ".ini", ".log", ".svg", ".sh", ".zsh", ".env",
}
ALREADY_COMPRESSED_EXTS = {".xz", ".zst", ".gz", ".bz2", ".7z", ".rar", ".lz4", ".br", ".lpress"}
EXECUTABLE_EXTS = {".exe", ".dll", ".so", ".dylib", ".bin", ".o", ".a", ".wasm", ".elf"}


@dataclass
class AnalysisReport:
    path: str
    name: str
    is_dir: bool
    size_bytes: int
    item_count: int
    extension: str
    category: str
    entropy: float
    compressibility_label: str
    recommended_mode: str
    recommendation_reason: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def compute_shannon_entropy(sample: bytes) -> float:
    """Compute Shannon entropy in bits/byte (0.0 to 8.0)."""
    if not sample:
        return 0.0
    counts = Counter(sample)
    total = len(sample)
    entropy = 0.0
    for count in counts.values():
        p = count / total
        entropy -= p * math.log2(p)
    return round(entropy, 3)


def _read_representative_sample(path: Path, max_sample_bytes: int = 1024 * 1024) -> bytes:
    """Read up to 1 MiB sampled from start, middle, and end of the file."""
    size = path.stat().st_size
    if size <= 0:
        return b""
    if size <= max_sample_bytes:
        return path.read_bytes()

    chunk = max_sample_bytes // 3
    with path.open("rb") as f:
        head = f.read(chunk)
        f.seek(max(0, (size // 2) - (chunk // 2)))
        mid = f.read(chunk)
        f.seek(max(0, size - chunk))
        tail = f.read(chunk)
    return head + mid + tail


def _detect_magic_category(head: bytes, ext: str) -> str:
    """Identify file category using magic bytes and extension."""
    if head.startswith(b"LPRESS01"):
        return "lpress_archive"
    if head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff"):
        return "image"
    if head.startswith(b"RIFF") and head[8:12] == b"WEBP":
        return "image"
    if head.startswith(b"BM") and ext == ".bmp":
        return "image"
    if head.startswith(b"RIFF") and head[8:12] == b"WAVE":
        return "audio_uncompressed"
    if head.startswith(b"fLaC") or head.startswith(b"ID3"):
        return "audio"
    if head.startswith(b"%PDF-"):
        return "pdf"
    if (
        head.startswith(b"\x7fELF")
        or head.startswith(b"\xcf\xfa\xed\xfe")
        or head.startswith(b"\xfe\xed\xfa\xcf")
        or head.startswith(b"\xca\xfe\xba\xbe")
        or head.startswith(b"\x00asm")
        or (head.startswith(b"MZ") and ext in {".exe", ".dll"})
    ):
        return "executable"
    if head.startswith(b"PK\x03\x04"):
        return "office_zip"
    if len(head) >= 12 and head[4:8] == b"ftyp":
        return "video"

    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio_uncompressed" if ext in {".wav", ".aiff"} else "audio"
    if ext in OFFICE_ZIP_EXTS:
        return "office_zip"
    if ext in TEXT_EXTS:
        return "text_code"
    if ext in EXECUTABLE_EXTS:
        return "executable"
    if ext in ALREADY_COMPRESSED_EXTS:
        return "archive"

    # UTF-8/ASCII text heuristic
    if head:
        non_text = sum(1 for b in head[:4096] if b < 9 or (13 < b < 32) or b == 127)
        if non_text / min(len(head), 4096) < 0.02:
            return "text_code"

    return "binary"


def _dir_stats(directory: Path) -> Tuple[int, int]:
    """Compute total size and file count inside a directory."""
    total_size = 0
    count = 0
    for root, _, files in os.walk(directory):
        for fname in files:
            fpath = Path(root) / fname
            try:
                if not fpath.is_symlink():
                    total_size += fpath.stat().st_size
                    count += 1
            except OSError:
                pass
    return total_size, count


def analyze_path(target: str | Path) -> AnalysisReport:
    """Analyze a file or directory and recommend the best compression strategy."""
    p = Path(target).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"Path does not exist: {p}")

    if p.is_dir():
        size_bytes, item_count = _dir_stats(p)
        return AnalysisReport(
            path=str(p),
            name=p.name,
            is_dir=True,
            size_bytes=size_bytes,
            item_count=item_count,
            extension="",
            category="directory",
            entropy=0.0,
            compressibility_label="Solid multi-file compression",
            recommended_mode="lossless",
            recommendation_reason=(
                "Folders are packed into an extension-sorted solid TAR stream (.lpress) "
                "to eliminate cross-file redundancy using LZMA2/Zstd/Brotli."
            ),
        )

    size_bytes = p.stat().st_size
    ext = p.suffix.lower()
    sample = _read_representative_sample(p)
    entropy = compute_shannon_entropy(sample)
    category = _detect_magic_category(sample[:64], ext)

    if category == "lpress_archive":
        comp_label = "LocalPress Archive (.lpress)"
        rec_mode = "decompress"
        reason = "This file is already compressed with LocalPress; you can decompress it."
    elif category in {"video", "image", "audio"} and entropy >= 7.2:
        comp_label = "Already-compressed media (ideal for Extreme Format Mode)"
        rec_mode = "media"
        reason = (
            "Already-compressed media files barely shrink losslessly; use Extreme Format Mode "
            "(AVIF / WebP / x265 / AV1 / Opus) to reduce size by 70%–95%."
        )
    elif category == "office_zip":
        comp_label = "ZIP/Office container (repack + embedded image optimization)"
        rec_mode = "media"
        reason = (
            "Use Extreme Format Mode to recompress with Deflate-9 and optimize embedded images "
            "without changing the format (.docx/.pptx/.xlsx/.zip), or use lossless .lpress."
        )
    elif category == "executable":
        comp_label = "Executable binary (ideal for BCJ ARM64/x86 + LZMA2)"
        rec_mode = "lossless"
        reason = (
            "Executables and libraries contain repetitive machine instructions; LocalPress will "
            "apply BCJ (ARM64/x86) filters + LZMA2 for maximum lossless reduction."
        )
    elif category == "pdf":
        comp_label = "PDF document (native optimization or lossless .lpress)"
        rec_mode = "media"
        reason = (
            "Use Extreme Format Mode (via Ghostscript if installed) or Lossless (.lpress) "
            "for exact bit-level stream compression."
        )
    elif entropy < 4.5 or category in {"text_code", "audio_uncompressed"}:
        comp_label = "Very high (expected 65%–95% reduction)"
        rec_mode = "lossless"
        reason = (
            "Low entropy or structured data: Lossless Mode (.lpress) with preprocessors + "
            "LZMA2/Brotli will achieve massive bit-exact compression."
        )
    elif entropy < 6.8:
        comp_label = "High / Medium (expected 30%–70% reduction)"
        rec_mode = "lossless"
        reason = "Lossless Mode (.lpress) will automatically pick the smallest engine."
    elif entropy < 7.6:
        comp_label = "Moderate (expected 10%–35% reduction)"
        rec_mode = "lossless"
        reason = "Useful lossless savings; try LZMA2 Extreme or Delta+XZ."
    else:
        comp_label = "Low (high-entropy / already-compressed data)"
        rec_mode = "lossless"
        reason = (
            "Entropy is near the theoretical limit (8.0 bits/byte). Lossless savings will be "
            "small; the 'store' fallback guarantees the payload never bloats."
        )

    return AnalysisReport(
        path=str(p),
        name=p.name,
        is_dir=False,
        size_bytes=size_bytes,
        item_count=1,
        extension=ext,
        category=category,
        entropy=entropy,
        compressibility_label=comp_label,
        recommended_mode=rec_mode,
        recommendation_reason=reason,
    )
