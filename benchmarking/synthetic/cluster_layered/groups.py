"""Select named task groups without changing the underlying experiment identities."""

import fnmatch
import json
from pathlib import Path


def load_groups(path):
    document = json.loads(Path(path).read_text())
    if (not isinstance(document, dict) or set(document) - {"schema_version", "groups", "source"}
            or document.get("schema_version") != 1):
        raise ValueError("A groups file needs schema_version 1 and a groups object")
    groups = document.get("groups")
    if not isinstance(groups, dict) or not groups:
        raise ValueError("groups must be a nonempty object")
    for name, group in groups.items():
        if not isinstance(name, str) or not name or name == "all" or not isinstance(group, dict):
            raise ValueError("Group names must be nonempty strings; all is reserved")
        if set(group) - {"description", "pairs", "workers", "seeds", "datasets"}:
            raise ValueError(f"Unknown selector in group {name}")
        if "pairs" in group:
            pairs = group["pairs"]
            if not isinstance(pairs, list) or not pairs or any(
                not isinstance(pair, list) or len(pair) != 2 or
                any(not isinstance(value, str) or not value for value in pair) for pair in pairs
            ):
                raise ValueError(f"Group {name}: pairs must contain [library, algorithm] entries")
        for key, lower in (("workers", 1), ("seeds", 0)):
            values = group.get(key)
            if values is not None and (not isinstance(values, list) or not values or any(
                    type(value) is not int or value < lower for value in values)):
                raise ValueError(f"Group {name}: {key} must be a nonempty list of integers >= {lower}")
        patterns = group.get("datasets")
        if patterns is not None and (not isinstance(patterns, list) or not patterns or any(
                not isinstance(pattern, str) or not pattern for pattern in patterns)):
            raise ValueError(f"Group {name}: datasets must be nonempty glob patterns")
    return groups


def matches(task, group):
    return (("pairs" not in group or [task["library"], task["algorithm"]] in group["pairs"])
            and ("workers" not in group or task["n_jobs"] in group["workers"])
            and ("seeds" not in group or task["graph_seed"] in group["seeds"])
            and ("datasets" not in group or any(fnmatch.fnmatchcase(task["dataset_id"], pattern)
                                               for pattern in group["datasets"])))


def select_tasks(tasks, groups, names, *, workers=None, seed=None):
    """Union groups in requested order, de-duplicating overlapping task selections."""
    unknown = set(names) - set(groups) - {"all"}
    if unknown:
        raise ValueError(f"Unknown experiment groups: {sorted(unknown)}")
    available = [task for task in tasks
                 if (workers is None or task["n_jobs"] in workers)
                 and (seed is None or task["graph_seed"] == seed)]
    selected = {}
    for name in names:
        filters = [*groups.values(), {}] if name == "all" else [groups[name]]
        for group in filters:
            for task in available:
                if matches(task, group):
                    selected.setdefault(task["id"], task)
    if not selected:
        raise ValueError("The experiment group, workers and seed selectors match no tasks")
    return list(selected.values())
