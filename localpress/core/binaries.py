"""Discovery of native compression and multimedia binaries on the system."""

from __future__ import annotations

import os
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Dict, Optional

EXTRA_SEARCH_PATHS = (
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "/usr/bin",
    "/bin",
)


@lru_cache(maxsize=None)
def find_binary(name: str) -> Optional[str]:
    """Search for an executable in PATH and common macOS/Homebrew directories."""
    found = shutil.which(name)
    if found:
        return found
    for directory in EXTRA_SEARCH_PATHS:
        candidate = Path(directory) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def get_capabilities() -> Dict[str, bool]:
    """Return a map of available compression tools and codecs on this machine."""
    caps = {
        "xz": find_binary("xz") is not None,
        "zstd": find_binary("zstd") is not None,
        "brotli": find_binary("brotli") is not None,
        "lz4": find_binary("lz4") is not None,
        "bzip2": find_binary("bzip2") is not None,
        "ffmpeg": find_binary("ffmpeg") is not None,
        "ffprobe": find_binary("ffprobe") is not None,
        "cwebp": find_binary("cwebp") is not None,
        "jpegtran": find_binary("jpegtran") is not None,
        "gs": find_binary("gs") is not None,
    }
    try:
        from PIL import features as pil_features

        caps["pillow"] = True
        caps["avif"] = bool(pil_features.check("avif"))
    except ImportError:
        caps["pillow"] = False
        caps["avif"] = False

    try:
        import numpy  # noqa: F401

        caps["numpy"] = True
    except ImportError:
        caps["numpy"] = False

    return caps
