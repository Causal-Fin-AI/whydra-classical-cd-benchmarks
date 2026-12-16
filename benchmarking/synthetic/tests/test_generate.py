import json
import sys
from pathlib import Path

import networkx as nx
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from generate import generate_case, make_arrays, mixed_graph, validate_case

scmgen = pytest.importorskip('whydra.scmgen')


def spec(n=10, hidden=0):
    return dict(id='fixture', suite='scaling', family='mixed', variables=n, seed=2, rows=100,
                hidden_fraction=hidden, average_parents=2, max_parents=4, max_neighbors=12,
                calibration_rows=100)


@pytest.mark.parametrize('n', [10, 20, 50, 100, 200, 500])
def test_mixed_patterns_and_caps(n):
    adjacency, info = mixed_graph(n, np.random.default_rng(n))
    assert nx.is_directed_acyclic_graph(nx.from_numpy_array(adjacency, create_using=nx.DiGraph))
    assert adjacency.sum(axis=0).max() <= 4
    assert (adjacency.sum(axis=0) + adjacency.sum(axis=1)).max() <= 12
    assert all(adjacency[u, v] for u, v in info['planted_edges'])
    assert not adjacency[3, 4]


@pytest.mark.skipif(not (Path(sys.prefix).parent / 'tetrad/bin/python').is_file(),
                    reason='PAG truth creation requires the optional Tetrad environment; the worker image reads frozen truth')
def test_replay_and_column_alignment(tmp_path):
    row = generate_case(tmp_path, spec(), 30)
    case = tmp_path / row['path']
    assert row['truth_status'] == {'cpdag': 'ok', 'pag': 'ok'}
    assert validate_case(case, replay=True)
    first = json.loads((case / 'recipe.json').read_text())
    data = np.load(case / 'data.npy')
    data[:, 0] = 0
    np.save(case / 'data.npy', data)
    with pytest.raises(ValueError, match='hash'):
        validate_case(case)
    assert first['seeds']['graph'] != first['seeds']['sample']


def test_latents_remain_in_complete_dag():
    a, data, names, hidden, observed, order, *_ = make_arrays(spec(20, .1))
    assert len(a) == len(names) == 22
    assert len(hidden) == 2
    assert data.shape == (100, 20)
    assert not set(hidden) & set(observed)
    assert all(a[i].sum() == 2 for i in range(2))
    assert [names[i] for i in order] == observed


def test_generator_seeds_are_repeatable_and_independent():
    a = make_arrays(spec())
    b = make_arrays(spec())
    assert json.loads(a[-1])['scmgen_version'] == scmgen.__version__
    assert np.array_equal(a[0], b[0])
    assert np.array_equal(a[1], b[1])
    changed = spec(); changed['seed'] += 1
    c = make_arrays(changed)
    assert not np.array_equal(a[1], c[1])


def test_small_graph_seeds_change_topology():
    hashes = {mixed_graph(10, np.random.default_rng(seed))[0].tobytes() for seed in range(5)}
    assert len(hashes) == 5
