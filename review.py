#!/usr/bin/env python3
"""Recompute the combined demo-paper figure from the archived per-attempt records."""
import argparse
import csv
import hashlib
import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from statistics import median

DATA = Path(__file__).resolve().parent / "studies" / "2026-11-classical-cpu" / "data"
# Original figure archive and the two portable tables from the six-graph audit.
ARCHIVED_SHA256 = {
    "stage1/all-settings.csv": "a81ad870bf28ae81be7b82e0c4548166dbf79a458477df10cd24a68607f1ba6a",
    "seed0-exploratory/seed0-attempts.csv": "40bf50e576d99130622669ae1209450731749de145327df60648e96479da8a0f",
    "seed0-exploratory/seed0-primary-pairs.csv": "b6c92863bade374fa14ef92f0982bc7c3c6fb3f1b123528882a58759972225e9",
}
# Transcribed from the published figure labels, in display order.
FIG1 = {
    ("PC", "causal-learn"): (12, 11.07, 2.47),
    ("PC", "andrey"): (10, 2.33, 1.91),
    ("RFCI", "pcalg"): (11, 2.25, 1.99),
    ("RFCI", "tetrad"): (4, 5.59, 3.65),
    ("FCI", "causal-learn"): (6, 6.66, 2.23),
    ("FCI+", "pcalg"): (4, 3.22, 2.02),
}
FIG2 = {
    (10, "PC", "andrey"): (6, 2.99),
    (10, "PC", "causal-learn"): (1, 11.23),
    (10, "RFCI", "pcalg"): (6, 1.50),
    (10, "FCI", "causal-learn"): (1, 5.98),
    (10, "FCI+", "pcalg"): (1, 1.50),
    (20, "PC", "andrey"): (6, 1.63),
    (20, "PC", "causal-learn"): (1, 7.30),
    (200, "RFCI", "pcalg"): (3, 1.43),
    (500, "RFCI", "pcalg"): (3, 0.79),
}

# Independently checked coordinates and two-decimal labels for all 28 worker cells.
# Digest input is sorted [nodes, algorithm, peer, workers, wall_label, PSS_label] rows.
WORKER_CELL_SHA256 = "1f0b31ec0a6043b74d169395be68ffd5c54cfa7fc2487fba3a858449371ed15b"
WORKERS = (1, 2, 4, 8, 12, 16, 32, 64, 128)


def check(label, actual, expected):
    if actual != expected:
        raise ValueError(f"{label}: expected {expected!r}, got {actual!r}")


def time_or_memory(row, field):
    value = float(row[field])
    if not (math.isfinite(value) and value > 0):
        raise ValueError(f"Invalid {field} measurement for {row['dataset_id']}: {value}")
    return value


def paired_median(pairs, field):
    ratios = [time_or_memory(peer, field) / time_or_memory(whydra, field)
              for peer, whydra in pairs]
    return round(median(ratios), 2)


def index(rows, fields):
    result = {}
    for row in rows:
        key = tuple(row[name] for name in fields)
        if key in result:
            raise ValueError(f"Duplicate record for {key}")
        result[key] = row
    return result


def serial_figure(attempts):
    key = ("dataset_id", "algorithm", "fit_seed", "workers")
    all_runs = index(attempts, (*key, "library"))
    groups = defaultdict(list)
    datasets = set()
    for (*setting, library), peer in all_runs.items():
        if library == "whydra":
            continue
        ref = all_runs[(*setting, "whydra")]
        if (peer["outcome"] == ref["outcome"] == "pass" and peer["graph_hash"]
                and peer["graph_hash"] == ref["graph_hash"]):
            groups[peer["algorithm"], library].append((peer, ref))
            datasets.add(peer["dataset_id"])
    check("Figure 1 groups", set(groups), set(FIG1))
    rows = []
    for (algo, lib), expected in FIG1.items():
        pairs = groups[algo, lib]
        wall = paired_median(pairs, "wall_seconds")
        memory = paired_median(pairs, "peak_tree_pss_bytes")
        check(f"Figure 1 {algo}/{lib}", (len(pairs), wall, memory), expected)
        rows.append(dict(algorithm=algo, peer=lib, pairs=len(pairs), time_ratio=wall, memory_ratio=memory))
    pairs = [pair for group in groups.values() for pair in group]
    counts = dict(
        attempts=len(attempts), datasets=len({r["dataset_id"] for r in attempts}),
        identical_valid_pairs=len(pairs), inputs_with_pairs=len(datasets),
        whydra_faster=sum(float(p["wall_seconds"]) > float(w["wall_seconds"]) for p, w in pairs),
        whydra_lower_memory=sum(int(p["peak_tree_pss_bytes"]) > int(w["peak_tree_pss_bytes"]) for p, w in pairs),
    )
    check("Figure 1 coverage", tuple(counts.values()), (550, 25, 47, 15, 47, 47))
    return dict(counts, rows=rows)


def worker_cells(groups, planned_keys):
    cells = []
    payload = []
    coordinates = set()
    memory_wins = 0
    crossovers = 0
    for (nodes, algo, lib), pairs in sorted(groups.items()):
        for peer, ref in sorted(pairs, key=lambda pair: int(pair[0]["workers"])):
            worker = int(ref["workers"])
            coordinate = (nodes, algo, lib, worker)
            if coordinate in coordinates:
                raise ValueError(f"Duplicate worker cell: {coordinate}")
            coordinates.add(coordinate)
            wall = time_or_memory(peer, "wall_seconds") / time_or_memory(ref, "wall_seconds")
            pss = time_or_memory(peer, "peak_tree_pss_bytes") / time_or_memory(ref, "peak_tree_pss_bytes")
            payload.append([nodes, algo, lib, worker, f"{wall:.2f}", f"{pss:.2f}"])
            cells.append(dict(nodes=nodes, algorithm=algo, peer=lib, workers=worker,
                              time_ratio=round(wall, 2), memory_ratio=round(pss, 2)))
            memory_wins += pss > 1
            crossovers += (wall > 1) != (pss > 1)
    digest = hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()
    check("Worker cell coordinates and 56 displayed ratios", digest, WORKER_CELL_SHA256)
    expected_coordinates = {key for key in planned_keys if key[:3] in groups}
    check("Planned cells for displayed rows", coordinates, expected_coordinates)
    check("Worker memory wins", memory_wins, 19)
    check("Worker time/memory crossovers", crossovers, 6)
    return dict(cells=cells, worker_columns=list(WORKERS),
                whydra_lower_memory=memory_wins, time_memory_crossovers=crossovers,
                unscheduled_cells=len(groups)*len(WORKERS)-len(cells))


def worker_figure(attempts, plan):
    by_id = index(attempts, ("setting_id",))
    pairs = index(plan, ("peer_id", "whydra_id"))
    match_fields = ("dataset_id", "graph_seed", "fit_seed", "algorithm", "workers", "machine_vcpus")
    groups = defaultdict(list)
    screened = 0
    gaps = []
    planned_keys = set()
    for (peer_id, whydra_id), planned in pairs.items():
        peer, ref = by_id[(peer_id,)], by_id[(whydra_id,)]
        check("Whydra reference", ref["library"], "whydra")
        if peer["library"] == "whydra":
            raise ValueError(f"Self-comparison in the plan for {peer_id}")
        check(f"Same setting for {peer_id}",
              tuple(peer[k] for k in match_fields), tuple(ref[k] for k in match_fields))
        check("Unrestricted worker profile", (peer["conditioning_depth"], ref["conditioning_depth"]),
              ("unrestricted", "unrestricted"))
        coordinate = (int(ref["nodes"]), ref["algorithm"], peer["library"], int(ref["workers"]))
        if coordinate in planned_keys:
            raise ValueError(f"Duplicate planned worker coordinate: {coordinate}")
        planned_keys.add(coordinate)
        eligible = all(r["structural_outcome"] == "passed" and r["matches_reference_graph"] == "True"
                       for r in (ref, peer))
        check(f"Audit eligibility for {peer_id}", str(eligible), planned["eligible_pair"])
        if eligible:
            screened += 1
            if ref["graph_hash"] and peer["graph_hash"] == ref["graph_hash"]:
                groups[int(ref["nodes"]), ref["algorithm"], peer["library"]].append((peer, ref))
                gaps.append(time_or_memory(peer, "wall_seconds") - time_or_memory(ref, "wall_seconds"))
    check("Figure 2 groups", set(groups), set(FIG2))
    rows = []
    for (nodes, algo, lib), expected in FIG2.items():
        matching = groups[nodes, algo, lib]
        ratio = paired_median(matching, "wall_seconds")
        check(f"Figure 2 {nodes}/{algo}/{lib}", (len(matching), ratio), expected)
        rows.append(dict(nodes=nodes, algorithm=algo, peer=lib, pairs=len(matching), time_ratio=ratio))
    sizes = {int(r["nodes"]) for r in attempts}
    missing = sorted(sizes - {x[0] for x in groups})
    counts = dict(attempts=len(attempts), planned_pairs=len(plan), valid_reference_pairs=screened,
                  identical_valid_pairs=len(gaps), whydra_faster=sum(gap > 0 for gap in gaps),
                  within_half_second=sum(abs(gap) <= 0.5 for gap in gaps),
                  no_identical_pair_at_nodes=missing)
    check("Figure 2 coverage", tuple(counts.values()), (666, 333, 90, 28, 25, 3, [50, 100]))
    return dict(counts, rows=rows, **worker_cells(groups, planned_keys))


def verify(data):
    tables = {}
    for relative, expected in ARCHIVED_SHA256.items():
        path = data / relative
        check(f"Archived SHA-256 for {relative}", hashlib.sha256(path.read_bytes()).hexdigest(), expected)
        with path.open(encoding="utf-8", newline="") as stream:
            tables[relative] = list(csv.DictReader(stream))
    return {
        "verified": True, "unit": "paired peer / Whydra ratio",
        "time": "fresh-worker end-to-end wall_seconds", "memory": "sampled process-tree peak PSS",
        "figure_1": serial_figure(tables["stage1/all-settings.csv"]),
        "figure_2": worker_figure(tables["seed0-exploratory/seed0-attempts.csv"],
                                  tables["seed0-exploratory/seed0-primary-pairs.csv"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Include all numeric rows in a machine-readable report")
    args = parser.parse_args()
    try:
        result = verify(DATA)
    except (OSError, ValueError, KeyError, csv.Error) as error:
        print(f"Benchmark verification failed: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        a, b = result["figure_1"], result["figure_2"]
        print("Verified 68 plotted ratios in the combined figure and the 9 earlier worker medians. "
              "All 3 archive table checksums matched.")
        print(f"Single-worker panels: {a['attempts']} attempts on {a['datasets']} inputs; {a['identical_valid_pairs']} "
              f"identical valid pairs on {a['inputs_with_pairs']} inputs. Whydra finished sooner in "
              f"{a['whydra_faster']}/47 and used less sampled peak PSS in {a['whydra_lower_memory']}/47.")
        print(f"Worker-sweep panels: {b['planned_pairs']} planned pairs, {b['valid_reference_pairs']} screened, "
              f"{b['identical_valid_pairs']} identical valid pairs. Whydra finished sooner in "
              f"{b['whydra_faster']}/28 and used less sampled peak PSS in {b['whydra_lower_memory']}/28. "
              f"{b['within_half_second']} elapsed gaps were within 0.5 s. "
              "No qualifying pairs at 50 or 100 nodes.")
        print(f"All {b['unscheduled_cells']} empty cells within the nine displayed worker rows were "
              "unscheduled. Six cells favor Whydra in time and its peer in memory.")
        print("Time ratios use fresh-worker elapsed time. Each worker count reused the graph for its size. "
              "Run with --json for per-worker cells and the original per-row summaries.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
