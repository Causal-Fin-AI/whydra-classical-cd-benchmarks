"""Exercise offline collection on saved tiny graphs, without discovery fits."""

import copy
import csv
import json
from pathlib import Path

import numpy as np
import pytest

from collect_metrics import collect, scaling_pairs, selected_task_ids, summarize_scaling
from common import file_hash
from graphs import graph_hash
from quality_metrics import METRIC_NAMES
from whydra_metrics import Bootstrap


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, sort_keys=True) + "\n")


def tiny_graph(*, collider=True, directed=True):
    endpoints = [("A", "B"), ("C", "B")] if collider else [("A", "B"), ("B", "C")]
    return {"kind": "cpdag", "nodes": ["A", "B", "C"], "edges": [
        {"source": u, "target": v, "source_endpoint": "tail",
         "target_endpoint": "arrow" if directed else "tail"} for u, v in endpoints]}


@pytest.fixture
def archive(tmp_path):
    """Create a genuine case with full DAG, oracle and frozen checksum manifest."""
    def make(*, collider=True, pag=False):
        data = tmp_path / ("collider-data" if collider else "chain-data")
        case_dir = data / "cases/toy"
        case_dir.mkdir(parents=True)
        truth = tiny_graph(collider=collider, directed=collider)
        if pag:
            truth["kind"] = "pag"
            for edge in truth["edges"]:
                edge["source_endpoint"] = "circle"
                edge["target_endpoint"] = "arrow" if collider else "circle"
        adjacency = np.zeros((3, 3), dtype=np.int8)
        adjacency[0, 1] = 1
        adjacency[2, 1] = 1 if collider else 0
        if not collider:
            adjacency[1, 2] = 1
        np.save(case_dir / "adjacency.npy", adjacency)
        save_json(case_dir / "truth_cpdag.json", tiny_graph(collider=collider, directed=collider))
        save_json(case_dir / f"truth_{truth['kind']}.json", truth)
        save_json(case_dir / "recipe.json", {
            "nodes": truth["nodes"], "complete_nodes": truth["nodes"], "hidden_nodes": [],
            "adjacency_convention": "A[i,j]=1 means i causes j",
            "spec": {"family": "layered", "variables": 3, "seed": 0},
        })
        case = {"id": "toy", "path": "cases/toy", "rows": 10,
                "files": {p.name: file_hash(p) for p in case_dir.iterdir()}}
        save_json(data / "manifest.json", {"cases": [case]})
        return data, truth
    return make


def make_run(root, data, graph, *, name, workers=1, total=8, pss_mib=4,
             cpu="fixture-cpu", timeout=1800, retry=False, planned_only=False, algorithm="PC"):
    run = root / name
    task = {"id": f"setting-{workers}", "library": "whydra", "algorithm": algorithm, "dataset_id": "toy",
            "graph_seed": 0, "seed": 0, "family": "layered", "suite": "topology", "n_jobs": workers,
            "nodes": ["A", "B", "C"], "parameters": {"alpha": 0.05, "max_cond_vars": None},
            "limits": {"cpu_budget": 32, "memory_bytes": 200*1024**3, "timeout_seconds": timeout}}
    save_json(run / "dataset-manifest.json", json.loads((data / "manifest.json").read_text()))
    save_json(run / "manifest.json", {"identity": {
        "dataset_manifest_sha256": file_hash(run / "dataset-manifest.json"),
        "source": "fixture-runner", "runtime": "docker", "image": "sha256:fixture",
        "hardware": {"cpu": cpu, "logical_cpus": 32, "affinity": list(range(32)), "ram_bytes": 256*1024**3}},
        "tasks": [task]})
    result = {"status": "ok", "total_seconds": total, "wall_seconds": total-0.5, "fit_seconds": total/2,
              "graph": copy.deepcopy(graph), "graph_hash": graph_hash(graph),
              "resources": {"samples": 1, "sampled_peak_tree": {
                  "pss_bytes": pss_mib*1024**2, "rss_bytes": (pss_mib+1)*1024**2}}}
    if not planned_only:
        save_json(run / "settings" / task["id"] / "record.json", {"task": task, "result": result})
    if retry:
        save_json(run / "settings" / task["id"] / "attempts/first/record.json", {
            "task": task, "result": {"status": "interrupted", "total_seconds": 1}})
    return run


def full_options(**changes):
    return {"max_orientations": 100_000, "max_path_visits": 100_000,
            "metric_timeout_seconds": 20, "structural_only": False, **changes}


def test_full_collection_scores_saved_graphs_resources_and_controlled_worker_pairs(tmp_path, archive):
    data, graph = archive()
    single = make_run(tmp_path, data, graph, name="one")
    multi = make_run(tmp_path, data, graph, name="two", workers=2, total=2, pss_mib=6)
    output = tmp_path / "metrics"
    report = collect([single, multi], data, output, options=full_options())
    assert len(report["attempts"]) == 2
    for row in report["attempts"]:
        assert set(row["quality"]["metrics"]) == set(METRIC_NAMES)
        assert row["quality"]["validation"]["prediction"]["status"] == "ok"
        assert row["quality"]["metrics"]["endpoint_shd"]["value"] == 0
        assert row["quality"]["metrics"]["ancestry_errors"]["value"] == 0
        assert row["quality"]["metrics"]["ancestor_aid"]["value"] == 0
        assert row["quality"]["metrics"]["sid_whydra"]["value"] == 0
        assert row["resources"]["peak_accelerator_mib"]["status"] == "not_applicable"
    assert all(group["reliability"]["valid_result_rate"] == 1 for group in report["summaries"])
    assert all(group["metrics"]["endpoint_shd"]["by_repeat_mean"]["mean"] == 0
               for group in report["summaries"])
    assert all(group["metrics"]["sid_whydra"]["by_repeat_mean"]["mean"] == 0
               for group in report["summaries"])
    pair, = [p for p in report["scaling"] if p["kind"] == "workers"]
    assert pair["time_ratio"] == 4
    assert pair["memory_ratio"] == 1.5
    assert pair["both_valid"] is True
    assert pair["validated_time_ratio"] == 4
    scaling_summary, = summarize_scaling(report["attempts"], report["scaling"])
    assert scaling_summary["metrics"]["time_ratio"]["by_repeat_mean"]["mean"] == 4
    assert scaling_summary["metrics"]["memory_ratio"]["by_repeat_median"]["median"] == 1.5
    assert scaling_summary["from_workers"] == 1
    assert scaling_summary["to_workers"] == 2
    assert {p.name for p in output.iterdir()} >= {"metrics.json", "metrics.csv", "scaling.csv"}
    json.loads((output / "metrics.json").read_text())
    with (output / "metrics.csv").open(newline="") as stream:
        sid_rows = [row for row in csv.DictReader(stream) if row["metric"] == "sid_whydra"]
    assert len(sid_rows) == 2
    assert all(row["status"] == "ok" and row["value"] == "0" for row in sid_rows)


def test_sid_summary_uses_task_oracle_audit_independently_of_structural_oracle(tmp_path, archive):
    data, prediction = archive(pag=True)
    case_dir = data / "cases/toy"
    # A stale PAG reference must not hide SID computed against the valid CPDAG
    # task oracle. The predicted collider PAG remains a valid equivalence class.
    save_json(case_dir / "truth_pag.json", {**prediction, "edges": []})
    manifest = json.loads((data / "manifest.json").read_text())
    manifest["cases"][0]["files"] = {p.name: file_hash(p) for p in case_dir.iterdir()}
    save_json(data / "manifest.json", manifest)
    run = make_run(tmp_path, data, prediction, name="fci", algorithm="FCI")
    report = collect([run], data, tmp_path / "metrics", options=full_options())
    quality = report["attempts"][0]["quality"]
    assert quality["validation"]["reference"]["status"] == "invalid_graph"
    assert quality["validation"]["sid_reference"]["status"] == "ok"
    assert quality["metrics"]["sid_whydra"]["value"] == 2
    summary, = report["summaries"]
    assert summary["metrics"]["sid_whydra"]["by_repeat_mean"]["mean"] == 2
    assert summary["metrics"]["endpoint_shd"]["by_repeat_mean"]["n_defined"] == 0


@pytest.mark.parametrize(("empty_prediction", "budget", "expected_status", "expected_value"), [
    (False, 100_000, "ok", 0),
    (True, 100_000, "ok", 3),
    (False, 1, "budget_exceeded", None),
], ids=["matches-oracle", "misses-three-ancestors", "budget-exceeded"])
def test_pag_ancestry_report(tmp_path, archive, empty_prediction, budget, expected_status, expected_value):
    # The generating DAG A -> B -> C has three ancestor pairs, including A -> C.
    # Its oracle PAG leaves both edges unoriented, so matching it earns zero errors.
    data, oracle = archive(collider=False, pag=True)
    prediction = {**oracle, "edges": []} if empty_prediction else oracle
    run = make_run(tmp_path, data, prediction, name="fci", algorithm="FCI")
    output = tmp_path / "metrics"
    report = collect([run], data, output, options=full_options(max_orientations=budget))

    attempt, = report["attempts"]
    score = attempt["quality"]["metrics"]["ancestry_errors"]
    assert (score["status"], score["value"]) == (expected_status, expected_value)
    with (output / "metrics.csv").open(newline="") as stream:
        row, = (row for row in csv.DictReader(stream) if row["metric"] == "ancestry_errors")
    assert row["status"] == expected_status
    assert row["value"] == ("" if expected_value is None else str(expected_value))
    if expected_status == "budget_exceeded":
        assert "--pag-image" in row["reason"]


@pytest.mark.parametrize("difference", [{"cpu": "different-cpu"}, {"timeout": 1200}])
def test_worker_pairs_do_not_mix_hardware_or_timeout_protocols(tmp_path, archive, difference):
    data, graph = archive()
    single = make_run(tmp_path, data, graph, name="one")
    multi = make_run(tmp_path, data, graph, name="two", workers=2, **difference)
    report = collect([single, multi], data, tmp_path / "metrics", options=full_options(structural_only=True))
    pair, = report["scaling"]
    assert pair["time_ratio"] is None
    assert pair["baseline"] is None
    assert "baseline" in pair["reason"]


def test_retries_and_unstarted_settings_have_explicit_coverage(tmp_path, archive):
    data, graph = archive()
    run = make_run(tmp_path, data, graph, name="retry", retry=True)
    pending = make_run(tmp_path, data, graph, name="pending", workers=2, planned_only=True)
    report = collect([run, pending], data, tmp_path / "metrics", options=full_options(structural_only=True))
    assert len(report["attempts"]) == 3
    assert [row["raw_status"] for row in report["attempts"]] == ["interrupted", "ok", "not_run"]
    summary = next(group for group in report["summaries"] if group["workers"] == 1)
    assert summary["reliability"]["started"] == 2
    assert summary["reliability"]["canonical_graphs"] == 1
    assert summary["reliability"]["pending_validation"] == 1
    assert summary["reliability"]["valid_result_rate"] is None
    assert summary["metrics"]["endpoint_shd"]["by_repeat_mean"]["mean"] is None
    assert summary["available_quality_metrics"]["endpoint_shd"]["by_repeat_mean"]["mean"] == 0
    pending_summary = next(group for group in report["summaries"] if group["workers"] == 2)
    assert pending_summary["reliability"]["started"] == 0
    assert pending_summary["reliability"]["graph_return_rate"] is None


@pytest.mark.parametrize("unrestricted", [False, True], ids=["cumulative-selections", "earlier-unrestricted-session"])
def test_selection_coverage_keeps_requested_and_started_tasks(tmp_path, archive, unrestricted):
    data, graph = archive()
    run = make_run(tmp_path, data, graph, name="filtered", retry=True)
    manifest_path = run / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    first, = manifest["tasks"]
    for i in range(2, 7):
        manifest["tasks"].append({**first, "id": f"setting-{i}", "n_jobs": i})
    manifest["sessions"] = [{"selected_task_ids": ["setting-1", "setting-2"]},
                            {"selected_task_ids": ["setting-2", "setting-3"]}]
    if unrestricted:
        manifest["sessions"].insert(0, {"started_at_unix": 0})
    save_json(manifest_path, manifest)
    # These partial fits predate the recorded selections. One only has an archived attempt.
    save_json(run / "settings/setting-4/attempts/prior/request.json", manifest["tasks"][3])
    save_json(run / "settings/setting-5/container.json", {})
    (run / "settings/setting-6/attempts/empty").mkdir(parents=True)

    report = collect([run], data, tmp_path / "metrics", options=full_options(structural_only=True))
    expected = [("setting-1", "interrupted"), ("setting-1", "ok"), ("setting-2", "not_run"),
                ("setting-3", "not_run"), ("setting-4", "interrupted"), ("setting-5", "interrupted")]
    if unrestricted:
        expected.append(("setting-6", "not_run"))
    assert [(r["id"], r["raw_status"]) for r in report["attempts"]] == expected
    assert report["attempts"][4]["current"] is False
    receipt, = report["provenance"]["runs"]
    assert receipt["planned_tasks"] == 6
    assert receipt["selected_tasks"] == (6 if unrestricted else 3)
    assert receipt["unrequested_tasks"] == 6 - receipt["selected_tasks"]
    assert receipt["evidence_only_tasks"] == (0 if unrestricted else 2)
    assert receipt["reported_tasks"] == (6 if unrestricted else 5)


@pytest.mark.parametrize("sessions", [
    {}, [None], [{"selected_task_ids": None}], [{"selected_task_ids": []}],
    [{}, {"selected_task_ids": ["unknown"]}], [{"selected_task_ids": "s1"}],
    [{"selected_task_ids": [["s1"]]}], [{"selected_task_ids": ["s1", "s1"]}],
])
def test_invalid_session_selection_cannot_silently_hide_planned_tasks(sessions):
    with pytest.raises(ValueError, match="sessions|selected_task_ids"):
        selected_task_ids({"sessions": sessions}, {"s1": {}})


def test_orphan_attempt_counts_as_started_without_fabricated_timings(tmp_path, archive):
    data, graph = archive()
    run = make_run(tmp_path, data, graph, name="orphan", planned_only=True)
    task, = json.loads((run / "manifest.json").read_text())["tasks"]
    save_json(run / "settings/setting-1/request.json", task)
    save_json(run / "settings/setting-1/attempts/previous/request.json", task)
    report = collect([run], data, tmp_path / "metrics", options=full_options(structural_only=True))
    assert len(report["attempts"]) == 2
    for row in report["attempts"]:
        assert row["raw_status"] == "interrupted"
        assert row["resources"]["wall_seconds"]["value"] is None
        assert row["resources"]["fit_seconds"]["value"] is None
    summary, = report["summaries"]
    assert summary["reliability"]["started"] == 2
    assert summary["reliability"]["canonical_graphs"] == 0
    assert summary["metrics"]["wall_seconds"]["by_repeat_mean"]["n_defined"] == 0


def test_exact_metric_budget_keeps_structural_measurements(tmp_path, archive):
    data, graph = archive(collider=False)
    run = make_run(tmp_path, data, graph, name="bounded")
    report = collect([run], data, tmp_path / "metrics", options=full_options(max_orientations=1))
    metrics = report["attempts"][0]["quality"]["metrics"]
    assert metrics["endpoint_shd"]["value"] == 0
    assert metrics["sid"]["status"] == "budget_exceeded"
    assert metrics["sid"]["value"] is None


def test_quality_cache_tracks_options_and_predictions_and_rechecks_input_bytes(tmp_path, archive):
    data, graph = archive()
    run = make_run(tmp_path, data, graph, name="cache-run")
    output = tmp_path / "metrics"
    options = full_options(structural_only=True)
    collect([run], data, output, options=options)
    original, = (output / "quality-cache").glob("*.json")
    modified = original.stat().st_mtime_ns
    collect([run], data, output, options=options)
    assert original.stat().st_mtime_ns == modified
    collect([run], data, output, options={**options, "max_orientations": 10})
    assert len(list((output / "quality-cache").glob("*.json"))) == 2
    record_path = run / "settings/setting-1/record.json"
    record = json.loads(record_path.read_text())
    record["result"]["graph"]["edges"] = []
    record["result"]["graph_hash"] = graph_hash(record["result"]["graph"])
    save_json(record_path, record)
    changed = collect([run], data, output, options=options)
    assert len(list((output / "quality-cache").glob("*.json"))) == 3
    assert changed["attempts"][0]["quality"]["metrics"]["endpoint_shd"]["value"] == 4
    with (data / "cases/toy/recipe.json").open("a") as stream:
        stream.write(" ")
    with pytest.raises(ValueError, match="checksum"):
        collect([run], data, output, options=options)


def test_external_audit_disagreement_does_not_certify_invalid_prediction(tmp_path, archive):
    data, graph = archive(collider=False)
    invalid = tiny_graph(collider=False, directed=True)
    run = make_run(tmp_path, data, invalid, name="disagreement")
    audit = tmp_path / "audit.csv"
    with audit.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("setting_id", "graph_hash", "structural_outcome"))
        writer.writeheader()
        writer.writerow({"setting_id": "setting-1", "graph_hash": graph_hash(invalid), "structural_outcome": "pass"})
    report = collect([run], data, tmp_path / "metrics", options=full_options(), audit_paths=[audit])
    row, = report["attempts"]
    assert row["quality"]["validation"]["prediction"]["status"] == "invalid_graph"
    assert row["outcome"]["validity_known"] is False
    assert row["outcome"]["outcome"] != "passed"
    assert report["summaries"][0]["reliability"]["valid_result_rate"] is None


def test_scaling_summaries_weight_graphs_equally_and_keep_protocols_separate(tmp_path, archive):
    data, graph = archive()
    single = make_run(tmp_path, data, graph, name="one")
    multi = make_run(tmp_path, data, graph, name="two", workers=2, total=2, pss_mib=6)
    report = collect([single, multi], data, tmp_path / "metrics", options=full_options(structural_only=True))
    rows = []
    for graph_seed, repeat_values in enumerate(([1, 3], [4], [8])):
        for repeat_seed, ratio in enumerate(repeat_values):
            for original in report["attempts"]:
                row = copy.deepcopy(original)
                worker = row["task"]["n_jobs"]
                row["record"] = f"graph{graph_seed}/repeat{repeat_seed}/workers{worker}"
                row["task"]["seed"] = repeat_seed
                row["task"]["graph_seed"] = graph_seed
                row["generation_spec"]["seed"] = graph_seed
                row["input_fingerprint"] = f"input{graph_seed}"
                row["outcome"]["valid"] = True
                row["resources"]["wall_seconds"]["value"] = ratio if worker == 1 else 1
                rows.append(row)
    pairs = scaling_pairs(rows)
    summary, = summarize_scaling(rows, pairs, Bootstrap(samples=20))
    mean = summary["metrics"]["time_ratio"]["by_repeat_mean"]
    assert summary["pairs"] == 4
    assert mean["n_defined"] == 3
    assert mean["mean"] == pytest.approx(14/3)
    assert mean["median"] == 4
    assert mean["mean_ci95"] is not None
    for original in rows[:2]:
        row = copy.deepcopy(original)
        row["record"] += "/other-protocol"
        row["task"]["limits"]["timeout_seconds"] = 1200
        rows.append(row)
    assert len(summarize_scaling(rows, scaling_pairs(rows))) == 2
