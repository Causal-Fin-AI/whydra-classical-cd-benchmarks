"""Local orientations on certified PAGs must preserve the exact reference answers."""

from itertools import combinations

import pytest

pytest.importorskip("whydra_metrics")
from whydra_metrics import Edge, ExactComputationLimitError, Graph, ancestry_matrix

from pag_ancestry import _bridged, certified_ancestry_errors, certified_ancestry_matrix


def test_implicit_ancestry_matches_exhaustive_reference():
    # D must be an ancestor of C through A or B, though D has no directed edge.
    graph = Graph("ABCD", [
        Edge("A", "C"), Edge("B", "C"),
        Edge("A", "D", "circle", "circle"), Edge("B", "D", "circle", "circle"),
    ], "PAG")
    matrix = certified_ancestry_matrix(graph, max_orientations=100)
    assert matrix == ancestry_matrix(graph)
    assert matrix["D", "C"] is True
    assert matrix["C", "D"] is False
    assert matrix["D", "A"] is None


def test_errors_use_hidden_vertices_in_generating_dag():
    truth = Graph("AHB", [Edge("A", "H"), Edge("H", "B")], "DAG")
    predicted = Graph("BA", [], "PAG")
    oracle = Graph("AB", [Edge("A", "B", "circle", "circle")], "PAG")
    assert certified_ancestry_errors(truth, predicted, oracle, max_orientations=5) == 1


def test_orientation_budget_applies_to_each_source():
    vertices = "ABCDE"
    graph = Graph(vertices, [Edge(u, v, "circle", "circle") for u, v in combinations(vertices, 2)], "PAG")
    # Four uncertain neighbors form a clique, giving exactly 16 choices per source.
    with pytest.raises(ExactComputationLimitError, match="max_orientations=15"):
        certified_ancestry_matrix(graph, max_orientations=15)
    matrix = certified_ancestry_matrix(graph, max_orientations=16)
    assert len(matrix) == 20 and all(value is None for value in matrix.values())


def test_bridging_detects_a_decrease_then_increase_across_equal_sets():
    # Along A-B-C-D the external marks drop at B and rise at D. Joining the
    # endpoints shields this path, and every remaining chordless path is bridged.
    active, external = set("ABCD"), {"X"}
    circle_edges = {"A": {"B"}, "B": set("AC"), "C": set("BD"), "D": {"C"}}
    circle_at = {"A": {"X"}, "B": set(), "C": set(), "D": {"X"}}
    assert not _bridged(active, external, circle_at, circle_edges)
    circle_edges["D"].add("A")
    circle_edges["A"].add("D")
    assert _bridged(active, external, circle_at, circle_edges)
