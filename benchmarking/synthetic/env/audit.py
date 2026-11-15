"""Check the pinned public Python packages against OSV before running offline."""
import argparse
import datetime
import json
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent
API = 'https://api.osv.dev/v1/querybatch'


def requirements():
    result = set()
    for path in (ROOT / 'locks').glob('*.txt'):
        for line in path.read_text().splitlines():
            if ' @ ' in line:
                package, url = line.split(' @ ', 1)
                wheel = urllib.parse.unquote(urllib.parse.urlsplit(url.split()[0]).path).rsplit('/', 1)[-1]
                version = wheel.split('-')[1].split('+')[0]
            else:
                package, version = line.split()[0].split('==')
            result.add((package, version))
    return sorted(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    packages = requirements()
    report = dict(checked_at=datetime.datetime.now(datetime.timezone.utc).isoformat(), source=API,
                  scope='Public Python package advisories; OS, R, JVM and private source code are not covered.',
                  packages_checked=len(packages), status='unavailable', findings=[])
    payload = {'queries': [{'package': {'ecosystem': 'PyPI', 'name': name}, 'version': version}
                           for name, version in packages]}
    try:
        request = urllib.request.Request(API, data=json.dumps(payload).encode(),
                                         headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(request, timeout=120) as stream:
            results = json.load(stream)['results']
        if len(results) != len(packages):
            raise ValueError('Incomplete vulnerability response')
        report['findings'] = [dict(package=name, version=version, advisories=row['vulns'])
                              for (name, version), row in zip(packages, results) if row.get('vulns')]
        report['status'] = 'findings' if report['findings'] else 'passed'
    except (OSError, ValueError, KeyError) as error:
        report['error'] = str(error)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(f"Python advisory check: {report['status']} ({len(packages)} package versions)")
    raise SystemExit({'passed': 0, 'findings': 1, 'unavailable': 2}[report['status']])


if __name__ == '__main__':
    main()
