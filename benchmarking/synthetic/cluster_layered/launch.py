"""Run the five-graph single-worker baseline or one seed of the multiprocessing sweep."""

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCHMARK = HERE.parent
MANIFEST_SHA256 = "046906f5650d63ebf4e01aca44e0667be083b422db7aff7426a3ea16745ff565"


def load_recipe(study, seed):
    recipe = json.loads((HERE / "recipes" / f"{study}.json").read_text())
    if study == "multi":
        recipe["datasets"] = [f"topology_layered_n100_seed{seed}"]
    return recipe


def load_prepared_image(work):
    receipt = work / "worker.id"
    if not receipt.exists():
        return "whydra-layered:cluster"
    image = receipt.read_text().strip()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise SystemExit(f"Invalid Docker image ID in {receipt}")
    check = subprocess.run(["docker", "image", "inspect", image], capture_output=True)
    if check.returncode:
        archive = work / "worker.tar.gz"
        if not archive.is_file():
            raise SystemExit(f"Image {image} is missing on this node. Load it or provide {archive}.")
        subprocess.run(["docker", "image", "load", "--input", str(archive)], check=True)
    # The runner inspects this exact ID before starting any fits, including after a load.
    return image


def main(argv=None):
    work = Path(os.environ.get("WHYDRA_WORK") or Path.home() / "whydra-layered-work")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("study", choices=("single", "multi"))
    parser.add_argument("--seed", type=int, choices=range(5), help="Graph seed for a multi-worker job.")
    parser.add_argument("--data", type=Path, default=os.environ.get("WHYDRA_DATA") or work / "datasets",
                        help="Frozen datasets directory (WHYDRA_DATA or datasets/ under WHYDRA_WORK).")
    parser.add_argument("--output", type=Path, default=os.environ.get("WHYDRA_OUTPUT") or work / "results",
                        help="Persistent result root (WHYDRA_OUTPUT or results/ under WHYDRA_WORK).")
    parser.add_argument("--image", default=os.environ.get("WHYDRA_IMAGE") or None,
                        help="Installed Docker worker tag or ID (WHYDRA_IMAGE). Otherwise use worker.id from "
                             "WHYDRA_WORK, or the local tag whydra-layered:cluster.")
    parser.add_argument("--dry-run", action="store_true", help="Verify the data and print the plan without Docker.")
    parser.add_argument("--hours", type=float, help="Session budget in hours (defaults: single 45, multi 48).")
    args = parser.parse_args(argv)
    single = args.study == "single"
    if single and args.seed is not None:
        parser.error("single includes all five seeds; use --seed with multi")
    if not single and args.seed is None:
        parser.error("multi requires --seed 0..4")

    # Keep --help available on an unprepared login node.
    if str(BENCHMARK) not in sys.path:
        sys.path.insert(0, str(BENCHMARK))
    import run as runner
    from common import file_hash

    data = args.data.resolve()
    manifest = data / "manifest.json"
    if not manifest.is_file() or file_hash(manifest) != MANIFEST_SHA256:
        parser.error(f"{manifest} must be the frozen five-graph layered manifest (SHA-256 {MANIFEST_SHA256})")

    recipe = load_recipe(args.study, args.seed)
    image = args.image
    if not args.dry_run:
        if sys.platform != "linux" or platform.machine() != "x86_64":
            parser.error("execution requires a Linux x86-64 compute node with a local Docker daemon")
        engine = json.loads(subprocess.check_output(["docker", "info", "--format", "{{json .}}"], text=True, timeout=15))
        if runner.docker_memory(engine)["memory_limit_bytes"] < recipe["limits"]["memory_bytes"]:
            parser.error("the allocation's 80% Docker memory budget is below the fixed per-fit recipe limit")
        if image is None:
            image = load_prepared_image(work)

    with tempfile.TemporaryDirectory(prefix="whydra-layered-") as tmp:
        config = Path(tmp) / "recipe.json"
        config.write_text(json.dumps(recipe, indent=2) + "\n")
        hours = args.hours if args.hours is not None else (45 if single else 48)
        command = ["--config", str(config), "--data", str(data), "--dataset-manifest-sha256", MANIFEST_SHA256,
                   "--runtime", "docker",
                   "--record-hardware-sessions", "--hours", str(hours)]
        if image is not None:
            command.extend(["--image", image])
        if args.dry_run:
            runner.main([*command, "--dry-run"])
            return

        output = args.output.resolve() / ("single" if single else f"multi/seed{args.seed}")
        command.extend(["--output", str(output)])
        if (output / "manifest.json").exists():
            command.append("--resume")
        print(f"Results: {output}", flush=True)
        runner.main(command)

    # The generic runner checkpoints at its session deadline and on interrupts.
    # Report an incomplete queue to the scheduler even if a partial report exists.
    progress = json.loads((output / "progress.json").read_text())
    count = 110 if single else 133
    if progress["state"] != "completed" or progress["completed"] != count or progress["total"] != count:
        raise SystemExit(f"{progress['completed']}/{count} attempts recorded ({progress['state']}). "
                         "Rerun with the same arguments to resume.")


if __name__ == "__main__":
    main()
