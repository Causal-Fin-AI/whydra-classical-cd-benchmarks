"""Plot paired end-to-end times from the first, one-graph-per-size worker study."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.transforms import blended_transform_factory


INK = "#203538"
TEAL = "#126E65"
RUST = "#A64730"
MUTED = "#52666A"
GRID = "#DDE5E4"
REF = "#657376"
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
    fig = plt.figure(figsize=(7.15, 3.42))
    plot_left, plot_right = .416, .979
    ax = fig.add_axes([plot_left, .185, plot_right - plot_left, .675])
    ax.set_xscale("log", base=2)
    ax.set_xlim(.48, 18.3)
    ax.axvspan(.48, 1, facecolor="#FBF4EF", edgecolor="none", zorder=-2)
    ax.axvspan(1, 18.3, facecolor="#F1F7F5", edgecolor="none", zorder=-2)
    ax.set_xticks([.5, 1, 2, 4, 8, 16], ["0.5×", "1×", "2×", "4×", "8×", "16×"])
    ax.minorticks_off()
    ax.set_yticks([])
    ax.tick_params(length=0, colors=MUTED, pad=4, labelsize=8.2)
    ax.spines[:].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis="x", color=GRID, linewidth=.55)
    ax.axvline(1, color=REF, lw=1.25, zorder=2)
    ax.set_xlabel("End-to-end time ratio  (peer / Whydra)", labelpad=5, color=INK,
                  fontsize=9)

    columns = {"Nodes": .018, "Algorithm": .095, "Peer": .220, "Pairs": .390}
    labels = blended_transform_factory(fig.transFigure, ax.transData)
    ax.annotate("Peer faster", (1, 1.065), xycoords=ax.get_xaxis_transform(),
                xytext=(-8, 0), textcoords="offset points", ha="right", va="center",
                color=RUST, fontfamily="serif", fontsize=10.3, weight="bold")
    ax.annotate("Whydra faster", (1, 1.065), xycoords=ax.get_xaxis_transform(),
                xytext=(8, 0), textcoords="offset points", ha="left", va="center",
                color=TEAL, fontfamily="serif", fontsize=10.3, weight="bold")
    for name, pos in columns.items():
        fig.text(pos, .905, name, ha="right" if name == "Pairs" else "left",
                 va="center", color=INK, fontsize=8.3, fontweight="bold")

    keys = sorted(groups, key=lambda k: (k[0], ("PC", "RFCI", "FCI", "FCI+").index(k[1]), k[2]))
    last_size = None
    row = 0.
    for size, algorithm, library in keys:
        new_size = size != last_size
        if new_size and last_size is not None:
            row += .42
            line_y = row - .71
            ax.plot([.018, plot_right], [line_y, line_y], transform=labels, clip_on=False,
                    color=GRID, lw=.6, zorder=0)
        if new_size:
            ax.text(columns["Nodes"], row, str(size), transform=labels, va="center",
                    fontfamily="serif", fontweight="bold", fontsize=10.2,
                    color=INK)
        values = groups[size, algorithm, library]
        for name, label in [("Algorithm", algorithm), ("Peer", PEER_NAMES.get(library, library)),
                            ("Pairs", str(len(values)))]:
            ax.text(columns[name], row, label, transform=labels, va="center", color=INK,
                    ha="right" if name == "Pairs" else "left", fontsize=8.8)
        ratio = median(values)
        right = ratio >= 1
        color = TEAL if right else RUST
        ax.barh(row, ratio - 1, left=1, height=.52, color=color, zorder=3)
        ax.annotate(f"{ratio:.2f}×", (ratio, row), xytext=(4 if right else -4, 0),
                    textcoords="offset points", va="center", ha="left" if right else "right",
                    color=color, weight="bold", fontsize=8.5, clip_on=False)
        row += 1
        last_size = size
    ax.set_ylim(row-.42, -.53)
    ax.plot([.018, plot_right], [-.56, -.56], transform=labels, clip_on=False,
            color=REF, lw=.7)
    for tick, text in zip(ax.get_xticks(), ax.get_xticklabels()):
        if tick == 1:
            text.set_color(INK)
            text.set_weight("bold")
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, metadata={"Title": "Matched end-to-end time at one graph per size"})
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path)
    parser.add_argument("output_pdf", type=Path)
    args = parser.parse_args()
    plt.style.use(Path(__file__).with_name("demo-paper.mplstyle"))
    draw(matched_ratios(args.data_dir), args.output_pdf)


if __name__ == "__main__":
    main()
