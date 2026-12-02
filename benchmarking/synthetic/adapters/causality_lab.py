"""Intel Labs PC, RAI and FCI on continuous data using the native Fisher-Z test."""

from .conversion import from_endpoints, save_native_edges, save_native_matrix, timed


def _pdag_matrix(graph, size):
    """Expand the implicit source tails of directed PDAG edges to endpoint marks."""
    import numpy as np

    matrix = np.zeros((size, size), dtype=int)
    for child in graph.nodes_set:
        for neighbor in graph.undirected_neighbors(child):
            if child not in graph.undirected_neighbors(neighbor):
                raise ValueError("Asymmetric causality-lab undirected edge")
            matrix[neighbor, child] = 3
        for parent in graph.parents(child):
            if matrix[parent, child]:
                raise ValueError("Conflicting causality-lab PDAG edge marks")
            matrix[parent, child] = 2
    matrix[(matrix == 0) & (matrix.T == 2)] = 3
    return matrix


def _convert_graph(graph, nodes, kind, request, measurement):
    if graph.nodes_set != set(range(len(nodes))):
        raise ValueError("Returned graph indices differ from the input columns")
    if kind == "pag":
        matrix = graph.get_adj_mat()
        save_native_matrix(request, matrix, nodes, measurement,
                           "causality-lab column endpoints: 1 circle, 2 arrow, 3 tail")
    else:
        if request.get("capture_native_graph"):
            edges = [(nodes[source], nodes[target], relation) for target in range(len(nodes))
                     for relation, sources in (("parent", graph.parents(target)),
                                               ("undirected_neighbor", graph.undirected_neighbors(target)))
                     for source in sorted(sources)]
            save_native_edges(request, nodes, edges, measurement, "causality-lab PDAG parent and undirected-neighbor lists")
        matrix = _pdag_matrix(graph, len(nodes))
    return from_endpoints(matrix, nodes, kind, {1: "circle", 2: "arrow", 3: "tail"}, endpoint_at="column")


def execute(request, data, nodes, parameters):
    from causal_discovery_algs import LearnStructFCI, LearnStructPC, LearnStructRAI
    from causal_discovery_utils.cond_indep_tests import CondIndepParCorr

    algorithm = request["algorithm"]
    learner = {"PC": LearnStructPC, "RAI": LearnStructRAI, "FCI": LearnStructFCI}[algorithm]
    options = {"is_selection_bias": parameters.get("selection_bias", True)} if algorithm == "FCI" else {}
    indices = set(range(len(nodes)))

    def fit():
        ci = CondIndepParCorr(threshold=parameters["alpha"], dataset=data)
        model = learner(nodes_set=indices, ci_test=ci, **options)
        model.learn_structure()
        return model.graph

    graph, measurement = timed(fit)
    details = {"resolved_options": {"ci_test": "CondIndepParCorr", "threshold": parameters["alpha"], **options}}
    kind = "pag" if algorithm == "FCI" else "cpdag"
    try:
        encoded = _convert_graph(graph, nodes, kind, request, measurement)
    except ValueError as error:
        return {**measurement, "details": details, "status": "invalid_graph",
                "stage": "graph_validation", "error": str(error)}
    return {**measurement, "details": details, "graph": encoded}
