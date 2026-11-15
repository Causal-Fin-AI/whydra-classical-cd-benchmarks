"""Redraw the four paper figures from the stored per-fit measurements."""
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
    serial = study / "data/stage1/all-settings.csv"
    parallel = study / "data/scaling-results/attempts.csv"
    scripts = study / "reproduce"
    for script, data, dest in [
        ("plot_serial.py", serial, output),
        ("plot_memory.py", serial, output / "03-single-worker-memory.pdf"),
        ("plot_scaling.py", parallel, output / "04-worker-scaling.pdf"),
    ]:
        subprocess.run([sys.executable, scripts / script, data, dest], check=True)


if __name__ == "__main__":
    main()
