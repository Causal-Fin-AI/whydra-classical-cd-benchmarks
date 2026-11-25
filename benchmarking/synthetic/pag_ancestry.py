"""Exact ancestry for previously certified, completed PAGs without selection.

Wang, Qin & Zhou (2023), Proposition 2 and Appendix D.2, Lemma 8:
https://proceedings.mlr.press/v202/wang23ag/wang23ag.pdf
"""

from itertools import combinations

from whydra_metrics import ExactComputationLimitError, Graph, InvalidGraphError


def _cliques(vertices, graph):
    """Yield every clique, including the empty set, without building a power set."""
    yield frozenset()
    stack = [(frozenset(), set(vertices))]
    while stack:
        clique, remaining = stack[-1]
        if not remaining:
            stack.pop()
            continue
        node = remaining.pop()
        extended = clique | {node}
        yield extended
        stack.append((extended, remaining & graph.neighbors(node)))


def _possible_descendants(source, incoming, forward):
    """Possibly directed reachability in the subgraph with incoming neighbors removed."""
    reached, stack = {source}, [source]
    while stack:
        new = forward[stack.pop()] - reached - incoming
        reached.update(new)
        stack.extend(new)
    return reached


def _bridged(active, external, circle_at, circle_edges):
    """Test Definition 3 on the circle components induced by the active vertices."""
    marks = {v: circle_at[v] & external for v in active}
    if not any(marks.values()):
        return True

    # Along every chordless circle path the external mark sets must increase
    # by inclusion and then decrease. Adjacent incomparable sets violate this.
    # The other violation is a decrease followed by an increase: a connected
    # region of equal sets with two nonadjacent, strictly larger neighbors.
    # A shortest path between those neighbors through the region is chordless.
    # All chords within a circle component are themselves circle edges (Lemma 3).
    remaining = set(active)
    while remaining:
        root = remaining.pop()
        label = marks[root]
        stack = [root]
        larger = set()
        while stack:
            node = stack.pop()
            for neighbor in circle_edges[node] & active:
                other = marks[neighbor]
                if other == label:
                    if neighbor in remaining:
                        remaining.remove(neighbor)
                        stack.append(neighbor)
                elif label < other:
                    larger.add(neighbor)
                elif not other < label:
                    return False
        if any(v not in circle_edges[u] for u, v in combinations(larger, 2)):
            return False
    return True


def certified_ancestry_matrix(graph: Graph, *, max_orientations: int):
    """Classify each ordered pair as always, never, or sometimes ancestral (True/False/None).

    The caller must first certify the complete no-selection PAG. max_orientations
    bounds candidate local orientations per source, including rejected candidates.
    """
    if graph.kind != "PAG":
        raise ValueError("Expected a certified PAG")
    if type(max_orientations) is not int or max_orientations < 1:
        raise ValueError("max_orientations must be a positive integer")
    if any({edge.at_u, edge.at_v} == {"tail", "circle"} for edge in graph.edges):
        raise InvalidGraphError("A complete no-selection PAG cannot contain a tail-circle edge")

    circle_at = {v: {w for w in graph.neighbors(v) if graph.mark(v, w) == "circle"} for v in graph.nodes}
    circle_edges = {v: {w for w in circle_at[v] if v in circle_at[w]} for v in graph.nodes}
    forward = {v: graph.children(v) | circle_at[v] for v in graph.nodes}

    answers = {}
    for source in graph.nodes:
        always, sometimes = None, set()
        # The incoming circle neighbors must form a clique. Proposition 2 gives
        # two further tests for whether a compatible MAG realizes this choice.
        for count, incoming in enumerate(_cliques(circle_at[source], graph), start=1):
            if count > max_orientations:
                raise ExactComputationLimitError(
                    f"Local PAG orientations at {source!r} exceed max_orientations={max_orientations}"
                )
            reached = _possible_descendants(source, incoming, forward)
            if any(graph.children(v) & incoming for v in reached):
                continue
            if not _bridged(reached - {source}, incoming | {source}, circle_at, circle_edges):
                continue
            # With this local choice fixed, a shortest possibly directed path
            # avoiding incoming neighbors starts with an outgoing edge. Its
            # unshielded noncolliders force it forward in every compatible MAG.
            sometimes.update(reached)
            always = reached if always is None else always & reached
        if always is None:
            raise InvalidGraphError(f"No compatible local PAG orientations at {source!r}")
        ambiguous = sometimes - always
        for target in graph.nodes:
            if target != source:
                answers[source, target] = None if target in ambiguous else target in always
    return answers


def certified_ancestry_errors(truth_dag: Graph, estimate: Graph, oracle: Graph, *, max_orientations: int) -> int:
    """Count wrong ancestry claims and ambiguity on pairs resolved by the certified oracle."""
    observed = set(estimate.nodes)
    if truth_dag.kind != "DAG" or observed != set(oracle.nodes) or not observed <= set(truth_dag.nodes):
        raise ValueError("The PAGs must have matching observed nodes from the generating DAG")
    predicted = certified_ancestry_matrix(estimate, max_orientations=max_orientations)
    reference = certified_ancestry_matrix(oracle, max_orientations=max_orientations)
    descendants = {node: truth_dag.descendants(node) for node in estimate.nodes}
    errors = 0
    for (source, target), answer in predicted.items():
        if answer is None:
            errors += reference[source, target] is not None
        else:
            errors += answer != (target in descendants[source])
    return errors
