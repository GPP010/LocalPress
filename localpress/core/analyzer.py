"""Analizador de archivos y directorios: entropía, tipo real y recomendación de compresión."""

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
    """Calcula la entropía de Shannon en bits/byte (0.0 a 8.0)."""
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
    """Lee hasta 1 MiB distribuido entre inicio, centro y final del archivo."""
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
    """Identifica la categoría real combinando firma mágica y extensión."""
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
        if ext in OFFICE_ZIP_EXTS:
            return "office_zip"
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

    # Heurística de texto UTF-8/ASCII
    if head:
        non_text = sum(1 for b in head[:4096] if b < 9 or (13 < b < 32) or b == 127)
        if non_text / min(len(head), 4096) < 0.02:
            return "text_code"

    return "binary"


def _dir_stats(directory: Path) -> Tuple[int, int]:
    """Calcula tamaño total y número de archivos dentro de un directorio."""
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
    """Analiza un archivo o carpeta y recomienda la mejor estrategia de compresión."""
    p = Path(target).expanduser().resolve()
    if not p.exists():
        raise FileNotFoundError(f"No existe la ruta: {p}")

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
            compressibility_label="Compresión sólida multi-archivo",
            recommended_mode="lossless",
            recommendation_reason=(
                "Las carpetas se empaquetan en flujo sólido (.lpress) para eliminar "
                "redundancia entre archivos con LZMA2/Zstd/Brotli."
            ),
        )

    size_bytes = p.stat().st_size
    ext = p.suffix.lower()
    sample = _read_representative_sample(p)
    entropy = compute_shannon_entropy(sample)
    category = _detect_magic_category(sample[:64], ext)

    if category == "lpress_archive":
        comp_label = "Archivo LocalPress (.lpress)"
        rec_mode = "decompress"
        reason = "Este archivo ya está comprimido con LocalPress; puedes descomprimirlo."
    elif category in {"video", "image", "audio"} and entropy >= 7.2:
        comp_label = "Media ya comprimida (ideal para Modo Formato Extremo)"
        rec_mode = "media"
        reason = (
            "Los archivos multimedia ya comprimidos apenas reducen tamaño sin pérdida; "
            "usa el Modo Formato Extremo (WebP / x265 / AV1 / Opus) para reducir hasta 70%-95%."
        )
    elif category == "office_zip":
        comp_label = "Contenedor ZIP/Office (reempaquetado + imágenes)"
        rec_mode = "media"
        reason = (
            "Puedes usar Modo Formato para recomprimir con Deflate 9 y optimizar imágenes "
            "incrustadas sin cambiar el formato (.docx/.pptx/.xlsx/.zip), o .lpress sin pérdida."
        )
    elif category == "executable":
        comp_label = "Binario ejecutable (ideal para filtros BCJ ARM64/x86 + LZMA2)"
        rec_mode = "lossless"
        reason = (
            "Los ejecutables y librerías contienen instrucciones repetitivas; LocalPress "
            "aplicará filtros BCJ (ARM64/x86) + LZMA2 para maximizar la reducción sin pérdida."
        )
    elif category == "pdf":
        comp_label = "Documento PDF (optimización nativa o .lpress sin pérdida)"
        rec_mode = "media"
        reason = (
            "Puedes usar Modo Formato Extremo (con Ghostscript si está instalado) o "
            "Sin Pérdida (.lpress) para comprimir flujos internos exactos."
        )
    elif entropy < 4.5 or category in {"text_code", "audio_uncompressed"}:
        comp_label = "Muy alta (reducción esperada 65%-95%)"
        rec_mode = "lossless"
        reason = (
            "Baja entropía o datos estructurados: el modo Sin Pérdida (.lpress) con "
            "preprocesadores + LZMA2/Brotli logrará una compresión masiva exacta."
        )
    elif entropy < 6.8:
        comp_label = "Alta / Media (reducción esperada 30%-70%)"
        rec_mode = "lossless"
        reason = "El modo Sin Pérdida (.lpress) elegirá automáticamente el motor más compacto."
    elif entropy < 7.6:
        comp_label = "Moderada (reducción esperada 10%-35%)"
        rec_mode = "lossless"
        reason = "Compresión sin pérdida útil; prueba LZMA2 Extremo o Delta+XZ."
    else:
        comp_label = "Baja (datos de alta entropía / ya comprimidos)"
        rec_mode = "lossless"
        reason = (
            "Entropía cercana al límite teórico (8.0 bits/byte). Sin pérdida el ahorro será "
            "pequeño; nunca superará el tamaño original gracias al fallback 'store'."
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
