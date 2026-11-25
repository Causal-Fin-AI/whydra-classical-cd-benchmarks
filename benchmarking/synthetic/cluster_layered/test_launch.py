"""Regression checks for the two published layered cluster jobs."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run as runner
from common import file_hash

spec = importlib.util.spec_from_file_location("layered_cluster_launch", HERE / "launch.py")
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def test_cluster_recipes_cover_baseline_and_parallel_grid():
    cases = [{"id": f"topology_layered_n100_seed{i}", "seed": i, "suite": "topology", "family": "layered",
              "nodes": [f"X{j}" for j in range(100)]} for i in range(5)]
    manifest = {"cases": cases}
    baseline, _ = runner.plan(launcher.load_recipe("single", None), manifest)
    assert len(baseline) == 110
    assert {t["n_jobs"] for t in baseline} == {1}
    pairs = {(t["library"], t["algorithm"]) for t in baseline}
    assert len(pairs) == 22
    serial = {("causal-learn", "PC"), ("causal-learn", "FCI"), ("pcalg", "FCI+")}
    all_ids = {t["id"] for t in baseline}
    grid = [32, 24, 16, 12, 8, 4, 2]
    for seed in range(5):
        tasks, _ = runner.plan(launcher.load_recipe("multi", seed), manifest)
        assert [t["n_jobs"] for t in tasks] == [n for n in grid for _ in range(19)]
        assert {(t["library"], t["algorithm"]) for t in tasks} == pairs - serial
        assert all(t["graph_seed"] == seed and t["capture_native_graph"] for t in tasks)
        all_ids.update(t["id"] for t in tasks)
    assert len(all_ids) == 775


def test_rerun_resumes_partial_shard_and_preserves_recipe(tmp_path, monkeypatch):
    data = tmp_path / "datasets"
    data.mkdir()
    (data / "manifest.json").write_text(json.dumps({"cases": [
        {"id": f"topology_layered_n100_seed{i}", "seed": i, "suite": "topology", "family": "layered",
         "nodes": ["A", "B"]} for i in range(5)]}))
    monkeypatch.setattr(launcher, "MANIFEST_SHA256", file_hash(data / "manifest.json"))
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    monkeypatch.setattr(launcher.platform, "machine", lambda: "x86_64")
    monkeypatch.setattr(launcher.subprocess, "check_output", lambda *args, **kwargs: "{}")
    monkeypatch.setattr(runner, "docker_memory", lambda _: {"memory_limit_bytes": 200 * 2**30})
    recipes = []

    def checkpoint(command):
        folder = Path(command[command.index("--output") + 1])
        assert folder == tmp_path / "results/multi/seed3"
        folder.mkdir(parents=True, exist_ok=True)
        assert ("--resume" in command) == (folder / "manifest.json").exists()
        (folder / "manifest.json").write_text("{}")
        recipes.append(Path(command[command.index("--config") + 1]).read_bytes())
        finished = [0, 133][len(recipes) - 1]
        (folder / "progress.json").write_text(json.dumps({
            "state": "completed" if finished else "paused", "completed": finished, "total": 133}))

    monkeypatch.setattr(runner, "main", checkpoint)
    args = ["multi", "--seed", "3", "--data", str(data), "--output", str(tmp_path / "results")]
    with pytest.raises(SystemExit, match="0/133"):
        launcher.main(args)
    launcher.main(args)
    assert recipes[0] == recipes[1]
    assert json.loads(recipes[0])["datasets"] == ["topology_layered_n100_seed3"]
