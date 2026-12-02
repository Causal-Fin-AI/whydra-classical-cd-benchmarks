"""Exercise the archived ParallelPC package on a known Gaussian collider."""

import json
from pathlib import Path
import shutil
import subprocess

import numpy as np
import pytest


@pytest.fixture(scope="module")
def rscript():
    binary = shutil.which("Rscript")
    if binary is None:
        pytest.skip("Rscript is unavailable")
    installed = subprocess.run([binary, "--vanilla", "-e", 'quit(status=as.integer(!requireNamespace("ParallelPC", quietly=TRUE)))'])
    if installed.returncode:
        pytest.skip("ParallelPC is unavailable")
    return binary


@pytest.mark.parametrize("algorithm", ["PC", "FCI", "RFCI"])
@pytest.mark.parametrize("jobs", [1, 2])
def test_parallelpc_gaussian_collider(tmp_path, rscript, algorithm, jobs):
    # 16 columns produce 120 initial edge tests, above ParallelPC's parallel threshold.
    raw = np.random.default_rng(42).normal(size=(500, 16))
    data, _ = np.linalg.qr(raw - raw.mean(axis=0))
    data[:, 2] += data[:, 0] + data[:, 1]
    nodes = ["Z", "A", "M", *(f"noise{i}" for i in range(13))]
    csv_path = tmp_path / "data.csv"
    np.savetxt(csv_path, data, delimiter=",", header=",".join(nodes), comments="")
    request = {"library": "parallelpc", "algorithm": algorithm, "n_jobs": jobs, "seed": 42,
               "parameters": {"alpha": 0.01, "ci_test": "fisherz", "max_cond_vars": 2},
               "nodes": nodes, "data_path": str(csv_path)}
    (tmp_path / "request.json").write_text(json.dumps(request))
    worker = Path(__file__).resolve().parents[1] / "adapters" / "r_worker.R"
    subprocess.run([rscript, "--vanilla", worker, "request.json", "result.json"], cwd=tmp_path, check=True, timeout=90)
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["status"] == "ok", result
    method = algorithm.lower() + ("_stable" if jobs == 1 else "_parallel")
    assert result["details"]["native_function"] == f"ParallelPC::{method}"
    assert result["details"]["packages"]["ParallelPC"] == "1.2"
    graph = result["graph"]
    assert graph["nodes"] == nodes
    assert graph["kind"] == ("cpdag" if algorithm == "PC" else "pag")
    mark = "tail" if algorithm == "PC" else "circle"
    assert {(e["source"], e["source_endpoint"], e["target_endpoint"], e["target"]) for e in graph["edges"]} == {
        ("Z", mark, "arrow", "M"), ("A", mark, "arrow", "M")}
