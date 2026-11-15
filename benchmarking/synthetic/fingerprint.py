"""Describe a native worker environment without importing the search algorithms."""

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import platform
from pathlib import Path

MODULES = {"whydra": "whydra", "causal-learn": "causallearn", "pgmpy": "pgmpy", "gcastle": "castle",
           "dodiscover": "dodiscover", "andrey": "andrey", "bnlearn-python": "bnlearn", "tetrad": "pytetrad"}


def fingerprint(library):
    files = {}
    spec = importlib.util.find_spec(MODULES[library])
    if spec and spec.origin:
        root = Path(spec.origin).parent
        for path in sorted(root.rglob("*")):
            if path.is_file() and path.suffix in {".py", ".jar", ".so", ".dylib"}:
                with path.open("rb") as stream:
                    files[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(python=platform.python_version(), implementation=platform.python_implementation(),
                packages={d.metadata["Name"]: d.version for d in importlib.metadata.distributions()}, files=files,
                scope="Package versions, algorithm sources and bundled binaries; server runs use an immutable Docker image.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("library", choices=list(MODULES))
    print(json.dumps(fingerprint(parser.parse_args().library), sort_keys=True))
