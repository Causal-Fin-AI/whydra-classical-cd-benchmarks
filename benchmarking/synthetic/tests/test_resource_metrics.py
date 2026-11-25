"""Resource metrics preserve snapshot completeness and audit uncertainty."""

import csv
import gzip

import pytest

from resource_metrics import attempt_from_record, outcome_details, resource_metrics
from whydra_metrics.benchmark import Outcome, reliability


def write_trace(directory, rows):
    with gzip.open(directory / "processes.csv.gz", "wt", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("unix_time", "pid", "pss_bytes", "rss_bytes"))
        writer.writeheader()
        writer.writerows(rows)


def test_peaks_sum_synchronous_processes_and_skip_partial_measurements(tmp_path):
    mib = 1024**2
    write_trace(tmp_path, [
        {"unix_time": 1, "pid": 1, "pss_bytes": 8*mib, "rss_bytes": 20*mib},
        {"unix_time": 1, "pid": 2, "pss_bytes": 2*mib, "rss_bytes": 7*mib},
        {"unix_time": 2, "pid": 1, "pss_bytes": mib, "rss_bytes": 2*mib},
        {"unix_time": 2, "pid": 2, "pss_bytes": 9*mib, "rss_bytes": 13*mib},
        {"unix_time": 3, "pid": 1, "pss_bytes": 30*mib, "rss_bytes": 30*mib},
        {"unix_time": 3, "pid": 2, "pss_bytes": "", "rss_bytes": 6*mib},
    ])
    metrics = resource_metrics({"result": {"status": "ok", "total_seconds": 7,
                                          "wall_seconds": 6, "fit_seconds": 4}}, tmp_path)
    assert metrics["peak_pss_mib"]["value"] == 10
    assert metrics["peak_rss_mib"]["value"] == 36
    assert metrics["wall_seconds"]["value"] == 7
    assert metrics["worker_wall_seconds"]["value"] == 6
    assert metrics["fit_seconds"]["value"] == 4
    assert metrics["peak_accelerator_mib"]["status"] == "not_applicable"


def test_missing_outer_interval_and_invalid_fit_remain_explicit():
    metrics = resource_metrics({"result": {"status": "timeout", "wall_seconds": 300}})
    assert metrics["wall_seconds"]["value"] is None
    assert metrics["worker_wall_seconds"]["value"] == 300
    assert "total_seconds" in metrics["wall_seconds"]["reason"]
    record = {"result": {"status": "ok", "total_seconds": 2, "fit_seconds": 3}}
    metrics = resource_metrics(record)
    assert metrics["fit_seconds"]["status"] == "invalid_input"
    assert attempt_from_record(record, metrics=metrics).fit_seconds is None
    for invalid in (-1, True, float("nan"), float("inf"), "4"):
        metric = resource_metrics({"result": {"status": "failed", "total_seconds": invalid}})
        assert metric["wall_seconds"]["status"] == "invalid_input"


def test_archived_peaks_flag_unverified_snapshots_and_zero_samples():
    result = {"status": "ok", "resources": {"samples": 1,
              "sampled_peak_tree": {"rss_bytes": 2*1024**2, "pss_bytes": 0}}}
    metrics = resource_metrics({"result": result})
    assert metrics["peak_rss_mib"]["value"] == 2
    assert metrics["peak_rss_mib"]["snapshot_verified"] is False
    assert metrics["peak_pss_mib"]["value"] == 0
    result["resources"]["samples"] = 0
    metrics = resource_metrics({"result": result})
    assert metrics["peak_rss_mib"]["value"] is None
    assert metrics["peak_pss_mib"]["value"] is None


def test_malformed_trace_does_not_fall_back_to_aggregate(tmp_path):
    write_trace(tmp_path, [{"unix_time": 1, "pid": 1, "pss_bytes": 20, "rss_bytes": 20},
                           {"unix_time": 1, "pid": 1, "pss_bytes": 30, "rss_bytes": 30}])
    record = {"result": {"status": "ok", "resources": {
        "samples": 1, "sampled_peak_tree": {"rss_bytes": 50}}}}
    metrics = resource_metrics(record, tmp_path)
    assert metrics["peak_rss_mib"]["status"] == "invalid_input"
    assert metrics["peak_rss_mib"]["value"] is None


def test_reliability_requires_audit_and_preserves_interrupted_attempts():
    record = {"result": {"status": "ok", "graph_hash": "canonical-graph",
                         "total_seconds": 7, "fit_seconds": 4}}
    unknown = outcome_details(record)
    assert unknown["graph_saved"] is True
    assert unknown["validity_known"] is False
    assert attempt_from_record(record).outcome == Outcome.FAILED
    quality = {"validation": {"prediction": {"status": "ok", "value": True}}}
    passed = attempt_from_record(record, quality=quality)
    assert passed.outcome == Outcome.PASSED
    rejected = attempt_from_record(record, audit_outcome="class_rejected")
    timeout = attempt_from_record({"result": {"status": "timeout", "total_seconds": 1800}})
    interrupted = attempt_from_record({"result": {"status": "interrupted", "total_seconds": 6}})
    summary = reliability([passed, rejected, timeout, interrupted])
    assert (summary.started, summary.canonical_graphs, summary.timeouts, summary.valid) == (4, 2, 1, 1)
    assert outcome_details(record, audit_outcome="audit_disagreement")["validity_known"] is False


@pytest.mark.parametrize("status", ["not_run", "skipped_memory", "input_changed"])
def test_unstarted_settings_never_enter_reliability_denominator(status):
    record = {"result": {"status": status, "total_seconds": 1, "graph_hash": "stale"}}
    attempt = attempt_from_record(record)
    assert attempt.outcome == Outcome.NOT_RUN
    assert attempt.wall_seconds is None
    assert attempt.canonical_graph_saved is False
    assert reliability([attempt]).started == 0
