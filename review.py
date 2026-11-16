#!/usr/bin/env python3
"""Recompute the combined demo-paper figure from the archived per-attempt records."""
import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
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
SINGLE_WORKER_PEERS = {("PC", "causal-learn"), ("FCI", "causal-learn"), ("FCI+", "pcalg")}
# Sorted [nodes, algorithm, peer, Whydra workers, peer workers, wall label, PSS label].
HEATMAP_SHA256 = "825db8e59c7d3eba51f752b6d16e62c61c1b10e7c84c6c689e6039ddd9479712"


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


def heatmap_data(attempts, plan):
    """Add fixed-one-worker peer comparisons without changing the original plan."""
    by_id = index(attempts, ("setting_id",))
    roster = defaultdict(set)
    candidates = {}
    for pair in plan:
        peer, ref = by_id[(pair["peer_id"],)], by_id[(pair["whydra_id"],)]
        roster[peer["algorithm"], peer["library"]].add(int(peer["workers"]))
        key = int(ref["nodes"]), ref["algorithm"], peer["library"], int(ref["workers"])
        if key in candidates:
            raise ValueError(f"Duplicate planned heatmap candidate: {key}")
        candidates[key] = (peer, ref, False)
    check("Archived single-worker-only roster",
          {key for key, workers in roster.items() if workers == {1}}, SINGLE_WORKER_PEERS)

    whydra = index([r for r in attempts if r["library"] == "whydra"
                    and r["conditioning_depth"] == "unrestricted"],
                   ("dataset_id", "algorithm", "fit_seed", "workers"))
    peers = index([r for r in attempts if (r["algorithm"], r["library"]) in SINGLE_WORKER_PEERS
                  and r["conditioning_depth"] == "unrestricted"],
                  ("dataset_id", "algorithm", "library", "fit_seed"))
    added = 0
    for peer in peers.values():
        check("Fixed peer worker count", peer["workers"], "1")
        for workers in (2, 4, 8, 12, 16):
            ref = whydra.get((peer["dataset_id"], peer["algorithm"], peer["fit_seed"], str(workers)))
            if ref is None:
                continue
            same = ("dataset_id", "graph_seed", "fit_seed", "algorithm", "machine_vcpus",
                    "conditioning_depth", "protocol_scientific_valid")
            check("Fixed-peer graph, machine and protocol",
                  tuple(peer[f] for f in same), tuple(ref[f] for f in same))
            check("Fixed-peer scientific protocol", peer["protocol_scientific_valid"], "True")
            key = int(ref["nodes"]), ref["algorithm"], peer["library"], workers
            if key in candidates:
                raise ValueError(f"Duplicate fixed-peer heatmap candidate: {key}")
            candidates[key] = (peer, ref, True)
            added += 1

    cells, payload = [], []
    excluded = Counter()
    wins = Counter()
    for (nodes, algo, lib, workers), (peer, ref, reused) in sorted(candidates.items()):
        if not all(r["structural_outcome"] == "passed" and r["matches_reference_graph"] == "True"
                   for r in (peer, ref)):
            excluded["added_graph_checks" if reused else "original_graph_checks"] += 1
            continue
        if not ref["graph_hash"] or peer["graph_hash"] != ref["graph_hash"]:
            excluded["added_different_output" if reused else "original_different_output"] += 1
            continue
        wall = time_or_memory(peer, "wall_seconds") / time_or_memory(ref, "wall_seconds")
        pss = time_or_memory(peer, "peak_tree_pss_bytes") / time_or_memory(ref, "peak_tree_pss_bytes")
        payload.append([nodes, algo, lib, workers, int(peer["workers"]), f"{wall:.2f}", f"{pss:.2f}"])
        cells.append(dict(nodes=nodes, algorithm=algo, peer=lib, workers=workers,
                          peer_workers=int(peer["workers"]), reused_peer_baseline=reused,
                          time_ratio=round(wall, 2), memory_ratio=round(pss, 2)))
        wins["whydra_faster"] += wall > 1
        wins["whydra_lower_memory"] += pss > 1
        wins["time_memory_crossovers"] += (wall > 1) != (pss > 1)
        wins["within_half_second"] += abs(float(peer["wall_seconds"])-float(ref["wall_seconds"])) <= .5
    digest = hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()
    check("Expanded heatmap coordinates and displayed ratios", digest, HEATMAP_SHA256)
    check("Expanded candidate/eligible counts", (len(candidates), added, len(cells)), (378, 45, 48))
    check("Added ineligible pairs", (excluded["added_graph_checks"], excluded["added_different_output"]), (15, 10))
    check("Expanded wins and crossovers",
          (wins["whydra_faster"], wins["whydra_lower_memory"], wins["time_memory_crossovers"]), (45, 36, 9))
    displayed_rows = {(r["nodes"], r["algorithm"], r["peer"]) for r in cells}
    eligible_keys = {(r["nodes"], r["algorithm"], r["peer"], r["workers"]) for r in cells}
    displayed_candidates = {key for key in candidates if key[:3] in displayed_rows}
    check("Eligible and candidate cells within displayed rows", eligible_keys, displayed_candidates)
    return dict(cells=cells, worker_columns=list(WORKERS), displayed_rows=len(displayed_rows),
                candidate_pairs=len(candidates), eligible_pairs=len(cells), ineligible_pairs=sum(excluded.values()),
                additional_candidates=added, additional_eligible_pairs=sum(r["reused_peer_baseline"] for r in cells),
                ineligible_reasons=dict(excluded), **wins,
                blank_cells=len(displayed_rows)*len(WORKERS)-len(cells),
                blank_reason="No available Whydra/peer run combination for the displayed row and worker column",
                displayed_candidate_exclusions=len(displayed_candidates-eligible_keys),
                cell_sha256=digest,
                interpretation="Original matched-worker comparisons plus archived peer=1 baselines reused "
                               "against available Whydra workers; these are derived comparisons, not new fits.")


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
        "heatmap": heatmap_data(tables["seed0-exploratory/seed0-attempts.csv"],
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
        a, b, h = result["figure_1"], result["figure_2"], result["heatmap"]
        print("Verified 108 plotted ratios in the combined figure. "
              "The 3 archive table checksums and original group medians also matched.")
        print(f"Single-worker panels: {a['attempts']} attempts on {a['datasets']} inputs; {a['identical_valid_pairs']} "
              f"identical valid pairs on {a['inputs_with_pairs']} inputs. Whydra finished sooner in "
              f"{a['whydra_faster']}/47 and used less sampled peak PSS in {a['whydra_lower_memory']}/47.")
        print(f"Original matched-worker plan: {b['planned_pairs']} pairs, {b['valid_reference_pairs']} screened, "
              f"{b['identical_valid_pairs']} identical valid pairs. Whydra finished sooner in "
              f"{b['whydra_faster']}/28 and used less sampled peak PSS in {b['whydra_lower_memory']}/28.")
        print(f"Expanded heatmaps: {h['eligible_pairs']} qualifying comparisons, including "
              f"{h['additional_eligible_pairs']} extra comparisons reusing single-worker peers. "
              f"Whydra finished sooner in {h['whydra_faster']}/48 and used less peak PSS "
              f"in {h['whydra_lower_memory']}/48. These compare existing runs.")
        print(f"All {h['blank_cells']} blank cells in the displayed rows lack an available comparison. "
              f"{h['ineligible_pairs']}/{h['candidate_pairs']} candidates were excluded across the full roster.")
        print("Time ratios use fresh-worker elapsed time. Each worker count reused the graph for its size. "
              "Run with --json for heatmap cells, peer worker counts and original summaries.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
