"""Exercise prepared-instance and Slurm launch paths without executing any fits."""
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import run as runner
from common import file_hash

spec = importlib.util.spec_from_file_location('layered_prepared_launch', HERE / 'launch.py')
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def executable(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\n' + body + '\n')
    path.chmod(0o755)


@pytest.mark.parametrize('mode', ['direct', 'slurm', 'slurm-positional-work'])
def test_prepared_instance_entry_points(tmp_path, monkeypatch, mode):
    work = tmp_path / 'prepared workspace'
    python = work / ('venvs/core/bin/python' if mode == 'slurm-positional-work' else 'custom python')
    executable(python, 'printf "%s\\n" "$@"')
    executable(tmp_path / 'srun', 'while [ "${1#--}" != "$1" ]; do shift; done\nexec "$@"')
    monkeypatch.setenv('PATH', str(tmp_path) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('WHYDRA_WORK', str(work))
    monkeypatch.setenv('WHYDRA_PYTHON', str(python))
    args = ['--image', 'site/worker:layered', '--output', str(tmp_path / 'persistent results')]
    if mode == 'direct':
        command = ['bash', HERE / 'run.sh', 'multi', '--seed', '2', *args]
    else:
        monkeypatch.setenv('SLURM_SUBMIT_DIR', str(HERE.parents[2]))
        monkeypatch.setenv('SLURM_ARRAY_TASK_ID', '2')
        monkeypatch.setenv('SLURM_CPUS_PER_TASK', '32')
        command = ['bash', HERE / 'cluster.sbatch', 'multi']
        if mode == 'slurm-positional-work':
            monkeypatch.delenv('WHYDRA_PYTHON')
            monkeypatch.delenv('WHYDRA_WORK')
            command.append(work)
        command.extend(args)
    forwarded = subprocess.check_output(command, text=True, cwd=tmp_path).splitlines()
    script = next(word for word in forwarded if word.endswith('/launch.py'))
    assert Path(script).name == 'launch.py'
    assert 'multi' in forwarded
    assert forwarded[forwarded.index('--seed') + 1] == '2'
    assert forwarded[forwarded.index('--image') + 1] == 'site/worker:layered'
    assert forwarded[forwarded.index('--output') + 1] == str(tmp_path / 'persistent results')


@pytest.mark.parametrize('overrides', [False, True])
def test_preinstalled_image_and_path_precedence(tmp_path, monkeypatch, overrides):
    # A user-supplied image must work even if there is no usable exported archive.
    (tmp_path / 'worker.id').write_text('stale receipt\n')
    monkeypatch.setenv('WHYDRA_WORK', str(tmp_path))
    for name, val in [('DATA', 'env data'), ('OUTPUT', 'env results')]:
        monkeypatch.setenv('WHYDRA_' + name, str(tmp_path / val))
    monkeypatch.setenv('WHYDRA_IMAGE', 'site/worker:configured')
    data, out = (tmp_path / 'cli data', tmp_path / 'cli results') if overrides else (
        tmp_path / 'env data', tmp_path / 'env results')
    image = 'site/worker:override' if overrides else 'site/worker:configured'
    data.mkdir()
    manifest = data / 'manifest.json'
    manifest.write_text(json.dumps({"cases": [
        {"id": f"topology_layered_n100_seed{i}", "seed": i, "suite": "topology", "family": "layered",
         "nodes": ["A", "B"]} for i in range(5)]}))
    monkeypatch.setattr(launcher, 'MANIFEST_SHA256', file_hash(manifest))
    monkeypatch.setattr(launcher.sys, 'platform', 'linux')
    monkeypatch.setattr(launcher.platform, 'machine', lambda: 'x86_64')
    monkeypatch.setattr(runner, 'docker_memory', lambda _: {'memory_limit_bytes': 200 * 2**30})
    docker_log = tmp_path / 'docker_calls'
    executable(tmp_path / 'docker', 'echo "$@" >> "$MOCK_DOCKER_LOG"\nprintf "{}\\n"')
    monkeypatch.setenv('MOCK_DOCKER_LOG', str(docker_log))
    monkeypatch.setenv('PATH', str(tmp_path) + os.pathsep + os.environ['PATH'])

    def stub_runner(command):
        assert Path(command[command.index('--data') + 1]) == data
        if '--dry-run' in command:
            return
        assert command[command.index('--image') + 1] == image
        folder = Path(command[command.index('--output') + 1])
        assert folder == out / 'multi/seed4'
        folder.mkdir(parents=True)
        (folder / 'progress.json').write_text(json.dumps({'state': 'completed', 'completed': 133, 'total': 133}))

    monkeypatch.setattr(runner, 'main', stub_runner)
    args = ['multi', '--seed', '4']
    if overrides:
        args.extend(['--data', str(data), '--output', str(out), '--image', image])
    launcher.main([*args, '--dry-run'])
    assert not docker_log.exists()
    assert not out.exists()
    launcher.main(args)
    assert 'load' not in docker_log.read_text()


def test_workspace_loads_archived_image_only_if_absent(tmp_path, monkeypatch):
    image = 'sha256:' + 'a' * 64
    archive = tmp_path / 'worker.tar.gz'
    calls = tmp_path / 'docker_calls'
    monkeypatch.setenv('MOCK_DOCKER_LOG', str(calls))
    monkeypatch.setenv('PATH', str(tmp_path) + os.pathsep + os.environ['PATH'])
    executable(tmp_path / 'docker', 'echo "$@" >> "$MOCK_DOCKER_LOG"\n'
               'if [ "$2" = inspect ]; then exit "$INSPECT_EXIT"; fi\n[ "$2" = load ]')
    assert launcher.load_prepared_image(tmp_path) == 'whydra-layered:cluster'
    assert not calls.exists()
    (tmp_path / 'worker.id').write_text(image + '\n')
    monkeypatch.setenv('INSPECT_EXIT', '0')
    assert launcher.load_prepared_image(tmp_path) == image
    assert 'load' not in calls.read_text()
    archive.touch()
    monkeypatch.setenv('INSPECT_EXIT', '1')
    assert launcher.load_prepared_image(tmp_path) == image
    assert f'image load --input {archive}' in calls.read_text().splitlines()


@pytest.fixture
def prepare_workspace(tmp_path, monkeypatch):
    """Run the actual preparation script against a tiny committed source tree."""
    repo = tmp_path / 'source repo'
    bench = repo / 'benchmarking/synthetic'
    here = bench / 'cluster_layered'
    here.mkdir(parents=True)
    (here / 'prepare.sh').write_text((HERE / 'prepare.sh').read_text())
    env = bench / 'env'
    (env / 'locks').mkdir(parents=True)
    (env / 'versions.json').write_text(json.dumps({'environments': ['core', 'whydra']}))
    (env / 'sources.json').write_text(json.dumps({'whydra': 'requested-release'}))
    for name in ['r-sources.json', 'pcalg.Makevars', 'uv.txt', 'install.py',
                 'locks/core.txt', 'locks/whydra.txt']:
        (env / name).write_text('pinned build input\n')
    (env / 'prepare_metrics.sh').write_text('exit 0\n')
    verifier = repo / 'studies/2026-11-classical-cpu/reproduce/verify_inputs.py'
    verifier.parent.mkdir(parents=True)
    verifier.write_text('pass\n')
    subprocess.run(['git', 'init', '-q', repo], check=True)
    subprocess.run(['git', '-C', repo, 'add', '.'], check=True)
    subprocess.run(['git', '-C', repo, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                    'commit', '-qm', 'fixture'], check=True)

    installed = tmp_path / 'frozen env'
    shutil.copytree(env, installed)
    work = tmp_path / 'prepared work'
    (work / 'datasets').mkdir(parents=True)
    (work / 'datasets/manifest.json').write_text('{}')
    python = work / 'venvs/core/bin/python'
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    archive = tmp_path / 'frozen.tar.gz'
    archive.touch()
    commands = tmp_path / 'commands'
    commands.mkdir()
    executable(commands / 'uv', 'echo "$@" >> "$MOCK_UV_LOG"')
    # Fixture inputs have no public-release checksums; retain real hashing for exports.
    executable(commands / 'sha256sum', 'if [ "$1" = -c ]; then cat >/dev/null; '
               'else exec /usr/bin/sha256sum "$@"; fi')
    docker = commands / 'docker'
    docker.write_text(f'#!{sys.executable}\n' + '''import json, os, subprocess, sys
from pathlib import Path
args = sys.argv[1:]
with open(os.environ['MOCK_DOCKER_LOG'], 'a') as stream:
    stream.write(json.dumps(args) + '\\n')
if args[:2] == ['image', 'inspect']:
    print('sha256:ae65a456131523301dce1c794604960c534a3d93a56495acf1a56124bf993cbd'
          if args[-1] == 'whydra-synthetic:yc80-v1' else 'sha256:' + 'b' * 64)
elif args[0] == 'run':
    mount = args[args.index('--mount') + 1]
    source = dict(part.split('=', 1) for part in mount.split(',') if '=' in part)['src']
    subprocess.run([sys.executable, '-', os.environ['MOCK_FROZEN_ENV'],
                    str(Path(source) / 'env')], check=True)
elif args[:2] == ['image', 'save']:
    print('fixture image')
''')
    docker.chmod(0o755)
    monkeypatch.setenv('PATH', str(commands) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('MOCK_FROZEN_ENV', str(installed))
    monkeypatch.setenv('MOCK_DOCKER_LOG', str(tmp_path / 'docker_calls'))
    monkeypatch.setenv('MOCK_UV_LOG', str(tmp_path / 'uv_calls'))
    return repo, here / 'prepare.sh', work, archive, installed


@pytest.mark.parametrize('dirty', ['modified', 'staged', 'untracked', 'verifier'])
def test_prepare_rejects_uncommitted_source_before_install(prepare_workspace, tmp_path, dirty):
    repo, script, work, archive, installed = prepare_workspace
    target = repo / ('studies/2026-11-classical-cpu/reproduce/verify_inputs.py'
                     if dirty == 'verifier' else 'benchmarking/synthetic/env/sources.json')
    if dirty == 'untracked':
        target = target.with_name('new_adapter.py')
    target.write_text('uncommitted change\n')
    if dirty == 'staged':
        subprocess.run(['git', '-C', repo, 'add', target], check=True)
    result = subprocess.run(['bash', script, work, archive], capture_output=True, text=True)
    assert result.returncode != 0
    assert 'Commit or remove local benchmark source changes' in result.stderr
    assert not (tmp_path / 'uv_calls').exists()
    assert not (tmp_path / 'docker_calls').exists()
    assert not (work / 'worker.id').exists()


@pytest.mark.parametrize('changed', [None, 'sources.json', 'locks/whydra.txt', 'missing-lock'])
def test_prepare_checks_frozen_environment_before_overlay(prepare_workspace, tmp_path, changed):
    repo, script, work, archive, installed = prepare_workspace
    if changed == 'missing-lock':
        (installed / 'locks/whydra.txt').unlink()
    elif changed:
        (installed / changed).write_text('previous-release\n')
    result = subprocess.run(['bash', script, work, archive], capture_output=True, text=True)
    calls = [json.loads(line) for line in (tmp_path / 'docker_calls').read_text().splitlines()]
    if changed:
        assert result.returncode != 0
        assert 'Frozen image environment differs' in result.stderr
        assert 'without FROZEN_IMAGE_TAR_GZ' in result.stderr
        assert not any(call[0] == 'build' or call[:2] == ['image', 'save'] for call in calls)
        assert not (work / 'worker.id').exists()
    else:
        assert result.returncode == 0, result.stderr
        assert any(call[0] == 'build' for call in calls)
        assert (work / 'worker.id').read_text().strip() == 'sha256:' + 'b' * 64
        assert (work / 'worker.tar.gz').is_file()
