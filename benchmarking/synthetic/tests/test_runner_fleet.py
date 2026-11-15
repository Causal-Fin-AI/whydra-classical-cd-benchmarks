"""Fleet planning preserves paired comparisons under smaller machine budgets."""

import json
from collections import defaultdict

import pytest

import run
from run import docker_memory, paired_small_first, plan, resolve_memory


def recipe():
    return dict(jobs=[8, 1, 4], repeat_seeds=[2, 0], order_seed=42,
                order="paired_small_first", pc_last=True,
                limits=dict(timeout_seconds=120, memory_bytes=2**30,
                            minimum_available_ram_bytes=1, minimum_disk_free_bytes=1,
                            sample_seconds=.5, cpu_budget=4, pids=2048),
                libraries={"whydra": dict(algorithms=["PC", "FCI"],
                           parameters=dict(ci_test="fisherz", alpha=.05, max_cond_vars=None))})


def manifest():
    return {"cases": [dict(id=key, nodes=[f"X{i}" for i in range(n)], seed=seed,
                           family="mixed", suite="scaling", rows=10000)
                      for key, n, seed in [("large", 50, 0), ("small_b", 20, 1), ("small_a", 20, 0)]]}


def test_pairs_finish_before_larger_inputs_and_pc_last_is_ignored():
    tasks, _ = plan(recipe(), manifest())
    actual = [(len(t["nodes"]), t["dataset_id"], t["library"], t["algorithm"], t["seed"], t["n_jobs"])
              for t in tasks]
    assert actual == sorted(actual)
    assert tasks[0]["dataset_id"] == "small_a"
    assert tasks[-1]["dataset_id"] == "large"
    grouped = defaultdict(list)
    for task in tasks:
        grouped[task["dataset_id"], task["algorithm"], task["seed"]].append(task["n_jobs"])
    assert all(counts == [1, 4, 8] for counts in grouped.values())
    # PC completes on the first small graph before FCI starts the next graph.
    first_pc = next(i for i, task in enumerate(tasks) if task["algorithm"] == "PC")
    next_graph = next(i for i, task in enumerate(tasks) if task["dataset_id"] == "small_b")
    assert first_pc < next_graph


def test_combined_recipes_restore_global_small_first_order():
    recipes = [recipe(), recipe()]
    recipes[0]["datasets"] = ["large"]
    recipes[1]["datasets"] = ["small_*"]
    recipes[0]["limits"]["timeout_seconds"] = 120
    recipes[1]["limits"]["timeout_seconds"] = 240
    tasks = [task for config in recipes for task in plan(config, manifest())[0]]
    assert len(tasks[0]["nodes"]) == 50
    ordered = paired_small_first(tasks)
    assert len(ordered[0]["nodes"]) == 20
    assert len(ordered[-1]["nodes"]) == 50
    assert ordered[0]["n_jobs"] == 1


def test_legacy_random_order_and_pc_last_remain_available():
    config = recipe()
    config.pop("order")
    tasks, _ = plan(config, manifest())
    assert tasks == plan(config, manifest())[0]
    pc_flags = [task["algorithm"] == "PC" for task in tasks]
    assert pc_flags == sorted(pc_flags)
    config["order_seed"] += 1
    assert [task["id"] for task in plan(config, manifest())[0]] != [task["id"] for task in tasks]
    config["order"] = "unknown"
    with pytest.raises(ValueError, match="order must"):
        plan(config, manifest())


@pytest.mark.parametrize("gib", [32, 256])
def test_linux_docker_memory_uses_eighty_percent_of_effective_capacity(monkeypatch, gib):
    physical = gib * 2**30
    host = dict(physical_bytes=physical, cgroup_limit_bytes=None,
                effective_bytes=physical, cgroup_counters=[])
    monkeypatch.setattr(run.sys, "platform", "linux")
    monkeypatch.setattr(run, "datasphere_memory", lambda: host)
    receipt = docker_memory({"MemTotal": physical})
    assert receipt["daemon_physical_bytes"] == physical
    assert receipt["effective_bytes"] == physical
    assert receipt["reserve_percent"] == 20
    assert receipt["memory_limit_bytes"] == physical * 4 // 5
    fractional = recipe()
    fractional["limits"].pop("memory_bytes")
    fractional["limits"]["memory_fraction"] = .8
    config = resolve_memory(fractional, receipt["memory_limit_bytes"])
    assert config["limits"]["memory_bytes"] == receipt["memory_limit_bytes"]
    assert "memory_fraction" not in config["limits"]
    assert "memory_fraction" in fractional["limits"]


def test_linux_docker_cannot_claim_enclosing_cgroup_ram(monkeypatch):
    host = dict(physical_bytes=512 * 2**30, cgroup_limit_bytes=1009,
                effective_bytes=1009, cgroup_counters=[dict(file="/sys/fs/cgroup/memory.max", limit_bytes=1009)])
    monkeypatch.setattr(run.sys, "platform", "linux")
    monkeypatch.setattr(run, "datasphere_memory", lambda: host)
    receipt = docker_memory({"MemTotal": 512 * 2**30})
    assert receipt["effective_bytes"] == 1009
    assert receipt["memory_limit_bytes"] == 807
    assert receipt["cgroup_counters"] == host["cgroup_counters"]
    assert resolve_memory({"limits": {"memory_bytes": 2000}}, 807)["limits"]["memory_bytes"] == 807
    assert resolve_memory({"limits": {"memory_bytes": 500}}, 807)["limits"]["memory_bytes"] == 500


def test_macos_docker_uses_daemon_vm_capacity(monkeypatch):
    monkeypatch.setattr(run.sys, "platform", "darwin")
    def wrong_host():
        raise AssertionError("Host RAM is not the Docker VM's RAM")
    monkeypatch.setattr(run, "datasphere_memory", wrong_host)
    receipt = docker_memory({"MemTotal": 1009})
    assert receipt["effective_bytes"] == 1009
    assert receipt["memory_limit_bytes"] == 807


@pytest.mark.parametrize("value", [None, 0, -1, True, "1024"])
def test_invalid_daemon_memory_is_rejected(value):
    with pytest.raises(ValueError, match="physical RAM"):
        docker_memory({"MemTotal": value})


def test_docker_dry_run_needs_no_daemon_and_labels_capacity_estimate(monkeypatch, tmp_path, capsys):
    config = recipe()
    config["limits"].pop("memory_bytes")
    config["limits"]["memory_fraction"] = .8
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config))
    data = tmp_path / "data"
    data.mkdir()
    (data / "manifest.json").write_text(json.dumps(manifest()))
    monkeypatch.setattr(run, "verify_inputs", lambda *_: None)
    monkeypatch.setattr(run, "datasphere_memory", lambda: dict(memory_limit_bytes=807, effective_bytes=1009))
    monkeypatch.setattr(run.sys, "argv", ["run.py", "--config", str(config_path), "--data", str(data),
                                       "--runtime", "docker", "--dry-run"])
    run.main()
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["experiments"] == 36
    assert receipt["memory_bytes"] == [807]
    assert "estimate" in receipt["memory_policy"]["scope"]
