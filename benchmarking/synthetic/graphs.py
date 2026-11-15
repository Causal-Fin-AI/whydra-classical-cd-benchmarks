"""One graph format and scorer; no library-specific SHD or lost circle marks."""

import hashlib
import json
from collections import Counter

import networkx as nx
import numpy as np

MARKS = {'tail', 'arrow', 'circle'}


def canonical_graph(graph):
    """Validate endpoints and sort by node names, independently of input columns."""
    nodes = graph['nodes']
    if not isinstance(nodes, list) or not all(isinstance(n, str) and n for n in nodes):
        raise ValueError('nodes must be nonempty strings')
    if len(set(nodes)) != len(nodes):
        raise ValueError('duplicate node names')
    kind = graph.get('kind', 'pag')
    if kind not in {'dag', 'cpdag', 'pag'}:
        raise ValueError('unknown graph kind')
    edges, seen = [], set()
    directed = nx.DiGraph()
    directed.add_nodes_from(nodes)
    for edge in graph['edges']:
        u, v = edge['source'], edge['target']
        a, b = edge['source_endpoint'], edge['target_endpoint']
        if u == v or u not in directed or v not in directed:
            raise ValueError('self edge or unknown node')
        if a not in MARKS or b not in MARKS:
            raise ValueError('unknown endpoint mark')
        if u > v:
            u, v, a, b = v, u, b, a
        if (u, v) in seen:
            raise ValueError('duplicate edge')
        seen.add((u, v))
        if kind == 'dag' and {a, b} != {'tail', 'arrow'}:
            raise ValueError('DAG edges must have one tail and one arrowhead')
        if kind == 'cpdag' and ('circle' in (a, b) or (a == b == 'arrow')):
            raise ValueError('CPDAG cannot have circles or bidirected edges')
        if (a, b) == ('tail', 'arrow'):
            directed.add_edge(u, v)
        elif (a, b) == ('arrow', 'tail'):
            directed.add_edge(v, u)
        edges.append(dict(source=u, target=v, source_endpoint=a, target_endpoint=b))
    if not nx.is_directed_acyclic_graph(directed):
        raise ValueError('directed cycle')
    return dict(kind=kind, nodes=sorted(nodes), edges=sorted(edges, key=lambda e: (e['source'], e['target'])))


def graph_hash(graph):
    payload = json.dumps(canonical_graph(graph), sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode()).hexdigest()


def from_causallearn(graph, kind):
    marks = {-1: 'tail', 1: 'arrow', 2: 'circle'}
    edges = []
    for edge in graph.get_graph_edges():
        edges.append(dict(source=edge.get_node1().get_name(), target=edge.get_node2().get_name(),
                          source_endpoint=marks[edge.get_endpoint1().value],
                          target_endpoint=marks[edge.get_endpoint2().value]))
    return canonical_graph(dict(kind=kind, nodes=[n.get_name() for n in graph.get_nodes()], edges=edges))


def _prf(truth, predicted):
    tp, fp, fn = len(truth & predicted), len(predicted - truth), len(truth - predicted)
    return dict(tp=tp, fp=fp, fn=fn,
                precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / (tp + fn) if tp + fn else None,
                f1=2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None)


def score_graph(truth, estimate):
    """Score missing edges too. endpoint_shd counts mismatched endpoint positions.

    A missing/extra edge costs two; changing one endpoint costs one. This is an
    explicit endpoint distance, not claimed equivalent to another package's SHD.
    Undefined precision/recall (empty denominator) is null, never a perfect score.
    """
    truth, estimate = canonical_graph(truth), canonical_graph(estimate)
    if truth['nodes'] != estimate['nodes']:
        raise ValueError('truth and estimate have different node sets')
    if truth['kind'] != estimate['kind']:
        raise ValueError('score against the matching CPDAG/PAG target')

    def endpoints(g):
        return {(e['source'], e['target']): (e['source_endpoint'], e['target_endpoint']) for e in g['edges']}

    t, p = endpoints(truth), endpoints(estimate)
    pairs = t.keys() | p.keys()
    out = {'schema_version': 1, 'target_kind': truth['kind'], 'skeleton': _prf(set(t), set(p)),
           'adjacency_shd': len(t.keys() ^ p.keys()),
           'endpoint_shd': sum(sum(a != b for a, b in zip(t.get(k, (None, None)), p.get(k, (None, None)))) for k in pairs),
           'pair_disagreements': sum(t.get(k) != p.get(k) for k in pairs),
           'estimated_edges': len(p), 'true_edges': len(t),
           'exact_match': t == p, 'graph_hash': graph_hash(estimate)}
    for mark in sorted(MARKS):
        a = {(u, v, i) for (u, v), ends in t.items() for i, value in enumerate(ends) if value == mark}
        b = {(u, v, i) for (u, v), ends in p.items() for i, value in enumerate(ends) if value == mark}
        out[mark] = _prf(a, b)
    out['unresolved_endpoints'] = sum(Counter(ends)['circle'] for ends in p.values())
    out['undirected_edges'] = sum(ends == ('tail', 'tail') for ends in p.values())
    return out


def dag_truth(adjacency, names, hidden=(), kind='cpdag'):
    """CPDAG truth from the complete observed DAG. PAG truth uses pag_truth.py.

    PAG conversion is intentionally separate: causal-learn's DAG2PAG/R9
    implementations failed the independent Tetrad orientation audit.
    """
    from causallearn.graph.Dag import Dag
    from causallearn.graph.GraphNode import GraphNode
    from causallearn.utils.DAG2CPDAG import dag2cpdag

    if kind != 'cpdag' or hidden:
        raise ValueError('CPDAG requires all nodes observed; use pag_truth.py for PAG truth')
    a = np.asarray(adjacency)
    if (len(set(names)) != len(names) or a.shape != (len(names), len(names))
            or not np.isin(a, [0, 1]).all() or np.diag(a).any()):
        raise ValueError('invalid adjacency')
    if not nx.is_directed_acyclic_graph(nx.from_numpy_array(a, create_using=nx.DiGraph)):
        raise ValueError('generating graph has a cycle')
    nodes = [GraphNode(n) for n in names]
    dag = Dag(nodes)
    for i, j in zip(*np.nonzero(a)):
        dag.add_directed_edge(nodes[i], nodes[j])
    return from_causallearn(dag2cpdag(dag), kind)
