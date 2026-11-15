"""Build compact figures and tables from saved results, without rerunning fits."""

import argparse
import csv
import html
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from common import atomic_json, profile_hash
from comparisons import write_comparisons


def reference_key(task):
    # Explicit reference protocols must not borrow baselines from a different task protocol.
    return (task["library"], task["algorithm"], task["dataset_id"], task["seed"],
            profile_hash(task), task.get("reference_workers", 1))


def positive_ratio(reference, current):
    if (type(reference) in (int, float) and type(current) in (int, float)
            and math.isfinite(reference) and math.isfinite(current) and reference > 0 and current > 0):
        return reference / current
    return None


def rows_from_records(records, planned=()):
    if planned:
        saved = {record["task"]["id"] for record in records}
        records = [*records, *({"task": task, "result": {"status": "not_run"}}
                              for task in planned if task["id"] not in saved)]
    baseline = {}
    declared_baselines = defaultdict(list)
    for record in records:
        task, result = record["task"], record["result"]
        key = reference_key(task)
        if task["n_jobs"] == 1 and result["status"] == "ok":
            baseline[key] = result
        if task["n_jobs"] == task.get("reference_workers", 1) and result["status"] == "ok":
            declared_baselines[key].append(result)
    rows = []
    for record in records:
        task, result = record["task"], record["result"]
        metrics = result.get("metrics", {})
        resources = result.get("resources", {})
        peak = resources.get("sampled_peak_tree", {})
        memory_peak = resources.get("cgroup", {}).get("memory.peak")
        details = result.get("details", {})
        key = reference_key(task)
        reference = baseline.get(key)
        candidates = declared_baselines.get(key, [])
        declared_reference = candidates[0] if len(candidates) == 1 else None
        row = {name: task[name] for name in ("id", "library", "algorithm", "dataset_id", "graph_seed", "seed", "family", "suite", "n_jobs")}
        row.update(variables=len(task["nodes"]), profile=profile_hash(task)[:12],
                   scientific_valid=details.get("scientific_valid", True),
                   cpu_budget=task["limits"]["cpu_budget"],
                   workers_exceed_cpu_budget=task["n_jobs"] > task["limits"]["cpu_budget"],
                   reported_backend=(details.get("execution") or {}).get("actual_backend"),
                   status=result["status"], fit_seconds=result.get("fit_seconds"),
                   wall_seconds=result.get("wall_seconds"), total_seconds=result.get("total_seconds"),
                   peak_rss_bytes=peak.get("rss_bytes"), peak_pss_bytes=peak.get("pss_bytes"),
                   peak_cgroup_memory_bytes=int(memory_peak) if memory_peak is not None else None,
                   peak_processes=peak.get("processes"), peak_threads=peak.get("threads"),
                   sampled_cpu_seconds=resources.get("sampled_cpu_seconds"),
                   accuracy_status=result.get("accuracy_status"), endpoint_shd=metrics.get("endpoint_shd"),
                   unresolved_endpoints=metrics.get("unresolved_endpoints"), graph_hash=result.get("graph_hash"),
                   undirected_edges=metrics.get("undirected_edges"),
                   speedup=None, total_speedup=None, raw_time_ratio=None,
                   matches_one_worker=None, error=result.get("error", ""))
        for metric in ("skeleton", "arrow", "tail"):
            for statistic in ("precision", "recall", "f1"):
                row[metric + "_" + statistic] = metrics.get(metric, {}).get(statistic)
        row.update(reference_workers=task.get("reference_workers", 1), matches_reference_workers=None,
                   reference_fit_seconds=declared_reference.get("fit_seconds") if declared_reference else None,
                   reference_wall_seconds=declared_reference.get("wall_seconds") if declared_reference else None,
                   reference_total_seconds=declared_reference.get("total_seconds") if declared_reference else None,
                   validated_reference_fit_ratio=None, validated_reference_wall_ratio=None,
                   validated_reference_total_ratio=None)
        if reference and result["status"] == "ok":
            row["raw_time_ratio"] = reference["fit_seconds"] / result["fit_seconds"]
            row["matches_one_worker"] = reference["graph_hash"] == result["graph_hash"]
            if row["matches_one_worker"] and row["scientific_valid"] and reference.get("details", {}).get("scientific_valid", True):
                row["speedup"] = row["raw_time_ratio"]
                if reference.get("total_seconds", 0) > 0 and result.get("total_seconds", 0) > 0:
                    row["total_speedup"] = reference["total_seconds"] / result["total_seconds"]
        if (declared_reference and result["status"] == "ok" and declared_reference.get("graph_hash")
                and result.get("graph_hash")):
            row["matches_reference_workers"] = declared_reference["graph_hash"] == result["graph_hash"]
            if (row["matches_reference_workers"] and row["scientific_valid"]
                    and declared_reference.get("details", {}).get("scientific_valid", True)):
                for scope in ("fit", "wall", "total"):
                    row[f"validated_reference_{scope}_ratio"] = positive_ratio(
                        declared_reference.get(f"{scope}_seconds"), result.get(f"{scope}_seconds"))
        rows.append(row)
    return rows


def summarize(rows):
    """Bootstrap independent datasets, never treat timing repeats as new graphs."""
    import numpy as np

    grouped = defaultdict(list)
    fields = ("library", "algorithm", "profile", "suite", "family", "variables", "n_jobs")
    for row in rows:
        grouped[tuple(row[k] for k in fields)].append(row)
    output = []
    rng = np.random.default_rng(20261106)
    for key, group in sorted(grouped.items()):
        item = dict(zip(fields, key), planned=len(group), attempted=sum(r["status"] != "not_run" for r in group),
                    statuses=dict(Counter(r["status"] for r in group)))
        for metric in ("fit_seconds", "speedup", "wall_seconds", "total_seconds", "total_speedup",
                       "peak_cgroup_memory_bytes", "skeleton_f1", "arrow_precision", "arrow_recall", "endpoint_shd"):
            datasets = defaultdict(list)
            for row in group:
                if row["status"] == "ok" and row[metric] is not None:
                    datasets[row["dataset_id"]].append(row[metric])
            values = np.asarray([np.median(v) for v in datasets.values()], dtype=float)
            statistics = dict(datasets=len(values), median=float(np.median(values)) if len(values) else None, low=None, high=None)
            if len(values) >= 3:
                estimates = np.median(rng.choice(values, size=(5000, len(values)), replace=True), axis=1)
                statistics.update(low=float(np.quantile(estimates, .025)), high=float(np.quantile(estimates, .975)))
            statistics["eligible_datasets"] = len({row["dataset_id"] for row in group})
            item[metric] = statistics
        item["worker_disagreements"] = sum(r["matches_one_worker"] is False for r in group)
        output.append(item)
    return output


def write_report(output, records=None):
    output = Path(output)
    if records is None:
        records = [json.loads(path.read_text()) for path in sorted((output / "settings").glob("*/record.json"))]
    manifest = output / "manifest.json"
    planned = json.loads(manifest.read_text()).get("tasks", []) if manifest.is_file() else []
    rows = rows_from_records(records, planned)
    summaries = summarize(rows)
    atomic_json(output / "summary.json", dict(groups=summaries, confidence=.95, bootstrap_seed=20261106,
                    method="Median per dataset across timing repeats; median across independent datasets; percentile bootstrap. "
                           "Only completed fits contribute values; coverage and missing baselines are reported separately."))
    if rows:
        with (output / "results.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    primary_ids = write_comparisons(output, rows, records)
    figures = output / "figures"
    figures.mkdir(exist_ok=True)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    algorithms = sorted({row["algorithm"] for row in rows})
    captions = {}
    for record in records:
        task = record["task"]
        params = task["parameters"]
        depth = params.get("max_cond_vars")
        captions[profile_hash(task)[:12]] = f"{params.get('ci_test', 'fisherz')} " + ("uncapped" if depth is None else f"depth {depth}")
    if algorithms:
        composite, axes = plt.subplots(len(algorithms), 2, figsize=(12, max(3, len(algorithms) * 2.6)), squeeze=False)
        for index, algorithm in enumerate(algorithms):
            single, pair = plt.subplots(1, 2, figsize=(11, 3.5))
            groups = defaultdict(list)
            for group in summaries:
                if group["algorithm"] == algorithm:
                    groups[group["library"], group["profile"], group["suite"], group["family"], group["variables"]].append(group)
            for name, group in groups.items():
                group.sort(key=lambda item: item["n_jobs"])
                diagnostic = any(r["library"] == name[0] and not r["scientific_valid"] for r in rows)
                note = " (CI check failed)" if diagnostic else " (depth 5; extra scoring)" if name[0] == "bnlearn-python" else ""
                label = f"{name[0]}{note} · {name[3]} · {name[4]} nodes · {captions.get(name[1], name[1])}"
                for column, metric in enumerate(("fit_seconds", "speedup")):
                    values = [g for g in group if g[metric]["median"] is not None]
                    if not values:
                        continue
                    x, y = [g["n_jobs"] for g in values], [g[metric]["median"] for g in values]
                    for axis in (pair[column], axes[index, column]):
                        line, = axis.plot(x, y, "o-", label=label, markersize=3)
                        if all(g[metric]["low"] is not None for g in values):
                            axis.fill_between(x, [g[metric]["low"] for g in values], [g[metric]["high"] for g in values],
                                              alpha=.12, color=line.get_color())
            for pair_axes in (pair, axes[index]):
                for column, axis in enumerate(pair_axes):
                    axis.set(xlabel="Requested workers", ylabel="Fit time (seconds)" if column == 0 else "Speedup vs own 1 worker",
                             title=algorithm)
                    axis.grid(alpha=.2)
                    if column == 1:
                        axis.axhline(1, color="grey", linewidth=.8)
                    handles, _ = axis.get_legend_handles_labels()
                    if handles:
                        axis.legend(fontsize=6)
            single.suptitle("Completed fits; speedups require identical graphs; see coverage.csv")
            single.tight_layout()
            name = algorithm.lower().replace("+", "plus")
            for extension in ("png", "pdf"):
                single.savefig(figures / f"{name}.{extension}", dpi=150)
            plt.close(single)
        composite.tight_layout()
        composite.savefig(figures / "overview.png", dpi=150)
        composite.savefig(figures / "overview.pdf")
        plt.close(composite)
    coverage = []
    for group in summaries:
        coverage.append({key: group[key] for key in ("library", "algorithm", "profile", "suite", "family", "variables", "n_jobs")}
                        | {"eligible_datasets": group["fit_seconds"]["eligible_datasets"],
                           "completed_datasets": group["fit_seconds"]["datasets"],
                           "paired_equal_graph_datasets": group["speedup"]["datasets"],
                           "worker_disagreements": group["worker_disagreements"]})
    if coverage:
        with (output / "coverage.csv").open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(coverage[0]))
            writer.writeheader()
            writer.writerows(coverage)
    # Completion is shown beside timing so failed workloads cannot disappear.
    by_library = defaultdict(Counter)
    for row in rows:
        by_library[row["library"]][row["status"]] += 1
    if by_library:
        figure, axis = plt.subplots(figsize=(10, max(3, len(by_library) * .4)))
        names = sorted(by_library)
        left = [0] * len(names)
        for status in sorted({row["status"] for row in rows}):
            values = [by_library[name][status] for name in names]
            axis.barh(names, values, left=left, label=status)
            left = [a + b for a, b in zip(left, values)]
        axis.set(xlabel="Experiments", title="Completion, including every failed setting")
        axis.legend(fontsize=8)
        figure.tight_layout()
        figure.savefig(figures / "completion.png", dpi=150)
        plt.close(figure)
    if primary_ids:
        figure, axes = plt.subplots(1, 2, figsize=(11, 4))
        for algorithm in algorithms:
            points = [row for row in rows if row["algorithm"] == algorithm and row["id"] in primary_ids]
            for axis, metric, title in zip(axes, ("skeleton_f1", "arrow_precision"), ("Edge F1", "Arrowhead precision")):
                available = [row for row in points if row[metric] is not None]
                axis.scatter([row["fit_seconds"] for row in available], [row[metric] for row in available],
                             label=algorithm, alpha=.5, s=12)
                axis.set(xlabel="Fit time (seconds)", ylabel=title, xscale="log", ylim=(-.03, 1.03))
        axes[1].legend(fontsize=7)
        figure.tight_layout()
        figure.savefig(figures / "accuracy-runtime.png", dpi=150)
        plt.close(figure)
    statuses = Counter(row["status"] for row in rows)
    disagreements = sum(row["matches_one_worker"] is False for row in rows)
    body = f"<h1>Synthetic benchmark</h1><p>{len(records)} saved of {len(rows)} planned experiments. {html.escape(str(dict(statuses)))}.</p>"
    body += f"<p>Worker-count graph differences: {disagreements}. Missing baselines have no speedup.</p>"
    parallel_references = sorted({row["reference_workers"] for row in rows if row["reference_workers"] != 1})
    if parallel_references:
        body += (f"<p>Declared reference workers: {parallel_references}. In results.csv, validated_reference_fit_ratio, "
                 "validated_reference_wall_ratio and validated_reference_total_ratio report reference time divided by "
                 "requested-worker time only for equal graphs within the same library. The speedup fields and plots "
                 "continue to require a one-worker baseline.</p>")
    invalid = sorted({row["library"] for row in rows if not row["scientific_valid"]})
    if invalid:
        body += f"<p>Native CI validation failed for: {html.escape(', '.join(invalid))}. Results remain diagnostic; no validated speedup is claimed.</p>"
    body += "<p>95% intervals use independent generated datasets and are provisional with five datasets. Failed fits are not assigned their timeout as runtime.</p>"
    body += "<p><a href='results.csv'>All measurements</a> · <a href='coverage.csv'>Completed/eligible datasets</a> · <a href='summary.json'>Grouped results</a></p>"
    if (output / "comparisons.csv").exists():
        body += "<p><a href='comparisons.csv'>Cross-library pairs, eligibility and ratios</a>. A ratio above one means Whydra finished faster at the same worker count. The accuracy/runtime figure uses matched, unbounded pairs.</p>"
    for name in ("completion", "accuracy-runtime"):
        if (name != "accuracy-runtime" or primary_ids) and (figures / f"{name}.png").exists():
            body += f"<img src='figures/{name}.png' style='max-width:100%' alt='{name}'>"
    if algorithms:
        body += "<img src='figures/overview.png' style='max-width:100%' alt='Runtime and speedup by algorithm'>"
    (output / "index.html").write_text("<!doctype html><meta charset='utf-8'><title>Synthetic benchmark</title>" + body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    write_report(parser.parse_args().output)
