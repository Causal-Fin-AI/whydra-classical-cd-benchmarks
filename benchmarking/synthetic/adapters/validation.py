"""Small correctness probes, separate from timed algorithm calls."""


def dodiscover_ci_probe():
    """A CI answer must not change when the same named columns are reordered."""
    import numpy as np
    import pandas as pd
    from dodiscover.ci import FisherZCITest

    rng = np.random.default_rng(312)
    a = rng.normal(size=500)
    z = a + rng.normal(size=500)
    b = z + rng.normal(size=500)
    frame = pd.DataFrame({"A": a, "Z": z, "B": b})
    _, original = FisherZCITest().test(frame, {"A"}, {"B"}, {"Z"})
    _, reordered = FisherZCITest().test(frame[["A", "B", "Z"]], {"A"}, {"B"}, {"Z"})
    passed = bool(np.isclose(original, reordered, rtol=1e-10, atol=1e-12))
    return {"check": "ci_column_order_invariance", "passed": passed,
            "p_original": float(original), "p_reordered": float(reordered), "seed": 312,
            "rows": 500, "test": "A independent of B conditional on Z",
            "scope": "Untimed CI validation; no discovery algorithm is warmed up"}


if __name__ == "__main__":
    import json
    print(json.dumps(dodiscover_ci_probe(), indent=2))
