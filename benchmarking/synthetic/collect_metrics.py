"""Collect reference metrics from saved runs without rerunning discovery algorithms."""

import argparse
from collections import Counter, defaultdict
import csv
from dataclasses import asdict
import fcntl
import importlib.metadata
import json
import math
import os
from pathlib import Path
import subprocess

from common import atomic_json, digest, file_hash, inside
from quality_metrics import METRIC_NAMES, entry, score_case
from resource_metrics import attempt_from_record, outcome_details, resource_metrics
from whydra_metrics import (
    Bootstrap, reliability, size_memory_growth, size_time_growth, summarize_tasks,
    worker_memory_growth, worker_speedup,
)

HERE = Path(__file__).resolve().parent


def evaluator_identity():
    import whydra_metrics

    package = Path(whydra_metrics.__file__).parent
    return {
        "package_version": importlib.metadata.version("whydra-benchmark-metrics"),
        "package_source": {p.name: file_hash(p) for p in sorted(package.glob("*.py"))},
        "gadjid_version": importlib.metadata.version("gadjid"),
        "numpy_version": importlib.metadata.version("numpy"),
        "collector_source": {name: file_hash(HERE / name) for name in (
            "collect_metrics.py", "quality_metrics.py", "resource_metrics.py", "pag_certificate.py", "pag_ancestry.py",
            "env/sources.json")},
        "source_pin": json.loads((HERE / "env/metrics-source.json").read_text()),
    }


def hardware_key(manifest, result):
    identity = manifest["identity"]
    hardware = identity.get("hardware")
    if "hardware_session" in result:
        session = manifest.get("sessions", [])[result["hardware_session"]]
        hardware = session.get("hardware", hardware)
    if not hardware or not identity.get("source") or not identity.get("runtime"):
        return None
    hardware = dict(hardware)
    hardware.pop("host_id", None)
    if hardware.get("affinity") is not None:
        hardware["affinity"] = len(hardware["affinity"])
    if "docker_engine" in hardware:
        hardware["docker_engine"] = {
            key: value for key, value in hardware["docker_engine"].items() if key != "ID"
        }
    return digest({"hardware": hardware, **{key: identity.get(key) for key in (
        "source", "runtime", "image", "native_environments", "whydra_source", "isolation")}})


def load_audits(paths):
    audits = {}
    for path in paths:
        with path.open(newline="") as stream:
            for row in csv.DictReader(stream):
                key = row.get("setting_id") or row.get("id"), row.get("graph_hash")
                if all(key):
                    value = row["structural_outcome"]
                    if key in audits and audits[key] != value:
                        raise ValueError(f"Conflicting structural audits for {key[0]}")
                    audits[key] = value
    return audits


def quality_for(record, case, data, cache, evaluator, options):
    graph = record["result"].get("graph")
    if graph is None:
        return {"validation": {}, "metrics": {
            name: entry("unavailable", reason="No saved canonical graph") for name in METRIC_NAMES}}
    expected_kind = "cpdag" if record["task"]["algorithm"] in {"PC", "RAI"} else "pag"
    if graph.get("kind", "").lower() != expected_kind:
        failure = entry("invalid_graph", reason=f"This algorithm must return a {expected_kind.upper()}")
        return {"validation": {"prediction": failure, "reference": entry("unavailable")},
                "metrics": {name: entry("unavailable", reason="Wrong output graph class") for name in METRIC_NAMES}}
    if record["result"].get("graph_hash"):
        from graphs import graph_hash
        if graph_hash(graph) != record["result"]["graph_hash"]:
            raise ValueError(f"Saved graph differs from its recorded hash: {record['task']['id']}")
    case_dir = inside(data, case["path"])
    key = digest({"graph": graph, "case_files": case["files"], "evaluator": evaluator, "options": options})
    path = cache / f"{key}.json"
    if path.exists():
        cached = json.loads(path.read_text())
        outcomes = [*cached.get("validation", {}).values(), *cached.get("metrics", {}).values()]
        if not any(outcome.get("status") in {"error", "missing_dependency"} for outcome in outcomes):
            return cached
    quality = score_case(case_dir, graph, **options)
    atomic_json(path, quality)
    return quality


def read_attempt(path, task):
    if path.is_file():
        return json.loads(path.read_text())
    folder = path.parent
    evidence = [name for name in ("request.json", "container.json", "result.json", "fit.json", "graph.json",
                "worker.log", "container.log", "processes.csv.gz", "system.csv", "system-info.json",
                "native-fit.json", "native-graph.rds", "native-graph.json") if (folder / name).is_file()]
    if not evidence:
        return None
    result = {}
    saved = folder / "result.json"
    if saved.is_file():
        try:
            result = json.loads(saved.read_text())
        except (ValueError, OSError):
            pass
    result.update(status="interrupted", error="Attempt files exist without a finalized record; completion is unconfirmed",
                  incomplete_record_evidence=evidence)
    return {"task": task, "result": result}


def selected_task_ids(manifest, planned):
    sessions = manifest.get("sessions", [])
    if not isinstance(sessions, list):
        raise ValueError("Run manifest sessions must be a list")
    unrestricted = not sessions
    selected = set()
    for session in sessions:
        if not isinstance(session, dict):
            raise ValueError("Run manifest sessions must contain objects")
        if "selected_task_ids" not in session:
            unrestricted = True
            continue
        ids = session["selected_task_ids"]
        if (not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids)
                or len(set(ids)) != len(ids) or set(ids) - planned.keys()):
            raise ValueError("selected_task_ids must be a nonempty list of unique planned setting IDs")
        selected.update(ids)
    return set(planned) if unrestricted else selected


def collect_rows(runs, data, output, options, audits):
    dataset_manifest = json.loads((data / "manifest.json").read_text())
    cases = {case["id"]: case for case in dataset_manifest["cases"]}
    evaluator = evaluator_identity()
    cache = output / "quality-cache"
    checked = set()
    rows, attempts = [], []
    run_receipts = []
    run_ids = set()
    for run in runs:
        manifest = json.loads((run / "manifest.json").read_text())
        if manifest.get("run_id") is not None:
            if manifest["run_id"] in run_ids:
                raise ValueError(f"The same run was supplied twice: {manifest['run_id']}")
            run_ids.add(manifest["run_id"])
        saved_data = run / "dataset-manifest.json"
        expected = manifest["identity"].get("dataset_manifest_sha256")
        if expected and file_hash(saved_data) != expected:
            raise ValueError(f"Saved input manifest changed in {run}")
        saved_cases = {case["id"]: case for case in json.loads(saved_data.read_text())["cases"]}
        planned = {task["id"]: task for task in manifest["tasks"]}
        if len(planned) != len(manifest["tasks"]):
            raise ValueError(f"Duplicate planned setting in {run}")
        extra = {p.parent.name for p in (run / "settings").glob("*/record.json")} - planned.keys()
        if extra:
            raise ValueError(f"Unplanned records in {run}: {sorted(extra)}")
        selected = selected_task_ids(manifest, planned)
        evidence_only = 0
        for task in planned.values():
            folder = inside(run / "settings", task["id"])
            current = folder / "record.json"
            records = {}
            if folder.is_dir():
                archived = sorted(p / "record.json" for p in (folder / "attempts").glob("*") if p.is_dir())
                for path in [*archived, current]:
                    record = read_attempt(path, task)
                    if record is not None:
                        records[path] = record
            if task["id"] not in selected:
                if not records:
                    continue
                evidence_only += 1
            elif not records:
                records[current] = {"task": task, "result": {"status": "not_run"}}
            case = cases[task["dataset_id"]]
            if case["files"] != saved_cases[case["id"]]["files"]:
                raise ValueError(f"Input files differ from the run for {case['id']}")
            if case["id"] not in checked:
                folder = inside(data, case["path"])
                for name, sha in case["files"].items():
                    if file_hash(inside(folder, name)) != sha:
                        raise ValueError(f"Input checksum mismatch: {case['id']}/{name}")
                checked.add(case["id"])
            for path, record in records.items():
                if record["task"] != task:
                    raise ValueError(f"Record disagrees with its manifest: {path}")
                result = record["result"]
                quality = quality_for(record, case, data, cache, evaluator, options)
                measured = resource_metrics(record, path.parent)
                audit = audits.get((task["id"], result.get("graph_hash")))
                outcome = outcome_details(record, quality=quality, audit_outcome=audit)
                outcome["valid"] = outcome["outcome"] == "passed"
                attempt = attempt_from_record(record, quality=quality, audit_outcome=audit, metrics=measured)
                row = {"run": str(run), "id": task["id"], "record": str(path),
                       "current": path == current, "raw_status": result["status"],
                       "task": task, "quality": quality, "resources": measured,
                       "outcome": outcome, "graph_hash": result.get("graph_hash"),
                       "environment": hardware_key(manifest, result),
                       "input_fingerprint": digest(case["files"]),
                       "rows": case.get("rows"),
                       "generation_spec": json.loads(inside(data, case["path"]).joinpath("recipe.json").read_text()).get("spec", {}),
                       "failure_reason": result.get("error"),
                       "incomplete_record_evidence": result.get("incomplete_record_evidence")}
                rows.append(row)
                attempts.append(attempt)
        run_receipts.append({"run": str(run), "manifest_sha256": file_hash(run / "manifest.json"),
                             "planned_tasks": len(planned), "selected_tasks": len(selected),
                             "unrequested_tasks": len(planned) - len(selected), "evidence_only_tasks": evidence_only,
                             "reported_tasks": len(selected) + evidence_only})
    return rows, attempts, {"evaluator": evaluator, "options": options, "runs": run_receipts}


def metric_values(row):
    values = {name: metric["value"] for name, metric in row["resources"].items()}
    for name, metric in row["quality"]["metrics"].items():
        value = metric["value"]
        if name == "sid":
            values["sid"] = value if isinstance(value, (int, float)) else None
            values["sid_lower"] = value.get("lower") if isinstance(value, dict) else None
            values["sid_upper"] = value.get("upper") if isinstance(value, dict) else None
        else:
            values[name] = value
    return values


def summarize_rows(rows, attempts, bootstrap):
    grouped = defaultdict(list)
    for index, row in enumerate(rows):
        task = row["task"]
        key = (task["library"], task["algorithm"], task["suite"], task["family"], len(task["nodes"]),
               task["n_jobs"], digest({"parameters": task["parameters"], "limits": task["limits"]}),
               row["environment"])
        grouped[key].append(index)
    output = []
    fields = ("library", "algorithm", "suite", "family", "nodes", "workers", "protocol", "environment")
    for key, indices in grouped.items():
        counts = reliability(attempts[i] for i in indices)
        unknown = sum(rows[i]["outcome"].get("validity_known") is False and
                      rows[i]["outcome"].get("graph_saved", False) for i in indices)
        item = dict(zip(fields, key))
        item.update(reliability={**asdict(counts), "graph_return_rate": counts.graph_return_rate,
                    "timeout_rate": counts.timeout_rate,
                    "valid_result_rate": counts.valid_result_rate if not unknown else None,
                    "pending_validation": unknown,
                    "valid_result_rate_status": "audit_incomplete" if unknown else "ok"},
                    statuses=dict(Counter(rows[i]["raw_status"] for i in indices)),
                    metrics={}, available_quality_metrics={})
        names = sorted({name for i in indices for name in metric_values(rows[i])})
        for name in names:
            by_task = defaultdict(list)
            available_by_task = defaultdict(list)
            for i in indices:
                row = rows[i]
                value = metric_values(row).get(name)
                if name not in row["resources"]:
                    available_by_task[row["input_fingerprint"]].append(value)
                    reference = "sid_reference" if name == "sid_whydra" else "reference"
                    if not row["outcome"].get("valid", False) or row["quality"].get("validation", {}).get(reference, {}).get("status") != "ok":
                        value = None
                by_task[row["input_fingerprint"]].append(value)
            summary = summarize_tasks(by_task.values(), bootstrap=bootstrap)
            item["metrics"][name] = {
                scope: {**asdict(value), "iqr": value.iqr}
                for scope, value in (("by_repeat_mean", summary.by_repeat_mean),
                                     ("by_repeat_median", summary.by_repeat_median))}
            if available_by_task:
                available = summarize_tasks(available_by_task.values(), bootstrap=bootstrap)
                item["available_quality_metrics"][name] = {
                    scope: {**asdict(value), "iqr": value.iqr}
                    for scope, value in (("by_repeat_mean", available.by_repeat_mean),
                                         ("by_repeat_median", available.by_repeat_median))}
        output.append(item)
    return output


def scaling_pairs(rows):
    """Pair measured tasks only when hardware, code and the fit protocol match."""
    workers, sizes = defaultdict(list), defaultdict(list)
    for row in rows:
        if not row["current"]:
            continue
        task = row["task"]
        common = {key: task[key] for key in ("library", "algorithm", "parameters", "limits", "seed", "family", "suite")}
        common["environment"] = row["environment"]
        workers[digest({**common, "input": row["input_fingerprint"]})].append(row)
        spec = {key: value for key, value in row["generation_spec"].items() if key not in {"id", "variables"}}
        sizes[digest({**common, "workers": task["n_jobs"], "graph_seed": task["graph_seed"],
                      "rows": row["rows"], "generation_spec": spec})].append(row)
    pairs = []

    def add(kind, baseline, row, reason=None):
        item = {"kind": kind, "record": row["record"], "baseline": baseline["record"] if baseline else None,
                "both_valid": bool(baseline and baseline["outcome"].get("valid") and row["outcome"].get("valid")),
                "equal_graph": bool(baseline and baseline["graph_hash"] and baseline["graph_hash"] == row["graph_hash"]),
                "time_ratio": None, "memory_ratio": None, "reason": reason}
        if baseline and not reason:
            if row["environment"] is None:
                item["reason"] = "Hardware or runtime provenance is unavailable"
            elif any(r["raw_status"] not in {"ok", "invalid_graph"} for r in (baseline, row)):
                item["reason"] = "Both fits must finish; censored or failed timings are not speedups"
            else:
                a, b = baseline["resources"], row["resources"]
                time_function = worker_speedup if kind == "workers" else size_time_growth
                memory_function = worker_memory_growth if kind == "workers" else size_memory_growth
                item["time_ratio"] = time_function(a["wall_seconds"]["value"], b["wall_seconds"]["value"])
                item["memory_ratio"] = memory_function(a["peak_pss_mib"]["value"], b["peak_pss_mib"]["value"])
                if item["time_ratio"] is None or item["memory_ratio"] is None:
                    item["reason"] = "One or more measurements are missing or the denominator is zero"
        item["validated_time_ratio"] = item["time_ratio"] if item["both_valid"] and (kind == "size" or item["equal_graph"]) else None
        pairs.append(item)

    for group in workers.values():
        baselines = [row for row in group if row["task"]["n_jobs"] == 1]
        for row in group:
            if row["task"]["n_jobs"] > 1:
                add("workers", baselines[0] if len(baselines) == 1 else None, row,
                    None if len(baselines) == 1 else "Missing or ambiguous same-protocol one-worker baseline")
    for group in sizes.values():
        by_size = defaultdict(list)
        for row in group:
            by_size[len(row["task"]["nodes"])].append(row)
        ordered = sorted(by_size)
        for small, large in zip(ordered, ordered[1:]):
            for row in by_size[large]:
                add("size", by_size[small][0] if len(by_size[small]) == 1 else None, row,
                    None if len(by_size[small]) == 1 else "Ambiguous smaller-size baseline")
    return pairs


def summarize_scaling(rows, pairs, bootstrap=None):
    """Summarize paired ratios with equal weight per graph or pair of sizes."""
    by_record = {row["record"]: row for row in rows}
    grouped = defaultdict(list)
    for pair in pairs:
        row = by_record[pair["record"]]
        baseline = by_record.get(pair["baseline"])
        task = row["task"]
        is_workers = pair["kind"] == "workers"
        from_workers = 1 if is_workers else task["n_jobs"]
        from_nodes = len(task["nodes"]) if is_workers else (
            len(baseline["task"]["nodes"]) if baseline else None)
        spec = {key: value for key, value in row["generation_spec"].items()
                if key not in {"id", "variables", "seed"}}
        protocol = digest({"parameters": task["parameters"], "limits": task["limits"],
                           "generation_spec": spec, "rows": row["rows"]})
        key = (pair["kind"], task["library"], task["algorithm"], task["suite"], task["family"],
               from_workers, task["n_jobs"], from_nodes, len(task["nodes"]), protocol, row["environment"])
        unit = (baseline["input_fingerprint"] if baseline else None, row["input_fingerprint"])
        grouped[key].append((unit, pair))

    fields = ("kind", "library", "algorithm", "suite", "family", "from_workers", "to_workers",
              "from_nodes", "to_nodes", "protocol", "environment")
    output = []
    for key, group in grouped.items():
        item = dict(zip(fields, key))
        item.update(pairs=len(group), matched_pairs=sum(pair["baseline"] is not None for _, pair in group),
                    valid_pairs=sum(pair["both_valid"] for _, pair in group),
                    equal_graph_pairs=sum(pair["equal_graph"] for _, pair in group),
                    reasons=dict(Counter(pair["reason"] for _, pair in group if pair["reason"])), metrics={})
        for name in ("time_ratio", "memory_ratio", "validated_time_ratio"):
            by_task = defaultdict(list)
            for unit, pair in group:
                by_task[unit].append(pair[name])
            summary = summarize_tasks(by_task.values(), bootstrap=bootstrap)
            item["metrics"][name] = {
                scope: {**asdict(value), "iqr": value.iqr}
                for scope, value in (("by_repeat_mean", summary.by_repeat_mean),
                                     ("by_repeat_median", summary.by_repeat_median))}
        output.append(item)
    return output


def write_csv(path, rows, fields):
    temporary = path.with_suffix(path.suffix + ".tmp")
    with temporary.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def collect(runs, data, output, *, options, audit_paths=(), bootstrap=None):
    output.mkdir(parents=True, exist_ok=True)
    with (output / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows, attempts, provenance = collect_rows(runs, data, output, options, load_audits(audit_paths))
        summaries = summarize_rows(rows, attempts, bootstrap)
        pairs = scaling_pairs(rows)
        report = {"schema_version": 1, "provenance": provenance, "attempts": rows,
                  "summaries": summaries, "scaling": pairs,
                  "scaling_summaries": summarize_scaling(rows, pairs, bootstrap),
                  "aggregation": {"unit": "input graph, equal weight after technical repeats",
                      "resource_subset": "all started attempts with measurements, including failures/timeouts",
                      "quality_subset": "audited predictions with validated references",
                      "available_quality_subset": "all computed quality values, including unaudited/rejected graphs; descriptive only",
                      "bootstrap": asdict(bootstrap) if bootstrap else None}}
        long_rows = []
        for row in rows:
            for name, value in {**row["quality"]["metrics"], **row["resources"]}.items():
                long_rows.append({"record": row["record"], "library": row["task"]["library"],
                    "algorithm": row["task"]["algorithm"], "dataset": row["task"]["dataset_id"],
                    "workers": row["task"]["n_jobs"], "raw_status": row["raw_status"],
                    "metric": name, "status": value["status"],
                    "value": json.dumps(value["value"]) if isinstance(value["value"], dict) else value["value"],
                    "reason": value.get("reason")})
        write_csv(output / "metrics.csv", long_rows,
                  ["record", "library", "algorithm", "dataset", "workers", "raw_status", "metric", "status", "value", "reason"])
        write_csv(output / "scaling.csv", pairs, ["kind", "record", "baseline", "both_valid", "equal_graph",
                  "time_ratio", "memory_ratio", "reason", "validated_time_ratio"])
        atomic_json(output / "metrics.json", report)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, nargs="+", required=True, help="Run directories containing manifest.json")
    parser.add_argument("--data", type=Path, required=True, help="Verified frozen data with manifest.json and cases/")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--metrics", choices=("all", "structural"), default="all")
    parser.add_argument("--metric-timeout-seconds", type=float, default=60)
    parser.add_argument("--max-orientations", type=int, default=100_000,
                        help="Maximum candidate orientations per source for certified PAG ancestry, "
                             "or per component for the reference package's enumeration")
    parser.add_argument("--max-path-visits", type=int, default=100_000)
    parser.add_argument("--audit", type=Path, action="append", default=[], help="Optional graph-hash-matched audit CSV")
    pag_runtime = parser.add_mutually_exclusive_group()
    pag_runtime.add_argument("--pag-python", type=Path, help="Pinned Tetrad Python for independent PAG certification")
    pag_runtime.add_argument("--pag-image", help="Docker image for PAG certification (defaults to WHYDRA_IMAGE in full mode)")
    parser.add_argument("--bootstrap-samples", type=int, default=5000)
    args = parser.parse_args(argv)
    if not math.isfinite(args.metric_timeout_seconds) or args.metric_timeout_seconds <= 0:
        parser.error("--metric-timeout-seconds must be finite and positive")
    if min(args.max_orientations, args.max_path_visits) < 1 or args.bootstrap_samples < 2:
        parser.error("Enumeration budgets must be positive and bootstrap samples at least two")
    options = {"max_orientations": args.max_orientations, "max_path_visits": args.max_path_visits,
               "metric_timeout_seconds": args.metric_timeout_seconds,
               "structural_only": args.metrics == "structural"}
    if args.pag_python:
        options["pag_python"] = str(args.pag_python.resolve())
    pag_image = args.pag_image
    if not args.pag_python and not pag_image and args.metrics == "all":
        pag_image = os.environ.get("WHYDRA_IMAGE")
        work = os.environ.get("WHYDRA_WORK")
        if not pag_image and work and (Path(work) / "worker.id").is_file():
            from cluster_layered.launch import load_prepared_image

            pag_image = load_prepared_image(Path(work))
    if pag_image:
        image = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", pag_image],
                                        text=True, timeout=15).strip()
        if not image.startswith("sha256:"):
            parser.error("Docker did not return an immutable image ID")
        options["pag_image"] = image
    runs = list(dict.fromkeys(run.resolve() for run in args.runs))
    report = collect(runs, args.data.resolve(), args.output.resolve(), options=options,
                     audit_paths=args.audit, bootstrap=Bootstrap(samples=args.bootstrap_samples))
    print(json.dumps({"attempts": len(report["attempts"]), "summary_groups": len(report["summaries"]),
                      "scaling_pairs": len(report["scaling"]), "output": str(args.output.resolve())}, indent=2))


if __name__ == "__main__":
    main()
