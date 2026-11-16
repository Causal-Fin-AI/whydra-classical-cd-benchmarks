"""Draw per-worker time and memory ratios for the first CPU experiment."""

import csv
import math
from pathlib import Path

import numpy as np
from matplotlib.cm import ScalarMappable
from matplotlib.colors import LinearSegmentedColormap, LogNorm


WORKERS = (1, 2, 4, 8, 12, 16, 32, 64, 128)
ROWS = (
    (10, "PC", "andrey"),
    (10, "PC", "causal-learn"),
    (10, "RFCI", "pcalg"),
    (10, "FCI", "causal-learn"),
    (10, "FCI+", "pcalg"),
    (20, "PC", "andrey"),
    (20, "PC", "causal-learn"),
    (200, "RFCI", "pcalg"),
    (500, "RFCI", "pcalg"),
)
KEY_FIELDS = ("dataset_id", "graph_seed", "fit_seed", "algorithm", "workers", "machine_vcpus")
# The unrestricted serial entry points in benchmarking/synthetic/adapters/__init__.py.
# bnlearn-python is also serial but its recorded depth-five profile is ineligible.
SERIAL_PEERS = frozenset({("PC", "causal-learn"), ("FCI", "causal-learn"), ("FCI+", "pcalg")})
SHARED_INPUT_FIELDS = ("dataset_id", "graph_seed", "fit_seed", "algorithm", "machine_vcpus",
                       "profile_id", "conditioning_depth")
INK = "#22272B"
MUTED = "#62686E"
PEER_NAMES = {"andrey": "Andrey", "causal-learn": "causal-learn", "pcalg": "pcalg"}


def read_worker_ratios(directory):
    """Join equal-worker pairs and fixed one-worker peers to the Whydra sweep."""
    directory = Path(directory)
    with (directory / "seed0-attempts.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    attempts = {row["setting_id"]: row for row in rows}
    if len(attempts) != len(rows):
        raise ValueError("Duplicate setting IDs in the worker experiment")
    with (directory / "seed0-primary-pairs.csv").open(newline="") as stream:
        scheduled_pairs = list(csv.DictReader(stream))

    def valid_unrestricted(row):
        return (row["raw_status"] == "ok"
                and row["structural_outcome"] == "passed"
                and row["matches_reference_graph"] == "True"
                and row["protocol_scientific_valid"] == "True"
                and row["conditioning_depth"] == "unrestricted"
                and bool(row["graph_hash"]))

    matched_pairs = []
    for pair in scheduled_pairs:
        whydra = attempts[pair["whydra_id"]]
        peer = attempts[pair["peer_id"]]
        if whydra["library"] != "whydra" or any(peer[key] != whydra[key] for key in KEY_FIELDS):
            raise ValueError("Different settings in a peer–Whydra pair")
        if pair["eligible_pair"] != "True":
            continue
        if not (valid_unrestricted(peer) and valid_unrestricted(whydra)):
            raise ValueError("Matched pair disagrees with the recorded structural audit")
        if peer["graph_hash"] == whydra["graph_hash"]:
            matched_pairs.append((peer, whydra))
    if len(matched_pairs) != 28:
        raise ValueError("Expected 28 qualifying equal-worker pairs")

    # Reuse each measured serial baseline only against the same input and machine.
    # The column records Whydra's worker count; the peer still has one worker.
    for peer in rows:
        if ((peer["algorithm"], peer["library"]) not in SERIAL_PEERS
                or peer["workers"] != "1" or not valid_unrestricted(peer)):
            continue
        for whydra in rows:
            if (whydra["library"] == "whydra" and int(whydra["workers"]) > 1
                    and valid_unrestricted(whydra)
                    and all(peer[key] == whydra[key] for key in SHARED_INPUT_FIELDS)
                    and peer["graph_hash"] == whydra["graph_hash"]):
                matched_pairs.append((peer, whydra))
    if len(matched_pairs) != 48:
        raise ValueError("Expected 20 additional fixed-serial comparisons")

    ratios = {}
    for peer, whydra in matched_pairs:
        group = int(peer["nodes"]), peer["algorithm"], peer["library"]
        cell = group, int(whydra["workers"])
        if group not in ROWS or cell[1] not in WORKERS:
            raise ValueError("Unexpected matched row or worker count")
        if cell in ratios:
            raise ValueError("Duplicate matched cell in the worker experiment")
        values = []
        for metric in ("wall_seconds", "peak_tree_pss_bytes"):
            numerator, denominator = float(peer[metric]), float(whydra[metric])
            if not all(math.isfinite(value) and value > 0 for value in (numerator, denominator)):
                raise ValueError(f"Invalid {metric} for {cell}")
            values.append(numerator / denominator)
        ratios[cell] = tuple(values)
    return ratios


def draw_worker_heatmaps(fig, directory):
    """Place two aligned heatmaps on the right of a 7 by 3.2-inch figure."""
    ratios = read_worker_ratios(directory)
    colors = LinearSegmentedColormap.from_list(
        "worker_ratio",
        ((0, "#8B3D20"), (.28, "#D89574"), (.5, "#F8F7F4"),
         (.72, "#8CA8CB"), (1, "#2C527D")),
    )
    colors.set_bad((1, 1, 1, 0))
    scale = LogNorm(vmin=1 / 16, vmax=16, clip=True)
    left, right = .635, .992
    label_x, nodes_x = .495, .445
    bottom_edges = (.518, .093)
    grid_height = .296

    for metric, (title, heading_y, bottom) in enumerate(
        (("End-to-end time", .870, bottom_edges[0]), ("Peak memory", .445, bottom_edges[1]))
    ):
        values = np.full((len(ROWS), len(WORKERS)), np.nan)
        for row, group in enumerate(ROWS):
            for col, workers in enumerate(WORKERS):
                if (group, workers) in ratios:
                    values[row, col] = ratios[group, workers][metric]
        ax = fig.add_axes((left, bottom, right - left, grid_height))
        ax.pcolormesh(np.arange(len(WORKERS) + 1) - .5, np.arange(len(ROWS) + 1) - .5,
                      np.ma.masked_invalid(values), cmap=colors, norm=scale, shading="flat",
                      edgecolors="white", linewidth=.5)
        ax.set_ylim(len(ROWS) - .5, -.5)
        ax.set_yticks([])
        ax.set_xticks(range(len(WORKERS)), [str(count) for count in WORKERS])
        ax.xaxis.tick_top()
        ax.tick_params(axis="x", length=0, pad=2, labelsize=6.9, colors=INK)
        ax.spines[:].set_visible(False)
        ax.set_xticks(np.arange(-.5, len(WORKERS)), minor=True)
        ax.set_yticks(np.arange(-.5, len(ROWS)), minor=True)
        ax.grid(False)
        ax.tick_params(which="minor", length=0)
        fig.text(.445, heading_y, title, va="center", fontsize=8.2, color=INK, weight="bold")
        fig.text((left + right) / 2, heading_y, "Whydra workers", ha="center",
                 va="center", fontsize=7.1, color=INK, weight="bold")
        for x, label in ((nodes_x, "Nodes"), (label_x, "Algorithm / peer")):
            fig.text(x, bottom + grid_height + .022, label, va="center",
                     fontsize=6.4, color=MUTED)

        for row, (nodes, algorithm, library) in enumerate(ROWS):
            y = bottom + grid_height * (1 - (row + .5) / len(ROWS))
            new_group = row == 0 or nodes != ROWS[row - 1][0]
            if new_group:
                fig.text(nodes_x, y, str(nodes), va="center", fontsize=7.1,
                         weight="bold", color=INK)
            suffix = "*" if (algorithm, library) in SERIAL_PEERS else ""
            fig.text(label_x, y, f"{algorithm} · {PEER_NAMES[library]}{suffix}", va="center",
                     fontsize=6.65, color=INK)
            for col in range(len(WORKERS)):
                value = values[row, col]
                if np.isnan(value):
                    continue
                label = f"{value:.2f}"
                rgba = colors(scale(value))
                rgb = np.asarray(rgba[:3])
                linear = np.where(rgb <= .04045, rgb / 12.92, ((rgb + .055) / 1.055) ** 2.4)
                luminance = np.dot(linear, [.2126, .7152, .0722])
                ink = "white" if luminance < .20 else "#13171B"
                ax.text(col, row, label, ha="center", va="center", color=ink, fontsize=6.95)

    key = fig.add_axes((.702, .039, .277, .019))
    colorbar = fig.colorbar(ScalarMappable(norm=scale, cmap=colors), cax=key, orientation="horizontal")
    colorbar.set_ticks((1 / 16, .25, 1, 4, 16), labels=("1/16×", "¼×", "1×", "4×", "16×"))
    colorbar.ax.tick_params(length=0, pad=2, labelsize=6.2, colors=MUTED)
    colorbar.ax.minorticks_off()
    colorbar.outline.set_visible(False)
    colorbar.solids.set_rasterized(False)
    colorbar.solids.set_edgecolor("face")
    fig.text(.702, .066, "Peer lower", fontsize=6.4, color="#8B3D20", va="center")
    fig.text(.979, .066, "Whydra lower", fontsize=6.4, color="#2C527D",
             ha="right", va="center")
    fig.text(.445, .052, "* Peer fixed at 1 worker", va="center", fontsize=6.8, color=MUTED)
    return ratios
