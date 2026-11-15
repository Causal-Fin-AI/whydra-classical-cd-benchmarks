"""Verify and archive only manifest-listed dataset files, with stable tar metadata."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import tarfile


def file_hash(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def safe_file(root, relative):
    relative = Path(relative)
    if relative.is_absolute() or '..' in relative.parts or '\\' in str(relative):
        raise ValueError('unsafe dataset path')
    path = root
    for part in relative.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError('dataset symlinks are not allowed')
    if root not in path.resolve().parents or not path.is_file():
        raise ValueError('dataset file is missing or outside its root')
    return path


class HashingReader:
    def __init__(self, stream):
        self.stream, self.digest = stream, hashlib.sha256()

    def read(self, size):
        block = self.stream.read(size)
        self.digest.update(block)
        return block


def package(root, output):
    root, output = Path(root).resolve(), Path(output).resolve()
    manifest_file = safe_file(root, 'manifest.json')
    manifest_bytes = manifest_file.read_bytes()
    manifest = json.loads(manifest_bytes)
    files = {'manifest.json': manifest_file}
    expected_hashes = {'manifest.json': hashlib.sha256(manifest_bytes).hexdigest()}
    for case in manifest['cases']:
        for name, expected in case['files'].items():
            if Path(name).name != name:
                raise ValueError('case filenames must not contain directories')
            relative = (Path(case['path']) / name).as_posix()
            if relative in files:
                raise ValueError('duplicate dataset path')
            path = safe_file(root, relative)
            if file_hash(path) != expected:
                raise ValueError(f'hash mismatch: {relative}')
            files[relative] = path
            expected_hashes[relative] = expected
    temporary = output.with_name(output.name + '.partial')
    if output.exists() or temporary.exists() or output.with_name(output.name + '.sha256').exists():
        raise ValueError('archive or checksum already exists; choose a new output')
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with temporary.open('xb') as raw:
            with gzip.GzipFile(filename='', mode='wb', fileobj=raw, compresslevel=1, mtime=0) as compressed:
                with tarfile.open(fileobj=compressed, mode='w|', format=tarfile.PAX_FORMAT) as archive:
                    for relative, path in sorted(files.items()):
                        info = tarfile.TarInfo('datasets/' + relative)
                        info.size, info.mode, info.mtime = path.stat().st_size, 0o444, 0
                        with path.open('rb') as stream:
                            reader = HashingReader(stream)
                            archive.addfile(info, reader)
                            if reader.digest.hexdigest() != expected_hashes[relative]:
                                raise ValueError(f'input changed while archiving: {relative}')
        temporary.replace(output)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    checksum = file_hash(output)
    output.with_name(output.name + '.sha256').write_text(f'{checksum}  {output.name}\n')
    return dict(archive=output.name, sha256=checksum, bytes=output.stat().st_size,
                files=len(files), cases=len(manifest['cases']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(package(args.data, args.output)))
