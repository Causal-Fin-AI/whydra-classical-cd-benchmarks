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
    return groups


def serial_panel(fig, groups, title_y, title, field, color, ticks, limits, *, log_scale=False):
    left, right = .006, .412
    plot_left, plot_right = .195, .355
    axis_height = .266
    bottom = title_y - .337
    ax = fig.add_axes((plot_left, bottom, plot_right - plot_left, axis_height))
    if log_scale:
        ax.set_xscale("log", base=2)
    ax.set_xlim(*limits)
    ax.set_ylim(5.5, -.5)
    ax.set_xticks(ticks, [f"{tick}×" for tick in ticks])
    ax.minorticks_off()
    ax.set_yticks([])
    ax.spines[:].set_visible(False)
    ax.tick_params(axis="x", length=0, pad=2, colors=MUTED, labelsize=6.8)
    ax.set_axisbelow(True)
    ax.grid(axis="x", lw=.38, color=GRID)
    ax.axvline(1, linewidth=.9, color="#727980", zorder=2)
    fig.text(left, title_y, title, fontsize=8.1, color=INK, weight="bold", va="center")
    graphs_x = .164
    for x, label, ha in ((left, "Alg.", "left"), (.057, "Peer", "left"),
                         (graphs_x, "Graphs", "center"), (plot_left, "Peer / Whydra", "left"),
                         (right, "Median", "right")):
        fig.text(x, title_y - .047, label, fontsize=6.8, color=MUTED, ha=ha, va="center")

    for row, group in enumerate(ORDER):
        algorithm, peer_name = group
        ratios = [float(peer[field]) / float(ref[field]) for peer, ref in groups[group]]
        value = median(ratios)
        ax.barh(row, value - 1, left=1, height=.53, color=color, zorder=3)
        bounds = min(ratios), max(ratios)
        # A white outline keeps the whisker legible where it crosses the bar.
        for ink, lw, cap in (("white", 1.3, 4.1), (INK, .7, 3.5)):
            ax.plot(bounds, [row, row], lw=lw, marker="|", ms=cap, mew=lw,
                    color=ink, solid_capstyle="butt", zorder=4)

        y = bottom + axis_height * (5.5 - row) / 6
        if row == 0 or ORDER[row-1][0] != algorithm:
            fig.text(left, y, algorithm, fontsize=7.05, weight="bold", va="center")
        fig.text(.057, y, DISPLAY.get(peer_name, peer_name), fontsize=7.05, va="center")
        fig.text(graphs_x, y, str(len(ratios)), fontsize=7, ha="center", va="center")
        fig.text(right, y, f"{value:.2f}×", fontsize=7.15, ha="right", va="center")
    y = bottom + axis_height
    fig.add_artist(Line2D([left, right], [y, y], transform=fig.transFigure,
                          color=RULE, lw=.46, zorder=1))


def draw_serial_panels(fig, groups):
    """Draw the one-worker comparisons on the left of a 7-by-3.2-inch figure."""
    serial_panel(fig, groups, .870, "End-to-end time", "wall_seconds", TIME,
                 (1, 2, 4, 8, 16), (.89, 17), log_scale=True)
    serial_panel(fig, groups, .445, "Peak memory", "peak_tree_pss_bytes", MEMORY,
                 (1, 2, 3, 4, 5, 6), (.84, 6.08))

    y = .025
    fig.add_artist(Line2D([.006, .025], [y, y], transform=fig.transFigure,
                          solid_capstyle="butt", lw=3.4, color=MUTED))
    fig.text(.033, y, "Median", va="center", fontsize=6.8)
    fig.add_artist(Line2D([.096, .121], [y, y], transform=fig.transFigure,
                          marker="|", markersize=3.5, markeredgewidth=.7, lw=.7, color=INK))
    fig.text(.129, y, "Observed range", va="center", fontsize=6.8)
    fig.add_artist(Line2D([.273, .273], [y - .012, y + .012], transform=fig.transFigure,
                          lw=.9, color="#727980"))
    fig.text(.282, y, "1× = equal", va="center", fontsize=6.8)


def draw(groups, output):
    use_paper_style()
    fig = plt.figure(figsize=(7, 3.2))
    draw_serial_panels(fig, groups)
    # Keep the standalone export at the same physical size as the combined panel.
    from matplotlib.transforms import Bbox
    left_panel = Bbox.from_extents(0, 0, 7 * .422, 3.2 * .906)
    fig.savefig(output, bbox_inches=left_panel,
                metadata={"Title": "Single-worker time and memory on matched 100-node inputs"})
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("output_dir", type=Path)
    args = parser.parse_args()
    groups = matched_runs(args.input_csv)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    draw(groups, args.output_dir / "01-single-worker-ab.pdf")


if __name__ == "__main__":
    main()
