"""Pinned py-tetrad/JAR baseline. One JVM per isolated fit, no warm-up."""

import hashlib
import importlib.util
import time
from pathlib import Path

from .conversion import save_native_edges, timed


def heap_limit_mib(budget):
    if budget < 256 * 1024**2:
        raise ValueError("Tetrad needs a memory budget of at least 256 MiB")
    # Leave 40% of the shared fit budget for the Python process and JVM native memory.
    return budget * 3 // (5 * 1024**2)


def execute(request, data, nodes, parameters):
    import jpype
    import jpype.imports  # Enables the Java module imports used by py-tetrad.
    import pandas as pd

    spec = importlib.util.find_spec("pytetrad")
    if spec is None or not spec.submodule_search_locations:
        raise ImportError("The pinned pytetrad package is missing")
    jars = list(Path(next(iter(spec.submodule_search_locations))).glob("resources/*.jar"))
    if len(jars) != 1:
        raise RuntimeError("Expected exactly one pinned Tetrad JAR")
    jar = jars[0]
    budget = int(request.get("limits", {}).get("memory_bytes", 4 * 1024**3))
    heap_mb = heap_limit_mib(budget)
    jvm_start = time.perf_counter()
    if jpype.isJVMStarted():
        raise RuntimeError("Tetrad benchmark requires a fresh JVM for each setting")
    jobs = request["n_jobs"]
    # Keep the JVM common pool usable. A zero-sized common pool can stall Tetrad.
    jpype.startJVM(jpype.getDefaultJVMPath(), f"-Xmx{heap_mb}m", f"-XX:ActiveProcessorCount={jobs}",
                   f"-Djava.util.concurrent.ForkJoinPool.common.parallelism={jobs}",
                   classpath=[str(jar)], convertStrings=True)
    startup_seconds = time.perf_counter() - jvm_start
    from pytetrad.tools.TetradSearch import TetradSearch
    from edu.cmu.tetrad.util import RandomUtil
    from edu.cmu.tetrad.util import Params

    RandomUtil.getInstance().setSeed(request["seed"])
    algorithm = request["algorithm"]
    depth = -1 if parameters["max_cond_vars"] is None else parameters["max_cond_vars"]
    options = {"depth": depth}
    if algorithm == "PC":
        # Verified Java mapping: 1=separating sets, 2=conservative, 3=max-P.
        options.update(stable_fas=True, allow_bidirected=False, collider_orientation_style=1)
    else:
        options.update(max_disc_path_length=parameters.get("max_path_length") or -1,
                       complete_rule_set_used=True)
        if algorithm != "GFCI":
            options["stable_fas"] = True

    def fit():
        search = TetradSearch(pd.DataFrame(data.copy(), columns=nodes))
        search.use_fisher_z(alpha=parameters["alpha"], singularity_lambda=0.0)
        if algorithm == "GFCI":
            search.params.set(Params.NUM_THREADS, jpype.JInt(jobs))
            search.use_sem_bic(penalty_discount=parameters.get("penalty_discount", 1.0),
                               structurePrior=0, sem_bic_rule=1, singularity_lambda=0.0)
        getattr(search, f"run_{algorithm.lower()}")(**options)
        return search.java

    def fit_in_pool():
        # Fas uses parallelStream. Start it on a pool worker so the search and stream share
        # exactly this worker pool, including the one-worker baseline.
        pool = jpype.JClass("java.util.concurrent.ForkJoinPool")(jobs)
        callable_class = jpype.JClass("java.util.concurrent.Callable")
        task = jpype.JObject(jpype.JProxy(callable_class, dict(call=fit)), callable_class)
        try:
            return pool.submit(task).get()
        finally:
            pool.shutdown()

    native, measurement = timed(fit_in_pool)
    found_nodes = {str(node.getName()) for node in native.getNodes()}
    edges = []
    for edge in native.getEdges():
        marks = (str(edge.getEndpoint1()).lower(), str(edge.getEndpoint2()).lower())
        edges.append({"source": str(edge.getNode1().getName()), "target": str(edge.getNode2().getName()),
                      "source_endpoint": marks[0], "target_endpoint": marks[1]})
    save_native_edges(request, sorted(found_nodes), edges, measurement, "Tetrad Java edge endpoints")
    if found_nodes != set(nodes):
        raise ValueError("Tetrad graph labels differ from the input labels")
    if any(e[k] not in {"tail", "arrow", "circle"} for e in edges for k in ("source_endpoint", "target_endpoint")):
        raise ValueError("Unsupported Tetrad endpoint")
    graph = {"nodes": nodes, "edges": edges, "kind": "cpdag" if algorithm == "PC" else "pag"}
    return {**measurement, "graph": graph,
            "details": {"resolved_options": options, "jvm_startup_seconds": startup_seconds,
                        "jvm_active_processors": jpype.JClass("java.lang.Runtime").getRuntime().availableProcessors(),
                        "search_pool_parallelism": jobs, "gfci_num_threads": jobs if algorithm == "GFCI" else None,
                        "java_version": str(jpype.JClass("java.lang.System").getProperty("java.version")),
                        "jar_sha256": hashlib.sha256(jar.read_bytes()).hexdigest(), "heap_mb": heap_mb,
                        "sem_bic_penalty_discount": parameters.get("penalty_discount", 1.0) if algorithm == "GFCI" else None}}
