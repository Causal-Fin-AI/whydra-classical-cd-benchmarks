import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from graphs import canonical_graph, dag_truth, graph_hash, score_graph


def graph(edges, kind='pag', nodes=('A', 'B', 'C')):
    return dict(kind=kind, nodes=list(nodes), edges=[dict(source=u, target=v, source_endpoint=a, target_endpoint=b)
                                                  for u, v, a, b in edges])


def test_hash_ignores_node_order_and_edge_order():
    a = graph([('B', 'A', 'arrow', 'tail'), ('B', 'C', 'circle', 'arrow')])
    b = graph([('B', 'C', 'circle', 'arrow'), ('A', 'B', 'tail', 'arrow')], nodes=('C', 'A', 'B'))
    assert graph_hash(a) == graph_hash(b)


def test_circles_do_not_become_tails():
    truth = graph([('A', 'B', 'circle', 'arrow')])
    wrong = graph([('A', 'B', 'tail', 'arrow')])
    result = score_graph(truth, wrong)
    assert result['endpoint_shd'] == 1
    assert result['tail']['fp'] == 1
    assert result['circle']['fn'] == 1
    assert result['skeleton']['f1'] == 1
    assert not result['exact_match']


def test_missing_edges_count_against_orientation_recall():
    truth = graph([('A', 'B', 'tail', 'arrow'), ('B', 'C', 'tail', 'arrow')])
    result = score_graph(truth, graph([('A', 'B', 'tail', 'arrow')]))
    assert result['arrow']['recall'] == .5
    assert result['endpoint_shd'] == 2
    assert result['adjacency_shd'] == 1
    assert result['skeleton']['precision'] == 1


def test_empty_predictions_are_not_perfect_accuracy():
    result = score_graph(graph([('A', 'B', 'circle', 'arrow')]), graph([]))
    assert result['skeleton']['precision'] is None
    assert result['skeleton']['recall'] == 0
    assert result['skeleton']['f1'] == 0


@pytest.mark.parametrize('edges', [
    [('A', 'A', 'tail', 'arrow')], [('A', 'Z', 'tail', 'arrow')],
    [('A', 'B', 'tail', 'arrow'), ('B', 'A', 'arrow', 'tail')],
    [('A', 'B', 'tail', 'arrow'), ('B', 'C', 'tail', 'arrow'), ('C', 'A', 'tail', 'arrow')],
])
def test_invalid_graph_rejected(edges):
    with pytest.raises(ValueError):
        canonical_graph(graph(edges))


def test_cpdag_chain_and_collider():
    pytest.importorskip('causallearn')
    chain = np.array([[0, 1, 0], [0, 0, 1], [0, 0, 0]])
    result = dag_truth(chain, ['A', 'B', 'C'])
    assert all(e['source_endpoint'] == e['target_endpoint'] == 'tail' for e in result['edges'])
    collider = np.array([[0, 0, 1], [0, 0, 1], [0, 0, 0]])
    result = dag_truth(collider, ['A', 'B', 'C'])
    assert all(e['source_endpoint'] == 'tail' and e['target_endpoint'] == 'arrow' for e in result['edges'])




def pag(adjacency, names, hidden=()):
    import json
    import os
    import subprocess
    import tempfile
    interpreter = Path(os.environ.get('PAG_PYTHON', Path(sys.prefix).parent / 'tetrad/bin/python'))
    if not interpreter.is_file():
        pytest.skip('Pinned Tetrad environment is needed for PAG reference checks')
    with tempfile.TemporaryDirectory() as directory:
        case = Path(directory)
        np.save(case / 'adjacency.npy', adjacency, allow_pickle=False)
        (case / 'recipe.json').write_text(json.dumps(dict(complete_nodes=names, hidden_nodes=list(hidden))))
        subprocess.run([str(interpreter), str(Path(__file__).resolve().parents[1] / 'pag_truth.py'),
                        '--case', str(case), '--heap-mb', '512'], check=True, capture_output=True, timeout=30)
        return json.loads((case / 'truth_pag.json').read_text())


def test_pag_chain_collider_and_hidden_common_cause():
    chain = np.array([[0, 1, 0], [0, 0, 1], [0, 0, 0]])
    truth = pag(chain, ['A', 'B', 'C'])
    assert all(e['source_endpoint'] == e['target_endpoint'] == 'circle' for e in truth['edges'])
    collider = np.array([[0, 0, 1], [0, 0, 1], [0, 0, 0]])
    truth = pag(collider, ['A', 'B', 'C'])
    assert all(e['source_endpoint'] == 'circle' and e['target_endpoint'] == 'arrow' for e in truth['edges'])
    hidden_cause = np.array([[0, 1, 1], [0, 0, 0], [0, 0, 0]])
    truth = pag(hidden_cause, ['H', 'A', 'B'], ['H'])
    assert truth == canonical_graph(graph([('A', 'B', 'circle', 'circle')], nodes=('A', 'B')))


@pytest.mark.parametrize('hidden', [[], ['H']])
def test_pag_truth_is_invariant_to_full_dag_node_permutation(hidden):
    names = ['H', 'A', 'B', 'C', 'D']
    a = np.zeros((5, 5), int)
    for u, v in ((0, 1), (0, 2), (1, 3), (2, 3), (3, 4)):
        a[u, v] = 1
    expected = pag(a, names, hidden)
    for seed in range(4):
        order = np.random.default_rng(seed).permutation(5)
        actual = pag(a[np.ix_(order, order)], [names[i] for i in order], hidden)
        assert graph_hash(actual) == graph_hash(expected)
        assert set(actual['nodes']) == set(names) - set(hidden)


def test_pag_double_triangle_rule_has_compelled_arrowhead():
    # R3: 0->3<-2 and 0--1--2, with 0 and2 nonadjacent, compel1 *->3.
    # causal-learn0.1.4.8 dag2pag omits this on the independently audited fixture.
    a = np.zeros((4, 4), int)
    for u, v in ((0, 1), (0, 3), (1, 2), (1, 3), (2, 3)):
        a[u, v] = 1
    truth = pag(a, [f'X{i}' for i in range(4)])
    edge = next(e for e in truth['edges'] if (e['source'], e['target']) == ('X1', 'X3'))
    assert (edge['source_endpoint'], edge['target_endpoint']) == ('circle', 'arrow')


def test_pag_uncovered_paths_have_compelled_tails():
    # R9: 1-0-5-6 and2-0-5-6 are uncovered potentially directed paths.
    # The causal-learn orientation pipeline left these tails unresolved.
    a = np.zeros((7, 7), int)
    for u, v in ((0, 1), (0, 2), (0, 5), (1, 2), (1, 4), (1, 6), (2, 6), (5, 6)):
        a[u, v] = 1
    truth = pag(a, [f'X{i}' for i in range(7)])
    for source in ('X1', 'X2', 'X5'):
        edge = next(e for e in truth['edges'] if (e['source'], e['target']) == (source, 'X6'))
        assert (edge['source_endpoint'], edge['target_endpoint']) == ('tail', 'arrow')
