"""Draw the single-worker paper figures from stage1/all-settings.csv."""

import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


# Both figures use the same order and the same matched runs.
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


def draw(groups, input_count, field, axis_label, ticks, limits, output, log_scale=False):
    fig, ax = plt.subplots(figsize=(6.5, 2.95))
    fig.subplots_adjust(left=.323, right=.973, bottom=.218, top=.868)
    if log_scale:
        ax.set_xscale("log", base=2)
    ax.set_xlim(limits)
    ax.set_ylim(len(ORDER) - .45, -.55)
    labels = []
    for y, (algorithm, library) in enumerate(ORDER):
        pairs = groups[algorithm, library]
        value = median(float(peer[field]) / float(ref[field]) for peer, ref in pairs)
        labels.append(f"{algorithm} · {DISPLAY.get(library, library)}  ({len(pairs)}/{input_count})")
        ax.barh(y, value - 1, left=1, height=.44, color=BAR, zorder=2)
        ax.annotate(f"{value:.2f}×", (value, y), xytext=(4, 0),
                    textcoords="offset points", va="center", color=INK, fontsize=9)

    ax.set_yticks(range(len(ORDER)), labels)
    ax.set_xticks(ticks, [f"{v:g}×" for v in ticks])
    ax.minorticks_off()
    ax.set_xlabel(axis_label, labelpad=7)
    ax.tick_params(length=0, pad=5, labelcolor=INK)
    ax.spines[:].set_visible(False)
    ax.grid(axis="x", color="#DAE1E2", linewidth=.65, zorder=0)
    ax.axvline(1, linewidth=1.65, color=BASELINE, zorder=3)
    ax.text(1, 1.025, "Whydra = 1×", transform=ax.get_xaxis_transform(),
            ha="left", va="bottom", color=BASELINE, weight="bold", fontsize=9)
    fig.savefig(output, metadata={"Title": axis_label})
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    groups, input_count = matched_runs(args.input_csv)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9,
                         "axes.labelcolor": INK, "pdf.fonttype": 42})
    draw(groups, input_count, "wall_seconds", "End-to-end time (peer / Whydra)",
         [1, 2, 4, 8, 16], (.9, 18), args.output_dir / "01-end-to-end.pdf", log_scale=True)
    draw(groups, input_count, "peak_tree_pss_bytes", "Sampled peak memory (peer / Whydra)",
         [1, 2, 3, 4], (.90, 4.24), args.output_dir / "02-peak-memory.pdf")


if __name__ == "__main__":
    main()
