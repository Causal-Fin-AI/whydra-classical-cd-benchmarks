"""Explicit CPU-only entry points; optional libraries are imported only when used."""

import importlib
import math
import random
from pathlib import Path

MAX_WORKERS = 128
R_LIBRARIES = {"bnlearn-r", "pcalg", "parallelpc"}


class UnsupportedConfiguration(ValueError):
    """The requested work cannot be performed by this unchanged implementation."""


CAPABILITIES = {
    "whydra": {"algorithms": ["PC", "RAI", "FCI", "CFCI", "RFCI", "GFCI", "FCI+"],
               "parallel": True, "ci_tests": ["fisherz"], "backend": "processes; FCI is hybrid"},
    "causal-learn": {"algorithms": ["PC", "FCI"], "parallel": False,
                     "ci_tests": ["fisherz"], "backend": "sequential"},
    "causality-lab": {"algorithms": ["PC", "RAI", "FCI"], "parallel": False,
                      "ci_tests": ["fisherz"], "backend": "sequential"},
    "tigramite": {"algorithms": ["PC"], "parallel": False,
                  "ci_tests": ["fisherz"], "backend": "sequential, contemporaneous PC"},
    "parallelpc": {"algorithms": ["PC", "FCI", "RFCI"], "parallel": True,
                   "ci_tests": ["fisherz"], "backend": "R fork workers for parallel skeleton tests"},
    "pgmpy": {"algorithms": ["PC"], "parallel": True,
              "ci_tests": ["fisherz", "pearsonr"], "backend": "joblib processes"},
    "gcastle": {"algorithms": ["PC"], "parallel": True,
                "ci_tests": ["fisherz"], "backend": "joblib processes"},
    "dodiscover": {"algorithms": ["PC", "FCI"], "parallel": True,
                   "ci_tests": ["fisherz"], "backend": "joblib processes"},
    "andrey": {"algorithms": ["PC", "FCI", "CFCI", "GFCI"], "parallel": True,
               "ci_tests": ["fisherz"], "backend": "processes above native workload thresholds"},
    "bnlearn-python": {"algorithms": ["PC"], "parallel": False,
                       "ci_tests": ["fisherz", "pearsonr"], "backend": "sequential pgmpy wrapper",
                       "max_cond_vars": 5},
    "tetrad": {"algorithms": ["PC", "FCI", "RFCI", "GFCI"], "parallel": True,
               "ci_tests": ["fisherz"], "backend": "JVM threads: stable FAS common pool; GFCI also configures FGES threads"},
    "pcalg": {"algorithms": ["PC", "FCI", "CFCI", "RFCI", "FCI+"], "parallel": True,
              "sequential_algorithms": ["FCI+"], "ci_tests": ["fisherz"],
              "backend": "OpenMP threads only for unconditional skeleton tests; conditional tests and orientation sequential"},
    "bnlearn-r": {"algorithms": ["PC"], "parallel": True,
                  "ci_tests": ["fisherz"], "backend": "R PSOCK worker processes"},
}

COMMON_PARAMETERS = {"alpha", "ci_test", "max_cond_vars", "max_path_length", "profile"}
EXTRA_PARAMETERS = {
    "whydra": {"ges_max_operator_set"}, "andrey": {"penalty_discount", "possible_dsep"},
    "tetrad": {"penalty_discount"}, "gcastle": {"batch_size"},
    "pcalg": {"selection_bias"}, "causality-lab": {"selection_bias"}, "dodiscover": {"selection_bias", "max_iter"},
}


def capability(library, algorithm):
    item = CAPABILITIES[library]
    if algorithm not in item["algorithms"]:
        raise UnsupportedConfiguration(f"Unsupported algorithm/library: {library}/{algorithm}")
    return {**item, "supports_parallel": item["parallel"] and algorithm not in item.get("sequential_algorithms", [])}


def validate_request(request):
    """Reject ignored options instead of pretending they changed the experiment."""
    library, algorithm = request["library"], request["algorithm"]
    if library not in CAPABILITIES or algorithm not in CAPABILITIES[library]["algorithms"]:
        raise UnsupportedConfiguration(f"Unsupported algorithm/library: {library}/{algorithm}")
    capability = CAPABILITIES[library]
    jobs = request["n_jobs"]
    if isinstance(jobs, bool) or not isinstance(jobs, int) or not 1 <= jobs <= MAX_WORKERS:
        raise ValueError(f"n_jobs must be an integer in 1..{MAX_WORKERS}")
    sequential = not capability["parallel"] or algorithm in capability.get("sequential_algorithms", [])
    if sequential and jobs != 1:
        raise UnsupportedConfiguration(f"{library}/{algorithm} has no exposed worker-count setting")
    parameters = dict(request.get("parameters", {}))
    unknown = set(parameters) - COMMON_PARAMETERS - EXTRA_PARAMETERS.get(library, set())
    if unknown:
        raise UnsupportedConfiguration(f"Unrecognized settings for {library}: {sorted(unknown)}")
    parameters.setdefault("alpha", 0.05)
    parameters.setdefault("ci_test", "fisherz")
    parameters.setdefault("max_cond_vars", None)
    if not isinstance(parameters["alpha"], (int, float)) or not 0 < parameters["alpha"] < 1:
        raise ValueError("alpha must be between zero and one")
    if parameters["ci_test"] not in capability["ci_tests"]:
        raise UnsupportedConfiguration(f"{library} does not expose CI test {parameters['ci_test']}")
    cap = parameters["max_cond_vars"]
    if cap is not None and (isinstance(cap, bool) or not isinstance(cap, int) or cap < 0):
        raise ValueError("max_cond_vars must be null or a nonnegative integer")
    if library == "bnlearn-python" and (cap != 5 or parameters.get("profile") != parameters["ci_test"] + "-depth5"):
        raise UnsupportedConfiguration("Python bnlearn requires a depth-five profile for its CI test")
    if library == "causality-lab" and cap is not None:
        raise UnsupportedConfiguration("causality-lab does not expose a conditioning-depth cap")
    if library == "gcastle" and cap is not None:
        raise UnsupportedConfiguration("gCastle PC does not expose a conditioning-depth cap")
    if library == "causal-learn" and algorithm == "PC" and cap is not None:
        raise UnsupportedConfiguration("causal-learn PC has no public conditioning-depth parameter")
    if library == "pcalg" and algorithm == "FCI+" and cap is not None:
        raise UnsupportedConfiguration("pcalg FCI+ has no conditioning-depth parameter")
    for key in ("penalty_discount", "ges_max_operator_set"):
        if key in parameters and algorithm != "GFCI":
            raise UnsupportedConfiguration(f"{key} applies only to GFCI")
    if "possible_dsep" in parameters and algorithm not in {"FCI", "CFCI", "GFCI"}:
        raise UnsupportedConfiguration("possible_dsep applies only to FCI/CFCI/GFCI")
    if "selection_bias" in parameters and algorithm == "PC":
        raise UnsupportedConfiguration("selection_bias does not apply to PC")
    if "selection_bias" in parameters:
        if not isinstance(parameters["selection_bias"], bool):
            raise ValueError("selection_bias must be a boolean")
        if library == "causality-lab" and algorithm != "FCI":
            raise UnsupportedConfiguration("Only causality-lab FCI exposes selection_bias")
        if library == "pcalg" and algorithm == "RFCI":
            raise UnsupportedConfiguration("pcalg RFCI has no selection-bias switch")
    if "seed" in request:
        seed = request["seed"]
        maximum = 2**31 - 1 if library in R_LIBRARIES else 2**32 - 1
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed <= maximum:
            raise ValueError(f"seed must be an integer in 0..{maximum}")
    path_limit = parameters.get("max_path_length")
    if path_limit is not None:
        if isinstance(path_limit, bool) or not isinstance(path_limit, int) or path_limit < 1:
            raise ValueError("max_path_length must be null or a positive integer")
        if library not in {"causal-learn", "tetrad", "dodiscover"} or algorithm == "PC":
            raise UnsupportedConfiguration("This entry point does not expose a path-length limit")
    for name in ("penalty_discount",):
        if name in parameters and (not isinstance(parameters[name], (int, float))
                                   or not math.isfinite(parameters[name]) or parameters[name] < 0):
            raise ValueError(f"{name} must be finite and nonnegative")
    return parameters


def run(request):
    """Read one numeric input, then execute exactly one fresh fit."""
    import numpy as np

    parameters = validate_request(request)
    if request["library"] in R_LIBRARIES:
        raise UnsupportedConfiguration("Use adapters/r_worker.R for R libraries")
    path = Path(request["data_path"])
    if path.suffix == ".npy":
        data = np.load(path, allow_pickle=False)
    elif path.suffix == ".csv":
        data = np.loadtxt(path, delimiter=",", skiprows=int(request.get("csv_header", True)), ndmin=2)
    else:
        raise ValueError("Only generated .npy or .csv data is supported")
    if (data.ndim != 2 or min(data.shape) < 2 or not np.issubdtype(data.dtype, np.number)
            or np.iscomplexobj(data) or not np.isfinite(data).all()):
        raise ValueError("Expected a finite numeric table with at least two rows and columns")
    nodes = request.get("nodes", [f"X{i+1}" for i in range(data.shape[1])])
    if len(nodes) != data.shape[1] or len(set(nodes)) != len(nodes) or not all(isinstance(n, str) for n in nodes):
        raise ValueError("Node labels must be unique strings matching the data columns")
    seed = request["seed"]
    if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2**32:
        raise ValueError("seed must be an integer in 0..2**32-1")
    random.seed(seed)
    np.random.seed(seed)
    library = request["library"]
    module_name = {"whydra": "whydra", "tetrad": "tetrad", "tigramite": "tigramite",
                   "causality-lab": "causality_lab"}.get(library, "python_libraries")
    module = importlib.import_module(f"{__name__}.{module_name}")
    result = module.execute(request, data, nodes, parameters)
    result["details"].update({"requested_jobs": request["n_jobs"], "seed": seed,
                               "parameters": parameters, "warmups": 0,
                               "native_backend": CAPABILITIES[library]["backend"],
                               "fit_scope": "data preparation and one search; excludes file loading and imports"})
    return result
