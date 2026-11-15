"""The environment bootstrap rejects damaged or unsafe build inputs."""
import hashlib
import importlib.util
import io
from pathlib import Path
import tarfile

import pytest

ENV = Path(__file__).resolve().parents[1] / 'env'


def module(name):
    spec = importlib.util.spec_from_file_location(name, ENV / f'{name}.py')
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.mark.parametrize('member', ['../escape', '/absolute', 'package/../../escape'])
def test_archive_cannot_escape(tmp_path, member):
    archive = tmp_path / 'source.tar.gz'
    with tarfile.open(archive, 'w:gz') as stream:
        info = tarfile.TarInfo(member)
        info.size = 1
        stream.addfile(info, io.BytesIO(b'x'))
    output = tmp_path / 'extract'
    output.mkdir()
    item = {'name': 'example', 'file': archive.name,
            'sha256': hashlib.sha256(archive.read_bytes()).hexdigest()}
    with pytest.raises(ValueError, match='Unsafe archive'):
        module('install').checked_archive(tmp_path, item, output)
    assert list(output.iterdir()) == []


def test_archive_hash_checked_before_extraction(tmp_path):
    (tmp_path / 'source.tar.gz').write_bytes(b'not an archive')
    item = {'name': 'example', 'file': 'source.tar.gz', 'sha256': '0' * 64}
    with pytest.raises(ValueError, match='Hash mismatch'):
        module('install').checked_archive(tmp_path, item, tmp_path / 'extract')


def test_missing_interpreter_is_failed_not_skipped(tmp_path):
    result = module('doctor').inspect(tmp_path, ['core'])
    assert result['core']['status'] == 'failed'


def test_wrong_python_version_fails(monkeypatch, tmp_path):
    doctor = module('doctor')
    (tmp_path / 'locks').mkdir()
    (tmp_path / 'versions.json').write_text('{"python":"3.12.12"}')
    (tmp_path / 'locks/core.txt').write_text('numpy==2.4.4 --hash=sha256:abc\n')
    monkeypatch.setattr(doctor, 'ROOT', tmp_path)
    result = doctor.verify_versions({'status': 'passed', 'stdout':
        '{"python":"3.13.0","packages":{"numpy":"2.4.4"}}'}, 'core')
    assert result['status'] == 'failed'
    assert result['version_mismatches'] == ['Python 3.13.0 != 3.12.12']


def test_lock_platform_filter():
    lock = module('lock')
    assert lock.compatible_wheel('numpy-2.4.4-cp312-cp312-manylinux_2_28_x86_64.whl')
    assert lock.compatible_wheel('psutil-7.2.2-cp36-abi3-macosx_11_0_arm64.whl')
    assert not lock.compatible_wheel('numpy-2.4.4-cp313-cp313-manylinux_2_28_x86_64.whl')
    assert not lock.compatible_wheel('numpy-2.4.4-cp312-cp312-win_amd64.whl')
