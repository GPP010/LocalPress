"""Tests for format-aware media, Office/ZIP, and FFmpeg compression."""

from __future__ import annotations

import subprocess
import zipfile
from pathlib import Path

import pytest
from PIL import Image

from localpress.core.binaries import find_binary, get_capabilities
from localpress.core.media import compress_media_smart


def test_image_and_office_media_compression(tmp_path):
    import numpy as np

    rng = np.random.default_rng(42)
    yy, xx = np.mgrid[0:600, 0:800]
    base = np.stack(
        [
            (np.sin(xx / 45.0) * 80 + 128),
            (np.cos(yy / 55.0) * 80 + 128),
            (((xx + yy) / 1400.0) * 220),
        ],
        axis=-1,
    )
    noise = rng.normal(0, 12, size=base.shape)
    pixels = np.clip(base + noise, 0, 255).astype(np.uint8)
    img = Image.fromarray(pixels, mode="RGB")

    png_path = tmp_path / "photo.png"
    img.save(png_path, format="PNG", compress_level=1)

    res_webp = compress_media_smart(png_path, preset="extreme", output_format="webp")
    assert Path(res_webp.output_path).suffix == ".webp"
    assert res_webp.compressed_size < res_webp.original_size * 0.25

    if get_capabilities().get("avif"):
        res_avif = compress_media_smart(png_path, preset="extreme", output_format="avif")
        assert Path(res_avif.output_path).suffix == ".avif"
        assert res_avif.compressed_size < res_avif.original_size * 0.20

        res_auto = compress_media_smart(png_path, preset="extreme", output_format="auto")
        assert Path(res_auto.output_path).suffix in {".avif", ".webp"}
        assert res_auto.compressed_size < res_auto.original_size * 0.25

    res_png = compress_media_smart(png_path, preset="high", output_format="png")
    assert Path(res_png.output_path).suffix == ".png"
    assert res_png.compressed_size < res_png.original_size

    docx_path = tmp_path / "deck.docx"
    with zipfile.ZipFile(docx_path, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("[Content_Types].xml", "<Types>" + "x" * 2000 + "</Types>")
        zf.writestr("word/media/image1.png", png_path.read_bytes())

    res_doc = compress_media_smart(docx_path, preset="high")
    assert res_doc.compressed_size < res_doc.original_size * 0.6
    with zipfile.ZipFile(res_doc.output_path, "r") as zout:
        assert "word/media/image1.png" in zout.namelist()


def test_ffmpeg_audio_and_video(tmp_path):
    ffmpeg_bin = find_binary("ffmpeg")
    if not ffmpeg_bin:
        pytest.skip("ffmpeg not available")

    wav_path = tmp_path / "tone.wav"
    subprocess.run(
        [ffmpeg_bin, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(wav_path)],
        check=True,
        capture_output=True,
    )
    res_aud = compress_media_smart(wav_path, preset="extreme")
    assert Path(res_aud.output_path).suffix == ".opus"
    assert res_aud.compressed_size < res_aud.original_size * 0.15

    mp4_path = tmp_path / "clip.mp4"
    subprocess.run(
        [
            ffmpeg_bin, "-y", "-f", "lavfi", "-i", "testsrc=duration=1:size=320x240:rate=24",
            "-c:v", "libx264", "-crf", "10", str(mp4_path),
        ],
        check=True,
        capture_output=True,
    )
    res_vid = compress_media_smart(mp4_path, preset="high")
    assert Path(res_vid.output_path).is_file()
    assert res_vid.compressed_size > 0
