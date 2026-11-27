"""Regression tests for bounded scoring and the full generating DAG boundary."""

import json
from pathlib import Path
import subprocess

import numpy as np
import pytest

pytest.importorskip("whydra_metrics")

import quality_metrics
from pag_certificate import certify_pag, graph_digest


def graph(nodes, edges=(), kind="cpdag"):
    return {"nodes": nodes, "kind": kind, "edges": [
        {"source": u, "target": v, "source_endpoint": a, "target_endpoint": b}
        for u, v, a, b in edges
    ]}


def write_case(path, oracle, full_nodes=None, dag_edges=(("A", "B"),)):
    nodes = full_nodes or oracle["nodes"]
    positions = {node: i for i, node in enumerate(nodes)}
    matrix = np.zeros((len(nodes), len(nodes)), dtype=int)
    for u, v in dag_edges:
        matrix[positions[u], positions[v]] = 1
    np.save(path / "adjacency.npy", matrix)
    (path / "recipe.json").write_text(json.dumps({
        "nodes": oracle["nodes"], "complete_nodes": nodes,
        "hidden_nodes": sorted(set(nodes) - set(oracle["nodes"])),
        "adjacency_convention": "A[i,j]=1 means i causes j",
    }))
    (path / f"truth_{oracle['kind']}.json").write_text(json.dumps(oracle))


def test_exact_cpdag_sid_interval_and_undefined_direction_scores(tmp_path):
    oracle = graph(["A", "B"], [("A", "B", "tail", "tail")])
    write_case(tmp_path, oracle)
    result = quality_metrics.score_case(tmp_path, oracle)
    assert result["validation"]["prediction"]["status"] == "ok"
    assert result["validation"]["reference"]["status"] == "ok"
    assert result["metrics"]["sid"]["value"] == {"lower": 0, "upper": 2}
    assert result["metrics"]["sid_whydra"]["value"] == 0
    assert result["metrics"]["ancestor_aid"]["value"] == 0
    assert result["metrics"]["directed_f1"]["status"] == "undefined"
    assert result["metrics"]["directed_f1"]["value"] is None
    assert result["metrics"]["pag_gac_errors"]["status"] == "not_applicable"


def test_one_expensive_metric_timeout_keeps_other_scores(tmp_path, monkeypatch):
    oracle = graph(["A", "B"], [("A", "B", "tail", "tail")])
    write_case(tmp_path, oracle)
    run = subprocess.run

    def timeout_sid(command, **kwargs):
        request = json.loads(Path(command[command.index("--worker") + 1]).read_text())
        if request["operation"] == "sid":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        return run(command, **kwargs)

    monkeypatch.setattr(quality_metrics.subprocess, "run", timeout_sid)
    result = quality_metrics.score_case(tmp_path, oracle, metric_timeout_seconds=3)
    assert result["metrics"]["sid"]["status"] == "timeout"
    assert result["metrics"]["sid_whydra"]["value"] == 0
    assert result["metrics"]["skeleton_f1"]["value"] == 1
    assert result["metrics"]["ancestry_errors"]["value"] == 0
    assert result["metrics"]["ancestor_aid"]["value"] == 0


def test_sid_enumeration_limit_is_missing_and_preserves_cheap_scores(tmp_path):
    oracle = graph(["A", "B"], [("A", "B", "tail", "tail")])
    write_case(tmp_path, oracle)
    result = quality_metrics.score_case(tmp_path, oracle, max_orientations=1)
    assert result["metrics"]["sid"]["status"] == "budget_exceeded"
    assert result["metrics"]["sid"]["value"] is None
    assert result["metrics"]["skeleton_f1"]["value"] == 1
    assert result["validation"]["prediction"]["status"] == "ok"


def test_pag_full_dag_retains_hidden_mediator(tmp_path):
    oracle = graph(["A", "B"], [("A", "B", "circle", "circle")], kind="pag")
    write_case(tmp_path, oracle, full_nodes=["A", "L", "B"], dag_edges=[("A", "L"), ("L", "B")])
    prediction = graph(["B", "A"], kind="pag")
    result = quality_metrics.score_case(tmp_path, prediction)
    assert result["provenance"]["hidden_nodes"] == ["L"]
    assert result["validation"]["reference"]["status"] == "ok"
    assert result["metrics"]["ancestry_errors"]["value"] == 1
    assert result["metrics"]["pag_gac_errors"]["value"] == 1
    assert result["metrics"]["sid_whydra"]["value"] == 1
    assert result["provenance"]["sid_oracle"]["kind"] == "PAG"


def test_class_invalid_cpdag_keeps_descriptive_scores(tmp_path):
    oracle = graph(["A", "B"], [("A", "B", "tail", "tail")])
    write_case(tmp_path, oracle)
    overoriented = graph(["A", "B"], [("A", "B", "tail", "arrow")])
    result = quality_metrics.score_case(tmp_path, overoriented)
    assert result["validation"]["prediction"]["status"] == "invalid_graph"
    assert result["metrics"]["endpoint_shd"]["value"] == 1
    assert result["metrics"]["skeleton_f1"]["value"] == 1
    assert result["metrics"]["sid"]["status"] == "invalid_graph"


def test_structural_mode_defers_audit_and_causal_metrics(tmp_path, monkeypatch):
    oracle = graph(["A", "B"], [("A", "B", "tail", "tail")])
    write_case(tmp_path, oracle)
    monkeypatch.setattr(quality_metrics, "_bounded", lambda *args: pytest.fail("A deferred metric started"))
    result = quality_metrics.score_case(tmp_path, oracle, structural_only=True)
    assert result["metrics"]["skeleton_f1"]["value"] == 1
    assert result["validation"]["prediction"]["status"] == "deferred"
    assert result["metrics"]["sid"]["status"] == "deferred"
    assert result["metrics"]["sid_whydra"]["status"] == "deferred"


@pytest.mark.parametrize("kind, expected", [("dag", 0), ("cpdag", 0), ("pag", 2)])
def test_sid_whydra_uses_one_task_oracle_across_prediction_formats(tmp_path, kind, expected):
    # In a fully observed collider the CPDAG identifies both causal effects,
    # whereas its PAG abstains. Using each prediction's structural oracle
    # would incorrectly give the PAG zero instead of two missing answers.
    nodes = ["A", "B", "C"]
    edges = [("A", "C"), ("B", "C")]
    cpdag = graph(nodes, [(u, v, "tail", "arrow") for u, v in edges])
    write_case(tmp_path, cpdag, dag_edges=edges)
    prediction = graph(nodes, [(u, v, "circle" if kind == "pag" else "tail", "arrow")
                               for u, v in edges], kind=kind)
    (tmp_path / f"truth_{kind}.json").write_text(json.dumps(prediction))
    result = quality_metrics.score_case(tmp_path, prediction)
    assert result["validation"]["sid_reference"]["status"] == "ok"
    assert result["metrics"]["sid_whydra"]["value"] == expected
    assert result["provenance"]["sid_oracle"]["kind"] == "CPDAG"
    assert result["provenance"]["sid_oracle"]["file"] == "truth_cpdag.json"
    assert result["provenance"]["sid_oracle"]["sha256"] == quality_metrics._hash(tmp_path / "truth_cpdag.json")
    if kind == "pag":
        assert result["metrics"]["sid"]["status"] == "not_applicable"
        assert result["metrics"]["pag_gac_errors"]["value"] == 0


def test_missing_sid_task_oracle_keeps_other_pag_scores(tmp_path):
    oracle = graph(["A", "B"], [("A", "B", "circle", "circle")], kind="pag")
    write_case(tmp_path, oracle)
    result = quality_metrics.score_case(tmp_path, oracle)
    assert result["validation"]["reference"]["status"] == "ok"
    assert result["validation"]["sid_reference"]["status"] == "missing_input"
    assert result["metrics"]["sid_whydra"]["status"] == "missing_input"
    assert "truth_cpdag.json" in result["metrics"]["sid_whydra"]["reason"]
    assert result["metrics"]["skeleton_f1"]["value"] == 1
    assert result["metrics"]["pag_gac_errors"]["value"] == 0


def test_sid_whydra_path_budget_preserves_published_sid_and_structural_scores(tmp_path):
    edges = [("A", "C"), ("B", "C")]
    oracle = graph(["A", "B", "C"], [(u, v, "tail", "arrow") for u, v in edges])
    write_case(tmp_path, oracle, dag_edges=edges)
    result = quality_metrics.score_case(tmp_path, oracle, max_path_visits=1)
    assert result["metrics"]["sid_whydra"]["status"] == "budget_exceeded"
    assert result["metrics"]["sid_whydra"]["value"] is None
    assert result["metrics"]["sid"]["value"] == {"lower": 0, "upper": 0}
    assert result["metrics"]["skeleton_f1"]["value"] == 1
    assert result["metrics"]["ancestry_errors"]["value"] == 0


def test_pag_certificate_does_not_certify_a_different_sid_oracle(tmp_path, monkeypatch):
    import pag_certificate

    oracle = graph(["A", "B"], [("A", "B", "circle", "circle")], kind="pag")
    write_case(tmp_path, oracle)
    (tmp_path / "truth_cpdag.json").write_text(json.dumps(graph(["A", "B"])))
    monkeypatch.setattr(pag_certificate, "certify_pag", lambda *args, **kwargs: {"validation": {
        name: quality_metrics.entry("ok", True) for name in ("reference", "prediction")}})
    result = quality_metrics.score_case(tmp_path, oracle, pag_python="/example/python")
    assert result["validation"]["reference"]["status"] == "ok"
    assert result["validation"]["sid_reference"]["status"] == "invalid_graph"
    assert result["metrics"]["sid_whydra"]["status"] == "invalid_graph"
    assert result["metrics"]["pag_gac_errors"]["value"] == 0
    assert result["metrics"]["skeleton_f1"]["value"] == 1


def test_wrong_graph_pag_certificate_is_rejected(tmp_path, monkeypatch):
    import pag_certificate

    oracle = graph(["A", "B"], [("A", "B", "circle", "circle")], kind="pag")
    payload = {"oracle": oracle, "prediction": oracle,
               "truth_dag": graph(["A", "B"], [("A", "B", "tail", "arrow")], kind="dag")}

    def mismatched_certificate(command, **kwargs):
        response = Path(command[command.index("--output") + 1])
        response.write_text(json.dumps({"model": pag_certificate.MODEL,
                                       "graphs": {name: "wrong" for name in payload}}))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(pag_certificate.subprocess, "run", mismatched_certificate)
    certificate = certify_pag(payload, "/example/python", 3)
    assert certificate["validation"]["prediction"]["status"] == "error"
    assert "does not describe" in certificate["validation"]["reference"]["reason"]
    reversed_order = graph(["B", "A"], [("B", "A", "circle", "circle")], kind="pag")
    assert graph_digest(oracle) == graph_digest(reversed_order)


def test_certified_pag_ancestry_uses_local_orientation_budget(tmp_path, monkeypatch):
    import pag_certificate

    nodes = [f"X{i}" for i in range(12)]
    chain = list(zip(nodes, nodes[1:]))
    oracle = graph(nodes, [(u, v, "circle", "circle") for u, v in chain], kind="pag")
    write_case(tmp_path, oracle, dag_edges=chain)
    (tmp_path / "truth_cpdag.json").write_text(json.dumps(
        graph(nodes, [(u, v, "tail", "tail") for u, v in chain])))
    empty = graph(nodes, kind="pag")

    def certified(payload, interpreter, timeout):
        return {"validation": {name: quality_metrics.entry("ok", True)
                               for name in ("reference", "prediction")}}

    monkeypatch.setattr(pag_certificate, "certify_pag", certified)
    # Three local configurations per internal node suffice, while the reference
    # enumerator would first require a budget of 3**11 for this component.
    result = quality_metrics.score_case(tmp_path, empty, max_orientations=3, pag_python="/example/python")
    assert result["validation"]["prediction"]["status"] == "ok"
    assert result["provenance"]["pag_ancestry_method"] == "exact_source_local_orientations"
    assert result["metrics"]["ancestry_errors"]["value"] == 66
    assert result["validation"]["sid_reference"]["status"] == "ok"
    assert result["metrics"]["sid_whydra"]["value"] == 66

    result = quality_metrics.score_case(tmp_path, empty, max_orientations=1, pag_python="/example/python")
    assert result["metrics"]["ancestry_errors"]["status"] == "budget_exceeded"
    assert result["metrics"]["ancestry_errors"]["value"] is None
    assert result["metrics"]["pag_gac_errors"]["status"] == "ok"
    assert result["metrics"]["sid_whydra"]["value"] == 66


def test_rejected_pag_keeps_structural_scores_and_skips_ancestry(tmp_path, monkeypatch):
    import pag_certificate

    oracle = graph(["A", "B"], [("A", "B", "circle", "circle")], kind="pag")
    write_case(tmp_path, oracle)
    incomplete = graph(["A", "B"], [("A", "B", "tail", "arrow")], kind="pag")
    monkeypatch.setattr(pag_certificate, "certify_pag", lambda *args, **kwargs: {"validation": {
        "reference": quality_metrics.entry("ok", True),
        "prediction": quality_metrics.entry("invalid_graph", reason="Incomplete PAG"),
    }})
    monkeypatch.setattr(quality_metrics, "_bounded", lambda *args: pytest.fail("Scored a rejected PAG"))
    result = quality_metrics.score_case(tmp_path, incomplete, pag_image="benchmark:test")
    assert result["metrics"]["ancestry_errors"]["status"] == "invalid_graph"
    assert result["metrics"]["ancestry_errors"]["value"] is None
    assert result["metrics"]["skeleton_f1"]["value"] == 1


def test_missing_reference_does_not_reject_a_valid_prediction(tmp_path):
    oracle = graph(["A", "B"], [("A", "B", "tail", "tail")])
    write_case(tmp_path, oracle)
    (tmp_path / "truth_cpdag.json").unlink()
    result = quality_metrics.score_case(tmp_path, oracle)
    assert result["validation"]["reference"]["status"] == "missing_input"
    assert result["validation"]["prediction"]["status"] == "ok"


@pytest.mark.parametrize("timeout", [False, True])
def test_docker_pag_audit_pins_image_and_removes_container(tmp_path, monkeypatch, timeout):
    import pag_certificate

    oracle = graph(["A", "B"], [("A", "B", "circle", "circle")], kind="pag")
    payload = {"oracle": oracle, "prediction": oracle,
               "truth_dag": graph(["A", "B"], [("A", "B", "tail", "arrow")], kind="dag")}
    image_id = "sha256:" + "a" * 64
    monkeypatch.setattr(pag_certificate.subprocess, "check_output", lambda *args, **kwargs: image_id + "\n")
    commands = []

    def docker(command, **kwargs):
        commands.append(command)
        if command[1] == "rm":
            return subprocess.CompletedProcess(command, 0, "", "")
        assert image_id in command
        assert command[command.index("--pull") + 1] == "never"
        assert command[command.index("--network") + 1] == "none"
        assert command[command.index("--memory") + 1] == "2g"
        assert "--read-only" in command
        assert "/opt/venvs/tetrad/bin/python" in command
        if timeout:
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        mount = next(value for value in command if value.endswith(",dst=/work"))
        directory = Path(mount.split("src=", 1)[1].rsplit(",dst=", 1)[0])
        certificate = {"model": pag_certificate.MODEL, "graphs": pag_certificate._digests(payload),
                       "checker": {"jar_sha256": pag_certificate._pin()["jar_sha256"]},
                       "validation": {name: quality_metrics.entry("ok", True)
                                      for name in ("reference", "prediction")}}
        (directory / "certificate.json").write_text(json.dumps(certificate))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(pag_certificate.subprocess, "run", docker)
    result = certify_pag(payload, image="local/prepared:latest", timeout_seconds=3)
    assert result["docker_image_id"] == image_id
    assert result["validation"]["prediction"]["status"] == ("timeout" if timeout else "ok")
    container_name = commands[0][commands[0].index("--name") + 1]
    assert commands[-1] == ["docker", "rm", "-f", container_name]
