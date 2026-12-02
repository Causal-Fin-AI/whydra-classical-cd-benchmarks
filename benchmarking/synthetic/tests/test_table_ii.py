"""Keep the five data sizes and the CPU rows of Table II runnable together."""

import json
from pathlib import Path

from run import plan, resolve_memory


def test_table_ii_cpu_plan():
    config = json.loads((Path(__file__).resolve().parents[1] / "configs/table-ii-cpu.json").read_text())
    sizes = [10, 50, 100, 250, 500]
    cases = [{"id": f"scaling_mixed_n{size}_seed0", "seed": 0, "family": "mixed", "suite": "scaling",
              "nodes": [f"X{i}" for i in range(size)]} for size in sizes]
    tasks, _ = plan(resolve_memory(config, 8 * 2**30), {"cases": cases})
    pairs = {
        "PC": {"andrey", "bnlearn-r", "causal-learn", "causality-lab", "gcastle", "parallelpc",
               "pcalg", "pgmpy", "tetrad", "tigramite", "whydra"},
        "RAI": {"causality-lab", "whydra"}, "FCI+": {"pcalg", "whydra"},
        "FCI": {"andrey", "causal-learn", "causality-lab", "parallelpc", "pcalg", "tetrad", "whydra"},
        "RFCI": {"parallelpc", "pcalg", "tetrad", "whydra"},
        "CFCI": {"andrey", "pcalg", "whydra"}, "GFCI": {"andrey", "tetrad", "whydra"},
    }
    expected = {(size, algorithm, library) for size in sizes
                for algorithm, libraries in pairs.items() for library in libraries}
    assert {(len(t["nodes"]), t["algorithm"], t["library"]) for t in tasks if t["n_jobs"] == 1} == expected
    assert {t["limits"]["timeout_seconds"] for t in tasks} == {300}
    for library in ("causality-lab", "tigramite"):
        assert {t["n_jobs"] for t in tasks if t["library"] == library} == {1}
    for algorithm in ("PC", "FCI", "RFCI"):
        assert {t["n_jobs"] for t in tasks if t["library"] == "parallelpc" and t["algorithm"] == algorithm} == set(config["jobs"])
