"""Compare Whydra to the fastest planned peer when every peer qualified."""

import argparse
import csv
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch


def read_rows(path):
    with path.open(newline="") as source:
        return list(csv.DictReader(source))


def rank_settings(directory):
    rows = read_rows(directory / "seed0-attempts.csv")
    attempts = {row["setting_id"]: row for row in rows}
    if len(rows) != len(attempts):
        raise ValueError("Pilot settings must have unique IDs")

    comparisons = defaultdict(list)
    for pair in read_rows(directory / "seed0-primary-pairs.csv"):
        comparisons[pair["whydra_id"]].append(pair)

    planned, outcomes, peer_counts = Counter(), defaultdict(Counter), defaultdict(list)
    for whydra_id, peers in comparisons.items():
        ref = attempts[whydra_id]
        nodes = int(ref["nodes"])
        planned[nodes] += 1
        if not all(pair["eligible_pair"] == "True" for pair in peers):
            continue
        matched = [attempts[pair["peer_id"]] for pair in peers]
        key = ("dataset_id", "algorithm", "fit_seed", "workers", "machine_vcpus")
        if len({peer["library"] for peer in matched}) != len(matched):
            raise ValueError("Multiple times for a planned competitor")
        for row in [ref, *matched]:
            if row["structural_outcome"] != "passed" or row["matches_reference_graph"] != "True":
                raise ValueError("A complete field includes a disqualified result")
            if any(row[field] != ref[field] for field in key):
                raise ValueError("Competitors ran different settings")
        fastest_peer = min(float(row["wall_seconds"]) for row in matched)
        gap = fastest_peer - float(ref["wall_seconds"])
        outcome = "close"
        if gap > 0.5:
            outcome = "whydra"
        elif gap < -0.5:
            outcome = "peer"
        outcomes[nodes][outcome] += 1
        peer_counts[nodes].append(len(matched))
    return planned, outcomes, peer_counts


def plot(directory, output):
    planned, outcomes, peer_counts = rank_settings(directory)
    sizes = sorted(planned)
    ink, quiet = "#20383C", "#536669"
    colors = {"whydra": "#227569", "close": "#D2D8D7", "peer": "#A95738"}
    labels = {"whydra": "Whydra faster", "close": "Within 0.5 s", "peer": "Peer faster"}
    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42,
                         "font.size": 9, "text.color": ink, "axes.labelcolor": ink})
    fig, ax = plt.subplots(figsize=(6.55, 3.15))
    fig.subplots_adjust(left=.145, right=.615, bottom=.225, top=.76)
    ax.spines[:].set_visible(False)
    ax.set_yticks(range(len(sizes)), labels=sizes)
    ax.set_ylim(len(sizes) - .5, -.5)
    max_count = max(1, max(sum(outcomes[n].values()) for n in sizes))
    ax.set_xlim(0, max_count + .1)
    ax.set_xticks(range(0, max_count + 1, 2))
    ax.set_axisbelow(True)
    ax.grid(axis="x", color="#E1E6E5", linewidth=.6)
    ax.tick_params(length=0, pad=5, colors=ink)
    ax.set_xlabel("Settings", labelpad=5)
    ax.set_ylabel("Graph size (nodes)", labelpad=6)
    handles = [Patch(facecolor=color, label=labels[name]) for name, color in colors.items()]
    fig.legend(handles=handles, loc="upper center", ncol=3, frameon=False,
               bbox_to_anchor=(.50, .985), handlelength=1.4, columnspacing=1.7)

    for head, x in [("Ranked / planned", 1.27), ("Peer count", 1.61)]:
        ax.text(x, 1.045, head, transform=ax.transAxes, ha="center", fontsize=8.4,
                fontweight="bold", color=ink)
    for y, nodes in enumerate(sizes):
        ranked = sum(outcomes[nodes].values())
        left = 0
        for name, color in colors.items():
            count = outcomes[nodes][name]
            if count:
                ax.barh(y, count, left=left, height=.58, color=color,
                        edgecolor="white", linewidth=.65)
                ax.text(left + count / 2, y, str(count), ha="center", va="center",
                        color=ink if name == "close" else "white", weight="bold")
                left += count
        if not ranked:
            ax.text(.12, y, "No complete comparison", va="center", fontsize=8,
                    color=quiet, bbox=dict(facecolor="white", edgecolor="none", pad=.3))
        peer_set = sorted(set(peer_counts[nodes]))
        peer_label = ", ".join(map(str, peer_set)) if peer_set else "—"
        for value, x in [(f"{ranked} / {planned[nodes]}", 1.27), (peer_label, 1.61)]:
            ax.text(x, y, value, transform=ax.get_yaxis_transform(), clip_on=False,
                    ha="center", va="center", fontsize=9, color=ink)
    output.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output, metadata={"Title": "Whydra against the fastest qualifying peer in complete fields"})
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pilot_directory", type=Path)
    parser.add_argument("output_pdf", type=Path)
    args = parser.parse_args()
    plot(args.pilot_directory, args.output_pdf)
