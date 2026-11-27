"""Tests for CLI commands and FastAPI Web UI endpoints."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from localpress.cli import main as cli_main
from localpress.core.analyzer import analyze_path
from localpress.core.engines import (
    benchmark_file,
    compress_bundle_lossless,
    decompress_lossless,
)
from localpress.web.server import app


def test_cli_and_web_api(tmp_path):
    sample = tmp_path / "logs.csv"
    sample.write_text("id,event,status\n" + "42,login,ok\n" * 1500, encoding="utf-8")

    rep = analyze_path(sample)
    assert rep.entropy < 4.5
    bench = benchmark_file(sample)
    assert len(bench.candidates) >= 3

    arc = tmp_path / "cli.lpress"
    assert cli_main(["compress", str(sample), "-o", str(arc)]) == 0
    assert cli_main(["inspect", str(arc)]) == 0
    restored = tmp_path / "cli_restored.csv"
    assert cli_main(["decompress", str(arc), "-o", str(restored)]) == 0
    assert restored.read_bytes() == sample.read_bytes()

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

    f1 = tmp_path / "one.txt"
    f2 = tmp_path / "two.txt"
    f1.write_text("shared block 12345\n" * 400, encoding="utf-8")
    f2.write_text("shared block 12345\n" * 400, encoding="utf-8")

    bundle_arc = tmp_path / "bundle.lpress"
    b_res = compress_bundle_lossless([f1, f2], output_path=bundle_arc, bundle_name="my_bundle")
    assert b_res.compressed_size < (f1.stat().st_size + f2.stat().st_size) * 0.08
    b_dec = decompress_lossless(bundle_arc, output_dir=tmp_path / "bundle_out")
    assert b_dec.verified is True
    assert (Path(b_dec.output_path) / "one.txt").read_bytes() == f1.read_bytes()
    assert (Path(b_dec.output_path) / "two.txt").read_bytes() == f2.read_bytes()

    cli_bundle = tmp_path / "cli_bundle.lpress"
    assert cli_main(["compress", str(f1), str(f2), "--bundle", "-o", str(cli_bundle)]) == 0
    assert cli_bundle.is_file()

    u1 = client.post("/api/analyze/upload", headers={"X-Filename": "one.txt"}, content=f1.read_bytes()).json()["token"]
    u2 = client.post("/api/analyze/upload", headers={"X-Filename": "two.txt"}, content=f2.read_bytes()).json()["token"]
    b_job = client.post(
        "/api/compress",
        json={"source_type": "bundle", "tokens": [u1, u2], "bundle_name": "web_bundle"},
    ).json()["job_id"]
    for _ in range(60):
        st = client.get(f"/api/jobs/{b_job}").json()
        if st["status"] in {"done", "error"}:
            break
        time.sleep(0.1)
    assert st["status"] == "done"
    assert client.get(f"/api/jobs/{b_job}/download").content.startswith(b"LPRESS01")
