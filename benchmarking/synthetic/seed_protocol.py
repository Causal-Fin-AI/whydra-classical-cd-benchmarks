"""Verify the reviewed one-seed comparison design before preparing or running fits."""

import hashlib
import json
from pathlib import Path

DEFAULT_PROTOCOL = Path(__file__).with_name("configs") / "comparison-seed0.json"
UNIT_FIELDS = ("id", "algorithm", "dataset_id", "variables", "graph_seed", "fits", "by_library", "design_ids")
JOB_FIELDS = ("kind", "cpu_budget", "instance_type", "memory_gib", "fits", "by_library", "worker_grid",
              "requested_workers", "reference_workers", "has_one_worker_baseline", "parallel_only")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def file_hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(value):
    return json.loads(Path(value).read_text()) if isinstance(value, (str, Path)) else value


def design_id(task):
    # Match comparison-plan.py: actual RAM resolves on the selected allocation.
    value = {key: item for key, item in task.items() if key not in {"id", "limits"}}
    limits = {key: item for key, item in task["limits"].items() if key != "memory_bytes"}
    value["limits"] = dict(limits, memory_fraction=.8)
    return digest(value)


def planned_tasks(configs, manifest):
    from run import plan, resolve_memory

    unique = {}
    for config in configs:
        for task in plan(resolve_memory(config, 512 * 2**30), manifest)[0]:
            unique[design_id(task)] = task
    return unique


def checked_file(root, relative):
    relative = Path(relative)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Seed-protocol input path must stay inside its dataset root")
    path = Path(root)
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError("Seed-protocol inputs must not be symbolic links")
    if not path.is_file():
        raise ValueError(f"Missing seed-protocol input: {relative}")
    return path


def validate_seed_protocol(configs, spec, manifest, *, data_root=None, protocol_path=DEFAULT_PROTOCOL):
    """Return a serializable receipt; raise ValueError on any seed/input/design drift.

    `configs` may contain dictionaries or JSON paths. `spec` is the prepared job
    or job spec. `manifest` may be a parsed object or its path. Pass `data_root`
    after extraction to verify every selected data/truth/recipe file as well.
    This plans tasks only; it never generates data or executes an algorithm.
    """
    protocol_path = Path(protocol_path)
    protocol = read(protocol_path)
    configs, spec = [read(value) for value in configs], read(spec)
    if protocol.get("schema") != 1 or protocol.get("graph_seed") != 0 or protocol.get("fit_seed") != 0:
        raise ValueError("Unsupported one-seed protocol")
    if isinstance(manifest, (str, Path)) and file_hash(manifest) != protocol["manifest_sha256"]:
        raise ValueError("Frozen dataset manifest bytes differ from the seed protocol")
    manifest = read(manifest)
    if digest(manifest) != protocol["manifest_canonical_sha256"]:
        raise ValueError("Frozen dataset manifest differs from the seed protocol")
    # Check the complete protocol, even when preparing just one graph size.
    streams = [value for entry in protocol["datasets"].values() for value in entry["rng_streams"].values()]
    if (len(streams) != 4 * len(protocol["datasets"]) or len(streams) != len(set(streams))
            or any(type(value) is not int or value < 0 for value in streams)):
        raise ValueError("The per-size graph/coefficient/sample/column RNG streams are not distinct")
    if sum(job["fits"] for job in protocol["jobs"].values()) != protocol["expected_fits"]:
        raise ValueError("Seed-protocol total fit count is inconsistent")
    selected = set()
    for config in configs:
        if config.get("repeat_seeds") != [0]:
            raise ValueError("The one-seed protocol requires explicit fit seed 0")
        if config.get("warmups", 0) != 0:
            raise ValueError("The one-seed protocol has no warmups")
        if config.get("limits", {}).get("memory_fraction") != .8 or "memory_bytes" in config["limits"]:
            raise ValueError("The one-seed protocol requires the 80% RAM policy")
        selectors = config.get("datasets", [])
        if not selectors or any(value not in protocol["datasets"] for value in selectors):
            raise ValueError("Dataset IDs must explicitly select pinned seed-0 cases")
        selected.update(selectors)
    cases = {case["id"]: case for case in manifest["cases"]}
    if len(cases) != len(manifest["cases"]):
        raise ValueError("Dataset manifest has duplicate IDs")
    sizes = set()
    dataset_receipts = []
    for case_id in sorted(selected):
        pinned = protocol["datasets"][case_id]
        case = cases.get(case_id)
        if case is None or digest(case) != pinned["case_metadata_sha256"] or case["seed"] != 0 or pinned["graph_seed"] != 0:
            raise ValueError(f"Seed-0 dataset identity differs: {case_id}")
        if case["files"] != pinned["files"] or case["path"] != pinned["case_path"]:
            raise ValueError(f"Seed-0 dataset file fingerprints differ: {case_id}")
        sizes.add(case["variables"])
        if data_root is not None:
            for name, expected in case["files"].items():
                if Path(name).name != name:
                    raise ValueError("Seed-protocol case filenames must be flat")
                path = checked_file(data_root, Path(case["path"]) / name)
                if file_hash(path) != expected:
                    raise ValueError(f"Seed-protocol data/truth fingerprint mismatch: {case_id}/{name}")
            recipe = read(checked_file(data_root, Path(case["path"]) / "recipe.json"))
            if digest(recipe.get("spec")) != pinned["recipe_spec_sha256"] or recipe.get("seeds") != pinned["rng_streams"]:
                raise ValueError(f"Saved generation recipe or RNG streams differ: {case_id}")
            if recipe.get("scmgen_commit") != protocol["scmgen_commit"]:
                raise ValueError(f"Saved SCMgen source pin differs: {case_id}")
        dataset_receipts.append(dict(id=case_id, graph_seed=0, files=case["files"], rng_streams=pinned["rng_streams"]))
    if len(sizes) != 1:
        raise ValueError("Each pinned job must contain exactly one graph size")
    job_key = f"n{sizes.pop()}"
    expected_job = protocol["jobs"].get(job_key)
    if expected_job is None or sorted(selected) != expected_job["dataset_ids"]:
        raise ValueError("Selected datasets differ from the pinned job")
    if any(spec.get(key) != expected_job[key] for key in JOB_FIELDS):
        raise ValueError("Job CPU/worker/library/count metadata differs from the pinned one-seed design")
    if len(configs) != expected_job["recipe_count"] or digest(sorted(digest(config) for config in configs)) != expected_job["recipes_sha256"]:
        raise ValueError("Recipe parameters, search settings or selected inputs differ from the pinned design")
    units = spec.get("units", [])
    if len({unit.get("id") for unit in units}) != len(units):
        raise ValueError("Job has duplicate comparison units")
    observed_units = sorted(({key: unit.get(key) for key in UNIT_FIELDS} for unit in units), key=lambda unit: unit["id"])
    if [unit["id"] for unit in observed_units] != expected_job["unit_ids"] or digest(observed_units) != expected_job["units_sha256"]:
        raise ValueError("Job algorithm/input/design IDs differ from the pinned comparison units")
    tasks = planned_tasks(configs, manifest)
    if digest(sorted(tasks)) != expected_job["design_ids_sha256"] or len(tasks) != expected_job["fits"]:
        raise ValueError("Actual runner task design differs from the pinned one-seed job")
    if any(task["seed"] != 0 or task["graph_seed"] != 0 or task["dataset_id"] not in selected for task in tasks.values()):
        raise ValueError("Actual runner graph seed or fit seed differs from 0")
    return dict(protocol=protocol["name"], protocol_sha256=file_hash(protocol_path), job=job_key,
                graph_seed=0, fit_seed=0, validated_fits=len(tasks), expected_total_fits=protocol["expected_fits"],
                manifest_sha256=protocol["manifest_sha256"], files_verified=data_root is not None,
                design_ids_sha256=digest(sorted(tasks)), datasets=dataset_receipts)
