import hashlib
import json
from pathlib import Path
import sys
import tarfile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from package_data import package


def collection(tmp_path):
    root = tmp_path / 'datasets'
    case = root / 'cases' / 'tiny'
    case.mkdir(parents=True)
    data = b'harmless fixture\n'
    (case / 'data.csv').write_bytes(data)
    manifest = {'cases': [{'path': 'cases/tiny', 'files': {'data.csv': hashlib.sha256(data).hexdigest()}}]}
    (root / 'manifest.json').write_text(json.dumps(manifest))
    return root


def test_archive_is_deterministic_and_lists_only_verified_files(tmp_path):
    root = collection(tmp_path)
    (root / 'unlisted-secret.txt').write_text('not included')
    a, b = tmp_path / 'a.tar.gz', tmp_path / 'b.tar.gz'
    assert package(root, a)['sha256'] == package(root, b)['sha256']
    with tarfile.open(a) as tar:
        assert tar.getnames() == ['datasets/cases/tiny/data.csv', 'datasets/manifest.json']
        assert all(m.isfile() and m.mtime == 0 and m.uid == 0 and m.mode == 0o444 for m in tar)


@pytest.mark.parametrize('unsafe', ['/tmp/outside', '../outside'])
def test_unsafe_paths_rejected(tmp_path, unsafe):
    root = collection(tmp_path)
    manifest = json.loads((root / 'manifest.json').read_text())
    manifest['cases'][0]['path'] = unsafe
    (root / 'manifest.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError):
        package(root, tmp_path / 'out.tar.gz')


def test_symlinks_and_modified_inputs_rejected(tmp_path):
    root = collection(tmp_path)
    data = root / 'cases/tiny/data.csv'
    data.write_text('changed')
    with pytest.raises(ValueError, match='hash'):
        package(root, tmp_path / 'out.tar.gz')
    data.unlink()
    data.symlink_to(root / 'manifest.json')
    with pytest.raises(ValueError, match='symlink'):
        package(root, tmp_path / 'out.tar.gz')
