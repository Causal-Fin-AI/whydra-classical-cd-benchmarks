"""Normalize saved attempt measurements for the independent metrics package."""

import csv
import gzip
import math
from pathlib import Path

from whydra_metrics.benchmark import Attempt, MemorySample, Outcome, ProcessMemory, memory_peaks


NOT_STARTED = {"not_run", "skipped_memory", "input_changed"}
AUDIT_PASSED = {"pass", "passed", "passes_declared_target_class"}
AUDIT_REJECTED = {"class_rejected", "rejected_posthoc", "invalid_graph", "wrong_class_or_variables"}


def _metric(value=None, *, status="ok", source=None, reason=None):
    return {"value": value, "status": status, "source": source, "reason": reason}


def _number(value, *, integer=False):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("Expected a finite nonnegative measurement")
    if integer and type(value) is not int:
        raise ValueError("Expected an integer byte count")
    return value


def _timing(result, name):
    source = f"result.{name}"
    value = result.get(name)
    if value is None:
        return _metric(status="missing_input", source=source, reason="This interval was not recorded")
    try:
        return _metric(_number(value), source=source)
    except ValueError as error:
        return _metric(status="invalid_input", source=source, reason=str(error))


def _process_samples(path):
    """The monitor writes all rows from one sampling cycle contiguously."""
    with gzip.open(path, "rt", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"unix_time", "pid", "pss_bytes", "rss_bytes"}.issubset(reader.fieldnames or ()):
            raise ValueError("Process trace lacks required timestamp, PID or memory columns")
        timestamp = None
        processes = []
        seen_times = set()
        for row in reader:
            current = row["unix_time"]
            if current is None or not math.isfinite(float(current)):
                raise ValueError("Invalid process-snapshot timestamp")
            if timestamp is not None and current != timestamp:
                yield MemorySample(tuple(processes))
                processes = []
                if current in seen_times:
                    raise ValueError("Process-snapshot timestamps must form contiguous groups")
            seen_times.add(current)
            timestamp = current
            memory = {name: int(row[name]) if row[name] not in (None, "") else None
                      for name in ("pss_bytes", "rss_bytes")}
            processes.append(ProcessMemory(int(row["pid"]), **memory))
        if processes:
            yield MemorySample(tuple(processes))


def _memory_metrics(result, directory):
    names = ("peak_pss_mib", "peak_rss_mib")
    trace = Path(directory) / "processes.csv.gz" if directory is not None else None
    if trace is not None and trace.is_file():
        try:
            peaks = memory_peaks(_process_samples(trace))
        except (OSError, EOFError, TypeError, ValueError, KeyError) as error:
            return {name: _metric(status="invalid_input", source="processes.csv.gz", reason=str(error))
                    for name in names}
        return {name: _metric(getattr(peaks, name),
                              status="ok" if getattr(peaks, name) is not None else "missing_input",
                              source="processes.csv.gz",
                              reason=None if getattr(peaks, name) is not None
                              else "No complete process snapshot for this measurement")
                for name in names}

    resources = result.get("resources") or {}
    peak = resources.get("sampled_peak_tree") or {}
    metrics = {}
    for name, key in zip(names, ("pss_bytes", "rss_bytes")):
        value = peak.get(key)
        source = f"result.resources.sampled_peak_tree.{key}"
        if value is None or resources.get("samples") == 0:
            metrics[name] = _metric(status="missing_input", source=source,
                                    reason="No process trace or measured archived peak is available")
            continue
        try:
            metrics[name] = _metric(_number(value, integer=True) / 1024**2, source=source,
                                    reason="Archived aggregate; original snapshots unavailable for verification")
            metrics[name]["snapshot_verified"] = False
        except ValueError as error:
            metrics[name] = _metric(status="invalid_input", source=source, reason=str(error))
    return metrics


def resource_metrics(record, directory=None):
    """Return JSON-safe metric entries, retaining unavailable/invalid measurements.

    End-to-end wall time comes only from total_seconds, which includes runtime
    startup and cleanup. The isolated worker interval is reported separately.
    Process peaks use complete simultaneous snapshots independently for PSS/RSS.
    """
    result = record.get("result", {})
    if result.get("status", "not_run") in NOT_STARTED:
        return {name: _metric(status="not_applicable", reason="This planned attempt did not start")
                for name in ("wall_seconds", "worker_wall_seconds", "fit_seconds", "peak_pss_mib",
                             "peak_rss_mib", "peak_accelerator_mib")}
    wall = _timing(result, "total_seconds")
    if wall["status"] == "missing_input":
        wall["reason"] = "End-to-end total_seconds was not recorded; worker wall_seconds excludes outer startup/cleanup"
    fit = _timing(result, "fit_seconds")
    if wall["value"] is not None and fit["value"] is not None and fit["value"] > wall["value"]:
        fit = _metric(status="invalid_input", source="result.fit_seconds",
                      reason="Fit time exceeds the recorded end-to-end interval")
    return {"wall_seconds": wall, "worker_wall_seconds": _timing(result, "wall_seconds"),
            "fit_seconds": fit, **_memory_metrics(result, directory),
            "peak_accelerator_mib": _metric(status="not_applicable",
                                            reason="This study runs CPU algorithms and collects no accelerator samples")}


def outcome_details(record, *, quality=None, audit_outcome=None):
    """Keep audit uncertainty explicit alongside the metrics package's outcome enum."""
    result = record.get("result", {})
    raw_status = result.get("status", "not_run")
    started = raw_status not in NOT_STARTED
    # A hash is persisted only after canonicalization by the runner, and is also
    # the preserved-graph evidence used by the published archive tables.
    graph_saved = started and bool(result.get("graph_hash"))
    prediction = ((quality or {}).get("validation") or {}).get("prediction") or {}
    audit_status = audit_outcome or prediction.get("status")
    conflict = ((audit_outcome in AUDIT_PASSED and prediction.get("status") in AUDIT_REJECTED)
                or (audit_outcome in AUDIT_REJECTED and prediction.get("status") == "ok"
                    and prediction.get("value") is True))
    if conflict:
        audit_status = "audit_disagreement"
    passed = audit_status in AUDIT_PASSED or (audit_status == "ok" and prediction.get("value") is True)
    rejected = audit_status in AUDIT_REJECTED
    reason = result.get("error") or None
    validity_known = True
    if not started:
        outcome = Outcome.NOT_RUN
    elif raw_status == "timeout":
        outcome = Outcome.TIMEOUT
    elif raw_status == "invalid_graph":
        outcome = Outcome.INVALID_GRAPH
    elif raw_status in {"ok", "pass", "passed"} and graph_saved:
        if passed:
            outcome = Outcome.PASSED
        elif rejected:
            outcome = Outcome.AUDIT_REJECTED
            reason = prediction.get("reason") or reason or str(audit_status)
        else:
            # FAILED is the package's non-valid started category. Consumers retain
            # audit_status and validity_known to distinguish uncertainty from failure.
            outcome = Outcome.FAILED
            validity_known = False
            reason = prediction.get("reason") or "A structural audit has not established graph validity"
    else:
        outcome = Outcome.FAILED
    return {"outcome": outcome.value, "raw_status": raw_status, "started": started,
            "graph_saved": graph_saved, "validity_known": validity_known,
            "audit_status": audit_status, "failure_reason": reason}


def attempt_from_record(record, *, quality=None, audit_outcome=None, metrics=None):
    """Build an Attempt for reliability; use outcome_details for unresolved audits."""
    details = outcome_details(record, quality=quality, audit_outcome=audit_outcome)
    measurements = resource_metrics(record) if metrics is None else metrics
    return Attempt(Outcome(details["outcome"]), details["graph_saved"],
                   wall_seconds=measurements["wall_seconds"]["value"] if details["started"] else None,
                   fit_seconds=measurements["fit_seconds"]["value"] if details["started"] else None,
                   failure_reason=details["failure_reason"])
