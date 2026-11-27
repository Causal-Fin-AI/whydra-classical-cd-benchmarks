"""Check graph conventions and reject settings that native APIs would ignore."""

import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from adapters import UnsupportedConfiguration, capability, validate_request
from adapters.conversion import from_binary, from_endpoints, from_pdag, from_pywhy


def test_r_fit_duration_survives_a_backward_system_clock_jump(tmp_path):
    rscript = shutil.which("Rscript")
    if rscript is None:
        pytest.skip("Rscript is unavailable")
    worker = Path(__file__).resolve().parents[1] / "adapters" / "r_worker.R"
    data = np.random.default_rng(17).normal(size=(50, 3))
    np.savetxt(tmp_path / "data.csv", data, delimiter=",", header="A,B,C", comments="")
    request = {"library": "bnlearn-r", "algorithm": "PC", "n_jobs": 1, "seed": 17,
               "data_path": "data.csv", "capture_native_graph": True}
    (tmp_path / "request.json").write_text(json.dumps(request))
    # Override only the worker's Unix timestamps. The real fit and monotonic clock still run.
    script = '''
        if (!requireNamespace("bnlearn", quietly = TRUE)) quit(status = 77L)
        Sys.time <- local({ stamp <- 2000; function() { stamp <<- stamp - 1000; stamp } })
    ''' + f"source({json.dumps(str(worker))})"
    run = subprocess.run([rscript, "--vanilla", "-e", script, "request.json", "fit.json"],
                         cwd=tmp_path, capture_output=True, text=True, timeout=60)
    if run.returncode == 77:
        pytest.skip("The R bnlearn package is unavailable")
    assert run.returncode == 0, run.stderr
    fit = json.loads((tmp_path / "fit.json").read_text())
    assert fit["status"] == "ok", fit
    assert (fit["fit_started_at_unix"], fit["fit_ended_at_unix"]) == (1000, 0)
    assert fit["fit_seconds"] > 0
    native = json.loads((tmp_path / "native-fit.json").read_text())
    assert native["fit_seconds"] == fit["fit_seconds"]
    assert native["fit_clock"] == fit["details"]["fit_clock"]
    assert "CLOCK_MONOTONIC" in native["fit_clock"]


def test_endpoint_conventions_agree_on_directed_and_uncertain_edges():
    # A -> B o-> C. Row-endpoint and column-endpoint encodings must preserve both marks.
    row = np.array([[0, -1, 0], [1, 0, 2], [0, 1, 0]])
    expected = {"nodes": ["A", "B", "C"], "kind": "pag", "edges": [
        {"source": "A", "target": "B", "source_endpoint": "tail", "target_endpoint": "arrow"},
        {"source": "B", "target": "C", "source_endpoint": "circle", "target_endpoint": "arrow"},
    ]}
    assert from_endpoints(row, expected["nodes"], "pag", {-1: "tail", 1: "arrow", 2: "circle"}) == expected
    column = np.where(row.T == -1, 3, np.where(row.T == 1, 2, np.where(row.T == 2, 1, 0)))
    assert from_endpoints(column, expected["nodes"], "pag", {1: "circle", 2: "arrow", 3: "tail"}, "column") == expected


def test_whydra_and_causal_learn_native_edges_have_opposite_matrix_conventions():
    pytest.importorskip("whydra")
    pytest.importorskip("causallearn")
    from whydra.algorithms.graph_core import GeneralGraph, Node, Edge, Endpoint
    from causallearn.graph.GeneralGraph import GeneralGraph as CLGraph
    from causallearn.graph.GraphNode import GraphNode
    from causallearn.graph.Edge import Edge as CLEdge
    from causallearn.graph.Endpoint import Endpoint as CLEndpoint

    a, b = Node("A"), Node("B")
    local = GeneralGraph([a, b])
    local.add_edge(Edge(a, b, Endpoint.CIRCLE, Endpoint.ARROW))
    x, y = GraphNode("A"), GraphNode("B")
    external = CLGraph([x, y])
    external.add_edge(CLEdge(x, y, CLEndpoint.CIRCLE, CLEndpoint.ARROW))
    marks = {-1: "tail", 1: "arrow", 2: "circle"}
    assert from_endpoints(local.graph, ["A", "B"], "pag", marks, "column") == from_endpoints(external.graph, ["A", "B"], "pag", marks)


@pytest.mark.parametrize("algorithm", ["PC", "RAI", "FCI", "CFCI", "RFCI", "GFCI", "FCI+"])
@pytest.mark.parametrize("jobs", [1, 2])
def test_whydra_release_adapter_runs_all_algorithms(algorithm, jobs):
    whydra = pytest.importorskip("whydra")
    from adapters.whydra import execute
    from graphs import canonical_graph

    noise = np.random.default_rng(17).normal(size=(200, 4))
    data = noise.copy()
    data[:, 1] += data[:, 0]
    data[:, 2] += data[:, 1]
    request = {"library": "whydra", "algorithm": algorithm, "n_jobs": jobs}
    result = execute(request, data, ["A", "B", "C", "D"], validate_request(request))
    assert result["graph"]["nodes"] == ["A", "B", "C", "D"]
    assert result["graph"]["kind"] == ("cpdag" if algorithm in {"PC", "RAI"} else "pag")
    assert result["fit_seconds"] > 0
    assert result["details"]["version"] == whydra.__version__
    assert result["details"]["resolved_options"]["n_jobs"] == jobs
    assert canonical_graph(result["graph"])["edges"]


def test_binary_symmetric_entries_are_undirected_not_bidirected():
    graph = from_binary(np.array([[0., 1., 0.], [0., 0., 1.], [0., 1., 0.]]), ["A", "B", "C"])
    assert graph["edges"][0]["target_endpoint"] == "arrow"
    assert graph["edges"][1]["source_endpoint"] == graph["edges"][1]["target_endpoint"] == "tail"


def test_pdag_conversion_uses_labels_and_preserves_unresolved_edge():
    import networkx as nx

    graph = nx.DiGraph()
    graph.add_nodes_from(["C", "B", "A"])
    graph.add_edges_from([("A", "B"), ("B", "C"), ("C", "B")])
    result = from_pdag(graph, ["A", "B", "C"])
    assert result["edges"][0]["source"] == "A"
    assert result["edges"][0]["source_endpoint"] == "tail"
    assert result["edges"][0]["target_endpoint"] == "arrow"
    assert result["edges"][1]["target_endpoint"] == "tail"


def test_pywhy_circle_is_at_destination_of_circle_edge():
    native = SimpleNamespace(nodes=["A", "B", "C"], directed_edges=[("A", "B")],
                             circle_edges=[("B", "A"), ("B", "C"), ("C", "B")],
                             bidirected_edges=[], undirected_edges=[])
    result = from_pywhy(native, ["A", "B", "C"], "pag")
    assert (result["edges"][0]["source_endpoint"], result["edges"][0]["target_endpoint"]) == ("circle", "arrow")
    assert (result["edges"][1]["source_endpoint"], result["edges"][1]["target_endpoint"]) == ("circle", "circle")


@pytest.mark.parametrize("matrix", [[[0, 1], [0, 0]], [[0, 4], [1, 0]], [[1, -1], [1, 0]]])
def test_endpoint_converter_rejects_corrupt_or_unknown_marks(matrix):
    with pytest.raises(ValueError):
        from_endpoints(matrix, ["A", "B"], "pag", {-1: "tail", 1: "arrow", 2: "circle"})


@pytest.mark.parametrize("library,algorithm,parameters,jobs", [
    ("causal-learn", "PC", {}, 2),
    ("pcalg", "FCI+", {}, 2),
    ("bnlearn-python", "PC", {"ci_test": "fisherz"}, 1),
    ("bnlearn-python", "PC", {"ci_test": "pearsonr", "max_cond_vars": None}, 1),
    ("gcastle", "PC", {"max_cond_vars": 5}, 1),
    ("whydra", "RAI", {"ci_test": "pearsonr"}, 1),
    ("andrey", "PC", {"penalty_discount": 1}, 1),
    ("whydra", "PC", {"misspelled_alpha": .01}, 1),
    ("pcalg", "FCI+", {"max_cond_vars": 5}, 1),
    ("pcalg", "RFCI", {"selection_bias": False}, 1),
])
def test_unsupported_settings_cannot_silently_enter_comparison(library, algorithm, parameters, jobs):
    with pytest.raises(UnsupportedConfiguration):
        validate_request({"library": library, "algorithm": algorithm, "n_jobs": jobs, "parameters": parameters})


def test_sequential_wrapper_and_fciplus_are_not_repeated_across_worker_grid():
    assert not capability("bnlearn-python", "PC")["supports_parallel"]
    assert not capability("pcalg", "FCI+")["supports_parallel"]
    assert capability("pcalg", "FCI")["supports_parallel"]
    parameters = validate_request({"library": "bnlearn-python", "algorithm": "PC", "n_jobs": 1,
                                   "parameters": {"ci_test": "pearsonr", "max_cond_vars": 5,
                                                  "profile": "pearsonr-depth5"}})
    assert parameters["max_cond_vars"] == 5


def test_fisher_z_depth_five_and_jvm_parallel_profiles():
    params = {"ci_test": "fisherz", "max_cond_vars": 5, "profile": "fisherz-depth5"}
    for library in ("whydra", "bnlearn-python", "pgmpy"):
        assert validate_request({"library": library, "algorithm": "PC", "n_jobs": 1, "parameters": params})["max_cond_vars"] == 5
    for algorithm in ("PC", "FCI", "RFCI", "GFCI"):
        assert capability("tetrad", algorithm)["supports_parallel"]


def test_native_dodiscover_fisherz_is_invariant_to_column_order():
    pytest.importorskip("dodiscover")
    from adapters.validation import dodiscover_ci_probe

    result = dodiscover_ci_probe()
    if not result["passed"]:
        pytest.xfail("Pinned dodiscover Fisher-Z selects the wrong pair after column reordering; diagnostic results are scientifically invalid")
    assert result["p_original"] == pytest.approx(result["p_reordered"], rel=1e-10, abs=1e-12)


def test_dodiscover_fit_does_not_run_a_validation_warmup(monkeypatch):
    pytest.importorskip("dodiscover")
    from adapters import validation
    from adapters.python_libraries import _dodiscover

    def unexpected_probe():
        pytest.fail("Correctness probes must run separately from timed workers")

    monkeypatch.setattr(validation, "dodiscover_ci_probe", unexpected_probe)
    data = np.random.default_rng(123).normal(size=(100, 3))
    result = _dodiscover({"algorithm": "PC", "n_jobs": 1}, data, ["A", "B", "C"],
                        {"alpha": .05, "max_cond_vars": None})
    assert result["details"]["scientific_valid"] is False
    issue = result["details"]["validation_issues"][0]
    assert issue["verified_source_revision"] == "6e64456198a5b66e515f250a8f4b143ebc31c9a6"
    assert issue["revalidate_after_source_update"] is True


def test_tetrad_heap_tracks_small_and_large_fit_budgets():
    from adapters.tetrad import heap_limit_mib
    for capacity_gib in (6, 64, 640):
        fit_bytes = capacity_gib * 2**30 * 4 // 5
        assert heap_limit_mib(fit_bytes) == fit_bytes * 3 // (5 * 2**20)
    assert heap_limit_mib(512 * 2**30) > 32 * 1024
    with pytest.raises(ValueError, match="256 MiB"):
        heap_limit_mib(128 * 2**20)
