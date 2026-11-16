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
    fig = plt.figure(figsize=(3.33, 1.96))
    plot_left, plot_right = .410, .892
    ax = fig.add_axes((plot_left, .188, plot_right - plot_left, .713))
    ax.set_xscale("log", base=2)
    ax.set_xlim(.45, 16)
    ticks = (.5, 1, 2, 4, 8, 16)
    ax.set_xticks(ticks, [f"{tick:g}×" for tick in ticks])
    ax.minorticks_off()
    ax.set_yticks([])
    ax.tick_params(length=0, colors=MUTED, pad=2, labelsize=7)
    ax.spines[:].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis="x", color=GRID, lw=.4)
    ax.axvline(1, color=REF, lw=.9, zorder=2)
    ax.set_xlabel("End-to-end time (peer / Whydra)", color=INK, labelpad=2.5, fontsize=7.55)

    columns = {"Nodes": .008, "Method / peer": .099, "n": .350, "Median": .992}
    labels = blended_transform_factory(fig.transFigure, ax.transData)
    for name, pos in columns.items():
        fig.text(pos, .950, name, ha="right" if name in ("n", "Median") else "left",
                 va="center", color=INK, fontsize=7.05, weight="bold")
    for title, offset, align, color in (("Peer faster", -2, "right", RUST),
                                        ("Whydra faster", 2, "left", BLUE)):
        ax.annotate(title, (1, .950), xycoords=blended_transform_factory(ax.transData, fig.transFigure),
                    xytext=(offset, 0), textcoords="offset points", ha=align, va="center",
                    color=color, fontsize=7.25, weight="bold")

    keys = sorted(groups, key=lambda k: (k[0], ("PC", "RFCI", "FCI", "FCI+").index(k[1]), k[2]))
    row = 0.
    previous_size = None
    for size, algorithm, library in keys:
        if size != previous_size:
            if previous_size is not None:
                row += .22
                y = row - .61
                ax.plot([.008, .992], [y, y], transform=labels, clip_on=False, color=GRID, lw=.45)
            ax.text(columns["Nodes"], row, str(size), transform=labels, va="center",
                    weight="bold", fontsize=7.65, color=INK)
        values = groups[size, algorithm, library]
        peer_name = PEER_NAMES.get(library, library)
        ax.text(columns["Method / peer"], row, f"{algorithm} · {peer_name}",
                transform=labels, va="center", color=INK, fontsize=7.35)
        ax.text(columns["n"], row, str(len(values)), transform=labels, ha="right",
                va="center", color=INK, fontsize=7.35)

        ratio = median(values)
        color = BLUE if ratio >= 1 else RUST
        ax.barh(row, ratio - 1, left=1, height=.36, color=color, zorder=3)
        ax.text(columns["Median"], row, f"{ratio:.2f}×", transform=labels, ha="right",
                va="center", color=color, weight="bold", fontsize=7.4)
        if len(values) > 1:
            low, high = min(values), max(values)
            # The white edge separates the range from both bar colors.
            for stroke, width, cap, layer in (("white", 1.6, 5.0, 4), (INK, .75, 4.4, 5)):
                ax.plot([low, high], [row, row], color=stroke, lw=width, marker="|",
                        ms=cap, mew=width, solid_capstyle="butt", zorder=layer)
            # Label intervals whose two end caps coincide at the printed scale.
            xlow, xhigh = ax.transData.transform([(low, row), (high, row)])[:, 0]
            if (xhigh - xlow) * 72 / fig.dpi < .75:
                ax.annotate(f"{low:.3f}–{high:.3f}×", (high, row), xytext=(3, 0),
                            textcoords="offset points", ha="left", va="center", color=INK,
                            fontsize=7.1, zorder=6)
        row += 1
        previous_size = size
    ax.set_ylim(row - .46, -.5)
    ax.plot([.008, .992], [-.5, -.5], transform=labels, clip_on=False, color=REF, lw=.55)
    ax.plot([.008, .992], [row - .46, row - .46], transform=labels, clip_on=False,
            color=GRID, lw=.45)
    ax.get_xticklabels()[1].set_weight("bold")
    ax.get_xticklabels()[1].set_color(INK)

    bar = Line2D([], [], color=INK, lw=2.7, solid_capstyle="butt")
    interval = Line2D([], [], color=INK, lw=.65, marker="|", ms=2.8, mew=.65)
    fig.legend((bar, interval), ("Median", "Observed range"), loc="lower left",
               bbox_to_anchor=(.005, .032), borderaxespad=0, borderpad=0, frameon=False,
               ncol=2, numpoints=2, handlelength=1.25, handletextpad=.3, columnspacing=.65,
               fontsize=7, labelcolor=INK)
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
