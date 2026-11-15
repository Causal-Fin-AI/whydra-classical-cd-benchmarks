import fcntl
import hashlib
import json
import tarfile

import pytest

from archive_run import pack, verify
from graphs import graph_hash


def create_study(root, modern=True):
    setting = root / "settings/abc"
    setting.mkdir(parents=True)
    (root / ".lock").touch()
    tasks = [{"id": "abc"}, {"id": "pending"}]
    graph = {"nodes": ["X", "Y"], "kind": "cpdag", "edges": []}
    identity = {}
    if modern:
        data = b'{"cases":[]}'
        (root / "dataset-manifest.json").write_bytes(data)
        identity["dataset_manifest_sha256"] = hashlib.sha256(data).hexdigest()
        (setting / "graph.json").write_text(json.dumps(graph))
    (root / "manifest.json").write_text(json.dumps({"run_id": "pilot", "tasks": tasks, "identity": identity}))
    progress = {"state": "budget_exhausted", "current": None, "total": 2, "completed": 1, "statuses": {"ok": 1}}
    (root / "progress.json").write_text(json.dumps(progress))
    record = {"task": tasks[0], "result": {"status": "ok", "graph": graph, "graph_hash": graph_hash(graph)}}
    (setting / "record.json").write_text(json.dumps(record))
    (setting / "system.csv").write_text("rss_bytes\n120\n")
    return setting, progress


def test_checkpoint_preserves_graphs_measurements_and_partial_status(tmp_path):
    study = tmp_path / "run"
    create_study(study)
    archive = tmp_path / "checkpoint.tar.gz"
    with (study / ".lock").open("r") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            pack(study, archive)
    result = pack(study, archive)
    assert verify(archive) == {"run_id": "pilot", "state": "budget_exhausted", "files": 6}
    with tarfile.open(archive) as tar:
        assert json.load(tar.extractfile("study/settings/abc/graph.json"))["nodes"] == ["X", "Y"]
        assert tar.extractfile("study/settings/abc/system.csv").read().endswith(b"120\n")
    assert result["sha256"] in (tmp_path / "checkpoint.tar.gz.sha256").read_text()


def test_legacy_embedded_graph_is_verifiable(tmp_path):
    study = tmp_path / "run"
    create_study(study, modern=False)
    assert pack(study, tmp_path / "legacy.tar.gz")["state"] == "budget_exhausted"


@pytest.mark.parametrize("damage", ["lost_record", "lost_graph", "changed_graph", "changed_task", "false_completion",
                                     "false_counts", "running", "unclean", "lost_input_manifest"])
def test_incomplete_or_live_study_is_not_published(tmp_path, damage):
    study, archive = tmp_path / "run", tmp_path / "bad.tar.gz"
    setting, progress = create_study(study)
    if damage == "lost_record":
        (setting / "record.json").unlink()
    elif damage == "lost_graph":
        (setting / "graph.json").unlink()
    elif damage == "changed_graph":
        (setting / "graph.json").write_text('{"nodes":["X"],"edges":[]}')
    elif damage == "changed_task":
        record = json.loads((setting / "record.json").read_text())
        record["task"]["seed"] = 99
        (setting / "record.json").write_text(json.dumps(record))
    elif damage == "false_completion":
        progress["state"] = "completed"
    elif damage == "false_counts":
        progress["statuses"] = {"timeout": 1}
    elif damage == "running":
        progress["state"] = "running"
    elif damage == "unclean":
        progress.update(state="paused", statuses={"cleanup_failed": 1})
    else:
        (study / "dataset-manifest.json").unlink()
    (study / "progress.json").write_text(json.dumps(progress))
    with pytest.raises(ValueError):
        pack(study, archive)
    assert not archive.exists()
