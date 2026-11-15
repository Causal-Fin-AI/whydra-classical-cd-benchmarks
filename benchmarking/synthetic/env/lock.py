"""Refresh exact Python locks for CPython 3.12 on Linux x86-64 / macOS arm64."""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request
import urllib.parse

ROOT = Path(__file__).resolve().parent


def compatible_wheel(filename):
    if not filename.endswith('.whl'):
        return False
    python, abi, platform = filename[:-4].rsplit('-', 3)[1:]
    python_ok = any(tag in {'py3', 'cp312'} for tag in python.split('.'))
    if abi == 'abi3':
        python_ok |= any(re.fullmatch(r'cp3(?:[2-9]|1[012])', tag) for tag in python.split('.'))
    platform_ok = platform == 'any' or any(
        (tag.startswith('manylinux') and tag.endswith('_x86_64')) or
        (tag.startswith('macosx') and tag.endswith(('_arm64', '_universal2')))
        for tag in platform.split('.'))
    return bool(python_ok and platform_ok)


def hashes(requirement):
    if ' @ ' in requirement:
        name, url = requirement.split(' @ ', 1)
        parsed = urllib.parse.urlsplit(url)
        expected = urllib.parse.parse_qs(parsed.fragment).get('sha256', [None])[0]
        if not expected or not re.fullmatch(r'[a-f0-9]{64}', expected):
            raise ValueError('Direct wheels must carry a SHA-256 fragment in the input recipe')
        return name + ' @ ' + url.split('#')[0] + ' --hash=sha256:' + expected
    name, version = requirement.split('==', 1)
    with urllib.request.urlopen(f'https://pypi.org/pypi/{name}/{version}/json', timeout=60) as stream:
        files = json.load(stream)['urls']
    allowed = [item for item in files if compatible_wheel(item['filename'])]
    # A few pure-Python projects publish only source distributions.
    if not allowed:
        allowed = [item for item in files if item['packagetype'] == 'sdist']
    if not allowed:
        raise ValueError(f'No supported distribution: {requirement}')
    return requirement + ''.join(' --hash=sha256:' + value for value in sorted(
        {item['digests']['sha256'] for item in allowed}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('environments', nargs='*')
    args = parser.parse_args()
    versions = json.loads((ROOT / 'versions.json').read_text())
    names = args.environments or versions['environments'] + ['gcastle-macos']
    if set(names) - set(versions['environments']) - {'gcastle-macos'}:
        parser.error('Unknown environment')
    for name in names:
        with tempfile.TemporaryDirectory() as temp:
            resolved = Path(temp) / 'resolved.txt'
            subprocess.run(['uv', 'pip', 'compile', str(ROOT / 'locks' / f'{name}.in'),
                            '--python-version', versions['python'], '--python-platform',
                            ('aarch64-apple-darwin' if name.endswith('-macos') else 'x86_64-unknown-linux-gnu'), '--no-header', '--no-annotate',
                            '--no-sources', '--quiet', '-o', str(resolved)], check=True,
                           env=dict(os.environ, MACOSX_DEPLOYMENT_TARGET='14.0') if name.endswith('-macos') else None)
            requirements = [line for line in resolved.read_text().splitlines() if line]
            direct = {line.split(' @ ')[0]: line for line in (ROOT / 'locks' / f'{name}.in').read_text().splitlines() if ' @ ' in line}
            requirements = [direct.get(line.split(' @ ')[0], line) if ' @ ' in line else line for line in requirements]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            lines = list(pool.map(hashes, requirements))
        (ROOT / 'locks' / f'{name}.txt').write_text('\n'.join(lines) + '\n')
        print(f'{name}: {len(lines)} pinned dependencies')


if __name__ == '__main__':
    main()
