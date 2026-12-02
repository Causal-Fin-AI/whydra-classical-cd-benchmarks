"""Supervise one experiment and terminate its complete process group on failure."""

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

from adapters import R_LIBRARIES
from common import atomic_json, worker_environment
from monitor import Monitor, system_info


def stop_tree(process, known=()):
    """Retain process identities so an unrelated reused PID is never killed."""
    processes = list(known)
    try:
        root = psutil.Process(process.pid)
        processes.extend([root, *root.children(recursive=True)])
    except (psutil.NoSuchProcess, psutil.AccessDenied, PermissionError):
        pass
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    for child in processes:
        try:
            child.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied, PermissionError):
            pass
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=10)
    # Popen owns its child's wait status; psutil must not reap it first.
    _, alive = psutil.wait_procs([child for child in processes if child.pid != process.pid], timeout=2)
    for child in alive:
        try:
            child.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied, PermissionError):
            pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait(timeout=10)
    # A process can reparent before the first sample or race with shutdown.
    # The job supervisor must confirm cleanup before starting another fit.
    end = time.monotonic() + 2
    while True:
        alive = set(processes)
        for pid in psutil.pids():
            try:
                if os.getpgid(pid) == process.pid:
                    alive.add(psutil.Process(pid))
            except (ProcessLookupError, PermissionError, psutil.NoSuchProcess):
                continue
        remaining = []
        for child in alive:
            try:
                if child.is_running() and child.status() != psutil.STATUS_ZOMBIE:
                    child.kill()
                    remaining.append(child.pid)
            except psutil.NoSuchProcess:
                pass
            except (PermissionError, psutil.AccessDenied):
                remaining.append(child.pid)
        if not remaining or time.monotonic() >= end:
            return not remaining
        time.sleep(.05)


def worker_command(request, python, rscript, request_path, result_path):
    here = Path(__file__).resolve().parent
    if request["library"] in R_LIBRARIES:
        # A PSOCK coordinator needs one connection per worker plus the standard streams.
        return [rscript, "--vanilla", "--max-connections=256", str(here / "adapters" / "r_worker.R"),
                str(request_path), str(result_path)]
    return [python, "-u", str(here / "worker.py"), "--request", str(request_path), "--output", str(result_path)]


def run_isolated(request, output, *, python=sys.executable, rscript="Rscript", command=None,
                 runtime=None, cpu_set=None):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    request_path, result_path = output / "request.json", output / "fit.json"
    if result_path.exists():
        result_path.replace(output / f"fit.previous-{time.time_ns()}.json")
    atomic_json(request_path, request)
    limits = request["limits"]
    start, started_unix = time.monotonic(), time.time()
    process = monitor = None
    cleanup_confirmed = None
    result, resources = {}, {}
    try:
        atomic_json(output / "system-info.json", system_info(runtime))
        with tempfile.TemporaryDirectory(prefix="fit-", dir=output) as temporary:
            env = worker_environment(request["seed"], Path(temporary))
            with (output / "worker.log").open("wb") as log:
                args = command or worker_command(request, python, rscript, request_path, result_path)
                if cpu_set is not None:
                    # taskset execs the worker in the same process group; children inherit its affinity.
                    args = ["taskset", "--cpu-list", ",".join(map(str, cpu_set)), *args]
                process = subprocess.Popen(args, cwd=output, stdin=subprocess.DEVNULL, stdout=log,
                                           stderr=subprocess.STDOUT, env=env, start_new_session=True)
                monitor = Monitor(process.pid, output, limits["sample_seconds"], runtime)
                while process.poll() is None:
                    sample = monitor.sample()
                    memory = sample["tree_pss_bytes"]
                    if memory is None:
                        memory = sample["tree_rss_bytes"]
                    if time.monotonic() - start > limits["timeout_seconds"]:
                        result = dict(status="timeout", error="Per-experiment wall-clock limit reached.")
                    elif memory > limits["memory_bytes"]:
                        result = dict(status="memory_limit", error="Worker-tree sampled memory limit reached.")
                    elif runtime == "datasphere" and sample["threads"] > limits["pids"]:
                        result = dict(status="pid_limit", error="Worker-tree sampled thread count exceeded the PID budget.")
                    elif sample["available_ram_bytes"] < limits["minimum_available_ram_bytes"]:
                        result = dict(status="system_pressure", error="Available host RAM fell below the reserve.")
                    elif sample["disk_free_bytes"] < limits["minimum_disk_free_bytes"]:
                        result = dict(status="disk_limit", error="Free disk space fell below the reserve.")
                    elif log.tell() > limits.get("log_bytes", 32 * 2**20):
                        result = dict(status="log_limit", error="Worker log exceeded its size limit.")
                    if result:
                        break
                    time.sleep(limits["sample_seconds"])
                if result:
                    cleanup_confirmed = stop_tree(process, monitor.known.values())
                else:
                    process.wait()
                    if result_path.exists():
                        if result_path.stat().st_size > 64 * 2**20:
                            raise ValueError("Worker result exceeds 64 MiB.")
                        result = json.loads(result_path.read_text())
                        result.setdefault("status", "ok" if "graph" in result else "failed")
                    else:
                        result = dict(status="failed", error="Worker exited without a result.")
                    if process.returncode:
                        result.update(status="failed", error=f"Worker exited with code {process.returncode}.")
                    # Libraries may leave pools alive after returning a graph.
                    cleanup_confirmed = stop_tree(process, monitor.known.values())
    except KeyboardInterrupt:
        result = dict(status="interrupted", error="Interrupted by the user or supervisor.")
    except FileNotFoundError as error:
        result = dict(status="missing_dependency", error=str(error))
    except Exception as error:
        result = dict(status="failed", error=f"{type(error).__name__}: {error}")
    finally:
        if process is not None and cleanup_confirmed is None:
            try:
                cleanup_confirmed = stop_tree(process, monitor.known.values() if monitor else ())
            except (OSError, psutil.Error, subprocess.TimeoutExpired) as error:
                cleanup_confirmed = False
                result["cleanup_error"] = str(error)
        if runtime == "datasphere":
            result["cleanup_confirmed"] = process is None or bool(cleanup_confirmed)
            if not result["cleanup_confirmed"]:
                result.update(status="cleanup_failed", error="Cannot confirm worker-group cleanup; study paused.")
        if monitor is not None:
            resources = monitor.close()
        result.update(wall_seconds=time.monotonic() - start, started_at_unix=started_unix,
                      finished_at_unix=time.time(), resources=resources,
                      exit_code=process.returncode if process is not None else None)
        evidence = output / "native-fit.json"
        if request.get("capture_native_graph") and evidence.is_file():
            native = json.loads(evidence.read_text())
            result["native_evidence"] = native["file"]
            for key in ("fit_seconds", "fit_started_at_unix", "fit_ended_at_unix"):
                result.setdefault(key, native[key])
            if result.get("status") == "failed" and result.get("exit_code") == 0:
                result["stage"] = "after_native_graph"
        atomic_json(output / "result.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--venvs", type=Path, default=Path("/opt/venvs"))
    parser.add_argument("--python")
    parser.add_argument("--rscript", default="Rscript")
    args = parser.parse_args()
    request = json.loads(args.request.read_text())
    python = args.python or str(args.venvs / request["library"] / "bin/python")
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    run_isolated(request, args.output, python=python, rscript=args.rscript)


if __name__ == "__main__":
    main()
