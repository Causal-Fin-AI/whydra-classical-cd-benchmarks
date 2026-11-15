"""Create PAG truth from the complete generating DAG using the pinned Tetrad JAR."""

import argparse
import hashlib
import importlib.metadata
import json
from pathlib import Path
import time

import networkx as nx
import numpy as np

from graphs import canonical_graph, graph_hash


def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def convert_graph(adjacency, names, hidden=(), heap_mb=3072):
    import jpype
    import jpype.imports
    import pytetrad

    a = np.asarray(adjacency)
    if (len(set(names)) != len(names) or a.shape != (len(names), len(names))
            or not np.isin(a, (0, 1)).all() or np.diag(a).any()
            or not nx.is_directed_acyclic_graph(nx.from_numpy_array(a, create_using=nx.DiGraph))):
        raise ValueError('invalid complete generating DAG')
    if not set(hidden) <= set(names):
        raise ValueError('unknown hidden variables')
    jars = list((Path(pytetrad.__file__).parent / 'resources').glob('*.jar'))
    if len(jars) != 1:
        raise ValueError('expected exactly one pinned Tetrad JAR')
    jar = jars[0]
    pins = json.loads((Path(__file__).parent / 'env/sources.json').read_text())['packages']
    pin = next(p for p in pins if p['name'] == 'py-tetrad')
    jar_sha = file_hash(jar)
    if jar_sha != pin['jar_sha256']:
        raise ValueError('Tetrad JAR does not match the pinned checksum')
    if not jpype.isJVMStarted():
        jpype.startJVM(jpype.getDefaultJVMPath(), f'-Xmx{int(heap_mb)}m', '-XX:ActiveProcessorCount=1',
                       classpath=[str(jar)], convertStrings=True)
    from edu.cmu.tetrad.graph import Dag, GraphNode, GraphTransforms, NodeType
    from edu.cmu.tetrad.search.utils import MagToPag
    from java.lang import System
    if str(System.getProperty('java.specification.version')) != '21':
        raise ValueError('PAG truth requires the pinned Java major version 21')
    nodes, dag = [GraphNode(n) for n in names], Dag()
    for node, name in zip(nodes, names):
        if name in hidden:
            node.setNodeType(NodeType.LATENT)
        dag.addNode(node)
    for i, j in zip(*np.nonzero(a)):
        dag.addDirectedEdge(nodes[int(i)], nodes[int(j)])
    started = time.monotonic()
    mag = GraphTransforms.dagToMag(dag)
    converter = MagToPag(mag)
    converter.setCompleteRuleSetUsed(True)
    converter.setRecursiveDepth(-1)
    converter.setMaxDiscriminatingPathLength(-1)
    pag = converter.convert(True, False)
    edges = [dict(source=str(e.getNode1().getName()), target=str(e.getNode2().getName()),
                  source_endpoint=str(e.getEndpoint1()).lower(), target_endpoint=str(e.getEndpoint2()).lower())
             for e in pag.getEdges()]
    graph = canonical_graph(dict(kind='pag', nodes=[str(n.getName()) for n in pag.getNodes()], edges=edges))
    metadata = dict(method='Tetrad DAG-to-MAG then complete MagToPag', py_tetrad_commit=pin['revision'],
                    jar_sha256=jar_sha, java=str(System.getProperty('java.runtime.version')),
                    jpype=importlib.metadata.version('JPype1'), recursive_depth=-1, max_discriminating_path_length=-1, complete_rules=True,
                    check_mag=True, exclude_selection_bias=False, conversion_seconds=time.monotonic() - started)
    if not hidden:
        reference = GraphTransforms.dagToCpdag(dag)
        cpdag = canonical_graph(dict(kind='cpdag', nodes=names, edges=[
            dict(source=str(e.getNode1().getName()), target=str(e.getNode2().getName()),
                 source_endpoint=str(e.getEndpoint1()).lower(), target_endpoint=str(e.getEndpoint2()).lower())
            for e in reference.getEdges()]))
        metadata['independent_cpdag_hash'] = graph_hash(cpdag)
    return graph, metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--case', type=Path, required=True)
    parser.add_argument('--heap-mb', type=int, default=3072)
    args = parser.parse_args()
    if not 64 <= args.heap_mb <= 65536:
        parser.error('--heap-mb must be between 64 and 65536')
    recipe = json.loads((args.case / 'recipe.json').read_text())
    graph, provenance = convert_graph(np.load(args.case / 'adjacency.npy', allow_pickle=False),
                                      recipe['complete_nodes'], recipe['hidden_nodes'], args.heap_mb)
    cpdag_file = args.case / 'truth_cpdag.json'
    if not recipe['hidden_nodes'] and cpdag_file.is_file():
        if graph_hash(json.loads(cpdag_file.read_text())) != provenance['independent_cpdag_hash']:
            raise ValueError('Independent causal-learn and Tetrad CPDAG truths disagree')
        provenance['cpdag_crosscheck'] = 'matched'
    else:
        provenance['cpdag_crosscheck'] = 'not_applicable' if recipe['hidden_nodes'] else 'unavailable'
    for name, value in (('truth_pag.json', graph), ('truth_pag_provenance.json', provenance)):

        target = args.case / name
        temporary = target.with_suffix('.json.tmp')
        temporary.write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + '\n')
        temporary.replace(target)


if __name__ == '__main__':
    main()
