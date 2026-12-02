"""Run one fit; all failures become a result rather than an incomplete CSV row."""

import argparse
import contextlib
import importlib.metadata
import json
import random
import resource
import time
import traceback

from common import atomic_json


def execute(request):
    import numpy as np
    from threadpoolctl import threadpool_info, threadpool_limits
    from adapters import run
    from graphs import canonical_graph, graph_hash

    random.seed(request["seed"])
    np.random.seed(request["seed"])
    started = time.time()
    with threadpool_limits(limits=1):
        result = run(request)
        result["threadpools"] = threadpool_info()
    result.update(started_at_unix=started, finished_at_unix=time.time())
    if result.setdefault("status", "ok") == "ok":
        try:
            result["graph"] = canonical_graph(result["graph"])
            result["graph_hash"] = graph_hash(result["graph"])
        except (ValueError, KeyError, TypeError) as error:
            result.update(status="invalid_graph", stage="graph_validation", error=str(error))
    result["packages"] = {dist.metadata["Name"]: dist.version for dist in importlib.metadata.distributions()}
    for name, who in (("parent", resource.RUSAGE_SELF), ("reaped_children", resource.RUSAGE_CHILDREN)):
        usage = resource.getrusage(who)
        result[name + "_cpu_seconds"] = usage.ru_utime + usage.ru_stime
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        with open(args.request) as stream:
            request = json.load(stream)
        with contextlib.redirect_stdout(__import__("sys").stderr):
            result = execute(request)
    except ImportError as error:
        result = dict(status="missing_dependency", error=str(error))
    except Exception as error:
        traceback.print_exc()
        result = dict(status="unsupported" if type(error).__name__ == "UnsupportedConfiguration" else "failed",
                      error=f"{type(error).__name__}: {error}")
    atomic_json(args.output, result)


if __name__ == "__main__":
    main()
