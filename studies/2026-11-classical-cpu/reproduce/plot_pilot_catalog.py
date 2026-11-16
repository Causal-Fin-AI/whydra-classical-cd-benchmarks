"""Draw three alternative paper figures for the archived seed-zero pilot."""
import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

SIZES = (10, 20, 50, 100, 200, 500)
TEAL = "#20796E"
RUST = "#B45C40"
PALE = "#DCE4E3"
INK = "#20393E"
GRID = "#DEE5E6"
DISPLAY = {"andrey": "Andrey", "causal-learn": "causal-learn", "pcalg": "pcalg"}
MONITOR_SECONDS = 0.5


def read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def collect(data):
    attempts = read_csv(data / "seed0-attempts.csv")
    by_id = {row["setting_id"]: row for row in attempts}
    if len(by_id) != len(attempts):
        raise ValueError("Setting IDs must be unique")
    schedule = Counter()
    directions = defaultdict(Counter)
    ratios = defaultdict(list)
    for pair in read_csv(data / "seed0-primary-pairs.csv"):
        whydra, peer = by_id[pair["whydra_id"]], by_id[pair["peer_id"]]
        size = int(whydra["nodes"])
        schedule[size] += 1
        if pair["eligible_pair"] != "True":
            continue
        for field in ("dataset_id", "graph_seed", "fit_seed", "algorithm", "workers", "machine_vcpus"):
            if peer[field] != whydra[field]:
                raise ValueError(f"Unmatched {field} in pair {pair}")
        if whydra["structural_outcome"] != "passed" or peer["structural_outcome"] != "passed":
            raise ValueError(f"Archived eligibility and structural audit disagree for {pair}")
        wtime, ptime = float(whydra["wall_seconds"]), float(peer["wall_seconds"])
        gap = ptime - wtime
        if abs(gap) <= MONITOR_SECONDS:
            result = "close"
        elif gap > 0:
            result = "whydra"
        else:
            result = "peer"
        directions[size][result] += 1
        if whydra["graph_hash"] and whydra["graph_hash"] == peer["graph_hash"]:
            ratios[size, whydra["algorithm"], peer["library"]].append(ptime / wtime)

    status = {
        "passed": "pass",
        "rejected_posthoc": "rejected",
        "rejected_during_run": "rejected",
        "timeout": "timeout",
    }
    whydra_outcomes = defaultdict(Counter)
    for row in attempts:
        if row["library"] == "whydra":
            whydra_outcomes[int(row["nodes"])][status[row["structural_outcome"]]] += 1
    return ratios, directions, schedule, whydra_outcomes


def style_axes(ax):
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, pad=5, colors=INK)
    ax.set_axisbelow(True)


def ratio_chart(groups, output):
    fig, ax = plt.subplots(figsize=(7, 3.5))
    fig.subplots_adjust(left=.375, right=.97, top=.86, bottom=.165)
    style_axes(ax)
    algorithm_order = {name: i for i, name in enumerate(("PC", "RFCI", "FCI", "FCI+"))}
    keys = sorted(groups, key=lambda k: (k[0], algorithm_order[k[1]], k[2]))
    ax.set_xscale("log", base=2)
    ax.set_xlim(.49, 22)
    ax.set_xticks([.5, 1, 2, 4, 8, 16], ["0.5×", "1×", "2×", "4×", "8×", "16×"])
    ax.minorticks_off()
    ax.grid(axis="x", color=GRID, linewidth=.6)
    ax.axvline(1, color="#738283", lw=1.6, zorder=3)
    ax.text(1, 1.035, "Whydra = 1×", transform=ax.get_xaxis_transform(), ha="center",
            fontsize=8, color="#526568", weight="bold")
    fig.text(.031, .898, "Nodes", weight="bold", fontsize=8, color=INK)
    fig.text(.109, .898, "Algorithm · peer", weight="bold", fontsize=8, color=INK)
    fig.text(.33, .898, "Pairs", weight="bold", fontsize=8, ha="right", color=INK)
    ax.set_yticks([])
    position = 0
    previous = None
    for size, algorithm, lib in keys:
        if previous is not None and size != previous:
            position += .35
        values = groups[size, algorithm, lib]
        value = median(values)
        color = TEAL if value >= 1 else RUST
        ax.barh(position, value-1, left=1, height=.53, color=color, zorder=2)
        ax.annotate(f"{value:.2f}×", (value, position), xytext=(4 if value >= 1 else -4, 0),
                    textcoords="offset points", ha="left" if value >= 1 else "right",
                    va="center", color=color, fontsize=8.5, weight="bold")
        for figure_x, label, align, bold in [
                (.031, str(size) if size != previous else "", "left", True),
                (.109, f"{algorithm} · {DISPLAY.get(lib, lib)}", "left", False),
                (.33, str(len(values)), "right", False)]:
            axes_x = (figure_x - .375) / (.97 - .375)
            ax.text(axes_x, position, label, ha=align, va="center", color=INK,
                    fontsize=8.6, weight="bold" if bold else "normal",
                    transform=ax.get_yaxis_transform(), clip_on=False)
        previous = size
        position += 1
    ax.set_ylim(position-.3, -.6)
    ax.set_xlabel("End-to-end time (peer / Whydra)", fontsize=9, labelpad=7)
    fig.savefig(output, metadata={"Title": "End-to-end time for identical valid pilot outputs"})
    plt.close(fig)


def stacked_chart(groups, series, left_labels, xlabel, output, title, empty_label=None):
    fig, ax = plt.subplots(figsize=(7, 2.95))
    fig.subplots_adjust(left=.20, right=.958, top=.81, bottom=.20)
    style_axes(ax)
    fig.legend(handles=[Patch(facecolor=color, label=label) for _, label, color, _ in series],
               loc="upper center", bbox_to_anchor=(.54, .985), ncol=len(series), frameon=False,
               fontsize=9, handlelength=1.1, columnspacing=1.6, labelcolor=INK)
    ax.set_xlim(0, 100)
    ax.set_ylim(len(SIZES)-.48, -.52)
    ax.set_xticks([0, 25, 50, 75, 100], ["0%", "25%", "50%", "75%", "100%"])
    ax.set_yticks(range(len(SIZES)), left_labels)
    ax.grid(axis="x", color=GRID, linewidth=.6)
    ax.set_xlabel(xlabel, fontsize=9, labelpad=7)
    for i, size in enumerate(SIZES):
        counts = groups[size]
        total = sum(counts.values())
        if total == 0:
            ax.text(.8, i, empty_label, va="center", color="#586D70", fontsize=8.5)
            continue
        left = 0
        for key, _, color, label_color in series:
            count = counts[key]
            if not count:
                continue
            width = 100 * count / total
            ax.barh(i, width, left=left, height=.61, color=color, linewidth=0, zorder=2)
            ax.text(left + width / 2, i, str(count), ha="center", va="center",
                    fontsize=8, weight="bold", color=label_color)
            left += width
    fig.savefig(output, metadata={"Title": title})
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family":"DejaVu Sans", "pdf.fonttype":42, "font.size":9,
                         "axes.labelcolor":INK, "axes.unicode_minus":False})
    ratios, directions, schedule, outcomes = collect(args.data_dir)
    ratio_chart(ratios, args.output_dir / "option-a-paired-times.pdf")
    eligible_labels = [f"{size} nodes  ({sum(directions[size].values())}/{schedule[size]})"
                       for size in SIZES]
    stacked_chart(directions,
                  [("whydra", "Whydra faster", TEAL, "white"),
                   ("close", "Within 0.5 s", PALE, INK),
                   ("peer", "Peer faster", RUST, "white")],
                  eligible_labels, "Share of qualifying peer comparisons",
                  args.output_dir / "option-b-pilot-wins.pdf",
                  "End-to-end time differences across pilot settings",
                  empty_label="No qualifying comparison")
    attempt_labels = [f"{size} nodes  ({sum(outcomes[size].values())})" for size in SIZES]
    stacked_chart(outcomes,
                  [("pass", "Passed", TEAL, "white"),
                   ("rejected", "Graph rejected", RUST, "white"),
                   ("timeout", "Timed out", PALE, INK)],
                  attempt_labels, "Share of Whydra attempts",
                  args.output_dir / "option-c-graph-checks.pdf",
                  "Whydra graph validation outcomes in the pilot")


if __name__ == "__main__":
    main()
