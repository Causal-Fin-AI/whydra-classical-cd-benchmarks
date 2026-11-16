"""Redraw the two figures for the classical CPU demo paper."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys


def main():
    study = Path(__file__).resolve().parents[1]
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=study / "figures" / "classic_causal_discovery_scmgen")
    output = parser.parse_args().output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    data = study / "data"
    scripts = study / "reproduce"
    subprocess.run([sys.executable, scripts / "plot_pairs.py",
                    data / "stage1/all-settings.csv", output], check=True)
    subprocess.run([sys.executable, scripts / "plot_pilot_time.py",
                    data / "seed0-exploratory", output / "02-matched-worker-times.pdf"], check=True)


if __name__ == "__main__":
    main()
