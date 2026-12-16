"""Check installed runtimes without running a performance experiment."""
import argparse
import datetime
import json
import os
import re
import platform
import urllib.parse
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent
NATIVE_FISHER = 'whydra.algorithms.graph_core._fisher_native'
MODULES = {'core': ['numpy', 'whydra.scmgen', 'causallearn', 'psutil', NATIVE_FISHER], 'whydra': ['whydra', NATIVE_FISHER],
           'tigramite': ['tigramite.pcmci', 'tigramite.independence_tests.parcorr'],
           'causality-lab': ['causal_discovery_algs', 'causal_discovery_utils.cond_indep_tests', 'graphical_models'],
           'causal-learn': ['causallearn'], 'pgmpy': ['pgmpy'], 'gcastle': ['castle.algorithms'],
           'dodiscover': ['dodiscover', 'pywhy_graphs'], 'andrey': ['andrey'],
           'bnlearn-python': ['bnlearn'], 'tetrad': ['pytetrad', 'jpype']}


def check(command, environment=None):
    try:
        result = subprocess.run(command, env=environment, text=True, capture_output=True, timeout=120)
        return {'status': 'passed' if result.returncode == 0 else 'failed',
                'returncode': result.returncode, 'stdout': result.stdout[-20000:],
                'stderr': result.stderr[-5000:]}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {'status': 'failed', 'error': str(error)}


def verify_versions(result, name):
    if result['status'] != 'passed':
        return result
    try:
        observed = json.loads(result['stdout'].strip().splitlines()[-1])
        versions = json.loads((ROOT / 'versions.json').read_text())
        expected_python = versions['python']
        lock_name = versions.get('platform_locks', {}).get(name, {}).get(platform.system(), name)
        normalize = lambda value: re.sub(r"[-_.]+", "-", value).lower()
        actual = {normalize(k): v for k, v in observed['packages'].items()}
        mismatches = []
        if observed['python'] != expected_python:
            mismatches.append(f"Python {observed['python']} != {expected_python}")
        for line in (ROOT / 'locks' / f'{lock_name}.txt').read_text().splitlines():
            if ' @ ' in line:
                package, url = line.split(' @ ', 1)
                version = urllib.parse.unquote(urllib.parse.urlsplit(url.split()[0]).path).rsplit('/', 1)[-1].split('-')[1]
            else:
                package, version = line.split()[0].split('==')
            if actual.get(normalize(package)) != version:
                mismatches.append(f'{package}: {actual.get(normalize(package))} != {version}')
        source_names = versions.get('source_packages', {}).get(name, [])
        if source_names:
            sources = json.loads((ROOT / 'sources.json').read_text())['packages']
            for source in sources:
                if source['name'] in source_names and 'version' in source:
                    package, version = source['name'], source['version']
                    if actual.get(normalize(package)) != version:
                        mismatches.append(f'{package}: {actual.get(normalize(package))} != {version}')
        if mismatches:
            result.update(status='failed', version_mismatches=mismatches)
    except (KeyError, ValueError, IndexError) as error:
        result.update(status='failed', error=f'Invalid version report: {error}')
    return result


def inspect(prefix, only, r_library=None):
    results = {}
    probe = ('import importlib,importlib.metadata as m,json,platform,sys; '
             '[importlib.import_module(n) for n in sys.argv[1:]]; '
             'print(json.dumps({"python":platform.python_version(),'
             '"packages":{d.metadata["Name"]:d.version for d in m.distributions()}}))')
    for name in only:
        if name == 'r':
            environment = dict(os.environ)
            if r_library is not None:
                environment['R_LIBS_USER'] = str(r_library)
            results[name] = check(['Rscript', '--vanilla', '-e',
                                  'library(pcalg);library(ParallelPC);library(bnlearn);library(jsonlite);p<-installed.packages();p<-p[!duplicated(p[,"Package"]),,drop=FALSE];cat(toJSON(list(R=as.character(getRversion()),packages=setNames(as.list(p[,"Version"]),p[,"Package"])),auto_unbox=TRUE))'], environment)
            if results[name]['status'] == 'passed':
                try:
                    observed = json.loads(results[name]['stdout'].strip().splitlines()[-1])
                    expected = json.loads((ROOT / 'r-sources.json').read_text())
                    mismatches = [p['name'] for p in expected['packages']
                                  if observed['packages'].get(p['name']) != p['version']]
                    if observed['R'] != expected['r'] or mismatches:
                        results[name].update(status='failed', version_mismatches=mismatches,
                                             expected_R=expected['r'], observed_R=observed['R'])
                except (ValueError, KeyError, IndexError) as error:
                    results[name].update(status='failed', error=f'Invalid R version report: {error}')
        else:
            results[name] = verify_versions(check([str(prefix / name / 'bin/python'), '-I', '-c', probe, *MODULES[name]]), name)
        if name == 'tetrad':
            results['java'] = check(['java', '-version'])
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefix', type=Path, required=True)
    parser.add_argument('--r-library', type=Path)
    parser.add_argument('--only', nargs='+', choices=[*MODULES, 'r'])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    results = inspect(args.prefix, args.only or [*MODULES, 'r'], args.r_library)
    report = {'schema': 1, 'checked_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'scope': 'runtime imports; algorithm smoke tests are a separate stage', 'stages': results}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    for name, result in results.items():
        print(f'{name}: {result["status"]}')
    raise SystemExit(0 if all(r['status'] == 'passed' for r in results.values()) else 1)


if __name__ == '__main__':
    main()
