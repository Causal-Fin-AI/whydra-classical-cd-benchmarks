"""Selection changes must reuse completed fits and preserve the complete study plan."""

import importlib.util
import json
from pathlib import Path
import sys

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run as runner
from cluster_layered.groups import load_groups, select_tasks
from common import file_hash

spec = importlib.util.spec_from_file_location("layered_groups_launch", HERE / "launch.py")
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def manifest():
    return {"cases": [{"id": f"topology_layered_n100_seed{i}", "seed": i, "suite": "topology",
                       "family": "layered", "nodes": ["A", "B"]} for i in range(5)]}


@pytest.mark.parametrize("study, fast_count, heavy_count", [("single", 90, 20), ("multi", 105, 28)])
def test_measured_groups_partition_the_full_plan(study, fast_count, heavy_count):
    tasks, _ = runner.plan(launcher.load_recipe(study, 2), manifest())
    groups = load_groups(HERE / "groups.json")
    fast = select_tasks(tasks, groups, ["fast"])
    heavy = select_tasks(tasks, groups, ["heavy"])
    both = select_tasks(tasks, groups, ["all"])
    assert (len(fast), len(heavy)) == (fast_count, heavy_count)
    assert {task["id"] for task in fast}.isdisjoint(task["id"] for task in heavy)
    assert {task["id"] for task in both} == {task["id"] for task in tasks}
    assert both == fast + heavy
    assert select_tasks(tasks, groups, ["fast", "all", "heavy"]) == both


def test_custom_group_and_filters_select_exact_settings(tmp_path):
    path = tmp_path / "groups.json"
    path.write_text(json.dumps({"schema_version": 1, "groups": {
        "pilot": {"pairs": [["whydra", "PC"], ["tetrad", "PC"]], "workers": [32, 16],
                  "seeds": [3], "datasets": ["*layered*"]}}}))
    tasks, _ = runner.plan(launcher.load_recipe("multi", 3), manifest())
    selected = select_tasks(tasks, load_groups(path), ["pilot"], workers=[16])
    assert {(task["library"], task["algorithm"], task["n_jobs"], task["graph_seed"])
            for task in selected} == {("whydra", "PC", 16, 3), ("tetrad", "PC", 16, 3)}
    with pytest.raises(ValueError, match="no tasks"):
        select_tasks(tasks, load_groups(path), ["pilot"], seed=4)
    with pytest.raises(ValueError, match="Unknown experiment groups"):
        select_tasks(tasks, load_groups(path), ["typo"])


def test_overlapping_selections_resume_without_rerunning_fits(tmp_path):
    tasks, cases = runner.plan(launcher.load_recipe("multi", 0), manifest())
    tasks = tasks[:3]
    called, states = [], []
    def execute(task, *_):
        called.append(task["id"])
        return {"status": "timeout" if len(called) == 1 else "ok"}
    def progress(records, _, state):
        states.append(state)
    runner.run_queue(tasks, cases, tmp_path, execute, progress, selected_ids=[tasks[1]["id"]])
    assert called == [tasks[1]["id"]]
    assert states[-1] == "selection_completed"
    records = runner.run_queue(tasks, cases, tmp_path, execute, progress, resume=True,
                               selected_ids=[tasks[1]["id"], tasks[2]["id"]])
    assert called == [tasks[1]["id"], tasks[2]["id"]]
    assert states[-1] == "selection_completed"
    records = runner.run_queue(tasks, cases, tmp_path, execute, progress, resume=True,
                               selected_ids=[task["id"] for task in tasks])
    assert called == [tasks[1]["id"], tasks[2]["id"], tasks[0]["id"]]
    assert len(records) == 3 and states[-1] == "completed"
    assert sum(record["result"]["status"] == "timeout" for record in records) == 1


def test_launcher_default_timeout_and_same_envelope_baseline(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    (data / "manifest.json").write_text(json.dumps(manifest()))
    monkeypatch.setattr(launcher, "MANIFEST_SHA256", file_hash(data / "manifest.json"))
    commands, recipes, ids = [], [], []
    def inspect(command):
        commands.append(command)
        recipes.append(json.loads(Path(command[command.index("--config") + 1]).read_text()))
        ids.append(json.loads(Path(command[command.index("--select-tasks") + 1]).read_text()))
    monkeypatch.setattr(runner, "main", inspect)
    base = ["single", "--data", str(data), "--dry-run", "--resource-profile", "multi"]
    launcher.main([*base, "--group", "fast", "--seed", "0"])
    launcher.main([*base, "--group", "heavy"])
    assert recipes[0] == recipes[1]
    assert recipes[0]["limits"]["timeout_seconds"] == 1800
    assert recipes[0]["limits"]["cpu_budget"] == 32
    assert recipes[0]["limits"]["memory_bytes"] == 200 * 2**30
    assert len(ids[0]) == 18 and len(ids[1]) == 20
    launcher.main([*base, "--timeout-minutes", "12.5"])
    assert recipes[-1]["limits"]["timeout_seconds"] == 750
    assert not set(ids[-1]) & set(ids[0])
    with pytest.raises(SystemExit):
        launcher.main([*base, "--timeout-minutes", "nan"])


def test_generic_recipe_groups_and_timeout_overrides(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    data.mkdir()
    inputs = manifest()
    for case in inputs["cases"]:
        case["rows"] = 10000
    (data / "manifest.json").write_text(json.dumps(inputs))
    recipe = launcher.load_recipe("single", 0)
    config = tmp_path / "recipe.json"
    config.write_text(json.dumps(recipe))
    monkeypatch.setattr(runner, "verify_inputs", lambda *_: None)
    args = ["--config", str(config), "--data", str(data), "--dry-run",
            "--groups-file", str(HERE / "groups.json"), "--group", "fast"]
    runner.main(args)
    report = json.loads(capsys.readouterr().out)
    assert report["experiments"] == 90 and report["plan_experiments"] == 110
    assert report["timeout_seconds"] == [1200]
    runner.main([*args, "--timeout-minutes", "30"])
    assert json.loads(capsys.readouterr().out)["timeout_seconds"] == [1800]
    del recipe["limits"]["timeout_seconds"]
    config.write_text(json.dumps(recipe))
    runner.main(args)
    assert json.loads(capsys.readouterr().out)["timeout_seconds"] == [1800]
    tasks, _ = runner.plan(recipe, manifest())
    assert {task["limits"]["timeout_seconds"] for task in tasks} == {1800}


def test_resuming_a_different_group_keeps_previous_progress_on_session_expiry(tmp_path):
    tasks, cases = runner.plan(launcher.load_recipe("multi", 0), manifest())
    tasks = tasks[:2]
    runner.run_queue(tasks, cases, tmp_path, lambda *_: {"status": "ok"}, lambda *_: None,
                     selected_ids=[tasks[1]["id"]])
    snapshots = []
    records = runner.run_queue(tasks, cases, tmp_path, lambda *_: pytest.fail("Unexpected fit"),
                               lambda records, current, state: snapshots.append((len(records), state)),
                               resume=True, deadline=0, selected_ids=[tasks[0]["id"]])
    assert len(records) == 1 and snapshots[-1] == (1, "budget_exhausted")
