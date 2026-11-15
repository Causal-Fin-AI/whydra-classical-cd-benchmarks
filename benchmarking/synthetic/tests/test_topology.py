"""Run the paid topology protocol through the same task and recipe checks as a job."""
import importlib.util
from pathlib import Path
import sys

import numpy as np

BENCH = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BENCH))
from adapters import conversion
from seed_protocol import planned_tasks
import worker


def module(name):
    spec = importlib.util.spec_from_file_location(name, BENCH / "cloud" / f"{name}.py")
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def test_protocol_coverage_and_cpu_budget():
    planner = module("topology-plan")
    for jobs, count, cpus in (([1], 22, 1), ([8, 32], 38, 32), ([8, 12, 16, 24], 76, 32)):
        config = planner.recipe(jobs, ["x"], jobs != [1], 600)
        tasks = planned_tasks([config], {"cases": [dict(id="x", seed=0, nodes=["a", "b"], family="er", suite="topology")]})
        assert len(tasks) == count
        assert all(t["limits"]["cpu_budget"] == cpus and t["capture_native_graph"] for t in tasks.values())
        assert all(t["library"] != "dodiscover" for t in tasks.values())
        assert {t["algorithm"] for t in tasks.values() if t["library"] == "andrey"} == {"PC"}



def test_rejected_cycle_keeps_fit_time_graph_and_native_output(monkeypatch, tmp_path):
    import adapters
    nodes = ["a", "b", "c"]
    native = np.array([[0, 1, -1], [-1, 0, 1], [1, -1, 0]])
    def fit(request):
        measurement = {"fit_seconds": .125}
        conversion.save_native_matrix(request, native, nodes, measurement, "column endpoints")
        return dict(measurement, graph=conversion.from_endpoints(native, nodes, "cpdag", {-1:"tail", 1:"arrow"}, "column"))
    monkeypatch.setattr(adapters, "run", fit)
    monkeypatch.chdir(tmp_path)
    result = worker.execute(dict(seed=0, capture_native_graph=True))
    assert result["status"] == "invalid_graph" and result["error"] == "directed cycle"
    assert result["fit_seconds"] == .125 and len(result["graph"]["edges"]) == 3
    assert (np.load("native-graph.npz")["matrix"] == native).all()
