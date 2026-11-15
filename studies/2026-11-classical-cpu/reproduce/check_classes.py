"""Tetrad graph class checks from the historical audit, using the study's pinned package."""
import hashlib
import json
from pathlib import Path
import jpype
import pytetrad

jar, = (Path(pytetrad.__file__).parent / 'resources').glob('*.jar')
assert hashlib.sha256(jar.read_bytes()).hexdigest() == "0ed834a888dabdd4735b107c646d3c8c7cc7a6dcd4691aacd30bcc2c6affac8d"
jpype.startJVM(jpype.getDefaultJVMPath(), "-Xmx768m", "-XX:ActiveProcessorCount=2",
               classpath=[str(jar)], convertStrings=True)
J = jpype.JClass
J("java.lang.System").setOut(J("java.io.PrintStream")(J("java.io.OutputStream").nullOutputStream()))
Graph, Node, Edge, Endpoint, Transforms = [J("edu.cmu.tetrad.graph." + n) for n in (
    "EdgeListGraph", "GraphNode", "Edge", "Endpoint", "GraphTransforms")]


def marks(u, v, a, b):
    return (u, v, a, b) if u < v else (v, u, b, a)


def validate(file):
    data = json.loads(file.read_text())
    g = Graph()
    nodes = {n: Node(n) for n in data["nodes"]}
    for node in nodes.values():
        g.addNode(node)
    directed = {n: set() for n in nodes}
    parents = {n: set() for n in nodes}
    undirected = {n: set() for n in nodes}
    adj = {n: set() for n in nodes}
    original = set()
    for e in data["edges"]:
        u, v, a, b = (e[key] for key in ("source", "target", "source_endpoint", "target_endpoint"))
        original.add(marks(u, v, a, b))
        g.addEdge(Edge(nodes[u], nodes[v], Endpoint.valueOf(a.upper()), Endpoint.valueOf(b.upper())))
        adj[u].add(v)
        adj[v].add(u)
        if (a, b) in {("arrow", "tail"), ("tail", "arrow")}:
            if a == "arrow":
                u, v = v, u
            directed[u].add(v)
            parents[v].add(u)
        if a == b == "tail":
            undirected[u].add(v)
            undirected[v].add(u)
    if data["kind"] == "pag":
        legal = bool(g.paths().isLegalPag())
        verbose = J("edu.cmu.tetrad.search.utils.PagLegalityCheck").isLegalPag(
            g, J("java.util.HashSet")(), 600)
        return {"tetrad_legal": legal, "diagnostic_legal": bool(verbose.isLegalPag()),
                "reason": str(verbose.getReason())}
    checked = g.paths().checkLegalCpdag()
    result = {"tetrad_legal": bool(checked.isLegal()), "code": str(checked.violation()), "reason": str(checked.detail())}
    # Dor–Tarsi sink removal. Orient residual undirected edges into the selected sink
    # only when this creates no new unshielded collider.
    remaining = set(nodes)
    extension = {(u, v) for u, children in directed.items() for v in children}
    while remaining:
        for v in sorted(remaining):
            if directed[v] & remaining:
                continue
            neighbors = undirected[v] & remaining
            incoming = neighbors | (parents[v] & remaining)
            if all((incoming - {n}) <= adj[n] for n in neighbors):
                extension.update((n, v) for n in neighbors)
                remaining.remove(v)
                break
        else:
            return {**result, "round_trip": "no_consistent_extension"}
    d = Graph()
    for node in nodes.values():
        d.addNode(node)
    for u, v in extension:
        d.addDirectedEdge(nodes[u], nodes[v])
    assert d.paths().isLegalDag()
    cp = Transforms.dagToCpdag(d)
    restored = {marks(str(e.getNode1()), str(e.getNode2()), str(e.getEndpoint1()).lower(),
                      str(e.getEndpoint2()).lower()) for e in cp.getEdges()}
    return {**result, "round_trip": "exact" if restored == original else "different_completed_graph",
            "differing_edges": len(restored - original)}
