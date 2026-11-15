"""Small file and identity helpers shared by the synthetic benchmark scripts."""

import hashlib
import json
import os
from pathlib import Path


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def profile_hash(task):
    """Resource limits are part of the experiment, not just search parameters."""
    return digest({"parameters": task["parameters"], "limits": task["limits"]})


def file_hash(path):
    result = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def inside(root, relative):
    root = Path(root).resolve()
    if Path(relative).is_absolute():
        raise ValueError("Manifest paths must be relative.")
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Manifest path leaves its data directory.")
    return path


def source_identity(root):
    root = Path(root)
    files = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if any(part.startswith(".") or part in {"__pycache__", "vendor", "build", "dist", "results", "data", "venvs"}
               for part in relative.parts):
            continue
        if path.is_file() and (path.suffix in {".py", ".R", ".json", ".sh", ".txt", ".lock", ".toml", ".Makevars"}
                               or path.name == "Dockerfile"):
            files[relative.as_posix()] = file_hash(path)
    return digest(files)


def worker_environment(seed, temporary):
    # Pass runtime configuration, not the user's cloud/GitHub credentials.
    allowed = {"PATH", "HOME", "LANG", "LC_ALL", "SYSTEMROOT", "JAVA_HOME", "R_HOME",
               "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "BENCH_CONTAINER", "R_LIBS_USER", "R_LIBS_SITE"}
    env = {key: value for key, value in os.environ.items() if key in allowed}
    env.update(PYTHONHASHSEED=str(seed), PYTHONNOUSERSITE="1", PYTHONUNBUFFERED="1",
               OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1",
               BLIS_NUM_THREADS="1", VECLIB_MAXIMUM_THREADS="1", NUMEXPR_NUM_THREADS="1",
               CUDA_VISIBLE_DEVICES="", ANDREY_BACKEND="numpy",
               TMPDIR=str(temporary), TMP=str(temporary), TEMP=str(temporary),
               JOBLIB_TEMP_FOLDER=str(temporary), MPLCONFIGDIR=str(temporary / "matplotlib"))
    return env
