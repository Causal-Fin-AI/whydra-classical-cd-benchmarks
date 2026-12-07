"""Plan or run synthetic experiments, checkpointing every successful or failed fit."""

import argparse
import fcntl
import fnmatch
import hashlib
import json
import math
import os
import platform
import random
import re
import signal
import shutil
import subprocess
import sys
import time
import uuid
from collections import Counter
from pathlib import Path

from adapters import R_LIBRARIES
from common import atomic_json, digest, file_hash, inside, source_identity, profile_hash
from isolated import run_isolated
from monitor import datasphere_memory, load_memory_policy, system_info
from containers import cleanup, recover, require_idle, verify_whydra_image, whydra_pin, RUN_LABEL, OWNER_LABEL

HERE = Path(__file__).resolve().parent
FINISHED = {"ok", "failed", "timeout", "memory_limit", "pid_limit", "unsupported", "missing_dependency",
            "invalid_graph", "log_limit", "skipped_memory"}


def resolve_memory(config, memory_bytes=None):
    limits = config["limits"]
    if "memory_fraction" in limits:
        if limits["memory_fraction"] != .8 or "memory_bytes" in limits:
            raise ValueError("Specify memory_fraction 0.8 or a fixed memory_bytes value")
        if memory_bytes is None:
            memory_bytes = datasphere_memory()["memory_limit_bytes"]
    if memory_bytes is None:
        return config  # Existing fixed-size Docker/native recipes keep their identity.
    if type(memory_bytes) is not int or memory_bytes < 1:
        raise ValueError("Worker RAM budget must be a positive number of bytes")
    resolved = dict(limits)
    resolved.pop("memory_fraction", None)
    if "memory_bytes" in limits:
        # A custom fit may request less than the instance-wide maximum.
        requested = limits["memory_bytes"]
        if type(requested) not in (int, float) or not math.isfinite(requested) or requested <= 0:
            raise ValueError("memory_bytes must be finite and positive")
        memory_bytes = min(requested, memory_bytes)
    resolved["memory_bytes"] = memory_bytes
    return dict(config, limits=resolved)


def docker_memory(engine):
    """Resolve the daemon's RAM ceiling and retain the capacity used for the budget."""
    physical = engine.get("MemTotal")
    if type(physical) is not int or physical <= 0:
        raise ValueError("Docker did not report the daemon's physical RAM capacity")
    policy = dict(physical_bytes=physical, daemon_physical_bytes=physical,
                  effective_bytes=physical, cgroup_limit_bytes=None, cgroup_counters=[],
                  reserve_percent=20, scope="Docker daemon")
    if sys.platform == "linux":
        # The dedicated VM uses its local daemon. A restricted host/container
        # must not claim RAM outside its own visible cgroup allocation.
        host = datasphere_memory()
        policy.update(host_physical_bytes=host["physical_bytes"],
                      cgroup_limit_bytes=host["cgroup_limit_bytes"],
                      cgroup_counters=host["cgroup_counters"],
                      effective_bytes=min(physical, host["effective_bytes"]),
                      scope="Local Docker daemon and coordinator cgroup")
    policy["memory_limit_bytes"] = policy["effective_bytes"] * 4 // 5
    if policy["memory_limit_bytes"] <= 0:
        raise ValueError("The Docker runtime has no usable worker RAM")
    return policy


def paired_small_first(tasks):
    """Finish small graph pairs before spending the deadline on larger inputs."""
    return sorted(tasks, key=lambda task: (len(task["nodes"]), task["dataset_id"],
                  task["library"], task["algorithm"], task["seed"],
                  task["n_jobs"] != task.get("reference_workers", 1), task["n_jobs"]))


def comparison_order(task):
    parameters = task['parameters']
    # Obtain comparable baselines across algorithms before increasing the worker count.
    # PC covers the most peer libraries, so it gives the earliest check on the runtime.
    return (len(task['nodes']), task['dataset_id'], task['seed'],
            task['n_jobs'] != task.get('reference_workers', 1), task['n_jobs'],
            task['algorithm'] != 'PC', task['algorithm'], parameters.get('profile', ''),
            task['library'] != 'whydra', task['library'])


def workers_descending(tasks, execution_priority):
    """Run larger worker pools first, using a recorded library/algorithm ranking."""
    if not isinstance(execution_priority, list) or not execution_priority:
        raise ValueError("workers_descending requires an execution_priority list")
    if any(not isinstance(pair, list) or len(pair) != 2
           or any(not isinstance(value, str) or not value for value in pair)
           for pair in execution_priority):
        raise ValueError("execution_priority entries must be [library, algorithm] string pairs")
    pairs = [tuple(pair) for pair in execution_priority]
    if len(set(pairs)) != len(pairs):
        raise ValueError("execution_priority contains duplicate library/algorithm pairs")
    missing = {(task["library"], task["algorithm"]) for task in tasks} - set(pairs)
    if missing:
        raise ValueError(f"execution_priority is missing scheduled pairs: {sorted(missing)}")
    ranks = {pair: rank for rank, pair in enumerate(pairs)}
    return sorted(tasks, key=lambda task: (
        -task["n_jobs"], ranks[(task["library"], task["algorithm"])],
        task["graph_seed"], task["dataset_id"], task["seed"], profile_hash(task)))


def plan(config, manifest):
    from adapters import CAPABILITIES, MAX_WORKERS, validate_request

    config = dict(config, limits={"timeout_seconds": 1800, **config["limits"]})
    config = resolve_memory(config)
    order = config.get("order", "random")
    if order not in {"random", "paired_small_first", "comparison_pairs", "workers_descending"}:
        raise ValueError("order must be random, paired_small_first, comparison_pairs or workers_descending")
    workers = config["jobs"]
    seeds = config.get("repeat_seeds", [0])
    reference_workers = config.get("reference_workers", 1)
    if type(reference_workers) is not int or not 1 <= reference_workers <= MAX_WORKERS:
        raise ValueError(f"reference_workers must be an integer from 1 to {MAX_WORKERS}.")
    if not workers or any(type(n) is not int or not 1 <= n <= MAX_WORKERS for n in workers):
        raise ValueError(f"Workers must be integers from 1 to {MAX_WORKERS}.")
    if not seeds or any(type(n) is not int or not 0 <= n < 2**32 for n in seeds):
        raise ValueError("Repeat seeds must be integers in [0, 2**32).")
    if len(set(workers)) != len(workers) or len(set(seeds)) != len(seeds):
        raise ValueError("Duplicate worker counts or repeat seeds.")
    limits = config["limits"]
    for key in ("timeout_seconds", "memory_bytes", "minimum_available_ram_bytes", "minimum_disk_free_bytes",
                "sample_seconds", "cpu_budget", "pids"):
        value = limits[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{key} must be finite and positive.")
    if limits["sample_seconds"] > 5 or limits["sample_seconds"] < .05:
        raise ValueError("Use a resource sampling interval between .05 and 5 seconds.")
    if type(limits["cpu_budget"]) is not int or type(limits["pids"]) is not int:
        raise ValueError("CPU budget and process limit must be integers.")
    patterns = config.get("datasets", ["*"])
    cases = manifest["cases"]
    for pattern in patterns:
        if not any(fnmatch.fnmatchcase(case["id"], pattern) for case in cases):
            raise ValueError(f"Dataset selector matches nothing: {pattern}")
    cases = [case for case in cases if any(fnmatch.fnmatchcase(case["id"], p) for p in patterns)]
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("Duplicate dataset IDs.")
    tasks = []
    for library, options in config["libraries"].items():
        for algorithm in options["algorithms"]:
            capability = CAPABILITIES.get(library)
            if capability is None or algorithm not in capability["algorithms"]:
                raise ValueError(f"Unsupported library/algorithm: {library}/{algorithm}")
            parallel = capability["parallel"] and algorithm not in capability.get("sequential_algorithms", [])
            counts = options.get("jobs", workers) if parallel else [1]
            actual_reference = reference_workers if parallel else 1
            if "reference_workers" in config and actual_reference not in counts:
                raise ValueError(f"{library}/{algorithm} must include its declared reference_workers in the worker grid.")
            for case in cases:
                if case.get("hidden_nodes") and algorithm in {"PC", "RAI"}:
                    continue  # Their main comparison assumes all common causes are observed.
                for seed in seeds:
                    for jobs in counts:
                        task = dict(library=library, algorithm=algorithm, n_jobs=jobs, seed=seed,
                                    dataset_id=case["id"], nodes=case["nodes"],
                                    graph_seed=case["seed"], family=case["family"], suite=case["suite"],
                                    parameters=options.get("parameters", {}), limits=limits)
                        if "reference_workers" in config:
                            # Sequential implementations expose only one worker, regardless of the shared grid.
                            task["reference_workers"] = actual_reference
                        if config.get("capture_native_graph"):
                            task["capture_native_graph"] = True
                        validate_request(task)
                        task["id"] = digest(task)[:20]
                        tasks.append(task)
    if not tasks or len({task["id"] for task in tasks}) != len(tasks):
        raise ValueError("Empty or duplicate experiments.")
    if order == "workers_descending":
        tasks = workers_descending(tasks, config.get("execution_priority"))
    elif order == "comparison_pairs":
        tasks.sort(key=comparison_order)
    elif order == "paired_small_first":
        tasks = paired_small_first(tasks)
    else:
        rng = random.Random(config.get("order_seed", 42))
        rng.shuffle(tasks)
        if config.get("pc_last", True):
            tasks.sort(key=lambda task: task["algorithm"] == "PC")
    return tasks, {case["id"]: case for case in cases}


def verify_inputs(root, cases):
    for case in cases.values():
        folder = inside(root, case["path"])
        required = {"data.npy", "data.csv", "recipe.json", "adjacency.npy"}
        required.update(f"truth_{kind}.json" for kind, status in case["truth_status"].items() if status == "ok")
        if not required <= set(case["files"]):
            raise ValueError(f"Required file hashes are missing from {case['id']}")
        for relative, expected in case["files"].items():
            if file_hash(inside(folder, relative)) != expected:
                raise ValueError(f"Input hash mismatch: {case['id']}/{relative}")


def native_identity(tasks, venvs, override, rscript):
    """A resumed local smoke test must not silently switch Python or packages."""
    r_probe = ('write.csv(installed.packages()[,c("Package","Version")],stdout(),row.names=FALSE);'
               'roots<-vapply(c("pcalg","bnlearn","jsonlite"{extra}),find.package,character(1));'
               'files<-sort(unlist(lapply(roots,list.files,recursive=TRUE,full.names=TRUE)));'
               'write.csv(tools::md5sum(files),stdout())')
    results = {}
    for library in sorted({task["library"] for task in tasks}):
        command = ([rscript, "--vanilla", "-e", r_probe.format(extra=',"ParallelPC"' if library == "parallelpc" else '')]
                   if library in R_LIBRARIES else
                   [override or str(venvs / library / "bin/python"), "-I", str(HERE / "fingerprint.py"), library])
        try:
            result = subprocess.run(command, text=True, capture_output=True, timeout=60)
            results[library] = dict(command=command, returncode=result.returncode, output_hash=digest(result.stdout))
            if library == "whydra":
                if result.returncode:
                    raise ValueError("Could not verify the native Whydra worker")
                pins = json.loads((HERE / "env/sources.json").read_text())["packages"]
                pin = next(p for p in pins if p["name"] == "whydra")
                expected = pin["version"]
                report = json.loads(result.stdout)
                packages = report["packages"]
                actual = next((v for k, v in packages.items() if k.lower() == "whydra"), None)
                if actual != expected:
                    raise ValueError(f"Native Whydra worker has {actual}, expected {expected}. Rebuild the worker.")
                # Match the release Python files, including the RAI wrapper, before any timing.
                files = {k: v for k, v in report["files"].items() if k.endswith(".py")}
                if digest(files) != pin["python_sha256"]:
                    raise ValueError("Native Whydra Python sources differ from the pinned release")
                results[library]["whydra_version"] = actual
        except (OSError, subprocess.TimeoutExpired) as error:
            if library == "whydra":
                raise ValueError("Could not verify the native Whydra worker") from error
            results[library] = dict(command=command, unavailable=type(error).__name__)
    return results


def datasphere_cpu_set(limits, available):
    """Use the same CPU budget for the one-worker baseline and parallel settings."""
    budget = limits["cpu_budget"]
    cpus = limits.get("cpu_set", sorted(available)[:budget])
    if len(cpus) != budget or len(set(cpus)) != budget or not set(cpus).issubset(available):
        raise ValueError(f"This study needs {budget} distinct available logical CPUs")
    return list(cpus)


def datasphere_pin(source_path):
    expected = whydra_pin((HERE / "env/sources.json").read_text(), "checkout")
    installed = whydra_pin(source_path.read_text(), "frozen runtime")
    spec = json.loads((HERE / "configs/server80.json").read_text())
    if installed != expected or expected["revision"] != spec["whydra_revision"]:
        raise ValueError("DataSphere runtime differs from the frozen Whydra source")
    return installed


def datasphere_environments(tasks, venvs, rscript):
    environments = native_identity(tasks, venvs, None, rscript)
    for library, result in environments.items():
        if result.get("returncode") != 0:
            raise ValueError(f"Cannot identify the pinned {library} runtime")
        # The uploaded checkout location is temporary. Compare package/binary
        # fingerprints instead of path names when resuming on a new allocation.
        result.pop("command", None)
    if "whydra" in environments:
        probe = ("import hashlib,json; from whydra.algorithms.graph_core import _fisher_native, native_fisher; "
                 "f=open(_fisher_native.__file__,'rb'); print(json.dumps(dict(sha256=hashlib.file_digest(f,'sha256').hexdigest(),"
                 "math_compatible=native_fisher.NATIVE_MATH_COMPATIBLE)))")
        native = subprocess.check_output([str(venvs / "whydra/bin/python"), "-I", "-c", probe], text=True, timeout=60)
        environments["whydra"]["native_fisher"] = json.loads(native)
    return environments


def datasphere_hardware(system):
    # A new job can resume an archived run on the same CPU model and allocation.
    # Host identifiers and complete topology remain in each session's record.
    return {key: system[key] for key in ("platform", "machine", "cpu")} | {
        "available_cpus": len(os.sched_getaffinity(0))}


def docker_fit(task, case, root, output, image, run_id):
    request = {**task, "data_path": "/data/" + case["path"] + "/data.npy"}
    if task["library"] in R_LIBRARIES:
        request["data_path"] = request["data_path"].replace("data.npy", "data.csv")
    atomic_json(output / "request.json", request)
    name = "whydra-fit-" + run_id + "-" + task["id"]
    atomic_json(output / "container.json", dict(name=name, run_id=run_id))
    limits = task["limits"]
    cpu_set = limits.get("cpu_set")
    if cpu_set is None and sys.platform == "linux":
        available = sorted(os.sched_getaffinity(0))
        if len(available) < limits["cpu_budget"]:
            return dict(status="unsupported", error="Host CPU allocation is smaller than the configured CPU budget.")
        cpu_set = available[:limits["cpu_budget"]]
    user = os.getuid() or 10001
    group = os.getgid() if os.getuid() else 10001
    if os.getuid() == 0:
        os.chown(output, user, group)
        os.chown(output / "request.json", user, group)
    command = ["docker", "run", "--name", name, "--label", f"{RUN_LABEL}={run_id}",
               "--label", f"{OWNER_LABEL}={os.getuid()}", "--pull", "never", "--init", "--network", "none",
               "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "--user", f"{user}:{group}", "--memory", str(limits["memory_bytes"]),
               "--memory-swap", str(limits["memory_bytes"]), "--cpus", str(limits["cpu_budget"]),
               "--pids-limit", str(limits["pids"]), "--shm-size", "1g",
               "--tmpfs", "/tmp:rw,nosuid,nodev,size=1g", "--env", "HOME=/tmp", "--env", "BENCH_CONTAINER=1",
               "--mount", f"type=bind,src={root},dst=/data,readonly",
               "--mount", f"type=bind,src={output},dst=/output",
               "--entrypoint", "/opt/venvs/core/bin/python", image, "/opt/benchmark/isolated.py",
               "--request", "/output/request.json", "--output", "/output"]
    if cpu_set is not None:
        if not isinstance(cpu_set, list) or not cpu_set or any(type(cpu) is not int or cpu < 0 for cpu in cpu_set):
            raise ValueError("cpu_set must be a nonempty list of nonnegative logical CPU IDs.")
        command[2:2] = ["--cpuset-cpus", ",".join(map(str, cpu_set))]
    started = time.monotonic()
    try:
        with (output / "container.log").open("w") as stream:
            completed = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT,
                                       timeout=limits["timeout_seconds"] + 60)
        state = json.loads(subprocess.check_output(["docker", "inspect", "--format", "{{json .State}}", name], text=True, timeout=15))
        result_path = output / "result.json"
        result = json.loads(result_path.read_text()) if result_path.exists() else dict(status="failed", error="Container produced no result.")
        if state.get("OOMKilled"):
            result.update(status="memory_limit", error="Docker enforced the per-experiment RAM limit.")
        elif completed.returncode:
            result.update(status="failed", error=f"Container exited with code {completed.returncode}.")
        result["container_state"] = state
    except subprocess.TimeoutExpired:
        result = dict(status="timeout", error="Container exceeded its wall-clock limit and shutdown grace.")
    except KeyboardInterrupt:
        result = dict(status="interrupted", error="Interrupted by the user.")
    except Exception as error:
        result = dict(status="failed", error=f"Container launch failed: {error}")
    finally:
        try:
            cleanup(name, run_id)
            result["cleanup_confirmed"] = True
        except Exception as error:
            result.update(status="cleanup_failed", cleanup_confirmed=False,
                          error=f"Cannot confirm container cleanup: {error}")
    result["total_seconds"] = time.monotonic() - started
    result["cpu_set"] = cpu_set
    return result


def score_result(result, task, case, root):
    from graphs import canonical_graph, graph_hash, score_graph

    if result["status"] != "ok":
        return result
    try:
        seconds = result.get("fit_seconds")
        if not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("Successful fit must contain a finite positive fit_seconds value.")
        graph = canonical_graph(result["graph"])
        if set(graph["nodes"]) != set(case["nodes"]):
            raise ValueError("Returned graph has different nodes from the input.")
        result.update(graph=graph, graph_hash=graph_hash(graph))
        kind = "cpdag" if task["algorithm"] in {"PC", "RAI"} else "pag"
        truth_path = inside(inside(root, case["path"]), f"truth_{kind}.json")
    except Exception as error:
        result.update(status="invalid_graph", error=f"Graph validation/scoring failed: {error}")
        return result
    if case["truth_status"].get(kind) == "ok":
        try:
            result["metrics"] = score_graph(json.loads(truth_path.read_text()), graph)
            result["accuracy_status"] = "ok"
        except Exception as error:
            result.update(accuracy_status="scoring_error", accuracy_error=str(error))
    else:
        result["accuracy_status"] = "truth_unavailable"
    return result


def directory_bytes(folder):
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file() and not p.is_symlink())


class CheckpointBudget:
    """Stop between fits while the session's files still fit the job output channel."""

    def __init__(self, folder, growth, maximum):
        self.growth, self.maximum = growth, maximum
        self.start = self.total = directory_bytes(folder)
        self.reason = None

    def exhausted(self):
        if self.total >= self.maximum or self.total - self.start >= self.growth:
            self.reason = "checkpoint_size"
        return self.reason is not None


def run_queue(tasks, cases, output, execute, progress, *, resume=False, deadline=None, checkpoint=None,
              hardware_session=None, selected_ids=None):
    if selected_ids is not None:
        by_id = {task["id"]: task for task in tasks}
        selected = set(selected_ids)
        if not selected or len(selected) != len(selected_ids) or selected - by_id.keys():
            raise ValueError("Selected task IDs must be unique IDs from this experiment plan")
        tasks = [by_id[key] for key in selected_ids] + [task for task in tasks if task["id"] not in selected]
    memory_limited = set()
    records = []
    completed_ids = set()
    if resume:
        for task in tasks:
            result_path = output / "settings" / task["id"] / "record.json"
            if not result_path.exists():
                continue
            record = json.loads(result_path.read_text())
            if record["task"] != task:
                raise ValueError("Saved task changed; use a new result directory.")
            if record["result"]["status"] in FINISHED:
                records.append(record)
                completed_ids.add(task["id"])
                if record["result"]["status"] == "memory_limit":
                    memory_limited.add((task["library"], task["algorithm"], task["dataset_id"], task["n_jobs"], profile_hash(task)))
    for task in tasks:
        folder = output / "settings" / task["id"]
        result_path = folder / "record.json"
        if task["id"] in completed_ids:
            continue
        if selected_ids is not None and task["id"] not in selected:
            continue
        if (deadline is not None and time.monotonic() >= deadline) or (checkpoint and checkpoint.exhausted()):
            progress(records, None, "budget_exhausted")
            return records
        initial_bytes = directory_bytes(folder) if checkpoint and folder.exists() else 0
        # A crash can leave a graph and worker files without the final record.
        if resume and folder.exists() and any(p.name != "attempts" for p in folder.iterdir()):
            archive = folder / "attempts" / str(time.time_ns())
            archive.mkdir(parents=True)
            for path in list(folder.iterdir()):
                if path.name != "attempts":
                    path.replace(archive / path.name)
        folder.mkdir(parents=True, exist_ok=True)
        setting = task["library"], task["algorithm"], task["dataset_id"], task["n_jobs"], profile_hash(task)
        progress(records, task, "running")
        if setting in memory_limited:
            result = dict(status="skipped_memory", error="An earlier repeat of this exact setting exceeded RAM.")
        else:
            try:
                result = execute(task, cases[task["dataset_id"]], folder)
            except KeyboardInterrupt:
                result = dict(status="interrupted", error="Interrupted by the user.")
            except Exception as error:
                result = dict(status="failed", error=f"{type(error).__name__}: {error}")
        if result["status"] == "memory_limit":
            memory_limited.add(setting)
        if hardware_session is not None:
            result["hardware_session"] = hardware_session
        record = dict(task=task, result=result)
        if result.get("graph_hash") and result.get("graph") is not None:
            atomic_json(folder / "graph.json", result["graph"])
        atomic_json(result_path, record)
        if checkpoint:
            checkpoint.total += directory_bytes(folder) - initial_bytes
        records.append(record)
        print(f"{len(records)}/{len(tasks)} {task['library']}/{task['algorithm']} {task['dataset_id']} "
              f"workers={task['n_jobs']}: {result['status']}", flush=True)
        if result["status"] in {"interrupted", "disk_limit", "system_pressure", "cleanup_failed", "input_changed", "budget_limit"}:
            progress(records, None, "paused")
            return records
    progress(records, None, "completed" if len(records) == len(tasks) else "selection_completed")
    return records


def verify_resume_identity(previous, current):
    if current.get("record_hardware_sessions") and current["runtime"] == "docker":
        # Only the measured VM hardware may change. The pinned image, source,
        # inputs, original recipe bytes and resolved per-fit limits still bind.
        previous = {key: value for key, value in previous.items() if key != "hardware"}
        current = {key: value for key, value in current.items() if key != "hardware"}
    if previous != current:
        raise ValueError("Code, config, hardware, environment or inputs changed; resume refused.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True, action="append",
                        help="Repeat to combine recipes; identical experiments run only once.")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--dataset-manifest-sha256", help="Explicit reviewed dataset release; DataSphere defaults to server80")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--runtime", choices=["docker", "native", "datasphere"], default="docker")
    parser.add_argument("--image", default="whydra-synthetic:locked")
    parser.add_argument("--memory-policy", type=Path,
                        help="Root-measured RAM evidence for the current DataSphere allocation")
    parser.add_argument("--venvs", type=Path, default=Path("/opt/venvs"))
    parser.add_argument("--native-python", help="Use one existing environment for a small local smoke test.")
    parser.add_argument("--rscript", default="Rscript")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--record-hardware-sessions", action="store_true",
                        help="Allow resume on a replacement Linux x86-64 Docker VM and record each fit's hardware session")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--select-tasks", type=Path,
                        help="JSON list of task IDs to execute in this session, in order; the full plan is preserved")
    parser.add_argument("--groups-file", type=Path, help="JSON group definitions for this experiment matrix")
    parser.add_argument("--group", action="append", help="Select a named group; repeat to combine groups (requires --groups-file)")
    parser.add_argument("--timeout-minutes", type=float,
                        help="Override the per-fit timeout in every recipe. Recipes without a limit default to 30 minutes.")
    parser.add_argument("--hours", type=float, default=24, help="Wall-clock budget for this session; resume starts a new budget.")
    parser.add_argument("--checkpoint-growth-bytes", type=int, default=512 * 2**20,
                        help="DataSphere session output growth budget, checked after each fit")
    parser.add_argument("--checkpoint-max-bytes", type=int, default=3 * 2**30,
                        help="DataSphere total working result size budget, checked after each fit")
    args = parser.parse_args(argv)
    if not math.isfinite(args.hours) or args.hours <= 0:
        parser.error("--hours must be finite and positive")
    if args.timeout_minutes is not None and (not math.isfinite(args.timeout_minutes) or args.timeout_minutes <= 0):
        parser.error("--timeout-minutes must be finite and positive")
    if args.group and args.groups_file is None:
        parser.error("--group requires --groups-file")
    if args.select_tasks is not None and args.groups_file is not None:
        parser.error("Choose --select-tasks or --groups-file")
    if args.memory_policy is not None and args.runtime != "datasphere":
        parser.error("--memory-policy is only valid for DataSphere")
    if args.record_hardware_sessions and args.runtime != "docker":
        parser.error("--record-hardware-sessions requires Docker")
    root = args.data.resolve()
    configs = [json.loads(path.read_text()) for path in args.config]
    for config in configs:
        config["limits"].setdefault("timeout_seconds", 1800)
        if args.timeout_minutes is not None:
            seconds = args.timeout_minutes * 60
            config["limits"]["timeout_seconds"] = int(seconds) if seconds.is_integer() else seconds
    engine = memory = None
    if args.runtime == "datasphere":
        memory = load_memory_policy(args.memory_policy) if args.memory_policy is not None else datasphere_memory()
        configs = [resolve_memory(config, memory["memory_limit_bytes"]) for config in configs]
    elif args.runtime == "docker" and not args.dry_run:
        engine = json.loads(subprocess.check_output(["docker", "info", "--format", "{{json .}}"], text=True, timeout=15))
        memory = docker_memory(engine)
        configs = [resolve_memory(config, memory["memory_limit_bytes"]) for config in configs]
    else:
        if any("memory_fraction" in config["limits"] for config in configs):
            memory = datasphere_memory()
            if args.runtime == "docker":
                memory = dict(memory, scope="Dry-run coordinator estimate; daemon RAM resolved at launch")
        configs = [resolve_memory(config, memory["memory_limit_bytes"])
                   if memory is not None and "memory_fraction" in config["limits"] else resolve_memory(config)
                   for config in configs]
    manifest_bytes = (root / "manifest.json").read_bytes()
    expected_manifest = args.dataset_manifest_sha256
    if args.runtime == "datasphere" and expected_manifest is None:
        expected_manifest = json.loads((HERE / "configs/server80.json").read_text())["dataset_manifest_sha256"]
    if expected_manifest is not None and hashlib.sha256(manifest_bytes).hexdigest() != expected_manifest:
        parser.error("Inputs differ from the reviewed dataset manifest")
    manifest = json.loads(manifest_bytes)
    unique, cases = {}, {}
    for config in configs:
        selected_tasks, selected_cases = plan(config, manifest)
        unique.update({task["id"]: task for task in selected_tasks})
        cases.update(selected_cases)
    tasks = list(unique.values())
    if any(config.get("order") == "workers_descending" for config in configs):
        priority = configs[0].get("execution_priority")
        if any(config.get("order") != "workers_descending"
               or config.get("execution_priority") != priority for config in configs):
            raise ValueError("Combined workers_descending recipes must share their order and execution_priority")
        tasks = workers_descending(tasks, priority)
    elif all(config.get("order") == "comparison_pairs" for config in configs):
        tasks.sort(key=comparison_order)
    elif all(config.get("order", "random") == "paired_small_first" for config in configs):
        tasks = paired_small_first(tasks)
    elif (all(config.get("order", "random") != "paired_small_first" for config in configs)
          and all(config.get("pc_last", True) for config in configs)):
        tasks.sort(key=lambda task: task["algorithm"] == "PC")
    verify_inputs(root, cases)
    selected_ids = None
    selected_tasks = tasks
    if args.select_tasks is not None:
        selected_ids = json.loads(args.select_tasks.read_text())
        if (not isinstance(selected_ids, list) or not selected_ids or
                any(not isinstance(key, str) for key in selected_ids) or
                len(set(selected_ids)) != len(selected_ids)):
            parser.error("--select-tasks must contain a nonempty JSON list of unique task IDs")
        by_id = {task["id"]: task for task in tasks}
        unknown = set(selected_ids) - by_id.keys()
        if unknown:
            parser.error(f"Selected IDs are absent from this plan: {sorted(unknown)}")
        selected_tasks = [by_id[key] for key in selected_ids]
    if args.groups_file is not None:
        from cluster_layered.groups import load_groups, select_tasks
        try:
            selected_tasks = select_tasks(tasks, load_groups(args.groups_file), args.group or ["all"])
        except (ValueError, OSError) as error:
            parser.error(str(error))
        selected_ids = [task["id"] for task in selected_tasks]
    if args.dry_run:
        selected_cases = {task["dataset_id"]: cases[task["dataset_id"]] for task in selected_tasks}
        print(json.dumps(dict(experiments=len(selected_tasks), plan_experiments=len(tasks), datasets=len(selected_cases),
                             graph_sizes=sorted({len(t["nodes"]) for t in selected_tasks}),
                             graph_seeds=sorted({t["graph_seed"] for t in selected_tasks}),
                             rows_per_dataset=sorted({case["rows"] for case in selected_cases.values()}),
                             requested_workers=sorted({t["n_jobs"] for t in selected_tasks}),
                             cpu_budgets=sorted({t["limits"]["cpu_budget"] for t in selected_tasks}),
                             memory_bytes=sorted({t["limits"]["memory_bytes"] for t in selected_tasks}),
                             timeout_seconds=sorted({t["limits"]["timeout_seconds"] for t in selected_tasks}),
                             memory_policy=memory,
                             worst_case_fit_hours=sum(task["limits"]["timeout_seconds"] for task in selected_tasks) / 3600,
                             by_library=dict(Counter(t["library"] for t in selected_tasks))), indent=2))
        return
    if args.output is None:
        parser.error("--output is required unless using --dry-run")
    if args.runtime == "native" and (max(t["n_jobs"] for t in tasks) > 2 or
                                     max(t["limits"]["memory_bytes"] for t in tasks) > 2 * 2**30):
        parser.error("Native execution is for smoke tests: at most 2 workers and 2 GiB per fit. Use Docker on the server.")
    if args.runtime == "datasphere":
        if min(args.checkpoint_growth_bytes, args.checkpoint_max_bytes) < 1:
            parser.error("DataSphere checkpoint size budgets must be positive")
        if sys.platform != "linux" or platform.machine() != "x86_64" or not shutil.which("taskset"):
            parser.error("DataSphere runs require Linux x86-64 with taskset")
        if args.native_python or not re.fullmatch(r"sha256:[0-9a-f]{64}", args.image):
            parser.error("DataSphere runs require the verified frozen runtime digest in --image and its pinned venvs")
        os.environ["R_LIBS_USER"] = "/opt/rlib"
        cpu_sets = {t["id"]: datasphere_cpu_set(t["limits"], os.sched_getaffinity(0)) for t in tasks}
    image = subprocess.check_output(["docker", "image", "inspect", "--format", "{{.Id}}", args.image], text=True, timeout=15).strip() if args.runtime == "docker" else None
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    lock = (output / ".lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    lock_path = Path("/tmp") / f"whydra-synthetic-{os.getuid()}.lock"
    machine_lock = os.fdopen(os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "a")
    fcntl.flock(machine_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    system = system_info(args.runtime)
    hardware = {key: system[key] for key in ("platform", "machine", "logical_cpus", "physical_cores", "affinity", "cpu", "ram_bytes")}
    hardware["host_id"] = digest(__import__("platform").node())
    if args.runtime == "docker":
        if engine is None:
            engine = json.loads(subprocess.check_output(["docker", "info", "--format", "{{json .}}"], text=True, timeout=15))
        if args.record_hardware_sessions and (sys.platform != "linux" or platform.machine() != "x86_64"
                or engine.get("OSType") != "linux" or engine.get("Architecture") not in {"x86_64", "amd64"}):
            parser.error("--record-hardware-sessions requires a Linux x86-64 coordinator and Docker engine")
        available_cpus = engine["NCPU"]
        if sys.platform == "linux":
            available_cpus = min(available_cpus, len(os.sched_getaffinity(0)))
        required_cpus = max(task["limits"]["cpu_budget"] for task in tasks)
        if required_cpus > available_cpus:
            parser.error(f"This study requires {required_cpus} logical CPUs, but only {available_cpus} are available.")
        hardware["docker_engine"] = {key: engine.get(key) for key in ("ID", "Architecture", "OSType", "KernelVersion", "NCPU", "MemTotal")}
    git = (subprocess.run(["git", "-C", str(HERE), "rev-parse", "--verify", "HEAD"], capture_output=True, text=True)
           if shutil.which("git") else None)
    identity = dict(config=configs, data_manifest=digest(manifest), source=source_identity(HERE), hardware=hardware,
                    runtime=args.runtime, image=image)
    if args.record_hardware_sessions:
        identity["record_hardware_sessions"] = True
    identity["experiments_commit"] = git.stdout.strip() if git and git.returncode == 0 else None
    identity["dataset_manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
    identity["recipes"] = [{"name": path.name, "sha256": file_hash(path)} for path in args.config]
    if image and any(task["library"] == "whydra" for task in tasks):
        identity["whydra_source"] = verify_whydra_image(image, HERE / "env/sources.json")
    if args.runtime == "native":
        identity["native_environments"] = native_identity(tasks, args.venvs, args.native_python, args.rscript)
    if args.runtime == "datasphere":
        declared = os.environ.get("WHYDRA_EXPERIMENTS_COMMIT")
        if declared and identity["experiments_commit"] not in (None, declared):
            parser.error("Git checkout differs from the verified experiments commit")
        revision = declared or identity["experiments_commit"]
        if not revision or not re.fullmatch(r"[0-9a-f]{40}", revision):
            parser.error("Provide a verified Git checkout or WHYDRA_EXPERIMENTS_COMMIT")
        identity.update(experiments_commit=revision, image=args.image, hardware=datasphere_hardware(system),
                        whydra_source=datasphere_pin(Path("/opt/benchmark/env/sources.json")),
                        native_environments=datasphere_environments(tasks, args.venvs, args.rscript),
                        isolation=dict(memory="Sampled process-group PSS, falling back to summed RSS",
                                       pids="Sampled worker-group thread count", cpu="Linux affinity",
                                       filesystem_network="Shared DataSphere job", uid=os.getuid()))
    manifest_path = output / "manifest.json"
    if args.resume:
        previous = json.loads(manifest_path.read_text())
        verify_resume_identity(previous["identity"], identity)
        if file_hash(output / "dataset-manifest.json") != identity["dataset_manifest_sha256"]:
            raise ValueError("Saved dataset manifest changed; resume refused.")
        run_id = previous["run_id"]
    else:
        if manifest_path.exists() or (output / "settings").exists():
            raise ValueError("Output already contains a run; use --resume or a new directory.")
        run_id = uuid.uuid4().hex[:12]
        (output / "dataset-manifest.json").write_bytes(manifest_bytes)
        atomic_json(manifest_path, dict(identity=identity, system=system, tasks=tasks, run_id=run_id,
                                       started_at_unix=time.time(), seed_meaning="Graph/data seeds vary datasets; repeat seeds repeat fixed data.",
                                       timing="Fresh process per fit, no warmups; fit, worker wall and container total measured separately."))
    if args.runtime == "docker":
        recover(output, run_id)
        require_idle(os.getuid())
    deadline = time.monotonic() + args.hours * 3600
    saved_manifest = json.loads(manifest_path.read_text())
    saved_manifest.setdefault("sessions", []).append(dict(started_at_unix=time.time(), hours=args.hours))
    if selected_ids is not None:
        saved_manifest["sessions"][-1]["selected_task_ids"] = selected_ids
    hardware_session = None
    if args.record_hardware_sessions:
        hardware_session = len(saved_manifest["sessions"]) - 1
        saved_manifest["sessions"][-1].update(hardware_session=hardware_session, system=system, hardware=hardware)
    if memory is not None:
        saved_manifest["sessions"][-1]["memory_policy"] = memory
        if args.memory_policy is not None:
            saved_manifest["sessions"][-1]["memory_evidence_sha256"] = file_hash(args.memory_policy)
    checkpoint = None
    if args.runtime == "datasphere":
        checkpoint = CheckpointBudget(output, args.checkpoint_growth_bytes, args.checkpoint_max_bytes)
        saved_manifest["sessions"][-1].update(system=system, memory_policy=memory, host_id=digest(platform.node()),
                                              job_id=os.environ.get("WHYDRA_DATASPHERE_JOB_ID"),
                                              checkpoint_start_bytes=checkpoint.start, checkpoint_growth_bytes=checkpoint.growth,
                                              checkpoint_max_bytes=checkpoint.maximum)
    atomic_json(manifest_path, saved_manifest)
    def progress(records, current, state):
        data = dict(state=state, completed=len(records), total=len(tasks),
                    statuses=dict(Counter(r["result"]["status"] for r in records)), current=current,
                    updated_at_unix=time.time())
        if selected_ids is not None:
            selection = set(selected_ids)
            data.update(selected_total=len(selection),
                        selected_completed=sum(record["task"]["id"] in selection and
                                               record["result"]["status"] in FINISHED for record in records))
        if checkpoint and state == "budget_exhausted":
            data["reason"] = checkpoint.reason or "session_time"
        atomic_json(output / "progress.json", data)
    def execute(task, case, folder):
        suffix = "data.csv" if task["library"] in R_LIBRARIES else "data.npy"
        if file_hash(inside(inside(root, case["path"]), suffix)) != case["files"][suffix]:
            return dict(status="input_changed", error="Input changed after the study started.")
        remaining = max(.01, deadline - time.monotonic())
        effective_timeout = min(task["limits"]["timeout_seconds"], remaining)
        effective = {**task, "limits": {**task["limits"], "timeout_seconds": effective_timeout}}
        if args.runtime == "docker":
            result = docker_fit(effective, case, root, folder, image, run_id)
        else:
            request = {**effective, "data_path": str(inside(inside(root, case["path"]), suffix))}
            python = args.native_python or str(args.venvs / task["library"] / "bin/python")
            if args.runtime == "datasphere":
                started = time.monotonic()
                result = run_isolated(request, folder, python=python, rscript=args.rscript,
                                      runtime="datasphere", cpu_set=cpu_sets[task["id"]])
                result.update(total_seconds=time.monotonic() - started, cpu_set=cpu_sets[task["id"]],
                              memory_enforcement="sampled_worker_group")
            else:
                result = run_isolated(request, folder, python=python, rscript=args.rscript)
                result["total_seconds"] = result["wall_seconds"]
        result["effective_timeout_seconds"] = effective_timeout
        if result["status"] == "timeout" and effective_timeout < task["limits"]["timeout_seconds"]:
            result.update(status="budget_limit", error="Session budget ended; resume will retry this fit.")
        return score_result(result, task, case, root)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    records = run_queue(tasks, cases, output, execute, progress, resume=args.resume, deadline=deadline,
                        checkpoint=checkpoint, hardware_session=hardware_session, selected_ids=selected_ids)
    from report import write_report
    write_report(output, records)


if __name__ == "__main__":
    main()
