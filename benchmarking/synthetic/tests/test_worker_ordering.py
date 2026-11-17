import json

import pytest

import run
from report import rows_from_records


PRIORITY = [["causal-learn", "PC"], ["whydra", "FCI"], ["whydra", "PC"]]


def recipe(libraries):
    return dict(
        order="workers_descending", execution_priority=PRIORITY,
        jobs=[1, 2, 32, 24], repeat_seeds=[0], reference_workers=1,
        libraries={library: {"algorithms": algorithms} for library, algorithms in libraries.items()},
        limits=dict(timeout_seconds=1200, memory_bytes=2**30, minimum_available_ram_bytes=1,
                    minimum_disk_free_bytes=1, sample_seconds=.5, cpu_budget=32, pids=2048))


def manifest():
    return {"cases": [dict(id=f"layered_seed{seed}", seed=seed, family="layered", suite="topology",
                           nodes=["X", "Y"], rows=100) for seed in [1, 0]]}


def test_workers_descending_preserves_priority_and_late_baseline():
    config = recipe({"whydra": ["PC", "FCI"], "causal-learn": ["PC"]})
    config["capture_native_graph"] = True
    tasks, _ = run.plan(config, manifest())
    observed = [(task["n_jobs"], task["library"], task["algorithm"], task["graph_seed"]) for task in tasks]
    expected = [(workers, library, algorithm, seed)
                for workers in [32, 24, 2, 1]
                for library, algorithm in PRIORITY
                if workers == 1 or library != "causal-learn"
                for seed in [0, 1]]
    assert observed == expected
    assert {task["reference_workers"] for task in tasks} == {1}
    assert all(task["capture_native_graph"] is True for task in tasks)
    records = [dict(task=task, result=dict(status="ok", graph_hash="same", fit_seconds=32/task["n_jobs"],
                                         total_seconds=64/task["n_jobs"])) for task in tasks]
    rows = rows_from_records(records)
    assert rows[0]["speedup"] == rows[0]["total_speedup"] == 32


@pytest.mark.parametrize("priority, message", [
    (None, "requires an execution_priority"),
    ([], "requires an execution_priority"),
    (["whydra/PC"], "string pairs"),
    ([["whydra", "PC"], ["whydra", "PC"]], "duplicate"),
    ([["whydra", "FCI"]], "missing scheduled pairs"),
])
def test_workers_descending_rejects_invalid_priority(priority, message):
    config = recipe({"whydra": ["PC"]})
    config["execution_priority"] = priority
    with pytest.raises(ValueError, match=message):
        run.plan(config, manifest())


def test_main_combines_recipes_in_global_worker_order(tmp_path, monkeypatch):
    configs = [recipe({"whydra": ["PC"]}), recipe({"whydra": ["FCI"], "causal-learn": ["PC"]})]
    expected, _ = run.plan(recipe({"whydra": ["PC", "FCI"], "causal-learn": ["PC"]}), manifest())
    args = ["--data", str(tmp_path), "--dry-run"]
    for index, config in enumerate(configs):
        path = tmp_path / f"recipe-{index}.json"
        path.write_text(json.dumps(config))
        args.extend(["--config", str(path)])
    (tmp_path / "manifest.json").write_text(json.dumps(manifest()))
    monkeypatch.setattr(run, "verify_inputs", lambda *_: None)
    original_sort = run.workers_descending
    sorted_batches = []

    def capture_sort(tasks, priority):
        result = original_sort(tasks, priority)
        sorted_batches.append(result)
        return result

    monkeypatch.setattr(run, "workers_descending", capture_sort)
    run.main(args)
    assert len(sorted_batches) == 3
    assert sorted_batches[2] == expected

    configs[1]["execution_priority"] = list(reversed(PRIORITY))
    (tmp_path / "recipe-1.json").write_text(json.dumps(configs[1]))
    with pytest.raises(ValueError, match="must share their order and execution_priority"):
        run.main(args)
