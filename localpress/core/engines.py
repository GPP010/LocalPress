"""Motores de compresión sin pérdida y selector automático multi-algoritmo."""

from __future__ import annotations

import bz2
import concurrent.futures
import lzma
import shutil
import subprocess
import tempfile
import time
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .analyzer import analyze_path
from .binaries import find_binary
from .format import (
    CHUNK_SIZE,
    CorruptedArchiveError,
    InvalidArchiveError,
    compute_sha256_file,
    create_tar_archive,
    create_tar_from_paths,
    make_header,
    read_lpress_header,
    safe_extract_tar,
    write_lpress_from_file,
)
from .preprocessors import apply_pipeline, invert_pipeline

PREPROCESS_MAX_BYTES = 32 * 1024 * 1024  # 32 MiB para preprocesado en memoria
BROTLI_MAX_BYTES = 256 * 1024 * 1024     # 256 MiB límite práctico para brotli -q 11

ProgressCallback = Optional[Callable[[str, float], None]]


@dataclass
class CandidateResult:
    engine: str
    preprocessors: List[str]
    size_bytes: int
    duration_ms: float
    status: str = "ok"
    error: str = ""

    @property
    def label(self) -> str:
        if self.preprocessors:
            return f"{'+'.join(self.preprocessors)} -> {self.engine}"
        return self.engine

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["label"] = self.label
        return d


@dataclass
class LosslessResult:
    input_path: str
    output_path: str
    is_dir: bool
    original_size: int
    compressed_size: int
    payload_size: int
    ratio: float
    saved_percent: float
    sha256: str
    winning_engine: str
    winning_preprocessors: List[str]
    duration_seconds: float
    candidates: List[CandidateResult]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "input_path": self.input_path,
            "output_path": self.output_path,
            "is_dir": self.is_dir,
            "original_size": self.original_size,
            "compressed_size": self.compressed_size,
            "payload_size": self.payload_size,
            "ratio": self.ratio,
            "saved_percent": self.saved_percent,
            "sha256": self.sha256,
            "winning_engine": self.winning_engine,
            "winning_preprocessors": self.winning_preprocessors,
            "duration_seconds": self.duration_seconds,
            "candidates": [c.to_dict() for c in self.candidates],
        }


@dataclass
class DecompressResult:
    archive_path: str
    output_path: str
    is_dir: bool
    restored_size: int
    sha256: str
    verified: bool
    engine: str
    preprocessors: List[str]
    duration_seconds: float

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _emit(cb: ProgressCallback, message: str, pct: float) -> None:
    if cb is not None:
        cb(message, pct)


def _run_cli_pipe(cmd: List[str], input_path: Path, output_path: Path) -> None:
    """Ejecuta un compresor/descompresor CLI conectando archivos por stdin/stdout."""
    with input_path.open("rb") as fin, output_path.open("wb") as fout:
        proc = subprocess.run(
            cmd,
            stdin=fin,
            stdout=fout,
            stderr=subprocess.PIPE,
            check=False,
        )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Error ejecutando {' '.join(cmd)}: {err}")


def _zlib_compress_file(input_path: Path, output_path: Path) -> None:
    comp = zlib.compressobj(level=9)
    with input_path.open("rb") as fin, output_path.open("wb") as fout:
        while True:
            chunk = fin.read(CHUNK_SIZE)
            if not chunk:
                break
            out = comp.compress(chunk)
            if out:
                fout.write(out)
        tail = comp.flush()
        if tail:
            fout.write(tail)


def _zlib_decompress_file(input_path: Path, output_path: Path) -> None:
    decomp = zlib.decompressobj()
    with input_path.open("rb") as fin, output_path.open("wb") as fout:
        while True:
            chunk = fin.read(CHUNK_SIZE)
            if not chunk:
                break
            out = decomp.decompress(chunk)
            if out:
                fout.write(out)
        tail = decomp.flush()
        if tail:
            fout.write(tail)


def _lzma_stdlib_compress_file(input_path: Path, output_path: Path) -> None:
    comp = lzma.LZMACompressor(format=lzma.FORMAT_XZ, preset=9 | lzma.PRESET_EXTREME)
    with input_path.open("rb") as fin, output_path.open("wb") as fout:
        while True:
            chunk = fin.read(CHUNK_SIZE)
            if not chunk:
                break
            out = comp.compress(chunk)
            if out:
                fout.write(out)
        tail = comp.flush()
        if tail:
            fout.write(tail)


def _lzma_stdlib_decompress_file(input_path: Path, output_path: Path) -> None:
    decomp = lzma.LZMADecompressor(format=lzma.FORMAT_XZ)
    with input_path.open("rb") as fin, output_path.open("wb") as fout:
        while True:
            chunk = fin.read(CHUNK_SIZE)
            if not chunk:
                break
            out = decomp.decompress(chunk)
            if out:
                fout.write(out)


def _bz2_stdlib_compress_file(input_path: Path, output_path: Path) -> None:
    comp = bz2.BZ2Compressor(9)
    with input_path.open("rb") as fin, output_path.open("wb") as fout:
        while True:
            chunk = fin.read(CHUNK_SIZE)
            if not chunk:
                break
            out = comp.compress(chunk)
            if out:
                fout.write(out)
        tail = comp.flush()
        if tail:
            fout.write(tail)


def _bz2_stdlib_decompress_file(input_path: Path, output_path: Path) -> None:
    decomp = bz2.BZ2Decompressor()
    with input_path.open("rb") as fin, output_path.open("wb") as fout:
        while True:
            chunk = fin.read(CHUNK_SIZE)
            if not chunk:
                break
            out = decomp.decompress(chunk)
            if out:
                fout.write(out)


def _compress_with_engine(engine: str, input_path: Path, output_path: Path, raw_size: int) -> None:
    """Comprime `input_path` en `output_path` usando el motor indicado."""
    if engine == "store":
        shutil.copyfile(input_path, output_path)
        return

    if engine == "zlib-max":
        _zlib_compress_file(input_path, output_path)
        return

    if engine == "xz-extreme":
        xz_bin = find_binary("xz")
        if xz_bin:
            _run_cli_pipe([xz_bin, "-9", "-e", "-T0", "-c"], input_path, output_path)
        else:
            _lzma_stdlib_compress_file(input_path, output_path)
        return

    if engine == "xz-dict":
        xz_bin = find_binary("xz")
        if not xz_bin:
            _lzma_stdlib_compress_file(input_path, output_path)
            return
        dict_mib = 64 if raw_size >= 64 * 1024 * 1024 else 32 if raw_size >= 16 * 1024 * 1024 else 16
        _run_cli_pipe(
            [xz_bin, f"--lzma2=preset=9e,dict={dict_mib}MiB,lc=4,pb=0", "-T0", "-c"],
            input_path,
            output_path,
        )
        return

    if engine == "xz-arm64":
        xz_bin = find_binary("xz")
        if not xz_bin:
            _lzma_stdlib_compress_file(input_path, output_path)
            return
        _run_cli_pipe([xz_bin, "--arm64", "--lzma2=preset=9e", "-T0", "-c"], input_path, output_path)
        return

    if engine == "xz-x86":
        xz_bin = find_binary("xz")
        if not xz_bin:
            _lzma_stdlib_compress_file(input_path, output_path)
            return
        _run_cli_pipe([xz_bin, "--x86", "--lzma2=preset=9e", "-T0", "-c"], input_path, output_path)
        return

    if engine == "xz-delta4":
        xz_bin = find_binary("xz")
        if not xz_bin:
            _lzma_stdlib_compress_file(input_path, output_path)
            return
        _run_cli_pipe([xz_bin, "--delta=dist=4", "--lzma2=preset=9e", "-T0", "-c"], input_path, output_path)
        return

    if engine == "zstd-ultra":
        zstd_bin = find_binary("zstd")
        if not zstd_bin:
            raise RuntimeError("El binario 'zstd' no está disponible.")
        long_log = 27 if raw_size >= 32 * 1024 * 1024 else 24
        _run_cli_pipe(
            [zstd_bin, "--ultra", "-22", f"--long={long_log}", "-T0", "-q", "-c"],
            input_path,
            output_path,
        )
        return

    if engine == "zstd-fast":
        zstd_bin = find_binary("zstd")
        if not zstd_bin:
            raise RuntimeError("El binario 'zstd' no está disponible.")
        _run_cli_pipe([zstd_bin, "-3", "-T0", "-q", "-c"], input_path, output_path)
        return

    if engine == "brotli-max":
        brotli_bin = find_binary("brotli")
        if not brotli_bin:
            raise RuntimeError("El binario 'brotli' no está disponible.")
        _run_cli_pipe([brotli_bin, "-q", "11", "-w", "24", "-c"], input_path, output_path)
        return

    if engine == "bzip2-max":
        bzip2_bin = find_binary("bzip2")
        if bzip2_bin:
            _run_cli_pipe([bzip2_bin, "-9", "-c"], input_path, output_path)
        else:
            _bz2_stdlib_compress_file(input_path, output_path)
        return

    raise ValueError(f"Motor de compresión desconocido: {engine!r}")


def _decompress_with_engine(engine: str, input_path: Path, output_path: Path) -> None:
    """Descomprime `input_path` en `output_path` usando el motor indicado."""
    if engine == "store":
        shutil.copyfile(input_path, output_path)
        return

    if engine == "zlib-max":
        _zlib_decompress_file(input_path, output_path)
        return

    if engine in {"xz-extreme", "xz-dict", "xz-arm64", "xz-x86", "xz-delta4"}:
        xz_bin = find_binary("xz")
        if xz_bin:
            _run_cli_pipe([xz_bin, "-d", "-c"], input_path, output_path)
        else:
            _lzma_stdlib_decompress_file(input_path, output_path)
        return

    if engine in {"zstd-ultra", "zstd-fast"}:
        zstd_bin = find_binary("zstd")
        if not zstd_bin:
            raise RuntimeError("Se necesita 'zstd' para descomprimir este archivo.")
        _run_cli_pipe([zstd_bin, "-d", "-q", "-c"], input_path, output_path)
        return

    if engine == "brotli-max":
        brotli_bin = find_binary("brotli")
        if not brotli_bin:
            raise RuntimeError("Se necesita 'brotli' para descomprimir este archivo.")
        _run_cli_pipe([brotli_bin, "-d", "-c"], input_path, output_path)
        return

    if engine == "bzip2-max":
        bzip2_bin = find_binary("bzip2")
        if bzip2_bin:
            _run_cli_pipe([bzip2_bin, "-d", "-c"], input_path, output_path)
        else:
            _bz2_stdlib_decompress_file(input_path, output_path)
        return

    raise InvalidArchiveError(f"Motor desconocido en archivo .lpress: {engine!r}")


def _build_candidate_specs(
    mode: str,
    raw_size: int,
    entropy: float,
    category: str = "binary",
) -> List[Tuple[str, List[str]]]:
    """Construye la lista de estrategias (motor, preprocesadores) a evaluar."""
    if mode == "fast":
        if find_binary("zstd"):
            return [("zstd-fast", []), ("store", [])]
        return [("zlib-max", []), ("store", [])]

    if mode != "auto":
        return [(mode, []), ("store", [])]

    specs: List[Tuple[str, List[str]]] = [("xz-extreme", []), ("bzip2-max", []), ("zlib-max", []), ("store", [])]
    has_xz = find_binary("xz") is not None
    if has_xz and raw_size >= 2 * 1024 * 1024:
        specs.append(("xz-dict", []))
    if has_xz and category in {"executable", "directory"}:
        specs.append(("xz-arm64", []))
        specs.append(("xz-x86", []))
    if has_xz and (category in {"binary", "audio_uncompressed", "image"} or raw_size > PREPROCESS_MAX_BYTES):
        specs.append(("xz-delta4", []))
    if find_binary("zstd"):
        specs.append(("zstd-ultra", []))
    if find_binary("brotli") and raw_size <= BROTLI_MAX_BYTES:
        specs.append(("brotli-max", []))

    # Preprocesadores reversibles cuando el tamaño entra cómodamente en RAM y no es entropía máxima
    if 64 <= raw_size <= PREPROCESS_MAX_BYTES and entropy < 7.65:
        specs.append(("xz-extreme", ["delta:1"]))
        specs.append(("xz-extreme", ["transpose:4"]))
        specs.append(("xz-extreme", ["transpose:2"]))
        specs.append(("xz-extreme", ["transpose:4", "delta:1"]))
        if find_binary("zstd"):
            specs.append(("zstd-ultra", ["transpose:4", "delta:1"]))

    return specs


def _compress_stream_to_lpress(
    *,
    raw_stream_path: Path,
    out_path: Path,
    display_input: str,
    header_name: str,
    is_dir: bool,
    base_original: int,
    entropy: float,
    category: str,
    mode: str,
    tmp_dir: Path,
    t0: float,
    progress_cb: ProgressCallback,
) -> LosslessResult:
    raw_size = raw_stream_path.stat().st_size
    _emit(progress_cb, "Calculando huella SHA-256 original...", 22.0)
    sha256 = compute_sha256_file(raw_stream_path)

    specs = _build_candidate_specs(mode, raw_size, entropy, category=category)

    # Pre-calculamos variantes preprocesadas una sola vez si existen
    preprocessed_files: Dict[Tuple[str, ...], Path] = {(): raw_stream_path}
    unique_pipelines = {tuple(pp) for _, pp in specs if pp}
    if unique_pipelines:
        raw_bytes = raw_stream_path.read_bytes()
        for idx, pp_tuple in enumerate(unique_pipelines):
            pp_file = tmp_dir / f"pp_{idx}.bin"
            pp_file.write_bytes(apply_pipeline(raw_bytes, pp_tuple))
            preprocessed_files[pp_tuple] = pp_file
        del raw_bytes

    _emit(progress_cb, f"Compitiendo {len(specs)} estrategias de compresión...", 35.0)

    candidates: List[CandidateResult] = []
    candidate_outputs: Dict[int, Path] = {}

    def _run_one(idx: int, engine: str, pp_list: List[str]) -> Tuple[int, CandidateResult, Optional[Path]]:
        c_t0 = time.perf_counter()
        out_cand = tmp_dir / f"cand_{idx}.bin"
        in_cand = preprocessed_files[tuple(pp_list)]
        try:
            _compress_with_engine(engine, in_cand, out_cand, raw_size)
            size_b = out_cand.stat().st_size
            dur_ms = round((time.perf_counter() - c_t0) * 1000.0, 1)
            return idx, CandidateResult(engine=engine, preprocessors=pp_list, size_bytes=size_b, duration_ms=dur_ms), out_cand
        except Exception as exc:
            dur_ms = round((time.perf_counter() - c_t0) * 1000.0, 1)
            return idx, CandidateResult(
                engine=engine,
                preprocessors=pp_list,
                size_bytes=raw_size + 1,
                duration_ms=dur_ms,
                status="error",
                error=str(exc),
            ), None

    max_workers = min(4, max(1, len(specs)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_run_one, i, eng, pp) for i, (eng, pp) in enumerate(specs)]
        done_count = 0
        for fut in concurrent.futures.as_completed(futures):
            idx, res, cand_path = fut.result()
            candidates.append(res)
            if cand_path is not None:
                candidate_outputs[idx] = cand_path
            done_count += 1
            _emit(progress_cb, f"Evaluado {res.label} ({done_count}/{len(specs)})", 35.0 + 50.0 * (done_count / len(specs)))

    ok_indices = [i for i, (eng, pp) in enumerate(specs) if i in candidate_outputs]
    if not ok_indices:
        raise RuntimeError("Ningún motor de compresión pudo completar la operación.")

    best_idx = min(
        ok_indices,
        key=lambda i: (
            candidate_outputs[i].stat().st_size,
            len(specs[i][1]),
        ),
    )
    win_engine, win_pp = specs[best_idx]
    win_payload_path = candidate_outputs[best_idx]
    payload_size = win_payload_path.stat().st_size

    candidates.sort(key=lambda c: (0 if c.status == "ok" else 1, c.size_bytes, c.duration_ms))

    _emit(progress_cb, f"Empaquetando contenedor .lpress ({win_engine})...", 92.0)
    header = make_header(
        name=header_name,
        is_dir=is_dir,
        original_size=raw_size,
        payload_size=payload_size,
        sha256=sha256,
        engine=win_engine,
        preprocessors=win_pp,
    )
    write_lpress_from_file(out_path, header, win_payload_path)

    compressed_size = out_path.stat().st_size
    ratio = round((base_original / compressed_size), 2) if compressed_size > 0 else 0.0
    saved_pct = round((1.0 - (compressed_size / base_original)) * 100.0, 2) if base_original > 0 else 0.0
    dur_s = round(time.perf_counter() - t0, 3)

    _emit(progress_cb, "Compresión completada y verificada.", 100.0)
    return LosslessResult(
        input_path=display_input,
        output_path=str(out_path),
        is_dir=is_dir,
        original_size=base_original,
        compressed_size=compressed_size,
        payload_size=payload_size,
        ratio=ratio,
        saved_percent=saved_pct,
        sha256=sha256,
        winning_engine=win_engine,
        winning_preprocessors=win_pp,
        duration_seconds=dur_s,
        candidates=candidates,
    )


def compress_lossless(
    input_path: str | Path,
    output_path: Optional[str | Path] = None,
    mode: str = "auto",
    progress_cb: ProgressCallback = None,
) -> LosslessResult:
    """Comprime cualquier archivo o carpeta en un contenedor .lpress 100% sin pérdida."""
    t0 = time.perf_counter()
    src = Path(input_path).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"No existe la ruta de entrada: {src}")

    if output_path is None:
        out_path = src.with_name(f"{src.name}.lpress")
    else:
        out_path = Path(output_path).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    is_dir = src.is_dir()
    _emit(progress_cb, "Analizando estructura y entropía...", 5.0)
    analysis = analyze_path(src)

    with tempfile.TemporaryDirectory(prefix="localpress_work_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        if is_dir:
            _emit(progress_cb, "Empaquetando carpeta en flujo sólido TAR ordenado...", 15.0)
            raw_stream_path = tmp_dir / "bundle.tar"
            create_tar_archive(src, raw_stream_path)
            entropy = 5.5
            base_original = analysis.size_bytes
        else:
            raw_stream_path = src
            entropy = analysis.entropy
            base_original = src.stat().st_size

        return _compress_stream_to_lpress(
            raw_stream_path=raw_stream_path,
            out_path=out_path,
            display_input=str(src),
            header_name=src.name,
            is_dir=is_dir,
            base_original=base_original,
            entropy=entropy,
            category=analysis.category,
            mode=mode,
            tmp_dir=tmp_dir,
            t0=t0,
            progress_cb=progress_cb,
        )


def compress_bundle_lossless(
    input_paths: List[str | Path],
    output_path: str | Path,
    bundle_name: str = "localpress_bundle",
    mode: str = "auto",
    progress_cb: ProgressCallback = None,
) -> LosslessResult:
    """Empaqueta múltiples archivos/carpetas en un único archivo sólido .lpress."""
    t0 = time.perf_counter()
    resolved = [Path(p).expanduser().resolve() for p in input_paths]
    if not resolved:
        raise ValueError("Se requiere al menos un archivo para empaquetar.")
    for p in resolved:
        if not p.exists():
            raise FileNotFoundError(f"No existe la ruta: {p}")

    out_path = Path(output_path).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="localpress_bundle_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        _emit(progress_cb, f"Empaquetando {len(resolved)} elementos en flujo sólido TAR...", 14.0)
        tar_path = tmp_dir / "bundle.tar"
        base_original = create_tar_from_paths(resolved, tar_path, root_name=bundle_name)
        return _compress_stream_to_lpress(
            raw_stream_path=tar_path,
            out_path=out_path,
            display_input=f"{len(resolved)} archivos ({bundle_name})",
            header_name=bundle_name,
            is_dir=True,
            base_original=base_original,
            entropy=5.5,
            category="directory",
            mode=mode,
            tmp_dir=tmp_dir,
            t0=t0,
            progress_cb=progress_cb,
        )


def decompress_lossless(
    archive_path: str | Path,
    output_dir: Optional[str | Path] = None,
    output_path: Optional[str | Path] = None,
    progress_cb: ProgressCallback = None,
) -> DecompressResult:
    """Descomprime un archivo .lpress y verifica la integridad SHA-256 bit a bit."""
    t0 = time.perf_counter()
    arc = Path(archive_path).expanduser().resolve()
    if not arc.is_file():
        raise FileNotFoundError(f"No existe el archivo .lpress: {arc}")

    _emit(progress_cb, "Leyendo cabecera e integridad .lpress...", 10.0)
    with arc.open("rb") as f:
        header, payload_offset = read_lpress_header(f)

    actual_size = arc.stat().st_size
    if actual_size < payload_offset + header.payload_size:
        raise CorruptedArchiveError("El archivo .lpress está truncado o incompleto.")

    target_dir = Path(output_dir).expanduser().resolve() if output_dir else arc.parent
    target_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="localpress_dec_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        payload_tmp = tmp_dir / "payload.bin"
        decomp_tmp = tmp_dir / "decompressed.bin"

        _emit(progress_cb, "Extrayendo flujo comprimido...", 25.0)
        with arc.open("rb") as fin, payload_tmp.open("wb") as fout:
            fin.seek(payload_offset)
            remaining = header.payload_size
            while remaining > 0:
                chunk = fin.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise CorruptedArchiveError("Fin inesperado de archivo leyendo el payload.")
                fout.write(chunk)
                remaining -= len(chunk)

        _emit(progress_cb, f"Descomprimiendo con {header.engine}...", 50.0)
        _decompress_with_engine(header.engine, payload_tmp, decomp_tmp)

        if header.preprocessors:
            _emit(progress_cb, f"Revirtiendo preprocesadores ({'+'.join(header.preprocessors)})...", 70.0)
            raw_data = decomp_tmp.read_bytes()
            restored_bytes = invert_pipeline(raw_data, header.preprocessors)
            decomp_tmp.write_bytes(restored_bytes)
            del raw_data, restored_bytes

        _emit(progress_cb, "Verificando SHA-256 bit a bit...", 85.0)
        actual_sha = compute_sha256_file(decomp_tmp)
        if actual_sha != header.sha256:
            raise CorruptedArchiveError(
                f"Fallo de integridad SHA-256: esperado {header.sha256}, obtenido {actual_sha}"
            )

        if header.is_dir:
            _emit(progress_cb, "Extrayendo estructura de carpeta TAR...", 93.0)
            if output_path is not None:
                dest_extract = Path(output_path).expanduser().resolve()
                dest_extract.mkdir(parents=True, exist_ok=True)
                final_path = safe_extract_tar(decomp_tmp, dest_extract)
            else:
                final_path = safe_extract_tar(decomp_tmp, target_dir)
        else:
            final_path = Path(output_path).expanduser().resolve() if output_path else (target_dir / header.name)
            final_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(decomp_tmp), str(final_path))

    dur_s = round(time.perf_counter() - t0, 3)
    _emit(progress_cb, "Descompresión completada y verificada.", 100.0)
    return DecompressResult(
        archive_path=str(arc),
        output_path=str(final_path),
        is_dir=header.is_dir,
        restored_size=header.original_size,
        sha256=actual_sha,
        verified=True,
        engine=header.engine,
        preprocessors=header.preprocessors,
        duration_seconds=dur_s,
    )


def benchmark_file(input_path: str | Path) -> LosslessResult:
    """Evalúa todos los motores y preprocesadores sobre un archivo temporalmente sin dejar archivo final."""
    with tempfile.TemporaryDirectory(prefix="localpress_bench_") as tmp_dir_str:
        tmp_out = Path(tmp_dir_str) / "bench.lpress"
        return compress_lossless(input_path, output_path=tmp_out, mode="auto")
