"""Run a local, sequential replay of selected demo-paper fits using frozen inputs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

REPO = "Causal-Fin-AI/whydra-classical-benchmarks"
TAG = "demo-cpu-review-v1"
ASSET = "whydra-reviewer-inputs.tar.gz"
ARCHIVE_SHA = "6ad8d84899bbf0970e3c006a3d4bc1dff39c53e37b7d712ddf057a6e1c5ce943"
MANIFEST_SHA = "c89718786c6aeb5e36e9bd61c3cd58a851f2058b8441276f7d42e0f2d056a663"
ORIGINAL_IMAGE = "sha256:ae65a456131523301dce1c794604960c534a3d93a56495acf1a56124bf993cbd"
RECIPES = ("serial-pc", "first-pc", "serial-rfci", "first-andrey-8", "first-pcalg-8")
# This code runs inside one offline Linux container. The coordinator measures each
# setting with the same Linux subprocess monitor used in the original jobs.
IN_CONTAINER = """
import os, subprocess, sys
cpus = sorted(os.sched_getaffinity(0))
if len(cpus) < 8:
    sys.exit("The reviewer recipes require eight available logical CPUs.")
os.sched_setaffinity(0, cpus[:8])
mode, image, manifest, *recipes = sys.argv[1:]
for name in recipes:
    print(f"{name} ({mode})", flush=True)
    command = [sys.executable, "/bench/run.py", "--runtime", "datasphere",
               "--image", image, "--data", "/data", "--dataset-manifest-sha256", manifest,
               "--config", f"/recipes/{name}.json", "--output", f"/runs/{name}"]
    if mode == "plan":
        command.append("--dry-run")
    subprocess.run(command, check=True)
"""


def file_sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def unpack(archive, destination):
    if file_sha(archive) != ARCHIVE_SHA:
        raise ValueError(f"Input archive differs from {ASSET} at {TAG}")
    with tarfile.open(archive, "r:gz") as bundle:
        manifest_name = "datasets/manifest.json"
        manifest_info = bundle.getmember(manifest_name)
        if not manifest_info.isfile():
            raise ValueError("Dataset manifest is not a regular file")
        raw = bundle.extractfile(manifest_info).read()
        if hashlib.sha256(raw).hexdigest() != MANIFEST_SHA:
            raise ValueError("Dataset manifest differs from the reviewed manifest")
        manifest = json.loads(raw)
        files = {manifest_name: MANIFEST_SHA}
        for case in manifest["cases"]:
            for filename, digest in case["files"].items():
                files[f"datasets/{case['path']}/{filename}"] = digest
        members = bundle.getmembers()
        if sorted(m.name for m in members) != sorted(files):
            raise ValueError("Unexpected, missing or duplicate input archive members")
        for member in members:
            path = Path(member.name)
            if not member.isfile() or path.is_absolute() or ".." in path.parts:
                raise ValueError(f"Unsafe input member: {member.name}")
            output = destination / path
            output.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as source, output.open("xb") as target:
                shutil.copyfileobj(source, target)
            if file_sha(output) != files[member.name]:
                raise ValueError(f"Checksum mismatch: {member.name}")
            output.chmod(0o444)
    return destination / "datasets"


def checkout_revision(repo, supplied):
    committed = None
    if (repo / ".git").exists() and shutil.which("git"):
        committed = subprocess.check_output(
            ["git", "-C", str(repo), "rev-parse", "--verify", "HEAD"], text=True).strip()
    if supplied and committed and committed != supplied:
        raise ValueError("--revision differs from the benchmark checkout")
    revision = committed or supplied
    if not revision or not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("Use a Git checkout or pass its full commit SHA with --revision")
    return revision


def stage_runner(study, temp):
    # Copy only the coordinator, adapters, public pin metadata and the five
    # recipes. The host checkout, environment, private source tarballs, Git
    # credentials and Docker socket are never mounted into the worker.
    bench = study.parent.parent / "benchmarking/synthetic"
    target = temp / "bench"
    source_files = list(bench.glob("*.py")) + list((bench / "adapters").glob("*.py"))
    source_files += [bench / "adapters/r_worker.R", bench / "configs/server80.json", bench / "env/sources.json"]
    for src in source_files:
        out = target / src.relative_to(bench)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, out)
    recipes = temp / "recipes"
    recipes.mkdir()
    for label in RECIPES:
        name = label + ".json"
        shutil.copyfile(study / "design/reviewer" / name, recipes / name)
    return target, recipes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, help=f"local {ASSET}; otherwise download with authenticated gh")
    parser.add_argument("--image", default=ORIGINAL_IMAGE, help="immutable image ID from docker image inspect")
    parser.add_argument("--revision", help="full benchmark commit for a source archive without Git metadata")
    parser.add_argument("--output", type=Path, help="new directory for durable fit records; default: a fresh temporary directory")
    parser.add_argument("--plan", action="store_true", help="verify prerequisites/inputs and print all five plans without fitting")
    args = parser.parse_args()
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", args.image):
        parser.error("--image requires a full immutable Docker image ID (sha256 and 64 hex digits)")
    image = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", args.image],
                           text=True, capture_output=True)
    if image.returncode or image.stdout.strip() != args.image:
        raise ValueError(f"Docker must be running with this local image: {args.image}. "
                         "For a rebuilt pinned image pass its own full ID with --image.")
    study = Path(__file__).resolve().parents[1]
    revision = checkout_revision(study.parent.parent, args.revision)
    with tempfile.TemporaryDirectory(prefix="whydra-review-inputs-") as scratch:
        temp = Path(scratch).resolve()
        archive = args.inputs
        if archive is None:
            subprocess.run(["gh", "release", "download", TAG, "--repo", REPO, "--pattern", ASSET,
                            "--dir", str(temp)], check=True)
            archive = temp / ASSET
        dataset = unpack(archive, temp)
        bench, recipes = stage_runner(study, temp)
        if args.output:
            output = args.output.resolve()
            output.mkdir(parents=True, exist_ok=False)
        elif args.plan:
            output = temp / "plan"
            output.mkdir()
        else:
            output = Path(tempfile.mkdtemp(prefix="whydra-review-runs-")).resolve()
        # Bind mounts are writable by the host account on Linux. When the caller
        # is root, assign the empty output to the image's unprivileged UID/GID.
        uid, gid = os.getuid(), os.getgid()
        if uid == 0:
            uid = gid = 10001
            os.chown(output, uid, gid)
            for root in (dataset, bench, recipes):
                for folder, _, names in os.walk(root):
                    os.chmod(folder, 0o755)
                    for name in names:
                        os.chmod(Path(folder, name), 0o444)
        mode = "plan" if args.plan else "run"
        print(f"Image: {args.image}\nOutput: {output}", flush=True)
        command = ["docker", "run", "--rm", "--pull=never", "--network", "none", "--platform", "linux/amd64",
                   "--user", f"{uid}:{gid}", "--pids-limit", "1024", "--read-only", "--cap-drop", "ALL",
                   "--security-opt", "no-new-privileges", "--tmpfs", "/tmp:rw,nosuid,nodev,size=512m",
                   "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", f"WHYDRA_EXPERIMENTS_COMMIT={revision}",
                   "-v", f"{bench}:/bench:ro", "-v", f"{recipes}:/recipes:ro", "-v", f"{dataset}:/data:ro",
                   "-v", f"{output}:/runs", "--entrypoint", "/opt/venvs/core/bin/python",
                   args.image, "-c", IN_CONTAINER, mode, args.image, MANIFEST_SHA, *RECIPES]
        subprocess.run(command, check=True)
    if not args.plan:
        subprocess.run([sys.executable, str(study / "reproduce/summarize_replay.py"), str(output)], check=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
