#!/usr/bin/env python3
"""Check a reviewer replay against the same fits in the paper's archived studies."""
import argparse
import csv
import hashlib
import json
import math
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path
from statistics import median

RUNS = ("serial-pc", "first-pc", "serial-rfci", "first-andrey-8", "first-pcalg-8")
METRICS = ("wall_seconds", "fit_seconds", "peak_tree_pss_bytes")


def read_table(study, filename):
    with (study / "data" / filename).open(newline="", encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def archive_fits(study):
    lookup = {}
    for source, filename in (("serial", "stage1/all-settings.csv"),
                             ("first", "seed0-exploratory/seed0-attempts.csv")):
        for row in read_table(study, filename):
            if row.get("conditioning_depth", "unrestricted") != "unrestricted":
                continue
            key = (source, row["dataset_id"], row["algorithm"], int(row["workers"]),
                   int(row["fit_seed"]), row["library"])
            if key in lookup:
                raise ValueError(f"Duplicate historical setting: {key}")
            lookup[key] = row
    return lookup


def pinned_plan(study):
    expected = {}
    for run in RUNS:
        path = study / "design" / "reviewer" / (run + ".json")
        recipe = json.loads(path.read_bytes())
        for library, spec in recipe["libraries"].items():
            params = spec["parameters"]
            if "max_cond_vars" not in params or params["max_cond_vars"] is not None:
                raise ValueError(f"{run}: expected unrestricted conditioning depth")
            for dataset, algo, workers, seed in product(recipe["datasets"], spec["algorithms"],
                                                        recipe["jobs"], recipe["repeat_seeds"]):
                key = (run, dataset, algo, workers, seed, library)
                if key in expected:
                    raise ValueError(f"Repeated setting in the pinned plan: {key}")
                expected[key] = params
    return expected


def measurements(wall, fit, pss):
    values = {"wall_seconds": float(wall), "fit_seconds": float(fit), "peak_tree_pss_bytes": int(pss)}
    for name, value in values.items():
        if not math.isfinite(value) or value <= 0:
            raise ValueError(f"invalid {name}={value}")
    return values


def verify_fit(path, expected, historical, seen):
    record = json.loads(path.read_bytes())
    task, result = record["task"], record["result"]
    run = path.parents[2].name
    key = (run, task["dataset_id"], task["algorithm"], task["n_jobs"], task["seed"], task["library"])
    if key not in expected:
        raise ValueError(f"unexpected setting {key}")
    if key in seen:
        raise ValueError(f"duplicate setting {key}")
    seen.add(key)
    if result.get("status") != "ok":
        raise ValueError(f"failed fit {key}: status={result.get('status')!r}")
    if task["parameters"] != expected[key]:
        raise ValueError(f"{key}: local search parameters differ from pinned recipe")
    original = historical[(run.split("-")[0], *key[1:])]
    if int(original["graph_seed"]) != task["graph_seed"]:
        raise ValueError(f"{key}: graph seed differs from original")
    if (original.get("outcome", original.get("structural_outcome")) not in ("pass", "passed")
            or original.get("matches_reference_graph", "True") != "True"):
        raise ValueError(f"{key}: historical graph did not qualify")
    # The runner stores the graph in canonical form. Hash it like graphs.graph_hash.
    encoded = json.dumps(result["graph"], sort_keys=True, separators=(",", ":")).encode()
    digest = hashlib.sha256(encoded).hexdigest()
    if digest != result["graph_hash"] or digest != original["graph_hash"]:
        raise ValueError(f"{key}: local graph differs from its recorded or historical hash")
    peak = result["resources"]["sampled_peak_tree"]["pss_bytes"]
    local = measurements(result["wall_seconds"], result["fit_seconds"], peak)
    archived = measurements(*(original[name] for name in METRICS))
    return key, {"local": local, "original": archived, "graph_sha256": digest}


def summarize_pairs(pairs):
    summary = {}
    for source in ("local", "original"):
        stats = {}
        for metric in METRICS:
            ratios = [r["peer_measurements"][source][metric] / r["whydra_measurements"][source][metric]
                      for r in pairs]
            stats[metric] = {
                "median_peer_over_whydra": median(ratios),
                "whydra_lower": sum(x > 1 for x in ratios),
                "equal": sum(x == 1 for x in ratios),
            }
        summary[source] = stats
    return summary


def report(study, runs):
    expected = pinned_plan(study)
    historical = archive_fits(study)
    seen = set()
    valid = {}
    errors = []
    for path in sorted(runs.glob("*/settings/*/record.json")):
        try:
            key, data = verify_fit(path, expected, historical, seen)
            valid[key] = data
        except (KeyError, OSError, TypeError, ValueError, OverflowError) as exc:
            errors.append(f"{path.relative_to(runs)}: {exc}")
    for key in sorted(set(expected) - seen):
        errors.append(f"missing setting {key}")
    groups = defaultdict(list)
    for key, value in valid.items():
        run, dataset, algorithm, workers, seed, peer = key
        if peer == "whydra":
            continue
        ref = valid.get((*key[:-1], "whydra"))
        if ref is None:
            continue
        if value["graph_sha256"] != ref["graph_sha256"]:
            errors.append(f"{key}: peer and Whydra produced different graphs")
            continue
        groups[run, algorithm, peer, workers].append(dict(dataset_id=dataset, fit_seed=seed,
             peer_measurements=value, whydra_measurements=ref))
    summaries = []
    for (run, algorithm, peer, workers), pairs in sorted(groups.items()):
        pairs.sort(key=lambda pair: (pair["dataset_id"], pair["fit_seed"]))
        summaries.append(dict(recipe=run, algorithm=algorithm, peer=peer, workers=workers,
                              paired_inputs=len(pairs), **summarize_pairs(pairs), pairs=pairs))
    return dict(verified=not errors, planned_fits=len(expected), verified_fits=len(valid),
                paired_inputs=sum(len(pairs) for pairs in groups.values()),
                ratio="peer / Whydra on the same inputs and requested worker counts",
                groups=summaries, errors=errors)


def show(result):
    print(f"{result['verified_fits']}/{result['planned_fits']} fits reproduced their archived valid graph; "
          f"{result['paired_inputs']} paired comparisons.")
    print("Median peer/Whydra ratios, local / original on the same inputs:")
    for g in result["groups"]:
        fields = []
        for metric, label in zip(METRICS, ("wall", "fit", "peak PSS")):
            local, original = g["local"][metric], g["original"][metric]
            fields.append(f"{label} {local['median_peer_over_whydra']:.2f}/{original['median_peer_over_whydra']:.2f}")
        unit = "pair" if g["paired_inputs"] == 1 else "pairs"
        print(f"  {g['recipe']} ({g['paired_inputs']} {unit}): {', '.join(fields)}. "
              f"Whydra faster end-to-end in {g['local']['wall_seconds']['whydra_lower']}/{g['paired_inputs']} locally.")
    for message in result["errors"]:
        print(message, file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path, help="Directory containing the five named reviewer run directories")
    parser.add_argument("--study", type=Path, default=Path(__file__).resolve().parents[1],
                        help="Study directory holding data/ and design/reviewer/")
    parser.add_argument("--json", action="store_true", help="Print group summaries and per-fit measurements")
    args = parser.parse_args()
    try:
        result = report(args.study, args.runs)
    except (OSError, KeyError, ValueError, TypeError, csv.Error) as exc:
        result = {"verified": False, "errors": [str(exc)]}
    if args.json:
        print(json.dumps(result, indent=2))
    elif "planned_fits" in result:
        show(result)
    else:
        print("Replay verification failed: " + str(result["errors"][0]), file=sys.stderr)
    return 0 if result["verified"] else 1


if __name__ == "__main__":
    sys.exit(main())
