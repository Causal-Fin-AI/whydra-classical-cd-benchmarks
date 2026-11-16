"""Draw the seed-0 Whydra PC end-to-end speedups on the two machine sizes."""

import argparse
import csv
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


BANDS = [(8, (10, 20, 50), (1, 2, 4, 8, 12, 16)),
         (80, (100, 200, 500), (32, 64, 128))]
STYLES = [("#356888", "s"), ("#9D4C2B", "^"), ("#176F65", "o")]
INK = "#223940"


def load_sweep(path):
    with path.open(newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if r["library"] == "whydra"
                and r["algorithm"] == "PC" and r["conditioning_depth"] == "unrestricted"]
    index = {(int(r["nodes"]), int(r["workers"])): r for r in rows}
    expected = {(size, p) for _, sizes, workers in BANDS for size in sizes for p in workers}
    if set(index) != expected or len(rows) != len(index):
        raise ValueError("Expected one unrestricted Whydra PC run per pilot setting")

    curves = {}
    for cores, sizes, workers in BANDS:
        for size in sizes:
            runs = [index[size, p] for p in workers]
            ref = runs[0]
            for r in runs:
                if (r["raw_status"] != "ok" or r["machine_vcpus"] != str(cores)
                        or r["graph_seed"] != "0" or r["fit_seed"] != "0"
                        or r["dataset_id"] != ref["dataset_id"] or r["graph_hash"] != ref["graph_hash"]):
                    raise ValueError(f"Inconsistent input, output or measurement at {size} nodes")
            curves[size] = [float(ref["wall_seconds"]) / float(r["wall_seconds"]) for r in runs]
    return curves


def draw(curves, output):
    fig, axes = plt.subplots(1, 2, sharey=True, figsize=(6.5, 3.05))
    fig.subplots_adjust(left=.11, right=.873, wspace=.50, top=.79, bottom=.22)
    for ax, (cores, sizes, workers) in zip(axes, BANDS):
        ax.set_title(f"{cores}-vCPU jobs", color=INK, fontsize=10, weight="bold", pad=20)
        ax.text(.5, 1.035, f"Reference: {workers[0]} worker" + ("s" if workers[0] != 1 else ""),
                transform=ax.transAxes, ha="center", va="bottom", color="#53656C", fontsize=8.4)
        ax.set_xscale("log", base=2)
        ax.set_xlim(workers[0] * .94, workers[-1] * 1.04)
        ax.set_xticks(workers, [str(p) for p in workers])
        ax.set_ylim(.395, 1.79)
        ticks = [.5, .75, 1, 1.25, 1.5, 1.75]
        ax.set_yticks(ticks, [f"{t:g}×" for t in ticks])
        ax.minorticks_off()
        ax.tick_params(length=0, labelcolor=INK, labelsize=8.4)
        ax.spines[:].set_visible(False)
        ax.grid(axis="y", color="#DBE2E3", linewidth=.65)
        ax.axhline(1, color="#6A757A", linestyle="--", linewidth=1.2)
        for size, (color, marker) in zip(sizes, STYLES):
            values = curves[size]
            ax.plot(workers, values, color=color, linewidth=1.55, marker=marker,
                    markersize=4.3, markeredgecolor="white", markeredgewidth=.45)
            # Separate the nearly coincident 100- and 200-node endpoints.
            offset = {100: -5.5, 200: 5.5}.get(size, 0)
            ax.annotate(f"{size} nodes", xy=(workers[-1], values[-1]), xytext=(6, offset),
                        textcoords="offset points", ha="left", va="center", color=color,
                        fontsize=8.3, annotation_clip=False,
                        arrowprops=dict(arrowstyle="-", color=color, lw=.65, shrinkA=0, shrinkB=2))
    axes[0].set_ylabel("End-to-end speedup", color=INK, fontsize=9.5)
    fig.supxlabel("Requested workers", color=INK, fontsize=9.5, y=.062)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, metadata={"Title": "Whydra PC end-to-end speedup in the seed-0 worker sweep"})
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("attempts_csv", type=Path)
    parser.add_argument("output_pdf", type=Path)
    args = parser.parse_args()
    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42})
    draw(load_sweep(args.attempts_csv), args.output_pdf)


if __name__ == "__main__":
    main()
