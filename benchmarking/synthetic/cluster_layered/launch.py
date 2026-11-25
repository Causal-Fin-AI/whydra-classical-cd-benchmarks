"""Run the five-graph single-worker baseline or one seed of the multiprocessing sweep."""

import argparse
import json
import math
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
    parser.add_argument("study", choices=("single", "multi"), nargs="?")
    parser.add_argument("--seed", type=int, choices=range(5), help="Graph seed; required for multi, optional for single.")
    parser.add_argument("--group", action="append", help="Named group to run; repeat to combine groups. Default: all.")
    parser.add_argument("--groups-file", type=Path, default=HERE / "groups.json",
                        help="JSON file defining groups by library/algorithm pairs, workers, graph seeds or datasets.")
    parser.add_argument("--list-groups", action="store_true", help="Print available groups without loading data or Docker.")
    parser.add_argument("--workers", type=int, nargs="+", help="Select worker counts from the study's existing grid.")
    parser.add_argument("--timeout-minutes", type=float, default=30,
                        help="Wall-clock limit for each individual fit (default: 30 minutes).")
    parser.add_argument("--resource-profile", choices=("single", "multi"),
                        help="Use the single or multi CPU/RAM envelope; defaults to the study. Use multi for a comparable baseline.")
    parser.add_argument("--data", type=Path, default=os.environ.get("WHYDRA_DATA") or work / "datasets",
                        help="Frozen datasets directory (WHYDRA_DATA or datasets/ under WHYDRA_WORK).")
    parser.add_argument("--output", type=Path, default=os.environ.get("WHYDRA_OUTPUT") or work / "results",
                        help="Persistent result root (WHYDRA_OUTPUT or results/ under WHYDRA_WORK).")
    parser.add_argument("--image", default=os.environ.get("WHYDRA_IMAGE") or None,
                        help="Installed Docker worker tag or ID (WHYDRA_IMAGE). Otherwise use worker.id from "
                             "WHYDRA_WORK, or the local tag whydra-layered:cluster.")
    parser.add_argument("--dry-run", action="store_true", help="Verify the data and print the plan without Docker.")
    parser.add_argument("--hours", type=float, default=72, help="Session budget in hours (default: 72); rerun to resume.")
    args = parser.parse_args(argv)
    # Keep --help available on an unprepared login node.
    if str(BENCHMARK) not in sys.path:
        sys.path.insert(0, str(BENCHMARK))
    from cluster_layered.groups import load_groups, select_tasks

    try:
        groups = load_groups(args.groups_file)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if args.list_groups:
        print(json.dumps({"all": "All scheduled tasks, in group order, followed by unmatched tasks.",
                          **groups}, indent=2))
        return
    import run as runner
    from common import file_hash
    if args.study is None:
        parser.error("Choose single or multi")
    single = args.study == "single"
    if not single and args.seed is None:
        parser.error("multi requires --seed 0..4")
    if not math.isfinite(args.timeout_minutes) or args.timeout_minutes <= 0:
        parser.error("--timeout-minutes must be finite and positive")
    if not math.isfinite(args.hours) or args.hours <= 0:
        parser.error("--hours must be finite and positive")
    profile = args.resource_profile or args.study
    if not single and profile != "multi":
        parser.error("multi requires the multi resource profile")

    data = args.data.resolve()
    manifest = data / "manifest.json"
    if not manifest.is_file() or file_hash(manifest) != MANIFEST_SHA256:
        parser.error(f"{manifest} must be the frozen five-graph layered manifest (SHA-256 {MANIFEST_SHA256})")

    recipe = load_recipe(args.study, args.seed)
    seconds = args.timeout_minutes * 60
    recipe["limits"] = dict(load_recipe(profile, args.seed)["limits"],
                            timeout_seconds=int(seconds) if seconds.is_integer() else seconds)
    tasks, _ = runner.plan(recipe, json.loads(manifest.read_text()))
    if args.workers is not None and (len(set(args.workers)) != len(args.workers) or
            set(args.workers) - {task["n_jobs"] for task in tasks}):
        parser.error("--workers must select unique counts from this study's worker grid")
    try:
        selected = select_tasks(tasks, groups, args.group or ["all"], workers=args.workers, seed=args.seed)
    except ValueError as error:
        parser.error(str(error))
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
        selection = Path(tmp) / "selected-tasks.json"
        selection.write_text(json.dumps([task["id"] for task in selected]) + "\n")
        command = ["--config", str(config), "--data", str(data), "--dataset-manifest-sha256", MANIFEST_SHA256,
                   "--runtime", "docker",
                   "--record-hardware-sessions", "--hours", str(args.hours), "--select-tasks", str(selection)]
        if image is not None:
            command.extend(["--image", image])
        if args.dry_run:
            runner.main([*command, "--dry-run"])
            return

        directory = "single-32cpu" if single and profile == "multi" else ("single" if single else f"multi/seed{args.seed}")
        output = args.output.resolve() / directory
        command.extend(["--output", str(output)])
        if (output / "manifest.json").exists():
            command.append("--resume")
        print(f"Results: {output}", flush=True)
        runner.main(command)

    # The generic runner checkpoints at its session deadline and on interrupts.
    # Report an incomplete queue to the scheduler even if a partial report exists.
    progress = json.loads((output / "progress.json").read_text())
    count = len(selected)
    completed = progress.get("selected_completed", progress["completed"])
    if progress["state"] not in {"completed", "selection_completed"} or completed != count:
        raise SystemExit(f"{completed}/{count} selected attempts recorded ({progress['state']}). "
                         "Rerun with the same arguments to resume.")


if __name__ == "__main__":
    main()
