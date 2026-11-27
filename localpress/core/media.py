"""Compresión inteligente y extrema por formato (imágenes, vídeo, audio y contenedores Office/ZIP)."""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
import time
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .analyzer import AUDIO_EXTS, IMAGE_EXTS, OFFICE_ZIP_EXTS, VIDEO_EXTS
from .binaries import find_binary

ProgressCallback = Optional[Callable[[str, float], None]]


@dataclass
class MediaResult:
    input_path: str
    output_path: str
    category: str
    preset: str
    codec_used: str
    original_size: int
    compressed_size: int
    ratio: float
    saved_percent: float
    duration_seconds: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _emit(cb: ProgressCallback, msg: str, pct: float) -> None:
    if cb is not None:
        cb(msg, pct)


def _finalize_result(
    *,
    src: Path,
    out_path: Path,
    category: str,
    preset: str,
    codec_used: str,
    t0: float,
) -> MediaResult:
    orig_size = src.stat().st_size
    comp_size = out_path.stat().st_size
    ratio = round(orig_size / comp_size, 2) if comp_size > 0 else 0.0
    saved_pct = round((1.0 - (comp_size / orig_size)) * 100.0, 2) if orig_size > 0 else 0.0
    return MediaResult(
        input_path=str(src),
        output_path=str(out_path),
        category=category,
        preset=preset,
        codec_used=codec_used,
        original_size=orig_size,
        compressed_size=comp_size,
        ratio=ratio,
        saved_percent=saved_pct,
        duration_seconds=round(time.perf_counter() - t0, 3),
    )


def _compress_image_bytes_for_office(raw_bytes: bytes, ext: str, preset: str) -> bytes:
    """Recompresión segura de imágenes incrustadas manteniendo el mismo formato."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        return raw_bytes

    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            max_dim = 1920 if preset == "high" else 1280 if preset == "extreme" else 2560
            if max(img.size) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            buf = io.BytesIO()
            if ext in {".jpg", ".jpeg"}:
                q = 78 if preset == "balanced" else 62 if preset == "high" else 45
                if img.mode not in ("RGB", "L"):
                    img = img.convert("RGB")
                img.save(buf, format="JPEG", quality=q, optimize=True, progressive=True)
            elif ext == ".png":
                if preset in {"high", "extreme"} and img.mode in ("RGB", "RGBA"):
                    colors = 256 if preset == "high" else 128
                    method = Image.Quantize.FASTOCTREE if img.mode == "RGBA" else Image.Quantize.MEDIANCUT
                    q_img = img.quantize(colors=colors, method=method, dither=Image.Dither.FLOYDSTEINBERG)
                    q_img.save(buf, format="PNG", optimize=True, compress_level=9)
                else:
                    img.save(buf, format="PNG", optimize=True, compress_level=9)
            else:
                return raw_bytes

            candidate = buf.getvalue()
            return candidate if len(candidate) < len(raw_bytes) else raw_bytes
    except Exception:
        return raw_bytes


def _compress_image(
    src: Path,
    output_path: Optional[Path],
    preset: str,
    output_format: str,
    progress_cb: ProgressCallback,
) -> MediaResult:
    t0 = time.perf_counter()
    try:
        from PIL import Image, ImageOps, features as pil_features
    except ImportError as exc:
        raise RuntimeError("Se necesita Pillow para comprimir imágenes.") from exc

    has_avif = bool(pil_features.check("avif"))
    ext = src.suffix.lower()
    target_fmt = output_format.lower()

    # En modo auto + high/extreme con AVIF disponible, competimos AVIF vs WebP y elegimos el más pequeño
    race_avif_webp = (
        target_fmt == "auto"
        and output_path is None
        and preset in {"high", "extreme"}
        and has_avif
    )

    if race_avif_webp:
        _emit(progress_cb, f"Compitiendo AVIF vs WebP ({preset})...", 35.0)
        with tempfile.TemporaryDirectory(prefix="localpress_img_race_") as tmp_dir:
            tmp_p = Path(tmp_dir)
            avif_cand = tmp_p / "cand.avif"
            webp_cand = tmp_p / "cand.webp"

            with Image.open(src) as img:
                img = ImageOps.exif_transpose(img)
                if preset == "extreme" and max(img.size) > 1920:
                    img.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
                avif_q = 52 if preset == "high" else 36
                img.save(avif_cand, format="AVIF", quality=avif_q, speed=4)

                webp_q = 62 if preset == "high" else 42
                img.save(webp_cand, format="WEBP", quality=webp_q, method=6)

            avif_size = avif_cand.stat().st_size
            webp_size = webp_cand.stat().st_size
            if avif_size <= webp_size:
                out_path = src.with_name(f"{src.stem}.compressed.avif")
                shutil.copyfile(avif_cand, out_path)
                codec = f"pillow-avif-q{avif_q}"
            else:
                out_path = src.with_name(f"{src.stem}.compressed.webp")
                shutil.copyfile(webp_cand, out_path)
                codec = f"pillow-webp-q{webp_q}"

        _emit(progress_cb, f"Imagen comprimida ({codec}).", 100.0)
        return _finalize_result(src=src, out_path=out_path, category="image", preset=preset, codec_used=codec, t0=t0)

    if target_fmt == "auto":
        if preset == "lossless_opt":
            target_fmt = "jpg" if ext in {".jpg", ".jpeg"} else "png" if ext == ".png" else "webp"
        else:
            target_fmt = "webp"
    elif target_fmt == "keep":
        target_fmt = "jpg" if ext in {".jpg", ".jpeg"} else ext.lstrip(".")
        if target_fmt not in {"jpg", "png", "webp", "avif"}:
            target_fmt = "webp"

    if target_fmt == "avif" and not has_avif:
        raise RuntimeError("Esta instalación de Pillow no incluye soporte AVIF.")

    if output_path is None:
        out_ext = ".jpg" if target_fmt == "jpg" else f".{target_fmt}"
        out_path = src.with_name(f"{src.stem}.compressed{out_ext}")
    else:
        out_path = output_path.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    _emit(progress_cb, f"Optimizando imagen ({target_fmt.upper()}, {preset})...", 30.0)

    # Ruta sin pérdida JPEG usando jpegtran
    jpegtran_bin = find_binary("jpegtran")
    if preset == "lossless_opt" and target_fmt == "jpg" and ext in {".jpg", ".jpeg"} and jpegtran_bin:
        proc = subprocess.run(
            [jpegtran_bin, "-copy", "none", "-optimize", "-progressive", "-outfile", str(out_path), str(src)],
            capture_output=True,
            check=False,
        )
        if proc.returncode == 0 and out_path.exists():
            _emit(progress_cb, "Imagen optimizada sin pérdida (jpegtran).", 100.0)
            return _finalize_result(
                src=src, out_path=out_path, category="image", preset=preset, codec_used="jpegtran-lossless", t0=t0
            )

    # Ruta cwebp nativa si destino es WebP
    cwebp_bin = find_binary("cwebp")
    if target_fmt == "webp" and cwebp_bin and ext in {".png", ".jpg", ".jpeg", ".webp", ".tiff", ".tif"}:
        with tempfile.TemporaryDirectory(prefix="localpress_img_") as tmp_dir:
            tmp_in = Path(tmp_dir) / "prepared.png"
            with Image.open(src) as img:
                img = ImageOps.exif_transpose(img)
                if preset == "extreme" and max(img.size) > 1920:
                    img.thumbnail((1920, 1920), Image.Resampling.LANCZOS)
                img.save(tmp_in, format="PNG")

            if preset == "lossless_opt":
                cmd = [cwebp_bin, "-lossless", "-z", "9", "-mt", "-quiet", str(tmp_in), "-o", str(out_path)]
                codec = "webp-lossless"
            else:
                q = "80" if preset == "balanced" else "62" if preset == "high" else "42"
                cmd = [cwebp_bin, "-q", q, "-m", "6", "-mt", "-quiet", str(tmp_in), "-o", str(out_path)]
                codec = f"cwebp-q{q}"

            proc = subprocess.run(cmd, capture_output=True, check=False)
            if proc.returncode == 0 and out_path.exists():
                _emit(progress_cb, "Imagen comprimida con WebP.", 100.0)
                return _finalize_result(
                    src=src, out_path=out_path, category="image", preset=preset, codec_used=codec, t0=t0
                )

    # Ruta Pillow universal (AVIF / WebP / JPEG / PNG)
    with Image.open(src) as img:
        img = ImageOps.exif_transpose(img)
        if preset == "extreme" and max(img.size) > 1920:
            img.thumbnail((1920, 1920), Image.Resampling.LANCZOS)

        if target_fmt == "avif":
            q = 95 if preset == "lossless_opt" else 68 if preset == "balanced" else 52 if preset == "high" else 36
            img.save(out_path, format="AVIF", quality=q, speed=4)
            codec = f"pillow-avif-q{q}"
        elif target_fmt == "webp":
            q = 80 if preset == "balanced" else 62 if preset == "high" else 42
            lossless = preset == "lossless_opt"
            img.save(out_path, format="WEBP", quality=q, method=6, lossless=lossless)
            codec = "pillow-webp-lossless" if lossless else f"pillow-webp-q{q}"
        elif target_fmt == "jpg":
            q = 88 if preset == "lossless_opt" else 80 if preset == "balanced" else 64 if preset == "high" else 45
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.save(out_path, format="JPEG", quality=q, optimize=True, progressive=True)
            codec = f"pillow-jpeg-q{q}"
        else:
            if preset in {"high", "extreme"} and img.mode in ("RGB", "RGBA"):
                colors = 256 if preset == "high" else 96
                method = Image.Quantize.FASTOCTREE if img.mode == "RGBA" else Image.Quantize.MEDIANCUT
                q_img = img.quantize(colors=colors, method=method, dither=Image.Dither.FLOYDSTEINBERG)
                q_img.save(out_path, format="PNG", optimize=True, compress_level=9)
                codec = f"pillow-png-quant{colors}"
            else:
                img.save(out_path, format="PNG", optimize=True, compress_level=9)
                codec = "pillow-png-opt"

    _emit(progress_cb, "Imagen comprimida.", 100.0)
    return _finalize_result(src=src, out_path=out_path, category="image", preset=preset, codec_used=codec, t0=t0)


def _compress_video(
    src: Path,
    output_path: Optional[Path],
    preset: str,
    progress_cb: ProgressCallback,
) -> MediaResult:
    t0 = time.perf_counter()
    ffmpeg_bin = find_binary("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("Se necesita 'ffmpeg' para comprimir vídeos.")

    if output_path is None:
        out_path = src.with_name(f"{src.stem}.compressed.mp4")
    else:
        out_path = output_path.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    _emit(progress_cb, f"Transcodificando vídeo ({preset})...", 20.0)

    if preset == "lossless_opt":
        # Remux limpio eliminando metadatos superfluos sin re-codificar
        cmd = [ffmpeg_bin, "-y", "-i", str(src), "-map_metadata", "-1", "-c", "copy", "-movflags", "+faststart", str(out_path)]
        codec = "remux-copy"
    elif preset == "balanced":
        cmd = [
            ffmpeg_bin, "-y", "-i", str(src),
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v", "libx265", "-crf", "26", "-preset", "medium", "-tag:v", "hvc1", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            str(out_path),
        ]
        codec = "hevc-x265-crf26"
    elif preset == "high":
        cmd = [
            ffmpeg_bin, "-y", "-i", str(src),
            "-vf", "scale='min(1920,trunc(iw/2)*2)':-2",
            "-c:v", "libx265", "-crf", "30", "-preset", "medium", "-tag:v", "hvc1", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k",
            "-movflags", "+faststart",
            str(out_path),
        ]
        codec = "hevc-x265-crf30-1080p"
    else:
        # extreme: SVT-AV1 si está compilado en ffmpeg, sino x265 CRF 34
        cmd = [
            ffmpeg_bin, "-y", "-i", str(src),
            "-vf", "scale='min(1280,trunc(iw/2)*2)':-2",
            "-c:v", "libsvtav1", "-crf", "40", "-preset", "6", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "64k",
            "-movflags", "+faststart",
            str(out_path),
        ]
        codec = "svtav1-crf40-720p"

    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0 and preset == "extreme":
        # Fallback seguro a libx265 si libsvtav1 no estuviera disponible
        cmd = [
            ffmpeg_bin, "-y", "-i", str(src),
            "-vf", "scale='min(1280,trunc(iw/2)*2)':-2",
            "-c:v", "libx265", "-crf", "34", "-preset", "medium", "-tag:v", "hvc1", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "64k",
            "-movflags", "+faststart",
            str(out_path),
        ]
        codec = "hevc-x265-crf34-720p"
        proc = subprocess.run(cmd, capture_output=True, check=False)

    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")[-500:]
        raise RuntimeError(f"Error en ffmpeg: {err}")

    _emit(progress_cb, "Vídeo comprimido.", 100.0)
    return _finalize_result(src=src, out_path=out_path, category="video", preset=preset, codec_used=codec, t0=t0)


def _compress_audio(
    src: Path,
    output_path: Optional[Path],
    preset: str,
    progress_cb: ProgressCallback,
) -> MediaResult:
    t0 = time.perf_counter()
    ffmpeg_bin = find_binary("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("Se necesita 'ffmpeg' para comprimir audio.")

    if output_path is None:
        out_path = src.with_name(f"{src.stem}.compressed.opus")
    else:
        out_path = output_path.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    bitrate = "128k" if preset == "lossless_opt" else "96k" if preset == "balanced" else "64k" if preset == "high" else "32k"
    _emit(progress_cb, f"Codificando audio Opus ({bitrate})...", 35.0)
    cmd = [ffmpeg_bin, "-y", "-i", str(src), "-vn", "-c:a", "libopus", "-b:a", bitrate, "-vbr", "on", str(out_path)]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace")[-500:]
        raise RuntimeError(f"Error comprimiendo audio con ffmpeg: {err}")

    _emit(progress_cb, "Audio comprimido.", 100.0)
    return _finalize_result(src=src, out_path=out_path, category="audio", preset=preset, codec_used=f"opus-{bitrate}", t0=t0)


def _compress_office_zip(
    src: Path,
    output_path: Optional[Path],
    preset: str,
    progress_cb: ProgressCallback,
) -> MediaResult:
    t0 = time.perf_counter()
    if output_path is None:
        out_path = src.with_name(f"{src.stem}.compressed{src.suffix}")
    else:
        out_path = output_path.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    _emit(progress_cb, "Reempaquetando contenedor ZIP/Office (Deflate-9)...", 25.0)
    recompressed_images = 0

    with zipfile.ZipFile(src, "r") as zin, zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zout:
        infos = zin.infolist()
        total = max(1, len(infos))
        for idx, info in enumerate(infos):
            data = zin.read(info.filename)
            ext = Path(info.filename).suffix.lower()
            if not info.is_dir() and preset != "lossless_opt" and ext in {".png", ".jpg", ".jpeg"}:
                new_data = _compress_image_bytes_for_office(data, ext, preset)
                if len(new_data) < len(data):
                    data = new_data
                    recompressed_images += 1

            new_info = zipfile.ZipInfo(filename=info.filename, date_time=info.date_time)
            new_info.external_attr = info.external_attr
            new_info.compress_type = zipfile.ZIP_DEFLATED
            zout.writestr(new_info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
            if idx % 20 == 0:
                _emit(progress_cb, f"Procesando entradas ({idx + 1}/{total})...", 25.0 + 70.0 * ((idx + 1) / total))

    # Si no redujo nada (p.ej. ZIP ya óptimo), copiamos original para no empeorar
    if out_path.stat().st_size >= src.stat().st_size:
        shutil.copyfile(src, out_path)
        codec = "zip-original-optimal"
    else:
        codec = f"zip-deflate9+imgopt({recompressed_images})" if recompressed_images else "zip-deflate9"

    _emit(progress_cb, "Contenedor optimizado.", 100.0)
    return _finalize_result(src=src, out_path=out_path, category="office_zip", preset=preset, codec_used=codec, t0=t0)


def _compress_pdf(
    src: Path,
    output_path: Optional[Path],
    preset: str,
    progress_cb: ProgressCallback,
) -> MediaResult:
    t0 = time.perf_counter()
    gs_bin = find_binary("gs")
    if not gs_bin:
        raise RuntimeError(
            "Para optimizar PDF en formato nativo instala Ghostscript (`brew install ghostscript`), "
            "o usa el modo Sin Pérdida (.lpress)."
        )

    if output_path is None:
        out_path = src.with_name(f"{src.stem}.compressed.pdf")
    else:
        out_path = output_path.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    pdf_setting = (
        "/prepress"
        if preset in {"lossless_opt", "balanced"}
        else "/ebook"
        if preset == "high"
        else "/screen"
    )
    _emit(progress_cb, f"Optimizando PDF con Ghostscript ({pdf_setting})...", 35.0)
    cmd = [
        gs_bin,
        "-sDEVICE=pdfwrite",
        "-dCompatibilityLevel=1.5",
        f"-dPDFSETTINGS={pdf_setting}",
        "-dNOPAUSE",
        "-dQUIET",
        "-dBATCH",
        f"-sOutputFile={out_path}",
        str(src),
    ]
    proc = subprocess.run(cmd, capture_output=True, check=False)
    if proc.returncode != 0 or not out_path.exists():
        err = proc.stderr.decode("utf-8", errors="replace")[-500:]
        raise RuntimeError(f"Error optimizando PDF con Ghostscript: {err}")

    if out_path.stat().st_size >= src.stat().st_size:
        shutil.copyfile(src, out_path)
        codec = "pdf-original-optimal"
    else:
        codec = f"ghostscript-{pdf_setting.lstrip('/')}"

    _emit(progress_cb, "PDF optimizado.", 100.0)
    return _finalize_result(src=src, out_path=out_path, category="pdf", preset=preset, codec_used=codec, t0=t0)


def compress_media_smart(
    input_path: str | Path,
    output_path: Optional[str | Path] = None,
    preset: str = "high",
    output_format: str = "auto",
    progress_cb: ProgressCallback = None,
) -> MediaResult:
    """Comprime archivos multimedia, PDFs o contenedores Office/ZIP manteniendo formatos estándar."""
    src = Path(input_path).expanduser().resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Se esperaba un archivo válido: {src}")

    if preset not in {"lossless_opt", "balanced", "high", "extreme"}:
        raise ValueError(f"Preset inválido: {preset!r}")

    out_p = Path(output_path) if output_path is not None else None
    ext = src.suffix.lower()

    if ext in IMAGE_EXTS:
        return _compress_image(src, out_p, preset, output_format, progress_cb)
    if ext in VIDEO_EXTS:
        return _compress_video(src, out_p, preset, progress_cb)
    if ext in AUDIO_EXTS:
        return _compress_audio(src, out_p, preset, progress_cb)
    if ext in OFFICE_ZIP_EXTS:
        return _compress_office_zip(src, out_p, preset, progress_cb)
    if ext == ".pdf":
        return _compress_pdf(src, out_p, preset, progress_cb)

    raise ValueError(
        f"El formato '{ext or 'sin extensión'}' no es multimedia/Office/PDF. Usa el modo Sin Pérdida (.lpress)."
    )
