"""Certify PAGs with the pinned Tetrad runtime before bounded GAC scoring."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid


MODEL = "latent_confounding_no_selection"
HERE = Path(__file__).resolve().parent


def _entry(status, reason=None, seconds=0.0):
    return {"status": status, "value": True if status == "ok" else None,
            "reason": reason, "seconds": seconds}


def _pin():
    sources = json.loads((HERE / "env/sources.json").read_text())
    return next(package for package in sources["packages"] if package["name"] == "py-tetrad")


def graph_digest(graph):
    edges = []
    for edge in graph["edges"]:
        u, v = edge["source"], edge["target"]
        a, b = edge["source_endpoint"], edge["target_endpoint"]
        if u > v:
            u, v, a, b = v, u, b, a
        edges.append((u, v, a, b))
    canonical = {"kind": graph["kind"].upper(), "nodes": sorted(graph["nodes"]), "edges": sorted(edges)}
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _digests(payload):
    return {name: graph_digest(payload[name]) for name in ("truth_dag", "oracle", "prediction")}


def certify_pag(payload, python=None, timeout_seconds=60, *, image=None):
    """Produce a hash-bound certificate by invoking a separate pinned Java environment.

    Supply either an interpreter with JPype, py-tetrad and Java 21, or an existing
    benchmark Docker image. Both graph checks use the no-selection model.
"""
    started = time.monotonic()
    provenance = {"schema_version": 1, "model": MODEL, "graphs": _digests(payload),
                  "checker_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    if (python is None) == (image is None):
        raise ValueError("Supply exactly one PAG interpreter or Docker image")
    with tempfile.TemporaryDirectory(prefix="whydra-pag-audit-") as temporary:
        request, response = Path(temporary) / "request.json", Path(temporary) / "certificate.json"
        request.write_text(json.dumps(payload, allow_nan=False))
        container = None
        cleanup_error = None
        try:
            if image is None:
                command = [str(python), "-B", str(Path(__file__).resolve()), "--request", str(request),
                           "--output", str(response), "--timeout", str(timeout_seconds)]
            else:
                image_id = subprocess.check_output(
                    ["docker", "image", "inspect", "--format", "{{.Id}}", image],
                    text=True, stderr=subprocess.PIPE, timeout=15).strip()
                if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
                    raise ValueError("Docker did not return an immutable worker image ID")
                provenance["docker_image_id"] = image_id
                container = "whydra-pag-audit-" + uuid.uuid4().hex
                command = [
                    "docker", "run", "--name", container, "--rm", "--pull", "never", "--network", "none",
                    "--read-only", "--cpus", "1", "--memory", "2g", "--memory-swap", "2g", "--pids-limit", "256",
                    "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--user", f"{os.getuid()}:{os.getgid()}",
                    "--tmpfs", "/tmp:rw,nosuid,nodev,size=64m", "--env", "HOME=/tmp",
                    "--mount", f"type=bind,src={HERE},dst=/code,readonly",
                    "--mount", f"type=bind,src={temporary},dst=/work",
                    "--entrypoint", "/opt/venvs/tetrad/bin/python", image_id,
                    "-B", "/code/pag_certificate.py", "--request", "/work/request.json",
                    "--output", "/work/certificate.json", "--timeout", str(timeout_seconds),
                ]
            process = subprocess.run(
                command,
                capture_output=True, text=True, timeout=timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            failure = _entry("timeout", f"Independent PAG audit exceeded {timeout_seconds:g} seconds",
                             time.monotonic() - started)
        except OSError as error:
            failure = _entry("missing_dependency", str(error), time.monotonic() - started)
        except (subprocess.CalledProcessError, ValueError) as error:
            failure = _entry("error", str(error), time.monotonic() - started)
        else:
            if process.returncode or not response.is_file():
                failure = _entry("error", f"PAG audit exited {process.returncode}: {process.stderr[-4000:]}",
                                 time.monotonic() - started)
            else:
                try:
                    certificate = json.loads(response.read_text())
                    if certificate["graphs"] != provenance["graphs"] or certificate["model"] != MODEL:
                        raise ValueError("PAG certificate does not describe these graphs and model")
                    if certificate["checker"]["jar_sha256"] != _pin()["jar_sha256"]:
                        raise ValueError("PAG certificate came from a different Tetrad JAR")
                    for outcome in certificate["validation"].values():
                        if outcome["status"] == "ok" and outcome["value"] is not True:
                            raise ValueError("PAG audit passed without a positive validity result")
                    if set(certificate["validation"]) != {"reference", "prediction"}:
                        raise ValueError("PAG audit must check both prediction and reference")
                except (ValueError, TypeError, KeyError, OSError) as error:
                    failure = _entry("error", f"Invalid PAG certificate: {error}", time.monotonic() - started)
                else:
                    failure = None
        finally:
            if container is not None:
                try:
                    removed = subprocess.run(["docker", "rm", "-f", container],
                                             capture_output=True, text=True, timeout=15)
                    if removed.returncode and "No such container" not in removed.stderr:
                        cleanup_error = f"Unable to remove {container}: {removed.stderr[-2000:]}"
                except (OSError, subprocess.TimeoutExpired) as error:
                    cleanup_error = f"Unable to confirm removal of {container}: {error}"
        if cleanup_error:
            failure = _entry("error", cleanup_error, time.monotonic() - started)
            provenance["cleanup_error"] = cleanup_error
        if failure is None:
            return {**provenance, **certificate, "seconds": time.monotonic() - started}
    return {**provenance, "validation": {name: dict(failure) for name in ("reference", "prediction")},
            "seconds": time.monotonic() - started}


def _as_payload(graph, kind):
    return {"kind": kind, "nodes": [str(node.getName()) for node in graph.getNodes()], "edges": [
        {"source": str(edge.getNode1().getName()), "target": str(edge.getNode2().getName()),
         "source_endpoint": str(edge.getEndpoint1()).lower(), "target_endpoint": str(edge.getEndpoint2()).lower()}
        for edge in graph.getEdges()
    ]}


def _certify(payload, timeout_seconds):
    import jpype
    import pytetrad

    pin = _pin()
    jars = list((Path(pytetrad.__file__).parent / "resources").glob("*.jar"))
    if len(jars) != 1:
        raise ValueError("Expected exactly one pinned Tetrad JAR")
    jar = jars[0]
    digest = hashlib.sha256(jar.read_bytes()).hexdigest()
    if digest != pin["jar_sha256"]:
        raise ValueError("Tetrad JAR differs from the benchmark pin")
    jpype.startJVM(jpype.getDefaultJVMPath(), "-Xmx1024m", "-XX:ActiveProcessorCount=1",
                  classpath=[str(jar)], convertStrings=True)
    J = jpype.JClass
    system = J("java.lang.System")
    if str(system.getProperty("java.specification.version")) != str(pin["java_major"]):
        raise ValueError("PAG certification requires the pinned Java major version")
    system.setOut(J("java.io.PrintStream")(J("java.io.OutputStream").nullOutputStream()))
    Graph, Node, Edge, Endpoint, Transforms, NodeType = [J("edu.cmu.tetrad.graph." + name) for name in (
        "EdgeListGraph", "GraphNode", "Edge", "Endpoint", "GraphTransforms", "NodeType")]

    def java_graph(data, hidden=()):
        graph = Graph()
        nodes = {name: Node(name) for name in data["nodes"]}
        for name, node in nodes.items():
            if name in hidden:
                node.setNodeType(NodeType.LATENT)
            graph.addNode(node)
        for edge in data["edges"]:
            graph.addEdge(Edge(nodes[edge["source"]], nodes[edge["target"]],
                               Endpoint.valueOf(edge["source_endpoint"].upper()),
                               Endpoint.valueOf(edge["target_endpoint"].upper())))
        return graph

    def completed(mag):
        converter = J("edu.cmu.tetrad.search.utils.MagToPag")(mag)
        converter.setCompleteRuleSetUsed(True)
        converter.setRecursiveDepth(-1)
        converter.setMaxDiscriminatingPathLength(-1)
        return _as_payload(converter.convert(True, True), "pag")

    certificate = {"schema_version": 1, "model": MODEL, "graphs": _digests(payload),
                   "checker": {"name": "Tetrad DAG-to-MAG/PAG and PAG legality/round trip",
                               "py_tetrad_commit": pin["revision"], "jar_sha256": digest,
                               "java": str(system.getProperty("java.runtime.version")),
                               "complete_rules": True, "exclude_selection_bias": True}, "validation": {}}
    started = time.monotonic()
    hidden = set(payload["truth_dag"]["nodes"]) - set(payload["oracle"]["nodes"])
    dag = java_graph(payload["truth_dag"], hidden)
    if not dag.paths().isLegalDag():
        raise ValueError("Generating graph is not a DAG")
    oracle = completed(Transforms.dagToMag(dag))
    matched = graph_digest(oracle) == graph_digest(payload["oracle"])
    certificate["validation"]["reference"] = _entry(
        "ok" if matched else "invalid_graph",
        None if matched else "Reference differs from full DAG-to-MAG-to-PAG conversion without selection",
        time.monotonic() - started,
    )

    started = time.monotonic()
    prediction = java_graph(payload["prediction"])
    legal = J("edu.cmu.tetrad.search.utils.PagLegalityCheck").isLegalPag(
        prediction, J("java.util.HashSet")(), max(1, math.ceil(timeout_seconds)))
    if not legal.isLegalPag():
        certificate["validation"]["prediction"] = _entry("invalid_graph", str(legal.getReason()),
                                                          time.monotonic() - started)
        return certificate
    mag = Transforms.zhangMagFromPag(prediction)
    mag_payload = _as_payload(mag, "mag")
    if any(edge["source_endpoint"] == edge["target_endpoint"] == "tail" for edge in mag_payload["edges"]):
        certificate["validation"]["prediction"] = _entry("invalid_graph", "The implied MAG requires selection edges",
                                                          time.monotonic() - started)
        return certificate
    matched = graph_digest(completed(mag)) == graph_digest(payload["prediction"])
    certificate["validation"]["prediction"] = _entry(
        "ok" if matched else "invalid_graph",
        None if matched else "Prediction differs from its complete no-selection MAG-to-PAG reconstruction",
        time.monotonic() - started,
    )
    return certificate


def _main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timeout", type=float, required=True)
    args = parser.parse_args()
    payload = json.loads(args.request.read_text())
    try:
        result = _certify(payload, args.timeout)
    except Exception as error:
        failure = _entry("missing_dependency" if isinstance(error, ImportError) else "error",
                         f"{type(error).__name__}: {error}")
        result = {"schema_version": 1, "model": MODEL, "graphs": _digests(payload),
                  "checker": {"jar_sha256": _pin()["jar_sha256"]},
                  "validation": {name: dict(failure) for name in ("reference", "prediction")}}
    args.output.write_text(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    _main()
