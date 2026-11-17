import json
import sys
import time
from pathlib import Path

import psutil
import pytest

from common import inside, worker_environment
from isolated import run_isolated
from run import plan, run_queue, verify_resume_identity
from report import rows_from_records, summarize


def limits():
    return dict(timeout_seconds=.4, memory_bytes=2**30, minimum_available_ram_bytes=1,
                minimum_disk_free_bytes=1, sample_seconds=.05, cpu_budget=1, pids=64)


def task(key="test", workers=1):
    return dict(id=key, library="whydra", algorithm="PC", dataset_id="case", n_jobs=workers,
                nodes=["X", "Y"], seed=0, graph_seed=0, family="mixed", suite="scaling", parameters={}, limits=limits())


def test_failure_then_success_and_resume(tmp_path):
    tasks = [task("a"), task("b", 2)]
    calls = []
    def execute(t, case, folder):
        calls.append(t["id"])
        if t["id"] == "a":
            raise RuntimeError("intentional failure")
        return {"status": "ok"}
    records = run_queue(tasks, {"case": {}}, tmp_path, execute, lambda *args: None)
    assert [r["result"]["status"] for r in records] == ["failed", "ok"]
    run_queue(tasks, {"case": {}}, tmp_path, execute, lambda *args: None, resume=True)
    assert calls == ["a", "b"]


def test_resume_hardware_can_change_only_for_declared_docker_sessions():
    identity = dict(runtime="docker", config=[{"limits": {"memory_bytes": 12 * 2**30}}],
                    source="runner", data_manifest="inputs", image="runtime", hardware={"host_id": "first"})
    replaced = {**identity, "hardware": {"host_id": "second"}}
    with pytest.raises(ValueError, match="resume refused"):
        verify_resume_identity(identity, replaced)
    first = {**identity, "record_hardware_sessions": True}
    second = {**replaced, "record_hardware_sessions": True}
    verify_resume_identity(first, second)
    for change in ({"data_manifest": "changed"}, {"source": "changed"}, {"config": []}, {"image": "changed"}):
        with pytest.raises(ValueError, match="resume refused"):
            verify_resume_identity(first, {**second, **change})
    with pytest.raises(ValueError, match="resume refused"):
        verify_resume_identity(identity, second)
    with pytest.raises(ValueError, match="resume refused"):
        verify_resume_identity(first, replaced)


def test_resume_preserves_the_hardware_session_for_each_completed_fit(tmp_path):
    tasks = [task("a"), task("b")]
    def complete(*_):
        return {"status": "ok"}
    run_queue(tasks[:1], {"case": {}}, tmp_path, complete, lambda *_: None, hardware_session=0)
    records = run_queue(tasks, {"case": {}}, tmp_path, complete, lambda *_: None,
                        resume=True, hardware_session=1)
    assert [record["result"]["hardware_session"] for record in records] == [0, 1]


def test_memory_skips_only_repeat_of_same_setting(tmp_path):
    first, repeat, other = task("a"), task("b"), task("c", 2)
    repeat["seed"] = 1
    calls = []
    def execute(t, case, folder):
        calls.append(t["id"])
        return {"status": "memory_limit" if t["id"] == "a" else "ok"}
    records = run_queue([first, repeat, other], {"case": {}}, tmp_path, execute, lambda *args: None)
    assert calls == ["a", "c"]
    assert records[1]["result"]["status"] == "skipped_memory"


def test_memory_failure_does_not_skip_a_different_resource_profile(tmp_path):
    first, other = task("a"), task("b")
    other["limits"]["memory_bytes"] *= 2
    calls = []
    def execute(t, case, folder):
        calls.append(t["id"])
        return {"status": "memory_limit" if t["id"] == "a" else "ok"}
    run_queue([first, other], {"case": {}}, tmp_path, execute, lambda *args: None)
    assert calls == ["a", "b"]


def test_resource_profiles_do_not_share_speedup_baselines():
    first, other = task("a"), task("b", 2)
    other["limits"]["cpu_budget"] = 2
    records = [dict(task=t, result=dict(status="ok", fit_seconds=1., graph_hash="same")) for t in (first, other)]
    assert rows_from_records(records)[1]["speedup"] is None


def test_scaling_recipe_plans_the_full_worker_grid_on_80_cpus():
    config = json.loads((Path(__file__).resolve().parents[1] / "configs/scaling.json").read_text())
    case = dict(id="scaling_mixed_n10_seed0", seed=0, family="mixed", suite="scaling", nodes=["X", "Y"])
    tasks, _ = plan(config, {"cases": [case]})
    grid = {1, 2, 4, 8, 12, 16, 24, 32, 64, 128}
    assert len(tasks) == 7 * len(grid)
    for algorithm in config["libraries"]["whydra"]["algorithms"]:
        assert {t["n_jobs"] for t in tasks if t["algorithm"] == algorithm} == grid
    assert {t["limits"]["cpu_budget"] for t in tasks} == {80}


def test_report_distinguishes_end_to_end_speedup_and_pending_cases():
    baseline, multi = task("one"), task("multi", 128)
    pending = dict(multi, id="pending", dataset_id="case2")
    for item in (baseline, multi, pending):
        item["limits"]["cpu_budget"] = 80
    records = [
        dict(task=baseline, result=dict(status="ok", fit_seconds=2., total_seconds=4., graph_hash="g")),
        dict(task=multi, result=dict(status="ok", fit_seconds=1., total_seconds=5., graph_hash="g",
             resources={"cgroup": {"memory.peak": "4096"}}, details={"execution": {"actual_backend": "serial"}})),
    ]
    rows = rows_from_records(records, [baseline, multi, pending])
    assert rows[1]["speedup"] == 2 and rows[1]["total_speedup"] == .8
    assert rows[1]["peak_cgroup_memory_bytes"] == 4096 and rows[1]["reported_backend"] == "serial"
    assert rows[1]["workers_exceed_cpu_budget"]
    group = next(g for g in summarize(rows) if g["n_jobs"] == 128)
    assert group["total_speedup"]["eligible_datasets"] == 2
    assert group["statuses"] == {"ok": 1, "not_run": 1}
    records[0]["result"]["details"] = {"scientific_valid": False}
    invalid = rows_from_records(records)[1]
    assert invalid["speedup"] is invalid["total_speedup"] is None


def test_resume_keeps_an_orphaned_graph_with_its_interrupted_attempt(tmp_path):
    folder = tmp_path / "settings/test"
    folder.mkdir(parents=True)
    (folder / "graph.json").write_text("unfinished")
    run_queue([task()], {"case": {}}, tmp_path, lambda *_: {"status":"failed"},
              lambda *_: None, resume=True)
    assert not (folder / "graph.json").exists()
    assert next((folder / "attempts").glob("*/graph.json")).read_text() == "unfinished"


def test_session_budget_does_not_launch_more_work(tmp_path):
    calls = []
    records = run_queue([task()], {"case": {}}, tmp_path, lambda *args: calls.append(args), lambda *args: None,
                        deadline=time.monotonic() - 1)
    assert records == [] and calls == []


def test_timeout_removes_spawned_child(tmp_path):
    script = tmp_path / "spawn.py"
    pid_path = tmp_path / "pid"
    script.write_text("import subprocess,sys,time\nfrom pathlib import Path\n"
                      "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'])\n"
                      f"Path({str(pid_path)!r}).write_text(str(p.pid))\ntime.sleep(60)\n")
    result = run_isolated(task(), tmp_path / "result", command=[sys.executable, str(script)])
    assert result["status"] == "timeout"
    pid = int(pid_path.read_text())
    try:
        assert psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        pass


def test_missing_interpreter_is_a_saved_failure(tmp_path):
    result = run_isolated(task(), tmp_path, python=str(tmp_path / "missing"))
    assert result["status"] == "missing_dependency"
    assert json.loads((tmp_path / "result.json").read_text())["status"] == "missing_dependency"


def test_memory_limit_kills_only_the_fit(tmp_path):
    request = task()
    request["limits"].update(memory_bytes=48 * 2**20, timeout_seconds=5)
    result = run_isolated(request, tmp_path / "large", command=[sys.executable, "-c",
                          "import time; allocation=bytearray(80*2**20); time.sleep(30)"])
    assert result["status"] == "memory_limit"
    next_result = run_isolated(task("next"), tmp_path / "next", command=[sys.executable, "-c",
                               "from pathlib import Path; Path('fit.json').write_text('{\"status\":\"ok\"}')"])
    assert next_result["status"] == "ok"


def test_stale_fit_cannot_be_reused(tmp_path):
    (tmp_path / "fit.json").write_text('{"status":"ok","graph":"old"}')
    result = run_isolated(task(), tmp_path, command=[sys.executable, "-c", "pass"])
    assert result["status"] == "failed"
    assert list(tmp_path.glob("fit.previous-*.json"))


def test_reparented_workers_are_counted_and_killed(tmp_path):
    child = "import subprocess,sys; subprocess.Popen([sys.executable,'-c','import time; x=bytearray(32*2**20); time.sleep(30)'])"
    program = f"import subprocess,sys,time; subprocess.run([sys.executable,'-c',{child!r}]); time.sleep(30)"
    request = task()
    request["limits"]["timeout_seconds"] = .7
    result = run_isolated(request, tmp_path, command=[sys.executable, "-c", program])
    assert result["status"] == "timeout"
    assert result["resources"]["sampled_peak_tree"]["processes"] >= 2
    assert result["resources"]["sampled_peak_tree"]["rss_bytes"] > 32 * 2**20


def test_credentials_not_inherited(monkeypatch, tmp_path):
    monkeypatch.setenv("GH_TOKEN", "sensitive")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "sensitive")
    env = worker_environment(3, tmp_path)
    assert "GH_TOKEN" not in env and "AWS_SECRET_ACCESS_KEY" not in env
    assert env["OPENBLAS_NUM_THREADS"] == "1"


def test_paths_cannot_escape_data_root(tmp_path):
    with pytest.raises(ValueError):
        inside(tmp_path, "../outside")
    (tmp_path / "link").symlink_to(tmp_path.parent, target_is_directory=True)
    with pytest.raises(ValueError):
        inside(tmp_path, "link/outside")


def test_speedup_needs_matching_successful_baseline():
    a, b = task("a"), task("b", 2)
    records = [dict(task=a, result=dict(status="timeout")),
               dict(task=b, result=dict(status="ok", fit_seconds=1., graph_hash="graph"))]
    rows = rows_from_records(records)
    assert rows[1]["speedup"] is None
    records[0]["result"] = dict(status="ok", fit_seconds=4., graph_hash="different")
    rows = rows_from_records(records)
    assert rows[1]["speedup"] is None and rows[1]["raw_time_ratio"] == 4
    assert rows[1]["matches_one_worker"] is False


def test_repeats_are_not_independent_graphs():
    rows = []
    for repeat in range(5):
        item = task(str(repeat))
        item["seed"] = repeat
        rows += rows_from_records([dict(task=item, result=dict(status="ok", fit_seconds=1., graph_hash="same"))])
    summary = summarize(rows)[0]
    assert summary["fit_seconds"]["datasets"] == 1
    assert summary["fit_seconds"]["low"] is None
