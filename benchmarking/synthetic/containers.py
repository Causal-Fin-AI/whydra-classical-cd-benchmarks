"""Bounded Docker cleanup; never start another fit while liveness is unknown."""

import json
import os
import re
import subprocess
import uuid

RUN_LABEL = "org.whydra.benchmark.run"
OWNER_LABEL = "org.whydra.benchmark.owner"


def whydra_pin(raw, source):
    try:
        entries = [p for p in json.loads(raw)["packages"] if p["name"] == "whydra"]
        if len(entries) != 1:
            raise ValueError("Expected one Whydra source")
        return {key: entries[0][key] for key in ("repository", "revision", "sha256")}
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError(f"Invalid Whydra source manifest in {source}: {error}") from error


def verify_whydra_image(image, source_path):
    """Read the immutable image ID once before using it for any Whydra fits."""
    expected = whydra_pin(source_path.read_text(), source_path)
    token = uuid.uuid4().hex
    run_id = token[:12]
    name = f"whydra-fit-{run_id}-{token[12:]}"
    command = ["docker", "run", "--rm", "--name", name, "--label", f"{RUN_LABEL}={run_id}",
               "--label", f"{OWNER_LABEL}={os.getuid()}", "--pull", "never", "--network", "none",
               "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
               "--user", "10001:10001", "--cpus", "1", "--memory", "64m", "--memory-swap", "64m",
               "--pids-limit", "16", "--entrypoint", "/usr/bin/head", image,
               "-c", "65537", "/opt/benchmark/env/sources.json"]
    try:
        result = subprocess.run(command, capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError(f"Cannot read the Whydra pin in {image}: {result.stderr.decode(errors='replace')[:500]}")
        if len(result.stdout) > 65536:
            raise ValueError(f"Source manifest in image {image} exceeds 64 KiB")
        actual = whydra_pin(result.stdout, image)
    finally:
        cleanup(name, run_id)
    if actual != expected:
        raise ValueError(f"Whydra image pin mismatch. Expected {expected}, found {actual}. Rebuild the benchmark image.")
    return actual


def absent(name):
    result = subprocess.run(["docker", "ps", "-a", "--filter", f"name=^/{name}$", "--format", "{{.ID}}"],
                            capture_output=True, text=True, timeout=15, check=True)
    return not result.stdout.strip()


def cleanup(name, run_id):
    if not re.fullmatch(r"whydra-fit-[a-f0-9]{12}-[a-f0-9]{20}", name):
        raise ValueError("Refusing to remove an unrecognized container name.")
    try:
        result = subprocess.run(["docker", "inspect", "--format", "{{json .Config.Labels}}", name],
                                capture_output=True, text=True, timeout=15, check=True)
    except subprocess.CalledProcessError:
        if absent(name):
            return
        raise RuntimeError("Cannot inspect the previous experiment container.") from None
    if json.loads(result.stdout).get(RUN_LABEL) != run_id:
        raise RuntimeError("Container labels do not match this benchmark; no container was removed.")
    subprocess.run(["docker", "rm", "--force", name], capture_output=True, text=True, timeout=15)
    if not absent(name):
        raise RuntimeError("Experiment container is still present after cleanup.")


def recover(output, run_id):
    for path in (output / "settings").glob("*/container.json"):
        record_path = path.with_name("record.json")
        if record_path.exists() and json.loads(record_path.read_text())["result"].get("cleanup_confirmed") is True:
            continue
        metadata = json.loads(path.read_text())
        if metadata["run_id"] != run_id:
            raise ValueError("Saved container identity belongs to another study.")
        cleanup(metadata["name"], run_id)


def require_idle(owner):
    result = subprocess.run(["docker", "ps", "--filter", f"label={OWNER_LABEL}={owner}", "--format", "{{.Names}}"],
                            capture_output=True, text=True, timeout=15, check=True)
    if result.stdout.strip():
        raise RuntimeError("Another benchmark container is running. Resume its study to clean up before starting a new one.")
