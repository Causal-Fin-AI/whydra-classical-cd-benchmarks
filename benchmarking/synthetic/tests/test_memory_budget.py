import json
import os
from pathlib import Path

import pytest

from monitor import datasphere_memory
from run import HERE, plan, resolve_memory


def hierarchy(root, fs, member, mount_root="/"):
    proc = root / "proc"
    (proc / "self").mkdir(parents=True)
    mount = root / "cgroup mount"
    mount.mkdir()
    controllers = "5:memory" if fs == "cgroup" else "0:"
    options = "rw,memory" if fs == "cgroup" else "rw"
    (proc / "self/cgroup").write_text(f"{controllers}:{member}\n")
    escaped = str(mount).replace(" ", r"\040")
    (proc / "self/mountinfo").write_text(f"30 20 0:27 {mount_root} {escaped} rw - {fs} cgroup {options}\n")
    return proc, mount


def test_v2_uses_lowest_parent_ceiling_and_floors_bytes(tmp_path):
    proc, mount = hierarchy(tmp_path, "cgroup2", "/job/work")
    child = mount / "job/work"
    child.mkdir(parents=True)
    (child / "memory.max").write_text("max")
    (child.parent / "memory.max").write_text("1009")
    (mount / "memory.max").write_text("8192")
    policy = datasphere_memory(physical_bytes=4096, proc=proc)
    assert (policy["physical_bytes"], policy["cgroup_limit_bytes"], policy["effective_bytes"],
            policy["memory_limit_bytes"]) == (4096, 1009, 1009, 807)


def test_namespace_relative_membership_matches_our_pid(tmp_path):
    proc, mount = hierarchy(tmp_path, "cgroup2", "/worker", mount_root="/host/tenant/abc")
    child = mount / "worker"
    child.mkdir()
    (child / "cgroup.procs").write_text(str(os.getpid()))
    (child / "memory.max").write_text("999")
    (mount / "memory.max").write_text("max")
    assert datasphere_memory(physical_bytes=10000, proc=proc)["memory_limit_bytes"] == 799
    (child / "cgroup.procs").write_text("999999")
    with pytest.raises(ValueError, match="locate"):
        datasphere_memory(physical_bytes=10000, proc=proc)


def test_v1_uses_inherited_limit_and_ignores_unlimited_sentinel(tmp_path):
    proc, mount = hierarchy(tmp_path, "cgroup", "/tenant/work", mount_root="/tenant")
    child = mount / "work"
    child.mkdir()
    for group in (mount, child):
        (group / "memory.limit_in_bytes").write_text("9223372036854771712")
    (mount / "memory.stat").write_text("cache 128\nhierarchical_memory_limit 5000\n")
    recorded = datasphere_memory(physical_bytes=8192, proc=proc)
    assert recorded["cgroup_limit_bytes"] == 5000 and recorded["memory_limit_bytes"] == 4000
    (mount / "memory.stat").write_text("hierarchical_memory_limit 9223372036854771712\n")
    recorded = datasphere_memory(physical_bytes=8192, proc=proc)
    assert recorded["cgroup_limit_bytes"] is None and recorded["memory_limit_bytes"] == 6553


def test_fraction_is_resolved_before_task_id_and_fixed_recipes_keep_identity(monkeypatch):
    config = json.loads((HERE / "configs/smoke.json").read_text())
    limits = {**config["limits"], "memory_fraction": .8}
    limits.pop("memory_bytes", None)
    fractional = dict(config, limits=limits)
    memory = {"memory_limit_bytes": 12345}
    monkeypatch.setattr("run.datasphere_memory", lambda: memory)
    manifest = {"cases": [dict(id="scaling_mixed_n10_seed0", nodes=["A", "B"], seed=0, family="mixed", suite="scaling")]}
    fixed = dict(config, limits={**config["limits"], "memory_bytes": 12345})
    fixed["limits"].pop("memory_fraction", None)
    assert resolve_memory(fixed) is fixed
    tasks = plan(fractional, manifest)[0]
    assert tasks == plan(fixed, manifest)[0]
    assert all(t["limits"]["memory_bytes"] == 12345 for t in tasks)
    assert fractional["limits"] == limits and "memory_bytes" not in limits
    memory["memory_limit_bytes"] += 1
    assert [t["id"] for t in plan(fractional, manifest)[0]] != [t["id"] for t in tasks]
    with pytest.raises(ValueError, match="Specify"):
        resolve_memory(dict(config, limits={**limits, "memory_bytes": 9}))


def test_large_instance_exceeds_old_ceiling_and_preserves_smaller_requested_limit(tmp_path):
    proc, mount = hierarchy(tmp_path, "cgroup2", "/")
    (mount / "memory.max").write_text(str(640 * 2**30))
    budget = datasphere_memory(physical_bytes=1024 * 2**30, proc=proc)["memory_limit_bytes"]
    assert budget == 512 * 2**30
    small = {"limits": {"memory_bytes": 2**30}}
    assert resolve_memory(small, budget) == small
    large = {"limits": {"memory_bytes": 700 * 2**30}}
    assert resolve_memory(large, budget)["limits"]["memory_bytes"] == budget
