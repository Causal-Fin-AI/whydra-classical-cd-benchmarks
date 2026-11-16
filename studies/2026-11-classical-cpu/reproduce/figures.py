"""Redraw the combined classical CPU figure from the two archived studies."""
from argparse import ArgumentParser
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

from demo_plot_style import use_paper_style
from plot_pairs import draw_serial_panels, matched_runs
from worker_heatmaps import draw_worker_heatmaps


def main():
    study = Path(__file__).resolve().parents[1]
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=study / "figures" / "classic_causal_discovery_scmgen")
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    use_paper_style()
    fig = plt.figure(figsize=(7, 3.2))
    for x, title in ((.006, "(a)  One worker on 100-node graphs"),
                     (.445, "(b)  Worker sweep on one graph per size")):
        fig.text(x, .970, title, fontsize=10, weight="bold", va="center")
    fig.add_artist(Line2D([.427, .427], [.023, .987], color="#CCD0D5", lw=.55,
                          transform=fig.transFigure))
    data = study / "data"
    draw_serial_panels(fig, matched_runs(data / "stage1/all-settings.csv"))
    draw_worker_heatmaps(fig, data / "seed0-exploratory")
    fig.savefig(output / "classical-cpu-time-memory.pdf",
                metadata={"Title": "Time and peak memory by graph and requested worker count"})
    plt.close(fig)


if __name__ == "__main__":
    main()
