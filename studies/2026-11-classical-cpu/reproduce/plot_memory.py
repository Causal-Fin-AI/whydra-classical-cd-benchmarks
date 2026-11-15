"""Plot paired single-worker peak PSS. Arguments: serial input CSV and output PDF."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.patches import Patch

INK = "#203943"
TEAL = "#176D65"
PEER = "#95AAB4"
PEER_TEXT = "#425D68"
GRID = "#DCE3E5"
REFERENCE = "#707D82"
RETURNED = {"pass", "class_rejected", "invalid_graph"}
NAMES = {"andrey": "Andrey", "bnlearn-r": "bnlearn (R)", "gcastle": "gCastle", "tetrad": "Tetrad"}
MAIN = [("PC", "causal-learn"), ("PC", "andrey"), ("RFCI", "pcalg"),
        ("RFCI", "tetrad"), ("FCI", "causal-learn"), ("FCI+", "pcalg")]
OTHER = [("PC", "bnlearn-r"), ("PC", "gcastle"), ("PC", "pcalg"),
         ("PC", "pgmpy"), ("PC", "tetrad"), ("FCI", "tetrad")]


def summarize(path):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    def key(row):
        return row["algorithm"], row["dataset_id"], row["fit_seed"], row["workers"]
    refs = {key(r): r for r in rows if r["library"] == "whydra"}
    exact, returned = defaultdict(list), defaultdict(list)
    observed = set()
    for peer in rows:
        if peer["library"] == "whydra":
            continue
        group = peer["algorithm"], peer["library"]
        observed.add(group)
        ref = refs[key(peer)]
        if peer["outcome"] not in RETURNED or ref["outcome"] not in RETURNED:
            continue
        values = [int(r["peak_tree_pss_bytes"]) for r in (peer, ref)]
        if min(values) <= 0:
            raise ValueError("Non-positive PSS for returned pair")
        ratio = values[0] / values[1]
        returned[group].append(ratio)
        if (peer["outcome"] == ref["outcome"] == "pass"
                and peer["graph_hash"] and peer["graph_hash"] == ref["graph_hash"]):
            exact[group].append(ratio)
    assert set(exact) == set(MAIN)
    assert set(returned) == set(MAIN + OTHER)
    assert observed - set(returned) == {("FCI", "pcalg"), ("CFCI", "pcalg"), ("GFCI", "tetrad")}
    return exact, returned


def create(input_file, output):
    exact, returned = summarize(input_file)
    fig, ax = plt.subplots(figsize=(7.2, 4.85))
    fig.subplots_adjust(left=.245, bottom=.14, right=.982, top=.90)
    fig.legend(handles=[Patch(color=TEAL, label="Identical valid graphs"),
                        Patch(color=PEER, label="All paired returns")],
               loc="upper left", bbox_to_anchor=(.236,.99), frameon=False, fontsize=9.2,
               ncol=2, labelcolor=INK, handlelength=1.3, columnspacing=1.55, borderaxespad=0)
    rows = [(group, i) for i, group in enumerate(MAIN)]
    rows.extend((group, len(MAIN)+i+.35) for i, group in enumerate(OTHER))
    for group, y in rows:
        exact_values = exact.get(group)
        bars = [(returned[group], y + .185 if exact_values else y, PEER, PEER_TEXT)]
        if exact_values:
            bars.append((exact_values, y-.185, TEAL, TEAL))
        for values, pos, face, label_color in bars:
            ratio = median(values)
            ax.barh(pos, ratio-1, left=1, height=.27, color=face, zorder=3)
            ax.annotate(f"{ratio:.2f}×  ({len(values)})", (ratio, pos), xytext=(4, 0),
                        textcoords="offset points", va="center", fontsize=8.6, color=label_color,
                        weight="bold" if face == TEAL else "normal")
    ax.set_xlim(.94, 4.62)
    ax.set_ylim(rows[-1][1]+.55, -.56)
    ax.axvline(1, color=REFERENCE, lw=1.55, zorder=2)
    ax.axhline(5.67, color=GRID, lw=1)
    ax.set_axisbelow(True)
    ax.grid(axis="x", color=GRID, lw=.6)
    ax.spines[:].set_visible(False)
    ax.set_xticks([1, 2, 3, 4], ["1×", "2×", "3×", "4×"])
    ax.tick_params(axis="both", length=0, labelcolor=INK, pad=5, labelsize=9.5)
    ax.set_yticks([y for group,y in rows],
                  [f"{a} · {NAMES.get(lib,lib)}" for (a,lib),y in rows])
    ax.set_xlabel("Peer peak memory ÷ Whydra peak memory", fontsize=9.8, labelpad=8, color=INK)
    fig.savefig(output, bbox_inches="tight", pad_inches=.055, metadata={"Title": "Single-worker memory relative to Whydra"})
    plt.close(fig)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input_file", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    plt.rcParams.update({"font.family":"DejaVu Sans","pdf.fonttype":42,"axes.unicode_minus":False})
    create(args.input_file, args.output)
