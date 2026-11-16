"""Draw the single-worker paper figure from stage1/all-settings.csv."""

import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


# Both panels use the same order and the same matched runs.
ORDER = [("PC", "causal-learn"), ("PC", "andrey"), ("RFCI", "pcalg"),
         ("RFCI", "tetrad"), ("FCI", "causal-learn"), ("FCI+", "pcalg")]
DISPLAY = {"andrey": "Andrey", "tetrad": "Tetrad"}
INK = "#223940"
BAR = "#21766F"
BASELINE = "#697479"


def matched_runs(path):
    with path.open(newline="") as source:
        rows = list(csv.DictReader(source))
    def key(row):
        return row["algorithm"], row["dataset_id"], row["fit_seed"], row["workers"]

    references = {key(r): r for r in rows if r["library"] == "whydra"}
    groups = defaultdict(list)
    for peer in rows:
        if peer["library"] == "whydra":
            continue
        ref = references[key(peer)]
        if (ref["outcome"] == peer["outcome"] == "pass" and peer["graph_hash"]
                and peer["graph_hash"] == ref["graph_hash"]):
            groups[peer["algorithm"], peer["library"]].append((peer, ref))
    input_count = len({r["dataset_id"] for r in rows})
    if set(groups) != set(ORDER) or input_count != 25:
        raise ValueError("Unexpected comparison groups or input count for the 100-node study")
    return groups, input_count


def draw_panel(ax, groups, field, heading, axis_label, ticks, limits, log_scale=False):
    if log_scale:
        ax.set_xscale("log", base=2)
    ax.set_xlim(*limits)
    ax.set_ylim(len(ORDER) - .48, -.52)
    ax.set_title(heading, loc="left", fontsize=10.1, weight="bold", color=INK, pad=15)
    ax.set_xticks(ticks, [f"{tick}×" for tick in ticks])
    ax.minorticks_off()
    ax.tick_params(axis="x", length=0, pad=4, labelcolor=INK)
    ax.tick_params(axis="y", left=False, labelleft=False)
    ax.spines[:].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis="x", color="#DDE3E4", linewidth=.65)
    ax.axvline(1, linewidth=1.45, color=BASELINE, zorder=4)
    ax.text(1, 1.015, "Whydra", transform=ax.get_xaxis_transform(), color=BASELINE,
            fontsize=7.8, ha="left", va="bottom")
    ax.set_xlabel(axis_label, labelpad=5, fontsize=8.5)
    for y, group in enumerate(ORDER):
        value = median(float(peer[field]) / float(ref[field]) for peer, ref in groups[group])
        ax.barh(y, value - 1, left=1, height=.44, color=BAR)
        ax.annotate(f"{value:.2f}×", (value, y), xytext=(3, 0), textcoords="offset points",
                    va="center", color=INK, fontsize=8.2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    groups, input_count = matched_runs(args.input_csv)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8.5,
                         "axes.labelcolor": INK, "pdf.fonttype": 42})
    fig, (labels, time, memory) = plt.subplots(
        1, 3, figsize=(7.1, 2.65), gridspec_kw={"width_ratios": [2.0, 2.5, 2.45]})
    fig.subplots_adjust(left=.012, right=.988, bottom=.21, top=.794, wspace=.13)
    labels.set_axis_off()
    labels.set_ylim(len(ORDER) - .48, -.52)
    labels.text(0, 1.015, "Algorithm and peer", transform=labels.transAxes, fontsize=7.8,
                color=BASELINE, ha="left", va="bottom")
    labels.text(1, 1.015, "Matched", transform=labels.transAxes, fontsize=7.8,
                color=BASELINE, ha="right", va="bottom")
    for y, (algorithm, library) in enumerate(ORDER):
        labels.text(0, y, f"{algorithm} · {DISPLAY.get(library, library)}",
                    transform=labels.get_yaxis_transform(), va="center", color=INK)
        labels.text(1, y, f"{len(groups[algorithm, library])}/{input_count}",
                    transform=labels.get_yaxis_transform(), va="center", ha="right", color=INK)
    draw_panel(time, groups, "wall_seconds", "A   End-to-end time", "Peer time / Whydra time",
               (1, 2, 4, 8, 16), (.96, 22), log_scale=True)
    draw_panel(memory, groups, "peak_tree_pss_bytes", "B   Peak memory",
               "Peer memory / Whydra memory", (1, 2, 3, 4), (.96, 4.42))
    fig.savefig(args.output_dir / "01-single-worker-ab.pdf",
                metadata={"Title": "Single-worker end-to-end time and peak memory"})
    plt.close(fig)


if __name__ == "__main__":
    main()
