"""Endpoint conversions with explicit matrix conventions; never invent directions."""

import time


def timed(call):
    started = time.time()
    clock = time.perf_counter()
    value = call()
    seconds = time.perf_counter() - clock
    return value, {"fit_seconds": seconds, "fit_started_at_unix": started,
                   "fit_ended_at_unix": time.time()}


def save_native_matrix(request, matrix, nodes, measurement, convention):
    """Keep the library's matrix before label/endpoint conversion or graph checks."""
    if not request.get("capture_native_graph"):
        return
    import numpy as np
    from common import atomic_json
    np.savez_compressed("native-graph.npz", matrix=np.asarray(matrix), nodes=np.asarray(nodes, dtype=str))
    atomic_json("native-fit.json", dict(measurement, convention=convention, file="native-graph.npz"))


def save_native_edges(request, nodes, edges, measurement, convention):
    if request.get("capture_native_graph"):
        from common import atomic_json
        atomic_json("native-graph.json", dict(nodes=list(nodes), edges=list(edges)))
        atomic_json("native-fit.json", dict(measurement, convention=convention, file="native-graph.json"))


def from_endpoints(matrix, nodes, kind, marks, endpoint_at="row"):
    import numpy as np

    matrix = np.asarray(matrix)
    if matrix.shape != (len(nodes), len(nodes)) or np.diag(matrix).any():
        raise ValueError("Graph dimensions or diagonal are invalid")
    edges = []
    for i, source in enumerate(nodes):
        for j in range(i + 1, len(nodes)):
            a, b = matrix[i, j], matrix[j, i]
            if not a and not b:
                continue
            if a not in marks or b not in marks:
                raise ValueError(f"Unknown or one-sided endpoint marks: {a}, {b}")
            if endpoint_at == "column":
                a, b = b, a
            elif endpoint_at != "row":
                raise ValueError("endpoint_at must be row or column")
            edges.append({"source": source, "target": nodes[j],
                          "source_endpoint": marks[a], "target_endpoint": marks[b]})
    return {"nodes": list(nodes), "edges": edges, "kind": kind}


def from_binary(matrix, nodes):
    """A[i,j]=1 means i->j; symmetric entries mean an undirected CPDAG edge."""
    import numpy as np

    matrix = np.asarray(matrix)
    if not np.isin(matrix, [0, 1]).all():
        raise ValueError("Expected a binary CPDAG adjacency")
    endpoints = np.where(np.logical_or(matrix, matrix.T), -1, 0)
    endpoints[(matrix == 0) & (matrix.T == 1)] = 1
    return from_endpoints(endpoints, nodes, "cpdag", {-1: "tail", 1: "arrow"})


def from_pdag(graph, nodes):
    import numpy as np

    if set(graph.nodes()) != set(nodes):
        raise ValueError("PDAG labels differ from the input labels")
    index = {node: i for i, node in enumerate(nodes)}
    matrix = np.zeros((len(nodes), len(nodes)), dtype=int)
    for source, target in graph.edges():
        matrix[index[source], index[target]] = 1
    return from_binary(matrix, nodes)


def from_pywhy(graph, nodes, kind):
    import numpy as np

    if set(graph.nodes) != set(nodes):
        raise ValueError("PyWhy graph labels differ from the input labels")
    index = {node: i for i, node in enumerate(nodes)}
    matrix = np.zeros((len(nodes), len(nodes)), dtype=int)
    # A directed/circle edge u->v supplies the mark at v. The other end defaults
    # to a tail unless a reverse circle edge explicitly marks it as uncertain.
    for edge_type in ("undirected", "directed", "bidirected", "circle"):
        for u, v in getattr(graph, f"{edge_type}_edges", []):
            i, j = index[u], index[v]
            matrix[i, j] = matrix[i, j] or -1
            matrix[j, i] = matrix[j, i] or -1
            if edge_type in {"directed", "bidirected"}:
                matrix[j, i] = 1
            if edge_type == "bidirected":
                matrix[i, j] = 1
            if edge_type == "circle":
                if matrix[j, i] == 1:
                    raise ValueError("Conflicting arrow and circle at the same endpoint")
                matrix[j, i] = 2
    return from_endpoints(matrix, nodes, kind, {-1: "tail", 1: "arrow", 2: "circle"})
