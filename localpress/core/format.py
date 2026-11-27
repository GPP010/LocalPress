"""Definición e inspección del formato contenedor sin pérdida .lpress."""

from __future__ import annotations

import hashlib
import json
import os
import struct
import tarfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Tuple

MAGIC = b"LPRESS01"
FORMAT_VERSION = 1
CHUNK_SIZE = 1024 * 1024  # 1 MiB


class InvalidArchiveError(ValueError):
    """Error cuando el archivo no es un contenedor .lpress válido."""


class CorruptedArchiveError(ValueError):
    """Error cuando falla la verificación SHA-256 o el archivo está truncado."""


@dataclass
class LPressHeader:
    version: int
    name: str
    is_dir: bool
    original_size: int
    payload_size: int
    sha256: str
    engine: str
    preprocessors: List[str]
    created_at: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "LPressHeader":
        return cls(
            version=int(data["version"]),
            name=str(data["name"]),
            is_dir=bool(data["is_dir"]),
            original_size=int(data["original_size"]),
            payload_size=int(data["payload_size"]),
            sha256=str(data["sha256"]),
            engine=str(data["engine"]),
            preprocessors=[str(x) for x in data.get("preprocessors", [])],
            created_at=str(data.get("created_at", "")),
        )


def compute_sha256_file(path: Path) -> str:
    """Calcula el SHA-256 de un archivo por bloques para no saturar la RAM."""
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def make_header(
    *,
    name: str,
    is_dir: bool,
    original_size: int,
    payload_size: int,
    sha256: str,
    engine: str,
    preprocessors: List[str],
) -> LPressHeader:
    return LPressHeader(
        version=FORMAT_VERSION,
        name=name,
        is_dir=is_dir,
        original_size=original_size,
        payload_size=payload_size,
        sha256=sha256,
        engine=engine,
        preprocessors=list(preprocessors),
        created_at=datetime.now(timezone.utc).isoformat(),
    )


def write_lpress_from_file(output_path: Path, header: LPressHeader, payload_path: Path) -> None:
    """Escribe un archivo .lpress completo leyendo el payload en streaming desde disco."""
    header_bytes = json.dumps(header.to_dict(), ensure_ascii=False).encode("utf-8")
    with output_path.open("wb") as out_f:
        out_f.write(MAGIC)
        out_f.write(struct.pack(">I", len(header_bytes)))
        out_f.write(header_bytes)
        with payload_path.open("rb") as in_f:
            while True:
                chunk = in_f.read(CHUNK_SIZE)
                if not chunk:
                    break
                out_f.write(chunk)


def read_lpress_header(f: BinaryIO) -> Tuple[LPressHeader, int]:
    """Lee y valida la cabecera .lpress desde un flujo binario posicionado al inicio."""
    magic = f.read(len(MAGIC))
    if magic != MAGIC:
        raise InvalidArchiveError("El archivo no tiene la firma válida LPRESS01.")
    raw_len = f.read(4)
    if len(raw_len) < 4:
        raise InvalidArchiveError("Cabecera .lpress truncada.")
    (header_len,) = struct.unpack(">I", raw_len)
    if header_len <= 0 or header_len > 10 * 1024 * 1024:
        raise InvalidArchiveError(f"Longitud de cabecera inválida: {header_len}")
    raw_header = f.read(header_len)
    if len(raw_header) < header_len:
        raise InvalidArchiveError("Metadatos JSON .lpress truncados.")
    try:
        parsed = json.loads(raw_header.decode("utf-8"))
        header = LPressHeader.from_dict(parsed)
    except Exception as exc:
        raise InvalidArchiveError(f"Metadatos .lpress inválidos: {exc}") from exc

    if header.version != FORMAT_VERSION:
        raise InvalidArchiveError(f"Versión de formato no soportada: {header.version}")

    payload_offset = len(MAGIC) + 4 + header_len
    return header, payload_offset


def inspect_lpress(path: str | Path) -> Dict[str, Any]:
    """Inspecciona los metadatos de un archivo .lpress sin descomprimirlo."""
    p = Path(path).expanduser().resolve()
    total_file_size = p.stat().st_size
    with p.open("rb") as f:
        header, payload_offset = read_lpress_header(f)

    expected_end = payload_offset + header.payload_size
    is_complete = total_file_size >= expected_end
    ratio = (header.original_size / total_file_size) if total_file_size > 0 else 0.0
    saved_pct = (
        (1.0 - (total_file_size / header.original_size)) * 100.0
        if header.original_size > 0
        else 0.0
    )
    info = header.to_dict()
    info.update(
        {
            "archive_size": total_file_size,
            "payload_offset": payload_offset,
            "is_complete": is_complete,
            "ratio": round(ratio, 2),
            "saved_percent": round(saved_pct, 2),
        }
    )
    return info


def create_tar_archive(source_dir: Path, tar_path: Path) -> None:
    """Empaqueta una carpeta en TAR sólido ordenando archivos por extensión para maximizar compresión."""
    root_name = source_dir.name
    dirs: List[Tuple[Path, str]] = [(source_dir, root_name)]
    files: List[Tuple[str, str, int, Path, str]] = []

    for current_root, subdirs, filenames in os.walk(source_dir):
        subdirs.sort()
        cur_p = Path(current_root)
        rel_dir = cur_p.relative_to(source_dir)
        for d in subdirs:
            dp = cur_p / d
            if not dp.is_symlink():
                arc = str(Path(root_name) / rel_dir / d)
                dirs.append((dp, arc))
        for fname in filenames:
            fp = cur_p / fname
            arc = str(Path(root_name) / rel_dir / fname)
            try:
                size = 0 if fp.is_symlink() else fp.stat().st_size
            except OSError:
                size = 0
            files.append((fp.suffix.lower(), fp.name.lower(), size, fp, arc))

    # Agrupar por extensión + tamaño agrupa contenido similar dentro de la ventana LZMA2/Zstd
    files.sort(key=lambda item: (item[0], item[2], item[1], item[4]))

    with tarfile.open(tar_path, "w") as tar:
        for dp, arc in dirs:
            tar.add(dp, arcname=arc, recursive=False)
        for _, _, _, fp, arc in files:
            tar.add(fp, arcname=arc, recursive=False)


def create_tar_from_paths(paths: List[Path], tar_path: Path, root_name: str = "localpress_bundle") -> int:
    """Empaqueta múltiples archivos/carpetas en un TAR sólido ordenado por extensión. Devuelve tamaño total."""
    entries: List[Tuple[str, int, Path, str]] = []
    dir_entries: List[Tuple[Path, str]] = []
    total_size = 0

    for src in paths:
        p = src.expanduser().resolve()
        if p.is_dir():
            for current_root, subdirs, filenames in os.walk(p):
                subdirs.sort()
                cur_p = Path(current_root)
                rel = cur_p.relative_to(p.parent)
                dir_entries.append((cur_p, str(Path(root_name) / rel)))
                for fname in filenames:
                    fp = cur_p / fname
                    size = 0 if fp.is_symlink() else fp.stat().st_size
                    total_size += size
                    entries.append((fp.suffix.lower(), size, fp, str(Path(root_name) / rel / fname)))
        elif p.is_file():
            size = p.stat().st_size
            total_size += size
            entries.append((p.suffix.lower(), size, p, str(Path(root_name) / p.name)))

    entries.sort(key=lambda item: (item[0], item[1], item[3]))
    with tarfile.open(tar_path, "w") as tar:
        for dp, arc in dir_entries:
            tar.add(dp, arcname=arc, recursive=False)
        for _, _, fp, arc in entries:
            tar.add(fp, arcname=arc, recursive=False)
    return total_size


def safe_extract_tar(tar_path: Path, dest_dir: Path) -> Path:
    """Extrae un TAR validando contra path traversal y enlaces maliciosos."""
    dest_resolved = dest_dir.resolve()
    dest_resolved.mkdir(parents=True, exist_ok=True)

    with tarfile.open(tar_path, "r") as tar:
        members = tar.getmembers()
        for member in members:
            member_path = (dest_resolved / member.name).resolve()
            if not (member_path == dest_resolved or str(member_path).startswith(str(dest_resolved) + os.sep)):
                raise InvalidArchiveError(f"Ruta insegura dentro del archivo TAR: {member.name}")
            if member.issym() or member.islnk():
                link_target = (member_path.parent / member.linkname).resolve()
                if not (link_target == dest_resolved or str(link_target).startswith(str(dest_resolved) + os.sep)):
                    raise InvalidArchiveError(f"Enlace simbólico fuera del destino: {member.name}")
        if hasattr(tarfile, "data_filter"):
            tar.extractall(path=dest_resolved, members=members, filter="data")
        else:
            tar.extractall(path=dest_resolved, members=members)

        # Determina la carpeta raíz extraída si existe una única carpeta superior
        top_names = {Path(m.name).parts[0] for m in members if m.name and not m.name.startswith(".")}
        if len(top_names) == 1:
            candidate = dest_resolved / next(iter(top_names))
            if candidate.exists():
                return candidate
    return dest_resolved
