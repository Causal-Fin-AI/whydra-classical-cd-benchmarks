"""Exercise prepared-instance and Slurm launch paths without executing any fits."""
import importlib.util
import json
import os
from pathlib import Path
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
