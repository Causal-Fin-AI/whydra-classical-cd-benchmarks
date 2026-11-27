"""Score archived graphs with the independent Whydra metrics package.

Each expensive calculation has its own process and deadline. Numerical graph
comparisons and class validation are recorded separately, so descriptive scores
survive an inconclusive or failed structural audit.
"""

import argparse
from dataclasses import asdict, is_dataclass
import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


COUNT_SUFFIXES = ("tp", "fp", "fn", "precision", "recall", "f1")
METRIC_NAMES = (
    "skeleton_tp", "skeleton_tn", "skeleton_fp", "skeleton_fn",
    "skeleton_precision", "skeleton_recall", "skeleton_f1", "adjacency_shd",
    *(f"{prefix}_{suffix}" for prefix in ("directed", "arrowhead", "tail") for suffix in COUNT_SUFFIXES),
    "endpoint_shd", "ancestry_errors", "ancestor_aid", "sid", "sid_whydra", "pag_gac_errors",
)


def entry(status, value=None, reason=None, seconds=0.0):
    return {"status": status, "value": value, "reason": reason, "seconds": seconds}


def _hash(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _graph(payload):
    from whydra_metrics import Edge, Graph

    if not isinstance(payload["nodes"], list) or any(
        not isinstance(node, str) or not node for node in payload["nodes"]
    ):
        raise ValueError("Graph vertices must be nonempty strings")
    return Graph(payload["nodes"], [
        Edge(edge["source"], edge["target"], edge["source_endpoint"], edge["target_endpoint"])
        for edge in payload["edges"]
    ], payload["kind"].upper())


def _dag(case_dir, recipe):
    import numpy as np

    nodes = recipe["complete_nodes"]
    if recipe.get("adjacency_convention") != "A[i,j]=1 means i causes j":
        raise ValueError("The full DAG requires the documented row-to-column adjacency convention")
    observed, hidden = set(recipe["nodes"]), set(recipe["hidden_nodes"])
    if observed & hidden or observed | hidden != set(nodes):
        raise ValueError("Observed and hidden vertices must partition the full DAG")
    adjacency = np.load(case_dir / "adjacency.npy", allow_pickle=False)
    if adjacency.shape != (len(nodes), len(nodes)) or not np.isin(adjacency, (0, 1)).all():
        raise ValueError("Invalid full DAG adjacency array")
    return {"kind": "dag", "nodes": nodes, "edges": [
        {"source": nodes[int(i)], "target": nodes[int(j)],
         "source_endpoint": "tail", "target_endpoint": "arrow"}
        for i, j in zip(*np.nonzero(adjacency))
    ]}


def _failure(error, seconds=0.0):
    from whydra_metrics import ExactComputationLimitError, InvalidGraphError

    if isinstance(error, ExactComputationLimitError):
        status = "budget_exceeded"
    elif isinstance(error, InvalidGraphError):
        status = "invalid_graph"
    elif isinstance(error, ImportError):
        status = "missing_dependency"
    elif isinstance(error, (ValueError, TypeError, KeyError)):
        status = "invalid_input"
    else:
        status = "error"
    return entry(status, reason=f"{type(error).__name__}: {error}", seconds=seconds)


def _calculate(operation, payload):
    from whydra_metrics import (
        ancestor_aid, ancestry_errors, pag_gac_errors, sid, sid_whydra,
        validate_cpdag, validate_oracle, validate_pag,
    )

    estimate = _graph(payload["prediction"])
    orientations = payload["max_orientations"]
    if operation == "validate_prediction":
        if estimate.kind == "CPDAG":
            validate_cpdag(estimate)
        elif estimate.kind == "PAG":
            validate_pag(estimate, max_orientations=orientations)
        return True
    oracle = _graph(payload["oracle"])
    truth = _graph(payload["truth_dag"])
    if operation == "validate_reference":
        validate_oracle(truth, oracle, max_orientations=orientations)
        return True
    if operation == "validate_sid_reference":
        validate_oracle(truth, _graph(payload["sid_oracle"]), max_orientations=orientations)
        return True
    if operation == "ancestry_errors":
        if estimate.kind == "PAG" and payload.get("certified_pags"):
            from pag_ancestry import certified_ancestry_errors

            return certified_ancestry_errors(truth, estimate, oracle, max_orientations=orientations)
        return ancestry_errors(truth, estimate, oracle, max_orientations=orientations)
    if operation == "ancestor_aid":
        return ancestor_aid(oracle, estimate)
    if operation == "sid":
        return sid(truth, estimate, max_orientations=orientations)
    if operation == "sid_whydra":
        return sid_whydra(truth, estimate, _graph(payload["sid_oracle"]),
                          max_orientations=orientations, max_path_visits=payload["max_path_visits"],
                          assume_valid_graphs=payload.get("certified_sid_graphs", False))
    if operation == "pag_gac_errors":
        return pag_gac_errors(truth, estimate, oracle, max_orientations=orientations,
                              max_path_visits=payload["max_path_visits"],
                              assume_valid_pags=payload.get("certified_pags", False))
    raise ValueError(f"Unknown metric operation {operation}")


def _bounded(operation, payload, seconds):
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="whydra-quality-") as temporary:
        request, response = Path(temporary) / "request.json", Path(temporary) / "result.json"
        request.write_text(json.dumps({"operation": operation, "payload": payload}, allow_nan=False))
        environment = dict(os.environ)
        environment.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
                           RAYON_NUM_THREADS="1")
        try:
            process = subprocess.run(
                [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(request),
                 "--result", str(response)],
                capture_output=True, text=True, timeout=seconds, env=environment,
            )
        except subprocess.TimeoutExpired:
            return entry("timeout", reason=f"Metric exceeded {seconds:g} seconds",
                         seconds=time.monotonic() - started)
        elapsed = time.monotonic() - started
        if process.returncode or not response.is_file():
            return entry("error", reason=f"Metric process exited {process.returncode}: "
                         f"{process.stderr[-4000:]}", seconds=elapsed)
        try:
            result = json.loads(response.read_text())
        except (ValueError, OSError) as error:
            return entry("error", reason=f"Unreadable metric result: {error}", seconds=elapsed)
        result["seconds"] = elapsed
        return result


def _counts(metrics, prefix, counts):
    for suffix in COUNT_SUFFIXES:
        value = getattr(counts, suffix)
        metrics[f"{prefix}_{suffix}"] = entry(
            "ok" if value is not None else "undefined", value,
            None if value is not None else "Zero denominator",
        )


def score_case(case_dir, graph, *, max_orientations=100_000, max_path_visits=100_000,
               metric_timeout_seconds=60, structural_only=False, pag_python=None, pag_image=None):
    """Return JSON-safe metrics, validity outcomes and reference provenance.

    ``validation.prediction`` certifies the returned graph's class, while
    ``validation.reference`` also checks the oracle against the full generating DAG.
    ``validation.sid_reference`` checks the identification oracle fixed by the
    task's observation model: CPDAG without hidden vertices, PAG otherwise.
    Only ``status == 'ok'`` certifies validity. An enumeration limit or a deadline
    does not establish that a graph is invalid. Descriptive structural metrics can
    still have values when either class audit fails or is inconclusive.
    """
    for name, value in (("max_orientations", max_orientations), ("max_path_visits", max_path_visits)):
        if type(value) is not int or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    if isinstance(metric_timeout_seconds, bool) or not math.isfinite(metric_timeout_seconds) or metric_timeout_seconds <= 0:
        raise ValueError("metric_timeout_seconds must be finite and positive")
    if pag_python is not None and pag_image is not None:
        raise ValueError("Choose a PAG interpreter or Docker image")
    case_dir = Path(case_dir)
    limits = {"max_orientations": max_orientations, "max_path_visits": max_path_visits,
              "metric_timeout_seconds": metric_timeout_seconds, "structural_only": structural_only}
    unavailable = entry("missing_input", reason="No canonical graph or matching reference")
    result = {"schema_version": 1, "provenance": {"limits": limits, "scorer_sha256": _hash(__file__)},
              "validation": {name: dict(unavailable) for name in ("reference", "prediction", "sid_reference")},
              "metrics": {name: dict(unavailable) for name in METRIC_NAMES}}
    try:
        import whydra_metrics
        from whydra_metrics import (
            directed_orientation_counts, endpoint_shd, pag_orientation_counts, skeleton_counts,
        )
        distribution = importlib.metadata.distribution("whydra-benchmark-metrics")
        result["provenance"]["package_version"] = distribution.version
        package_root = Path(whydra_metrics.__file__).parent
        source_hashes = {str(path.relative_to(package_root)): _hash(path) for path in sorted(package_root.rglob("*.py"))}
        result["provenance"]["package_source_sha256"] = hashlib.sha256(
            json.dumps(source_hashes, sort_keys=True).encode()).hexdigest()
        installation = json.loads(distribution.read_text("direct_url.json") or "{}")
        result["provenance"]["package_commit"] = installation.get("vcs_info", {}).get("commit_id")
    except (ImportError, importlib.metadata.PackageNotFoundError) as error:
        missing = entry("missing_dependency", reason=str(error))
        result["validation"] = {name: dict(missing) for name in result["validation"]}
        result["metrics"] = {name: dict(missing) for name in METRIC_NAMES}
        return result

    try:
        estimate = _graph(graph)
    except (ValueError, KeyError, TypeError) as error:
        failure = _failure(error)
        result["validation"]["prediction"] = failure
        result["metrics"] = {name: dict(failure) for name in METRIC_NAMES}
        return result

    prediction_payload = {"prediction": graph, "max_orientations": max_orientations}
    try:
        recipe = json.loads((case_dir / "recipe.json").read_text())
        if set(estimate.nodes) != set(recipe["nodes"]):
            failure = entry("invalid_graph", reason="Prediction vertices differ from observed input vertices")
            result["validation"]["prediction"] = failure
            result["metrics"] = {name: dict(failure) for name in METRIC_NAMES}
            return result
        target = case_dir / f"truth_{estimate.kind.lower()}.json"
        oracle_payload = json.loads(target.read_text())
        oracle = _graph(oracle_payload)
        if oracle.kind != estimate.kind or set(oracle.nodes) != set(estimate.nodes):
            raise ValueError("Prediction and reference must share graph kind and vertices")
        result["provenance"].update(
            target_kind=oracle.kind, observed_nodes=list(oracle.nodes),
            complete_nodes=recipe["complete_nodes"], hidden_nodes=recipe["hidden_nodes"],
            reference_method=recipe.get("truth_method", {}).get(estimate.kind.lower()),
            files={name: _hash(case_dir / name) for name in ("recipe.json", target.name)},
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        failure = entry("missing_input", reason=str(error)) if isinstance(error, OSError) else _failure(error)
        result["validation"]["reference"] = failure
        result["validation"]["prediction"] = (
            entry("deferred", reason="Structural-only mode") if structural_only else
            _bounded("validate_prediction", prediction_payload, metric_timeout_seconds))
        result["metrics"] = {name: dict(failure) for name in METRIC_NAMES}
        return result

    metrics = result["metrics"]
    counts = skeleton_counts(oracle, estimate)
    _counts(metrics, "skeleton", counts)
    metrics["skeleton_tn"] = entry("ok", counts.tn)
    metrics["adjacency_shd"] = entry("ok", counts.adjacency_shd)
    metrics["endpoint_shd"] = entry("ok", endpoint_shd(oracle, estimate))
    if estimate.kind == "PAG":
        directions = pag_orientation_counts(oracle, estimate)
        _counts(metrics, "arrowhead", directions.arrows)
        _counts(metrics, "tail", directions.tails)
        inapplicable = [*(f"directed_{suffix}" for suffix in COUNT_SUFFIXES), "ancestor_aid", "sid"]
    else:
        _counts(metrics, "directed", directed_orientation_counts(oracle, estimate))
        inapplicable = [*(f"{prefix}_{suffix}" for prefix in ("arrowhead", "tail") for suffix in COUNT_SUFFIXES),
                        "pag_gac_errors"]
    for name in inapplicable:
        metrics[name] = entry("not_applicable", reason=f"Metric does not apply to {estimate.kind}")

    # This oracle is a property of the task, never of the prediction format.
    sid_kind = "pag" if recipe["hidden_nodes"] else "cpdag"
    sid_target = case_dir / f"truth_{sid_kind}.json"
    sid_payload = None
    result["provenance"]["sid_oracle"] = {
        "kind": sid_kind.upper(), "file": sid_target.name,
        "policy": "cpdag_without_hidden_vertices_pag_with_hidden_vertices",
    }
    try:
        sid_payload = json.loads(sid_target.read_text())
        sid_oracle = _graph(sid_payload)
        if sid_oracle.kind != sid_kind.upper() or set(sid_oracle.nodes) != set(estimate.nodes):
            raise ValueError("SID task oracle must have the declared kind and all observed vertices")
        sid_hash = _hash(sid_target)
        result["provenance"]["files"][sid_target.name] = sid_hash
        result["provenance"]["sid_oracle"]["sha256"] = sid_hash
        result["validation"]["sid_reference"] = entry("deferred", reason="SID task oracle audit pending")
    except (OSError, ValueError, KeyError, TypeError) as error:
        sid_payload = None
        result["validation"]["sid_reference"] = (
            entry("missing_input", reason=str(error)) if isinstance(error, OSError) else _failure(error))

    if structural_only:
        deferred = entry("deferred", reason="Run the full metrics mode to perform class validation and causal metrics")
        result["validation"].update({name: dict(deferred) for name in ("reference", "prediction")})
        for name in ("ancestry_errors", "ancestor_aid", "sid", "sid_whydra", "pag_gac_errors"):
            if metrics[name]["status"] != "not_applicable":
                metrics[name] = dict(deferred)
        if sid_payload is None:
            metrics["sid_whydra"] = dict(result["validation"]["sid_reference"])
        return result

    payload = {"prediction": graph, "oracle": oracle_payload,
               "max_orientations": max_orientations, "max_path_visits": max_path_visits}
    validation = result["validation"]
    try:
        payload["truth_dag"] = _dag(case_dir, recipe)
        result["provenance"]["files"]["adjacency.npy"] = _hash(case_dir / "adjacency.npy")
    except (OSError, ValueError, TypeError, KeyError) as error:
        validation["reference"] = entry("missing_input", reason=str(error))
    if estimate.kind == "PAG" and (pag_python is not None or pag_image is not None) and "truth_dag" in payload:
        from pag_certificate import certify_pag

        certificate = (certify_pag(payload, timeout_seconds=metric_timeout_seconds, image=pag_image)
                       if pag_image is not None else certify_pag(payload, pag_python, metric_timeout_seconds))
        result["provenance"]["pag_certificate"] = certificate
        validation.update(certificate["validation"])
        payload["certified_pags"] = all(validation[name]["status"] == "ok"
                                        for name in ("reference", "prediction"))
        if payload["certified_pags"]:
            result["provenance"]["pag_ancestry_method"] = "exact_source_local_orientations"
            result["provenance"]["pag_ancestry_sha256"] = _hash(Path(__file__).with_name("pag_ancestry.py"))
    else:
        validation["prediction"] = _bounded("validate_prediction", payload, metric_timeout_seconds)
        if "truth_dag" in payload:
            validation["reference"] = _bounded("validate_reference", payload, metric_timeout_seconds)
        if estimate.kind == "PAG" and pag_python is None and pag_image is None:
            for outcome in (validation[name] for name in ("reference", "prediction")):
                if outcome["status"] in {"budget_exceeded", "timeout"}:
                    outcome["reason"] += ". Supply --pag-image or --pag-python to certify the PAG with Tetrad."

    for name in ("ancestry_errors", "ancestor_aid", "sid", "pag_gac_errors"):
        if metrics[name]["status"] == "not_applicable":
            continue
        incomplete = next((validation[key] for key in ("reference", "prediction")
                           if validation[key]["status"] != "ok"), None)
        if incomplete is not None:
            metrics[name] = entry(incomplete["status"], reason="Required graph validation: " + str(incomplete["reason"]))
        else:
            metrics[name] = _bounded(name, payload, metric_timeout_seconds)

    if sid_payload is not None:
        payload["sid_oracle"] = sid_payload
        if sid_target == target:
            validation["sid_reference"] = dict(validation["reference"])
        elif "truth_dag" not in payload:
            validation["sid_reference"] = dict(validation["reference"])
        elif sid_kind == "pag" and (pag_python is not None or pag_image is not None):
            from pag_certificate import certify_pag

            # A certificate for another structural oracle cannot certify this
            # task oracle. Check this exact PAG against the full generating DAG.
            sid_certificate_payload = {**payload, "oracle": sid_payload, "prediction": sid_payload}
            certificate = (
                certify_pag(sid_certificate_payload, timeout_seconds=metric_timeout_seconds, image=pag_image)
                if pag_image is not None else
                certify_pag(sid_certificate_payload, pag_python, metric_timeout_seconds))
            result["provenance"]["sid_pag_certificate"] = certificate
            validation["sid_reference"] = dict(certificate["validation"]["reference"])
        else:
            validation["sid_reference"] = _bounded("validate_sid_reference", payload, metric_timeout_seconds)
    incomplete = next((validation[key] for key in ("prediction", "sid_reference")
                       if validation[key]["status"] != "ok"), None)
    if incomplete is not None:
        metrics["sid_whydra"] = entry(incomplete["status"], reason="Required SID validation: " + str(incomplete["reason"]))
    else:
        payload["certified_sid_graphs"] = all(validation[key].get("value") is True
                                              for key in ("prediction", "sid_reference"))
        metrics["sid_whydra"] = _bounded("sid_whydra", payload, metric_timeout_seconds)
    return result


def _main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    request = json.loads(args.worker.read_text())
    started = time.monotonic()
    try:
        value = _calculate(request["operation"], request["payload"])
        outcome = entry("ok", asdict(value) if is_dataclass(value) else value)
    except Exception as error:
        outcome = _failure(error)
    outcome["seconds"] = time.monotonic() - started
    args.result.write_text(json.dumps(outcome, allow_nan=False))


if __name__ == "__main__":
    _main()
