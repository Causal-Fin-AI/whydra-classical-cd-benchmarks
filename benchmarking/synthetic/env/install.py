"""Install isolated, locked worker environments from prepared source archives."""
import argparse
import hashlib
import json
import os
import platform
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent


def checked_archive(assets, item, destination):
    archive = assets / item['file']
    with archive.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != item['sha256']:
            raise ValueError(f'Hash mismatch: {archive.name}')
    with tarfile.open(archive) as stream:
        members = stream.getmembers()
        for member in members:
            path = PurePosixPath(member.name)
            if path.is_absolute() or Path(member.name).is_absolute() or '..' in path.parts or member.issym() or member.islnk():
                raise ValueError(f'Unsafe archive member: {member.name}')
        # Whydra's source archive also contains old benchmark datasets. Do not install them.
        if item['name'] == 'whydra':
            build_inputs = {'whydra', 'pyproject.toml', 'setup.py', 'MANIFEST.in', 'README.md',
                            'LICENSE', 'THIRD_PARTY_LICENSES'}
            members = [m for m in members if len(Path(m.name).parts) == 1 or Path(m.name).parts[1] in build_inputs]
        stream.extractall(destination, members=members, filter='data')
    roots = list(destination.iterdir())
    if len(roots) != 1 or not roots[0].is_dir():
        raise ValueError('Source archive must have exactly one root directory')
    return roots[0]


def install_python(name, args, versions, packages):
    environment = args.prefix / name
    if environment.exists():
        raise ValueError(f'Refusing to overwrite environment: {environment}')
    subprocess.run(['uv', 'venv', '--python', versions['python'], str(environment)], check=True)
    python = environment / 'bin/python'
    # Bootstrap build tools from the same hash lock, then prevent implicit build dependency downloads.
    lock_name = versions.get('platform_locks', {}).get(name, {}).get(platform.system(), name)
    lock = ROOT / 'locks' / f'{lock_name}.txt'
    build_lines = [line for line in lock.read_text().splitlines() if line.startswith(('setuptools==', 'wheel==', 'packaging=='))]
    with tempfile.TemporaryDirectory() as temp:
        build = Path(temp) / 'build.txt'
        build.write_text('\n'.join(build_lines) + '\n')
        subprocess.run(['uv', 'pip', 'install', '--python', str(python), '--require-hashes', '-r', str(build)], check=True)
    subprocess.run(['uv', 'pip', 'install', '--python', str(python), '--require-hashes',
                    '--no-build-isolation', '-r', str(lock)], check=True)
    for source in versions['source_packages'].get(name, []):
        with tempfile.TemporaryDirectory() as temp:
            checkout = checked_archive(args.assets, packages[source], Path(temp))
            build_env = os.environ.copy()
            if source == 'whydra':
                build_env['WHYDRA_BUILD_NATIVE'] = 'required'
                # This is a CPU benchmark even on a host with CUDA installed.
                build_env['WHYDRA_BUILD_CUDA'] = '0'
            subprocess.run(['uv', 'pip', 'install', '--python', str(python), '--no-deps',
                            '--no-build-isolation', str(checkout)], env=build_env, check=True)
    subprocess.run(['uv', 'pip', 'check', '--python', str(python)], check=True)
    freeze = subprocess.check_output(['uv', 'pip', 'freeze', '--python', str(python)], text=True)
    (environment / 'installed.txt').write_text(freeze)


def install_r(args):
    if not shutil.which('R'):
        raise RuntimeError('R is missing; use the Docker image or install the pinned R version')
    version = subprocess.check_output(['Rscript', '--vanilla', '-e', 'cat(as.character(getRversion()))'], text=True)
    spec = json.loads((ROOT / 'r-sources.json').read_text())
    if version.strip() != spec['r']:
        raise ValueError(f"R {spec['r']} required; found {version.strip()}")
    args.r_library.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, R_LIBS_USER=str(args.r_library), MAKEFLAGS='-j2')
    for item in spec['packages']:
        archive = args.assets / item['file']
        with archive.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != item['sha256']:
                raise ValueError(f'Hash mismatch: {archive.name}')
        package_env = dict(env)
        if item['name'] == 'pcalg':
            package_env['R_MAKEVARS_USER'] = str(ROOT / 'pcalg.Makevars')
        subprocess.run(['R', 'CMD', 'INSTALL', '--library=' + str(args.r_library), str(archive)], env=package_env, check=True)
        if item['name'] == 'pcalg':
            library = args.r_library / 'pcalg' / 'libs' / 'pcalg.so'
            command = ['otool', '-L'] if platform.system() == 'Darwin' else ['ldd']
            linkage = subprocess.check_output([*command, str(library)], text=True)
            if not any(name in linkage for name in ('libgomp', 'libomp', 'libiomp')):
                raise RuntimeError('pcalg was built without an OpenMP runtime; parallel settings are invalid')
            receipt = dict(package_version=item['version'], source_sha256=item['sha256'],
                           makevars=(ROOT / 'pcalg.Makevars').read_text(), linkage=linkage)
            (args.r_library / 'pcalg-openmp.json').write_text(json.dumps(receipt, indent=2) + '\n')
    subprocess.run(['Rscript', '--vanilla', '-e',
                    'library(pcalg);library(ParallelPC); library(bnlearn); library(jsonlite); write.csv(installed.packages()[,c("Package","Version")],stdout(),row.names=FALSE)'],
                   env=env, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, required=True)
    parser.add_argument('--prefix', type=Path, required=True)
    parser.add_argument('--r-library', type=Path)
    parser.add_argument('--only', nargs='+')
    args = parser.parse_args()
    versions = json.loads((ROOT / 'versions.json').read_text())
    names = args.only or versions['environments'] + ['r']
    if set(names) - set(versions['environments']) - {'r'}:
        parser.error('Unknown environment')
    if 'r' in names and args.r_library is None:
        parser.error('--r-library is required when installing R packages')
    packages = {p['name']: p for p in json.loads((ROOT / 'sources.json').read_text())['packages']}
    args.prefix.mkdir(parents=True, exist_ok=True)
    for name in names:
        install_r(args) if name == 'r' else install_python(name, args, versions, packages)


if __name__ == '__main__':
    main()
