"""Tests for lossless .lpress compression, engines, folders, and corruption checks."""

from __future__ import annotations

from pathlib import Path

import pytest

from localpress.core.engines import compress_lossless, decompress_lossless
from localpress.core.format import CorruptedArchiveError, inspect_lpress


def test_structured_numeric_compression_gain(tmp_path):
    data = b"".join((i * 7).to_bytes(4, "little") for i in range(25000))
    src = tmp_path / "structured.bin"
    src.write_bytes(data)

    out = tmp_path / "structured.bin.lpress"
    res = compress_lossless(src, output_path=out, mode="auto")
    assert res.compressed_size < len(data) * 0.05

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
    text = ("LocalPress extreme compression 1234567890 ABCDEFG!\n" * 600).encode("utf-8")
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
    src.write_bytes(b"Important payload content " * 200)
    arc = tmp_path / "data.txt.lpress"
    compress_lossless(src, output_path=arc, mode="zlib-max")

    raw = bytearray(arc.read_bytes())
    raw[-5] ^= 0xFF
    arc.write_bytes(bytes(raw))

    with pytest.raises((CorruptedArchiveError, Exception)):
        decompress_lossless(arc, output_dir=tmp_path / "bad_out")


def test_directory_solid_roundtrip(tmp_path):
    folder = tmp_path / "project"
    (folder / "sub" / "nested").mkdir(parents=True)
    (folder / "a.json").write_text('{"hello": "world"}\n' * 300, encoding="utf-8")
    (folder / "sub" / "b.txt").write_text("repeated line\n" * 500, encoding="utf-8")
    (folder / "sub" / "nested" / "c.bin").write_bytes(b"\x00\x01\x02\x03" * 1000)

    arc = tmp_path / "project.lpress"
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
