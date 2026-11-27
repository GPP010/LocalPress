"""Pruebas completas para LocalPress (preprocesadores, motores .lpress, media, CLI y API web)."""

from __future__ import annotations

import os
import subprocess
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from localpress.cli import main as cli_main
from localpress.core.analyzer import analyze_path
from localpress.core.binaries import find_binary, get_capabilities
from localpress.core.engines import (
    benchmark_file,
    compress_bundle_lossless,
    compress_lossless,
    decompress_lossless,
)
from localpress.core.format import CorruptedArchiveError, inspect_lpress
from localpress.core.media import compress_media_smart
from localpress.core.preprocessors import apply_pipeline, invert_pipeline
from localpress.web.server import app


@pytest.mark.parametrize(
    "pipeline",
    [
        ["delta:1"],
        ["delta:2"],
        ["delta:4"],
        ["transpose:2"],
        ["transpose:4"],
        ["transpose:8"],
        ["transpose:4", "delta:1"],
        ["delta:2", "transpose:4"],
    ],
)
@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"A",
        b"AB",
        b"12345",
        bytes(range(256)) * 13 + b"tail",
        os.urandom(4099),
    ],
)
def test_preprocessors_exact_roundtrip(pipeline, payload):
    encoded = apply_pipeline(payload, pipeline)
    assert len(encoded) == len(payload)
    decoded = invert_pipeline(encoded, pipeline)
    assert decoded == payload


def test_structured_numeric_compression_gain(tmp_path):
    # Secuencia de enteros de 32 bits incrementales: ideal para transpose:4 + delta:1
    data = b"".join((i * 7).to_bytes(4, "little") for i in range(25000))
    src = tmp_path / "structured.bin"
    src.write_bytes(data)

    out = tmp_path / "structured.bin.lpress"
    res = compress_lossless(src, output_path=out, mode="auto")
    assert res.compressed_size < len(data) * 0.05  # >95% de reducción

    restored_dir = tmp_path / "out"
    dec = decompress_lossless(out, output_dir=restored_dir)
    assert dec.verified is True
    assert Path(dec.output_path).read_bytes() == data


@pytest.mark.parametrize(
    "mode",
    [
        "auto",
        "fast",
        "xz-extreme",
        "xz-arm64",
        "xz-x86",
        "xz-delta4",
        "zstd-ultra",
        "brotli-max",
        "bzip2-max",
        "zlib-max",
        "store",
    ],
)
def test_all_engines_roundtrip(tmp_path, mode):
    text = ("LocalPress compresión extrema 1234567890 ABCDEFG!\n" * 600).encode("utf-8")
    src = tmp_path / "sample.txt"
    src.write_bytes(text)

    arc = tmp_path / f"sample_{mode}.lpress"
    res = compress_lossless(src, output_path=arc, mode=mode)
    assert arc.is_file()
    if mode != "store":
        assert res.compressed_size < len(text) * 0.15

    info = inspect_lpress(arc)
    assert info["is_complete"] is True
    assert info["original_size"] == len(text)

    restored = tmp_path / f"restored_{mode}.txt"
    dec = decompress_lossless(arc, output_path=restored)
    assert dec.verified is True
    assert restored.read_bytes() == text


def test_corrupted_archive_detected(tmp_path):
    src = tmp_path / "data.txt"
    src.write_bytes(b"Contenido importante " * 200)
    arc = tmp_path / "data.txt.lpress"
    compress_lossless(src, output_path=arc, mode="zlib-max")

    raw = bytearray(arc.read_bytes())
    raw[-5] ^= 0xFF
    arc.write_bytes(bytes(raw))

    with pytest.raises((CorruptedArchiveError, Exception)):
        decompress_lossless(arc, output_dir=tmp_path / "bad_out")


def test_directory_solid_roundtrip(tmp_path):
    folder = tmp_path / "proyecto"
    (folder / "sub" / "nested").mkdir(parents=True)
    (folder / "a.json").write_text('{"hola": "mundo"}\n' * 300, encoding="utf-8")
    (folder / "sub" / "b.txt").write_text("línea repetida\n" * 500, encoding="utf-8")
    (folder / "sub" / "nested" / "c.bin").write_bytes(b"\x00\x01\x02\x03" * 1000)

    arc = tmp_path / "proyecto.lpress"
    res = compress_lossless(folder, output_path=arc, mode="auto")
    assert res.is_dir is True
    assert res.compressed_size < res.original_size * 0.1

    extract_root = tmp_path / "extracted"
    dec = decompress_lossless(arc, output_dir=extract_root)
    assert dec.is_dir is True
    assert dec.verified is True
    restored_root = Path(dec.output_path)
    assert (restored_root / "a.json").read_text(encoding="utf-8") == (folder / "a.json").read_text(encoding="utf-8")
    assert (restored_root / "sub" / "b.txt").read_text(encoding="utf-8") == (folder / "sub" / "b.txt").read_text(encoding="utf-8")
    assert (restored_root / "sub" / "nested" / "c.bin").read_bytes() == (folder / "sub" / "nested" / "c.bin").read_bytes()


def test_image_and_office_media_compression(tmp_path):
    import numpy as np

    # Imagen tipo fotografía real (gradiente suave + ruido natural de sensor)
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

    png_path = tmp_path / "foto.png"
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

    # Contenedor DOCX simulado con imagen PNG almacenada sin compresión (ZIP_STORED)
    docx_path = tmp_path / "presentacion.docx"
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
        pytest.skip("ffmpeg no disponible")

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


def test_cli_and_web_api(tmp_path):
    sample = tmp_path / "logs.csv"
    sample.write_text("id,evento,estado\n" + "42,login,ok\n" * 1500, encoding="utf-8")

    # Analyzer & Benchmark
    rep = analyze_path(sample)
    assert rep.entropy < 4.5
    bench = benchmark_file(sample)
    assert len(bench.candidates) >= 3

    # CLI compress -> inspect -> decompress
    arc = tmp_path / "cli.lpress"
    assert cli_main(["compress", str(sample), "-o", str(arc)]) == 0
    assert cli_main(["inspect", str(arc)]) == 0
    restored = tmp_path / "cli_restored.csv"
    assert cli_main(["decompress", str(arc), "-o", str(restored)]) == 0
    assert restored.read_bytes() == sample.read_bytes()

    # FastAPI Web UI endpoints
    client = TestClient(app)
    assert client.get("/").status_code == 200
    caps = client.get("/api/capabilities")
    assert caps.status_code == 200
    assert "capabilities" in caps.json()

    up = client.post(
        "/api/analyze/upload",
        headers={"X-Filename": "logs.csv"},
        content=sample.read_bytes(),
    )
    assert up.status_code == 200
    token = up.json()["token"]

    comp_job = client.post(
        "/api/compress",
        json={"source_type": "token", "token": token, "strategy": "lossless", "lossless_mode": "auto"},
    )
    assert comp_job.status_code == 200
    job_id = comp_job.json()["job_id"]

    for _ in range(60):
        status = client.get(f"/api/jobs/{job_id}").json()
        if status["status"] in {"done", "error"}:
            break
        time.sleep(0.1)

    assert status["status"] == "done"
    assert status["result"]["compressed_size"] < status["result"]["original_size"]
    dl = client.get(f"/api/jobs/{job_id}/download")
    assert dl.status_code == 200
    assert dl.content.startswith(b"LPRESS01")

    # Test solid multi-file bundle via core + Web API + CLI
    f1 = tmp_path / "uno.txt"
    f2 = tmp_path / "dos.txt"
    f1.write_text("bloque compartido 12345\n" * 400, encoding="utf-8")
    f2.write_text("bloque compartido 12345\n" * 400, encoding="utf-8")

    bundle_arc = tmp_path / "lote.lpress"
    b_res = compress_bundle_lossless([f1, f2], output_path=bundle_arc, bundle_name="mi_lote")
    assert b_res.compressed_size < (f1.stat().st_size + f2.stat().st_size) * 0.08
    b_dec = decompress_lossless(bundle_arc, output_dir=tmp_path / "bundle_out")
    assert b_dec.verified is True
    assert (Path(b_dec.output_path) / "uno.txt").read_bytes() == f1.read_bytes()
    assert (Path(b_dec.output_path) / "dos.txt").read_bytes() == f2.read_bytes()

    # CLI --bundle
    cli_bundle = tmp_path / "cli_lote.lpress"
    assert cli_main(["compress", str(f1), str(f2), "--bundle", "-o", str(cli_bundle)]) == 0
    assert cli_bundle.is_file()

    # Web API bundle endpoint
    u1 = client.post("/api/analyze/upload", headers={"X-Filename": "uno.txt"}, content=f1.read_bytes()).json()["token"]
    u2 = client.post("/api/analyze/upload", headers={"X-Filename": "dos.txt"}, content=f2.read_bytes()).json()["token"]
    b_job = client.post(
        "/api/compress",
        json={"source_type": "bundle", "tokens": [u1, u2], "bundle_name": "web_lote"},
    ).json()["job_id"]
    for _ in range(60):
        st = client.get(f"/api/jobs/{b_job}").json()
        if st["status"] in {"done", "error"}:
            break
        time.sleep(0.1)
    assert st["status"] == "done"
    assert client.get(f"/api/jobs/{b_job}/download").content.startswith(b"LPRESS01")
