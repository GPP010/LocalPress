"""Round-trip tests for reversible byte preprocessors."""

from __future__ import annotations

import os

import pytest

from localpress.core.preprocessors import apply_pipeline, invert_pipeline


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
