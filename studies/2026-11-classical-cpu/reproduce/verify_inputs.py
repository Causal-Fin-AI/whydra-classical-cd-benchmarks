"""Verify the seven frozen scientific inputs per graph in a generated dataset pack."""
import argparse
import hashlib
import json
from pathlib import Path


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(pack, reference):
    cases = json.loads((pack / "manifest.json").read_bytes())["cases"]
    observed = [item["id"] for item in cases]
    matches = [ref for ref in reference if ref["id"] in observed]
    families = {(ref["family"], ref["variables"]) for ref in matches}
    if len(families) != 1 or len(set(observed)) != len(observed):
        raise ValueError(f"{pack}: expected one dataset family and size")
    expected = [ref for ref in reference if (ref["family"], ref["variables"]) in families]
    if {ref["id"] for ref in expected} != set(observed):
        raise ValueError(f"{pack}: case IDs differ from the frozen five-graph pack")
    for ref in expected:
        case = pack / "cases" / ref["id"]
        for name, digest in ref["files_sha256"].items():
            if sha256(case / name) != digest:
                raise ValueError(f"{ref['id']}/{name}: SHA-256 differs from the frozen input")
    return len(expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packs", type=Path, nargs="+", help="Directories containing manifest.json and cases/")
    args = parser.parse_args()
    reference = json.loads((Path(__file__).resolve().parents[1] / "design/input-checksums.json").read_bytes())
    for pack in args.packs:
        print(f"{pack}: {verify(pack, reference)} input graphs verified")


if __name__ == "__main__":
    main()
