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

from demo_plot_style import use_paper_style


ORDER = [
    ("PC", "causal-learn"), ("PC", "andrey"),
    ("RFCI", "pcalg"), ("RFCI", "tetrad"),
    ("FCI", "causal-learn"), ("FCI+", "pcalg"),
]
DISPLAY = {"andrey": "Andrey", "tetrad": "Tetrad"}
INK = "#22272B"
TIME = "#345681"
MEMORY = "#6797AE"
MUTED = "#535B64"
RULE = "#B8BFC5"
GRID = "#DCE0E4"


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


def panel(fig, left, title, groups, field, color, ticks, limits, *, log_scale=False):
    ax = fig.add_axes((left, .275, .300, .514))
    if log_scale:
        ax.set_xscale("log", base=2)
    ax.set_xlim(*limits)
    ax.set_ylim(5.5, -.5)
    ax.set_xticks(ticks, [f"{n}×" for n in ticks])
    ax.minorticks_off()
    ax.set_yticks([])
    ax.spines[:].set_visible(False)
    ax.tick_params(axis="x", length=0, pad=4, colors=MUTED, labelsize=8.7)
    ax.set_axisbelow(True)
    ax.grid(axis="x", lw=.48, color=GRID)
    ax.axvline(1, linewidth=1.1, color="#727980", zorder=2)
    ax.text(1, 1.025, "Whydra", transform=ax.get_xaxis_transform(), fontsize=8,
            color=MUTED, ha="left", va="bottom")
    fig.text(left, .936, title, fontsize=12.5, weight="bold", va="center")
    for row, group in enumerate(ORDER):
        ratios = [float(peer[field]) / float(ref[field]) for peer, ref in groups[group]]
        value = median(ratios)
        bar_y, range_y = row - .10, row + .22
        ax.barh(bar_y, value - 1, left=1, height=.27, color=color, zorder=3)
        ax.annotate(f"{value:.2f}×", (value, bar_y), xytext=(3, 0), textcoords="offset points",
                    va="center", fontsize=9.2, weight="bold")
        low, high = min(ratios), max(ratios)
        ax.hlines(range_y, low, high, color=MUTED, linewidth=.8, zorder=4)
        ax.vlines([low, high], range_y - .09, range_y + .09,
                  color=MUTED, linewidth=.8, zorder=4)
    return ax


def draw(groups, input_count, output):
    use_paper_style()
    fig = plt.figure(figsize=(7.0, 2.55))
    time = panel(fig, .333, "(a)  End-to-end time", groups, "wall_seconds", TIME,
                 (1, 2, 4, 8, 16), (.85, 17.5), log_scale=True)
    panel(fig, .690, "(b)  Peak memory", groups, "peak_tree_pss_bytes", MEMORY,
          (1, 2, 3, 4, 5, 6), (.76, 6.12))

    def y_position(row):
        return fig.transFigure.inverted().transform(time.transData.transform((1, row)))[1]

    for x, label, align in [(.010, "Algorithm", "left"), (.110, "Peer", "left"),
                            (.296, "Inputs", "right")]:
        fig.text(x, .832, label, ha=align, va="center", color=INK, fontsize=9, weight="bold")
    for row, (algorithm, library) in enumerate(ORDER):
        y = y_position(row)
        if row == 0 or algorithm != ORDER[row-1][0]:
            fig.text(.010, y, algorithm, va="center", weight="bold", fontsize=9.6)
        fig.text(.110, y, DISPLAY.get(library, library), va="center", fontsize=9.4)
        fig.text(.296, y, f"{len(groups[algorithm, library])}/{input_count}",
                 ha="right", va="center", fontsize=9.2)
    for row in (-.5, 1.5, 3.5, 4.5, 5.5):
        edge = row in (-.5, 5.5)
        fig.add_artist(Line2D([.010, .991], [y_position(row)]*2,
                              transform=fig.transFigure, color=RULE if edge else GRID,
                              linewidth=.65 if edge else .42, zorder=1.5))

    for left, xlabel in ((.333, "Peer time / Whydra time"), (.690, "Peer memory / Whydra memory")):
        fig.text(left + .150, .136, xlabel, va="center", ha="center", fontsize=9.2)
    # The key has its own short row below the axes.
    sample_y = .046
    fig.add_artist(Line2D([.012, .045], [sample_y]*2, transform=fig.transFigure,
                          solid_capstyle="butt", lw=3.7, color=MUTED))
    fig.text(.055, sample_y, "Median", va="center", fontsize=8.8)
    fig.add_artist(Line2D([.146, .182], [sample_y]*2, transform=fig.transFigure,
                          marker="|", markersize=4.7, markeredgewidth=.8, lw=.8, color=MUTED))
    fig.text(.192, sample_y, "Observed range", va="center", fontsize=8.8)
    fig.savefig(output, metadata={"Title": "Single-worker time and memory on matched 100-node inputs"})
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
