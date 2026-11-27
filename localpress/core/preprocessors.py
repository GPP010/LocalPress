"""Reversible byte-level preprocessors to boost lossless compression ratios."""

from __future__ import annotations

from typing import Iterable, List, Tuple

try:
    import numpy as np

    _HAS_NUMPY = True
except ImportError:
    np = None  # type: ignore[assignment]
    _HAS_NUMPY = False


def _parse_spec(spec: str) -> Tuple[str, int]:
    """Split a preprocessor specification like 'delta:4' into (name, stride)."""
    if ":" not in spec:
        raise ValueError(f"Invalid preprocessor specification: {spec!r}")
    name, raw_stride = spec.split(":", 1)
    stride = int(raw_stride)
    if stride < 1 or stride > 64:
        raise ValueError(f"Stride out of range [1, 64]: {stride}")
    return name, stride


def delta_encode(data: bytes, stride: int = 1) -> bytes:
    """Reversible modulo-256 differential encoding with step `stride`."""
    n = len(data)
    if n <= stride:
        return data

    if _HAS_NUMPY:
        arr = np.frombuffer(data, dtype=np.uint8)
        out = arr.copy()
        out[stride:] = arr[stride:] - arr[:-stride]
        return out.tobytes()

    out_ba = bytearray(data)
    for i in range(n - 1, stride - 1, -1):
        out_ba[i] = (out_ba[i] - out_ba[i - stride]) & 0xFF
    return bytes(out_ba)


def delta_decode(data: bytes, stride: int = 1) -> bytes:
    """Exact inverse of `delta_encode`."""
    n = len(data)
    if n <= stride:
        return data

    if _HAS_NUMPY:
        arr = np.frombuffer(data, dtype=np.uint8).copy()
        if stride == 1:
            return np.cumsum(arr, dtype=np.uint8).tobytes()
        for lane in range(stride):
            arr[lane::stride] = np.cumsum(arr[lane::stride], dtype=np.uint8)
        return arr.tobytes()

    out_ba = bytearray(data)
    for i in range(stride, n):
        out_ba[i] = (out_ba[i] + out_ba[i - stride]) & 0xFF
    return bytes(out_ba)


def transpose_encode(data: bytes, stride: int = 4) -> bytes:
    """Group bytes at the same lane offset within each `stride`-byte block."""
    if stride <= 1:
        return data
    n = len(data)
    q, _ = divmod(n, stride)
    if q <= 1:
        return data

    body_len = q * stride
    if _HAS_NUMPY:
        arr = np.frombuffer(data[:body_len], dtype=np.uint8).reshape(q, stride)
        transposed = np.ascontiguousarray(arr.T).tobytes()
        return transposed + data[body_len:]

    out_ba = bytearray(n)
    idx = 0
    for col in range(stride):
        for row in range(q):
            out_ba[idx] = data[row * stride + col]
            idx += 1
    if body_len < n:
        out_ba[body_len:] = data[body_len:]
    return bytes(out_ba)


def transpose_decode(data: bytes, stride: int = 4) -> bytes:
    """Exact inverse of `transpose_encode`."""
    if stride <= 1:
        return data
    n = len(data)
    q, _ = divmod(n, stride)
    if q <= 1:
        return data

    body_len = q * stride
    if _HAS_NUMPY:
        arr = np.frombuffer(data[:body_len], dtype=np.uint8).reshape(stride, q)
        restored = np.ascontiguousarray(arr.T).tobytes()
        return restored + data[body_len:]

    out_ba = bytearray(n)
    idx = 0
    for col in range(stride):
        for row in range(q):
            out_ba[row * stride + col] = data[idx]
            idx += 1
    if body_len < n:
        out_ba[body_len:] = data[body_len:]
    return bytes(out_ba)


def apply_pipeline(data: bytes, pipeline: Iterable[str]) -> bytes:
    """Apply a sequence of preprocessors in forward order."""
    buf = data
    for spec in pipeline:
        name, stride = _parse_spec(spec)
        if name == "delta":
            buf = delta_encode(buf, stride)
        elif name == "transpose":
            buf = transpose_encode(buf, stride)
        else:
            raise ValueError(f"Unknown preprocessor: {name!r}")
    return buf


def invert_pipeline(data: bytes, pipeline: Iterable[str]) -> bytes:
    """Revert a sequence of preprocessors in exact reverse order."""
    buf = data
    steps: List[str] = list(pipeline)
    for spec in reversed(steps):
        name, stride = _parse_spec(spec)
        if name == "delta":
            buf = delta_decode(buf, stride)
        elif name == "transpose":
            buf = transpose_decode(buf, stride)
        else:
            raise ValueError(f"Unknown preprocessor: {name!r}")
    return buf
