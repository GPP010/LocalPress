"""Servidor FastAPI local para LocalPress."""

from __future__ import annotations

import atexit
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import __version__
from ..core.analyzer import analyze_path
from ..core.binaries import get_capabilities
from ..core.engines import compress_bundle_lossless, compress_lossless, decompress_lossless
from ..core.format import inspect_lpress
from ..core.media import compress_media_smart

STATIC_DIR = Path(__file__).parent / "static"
WORK_ROOT = Path(tempfile.mkdtemp(prefix="localpress_ui_"))
atexit.register(lambda: shutil.rmtree(WORK_ROOT, ignore_errors=True))

app = FastAPI(title="LocalPress", version=__version__)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

_EXECUTOR = ThreadPoolExecutor(max_workers=2)
_LOCK = threading.Lock()
_UPLOADS: Dict[str, Path] = {}
_JOBS: Dict[str, Dict[str, Any]] = {}


class AnalyzePathRequest(BaseModel):
    path: str


class CompressRequest(BaseModel):
    source_type: str  # "path" | "token" | "bundle"
    path: Optional[str] = None
    token: Optional[str] = None
    tokens: Optional[List[str]] = None
    bundle_name: str = "paquete_localpress"
    strategy: str = "lossless"  # "lossless" | "media"
    lossless_mode: str = "auto"
    media_preset: str = "high"
    media_format: str = "auto"
    output_dir: Optional[str] = None


class DecompressRequest(BaseModel):
    source_type: str  # "path" | "token"
    path: Optional[str] = None
    token: Optional[str] = None
    output_dir: Optional[str] = None


def _sanitize_filename(name: str) -> str:
    clean = Path(unquote(name)).name.strip()
    return clean or "archivo.bin"


def _resolve_source(source_type: str, path_str: Optional[str], token: Optional[str]) -> Path:
    if source_type == "token":
        if not token:
            raise HTTPException(status_code=400, detail="Falta el token del archivo subido.")
        with _LOCK:
            p = _UPLOADS.get(token)
        if not p or not p.exists():
            raise HTTPException(status_code=404, detail="Archivo subido no encontrado o expirado.")
        return p
    if source_type == "path":
        if not path_str:
            raise HTTPException(status_code=400, detail="Falta la ruta del archivo o carpeta.")
        p = Path(path_str).expanduser().resolve()
        if not p.exists():
            raise HTTPException(status_code=404, detail=f"No existe la ruta: {p}")
        return p
    raise HTTPException(status_code=400, detail=f"source_type inválido: {source_type}")


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(content=html)


@app.get("/api/capabilities")
def capabilities() -> Dict[str, Any]:
    return {
        "version": __version__,
        "platform": sys.platform,
        "capabilities": get_capabilities(),
    }


@app.get("/api/pick")
def pick_dialog(kind: str = Query("file", pattern="^(file|folder)$")) -> Dict[str, Any]:
    """Abre el selector nativo de Finder en macOS para elegir archivo o carpeta."""
    if sys.platform != "darwin":
        raise HTTPException(status_code=501, detail="Selector nativo solo disponible en macOS.")

    script = (
        'POSIX path of (choose folder with prompt "Selecciona una carpeta para comprimir")'
        if kind == "folder"
        else 'POSIX path of (choose file with prompt "Selecciona un archivo para LocalPress")'
    )
    proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return {"cancelled": True, "path": None}
    chosen = proc.stdout.strip().rstrip("/") if kind == "folder" else proc.stdout.strip()
    return {"cancelled": False, "path": chosen}


@app.post("/api/analyze/path")
def analyze_from_path(req: AnalyzePathRequest) -> Dict[str, Any]:
    try:
        report = analyze_path(req.path).to_dict()
        if report["category"] == "lpress_archive":
            report["lpress_info"] = inspect_lpress(req.path)
        return report
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/analyze/upload")
async def analyze_from_upload(request: Request) -> Dict[str, Any]:
    raw_name = request.headers.get("X-Filename", "archivo.bin")
    filename = _sanitize_filename(raw_name)
    token = uuid.uuid4().hex
    upload_dir = WORK_ROOT / "uploads" / token
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / filename

    with dest.open("wb") as fout:
        async for chunk in request.stream():
            if chunk:
                fout.write(chunk)

    with _LOCK:
        _UPLOADS[token] = dest

    report = analyze_path(dest).to_dict()
    if report["category"] == "lpress_archive":
        report["lpress_info"] = inspect_lpress(dest)
    return {"token": token, "analysis": report}


@app.post("/api/compress")
def start_compress(req: CompressRequest) -> Dict[str, Any]:
    bundle_paths: Optional[List[Path]] = None
    src: Optional[Path] = None

    if req.source_type == "bundle":
        if not req.tokens:
            raise HTTPException(status_code=400, detail="Falta la lista de archivos para el paquete sólido.")
        bundle_paths = []
        with _LOCK:
            for tok in req.tokens:
                p = _UPLOADS.get(tok)
                if not p or not p.exists():
                    raise HTTPException(status_code=404, detail=f"Archivo subido no encontrado: {tok}")
                bundle_paths.append(p)
    else:
        src = _resolve_source(req.source_type, req.path, req.token)

    job_id = uuid.uuid4().hex
    job_dir = WORK_ROOT / "jobs" / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    with _LOCK:
        _JOBS[job_id] = {
            "job_id": job_id,
            "kind": "compress",
            "status": "queued",
            "progress": 0.0,
            "message": "En cola...",
            "result": None,
            "error": None,
            "download_path": None,
            "download_name": None,
        }

    def _progress(msg: str, pct: float) -> None:
        with _LOCK:
            if job_id in _JOBS:
                _JOBS[job_id]["message"] = msg
                _JOBS[job_id]["progress"] = round(pct, 1)

    def _worker() -> None:
        with _LOCK:
            _JOBS[job_id]["status"] = "running"
        try:
            if req.source_type == "bundle" and bundle_paths is not None:
                safe_bundle = _sanitize_filename(req.bundle_name).removesuffix(".lpress") or "paquete_localpress"
                out_lpress = job_dir / f"{safe_bundle}.lpress"
                res_b = compress_bundle_lossless(
                    bundle_paths,
                    output_path=out_lpress,
                    bundle_name=safe_bundle,
                    mode=req.lossless_mode,
                    progress_cb=_progress,
                )
                res_dict = res_b.to_dict()
                dl_path = Path(res_dict["output_path"])
            else:
                assert src is not None
                if req.source_type == "token":
                    out_dir = job_dir
                elif req.output_dir:
                    out_dir = Path(req.output_dir).expanduser().resolve()
                    out_dir.mkdir(parents=True, exist_ok=True)
                else:
                    out_dir = src.parent

                if req.strategy == "media":
                    res_tmp = compress_media_smart(
                        src,
                        output_path=None,
                        preset=req.media_preset,
                        output_format=req.media_format,
                        progress_cb=_progress,
                    )
                    produced = Path(res_tmp.output_path)
                    if (req.source_type == "token" or req.output_dir) and produced.parent != out_dir:
                        final_dest = out_dir / produced.name
                        shutil.move(str(produced), str(final_dest))
                        res_tmp.output_path = str(final_dest)
                    res_dict = res_tmp.to_dict()
                    dl_path = Path(res_dict["output_path"])
                else:
                    out_lpress = out_dir / f"{src.name}.lpress"
                    res_l = compress_lossless(
                        src,
                        output_path=out_lpress,
                        mode=req.lossless_mode,
                        progress_cb=_progress,
                    )
                    res_dict = res_l.to_dict()
                    dl_path = Path(res_dict["output_path"])

            with _LOCK:
                _JOBS[job_id].update(
                    {
                        "status": "done",
                        "progress": 100.0,
                        "message": "Completado",
                        "result": res_dict,
                        "download_path": str(dl_path),
                        "download_name": dl_path.name,
                    }
                )
        except Exception as exc:
            with _LOCK:
                _JOBS[job_id].update(
                    {
                        "status": "error",
                        "message": str(exc),
                        "error": str(exc),
                    }
                )

    _EXECUTOR.submit(_worker)
    return {"job_id": job_id}


@app.post("/api/decompress")
def start_decompress(req: DecompressRequest) -> Dict[str, Any]:
    src = _resolve_source(req.source_type, req.path, req.token)
    job_id = uuid.uuid4().hex
    job_dir = WORK_ROOT / "jobs" / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    with _LOCK:
        _JOBS[job_id] = {
            "job_id": job_id,
            "kind": "decompress",
            "status": "queued",
            "progress": 0.0,
            "message": "En cola...",
            "result": None,
            "error": None,
            "download_path": None,
            "download_name": None,
        }

    def _progress(msg: str, pct: float) -> None:
        with _LOCK:
            if job_id in _JOBS:
                _JOBS[job_id]["message"] = msg
                _JOBS[job_id]["progress"] = round(pct, 1)

    def _worker() -> None:
        with _LOCK:
            _JOBS[job_id]["status"] = "running"
        try:
            if req.source_type == "token":
                target_dir = job_dir / "extracted"
            elif req.output_dir:
                target_dir = Path(req.output_dir).expanduser().resolve()
            else:
                target_dir = src.parent

            res = decompress_lossless(src, output_dir=target_dir, progress_cb=_progress)
            out_p = Path(res.output_path)

            if out_p.is_dir():
                zip_dl = Path(shutil.make_archive(str(job_dir / out_p.name), "zip", root_dir=out_p.parent, base_dir=out_p.name))
                dl_path = zip_dl
                dl_name = zip_dl.name
            else:
                dl_path = out_p
                dl_name = out_p.name

            with _LOCK:
                _JOBS[job_id].update(
                    {
                        "status": "done",
                        "progress": 100.0,
                        "message": "Descomprimido y verificado con SHA-256.",
                        "result": res.to_dict(),
                        "download_path": str(dl_path),
                        "download_name": dl_name,
                    }
                )
        except Exception as exc:
            with _LOCK:
                _JOBS[job_id].update(
                    {
                        "status": "error",
                        "message": str(exc),
                        "error": str(exc),
                    }
                )

    _EXECUTOR.submit(_worker)
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> Dict[str, Any]:
    with _LOCK:
        job = _JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Trabajo no encontrado.")
        return {
            "job_id": job["job_id"],
            "kind": job["kind"],
            "status": job["status"],
            "progress": job["progress"],
            "message": job["message"],
            "result": job["result"],
            "error": job["error"],
            "download_ready": job["status"] == "done" and job["download_path"] is not None,
            "download_name": job["download_name"],
        }


@app.get("/api/jobs/{job_id}/download")
def download_job(job_id: str) -> FileResponse:
    with _LOCK:
        job = _JOBS.get(job_id)
        if not job or job["status"] != "done" or not job["download_path"]:
            raise HTTPException(status_code=404, detail="Archivo de salida no disponible.")
        dl_path = Path(job["download_path"])
        dl_name = job["download_name"] or dl_path.name

    if not dl_path.is_file():
        raise HTTPException(status_code=404, detail="El archivo de salida ya no existe en disco.")
    return FileResponse(path=str(dl_path), filename=dl_name, media_type="application/octet-stream")
