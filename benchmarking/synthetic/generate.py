"""Generate, resume and validate portable SCMgen datasets outside the repository."""

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

for variable in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS', 'NUMEXPR_NUM_THREADS'):
    os.environ[variable] = '1'

import networkx as nx
import numpy as np
import psutil

from graphs import canonical_graph, dag_truth

SCMGEN_COMMIT = next(p['revision'] for p in json.loads(
    (Path(__file__).parent / 'env/sources.json').read_text())['packages'] if p['name'] == 'whydra')
FAMILIES = ('er', 'scale_free', 'blocks', 'layered', 'copying')


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + '\n')
    temporary.replace(path)


def graph_config(n, family, parents=2, cap=4, adjacency=None):
    from whydra.scmgen import GraphConfig
    density = min(1., 2 * parents / max(1, n - 1))
    blocks = min(4, n)
    sizes = np.bincount(np.arange(n) % blocks)
    within = sum(int(s) * (int(s) - 1) for s in sizes) / max(1, n * (n - 1))
    p_out = min(.1, density / (1 + 9 * within))
    return GraphConfig(n_confounders=0, n_modifiers=0, n_predictors=n, n_noise=0,
                       xx_structure=family, xx_density=density, max_in_degree=cap,
                       blocks_k=blocks, p_in=min(1., 10 * p_out), p_out=p_out,
                       layers_l=min(4, n), layer_skip=.1, copy_share=.7,
                       copy_fidelity=1., adjacency=adjacency)


def mixed_graph(n, rng, parents=2, cap=4, degree_cap=12):
    """Five SCMgen regions plus explicit motifs; adapted from the October pilot.

    Small regions cannot express every pattern. Global motifs fit at n>=10;
    metadata describes this constructed mixture, not a pure distribution draw.
    """
    from whydra.scmgen import sample_graph
    if n < 10:
        raise ValueError('mixed graphs need at least 10 observed variables')
    a, protected = np.zeros((n, n), np.int8), np.zeros((n, n), bool)
    regions = []
    for family, ids in zip(FAMILIES, np.array_split(np.arange(n), 5)):
        graph = sample_graph(graph_config(len(ids), family, parents, cap), rng)
        a[np.ix_(ids, ids)] = graph.xx_edges
        regions.append(dict(family=family, nodes=ids.tolist()))
    # Triangle, unshielded collider, diamond, chain and a small common-parent hub.
    motifs = [(0, 1), (1, 2), (0, 2), (3, 5), (4, 5),
              (5, 6), (5, 7), (6, 8), (7, 8), (8, 9), (0, 3), (0, 4)]
    a[3, 4] = 0
    for u, v in motifs:
        a[u, v] = 1
        protected[u, v] = True
    for left, right in zip(regions, regions[1:]):
        u, v = left['nodes'][-1], right['nodes'][0]
        if (u, v) != (3, 4):
            a[u, v] = 1
            protected[u, v] = True
    for v in range(n):
        while a[:, v].sum() > cap:
            choices = np.flatnonzero(a[:, v] & ~protected[:, v])
            if not len(choices):
                raise ValueError('parent cap too small for planted motifs')
            a[int(rng.choice(choices)), v] = 0
    for v in range(n):
        while a[:, v].sum() + a[v].sum() > degree_cap:
            choices = [(int(u), v) for u in np.flatnonzero(a[:, v] & ~protected[:, v])]
            choices += [(v, int(w)) for w in np.flatnonzero(a[v] & ~protected[v])]
            if not choices:
                raise ValueError('degree cap too small for planted motifs')
            a[choices[int(rng.integers(len(choices)))]] = 0
    # Connect separate components without breaking motif or degree constraints.
    union = nx.utils.UnionFind(range(n))
    for u, v in zip(*np.nonzero(a)):
        union.union(int(u), int(v))
    indegree, degree = a.sum(axis=0), a.sum(axis=0) + a.sum(axis=1)
    pairs = list(zip(*np.triu_indices(n, 1)))
    components = len(list(union.to_sets()))
    for index in rng.permutation(len(pairs)):
        if components == 1:
            break
        u, v = map(int, pairs[index])
        if (union[u] != union[v] and (u, v) != (3, 4) and indegree[v] < cap
                and degree[u] < degree_cap and degree[v] < degree_cap):
            a[u, v] = 1
            indegree[v] += 1
            degree[u] += 1
            degree[v] += 1
            union.union(u, v)
            components -= 1
    if components != 1:
        raise ValueError('degree caps prevent connecting the mixed graph')
    # Match the pilot's 2*n edge budget. In small graphs this also prevents all
    # graph seeds collapsing to the same saturated two-node regions.
    target = min(round(parents * n), n * (n - 1) // 2 - 1)
    region_of = {v: i for i, region in enumerate(regions) for v in region['nodes']}
    candidates = [(int(u), int(v)) for u, v in pairs if not a[u, v] and (u, v) != (3, 4)]
    weights = np.array([10. if region_of[u] == region_of[v] else 1. for u, v in candidates])
    for index in np.argsort(rng.exponential(size=len(candidates)) / weights):
        if a.sum() >= target:
            break
        u, v = candidates[index]
        if indegree[v] < cap and degree[u] < degree_cap and degree[v] < degree_cap:
            a[u, v] = 1
            indegree[v] += 1
            degree[u] += 1
            degree[v] += 1
    if int(a.sum()) < target:
        raise ValueError('degree caps prevent reaching the requested edge budget')
    return a, dict(regions=regions, planted_edges=[list(e) for e in motifs],
                   unshielded_collider=[3, 5, 4],
                   construction='Five SCMgen regions with planted motifs and degree pruning')


def case_specs(config, suites):
    for suite in suites:
        if suite not in config['suites']:
            raise ValueError(f'unknown suite: {suite}')
        group = config['suites'][suite]
        settings = {**config['graph'], **group.get('graph', {})}
        for family in group['families']:
            for n in group['sizes']:
                for seed in group['seeds']:
                    if (family not in (*FAMILIES, 'mixed') or not isinstance(n, int) or n < 2
                            or not isinstance(seed, int) or seed < 0 or group['rows'] < 2):
                        raise ValueError('invalid family, size or seed')
                    yield dict(id=f'{suite}_{family}_n{n}_seed{seed}', suite=suite,
                               family=family, variables=n, seed=seed, rows=group['rows'],
                               hidden_fraction=group.get('hidden_fraction', 0), **settings)


def make_arrays(spec):
    from whydra.scmgen import MechanismConfig, ScenarioConfig, TauConfig, sample_graph, sample_scm
    from whydra.scmgen.scm import clear_cache
    family_code = int.from_bytes(hashlib.sha256(spec['family'].encode()).digest()[:4], 'little')
    values = np.random.SeedSequence([spec['seed'], spec['variables'], family_code]).generate_state(4)
    seeds = dict(zip(('graph', 'coefficient', 'sample', 'column'), map(int, values)))
    rng = np.random.default_rng(seeds['graph'])
    n, cap = spec['variables'], spec['max_parents']
    if spec['family'] == 'mixed':
        a, patterns = mixed_graph(n, rng, spec['average_parents'], cap, spec['max_neighbors'])
    else:
        graph = sample_graph(graph_config(n, spec['family'], spec['average_parents'], cap), rng)
        a, patterns = graph.xx_edges, dict(construction='SCMgen family draw with parent cap')
    hidden_count = int(round(n * spec['hidden_fraction']))
    if hidden_count:
        full = np.zeros((n + hidden_count, n + hidden_count), np.int8)
        full[hidden_count:, hidden_count:] = a
        for h in range(hidden_count):
            candidates = np.flatnonzero((full.sum(axis=0)[hidden_count:] < cap)
                         & ((full.sum(axis=0) + full.sum(axis=1))[hidden_count:] < spec['max_neighbors'])) + hidden_count
            if len(candidates) < 2:
                raise ValueError('not enough nodes with spare parent capacity for hidden causes')
            full[h, rng.choice(candidates, size=2, replace=False)] = 1
        a = full
    names = [f'H{i}' for i in range(hidden_count)] + [f'X{i}' for i in range(n)]
    hidden = names[:hidden_count]
    cfg = ScenarioConfig(name=spec['id'], graph=graph_config(len(a), 'er', adjacency=a.tolist()),
                         mechanism=MechanismConfig(kind='linear'), tau=TauConfig(amplitude=0))
    model = sample_scm(cfg, seeds['coefficient'], n_calib=spec['calibration_rows'])
    order = np.random.default_rng(seeds['column']).permutation(n) + hidden_count
    data = np.ascontiguousarray(model.sample(spec['rows'], seeds['sample']).x.to_numpy()[:, order])
    observed = [names[i] for i in order]
    saved_model = model.to_json()
    clear_cache()
    return a, data, names, hidden, observed, order, seeds, patterns, saved_model


def truth_worker(case, kind):
    recipe = json.loads((case / 'recipe.json').read_text())
    graph = dag_truth(np.load(case / 'adjacency.npy', allow_pickle=False), recipe['complete_nodes'],
                      recipe['hidden_nodes'], kind=kind)
    write_json(case / f'truth_{kind}.json', graph)


def fill_truth(case, seconds, memory_gb=4, pag_python=None):
    recipe = json.loads((case / 'recipe.json').read_text())
    status = dict(recipe.get('truth_status', {}))
    for kind in ('cpdag', 'pag'):
        if kind == 'cpdag' and recipe['hidden_nodes']:
            status[kind] = 'not_applicable'
            continue
        target = case / f'truth_{kind}.json'
        if status.get(kind) == 'ok' and target.is_file():
            canonical_graph(json.loads(target.read_text()))
            continue
        start = time.monotonic()
        with (case / f'truth_{kind}.log').open('w') as log:
            if kind == 'pag':
                interpreter = pag_python or Path(sys.prefix).parent / 'tetrad/bin/python'
                command = [str(interpreter), str(Path(__file__).with_name('pag_truth.py')), '--case', str(case),
                           '--heap-mb', str(max(64, int(memory_gb * 1024 * .75)))]
            else:
                command = [sys.executable, str(Path(__file__).resolve()), '--truth-worker', str(case),
                           '--truth-kind', kind]
            try:
                process = subprocess.Popen(command, stdout=log, stderr=log)
            except OSError as error:
                status[kind] = 'missing_dependency'
                log.write(str(error) + '\n')
                recipe['truth_status'] = status
                write_json(case / 'recipe.json', recipe)
                continue
            peak = 0
            try:
                while process.poll() is None:
                    try:
                        peak = max(peak, psutil.Process(process.pid).memory_info().rss)
                    except psutil.NoSuchProcess:
                        pass
                    reason = ('timeout' if time.monotonic() - start > seconds else
                              'memory_limit' if peak > memory_gb * 1024 ** 3 else None)
                    if reason:
                        process.kill()
                        status[kind] = reason
                        break
                    time.sleep(.2)
                else:
                    status[kind] = 'ok' if process.returncode == 0 else 'error'
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()
            recipe.setdefault('truth_peak_rss_bytes', {})[kind] = peak
        if status[kind] == 'ok':
            canonical_graph(json.loads(target.read_text()))
        recipe.setdefault('truth_seconds', {})[kind] = time.monotonic() - start
        recipe['truth_status'] = status
        write_json(case / 'recipe.json', recipe)
    return status


def generate_case(root, spec, timeout, memory_gb=4, pag_python=None):
    case = root / 'cases' / spec['id']
    if root.resolve() not in case.resolve().parents:
        raise ValueError('case escapes collection root')
    if case.exists():
        recipe = json.loads((case / 'recipe.json').read_text())
        if recipe['spec'] != spec or recipe.get('scmgen_commit') != SCMGEN_COMMIT:
            raise ValueError(f'case recipe changed: {spec["id"]}')
        validate_case(case, replay=False)
    else:
        staging = case.with_name(case.name + '.partial')
        if staging.exists():
            raise ValueError(f'incomplete generation exists; inspect/remove {staging}')
        staging.mkdir(parents=True)
        if shutil.disk_usage(root).free < spec['rows'] * spec['variables'] * 40 + 256 * 1024 ** 2:
            raise ValueError('insufficient free disk space for this dataset')
        start = time.monotonic()
        a, data, names, hidden, observed, order, seeds, patterns, model = make_arrays(spec)
        if not np.isfinite(data).all() or np.any(np.std(data, axis=0) == 0):
            raise ValueError('nonfinite or constant data column')
        np.save(staging / 'data.npy', data, allow_pickle=False)
        np.savetxt(staging / 'data.csv', data, delimiter=',', fmt='%.17g', header=','.join(observed), comments='')
        np.save(staging / 'adjacency.npy', a, allow_pickle=False)
        np.save(staging / 'column-order.npy', order, allow_pickle=False)
        (staging / 'scm.json').write_text(model + '\n')
        graph = nx.from_numpy_array(a, create_using=nx.DiGraph)
        recipe = dict(schema_version=1, spec=spec, nodes=observed, complete_nodes=names, hidden_nodes=hidden,
                      seeds=seeds, scmgen_commit=SCMGEN_COMMIT, generator_sha256=sha(Path(__file__)),
                      graph_code_sha256=sha(Path(__file__).with_name('graphs.py')),
                      pag_code_sha256=sha(Path(__file__).with_name('pag_truth.py')),
                      adjacency_convention='A[i,j]=1 means i causes j',
                      mechanism='linear Gaussian; SCMgen X variables only; treatment/outcome excluded',
                      patterns=patterns, truth_method={'cpdag': 'causal-learn dag2cpdag',
                                                     'pag': 'pinned Tetrad DAG-to-PAG; complete DAG with hidden nodes retained'},
                      graph=dict(edges=int(a.sum()), max_parents=int(a.sum(axis=0).max()),
                                 max_neighbors=int((a.sum(axis=0) + a.sum(axis=1)).max()),
                                 components=nx.number_weakly_connected_components(graph),
                                 depth=nx.dag_longest_path_length(graph)),
                      generation_seconds=time.monotonic() - start,
                      files={p.name: sha(p) for p in staging.iterdir() if p.is_file()})
        write_json(staging / 'recipe.json', recipe)
        staging.replace(case)
    status = fill_truth(case, timeout, memory_gb, pag_python)
    recipe = json.loads((case / 'recipe.json').read_text())
    return dict(id=spec['id'], path=f'cases/{spec["id"]}', family=spec['family'], suite=spec['suite'],
                seed=spec['seed'], variables=spec['variables'], rows=spec['rows'], nodes=recipe['nodes'],
                hidden_nodes=recipe['hidden_nodes'], truth_status=status,
                files={p.name: sha(p) for p in sorted(case.iterdir()) if p.is_file() and not p.name.endswith(('.log', '.tmp'))})


def compare_replay(data, regenerated, case_id, *, portable=False):
    arrays = (data, regenerated)
    if data.shape != regenerated.shape or any(a.dtype.kind != 'f' or a.dtype.itemsize != 8 for a in arrays):
        raise ValueError(f'{case_id}: replay requires finite float64 arrays of the same shape')
    if not all(np.isfinite(a).all() for a in arrays):
        raise ValueError(f'{case_id}: replay requires finite samples')
    error = np.abs(regenerated - data)
    changed = int(np.count_nonzero(error))
    max_error = float(error.max())
    # Different processors can round the sums along a causal path differently.
    # The absolute floor also bounds error when a sum is close to zero.
    if changed:
        bound = 64 * np.finfo(np.float64).eps * np.maximum(1, np.abs(data))
        if not portable or np.any(error > bound):
            raise ValueError(f'{case_id}: SCM sample replay differs in {changed} cells, max absolute error {max_error:.6g}')
    return dict(cells=int(data.size), changed_cells=changed, max_abs_error=max_error)


def validate_case(case, replay=False, *, portable=False):
    recipe = json.loads((case / 'recipe.json').read_text())
    for relative, digest in recipe['files'].items():
        if Path(relative).name != relative or sha(case / relative) != digest:
            raise ValueError(f'hash mismatch or unsafe path: {relative}')
    data = np.load(case / 'data.npy', allow_pickle=False, mmap_mode='r')
    adjacency = np.load(case / 'adjacency.npy', allow_pickle=False)
    order = np.load(case / 'column-order.npy', allow_pickle=False)
    n = recipe['spec']['variables']
    if data.shape != (recipe['spec']['rows'], n) or not np.isfinite(data).all():
        raise ValueError('data shape or values invalid')
    if [recipe['complete_nodes'][i] for i in order] != recipe['nodes']:
        raise ValueError('column names do not match complete DAG')
    if adjacency.shape != (len(recipe['complete_nodes']),) * 2 or not np.isin(adjacency, (0, 1)).all():
        raise ValueError('invalid full adjacency')
    if len(set(order)) != n or set(recipe['nodes']) & set(recipe['hidden_nodes']):
        raise ValueError('hidden or duplicated data columns')
    if not nx.is_directed_acyclic_graph(nx.from_numpy_array(adjacency, create_using=nx.DiGraph)):
        raise ValueError('cyclic generating graph')
    for kind, status in recipe.get('truth_status', {}).items():
        if status == 'ok':
            truth = canonical_graph(json.loads((case / f'truth_{kind}.json').read_text()))
            if set(truth['nodes']) != set(recipe['nodes']):
                raise ValueError('truth node alignment failed')
    if replay or portable:
        from whydra.scmgen import SCM
        model = SCM.from_json((case / 'scm.json').read_text())
        regenerated = model.sample(len(data), recipe['seeds']['sample']).x.to_numpy()[:, order]
        # Decimal exchange must round-trip independently of the NPY input.
        csv_data = np.loadtxt(case / 'data.csv', delimiter=',', skiprows=1, ndmin=2)
        if not np.array_equal(data, csv_data):
            raise ValueError(f'{case.name}: CSV does not round-trip the NPY samples')
        return compare_replay(data, regenerated, case.name, portable=portable)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, default=Path(__file__).parent / 'configs/data.json')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--suites', nargs='+', default=['scaling'])
    parser.add_argument('--sizes', nargs='+', type=int)
    parser.add_argument('--seeds', nargs='+', type=int)
    parser.add_argument('--rows', type=int)
    parser.add_argument('--truth-timeout', type=float, default=600)
    parser.add_argument('--truth-memory-gb', type=float, default=4)
    parser.add_argument('--pag-python', type=Path, help='Python from the pinned Tetrad environment')
    parser.add_argument('--validate', action='store_true')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--replay', action='store_true', help='Require exactly the same sampled values')
    mode.add_argument('--portable-replay', action='store_true', help='Allow bounded float64 roundoff when replaying on another platform')
    parser.add_argument('--truth-worker', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--truth-kind', choices=['cpdag', 'pag'], help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.truth_worker:
        truth_worker(args.truth_worker, args.truth_kind)
        return
    if args.output is None:
        parser.error('--output is required')
    if (args.replay or args.portable_replay) and not args.validate:
        parser.error('Sample replay requires --validate')
    if not np.isfinite(args.truth_memory_gb) or args.truth_memory_gb <= 0:
        parser.error('--truth-memory-gb must be finite and positive')
    if not np.isfinite(args.truth_timeout) or args.truth_timeout <= 0:
        parser.error('--truth-timeout must be finite and positive')
    root = args.output.resolve()
    if args.validate:
        manifest = json.loads((root / 'manifest.json').read_text())
        replays = []
        for row in manifest['cases']:
            case = (root / row['path']).resolve()
            if root not in case.parents:
                raise ValueError('case escapes collection root')
            for name, digest in row['files'].items():
                if Path(name).name != name or sha(case / name) != digest:
                    raise ValueError(f'collection hash mismatch: {row["id"]}/{name}')
            observed = validate_case(case, replay=args.replay, portable=args.portable_replay)
            if args.replay or args.portable_replay:
                replays.append(observed)
        result = dict(status='ok', cases=len(manifest['cases']), replayed=args.replay or args.portable_replay)
        if result['replayed']:
            generator = manifest.get('generator', {})
            result.update(mode='portable' if args.portable_replay else 'exact',
                          exact_cases=sum(r['changed_cells'] == 0 for r in replays),
                          cells=sum(r['cells'] for r in replays), changed_cells=sum(r['changed_cells'] for r in replays),
                          max_abs_error=max((r['max_abs_error'] for r in replays), default=0.0),
                          generator_platform=generator.get('platform'), generator_numpy=generator.get('numpy'),
                          replay_platform=platform.platform(), replay_numpy=np.__version__)
        print(json.dumps(result))
        return
    config = json.loads(args.config.read_text())
    for suite in args.suites:
        for key in ('sizes', 'seeds', 'rows'):
            if getattr(args, key) is not None:
                config['suites'][suite][key] = getattr(args, key)
    specs = list(case_specs(config, args.suites))
    root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root).free < 1024 ** 3:
        raise ValueError('less than 1 GiB free disk space')
    from whydra import scmgen
    versions = {name: importlib.metadata.version(name) for name in ('numpy', 'networkx', 'causal-learn')}
    versions['scmgen'] = scmgen.__version__
    manifest = dict(schema_version=1, config=config, generator=dict(scmgen_commit=SCMGEN_COMMIT,
                    source_sha256=sha(Path(__file__)), graph_code_sha256=sha(Path(__file__).with_name('graphs.py')),
                      pag_code_sha256=sha(Path(__file__).with_name('pag_truth.py')),
                    python=platform.python_version(), platform=platform.platform(),
                    machine=platform.machine(), logical_cpus=psutil.cpu_count(),
                    physical_cpus=psutil.cpu_count(logical=False), memory_bytes=psutil.virtual_memory().total,
                    rng='numpy SeedSequence with independent PCG64 graph/coefficient/sample/column streams',
                    **versions), cases=[])
    existing = root / 'manifest.json'
    records = {}
    if existing.exists():
        previous = json.loads(existing.read_text())
        if any(previous['generator'].get(key) != manifest['generator'][key]
               for key in ('source_sha256', 'graph_code_sha256', 'pag_code_sha256', 'scmgen_commit', 'numpy', 'scmgen', 'causal-learn', 'networkx')):
            raise ValueError('generator changed; use a new output directory')
        for row in previous['cases']:
            case = (root / row['path']).resolve()
            if root not in case.parents:
                raise ValueError('case escapes collection root')
            for name, digest in row['files'].items():
                if Path(name).name != name or sha(case / name) != digest:
                    raise ValueError(f'existing case changed: {row["id"]}/{name}')
            records[row['id']] = row
    for spec in specs:
        row = generate_case(root, spec, args.truth_timeout, args.truth_memory_gb, args.pag_python)
        records[row['id']] = row
        manifest['cases'] = sorted(records.values(), key=lambda r: r['id'])
        write_json(root / 'manifest.json', manifest)
        print(json.dumps({'case': row['id'], 'truth': row['truth_status']}), flush=True)


if __name__ == '__main__':
    main()
