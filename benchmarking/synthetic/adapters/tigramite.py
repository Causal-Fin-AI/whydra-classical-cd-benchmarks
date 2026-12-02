"""Cross-sectional PC with Tigramite's public CI-test interface."""

import math

import numpy as np
from tigramite.data_processing import DataFrame
from tigramite.independence_tests.parcorr import ParCorr
from tigramite.pcmci import PCMCI

from .conversion import from_binary, save_native_matrix, timed


class FisherZ(ParCorr):
    """Use Tigramite's partial correlations with the benchmark's Fisher-Z test."""

    def get_analytic_significance(self, value, T, dim, xyz):
        # dim includes both tested variables, so |Z| = dim - 2.
        sample_factor = T - dim - 1
        if sample_factor <= 0 or not math.isfinite(value) or abs(value) > 1:
            raise ValueError("Undefined Fisher-Z test for this sample or partial correlation")
        if abs(value) == 1:
            return 0.0
        z = math.sqrt(sample_factor) * math.atanh(abs(value))
        return math.erfc(z / math.sqrt(2))


def _cpdag(graph, nodes):
    if graph.shape != (len(nodes), len(nodes), 1):
        raise ValueError("Expected Tigramite graph with one contemporaneous slice")
    marks = graph[:, :, 0]
    conflicts = np.count_nonzero(np.triu((marks == "x-x") | (marks.T == "x-x"), k=1))
    if conflicts:
        raise ValueError(f"Tigramite returned conflicting orientations (x-x) on {conflicts} edges")
    if not np.isin(marks, ["", "o-o", "-->", "<--"]).all():
        raise ValueError("Tigramite graph contains unsupported link marks")
    if not (np.array_equal(marks == "-->", marks.T == "<--") and
            np.array_equal(marks == "o-o", marks.T == "o-o")):
        raise ValueError("Tigramite graph contains inconsistent reciprocal link marks")
    return from_binary(np.isin(marks, ["-->", "o-o"]), nodes)


def execute(request, data, nodes, parameters):
    options = dict(pc_alpha=parameters["alpha"], max_conds_dim=parameters["max_cond_vars"],
                   max_combinations=None, contemp_collider_rule="none", conflict_resolution=True)

    def fit():
        frame = DataFrame(data.copy(), var_names=nodes)
        test = FisherZ(significance="analytic", seed=request["seed"])
        return PCMCI(dataframe=frame, cond_ind_test=test).run_pcalg_non_timeseries_data(**options)["graph"]

    graph, measurement = timed(fit)
    save_native_matrix(request, graph, nodes, measurement,
                       "Tigramite [i,j,0]: --> from i to j, o-o undirected, x-x orientation conflict")
    details = {"estimator": "PCMCI.run_pcalg_non_timeseries_data",
               "ci_implementation": "Tigramite ParCorr with benchmark Fisher-Z significance",
               "resolved_options": options}
    result = {**measurement, "details": details}
    try:
        result["graph"] = _cpdag(graph, nodes)
    except ValueError as error:
        result.update(status="invalid_graph", stage="graph_validation", error=str(error))
    return result
