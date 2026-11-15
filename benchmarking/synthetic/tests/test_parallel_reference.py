import copy
import csv

import pytest

from common import digest
from comparisons import paired_comparisons
from report import rows_from_records, write_report
from run import plan


def config(reference=None, jobs=(32, 64, 128), libraries=None):
    result = dict(jobs=list(jobs), repeat_seeds=[0], order='comparison_pairs',
                  limits=dict(timeout_seconds=60, memory_bytes=2**30, minimum_available_ram_bytes=1,
                              minimum_disk_free_bytes=1, sample_seconds=.1, cpu_budget=80, pids=256),
                  libraries=libraries or {'whydra': dict(algorithms=['PC'], parameters=dict(ci_test='fisherz', alpha=.05))})
    if reference is not None:
        result['reference_workers'] = reference
    return result


def manifest():
    return dict(cases=[dict(id='case', seed=0, family='mixed', suite='scaling', nodes=['X', 'Y'])])


def records(*, reference=32, jobs=(32, 64, 128), library='whydra', graph='g'):
    tasks, _ = plan(config(reference, jobs, {library: dict(algorithms=['PC'], parameters=dict(ci_test='fisherz', alpha=.05))}), manifest())
    by_worker = {32: (8., 10., 12.), 64: (4., 5., 8.), 128: (2., 2.5, 4.), 1: (32., 40., 48.)}
    return [dict(task=t, result=dict(status='ok', fit_seconds=by_worker[t['n_jobs']][0],
                 wall_seconds=by_worker[t['n_jobs']][1], total_seconds=by_worker[t['n_jobs']][2], graph_hash=graph,
                 accuracy_status='ok', details=dict(scientific_valid=True))) for t in tasks]


def by_workers(rows):
    return {r['n_jobs']: r for r in rows}


def test_opt_in_reference_is_in_task_identity_and_legacy_ids_stay_unchanged():
    legacy, _ = plan(config(), manifest())
    explicit, _ = plan(config(32), manifest())
    assert all('reference_workers' not in t for t in legacy)
    assert all(t['id'] == digest({k: v for k, v in t.items() if k != 'id'})[:20] for t in legacy)
    assert {t['id'] for t in legacy}.isdisjoint(t['id'] for t in explicit)
    assert {t['reference_workers'] for t in explicit} == {32}


@pytest.mark.parametrize('reference', [True, 0, -1, 129, 32.0, '32'])
def test_declared_reference_must_be_valid_worker_count(reference):
    with pytest.raises(ValueError, match='reference_workers'):
        plan(config(reference), manifest())


def test_parallel_library_override_must_include_declared_reference():
    libraries = {'whydra': dict(algorithms=['PC'], jobs=[64, 128])}
    with pytest.raises(ValueError, match='include its declared reference_workers'):
        plan(config(32, libraries=libraries), manifest())


def test_sequential_implementation_uses_actual_one_worker_reference():
    tasks, _ = plan(config(32, libraries={'causal-learn': dict(algorithms=['PC'])}), manifest())
    assert len(tasks) == 1 and tasks[0]['n_jobs'] == tasks[0]['reference_workers'] == 1


def test_comparison_order_runs_declared_reference_first():
    tasks, _ = plan(config(64), manifest())
    assert [t['n_jobs'] for t in tasks] == [64, 32, 128]


def test_parallel_reference_ratios_do_not_relabel_one_worker_speedups():
    rows = by_workers(rows_from_records(records()))
    assert rows[64]['matches_reference_workers'] is True
    assert rows[64]['reference_workers'] == 32
    assert rows[64]['validated_reference_fit_ratio'] == 2
    assert rows[64]['validated_reference_wall_ratio'] == 2
    assert rows[64]['validated_reference_total_ratio'] == 1.5
    assert rows[32]['validated_reference_fit_ratio'] == 1
    assert all(r['speedup'] is None and r['total_speedup'] is None and r['matches_one_worker'] is None
               for r in rows.values())


def test_legacy_one_worker_fields_keep_their_meaning():
    rows = by_workers(rows_from_records(records(reference=None, jobs=(1, 32, 64))))
    assert rows[64]['matches_one_worker'] is True
    assert rows[64]['speedup'] == rows[64]['raw_time_ratio'] == 8
    assert rows[64]['total_speedup'] == 6
    assert rows[64]['reference_workers'] == 1
    assert rows[64]['validated_reference_fit_ratio'] == 8


def test_explicit_protocol_can_report_both_ratios_when_one_worker_was_run():
    rows = by_workers(rows_from_records(records(jobs=(1, 32, 64))))
    assert rows[64]['speedup'] == 8
    assert rows[64]['validated_reference_fit_ratio'] == 2


def test_reference_protocols_do_not_borrow_each_others_baselines():
    current = records(jobs=(32, 64))
    old = records(reference=None, jobs=(1,))
    rows = rows_from_records(old + current)
    row = next(r for r in rows if r['n_jobs'] == 64)
    assert row['speedup'] is row['matches_one_worker'] is None
    assert row['validated_reference_fit_ratio'] == 2


def test_graph_disagreement_blocks_validated_reference_ratios():
    saved = records()
    saved[-1]['result']['graph_hash'] = 'different'
    row = by_workers(rows_from_records(saved))[128]
    assert row['matches_reference_workers'] is False
    assert row['validated_reference_fit_ratio'] is row['validated_reference_total_ratio'] is None


@pytest.mark.parametrize('problem', ['timeout', 'missing_hash', 'invalid_science', 'resource_profile', 'duplicate'])
def test_reference_must_be_unique_successful_and_comparable(problem):
    saved = records(jobs=(32, 64))
    if problem == 'timeout':
        saved[0]['result'] = dict(status='timeout')
    elif problem == 'missing_hash':
        saved[0]['result'].pop('graph_hash')
    elif problem == 'invalid_science':
        saved[0]['result']['details']['scientific_valid'] = False
    elif problem == 'resource_profile':
        saved[0]['task']['limits'] = dict(saved[0]['task']['limits'], cpu_budget=64)
    else:
        duplicate = copy.deepcopy(saved[0])
        duplicate['task']['id'] = 'duplicate'
        saved.append(duplicate)
    row = next(r for r in rows_from_records(saved) if r['n_jobs'] == 64)
    assert row['validated_reference_fit_ratio'] is None


@pytest.mark.parametrize('seconds', [None, 0, -1, float('inf'), float('nan'), True])
def test_validated_reference_ratio_rejects_missing_or_invalid_times(seconds):
    saved = records(jobs=(32, 64))
    saved[-1]['result']['fit_seconds'] = seconds
    row = by_workers(rows_from_records(saved))[64]
    assert row['validated_reference_fit_ratio'] is None


def peer_pair(saved):
    rows = rows_from_records(saved)
    tasks = {r['task']['id']: r['task'] for r in saved}
    return next(r for r in paired_comparisons(rows, tasks) if r['n_jobs'] == 64)


def test_cross_library_ratios_use_each_librarys_own_declared_reference():
    # Algorithms may estimate different graphs across libraries; each must match its own reference.
    saved = records(jobs=(32, 64), graph='whydra-graph') + records(jobs=(32, 64), library='pgmpy', graph='peer-graph')
    for record in saved:
        if record['task']['library'] == 'pgmpy':
            record['result']['fit_seconds'] *= 2
            record['result']['total_seconds'] *= 3
    pair = peer_pair(saved)
    assert pair['comparison'] == 'matched against own 32-worker graphs'
    assert pair['reference_workers'] == 32
    assert pair['peer_over_whydra_fit'] == 2 and pair['peer_over_whydra_total'] == 3
    assert pair['peer_matches_reference_workers'] is pair['whydra_matches_reference_workers'] is True


def test_cross_library_ratio_rejects_reference_graph_disagreement():
    saved = records(jobs=(32, 64)) + records(jobs=(32, 64), library='pgmpy')
    saved[-1]['result']['graph_hash'] = 'different'
    pair = peer_pair(saved)
    assert pair['comparison'] == 'missing or different 32-worker reference graph'
    assert pair['peer_over_whydra_fit'] is pair['peer_over_whydra_total'] is None


def test_cross_library_ratio_requires_the_same_declared_reference_protocol():
    saved = records(jobs=(32, 64)) + records(reference=None, jobs=(1, 32, 64), library='pgmpy')
    pair = peer_pair(saved)
    assert pair['comparison'] == 'no unique Whydra reference with equal settings'
    assert pair['peer_over_whydra_fit'] is None


def test_csv_exposes_parallel_reference_ratio_and_legacy_plot_schema_stays_one_worker(tmp_path):
    write_report(tmp_path, records(jobs=(32, 64)))
    rows = list(csv.DictReader((tmp_path / 'results.csv').open()))
    row = next(r for r in rows if r['n_jobs'] == '64')
    assert row['reference_workers'] == '32' and row['validated_reference_fit_ratio'] == '2.0'
    assert row['speedup'] == row['matches_one_worker'] == ''


def test_broad_baseline_coverage_precedes_larger_pools():
    from run import comparison_order
    libraries = {library: dict(algorithms=["FCI", "PC"], parameters=dict(ci_test="fisherz", alpha=.05))
                 for library in ["pcalg", "whydra"]}
    tasks, _ = plan(config(32, (32, 128), libraries), manifest())
    ordered = sorted(tasks, key=comparison_order)
    assert [(task["n_jobs"], task["algorithm"], task["library"]) for task in ordered] == [
        (workers, algorithm, library) for workers in (32, 128)
        for algorithm in ("PC", "FCI") for library in ("whydra", "pcalg")]
