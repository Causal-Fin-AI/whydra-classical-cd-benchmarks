"""Fetch hash-checked build inputs; private GitHub access stays outside Docker."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parent


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def sources():
    return json.loads((ROOT / 'sources.json').read_text())['packages'] + json.loads(
        (ROOT / 'r-sources.json').read_text())['packages']


def fetch(item, output):
    target = output / item['file']
    if target.exists():
        if digest(target) != item['sha256']:
            raise ValueError(f'Hash mismatch: {target.name}; remove the damaged file and retry')
        return
    temporary = target.with_suffix('.download')
    try:
        if item.get('private'):
            if not shutil.which('gh'):
                raise RuntimeError('Install GitHub CLI and authenticate before preparing private sources')
            with temporary.open('wb') as stream:
                subprocess.run(['gh', 'api', f"repos/{item['repository']}/tarball/{item['revision']}"],
                               stdout=stream, check=True)
        else:
            url = item.get('url') or f"https://codeload.github.com/{item['repository']}/tar.gz/{item['revision']}"
            candidates = [url]
            if url.startswith('https://cloud.r-project.org/src/contrib/'):
                candidates.append(f"https://cloud.r-project.org/src/contrib/Archive/{item['name']}/{item['file']}")
            for index, candidate in enumerate(candidates):
                try:
                    with urllib.request.urlopen(candidate, timeout=120) as response, temporary.open('wb') as stream:
                        shutil.copyfileobj(response, stream)
                    break
                except urllib.error.HTTPError:
                    if index == len(candidates) - 1:
                        raise
        if digest(temporary) != item['sha256']:
            raise ValueError(f'Hash mismatch: {item["file"]}')
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--check', action='store_true', help='Verify existing assets without network access')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    for item in sources():
        if args.check:
            if digest(args.output / item['file']) != item['sha256']:
                raise ValueError(f'Hash mismatch: {item["file"]}')
        else:
            fetch(item, args.output)
    print(f'PASS: {len(sources())} source archives match their SHA-256 hashes')


if __name__ == '__main__':
    main()
