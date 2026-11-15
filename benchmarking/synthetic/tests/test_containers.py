import json
import subprocess

import pytest

import containers
import run
from common import atomic_json
from test_runner import task


def test_failed_removal_cannot_be_reported_as_clean(monkeypatch):
    name = "whydra-fit-" + "a" * 12 + "-" + "b" * 20
    def call(command, **kwargs):
        assert kwargs["timeout"] == 15
        if "inspect" in command:
            return subprocess.CompletedProcess(command, 0, json.dumps({containers.RUN_LABEL: "a" * 12}))
        if "rm" in command:
            return subprocess.CompletedProcess(command, 1, "")
        return subprocess.CompletedProcess(command, 0, "still-present")
    monkeypatch.setattr(containers.subprocess, "run", call)
    with pytest.raises(RuntimeError, match="still present"):
        containers.cleanup(name, "a" * 12)


def test_timeout_with_unknown_cleanup_pauses_queue(monkeypatch, tmp_path):
    request = task("b" * 20)
    request["limits"]["cpu_set"] = [0]
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 1)
    monkeypatch.setattr(run.subprocess, "run", timeout)
    monkeypatch.setattr(run, "cleanup", lambda *args: (_ for _ in ()).throw(RuntimeError("daemon unavailable")))
    result = run.docker_fit(request, {"path": "case"}, tmp_path, tmp_path, "image", "a" * 12)
    assert result["status"] == "cleanup_failed"
    called = []
    def execute(t, case, folder):
        called.append(t["id"])
        return result
    run.run_queue([request, task("next")], {"case": {}}, tmp_path / "queue", execute, lambda *args: None)
    assert called == [request["id"]]


def test_resume_recovers_unfinished_container_only(tmp_path, monkeypatch):
    folder = tmp_path / "settings/task"
    atomic_json(folder / "container.json", dict(name="saved-container", run_id="same-study"))
    called = []
    monkeypatch.setattr(containers, "cleanup", lambda *args: called.append(args))
    containers.recover(tmp_path, "same-study")
    assert called == [("saved-container", "same-study")]
    atomic_json(folder / "record.json", {"result": {"cleanup_confirmed": True}})
    containers.recover(tmp_path, "same-study")
    assert len(called) == 1


def test_required_input_hashes_cannot_be_omitted(tmp_path):
    with pytest.raises(ValueError, match="Required file hashes"):
        run.verify_inputs(tmp_path, {"case": {"id": "case", "path": "case", "files": {}, "truth_status": {}}})


@pytest.mark.parametrize("changed", [None, "repository", "revision", "sha256"])
def test_image_must_match_all_whydra_pin_fields(tmp_path, monkeypatch, changed):
    pin = dict(repository="org/Whydra", revision="a" * 40, sha256="b" * 64)
    source = tmp_path / "sources.json"
    atomic_json(source, {"packages": [dict(name="whydra", **pin)]})
    observed = dict(name="whydra", **pin)
    if changed:
        observed[changed] = "different"
    raw = json.dumps({"packages": [observed]}).encode()
    monkeypatch.setattr(containers.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, raw))
    cleanups = []
    monkeypatch.setattr(containers, "cleanup", lambda *args: cleanups.append(args))
    if changed:
        with pytest.raises(ValueError, match="Whydra image pin mismatch"):
            containers.verify_whydra_image("image-id", source)
    else:
        assert containers.verify_whydra_image("image-id", source) == pin
    assert len(cleanups) == 1


def test_image_preflight_timeout_cleans_up(monkeypatch):
    cleanups = []
    def timeout(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw["timeout"])
    monkeypatch.setattr(containers.subprocess, "run", timeout)
    monkeypatch.setattr(containers, "cleanup", lambda *args: cleanups.append(args))
    with pytest.raises(subprocess.TimeoutExpired):
        containers.verify_whydra_image("image-id", run.HERE / "env/sources.json")
    assert len(cleanups) == 1
