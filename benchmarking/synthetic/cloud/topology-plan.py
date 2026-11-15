"""Plan one topology family's serial study, scaling pilot, or paired continuation."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

BENCH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BENCH))
from adapters import capability
from common import atomic_json, file_hash
from run import verify_inputs
from seed_protocol import digest, planned_tasks

FAMILIES = {"er", "scale_free", "blocks", "layered", "copying"}


def recipe(jobs, ids, parallel, timeout):
    value = json.loads((BENCH / "configs/comparison.json").read_text())
    libraries = {}
    for library, settings in value["libraries"].items():
        if library == "dodiscover":
            continue  # Pinned Fisher-Z failed its column-order test.
        algorithms = [
            a for a in settings["algorithms"]
            if (library != "andrey" or a == "PC")  # Other entries use the fast possible-D-SEP variant.
            and (not parallel or capability(library, a)["supports_parallel"])
        ]
        if algorithms:
            libraries[library] = dict(settings, algorithms=algorithms)
    value.update(datasets=ids, libraries=libraries, jobs=jobs, reference_workers=min(jobs),
                 capture_native_graph=True, order="comparison_pairs", pc_last=False)
    value["limits"].update(cpu_budget=32 if parallel else 1, timeout_seconds=timeout)
    return value


def prepare(pack, phase, output, hours, timeout, seeds=None):
    if not 0 < hours <= 24 or not 0 < timeout <= 86400:
        raise ValueError("Invalid session or fit duration")
    parallel = phase != "serial"
    if phase not in {"serial", "pilot", "remainder"}:
        raise ValueError("Unknown study phase")
    size, allocation = (500, 32) if parallel else (100, 4)
    expected_seeds = list(range(5, 10) if parallel else range(5))
    receipt = json.loads((pack / "receipt.json").read_text())
    family = receipt["family"]
    data, archive = pack / "datasets", pack / "datasets.tar.gz"
    manifest_path = data / "manifest.json"
    if file_hash(manifest_path) != receipt["manifest_sha256"] or file_hash(archive) != receipt["archive_sha256"]:
        raise ValueError("Input bytes differ from their generation receipt")
    manifest = json.loads(manifest_path.read_text())
    cases = {case["id"]: case for case in manifest["cases"]}
    if family not in FAMILIES or set(cases) != {f"topology_{family}_n{size}_seed{i}" for i in expected_seeds} or len(manifest["cases"]) != 5:
        raise ValueError("Expected exactly five frozen seeds for one topology and size")
    for seed in expected_seeds:
        case = cases[f"topology_{family}_n{size}_seed{seed}"]
        if (case["family"], case["suite"], case["seed"], len(case["nodes"]), case["rows"],
            case["hidden_nodes"], case["truth_status"].get("cpdag")) != (family, "topology", seed, size, 10000, [], "ok"):
            raise ValueError(f"Case metadata differs from the topology design: {case['id']}")
    verify_inputs(data, cases)
    selected = [5] if phase == "pilot" else expected_seeds
    if seeds is not None:
        if phase != "remainder" or not seeds or len(set(seeds)) != len(seeds) or set(seeds) - set(expected_seeds):
            raise ValueError("Only paired continuation jobs can select a subset of fresh seeds 5–9")
        selected = sorted(seeds)
    groups = {}
    for seed in selected:
        if phase == "serial":
            counts = (1,)
        elif phase == "pilot":
            counts = (8, 32)
        elif seed == 5:
            counts = (8, 12, 16, 24)  # Repeat the pilot baseline on the new physical allocation.
        else:
            counts = (8, 12, 16, 24, 32)
        groups.setdefault(counts, []).append(f"topology_{family}_n{size}_seed{seed}")
    configs = {f"recipe-{i}.json": recipe(list(counts), ids, parallel, timeout)
               for i, (counts, ids) in enumerate(groups.items())}
    tasks = planned_tasks(configs.values(), manifest)
    expected = (19 if parallel else 22) * sum(len(counts) * len(ids) for counts, ids in groups.items())
    if len(tasks) != expected:
        raise ValueError(f"Selected {len(tasks)} fits; expected {expected}")
    name = f"{phase}-{family.replace('_', '-')}-n{size}-s{selected[0]}-{selected[-1]}"
    by_library = dict(sorted(Counter(t["library"] for t in tasks.values()).items()))
    workers = sorted({t["n_jobs"] for t in tasks.values()})
    job = dict(name=name, kind="library_comparison", instance_type=f"c1.{allocation}",
               fit_cpu_budget=32 if parallel else 1, cpu_budget=allocation, memory_gib=allocation*8,
               topology_phase=phase, family=family, graph_seeds=selected, fit_seed=0,
               fit_timeout_seconds=timeout, configs=list(configs), hours=hours, by_library=by_library,
               fits=len(tasks), reference_workers=min(workers), worker_grid=workers,
               paired_baseline_repeats=19 if phase == "remainder" and 5 in selected else 0,
               dataset_archive_sha256=receipt["archive_sha256"], dataset_manifest_sha256=receipt["manifest_sha256"],
               design_ids_sha256=digest(sorted(tasks)), worst_case_fit_hours=len(tasks)*timeout/3600)
    if output.resolve().is_relative_to(BENCH.parents[1]):
        raise ValueError("Keep study plans and inputs outside the experiments checkout")
    folder = output / "jobs" / name
    folder.mkdir(parents=True, exist_ok=False)
    for filename, value in configs.items():
        atomic_json(folder / filename, value)
    atomic_json(folder / "job.json", job)
    atomic_json(output / "plan.json", job)
    return job


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-pack", type=Path, required=True)
    parser.add_argument("--phase", choices=["serial", "pilot", "remainder"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hours", type=float, required=True)
    parser.add_argument("--timeout-seconds", type=int, required=True)
    parser.add_argument("--seeds", type=int, nargs="+", help="Subset for one paired continuation allocation")
    args = parser.parse_args()
    print(json.dumps(prepare(args.dataset_pack, args.phase, args.output, args.hours, args.timeout_seconds, args.seeds), indent=2))
