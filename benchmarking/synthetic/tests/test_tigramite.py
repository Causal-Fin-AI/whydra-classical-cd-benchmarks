import math

import numpy as np
import pytest


def test_tigramite_fisherz_uses_conditioning_dimension():
    pytest.importorskip("tigramite")
    from adapters.tigramite import FisherZ

    test = FisherZ()
    assert test.get_analytic_significance(0.35, 40, 4, None) == pytest.approx(
        math.erfc(math.sqrt(40 - 2 - 3) * math.atanh(0.35) / math.sqrt(2)))
    assert test.get_analytic_significance(-1, 40, 4, None) == 0
    with pytest.raises(ValueError):
        test.get_analytic_significance(0.2, 5, 4, None)


def test_tigramite_pc_recovers_iid_collider(tmp_path):
    pytest.importorskip("tigramite")
    from adapters import run

    rng = np.random.default_rng(42)
    a, b, noise = rng.normal(size=(3, 500))
    path = tmp_path / "input.npy"
    np.save(path, np.column_stack([a, b, a + b + 0.3 * noise]))
    result = run({"library": "tigramite", "algorithm": "PC", "n_jobs": 1, "seed": 0,
                  "nodes": ["A", "B", "C"], "data_path": str(path),
                  "parameters": {"ci_test": "fisherz", "alpha": 0.01}})
    assert result["graph"]["kind"] == "cpdag"
    assert result["graph"]["edges"] == [
        {"source": source, "target": "C", "source_endpoint": "tail", "target_endpoint": "arrow"}
        for source in ["A", "B"]]
    assert result["fit_seconds"] > 0


def test_tigramite_keeps_undirected_edges_and_rejects_conflicts():
    pytest.importorskip("tigramite")
    from adapters.tigramite import _cpdag

    graph = np.array([["", "o-o"], ["o-o", ""]])[:, :, None]
    assert _cpdag(graph, ["A", "B"])["edges"] == [
        {"source": "A", "target": "B", "source_endpoint": "tail", "target_endpoint": "tail"}]
    graph[0, 1, 0] = graph[1, 0, 0] = "x-x"
    with pytest.raises(ValueError, match="conflicting"):
        _cpdag(graph, ["A", "B"])


def test_tigramite_worker_preserves_conflicted_fit(monkeypatch, tmp_path):
    pytest.importorskip("tigramite")
    from adapters.tigramite import PCMCI
    from worker import execute

    marks = np.array([["", "x-x"], ["x-x", ""]])[:, :, None]
    monkeypatch.setattr(PCMCI, "run_pcalg_non_timeseries_data", lambda self, **kwargs: {"graph": marks})
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "input.npy"
    np.save(path, np.random.default_rng(42).normal(size=(30, 2)))
    result = execute({"library": "tigramite", "algorithm": "PC", "n_jobs": 1, "seed": 0,
                      "data_path": str(path), "parameters": {}, "capture_native_graph": True})
    assert result["status"] == "invalid_graph"
    assert result["fit_seconds"] > 0
    assert "conflicting" in result["error"]
    assert "graph_hash" not in result
    assert np.array_equal(np.load(tmp_path / "native-graph.npz")["matrix"], marks)
