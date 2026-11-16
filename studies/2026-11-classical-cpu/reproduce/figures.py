"""Redraw the paper figures, the alternatives catalog and the scaling supplement."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys


def main():
    study = Path(__file__).resolve().parents[1]
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=study / "figures")
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    data = study / "data"
    pilot = data / "seed0-exploratory"
    scripts = study / "reproduce"
    for args in (
        [scripts / "plot_pairs.py", data / "stage1/all-settings.csv", output],
        [scripts / "plot_pilot_catalog.py", pilot, output],
        [scripts / "plot_rank.py", pilot, output / "option-d-first-place.pdf"],
        [scripts / "plot_scaling.py", data / "scaling-results/attempts.csv",
         output / "S1-500-node-scaling.pdf"],
    ):
        subprocess.run([sys.executable, *args], check=True)


if __name__ == "__main__":
    main()
