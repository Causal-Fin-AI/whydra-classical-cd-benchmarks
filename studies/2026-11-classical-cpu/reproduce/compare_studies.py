"""Print the evidence for the November CPU study comparison. Requires Python 3 only."""
import argparse
import csv
from collections import Counter
from pathlib import Path
from statistics import median


def read(path):
    with path.open(newline="") as source:
        return list(csv.DictReader(source))


def identical_valid(whydra, peer, audit_column, passing):
    return (whydra[audit_column] == passing and peer[audit_column] == passing
            and bool(whydra["graph_hash"]) and whydra["graph_hash"] == peer["graph_hash"])


def wins(pairs, clock):
    return sum(float(w[clock]) < float(p[clock]) for w, p in pairs)


def pilot_coverage(fits, plan):
    print("Pilot paired results: Whydra strictly faster / timed comparisons; ties count as neither.")
    print("nodes  planned  filter              timed   outer-wins  wall-wins  fit-wins")
    for size in [10, 20, 50, 100, 200, 500, None]:
        chosen = [(r, fits[r["whydra_id"]], fits[r["peer_id"]]) for r in plan
                  if size is None or int(fits[r["whydra_id"]]["nodes"]) == size]
        timed = [(w, p) for r, w, p in chosen if r["both_fit_times"] == "True"]
        screened = [(w, p) for r, w, p in chosen if r["eligible_pair"] == "True"]
        identical = [(w, p) for w, p in screened
                     if identical_valid(w, p, "structural_outcome", "passed")]
        groups = [("timed", timed), ("screened", screened), ("identical-valid", identical)]
        for label, pairs in groups:
            print(f"{str(size or 'all'):>5}  {len(chosen):7}  {label:17} {len(pairs):5}"
                  f" {wins(pairs, 'total_seconds'):11} {wins(pairs, 'wall_seconds'):10}"
                  f" {wins(pairs, 'fit_seconds'):9}")
        if size is None:
            tiny_durations(groups)


def tiny_durations(groups):
    print("Tiny durations in the pilot; each pair may reuse an input or a Whydra fit.")
    for label, pairs in groups:
        for clock in ["total_seconds", "wall_seconds", "fit_seconds"]:
            times = [(float(w[clock]), float(p[clock])) for w, p in pairs]
            either = sum(min(w, p) < .5 for w, p in times)
            both = sum(max(w, p) < .5 for w, p in times)
            close = sum(abs(w - p) < .5 for w, p in times)
            print(f"  {label} {clock}, n={len(times)}: either <0.5s={either}; "
                  f"both <0.5s={both}; gap <0.5s={close}")


def peers_at_32(title, rows, audit_column, passing):
    print(f"\n{title}: 500-node, 32-worker PC and RFCI. Medians in seconds over timed pairs.")
    print("algorithm peer         attempted timed both-valid identical   wall W/P (W wins)   fit W/P (W wins)")
    for algorithm in ["PC", "RFCI"]:
        selected = [r for r in rows if r["algorithm"] == algorithm and r["workers"] == "32"]
        whydra = {r["dataset_id"]: r for r in selected if r["library"] == "whydra"}
        for peer in sorted({r["library"] for r in selected} - {"whydra"}):
            pairs = [(whydra[r["dataset_id"]], r) for r in selected if r["library"] == peer]
            timed = [(w, p) for w, p in pairs if w["fit_seconds"] and p["fit_seconds"]]
            valid = sum(w[audit_column] == p[audit_column] == passing for w, p in timed)
            same = sum(identical_valid(w, p, audit_column, passing) for w, p in timed)
            line = f"{algorithm:9} {peer:12} {len(pairs):8} {len(timed):5} {valid:10} {same:9}"
            for clock in ["wall_seconds", "fit_seconds"]:
                if timed:
                    wtime = median(float(w[clock]) for w, _ in timed)
                    ptime = median(float(p[clock]) for _, p in timed)
                    line += f"    {wtime:.2f}/{ptime:.2f} ({wins(timed, clock)})"
                else:
                    line += "    --"
            print(line)


def scaling(pilot, followup):
    print("\nPilot Whydra PC, one mixed graph per size; first and last requests. "
          "Speedup = first duration / last duration.")
    print("nodes requests    backend first/last      wall seconds (speedup)        fit seconds (speedup)")
    for size in sorted({int(r["nodes"]) for r in pilot}):
        pc = sorted((r for r in pilot if r["library"] == "whydra" and r["algorithm"] == "PC"
                     and int(r["nodes"]) == size and r["conditioning_depth"] == "unrestricted"),
                    key=lambda r: int(r["workers"]))
        first, last = pc[0], pc[-1]
        line = (f"{size:5} {first['workers']:>3}/{last['workers']:<5}  "
                f"{first['reported_backend']}/{last['reported_backend']:<10}")
        for clock in ["wall_seconds", "fit_seconds"]:
            a, b = float(first[clock]), float(last[clock])
            line += f"   {a:.3f}/{b:.3f} ({a / b:.3f}x)"
        print(line)

    print("\nLayered PC: median within-graph speedup from 8 to 32 workers on the same allocation.")
    selected = [r for r in followup if r["algorithm"] == "PC" and r["captured_search_output"] == "True"]
    ref = {(r["job"], r["dataset_id"], r["library"]): r for r in selected if r["workers"] == "8"}
    for lib in sorted({r["library"] for r in selected}):
        pairs = [(ref[r["job"], r["dataset_id"], lib], r) for r in selected
                 if r["primary"] == "True" and r["workers"] == "32" and r["library"] == lib]
        if pairs:
            msg = f"  {lib}, {len(pairs)} input(s)"
            for clock in ["wall_seconds", "fit_seconds"]:
                ratios = [float(a[clock]) / float(b[clock]) for a, b in pairs]
                msg += f"; {clock} {median(ratios):.3f}x"
            print(msg)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("study", type=Path, help="Study directory containing the data subdirectory")
    data = parser.parse_args().study / "data"
    pilot = read(data / "seed0-exploratory" / "seed0-attempts.csv")
    plan = read(data / "seed0-exploratory" / "seed0-primary-pairs.csv")
    serial = read(data / "stage1" / "all-settings.csv")
    followup = read(data / "scaling-results" / "attempts.csv")
    fits = {r["setting_id"]: r for r in pilot}
    if len(fits) != len(pilot):
        raise ValueError("Repeated setting ID in the pilot data")
    print(f"Pilot: {len(pilot)} settings, {len(plan)} planned peer comparisons.")
    pilot_coverage(fits, plan)
    for family in sorted({r["family"] for r in serial}):
        outcomes = Counter(r["outcome"] for r in serial if r["family"] == family)
        print(f"100-node {family}: {outcomes['pass']}/{sum(outcomes.values())} structural passes; {dict(outcomes)}")
    primary = [r for r in followup if r["primary"] == "True"]
    outcomes = Counter(r["structural_outcome"] for r in primary)
    print(f"Layered 500-node: {len(primary)} distinct settings, {dict(outcomes)}.")
    # The archived plan excludes diagnostic protocols and the depth-limited wrapper.
    comparable_ids = {r[key] for r in plan for key in ("peer_id", "whydra_id")}
    pilot_500 = [r for r in pilot if r["nodes"] == "500" and r["setting_id"] in comparable_ids]
    peers_at_32("Mixed pilot", pilot_500, "structural_outcome", "passed")
    peers_at_32("Layered follow-up", primary, "structural_outcome", "pass")
    scaling(pilot, followup)


if __name__ == "__main__":
    main()
