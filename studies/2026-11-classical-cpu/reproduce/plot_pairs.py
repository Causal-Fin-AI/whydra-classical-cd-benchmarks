"""Draw the paired 100-node runtime and memory figure from the archived runs."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D


ORDER = [
    ("PC", "causal-learn"), ("PC", "andrey"),
    ("RFCI", "pcalg"), ("RFCI", "tetrad"),
    ("FCI", "causal-learn"), ("FCI+", "pcalg"),
]
DISPLAY = {"andrey": "Andrey", "tetrad": "Tetrad"}
INK = "#203538"
TEAL = "#126E65"
RUST = "#A64730"
GRAY = "#687879"
RULE = "#C8D2D1"
GRID = "#E2E9E7"
SERIF = "serif"


def matched_runs(path):
    with path.open(newline="") as source:
        rows = list(csv.DictReader(source))

    def key(row):
        return row["algorithm"], row["dataset_id"], row["fit_seed"], row["workers"]

    references = {key(row): row for row in rows if row["library"] == "whydra"}
    groups = defaultdict(list)
    for peer in rows:
        if peer["library"] == "whydra":
            continue
        ref = references[key(peer)]
        if (peer["outcome"] == ref["outcome"] == "pass" and peer["graph_hash"]
                and peer["graph_hash"] == ref["graph_hash"]):
            groups[peer["algorithm"], peer["library"]].append((peer, ref))
    inputs = len({r["dataset_id"] for r in rows})
    if set(groups) != set(ORDER) or inputs != 25:
        raise ValueError("Unexpected comparison groups or input count for the 100-node study")
    return groups, inputs


def panel(fig, left, title, letter, groups, field, ticks, limits, xlabel, *, log_scale=False):
    width = .299
    ax = fig.add_axes((left, .176, width, .582))
    if log_scale:
        ax.set_xscale("log", base=2)
    ax.set_xlim(*limits)
    ax.set_ylim(5.5, -.5)
    ax.set_xticks(ticks, [f"{n}×" for n in ticks])
    ax.minorticks_off()
    ax.set_yticks([])
    ax.spines[:].set_visible(False)
    ax.tick_params(axis="x", length=0, pad=4, colors=GRAY, labelsize=8)
    ax.set_axisbelow(True)
    ax.grid(axis="x", lw=.55, ls=(0, (1, 2)), color=RULE)
    ax.set_xlabel(xlabel, labelpad=5, fontsize=8.2)
    ax.axvline(1, linewidth=1.4, color=GRAY, zorder=3)
    ax.text(1, 1.035, "Whydra", transform=ax.get_xaxis_transform(), fontsize=7.5,
            color=GRAY, ha="left", va="bottom")

    fig.text(left + .008, .905, letter, fontsize=8.4, fontweight="bold", color="white",
             ha="center", va="center",
             bbox={"boxstyle": "round,pad=.22", "facecolor": TEAL, "edgecolor": "none"})
    fig.text(left+.032, .905, title, fontsize=15, fontfamily=SERIF,
             fontweight="bold", ha="left", va="center")
    for y, group in enumerate(ORDER):
        pairs = groups[group]
        value = median(float(peer[field]) / float(ref[field]) for peer, ref in pairs)
        color = TEAL if value >= 1 else RUST
        ax.barh(y, value - 1, left=1, height=.42, color=color, zorder=2)
        side = 1 if value >= 1 else -1
        ax.annotate(f"{value:.2f}×", (value, y), xytext=(3*side, 0),
                    textcoords="offset points", ha="left" if side > 0 else "right",
                    va="center", color=INK, fontsize=8.3, fontweight="bold")
    return ax


def draw(groups, input_count, output):
    plt.style.use(Path(__file__).with_name("demo-paper.mplstyle"))
    fig = plt.figure(figsize=(7.1, 2.72))
    time = panel(fig, .348, "End-to-end time", "A", groups, "wall_seconds",
                 (1, 2, 4, 8, 16), (.935, 24), "Peer time / Whydra time", log_scale=True)
    panel(fig, .693, "Peak memory", "B", groups, "peak_tree_pss_bytes",
          (1, 2, 3, 4), (.93, 4.5), "Peer memory / Whydra memory")

    # Labels and rules share row coordinates with both panels.
    def y_position(row):
        return fig.transFigure.inverted().transform(time.transData.transform((1, row)))[1]

    for x, label, align in [(.014, "Algorithm", "left"), (.112, "Peer", "left"),
                            (.306, "Matched", "right")]:
        fig.text(x, .779, label, ha=align, va="bottom", color=GRAY, fontsize=7.7)
    for y, (algorithm, library) in enumerate(ORDER):
        if y == 0 or algorithm != ORDER[y-1][0]:
            fig.text(.014, y_position(y), algorithm, va="center", fontweight="bold")
        fig.text(.112, y_position(y), DISPLAY.get(library, library), va="center")
        fig.text(.306, y_position(y), f"{len(groups[algorithm, library])}/{input_count}",
                 ha="right", va="center")
    for row in (-.5, 1.5, 3.5, 4.5, 5.5):
        edge = row in (-.5, 5.5)
        fig.add_artist(Line2D([.013, .990], [y_position(row)]*2,
                              transform=fig.transFigure, color=RULE if edge else GRID,
                              linewidth=.7 if edge else .55, zorder=1.5))
    fig.savefig(output, metadata={"Title": "Single-worker runtime and memory on matched 100-node inputs"})
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    groups, input_count = matched_runs(args.input_csv)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    draw(groups, input_count, args.output_dir / "01-single-worker-ab.pdf")


if __name__ == "__main__":
    main()
