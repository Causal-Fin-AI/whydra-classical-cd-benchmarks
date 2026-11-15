"""Archive a stopped study and verify every saved graph, sample, log and report."""

import argparse
import fcntl
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile
from collections import Counter

from common import digest, file_hash
from graphs import graph_hash
from package_data import HashingReader


def stopped_state(progress):
    state = progress["state"]
    if state not in {"completed", "paused", "budget_exhausted"} or progress.get("current") is not None:
        raise ValueError(f"Cannot archive a potentially live study (state {state}); finish or recover it first")
    if progress["statuses"].get("cleanup_failed"):
        raise ValueError("Recover the worker with unconfirmed cleanup before archiving")
    return state


def check_records(manifest, progress, records, graphs, hashes):
    tasks = manifest["tasks"]
    planned = {task["id"]: digest(task) for task in tasks}
    if len(planned) != len(tasks) or len(tasks) != progress["total"]:
        raise ValueError("Planned task IDs or progress total disagree")
    if len(records) != progress["completed"] or (progress["state"] == "completed" and records.keys() != planned.keys()):
        raise ValueError("Missing or unexpected records for the saved progress")
    if graphs.keys() - records.keys():
        raise ValueError("Saved graph has no matching record")
    if Counter(status for _, status, _ in records.values()) != progress["statuses"]:
        raise ValueError("Result status counts disagree with saved progress")
    # Older studies embed the graph only. Standalone graphs and the input
    # manifest digest were introduced together.
    data_hash = manifest["identity"].get("dataset_manifest_sha256")
    if data_hash is not None and hashes.get("study/dataset-manifest.json") != data_hash:
        raise ValueError("Missing or modified dataset manifest")
    for task_id, (task_hash, status, expected_graph) in records.items():
        if planned.get(task_id) != task_hash:
            raise ValueError(f"Record does not match planned task {task_id}")
        if status == "ok" and (data_hash is not None or task_id in graphs):
            if graphs.get(task_id) != expected_graph:
                raise ValueError(f"Missing or modified graph for {task_id}")


def verify(archive):
    hashes = {}
    records, graphs = {}, {}
    manifest = progress = index = None
    with tarfile.open(archive, "r|gz") as tar:
        for member in tar:
            path = Path(member.name)
            if not member.isfile() or path.is_absolute() or ".." in path.parts or path.parts[:1] != ("study",):
                raise ValueError(f"Unexpected archive member: {member.name}")
            stream = tar.extractfile(member)
            if member.name == "study/artifact-index.json":
                if index is not None:
                    raise ValueError("Duplicate artifact index")
                index = json.load(stream)
            else:
                if member.name in hashes:
                    raise ValueError(f"Duplicate archive member: {member.name}")
                setting = len(path.parts) == 4 and path.parts[1] == "settings" and path.name in {"record.json", "graph.json"}
                if member.name not in {"study/manifest.json", "study/progress.json"} and not setting:
                    hashes[member.name] = hashlib.file_digest(stream, "sha256").hexdigest()
                    continue
                payload = stream.read()
                hashes[member.name] = hashlib.sha256(payload).hexdigest()
                value = json.loads(payload)
                if member.name == "study/manifest.json":
                    manifest = value
                elif member.name == "study/progress.json":
                    progress = value
                elif path.name == "graph.json":
                    graphs[path.parts[2]] = graph_hash(value)
                else:
                    task, result = value["task"], value["result"]
                    task_id = path.parts[2]
                    if task["id"] != task_id or result.get("cleanup_confirmed") is False:
                        raise ValueError(f"Mismatched task ID or unconfirmed cleanup for {task_id}")
                    expected_graph = None
                    if result["status"] == "ok":
                        expected_graph = graph_hash(result["graph"])
                        if expected_graph != result.get("graph_hash"):
                            raise ValueError(f"Embedded graph differs from its recorded hash for {task_id}")
                    records[task_id] = digest(task), result["status"], expected_graph
    if not index or hashes != index["files"] or manifest is None or progress is None:
        raise ValueError("Artifact hashes or study manifest do not match")
    if index["run_id"] != manifest["run_id"] or index["state"] != stopped_state(progress):
        raise ValueError("Artifact index disagrees with manifest or progress")
    check_records(manifest, progress, records, graphs, hashes)
    return dict(run_id=index["run_id"], state=index["state"], files=len(hashes))


def pack(study, archive):
    study, archive = study.resolve(), archive.resolve()
    sidecar = archive.with_name(archive.name + ".sha256")
    if study in archive.parents or archive.exists() or sidecar.exists():
        raise ValueError("Choose a new archive outside the study directory")
    archive.parent.mkdir(parents=True, exist_ok=True)
    with (study / ".lock").open("rb") as lock, tempfile.TemporaryDirectory(dir=archive.parent) as scratch:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        run_id = json.loads((study / "manifest.json").read_text())["run_id"]
        state = stopped_state(json.loads((study / "progress.json").read_text()))
        hashes = {}
        temporary = Path(scratch) / "study.tar.gz"
        with temporary.open("xb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", filename="", mtime=0, compresslevel=1) as gz:
            with tarfile.open(fileobj=gz, mode="w|") as tar:
                for path in sorted(study.rglob("*")):
                    relative = path.relative_to(study)
                    if path.is_symlink():
                        raise ValueError(f"Unexpected symlink in study: {relative}")
                    if path.is_dir() or path.name == ".lock":
                        continue
                    if not path.is_file() or path == study / "artifact-index.json":
                        raise ValueError(f"Unexpected study member: {relative}")
                    info = tarfile.TarInfo("study/" + relative.as_posix())
                    info.size = path.stat().st_size
                    with path.open("rb") as stream:
                        reader = HashingReader(stream)
                        tar.addfile(info, reader)
                        hashes[info.name] = reader.digest.hexdigest()
                index = json.dumps(dict(run_id=run_id, state=state, files=hashes), indent=2).encode()
                info = tarfile.TarInfo("study/artifact-index.json")
                info.size = len(index)
                tar.addfile(info, io.BytesIO(index))
        report = verify(temporary)
        checksum = file_hash(temporary)
        os.link(temporary, archive)
        with sidecar.open("x") as stream:
            stream.write(f"{checksum}  {archive.name}\n")
    return {**report, "sha256": checksum}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify", action="store_true", help="Read and verify an existing archive")
    args = parser.parse_args()
    if args.verify:
        checksum = file_hash(args.output)
        sidecar = args.output.with_name(args.output.name + ".sha256")
        if checksum != sidecar.read_text().split()[0]:
            parser.error("Archive checksum differs from its sidecar")
        result = {**verify(args.output), "sha256": checksum}
    elif args.study:
        result = pack(args.study, args.output)
    else:
        parser.error("Choose --study to create an archive or --verify to check it")
    print(json.dumps(result))
