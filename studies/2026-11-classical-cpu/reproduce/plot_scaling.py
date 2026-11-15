"""Rebuild the PC scaling figure from 500-node per-attempt timings."""
import argparse
import csv
import math
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import NullLocator

WORKERS = (8, 12, 16, 24, 32)
COLORS = {"Tetrad": "#346384", "pcalg": "#B3512C", "Andrey": "#71557C", "Whydra": "#176D65"}
MARKERS = {"Tetrad": "s", "pcalg": "^", "Andrey": "D", "Whydra": "o"}
INK, GRAY, GRID, MODEL = "#203943", "#546671", "#D9E1E4", "#536444"


def load_speedups(data):
    if data.is_dir():
        data = data / "scaling-results" / "attempts.csv"
    with data.open(newline="") as source:
        rows = [
            r for r in csv.DictReader(source)
            if r["algorithm"] == "PC" and r["captured_search_output"] == "True"
        ]
    # Looking up the reference before selecting primary attempts preserves the
    # repeat eight-worker reference on the second allocation of seed 5.
    references = {(r["job"], r["dataset_id"], r["library"]): float(r["fit_seconds"])
                  for r in rows if int(r["workers"]) == 8}
    values = {}
    for r in rows:
        if r["primary"] != "True":
            continue
        key = (r["library"], int(r["workers"]), int(r["graph_seed"]))
        if key in values:
            raise ValueError(f"More than one primary fit for {key}")
        baseline = references[r["job"], r["dataset_id"], r["library"]]
        values[key] = baseline / float(r["fit_seconds"])
        if not math.isclose(values[key], float(r["raw_speedup_vs_8"]), rel_tol=1e-9):
            raise ValueError(f"Paired timing differs from audited speedup for {key}")
    data_points = {}
    for lib in COLORS:
        data_points[lib] = [median(values[lib.lower(), w, seed] for seed in range(5, 10))
                            for w in WORKERS]
    return data_points


def draw(data, output):
    values = load_speedups(data)
    fixed = 2 / values["Whydra"][WORKERS.index(16)] - 1
    def amdahl(p):
        return 1 / (fixed + (1 - fixed) * 8 / p)

    plt.rcParams.update({"pdf.fonttype":42, "font.family":"DejaVu Sans", "axes.unicode_minus":False})
    fig, ax = plt.subplots(figsize=(7.25, 3.50))
    fig.subplots_adjust(left=.117, right=.697, top=.965, bottom=.18)
    ax.set_xscale("log", base=2)
    ax.set_yscale("log", base=2)
    ax.set_xlim(7.85, 32.05)
    ax.set_ylim(.965, 4.16)
    ax.set_xticks(WORKERS, [str(w) for w in WORKERS])
    yticks = [1, 1.25, 1.5, 2, 3, 4]
    ax.set_yticks(yticks, [f"{n:g}×" for n in yticks])
    ax.xaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_minor_locator(NullLocator())
    ax.grid(axis="y", lw=.6, color=GRID)
    ax.set_axisbelow(True)
    ax.spines[["top", "right"]].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#A0AFB4")
    ax.tick_params(colors=GRAY, length=3, width=.6, labelsize=9)
    ax.set_xlabel("Requested workers", color=INK, fontsize=10.5, labelpad=7)
    ax.set_ylabel("Speedup over 8 workers", color=INK, fontsize=10.5, labelpad=6)

    ax.plot(WORKERS, [w / 8 for w in WORKERS], color="#667379", lw=1.25,
            linestyle=(0, (5, 3)), zorder=2)
    smooth = [8 + 24 * i / 144 for i in range(145)]
    ax.plot(smooth, [amdahl(p) for p in smooth], color=MODEL, lw=2,
            linestyle=(0, (1, 1.4)), zorder=2.5)
    for lib, points in values.items():
        ax.plot(WORKERS, points, color=COLORS[lib], lw=2 if lib=="Whydra" else 1.6,
                marker=MARKERS[lib], ms=5, markeredgecolor="white", markeredgewidth=.7,
                zorder=4 if lib=="Whydra" else 3, clip_on=False)

    def endpoint(value, label_y, name, color, bold=False):
        ax.annotate("", xy=(1.036, label_y), xycoords=("axes fraction", "data"),
                    xytext=(32.12, value), textcoords="data", annotation_clip=False,
                    arrowprops={"arrowstyle":"-", "color":color, "lw":.8, "shrinkA":0, "shrinkB":0})
        weight = "bold" if bold else "normal"
        ax.annotate(name, (1.047, label_y), xycoords=("axes fraction", "data"),
                    va="center", color=color, fontsize=9.3, fontweight=weight, annotation_clip=False)
        ax.annotate(f"{value:.2f}×", (1.485, label_y), xycoords=("axes fraction", "data"),
                    ha="right", va="center", color=color, fontsize=9.3, fontweight=weight,
                    annotation_clip=False)

    endpoint(4, 4, "Ideal linear", GRAY)
    endpoint(values["Tetrad"][-1], 1.63, "Tetrad", COLORS["Tetrad"])
    endpoint(values["pcalg"][-1], 1.43, "pcalg", COLORS["pcalg"])
    endpoint(amdahl(32), 1.277, "Whydra · Amdahl", MODEL)
    endpoint(values["Whydra"][-1], 1.14, "Whydra", COLORS["Whydra"], True)
    endpoint(values["Andrey"][-1], 1.025, "Andrey", COLORS["Andrey"])

    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, bbox_inches="tight", pad_inches=.055, metadata={"Title":"PC fit speedup over eight workers on five 500-node graphs"})
    plt.close(fig)
    print(f"Whydra at 32 workers: model {amdahl(32):.8f}; measured {values['Whydra'][-1]:.8f}")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data", type=Path, help="attempts.csv or data directory containing scaling-results/")
    parser.add_argument("output", type=Path, help="output PDF")
    args=parser.parse_args()
    draw(args.data, args.output)
