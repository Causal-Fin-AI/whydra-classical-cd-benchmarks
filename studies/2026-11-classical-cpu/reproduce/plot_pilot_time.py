"""Plot paired end-to-end times from the first, one-graph-per-size worker study."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.transforms import blended_transform_factory

from demo_plot_style import use_paper_style


INK = "#22272B"
BLUE = "#345681"
RUST = "#9A502B"
MUTED = "#535960"
GRID = "#DBDEE1"
REF = "#6E747A"
PEER_NAMES = {"andrey": "Andrey", "causal-learn": "causal-learn", "pcalg": "pcalg"}
KEY_FIELDS = ("dataset_id", "graph_seed", "fit_seed", "algorithm", "workers", "machine_vcpus")


def read_rows(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def matched_ratios(directory):
    records = read_rows(directory / "seed0-attempts.csv")
    attempts = {r["setting_id"]: r for r in records}
    if len(records) != len(attempts):
        raise ValueError("Duplicate setting IDs in the worker study")
    groups = defaultdict(list)
    for pair in read_rows(directory / "seed0-primary-pairs.csv"):
        if pair["eligible_pair"] != "True":
            continue
        ref = attempts[pair["whydra_id"]]
        peer = attempts[pair["peer_id"]]
        if any(peer[k] != ref[k] for k in KEY_FIELDS):
            raise ValueError("Peer and Whydra ran different settings")
        if any(r["structural_outcome"] != "passed" or r["matches_reference_graph"] != "True"
               for r in (peer, ref)):
            raise ValueError("Eligible pair disagrees with the archived graph audit")
        if ref["graph_hash"] and ref["graph_hash"] == peer["graph_hash"]:
            key = int(ref["nodes"]), ref["algorithm"], peer["library"]
            groups[key].append(float(peer["wall_seconds"]) / float(ref["wall_seconds"]))
    return groups


def draw(groups, output):
    fig = plt.figure(figsize=(7.0, 2.40))
    plot_left, plot_right = .393, .980
    ax = fig.add_axes((plot_left, .170, plot_right - plot_left, .722))
    ax.set_xscale("log", base=2)
    ax.set_xlim(.45, 17.5)
    ticks = (.5, 1, 2, 4, 8, 16)
    ax.set_xticks(ticks, [f"{tick:g}×" for tick in ticks])
    ax.minorticks_off()
    ax.set_yticks([])
    ax.tick_params(length=0, colors=MUTED, pad=3, labelsize=8)
    ax.spines[:].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis="x", color=GRID, lw=.5)
    ax.axvline(1, color=REF, lw=1.2, zorder=2)
    ax.set_xlabel("End-to-end time ratio (peer / Whydra)", color=INK, labelpad=4, fontsize=9)

    columns = {"Nodes": .012, "Algorithm": .085, "Peer": .197, "Settings": .356}
    labels = blended_transform_factory(fig.transFigure, ax.transData)
    for name, pos in columns.items():
        fig.text(pos, .946, name, ha="right" if name == "Settings" else "left",
                 va="center", color=INK, fontsize=8.5, weight="bold")
    for title, offset, align, color in (("Peer faster", -6, "right", RUST),
                                        ("Whydra faster", 6, "left", BLUE)):
        ax.annotate(title, (1, .946), xycoords=blended_transform_factory(ax.transData, fig.transFigure),
                    xytext=(offset, 0), textcoords="offset points", ha=align, va="center",
                    color=color, fontsize=10.1, weight="bold")

    keys = sorted(groups, key=lambda k: (k[0], ("PC", "RFCI", "FCI", "FCI+").index(k[1]), k[2]))
    row = 0.
    previous_size = None
    for size, algorithm, library in keys:
        if size != previous_size:
            if previous_size is not None:
                row += .23
                y = row - .61
                ax.plot([.012, plot_right], [y, y], transform=labels, clip_on=False, color=GRID, lw=.55)
            ax.text(columns["Nodes"], row, str(size), transform=labels, va="center",
                    weight="bold", fontsize=9.1, color=INK)
        values = groups[size, algorithm, library]
        for name, label in (("Algorithm", algorithm), ("Peer", PEER_NAMES.get(library, library)),
                            ("Settings", str(len(values)))):
            ax.text(columns[name], row, label, transform=labels, va="center", color=INK,
                    ha="right" if name == "Settings" else "left", fontsize=8.8)

        ratio = median(values)
        right = ratio >= 1
        color = BLUE if right else RUST
        ax.barh(row - .08, ratio - 1, left=1, height=.29, color=color, zorder=3)
        ax.annotate(f"{ratio:.2f}×", (ratio, row - .08), xytext=(3.5 if right else -3.5, 0),
                    textcoords="offset points", ha="left" if right else "right", va="center",
                    color=color, weight="bold", fontsize=8.5)
        if len(values) > 1:
            bounds = min(values), max(values)
            y = row + .25
            ax.plot(bounds, [y, y], color=color, lw=.85, marker="|", ms=3, mew=.85,
                    solid_capstyle="butt", zorder=4)
        row += 1
        previous_size = size
    ax.set_ylim(row - .46, -.5)
    ax.plot([.012, plot_right], [-.5, -.5], transform=labels, clip_on=False, color=REF, lw=.65)
    ax.plot([.012, plot_right], [row - .46, row - .46], transform=labels, clip_on=False,
            color=GRID, lw=.55)
    ax.get_xticklabels()[1].set_weight("bold")
    ax.get_xticklabels()[1].set_color(INK)

    bar = Line2D([], [], color=INK, lw=3.5, solid_capstyle="butt")
    interval = Line2D([], [], color=INK, lw=.85, marker="|", ms=3.4, mew=.85)
    fig.legend((bar, interval), ("Median", "Observed range"), loc="lower left",
               bbox_to_anchor=(.010, .035), borderaxespad=0, borderpad=0, frameon=False,
               ncol=2, numpoints=2, handlelength=1.75, handletextpad=.45, columnspacing=1.1,
               fontsize=8.1, labelcolor=INK)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, metadata={"Title": "Matched end-to-end time at one graph per size"})
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("output_pdf", type=Path)
    args = parser.parse_args()
    use_paper_style()
    draw(matched_ratios(args.data_dir), args.output_pdf)


if __name__ == "__main__":
    main()
