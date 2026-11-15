"""Apply the November 2026 paper's structural checks to one benchmark allocation."""
import argparse
import csv
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarking" / "synthetic"))
from graphs import canonical_graph, graph_hash

# Historical status function from the study's select-family.py.
def note_status(task, result, check, scratch, cache):
    raw = result['status']
    if raw == 'timeout':
        return 'timeout', result.get('error','')
    if raw == 'invalid_graph':
        return 'invalid_graph', result.get('error','')
    if raw == 'failed':
        error = result.get('error','')
        return ('rejected_cycle' if 'directed cycle' in error.lower() else 'fit_failed'), error
    if raw != 'ok':
        return raw, result.get('error','')
    graph = canonical_graph(result['graph'])
    expected_kind = 'cpdag' if task['algorithm'] in ('PC','RAI') else 'pag'
    if graph['kind'] != expected_kind or set(graph['nodes']) != set(task['nodes']):
        return 'wrong_class_or_variables', f'Expected {expected_kind} on the input variables'
    key = graph_hash(graph)
    if key not in cache:
        path=scratch/'candidate.json'
        path.write_text(json.dumps(graph))
        try:
            cache[key] = check(path)
        except Exception as exc:
            return 'audit_error', repr(exc)
    info=cache[key]
    legal=info['tetrad_legal']
    second=info['diagnostic_legal'] if expected_kind=='pag' else info['round_trip']=='exact'
    note=info.get('reason') or info.get('code','')
    if legal != second:
        return 'audit_disagreement', json.dumps(info,sort_keys=True)
    return ('pass','') if legal else ('class_rejected',note)



def audit(run, output):
    if not __debug__:
        raise RuntimeError("Run Python without -O to enable the checker’s JAR hash assertion.")
    from check_classes import validate

    manifest = json.loads((run / "manifest.json").read_text())
    tasks = manifest["tasks"]
    task_ids = {task["id"] for task in tasks}
    if len(tasks) != len(task_ids):
        raise ValueError("The manifest contains duplicate setting IDs.")
    records = {p.parent.name: p for p in (run / "settings").glob("*/record.json")}
    if unexpected := set(records) - task_ids:
        raise ValueError(f"Records absent from the manifest: {sorted(unexpected)}")
    fieldnames = (
        "setting_id", "dataset_id", "graph_seed", "fit_seed", "library", "algorithm", "workers",
        "raw_status", "captured_search_output", "structural_outcome", "structural_reason", "graph_hash",
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    cache = {}
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        scratch = Path(tmp)
        temporary_output = scratch / "audit.csv"
        with temporary_output.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fieldnames=fieldnames)
            writer.writeheader()
            for task in tasks:
                result = {}
                outcome, reason = "not_run", "No record found for this planned setting"
                if path := records.get(task["id"]):
                    record = json.loads(path.read_text())
                    if record["task"] != task:
                        raise ValueError(f"Record disagrees with the manifest: {task['id']}")
                    result = record["result"]
                    outcome, reason = note_status(task, result, validate, scratch, cache)
                writer.writerow(dict(
                    setting_id=task["id"], dataset_id=task["dataset_id"], graph_seed=task["graph_seed"],
                    fit_seed=task["seed"], library=task["library"], algorithm=task["algorithm"],
                    workers=task["n_jobs"], raw_status=result.get("status", ""),
                    captured_search_output=bool(result.get("graph") or result.get("native_evidence")),
                    structural_outcome=outcome, structural_reason=reason, graph_hash=result.get("graph_hash", ""),
                ))
        temporary_output.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="Run directory containing manifest.json and settings/")
    parser.add_argument("--output", type=Path, required=True, help="Destination audit CSV")
    args = parser.parse_args()
    audit(args.run, args.output)
