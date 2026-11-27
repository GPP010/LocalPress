"""Interfaz de línea de comandos (CLI) para LocalPress."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path
from typing import List, Optional

from . import __version__
from .core.analyzer import analyze_path
from .core.binaries import get_capabilities
from .core.engines import (
    benchmark_file,
    compress_bundle_lossless,
    compress_lossless,
    decompress_lossless,
)
from .core.format import inspect_lpress
from .core.media import compress_media_smart

try:
    from rich.console import Console
    from rich.panel import Panel
    from rich.table import Table

    _CONSOLE = Console()
    _HAS_RICH = True
except ImportError:
    _CONSOLE = None
    _HAS_RICH = False


def human_bytes(n: int) -> str:
    value = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            return f"{value:.2f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024.0
    return f"{n} B"


def _print_lossless_result(res_l) -> None:
    pp = f" + {'+'.join(res_l.winning_preprocessors)}" if res_l.winning_preprocessors else ""
    if _HAS_RICH and _CONSOLE is not None:
        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column("Campo", style="cyan bold")
        table.add_column("Valor")
        table.add_row("Entrada", res_l.input_path)
        table.add_row("Salida", res_l.output_path)
        table.add_row("Ganador", f"[green]{res_l.winning_engine}{pp}[/green]")
        table.add_row("Original", human_bytes(res_l.original_size))
        table.add_row("Comprimido", human_bytes(res_l.compressed_size))
        table.add_row(
            "Ahorro",
            f"[bold green]{res_l.saved_percent:.2f}%[/bold green] ({res_l.ratio:.2f}x) en {res_l.duration_seconds:.2f}s",
        )
        table.add_row("SHA-256", res_l.sha256)
        _CONSOLE.print(Panel(table, title="[bold]LocalPress · Sin Pérdida (.lpress)[/bold]", border_style="blue"))
        return

    print(f"[LocalPress .lpress] {res_l.input_path}")
    print(f"  Salida:      {res_l.output_path}")
    print(f"  Ganador:     {res_l.winning_engine}{pp}")
    print(f"  Original:    {human_bytes(res_l.original_size)}")
    print(f"  Comprimido:  {human_bytes(res_l.compressed_size)}")
    print(f"  Ahorro:      {res_l.saved_percent:.2f}% ({res_l.ratio:.2f}x) en {res_l.duration_seconds:.2f}s")
    print(f"  SHA-256:     {res_l.sha256}")


def _print_media_result(res) -> None:
    if _HAS_RICH and _CONSOLE is not None:
        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column("Campo", style="cyan bold")
        table.add_column("Valor")
        table.add_row("Entrada", res.input_path)
        table.add_row("Salida", res.output_path)
        table.add_row("Codec", f"[green]{res.codec_used}[/green] (preset: {res.preset})")
        table.add_row("Original", human_bytes(res.original_size))
        table.add_row("Comprimido", human_bytes(res.compressed_size))
        table.add_row(
            "Ahorro",
            f"[bold green]{res.saved_percent:.2f}%[/bold green] ({res.ratio:.2f}x) en {res.duration_seconds:.2f}s",
        )
        _CONSOLE.print(Panel(table, title="[bold]LocalPress · Formato Extremo[/bold]", border_style="cyan"))
        return

    print(f"[LocalPress Media] {res.input_path}")
    print(f"  Salida:      {res.output_path}")
    print(f"  Codec:       {res.codec_used} (preset: {res.preset})")
    print(f"  Original:    {human_bytes(res.original_size)}")
    print(f"  Comprimido:  {human_bytes(res.compressed_size)}")
    print(f"  Ahorro:      {res.saved_percent:.2f}% ({res.ratio:.2f}x) en {res.duration_seconds:.2f}s")


def _cmd_compress(args: argparse.Namespace) -> int:
    targets = [Path(p).expanduser().resolve() for p in args.inputs]

    # Empaquetado sólido de múltiples entradas en un solo .lpress
    if len(targets) > 1 and not args.media and (args.bundle or args.output):
        out_path = Path(args.output) if args.output else Path.cwd() / "localpress_bundle.lpress"
        bundle_name = out_path.stem
        res_b = compress_bundle_lossless(targets, output_path=out_path, bundle_name=bundle_name, mode=args.mode)
        _print_lossless_result(res_b)
        return 0

    for target in targets:
        out_opt = args.output if len(targets) == 1 else None
        if args.media:
            res = compress_media_smart(
                target,
                output_path=out_opt,
                preset=args.preset,
                output_format=args.format,
            )
            _print_media_result(res)
        else:
            res_l = compress_lossless(target, output_path=out_opt, mode=args.mode)
            _print_lossless_result(res_l)
    return 0


def _cmd_decompress(args: argparse.Namespace) -> int:
    res = decompress_lossless(args.archive, output_dir=args.dir, output_path=args.output)
    if _HAS_RICH and _CONSOLE is not None:
        table = Table(show_header=False, box=None, padding=(0, 2))
        table.add_column("Campo", style="cyan bold")
        table.add_column("Valor")
        table.add_row("Archivo", res.archive_path)
        table.add_row("Restaurado", res.output_path)
        table.add_row("Tamaño", human_bytes(res.restored_size))
        table.add_row("Motor", res.engine)
        table.add_row("SHA-256", f"[bold green]OK ✓[/bold green] {res.sha256}")
        table.add_row("Tiempo", f"{res.duration_seconds:.2f}s")
        _CONSOLE.print(Panel(table, title="[bold]LocalPress · Descompresión Verificada[/bold]", border_style="green"))
        return 0

    print(f"[LocalPress Descompresión] {res.archive_path}")
    print(f"  Restaurado:  {res.output_path}")
    print(f"  Tamaño:      {human_bytes(res.restored_size)}")
    print(f"  Motor:       {res.engine}")
    print(f"  SHA-256 OK:  {res.sha256}")
    print(f"  Tiempo:      {res.duration_seconds:.2f}s")
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    info = inspect_lpress(args.archive)
    print(f"Archivo:       {info['name']} ({'carpeta' if info['is_dir'] else 'archivo'})")
    print(f"Motor:         {info['engine']}")
    print(f"Preprocesado:  {info['preprocessors'] or 'ninguno'}")
    print(f"Original:      {human_bytes(info['original_size'])}")
    print(f"Comprimido:    {human_bytes(info['archive_size'])} (ahorro {info['saved_percent']:.2f}%, {info['ratio']:.2f}x)")
    print(f"SHA-256:       {info['sha256']}")
    print(f"Completo:      {'sí' if info['is_complete'] else 'no (truncado)'}")
    return 0


def _cmd_analyze(args: argparse.Namespace) -> int:
    rep = analyze_path(args.input)
    print(f"Ruta:            {rep.path}")
    print(f"Categoría:       {rep.category} ({'carpeta' if rep.is_dir else 'archivo'})")
    print(f"Tamaño:          {human_bytes(rep.size_bytes)} ({rep.item_count} elemento(s))")
    print(f"Entropía:        {rep.entropy:.3f} / 8.000 bits/byte")
    print(f"Compresibilidad: {rep.compressibility_label}")
    print(f"Recomendación:   {rep.recommended_mode} — {rep.recommendation_reason}")
    return 0


def _cmd_benchmark(args: argparse.Namespace) -> int:
    res = benchmark_file(args.input)
    if _HAS_RICH and _CONSOLE is not None:
        table = Table(title=f"Benchmark sin pérdida — {Path(res.input_path).name} ({human_bytes(res.original_size)})")
        table.add_column("Estrategia", style="bold")
        table.add_column("Tamaño", justify="right")
        table.add_column("Ahorro", justify="right", style="green")
        table.add_column("Tiempo", justify="right", style="cyan")
        for idx, c in enumerate(res.candidates):
            prefix = "★ " if idx == 0 and c.status == "ok" else "  "
            if c.status == "ok":
                saved = (1.0 - (c.size_bytes / max(1, res.original_size))) * 100.0
                table.add_row(f"{prefix}{c.label}", human_bytes(c.size_bytes), f"{saved:.2f}%", f"{c.duration_ms:.1f} ms")
            else:
                table.add_row(f"  {c.label}", "[red]ERROR[/red]", "-", f"{c.duration_ms:.1f} ms")
        _CONSOLE.print(table)
        return 0

    print(f"Benchmark sin pérdida para: {res.input_path} ({human_bytes(res.original_size)})")
    print("-" * 72)
    print(f"{'Estrategia':<36} {'Tamaño':>14} {'Ahorro':>10} {'Tiempo':>10}")
    print("-" * 72)
    for c in res.candidates:
        if c.status == "ok":
            saved = (1.0 - (c.size_bytes / max(1, res.original_size))) * 100.0
            print(f"{c.label:<36} {human_bytes(c.size_bytes):>14} {saved:>9.2f}% {c.duration_ms:>8.1f}ms")
        else:
            print(f"{c.label:<36} {'ERROR':>14} {'-':>10} {c.duration_ms:>8.1f}ms")
    return 0


def _cmd_ui(args: argparse.Namespace) -> int:
    try:
        import uvicorn
        from .web.server import app
    except ImportError as exc:
        print(f"Error: faltan dependencias web (fastapi/uvicorn): {exc}", file=sys.stderr)
        return 1

    url = f"http://{args.host}:{args.port}"
    print(f"Iniciando LocalPress v{__version__} UI en {url}")
    print(f"Motores detectados: {get_capabilities()}")
    if not args.no_browser:
        webbrowser.open(url)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="localpress",
        description="LocalPress — Compresor extremo universal (.lpress sin pérdida + optimización por formato)",
    )
    parser.add_argument("--version", action="version", version=f"LocalPress {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_comp = sub.add_parser("compress", aliases=["c"], help="Comprime uno o varios archivos o carpetas")
    p_comp.add_argument("inputs", nargs="+", help="Una o varias rutas a archivos o carpetas")
    p_comp.add_argument("-o", "--output", default=None, help="Ruta de salida opcional")
    p_comp.add_argument(
        "--bundle",
        action="store_true",
        help="Empaquetar múltiples archivos en un único .lpress sólido",
    )
    p_comp.add_argument(
        "--mode",
        default="auto",
        choices=[
            "auto",
            "fast",
            "xz-extreme",
            "xz-dict",
            "xz-arm64",
            "xz-x86",
            "xz-delta4",
            "zstd-ultra",
            "brotli-max",
            "bzip2-max",
            "zlib-max",
            "store",
        ],
        help="Estrategia para compresión sin pérdida (.lpress)",
    )
    p_comp.add_argument("--media", action="store_true", help="Usar modo formato extremo (imagen/vídeo/audio/Office/PDF)")
    p_comp.add_argument(
        "--preset",
        default="high",
        choices=["lossless_opt", "balanced", "high", "extreme"],
        help="Intensidad en modo --media",
    )
    p_comp.add_argument(
        "--format",
        default="auto",
        choices=["auto", "keep", "avif", "webp", "jpg", "png"],
        help="Formato destino para imágenes en modo --media",
    )
    p_comp.set_defaults(func=_cmd_compress)

    p_dec = sub.add_parser("decompress", aliases=["x"], help="Descomprime un archivo .lpress")
    p_dec.add_argument("archive", help="Archivo .lpress")
    p_dec.add_argument("-d", "--dir", default=None, help="Carpeta destino")
    p_dec.add_argument("-o", "--output", default=None, help="Ruta exacta de salida")
    p_dec.set_defaults(func=_cmd_decompress)

    p_ins = sub.add_parser("inspect", help="Muestra metadatos de un archivo .lpress")
    p_ins.add_argument("archive", help="Archivo .lpress")
    p_ins.set_defaults(func=_cmd_inspect)

    p_ana = sub.add_parser("analyze", help="Analiza entropía y compresibilidad de una ruta")
    p_ana.add_argument("input", help="Archivo o carpeta")
    p_ana.set_defaults(func=_cmd_analyze)

    p_bench = sub.add_parser("benchmark", help="Compara todos los motores sin pérdida sobre un archivo")
    p_bench.add_argument("input", help="Archivo a evaluar")
    p_bench.set_defaults(func=_cmd_benchmark)

    p_ui = sub.add_parser("ui", help="Abre la interfaz web local de LocalPress")
    p_ui.add_argument("--host", default="127.0.0.1")
    p_ui.add_argument("--port", type=int, default=8420)
    p_ui.add_argument("--no-browser", action="store_true")
    p_ui.set_defaults(func=_cmd_ui)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
