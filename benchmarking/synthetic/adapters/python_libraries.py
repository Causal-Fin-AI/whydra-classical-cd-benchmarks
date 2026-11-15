"""Native public APIs for the Python comparison libraries."""

import os

from .conversion import from_binary, from_endpoints, from_pdag, from_pywhy, save_native_edges, save_native_matrix, timed


def _causal_learn(request, data, nodes, parameters):
    from causallearn.search.ConstraintBased.PC import pc
    from causallearn.search.ConstraintBased.FCI import fci

    algorithm = request["algorithm"]
    options = {"alpha": parameters["alpha"], "show_progress": False, "verbose": False,
               "node_names": nodes}
    if algorithm == "PC":
        if parameters["max_cond_vars"] is not None:
            from . import UnsupportedConfiguration
            raise UnsupportedConfiguration("causal-learn PC has no public conditioning-depth parameter")
        options.update(indep_test="fisherz", stable=True, uc_rule=0, uc_priority=2)
        result, measurement = timed(lambda: pc(data.copy(), **options).G)
    else:
        options.update(independence_test_method="fisherz",
                       depth=-1 if parameters["max_cond_vars"] is None else parameters["max_cond_vars"],
                       max_path_length=parameters.get("max_path_length") or -1)
        result, measurement = timed(lambda: fci(data.copy(), **options)[0])
    save_native_matrix(request, result.graph, [n.get_name() for n in result.get_nodes()], measurement,
                       "causal-learn row endpoint: -1 tail, 1 arrow, 2 circle")
    graph = from_endpoints(result.graph, nodes, "cpdag" if algorithm == "PC" else "pag",
                           {-1: "tail", 1: "arrow", 2: "circle"})
    return {**measurement, "graph": graph, "details": {"resolved_options": options}}


def _pgmpy(request, data, nodes, parameters):
    import pandas as pd
    from pgmpy.causal_discovery import PC

    options = {"variant": "parallel", "ci_test": "fisher_z" if parameters["ci_test"] == "fisherz" else "pearsonr",
               "return_type": "pdag", "significance_level": parameters["alpha"],
               "max_cond_vars": data.shape[1] - 2 if parameters["max_cond_vars"] is None else parameters["max_cond_vars"],
               "n_jobs": request["n_jobs"], "show_progress": False}

    def fit():
        return PC(**options).fit(pd.DataFrame(data.copy(), columns=nodes)).causal_graph_

    result, measurement = timed(fit)
    save_native_edges(request, result.nodes(), result.edges(), measurement, "pgmpy PDAG directed arcs; reciprocal arcs denote an undirected edge")
    return {**measurement, "graph": from_pdag(result, nodes), "details": {"resolved_options": options}}


def _gcastle(request, data, nodes, parameters):
    from castle.algorithms.pc.pc import PC

    options = {"variant": "parallel", "alpha": parameters["alpha"], "ci_test": "fisherz"}
    batch_size = parameters.get("batch_size")
    if batch_size is not None and (isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1):
        raise ValueError("batch_size must be a positive integer")
    # gCastle updates adjacency between batches. One batch per depth uses a frozen skeleton.
    learning_options = {"p_cores": request["n_jobs"], "s": batch_size is not None, "batch": batch_size}

    def fit():
        model = PC(**options)
        model.learn(data.copy(), columns=nodes, **learning_options)
        return model.causal_matrix

    result, measurement = timed(fit)
    save_native_matrix(request, result, nodes, measurement, "gCastle adjacency: 1 at [i,j] denotes i to j; reciprocal entries are undirected")
    return {**measurement, "graph": from_binary(result, nodes),
            "details": {"resolved_options": {**options, **learning_options}}}


def _dodiscover(request, data, nodes, parameters):
    import pandas as pd
    from dodiscover import make_context
    from dodiscover.ci import FisherZCITest
    from dodiscover.constraint import PC, FCI

    algorithm = request["algorithm"]
    # The separate validation probe fails at this pinned source revision.
    # Do not run it here: it would warm up only this library before fitting.
    revision = "6e64456198a5b66e515f250a8f4b143ebc31c9a6"
    issues = [{
        "code": "dodiscover_fisherz_column_order",
        "message": "Native Fisher-Z tests the first two selected columns, which need not be the requested X/Y. "
                   "This unchanged implementation is a diagnostic baseline, excluded from scientific headline comparisons.",
        "source": "dodiscover/ci/fisher_z_test.py:fisherz",
        "verified_source_revision": revision,
        "revalidate_after_source_update": True,
    }]
    options = {"alpha": parameters["alpha"], "n_jobs": request["n_jobs"],
               "max_cond_set_size": parameters["max_cond_vars"], "max_combinations": None,
               "keep_sorted": False, "max_iter": parameters.get("max_iter", 1000)}
    if algorithm == "FCI":
        options.update(selection_bias=parameters.get("selection_bias", True),
                       max_path_length=parameters.get("max_path_length"))

    def fit():
        model = (PC if algorithm == "PC" else FCI)(ci_estimator=FisherZCITest(), **options)
        frame = pd.DataFrame(data.copy(), columns=nodes)
        context = make_context().variables(data=frame).build()
        model.learn_graph(frame, context=context)
        return model

    model, measurement = timed(fit)
    graph = from_pywhy(model.graph_, nodes, "cpdag" if algorithm == "PC" else "pag")
    return {**measurement, "graph": graph,
            "details": {"resolved_options": options,
                        "ci_tests": getattr(model, "n_ci_tests", None),
                        "validation": {"check": "ci_column_order_invariance",
                                       "status": "known_failure_at_pinned_revision",
                                       "verified_source_revision": revision,
                                       "scope": "Separate validation; no probe runs in the fit worker"},
                        "validation_issues": issues, "scientific_valid": False}}


def _andrey(request, data, nodes, parameters):
    # Set before importing: auto backend could otherwise choose a GPU.
    os.environ["ANDREY_BACKEND"] = "numpy"
    os.environ["ANDREY_N_JOBS"] = str(request["n_jobs"])
    os.environ["ANDREY_TIE_BREAK"] = "position"
    import andrey
    import pandas as pd

    algorithm = request["algorithm"]
    options = {"alpha": parameters["alpha"], "indep_test": "fisherz", "seed": request["seed"],
               "max_depth": parameters["max_cond_vars"],
               "collider_rule": "conservative" if algorithm == "CFCI" else "sepsets"}
    if algorithm == "PC":
        options["collider_order"] = "column"
    else:
        options["possible_dsep"] = parameters.get("possible_dsep", "fast")
    if algorithm == "GFCI":
        options.update(score_func="bic", penalty_discount=parameters.get("penalty_discount", 1.0),
                       ebic_gamma=0.0, max_parents=None)
    function = {"PC": andrey.pc, "FCI": andrey.fci, "CFCI": andrey.fci, "GFCI": andrey.gfci}[algorithm]
    result, measurement = timed(lambda: function(pd.DataFrame(data.copy(), columns=nodes), **options))
    structure = result.structure
    save_native_matrix(request, structure.to_numpy(), structure.labels, measurement, "Andrey row endpoint: 1 tail, 2 arrow, 3 circle")
    if list(structure.labels) != list(nodes):
        raise ValueError("Andrey output reordered the columns")
    graph = from_endpoints(structure.to_numpy(), nodes, "cpdag" if algorithm == "PC" else "pag",
                           {1: "tail", 2: "arrow", 3: "circle"})
    return {**measurement, "graph": graph,
            "details": {"resolved_options": options, "native_metadata": dict(result.metadata),
                        "backend": "numpy", "tie_break": "position",
                        "parallelism_note": "Native thresholds may keep small fits sequential"}}


def _bnlearn(request, data, nodes, parameters):
    import pandas as pd
    import bnlearn

    from pgmpy.ci_tests import FisherZ

    options = {"methodtype": "pc", "params_pc": {"ci_test": parameters["ci_test"], "alpha": parameters["alpha"]}, "n_jobs": 1}

    def fit():
        frame = pd.DataFrame(data.copy(), columns=nodes)
        if parameters["ci_test"] == "pearsonr":
            return bnlearn.structure_learning.fit(frame, **options)
        # The legacy pgmpy PC accepts a callable, but passes two extra keywords to it.
        test = FisherZ(data=frame)
        def fisher_z(x, y, z, *, significance_level, **kwargs):
            return test(X=x, Y=y, Z=z, significance_level=significance_level)
        return bnlearn.structure_learning.fit(frame, methodtype="pc", n_jobs=1,
                params_pc={"ci_test": fisher_z, "alpha": parameters["alpha"]})

    result, measurement = timed(fit)
    return {**measurement, "graph": from_pdag(result["pdag"], nodes),
            "details": {"resolved_options": options, "max_cond_vars": 5, "engine": "pgmpy",
                        "comparison_note": "Depth-five PC; public fit includes additional structure scoring"}}


def execute(request, data, nodes, parameters):
    return {"causal-learn": _causal_learn, "pgmpy": _pgmpy, "gcastle": _gcastle,
            "dodiscover": _dodiscover, "andrey": _andrey, "bnlearn-python": _bnlearn}[
                request["library"]](request, data, nodes, parameters)
