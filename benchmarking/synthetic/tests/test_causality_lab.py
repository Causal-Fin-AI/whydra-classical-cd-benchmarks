"""Verify node ordering and endpoint conventions against native causality-lab fits."""
import numpy as np
import pytest

from adapters import run


@pytest.mark.parametrize("algorithm,kind,outer_mark", [
    ("PC", "cpdag", "tail"), ("RAI", "cpdag", "tail"), ("FCI", "pag", "circle"),
])
def test_native_collider_and_isolated_node(algorithm, kind, outer_mark, tmp_path):
    pytest.importorskip("causal_discovery_algs")
    # Orthogonal, centered columns give exact sample independences for X -> Z <- Y.
    data = np.random.default_rng(42).standard_normal((1000, 4))
    noise, _ = np.linalg.qr(data - data.mean(axis=0))
    data = noise.copy()
    data[:, 1] = noise[:, 0] + noise[:, 2] + .2 * noise[:, 1]
    path = tmp_path / "data.npy"
    np.save(path, data)
    nodes = ["West", "Common", "East", "Independent"]
    result = run({"library": "causality-lab", "algorithm": algorithm, "n_jobs": 1,
                  "parameters": {"alpha": .01}, "seed": 0, "data_path": path, "nodes": nodes})

    graph = result["graph"]
    assert graph["nodes"] == nodes
    assert graph["kind"] == kind
    assert graph["edges"] == [
        {"source": "West", "target": "Common", "source_endpoint": outer_mark, "target_endpoint": "arrow"},
        {"source": "Common", "target": "East", "source_endpoint": "arrow", "target_endpoint": outer_mark},
    ]


def test_pdag_conversion_preserves_bidirected_and_rejects_conflicting_marks():
    from types import SimpleNamespace
    from adapters.causality_lab import _pdag_matrix

    parents = {0: {1}, 1: {0}}
    neighbors = {0: set(), 1: set()}
    graph = SimpleNamespace(nodes_set={0, 1}, parents=parents.__getitem__, undirected_neighbors=neighbors.__getitem__)
    # Opposing arrows must reach the class validator as arrowheads at both ends.
    assert _pdag_matrix(graph, 2).tolist() == [[0, 2], [2, 0]]
    neighbors[0].add(1)
    with pytest.raises(ValueError, match="Asymmetric"):
        _pdag_matrix(graph, 2)
    neighbors[1].add(0)
    with pytest.raises(ValueError, match="Conflicting"):
        _pdag_matrix(graph, 2)


@pytest.mark.parametrize("algorithm,jobs,parameters", [
    ("PC", 2, {}), ("RAI", 1, {"max_cond_vars": 2}), ("RAI", 1, {"selection_bias": False}),
    ("FCI", 1, {"max_path_length": 4}),
])
def test_unsupported_causality_lab_options(algorithm, jobs, parameters):
    from adapters import UnsupportedConfiguration, validate_request

    with pytest.raises(UnsupportedConfiguration):
        validate_request({"library": "causality-lab", "algorithm": algorithm, "n_jobs": jobs,
                          "parameters": parameters})


def test_invalid_return_preserves_timing_and_native_evidence(tmp_path, monkeypatch):
    algs = pytest.importorskip("causal_discovery_algs")
    from worker import execute

    # Start with the native complete PDAG and leave one undirected endpoint dangling.
    def malformed_search(model):
        model.graph.undirected_neighbors(0).remove(1)

    monkeypatch.setattr(algs.LearnStructPC, "learn_structure", malformed_search)
    monkeypatch.chdir(tmp_path)
    np.save("data.npy", np.random.default_rng(42).standard_normal((100, 2)))
    result = execute({"library": "causality-lab", "algorithm": "PC", "n_jobs": 1, "parameters": {},
                      "seed": 0, "data_path": "data.npy", "capture_native_graph": True})
    assert result["status"] == "invalid_graph"
    assert result["stage"] == "graph_validation"
    assert "Asymmetric" in result["error"]
    assert result["fit_seconds"] > 0
    assert (tmp_path / "native-graph.json").is_file()
