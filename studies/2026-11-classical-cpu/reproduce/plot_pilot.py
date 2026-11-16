"""Plot Whydra end-to-end wins in the complete exploratory worker sweep."""

import argparse
import csv
from collections import Counter
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle


INK = "#223940"
GRAY = "#E9EDEF"
NO_PAIRS = "#FAF3DC"
ALL_WINS = "#B4DCD2"
SPLIT = "#F2F5F3"
NO_WINS = "#EBC6B4"
SIZES = (10, 20, 50, 100, 200, 500)
BANDS = [(8, (1, 2, 4, 8, 12, 16)), (80, (32, 64, 128))]


def count_pairs(attempt_path, pair_path):
    with attempt_path.open(newline="") as source:
        attempts = {r["setting_id"]: r for r in csv.DictReader(source)}
    scheduled = {(int(r["nodes"]), int(r["workers"])): int(r["machine_vcpus"])
                 for r in attempts.values()}
    expected = {(n, p): cores for cores, workers in BANDS for p in workers
                for n in SIZES if (n < 100) == (cores == 8)}
    if scheduled != expected:
        raise ValueError("The scheduled grid differs from the six-job pilot.")
    wins, counts = Counter(), Counter()
    with pair_path.open(newline="") as source:
        for pair in csv.DictReader(source):
            if pair["eligible_pair"] != "True":
                continue
            whydra = attempts[pair["whydra_id"]]
            peer = attempts[pair["peer_id"]]
            key_fields = ("dataset_id", "algorithm", "workers", "machine_vcpus", "fit_seed")
            if any(whydra[field] != peer[field] for field in key_fields):
                raise ValueError("The paired worker settings do not match.")
            key = int(whydra["nodes"]), int(whydra["workers"])
            counts[key] += 1
            if float(whydra["wall_seconds"]) < float(peer["wall_seconds"]):
                wins[key] += 1
    return scheduled, wins, counts


def draw(scheduled, wins, counts, output):
    workers = [p for _, band in BANDS for p in band]
    fig, ax = plt.subplots(figsize=(6.5, 3.10))
    fig.subplots_adjust(left=.12, right=.985, top=.82, bottom=.19)
    ax.set_xlim(0, len(workers))
    ax.set_ylim(len(SIZES), 0)
    ax.spines[:].set_visible(False)
    ax.set_xticks([x + .5 for x in range(len(workers))], workers)
    ax.set_yticks([y + .5 for y in range(len(SIZES))], SIZES)
    ax.tick_params(length=0, pad=5, labelcolor=INK)
    ax.set_ylabel("Graph size (nodes)", color=INK)
    ax.set_xlabel("Requested workers", color=INK, labelpad=5)
    for x, (cores, band) in zip([0, len(BANDS[0][1])], BANDS):
        ax.text(x + len(band) / 2, -.16, f"{cores}-vCPU machine", ha="center",
                va="bottom", color=INK, fontsize=9, fontweight="bold")

    for y, n in enumerate(SIZES):
        for x, p in enumerate(workers):
            if (n, p) not in scheduled:
                continue
            a, b = wins[n, p], counts[n, p]
            if b == 0:
                color = NO_PAIRS
            elif a == b:
                color = ALL_WINS
            elif a == 0:
                color = NO_WINS
            else:
                color = SPLIT
            ax.add_patch(Rectangle((x, y), 1, 1, facecolor=color,
                                   edgecolor="white", linewidth=1.4))
            ax.text(x + .5, y + .5, f"{a}/{b}", ha="center", va="center",
                    color=INK, fontsize=9.3)
    for left, top, width, height in [(6, 0, 3, 3), (0, 3, 6, 3)]:
        ax.add_patch(Rectangle((left, top), width, height, facecolor=GRAY,
                               edgecolor="white", linewidth=1.4))
        ax.text(left + width / 2, top + height / 2, "Not scheduled", color="#52636B",
                ha="center", va="center", fontsize=8.4)

    fig.text(.55, .97, "Whydra faster / qualifying pairs", ha="center", va="top",
             color=INK, fontsize=10.3, fontweight="bold")
    fig.savefig(output, metadata={"Title": "Whydra end-to-end wins by graph size and worker count"})
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("attempts_csv", type=Path)
    parser.add_argument("pairs_csv", type=Path)
    parser.add_argument("output_pdf", type=Path)
    args = parser.parse_args()
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "pdf.fonttype": 42})
    scheduled, wins, counts = count_pairs(args.attempts_csv, args.pairs_csv)
    args.output_pdf.parent.mkdir(parents=True, exist_ok=True)
    draw(scheduled, wins, counts, args.output_pdf)


if __name__ == "__main__":
    main()
