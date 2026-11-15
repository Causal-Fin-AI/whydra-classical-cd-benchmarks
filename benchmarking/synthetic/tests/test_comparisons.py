from comparisons import paired_comparisons


def pair(*, peer="pgmpy", cap=None, baseline_cap=None, status="ok", peer_limits=80):
    tasks, rows = {}, []
    for library, limit, depth in (("whydra", 80, baseline_cap), (peer, peer_limits, cap)):
        tasks[library] = dict(algorithm="PC", dataset_id="case", seed=1, n_jobs=1,
                              limits={"cpu_budget": limit}, parameters=dict(ci_test="fisherz", max_cond_vars=depth))
        rows.append(dict(id=library, library=library, algorithm="PC", dataset_id="case", seed=1, n_jobs=1,
                         status=status if library == peer else "ok", accuracy_status="ok", scientific_valid=True,
                         matches_one_worker=True, fit_seconds=2 if library == peer else 1, total_seconds=3,
                         skeleton_f1=.8, endpoint_shd=1))
    return next(paired_comparisons(rows, tasks))


def test_equal_data_test_depth_and_budget_are_required_for_a_ratio():
    assert pair()["peer_over_whydra_fit"] == 2
    assert pair(cap=5)["peer_over_whydra_fit"] is None
    assert pair(peer_limits=16)["peer_over_whydra_fit"] is None
    assert pair(status="timeout")["peer_over_whydra_fit"] is None
    assert pair(peer="dodiscover")["peer_over_whydra_fit"] is None


def test_python_bnlearn_compares_only_public_api_time_with_depth_five_reference():
    paired = pair(peer="bnlearn-python", cap=5, baseline_cap=5)
    assert paired["peer_over_whydra_fit"] is None
    assert paired["peer_over_whydra_total"] == 1
    assert paired["whydra_id"] == "whydra"
