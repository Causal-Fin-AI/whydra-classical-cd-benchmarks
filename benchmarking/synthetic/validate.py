"""Run named validation stages and write honest local status badges."""

import argparse
import html
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
import psutil

from common import atomic_json, file_hash, source_identity, digest
from containers import cleanup, recover, RUN_LABEL, OWNER_LABEL

HERE = Path(__file__).resolve().parent


def image_stage(image, output, stage, arguments, mount, memory, timeout):
    run_id = digest(str(output))[:12]
    name = f"whydra-fit-{run_id}-{digest(stage)[:20]}"
    uid, gid = (os.getuid(), os.getgid()) if os.getuid() else (10001, 10001)
    command = ["docker", "run", "--name", name, "--label", f"{RUN_LABEL}={run_id}",
               "--label", f"{OWNER_LABEL}={os.getuid()}", "--pull", "never", "--network", "none", "--read-only",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--memory", memory, "--memory-swap", memory,
               "--cpus", "2", "--pids-limit", "128", "--user", f"{uid}:{gid}", "--tmpfs", "/tmp:rw,nosuid,nodev,size=1g",
               "--mount", mount, "--entrypoint", "/opt/venvs/core/bin/python", image, *arguments]
    return command_stage(command, output, stage, timeout, (name, run_id))


def badge(path, name, status):
    colors = {"passed": "#22863a", "failed": "#cb2431", "not_run": "#6a737d", "warning": "#b08800"}
    path.write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="300" height="24" role="img" '
                    f'aria-label="{html.escape(name)}: {status}"><rect width="300" height="24" rx="3" '
                    f'fill="{colors[status]}"/><text x="150" y="16" fill="white" text-anchor="middle" '
                    f'font-family="sans-serif" font-size="12">{html.escape(name)}: {status}</text></svg>')


def command_stage(command, output, name, timeout, container=None):
    started = time.monotonic()
    process = None
    result = {}
    with (output / f"{name}.log").open("w") as stream:
        try:
            process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
            code = process.wait(timeout=timeout)
            result = dict(status="passed" if code == 0 else "failed", exit_code=code)
        except (OSError, subprocess.TimeoutExpired, KeyboardInterrupt) as error:
            result = dict(status="failed", error=str(error), interrupted=isinstance(error, KeyboardInterrupt))
            if process is not None and process.poll() is None:
                try:
                    from isolated import stop_tree
                    descendants = psutil.Process(process.pid).children(recursive=True)
                    groups = {os.getpgid(p.pid) for p in descendants if p.is_running()}
                    retained = list(descendants)
                    for pid in psutil.pids():
                        try:
                            if os.getpgid(pid) in groups:
                                retained.append(psutil.Process(pid))
                        except (ProcessLookupError, PermissionError, psutil.NoSuchProcess):
                            pass
                    # Give the runner time to stop its worker/container itself.
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=30)
                    except subprocess.TimeoutExpired:
                        stop_tree(process, retained)
                    for child in retained:
                        if child.is_running() and child.status() != psutil.STATUS_ZOMBIE:
                            child.kill()
                    _, alive = psutil.wait_procs(retained, timeout=5)
                    result["cleanup_confirmed"] = not any(p.is_running() and p.status() != psutil.STATUS_ZOMBIE for p in alive)
                except Exception as cleanup_error:
                    result.update(cleanup_confirmed=False, cleanup_error=str(cleanup_error))
        finally:
            try:
                if container:
                    cleanup(*container)
                manifest = output / "smoke/manifest.json"
                if name == "smoke" and manifest.exists():
                    saved = json.loads(manifest.read_text())
                    if saved["identity"]["runtime"] == "docker":
                        recover(output / "smoke", saved["run_id"])
            except Exception as error:
                result.update(status="failed", cleanup_confirmed=False, cleanup_error=str(error))
    return dict(result, seconds=time.monotonic() - started, command=command)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--venvs", type=Path, default=Path("/opt/venvs"))
    parser.add_argument("--rscript", default="Rscript")
    parser.add_argument("--runtime", choices=["native", "docker"], default="docker")
    parser.add_argument("--image", default="whydra-synthetic:locked")
    parser.add_argument("--stages", nargs="+", choices=["unit", "data", "environments", "smoke"],
                        default=["unit", "data", "environments", "smoke"])
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if (output / "validation.json").exists():
        parser.error("Choose a new validation output directory; previous evidence is kept.")
    core = str(args.venvs / "core/bin/python")
    stages = {name: {"status": "not_run"} for name in ("unit", "data", "environments", "smoke", "linux_container")}
    report = dict(source_sha256=source_identity(HERE), data_manifest_sha256=file_hash(args.data / "manifest.json"), stages=stages)
    def save():
        atomic_json(output / "validation.json", report)
        for name, result in stages.items():
            badge(output / f"{name}.svg", name, result["status"])
        if any(result.get("cleanup_confirmed") is False or result.get("interrupted") for result in stages.values()):
            args.stages.clear()  # Do not start more work while old workers may still be alive.
    save()
    if "unit" in args.stages:
        stages["unit"] = command_stage([core, "-m", "pytest", str(HERE / "tests"), "-q",
                                         "--junitxml=" + str(output / "tests.xml")], output, "unit", 600)
        save()
    if "data" in args.stages:
        replay = ["--validate", "--portable-replay"]
        if args.runtime == "docker":
            stages["data"] = image_stage(args.image, output, "data",
                    ["/opt/benchmark/generate.py", "--output", "/data", *replay],
                    f"type=bind,src={args.data.resolve()},dst=/data,readonly", "6g", 1200)
        else:
            stages["data"] = command_stage([core, str(HERE / "generate.py"), "--output", str(args.data), *replay],
                                           output, "data", 1200)
        if stages["data"]["status"] == "passed":
            stages["data"]["replay"] = json.loads((output / "data.log").read_text().splitlines()[-1])
        manifest = json.loads((args.data / "manifest.json").read_text())
        missing = [(case["id"], kind, status) for case in manifest["cases"]
                   for kind, status in case["truth_status"].items() if status not in {"ok", "not_applicable"}]
        if missing:
            stages["data"].update(status="failed", truth_failures=missing)
        save()
    if "environments" in args.stages:
        if args.runtime == "native":
            stages["environments"] = command_stage([core, str(HERE / "env/doctor.py"), "--prefix", str(args.venvs),
                    "--output", str(output / "runtimes.json")], output, "environments", 1200)
        else:
            if not os.getuid():
                os.chown(output, 10001, 10001)
            stages["environments"] = image_stage(args.image, output, "environments",
                    ["/opt/benchmark/env/doctor.py", "--prefix", "/opt/venvs", "--output", "/output/runtimes.json"],
                    f"type=bind,src={output},dst=/output", "4g", 1200)
            stages["linux_container"] = dict(stages["environments"])
        save()
    if "smoke" in args.stages:
        command = [core, str(HERE / "run.py"), "--config", str(HERE / "configs/smoke.json"),
                   "--data", str(args.data), "--output", str(output / "smoke"), "--runtime", args.runtime,
                   "--image", args.image, "--venvs", str(args.venvs), "--rscript", args.rscript]
        stages["smoke"] = command_stage(command, output, "smoke", 3600)
        records = [json.loads(path.read_text()) for path in (output / "smoke/settings").glob("*/record.json")]
        problems = [{"id": r["task"]["id"], "library": r["task"]["library"], "algorithm": r["task"]["algorithm"],
                     "status": r["result"]["status"], "accuracy": r["result"].get("accuracy_status"),
                     "error": r["result"].get("error")} for r in records
                    if r["result"]["status"] != "ok" or r["result"].get("accuracy_status") != "ok"]
        progress_path = output / "smoke/progress.json"
        progress = json.loads(progress_path.read_text()) if progress_path.exists() else {}
        if problems or not records or progress.get("state") != "completed":
            stages["smoke"].update(status="failed", problems=problems)
        stages["smoke"]["experiments"] = len(records)
        issues = [r["result"].get("details", {}).get("validation_issues") for r in records
                  if r["result"].get("details", {}).get("validation_issues")]
        from report import rows_from_records
        differences = [row["id"] for row in rows_from_records(records) if row["matches_one_worker"] is False]
        if differences:
            stages["smoke"].update(status="failed", worker_graph_differences=differences)
        if issues and stages["smoke"]["status"] == "passed":
            stages["smoke"].update(status="warning", native_library_issues=issues)
        save()
    body = "<!doctype html><meta charset='utf-8'><title>Benchmark validation</title><h1>Benchmark validation</h1>"
    for name, result in stages.items():
        body += f"<p><img src='{name}.svg' alt='{name}: {result['status']}'></p>"
    body += "<p>Not run means unverified, not passed. See <a href='validation.json'>evidence</a> and stage logs.</p>"
    (output / "index.html").write_text(body)
    print(json.dumps({name: result["status"] for name, result in stages.items()}, indent=2))
    raise SystemExit(1 if any(result["status"] == "failed" for result in stages.values()) else 0)


if __name__ == "__main__":
    main()
