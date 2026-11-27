"""The seven project implementations, without changing Whydra source."""

from .conversion import from_endpoints, save_native_matrix, timed


IMPLEMENTATIONS = {
    "PC": "ParallelPCStable", "RAI": "StandaloneRAIStable",
    "FCI": "StandaloneFCIStable", "CFCI": "StandaloneCFCIStableParallelCached",
    "RFCI": "StandaloneRFCIStable", "GFCI": "StandaloneGFCIStable",
    "FCI+": "StandaloneFCIPlusStableParallelCached",
}


def execute(request, data, nodes, parameters):
    from whydra import __version__
    from whydra.algorithms import create_standalone_algorithm
    from whydra.algorithms.graph_core.native_fisher import NATIVE_AVAILABLE, NATIVE_MATH_COMPATIBLE
    from whydra.algorithms.standalone.profiler import profiler

    algorithm = request["algorithm"]
    options = {"alpha": parameters["alpha"], "indep_test": "fisherz",
               "n_jobs": request["n_jobs"], "verbose": False, "show_progress": False}
    if parameters["max_cond_vars"] is not None:
        options["max_cond_set_size"] = parameters["max_cond_vars"]
    if algorithm in {"CFCI", "RFCI", "GFCI", "FCI+"}:
        options["skeleton_backend"] = "processes"
    if algorithm in {"CFCI", "GFCI"}:
        options["pdsep_backend"] = "processes"
    if algorithm == "RFCI":
        options["orient_backend"] = "processes"
    if algorithm == "FCI+":
        options.update(augment_backend="processes", dsep_backend="processes")
    if algorithm == "PC":
        options.update(stable=True, uc_rule=0, uc_priority=2)
    if algorithm == "GFCI":
        options.update(score_func="local_score_BIC", depth=-1,
                       ges_max_operator_set=parameters.get("ges_max_operator_set"))
    profiler.clear()

    def fit():
        model = create_standalone_algorithm(IMPLEMENTATIONS[algorithm], **options)
        return model.run(data.copy())

    native, measurement = timed(fit)
    kind = "cpdag" if algorithm in {"PC", "RAI"} else "pag"
    # Whydra's local GeneralGraph stores the endpoint at the column node;
    # causal-learn uses the same numbers with the opposite matrix orientation.
    save_native_matrix(request, native.graph, nodes, measurement, "Whydra column endpoint: -1 tail, 1 arrow, 2 circle")
    graph = from_endpoints(native.graph, nodes, kind, {-1: "tail", 1: "arrow", 2: "circle"}, "column")
    return {**measurement, "graph": graph,
            "details": {"version": __version__, "implementation": IMPLEMENTATIONS[algorithm], "resolved_options": options,
                        "native_fisher_available": NATIVE_AVAILABLE, "native_math_compatible": NATIVE_MATH_COMPATIBLE,
                        "execution": native.metadata.get("execution"),
                        "ci_computations": native.metadata.get("ci_computations"),
                        "ci_cache_hits": native.metadata.get("ci_cache_hits"),
                        "native_profiler_enabled": profiler.enabled,
                        "native_profile": list(profiler.records),
                        "ci_tests": None,
                        "ci_counter_note": "Counts cover the requests observed by this CI instance"}}
