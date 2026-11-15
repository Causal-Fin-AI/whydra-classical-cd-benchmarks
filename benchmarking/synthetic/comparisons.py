"""Pair competitor timings with Whydra only when the study settings agree."""

import csv
import json
from collections import defaultdict

from common import digest


def paired_comparisons(rows, tasks):
    """All rows share one study manifest, so dataset IDs specify the same verified bytes."""
    def key(task):
        params = task["parameters"]
        return (task["algorithm"], task["dataset_id"], task["seed"], task["n_jobs"], digest(task["limits"]),
                params.get("alpha", .05), params.get("ci_test", "fisherz"), params.get("max_cond_vars"),
                params.get("max_path_length"), params.get("ges_max_operator_set"), task.get("reference_workers", 1))

    references = defaultdict(list)
    for row in rows:
        if row["library"] == "whydra":
            references[key(tasks[row["id"]])].append(row)
    for row in rows:
        if row["library"] == "whydra":
            continue
        task = tasks[row["id"]]
        params = task["parameters"]
        refs = references[key(task)]
        ref = refs[0] if len(refs) == 1 else {}
        reference_workers = task.get("reference_workers", 1)
        graph_flag = "matches_one_worker" if reference_workers == 1 else "matches_reference_workers"
        reason = ""
        if row["library"] == "dodiscover" or not row["scientific_valid"]:
            reason = "diagnostic CI"
        elif params.get("ci_test", "fisherz") != "fisherz":
            reason = "different CI test"
        elif not ref:
            reason = "no unique Whydra reference with equal settings"
        elif not ref["scientific_valid"]:
            reason = "invalid Whydra reference"
        elif params.get("penalty_discount", 1) != 1 or params.get("selection_bias") is False or params.get("batch_size") is not None:
            reason = "different score, selection or within-depth search setting"
        elif ref["status"] != "ok" or row["status"] != "ok":
            reason = "incomplete pair"
        elif row["accuracy_status"] != "ok" or ref["accuracy_status"] != "ok":
            reason = "missing graph metrics"
        elif row.get(graph_flag) is not True or ref.get(graph_flag) is not True:
            reason = ("missing or different one-worker graph" if reference_workers == 1
                      else f"missing or different {reference_workers}-worker reference graph")
        variant = ""
        if row["library"] == "andrey" and row["algorithm"] in {"FCI", "CFCI", "GFCI"}:
            variant = "native possible-d-separation search variant"
        if row["library"] == "bnlearn-python":
            variant = "public PC also scores the estimated DAG"
        result = {k: row[k] for k in ("id", "library", "algorithm", "dataset_id", "seed", "n_jobs", "status")}
        matched_label = "matched" if reference_workers == 1 else f"matched against own {reference_workers}-worker graphs"
        result.update(ci_test=params.get("ci_test", "fisherz"), alpha=params.get("alpha", .05),
                      max_cond_vars=params.get("max_cond_vars"), whydra_id=ref.get("id"),
                      whydra_status=ref.get("status"), comparison=reason or variant or matched_label,
                      peer_fit_seconds=row["fit_seconds"], whydra_fit_seconds=ref.get("fit_seconds"),
                      peer_total_seconds=row["total_seconds"], whydra_total_seconds=ref.get("total_seconds"),
                      peer_skeleton_f1=row["skeleton_f1"], whydra_skeleton_f1=ref.get("skeleton_f1"),
                      peer_endpoint_shd=row["endpoint_shd"], whydra_endpoint_shd=ref.get("endpoint_shd"),
                      peer_over_whydra_fit=None, peer_over_whydra_total=None)
        result.update(reference_workers=reference_workers, graph_reference=f"own {reference_workers}-worker graph",
                      peer_matches_reference_workers=row.get(graph_flag), whydra_matches_reference_workers=ref.get(graph_flag))
        if not reason and not variant:
            result["peer_over_whydra_fit"] = row["fit_seconds"] / ref["fit_seconds"]
        if not reason and (not variant or row["library"] == "bnlearn-python"):
            if row["total_seconds"] and ref["total_seconds"]:
                result["peer_over_whydra_total"] = row["total_seconds"] / ref["total_seconds"]
        yield result


def write_comparisons(output, rows, records):
    path = output / "manifest.json"
    tasks = {t["id"]: t for t in json.loads(path.read_text()).get("tasks", [])} if path.exists() else {}
    tasks.update((r["task"]["id"], r["task"]) for r in records)
    comparisons = list(paired_comparisons(rows, tasks))
    if comparisons:
        with (output / "comparisons.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(comparisons[0]))
            writer.writeheader()
            writer.writerows(comparisons)
    # Primary figure uses only unbounded, scientifically comparable pairs.
    return {value for row in comparisons if row["comparison"] == "matched" and row["max_cond_vars"] is None
            for value in (row["id"], row["whydra_id"])}
