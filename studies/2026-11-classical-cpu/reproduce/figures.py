"""Redraw the three main figures and the five-seed scaling supplement."""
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
        [scripts / "plot_pilot.py", pilot / "seed0-attempts.csv",
         pilot / "seed0-primary-pairs.csv", output / "03-pilot-worker-comparisons.pdf"],
        [scripts / "plot_pilot_scaling.py", pilot / "seed0-attempts.csv",
         output / "03-pilot-pc-speedup.pdf"],
        [scripts / "plot_scaling.py", data / "scaling-results/attempts.csv",
         output / "S1-500-node-scaling.pdf"],
    ):
        subprocess.run([sys.executable, *args], check=True)


if __name__ == "__main__":
    main()
