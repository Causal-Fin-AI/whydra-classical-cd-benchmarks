"""Sample the complete worker tree and preserve the measurement scope."""

import csv
import gzip
import hashlib
import json
import stat
import os
import platform
import re
import subprocess
import time
from pathlib import Path

import psutil


CGROUP_ROOT = Path("/sys/fs/cgroup")


def _mount_path(value):
    # mountinfo escapes spaces, tabs, newlines and backslashes with octal codes.
    return Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), value))


def _is_current_group(folder):
    # A mount root can be host-relative while /proc/self/cgroup is namespace-relative.
    for name in ("cgroup.procs", "cgroup.threads", "tasks"):
        try:
            with (folder / name).open() as stream:
                if any(line.strip() == str(os.getpid()) for line in stream):
                    return True
        except FileNotFoundError:
            continue
    return False


def _cgroup_capacity(proc):
    member = {}
    for line in (proc / "self/cgroup").read_text().splitlines():
        ident, controllers, path = line.split(":", 2)
        if ident == "0" and not controllers:
            member["cgroup2"] = Path(path)
        if "memory" in controllers.split(","):
            member["cgroup"] = Path(path)
    mounts = {}
    for line in (proc / "self/mountinfo").read_text().splitlines():
        fields, fs = line.split(" - ", 1)
        kind, _, options = fs.split()[:3]
        if kind not in member or (kind == "cgroup" and "memory" not in options.split(",")):
            continue
        root, mount = map(_mount_path, fields.split()[3:5])
        mounts.setdefault(kind, []).append((root, mount))
    seen, observations = set(), []
    for kind, entries in mounts.items():
        canonical = [(root, mount) for root, mount in entries
                     if mount == CGROUP_ROOT or mount.is_relative_to(CGROUP_ROOT)]
        canonical.sort(key=lambda entry: len(entry[1].parts))
        others = [entry for entry in entries if entry not in canonical]
        for root, mount in [*canonical, *others]:
            path = member[kind]
            if not path.is_absolute() or ".." in path.parts or ".." in root.parts:
                raise ValueError("Cannot resolve current memory cgroup")
            if path.is_relative_to(root):
                group = mount / path.relative_to(root)
                if not group.is_dir():
                    continue
            else:
                group = mount / path.relative_to("/")
                if not group.is_dir() or not _is_current_group(group):
                    continue  # An unrelated bind-mounted subtree is not our cgroup.
            seen.add(kind)
            limit_file = "memory.max" if kind == "cgroup2" else "memory.limit_in_bytes"
            while True:
                counter = group / limit_file
                try:
                    value = counter.read_text().strip()
                except FileNotFoundError:
                    value = None  # The v2 hierarchy root has no memory.max.
                if value is not None:
                    limit = _memory_limit(value, kind)
                    observations.append(dict(controller=kind, file=str(counter), limit_bytes=limit))
                if kind == "cgroup":
                    # v1 exposes inherited limits even above a namespace's mount root.
                    stats = group / "memory.stat"
                    try:
                        lines = stats.read_text().splitlines()
                    except FileNotFoundError:
                        lines = []
                    for key, number in (line.split() for line in lines):
                        if key == "hierarchical_memory_limit":
                            observations.append(dict(controller=kind, file=str(stats), limit_bytes=_memory_limit(number, kind)))
                if group == mount:
                    break
                group = group.parent
            if (root, mount) in canonical:
                # An embedded Docker overlay can expose a second copy of the
                # same cgroup filesystem. Once the current canonical hierarchy
                # resolves, it is authoritative; do not traverse unrelated or
                # root-only rootfs copies. Permission errors here still fail closed.
                break
    if "cgroup" in member and "cgroup" not in seen or "cgroup2" in member and not seen:
        raise ValueError("Cannot locate the current memory cgroup in the mounted hierarchies")
    return observations


def _memory_limit(value, kind):
    if value == "max" and kind == "cgroup2":
        return None
    number = int(value)
    if number < 0:
        raise ValueError("Invalid kernel cgroup memory limit")
    # The v1 kernel represents no limit with a page-rounded signed LONG_MAX.
    return None if kind == "cgroup" and number >= 2**60 else number


def datasphere_memory(*, physical_bytes=None, proc=Path("/proc")):
    """Use physical RAM and each visible hard cgroup limit. Free RAM fluctuates during a fit."""
    physical = psutil.virtual_memory().total if physical_bytes is None else physical_bytes
    if physical <= 0:
        raise ValueError("Cannot determine physical RAM")
    counters = _cgroup_capacity(proc) if platform.system() == "Linux" or (proc / "self/cgroup").exists() else []
    limits = [row["limit_bytes"] for row in counters if row["limit_bytes"] is not None]
    ceiling = min(limits, default=None)
    effective = min([physical, *limits])
    budget = effective * 4 // 5
    if budget <= 0:
        raise ValueError("The job has no usable worker RAM")
    return dict(physical_bytes=physical, cgroup_limit_bytes=ceiling, effective_bytes=effective,
                reserve_percent=20, memory_limit_bytes=budget, cgroup_counters=counters)


def _memory_identity(proc):
    # Unrelated mounts can change while the job runs. Cgroup membership and
    # the inherited mount namespace identify this allocation without hashing
    # the complete, mutable mount table or traversing any cgroup directory.
    namespace = (proc / "self/ns/mnt").stat()
    return dict(cgroup_sha256=hashlib.sha256((proc / "self/cgroup").read_bytes()).hexdigest(),
                mount_namespace=dict(device=namespace.st_dev, inode=namespace.st_ino))


def write_memory_policy(path, policy, *, proc=Path("/proc")):
    """Publish the privileged parent's measured policy before dropping worker UID."""
    if os.geteuid() != 0:
        raise ValueError("Only the privileged DataSphere parent may issue a RAM policy")
    from common import atomic_json
    evidence = dict(schema=1, issuer_uid=0, identity=_memory_identity(proc), policy=policy)
    atomic_json(path, evidence)
    Path(path).chmod(0o444)
    return evidence


def load_memory_policy(path, *, proc=Path("/proc"), physical_bytes=None):
    """Verify a parent handoff without probing paths inaccessible to its child."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "r") as stream:
        metadata = os.fstat(stream.fileno())
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_mode & 0o022:
            raise ValueError("RAM evidence must be a root-owned, non-writable regular file")
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError("RAM evidence exceeds 64 KiB")
    evidence = json.loads(data)
    if evidence.get("schema") != 1 or evidence.get("issuer_uid") != 0 or evidence.get("identity") != _memory_identity(proc):
        raise ValueError("RAM evidence differs from the current cgroup identity")
    policy = evidence["policy"]
    for key in ("physical_bytes", "effective_bytes", "memory_limit_bytes"):
        if type(policy.get(key)) is not int or policy[key] <= 0:
            raise ValueError("RAM policy capacities must be positive integer bytes")
    physical = psutil.virtual_memory().total if physical_bytes is None else physical_bytes
    limits = [row["limit_bytes"] for row in policy["cgroup_counters"] if row["limit_bytes"] is not None]
    if any(type(limit) is not int or limit <= 0 for limit in limits):
        raise ValueError("Invalid parent cgroup memory counter")
    ceiling = min(limits, default=None)
    effective = min([policy["physical_bytes"], *limits])
    if (policy["physical_bytes"] != physical or policy.get("cgroup_limit_bytes") != ceiling
            or policy["effective_bytes"] != effective or policy.get("reserve_percent") != 20
            or policy["memory_limit_bytes"] != effective * 4 // 5):
        raise ValueError("RAM evidence is not 80% of the current effective instance capacity")
    return policy


def system_info(runtime=None):
    cpu = {}
    path = Path("/proc/cpuinfo")
    if path.exists():
        for line in path.read_text().splitlines():
            if ":" in line:
                key, value = [part.strip() for part in line.split(":", 1)]
                if key in {"model name", "vendor_id", "cpu family", "model", "stepping", "flags", "microcode"}:
                    cpu.setdefault(key, value)
    errors = {}
    def collect(name, function):
        try:
            return function()
        except (OSError, psutil.Error) as error:
            errors[name] = str(error)
            return None
    if not cpu and platform.system() == "Darwin":
        try:
            cpu["model name"] = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"],
                                                        text=True, stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.CalledProcessError) as error:
            errors["cpu_model"] = str(error)
    affinity = collect("affinity", lambda: psutil.Process().cpu_affinity()) if hasattr(psutil.Process(), "cpu_affinity") else None
    return dict(platform=platform.platform(), machine=platform.machine(), python=platform.python_version(),
                logical_cpus=collect("logical_cpus", psutil.cpu_count),
                physical_cores=collect("physical_cores", lambda: psutil.cpu_count(logical=False)),
                affinity=affinity, cpu=cpu, ram_bytes=collect("ram_bytes", lambda: psutil.virtual_memory().total),
                swap_bytes=collect("swap_bytes", lambda: psutil.swap_memory().total), cgroup=cgroup_snapshot(runtime),
                numerical_threads_per_worker=1, collection_errors=errors)


def cgroup_snapshot(runtime=None):
    """Container cgroup v2; never describe a host-wide counter as one fit's usage."""
    if runtime == "datasphere":
        return {"scope": "unavailable per fit (shared DataSphere job)"}
    if os.environ.get("BENCH_CONTAINER") != "1":
        return {"scope": "unavailable (not an isolated benchmark container)"}
    root = Path("/sys/fs/cgroup")
    result = {"scope": "whole isolated experiment container"}
    for name in ("memory.current", "memory.peak", "memory.max", "memory.swap.current", "memory.events",
                 "cpu.max", "cpu.stat", "cpuset.cpus.effective", "pids.current", "pids.max"):
        try:
            result[name] = (root / name).read_text().strip()
        except OSError:
            result[name] = None
    return result


class Monitor:
    def __init__(self, pid, output, interval, runtime=None):
        self.root = psutil.Process(pid)
        self.group = pid  # The supervisor starts each worker in its own session.
        self.runtime = runtime
        self.output = Path(output)
        self.interval = interval
        self.process_file = gzip.open(self.output / "processes.csv.gz", "wt", newline="")
        self.process_writer = csv.DictWriter(self.process_file, fieldnames=[
            "unix_time", "pid", "ppid", "created_at", "threads", "user_cpu_seconds", "system_cpu_seconds",
            "rss_bytes", "pss_bytes", "uss_bytes", "read_bytes", "write_bytes", "voluntary_switches",
            "involuntary_switches"])
        self.process_writer.writeheader()
        self.system_file = (self.output / "system.csv").open("w", newline="")
        self.system_writer = csv.DictWriter(self.system_file, fieldnames=[
            "unix_time", "cpu_percent", "available_ram_bytes", "swap_used_bytes", "disk_free_bytes",
            "tree_rss_bytes", "tree_pss_bytes", "processes", "threads", "cgroup_memory_bytes"])
        self.system_writer.writeheader()
        self.cpu = {}
        self.peak = dict(rss_bytes=0, pss_bytes=None, uss_bytes=None, processes=0, threads=0)
        self.samples = self.denied = 0
        self.collection_errors = {}
        self.known = {}
        psutil.cpu_percent(None)

    def sample(self):
        now = time.time()
        processes = {}
        # R PSOCK workers can be reparented to PID 1. They still belong to this
        # process group, so a descendants-only walk misses their RAM and CPU.
        for pid in psutil.pids():
            try:
                if os.getpgid(pid) == self.group:
                    process = psutil.Process(pid)
                    processes[pid, process.create_time()] = process
            except (ProcessLookupError, PermissionError, psutil.NoSuchProcess):
                continue
        try:
            for process in [self.root, *self.root.children(recursive=True)]:
                processes[process.pid, process.create_time()] = process
        except psutil.NoSuchProcess:
            pass
        for key, process in self.known.items():
            if process.is_running():
                processes[key] = process
        rss = count = threads = 0
        pss_values, uss_values = [], []
        for process in processes.values():
            try:
                with process.oneshot():
                    created = process.create_time()
                    cpu = process.cpu_times()
                    memory = process.memory_info()
                    row = dict(unix_time=now, pid=process.pid, ppid=process.ppid(), created_at=created,
                               threads=process.num_threads(), user_cpu_seconds=cpu.user, system_cpu_seconds=cpu.system,
                               rss_bytes=memory.rss)
                    try:
                        switches = process.num_ctx_switches()
                        row.update(voluntary_switches=switches.voluntary, involuntary_switches=switches.involuntary)
                    except (psutil.AccessDenied, psutil.NoSuchProcess):
                        self.denied += 1
                        self.collection_errors["context_switches"] = "Unavailable for one or more process samples"
                    try:
                        full = process.memory_full_info()
                        for name in ("pss", "uss"):
                            value = getattr(full, name, None)
                            row[name + "_bytes"] = value
                        if row.get("pss_bytes") is not None:
                            pss_values.append(row["pss_bytes"])
                        if row.get("uss_bytes") is not None:
                            uss_values.append(row["uss_bytes"])
                    except psutil.AccessDenied:
                        self.denied += 1
                    if hasattr(process, "io_counters"):
                        try:
                            io = process.io_counters()
                            row.update(read_bytes=io.read_bytes, write_bytes=io.write_bytes)
                        except (psutil.AccessDenied, psutil.NoSuchProcess):
                            self.denied += 1
                            self.collection_errors["io_counters"] = "Unavailable for one or more process samples"
                self.cpu[process.pid, created] = cpu.user + cpu.system
                self.known[process.pid, created] = process
                self.process_writer.writerow(row)
                rss += row["rss_bytes"]
                threads += row["threads"]
                count += 1
            except psutil.NoSuchProcess:
                continue
            except psutil.AccessDenied:
                raise RuntimeError("Cannot monitor a worker's required CPU/RSS counters; ending this fit.")
        pss = sum(pss_values) if len(pss_values) == count and count else None
        uss = sum(uss_values) if len(uss_values) == count and count else None
        for key, value in dict(rss_bytes=rss, pss_bytes=pss, uss_bytes=uss, processes=count, threads=threads).items():
            if value is not None:
                self.peak[key] = max(self.peak[key] or 0, value)
        group = cgroup_snapshot(self.runtime)
        group_memory = group.get("memory.current")
        memory = psutil.virtual_memory()
        try:
            swap = psutil.swap_memory().used
        except (OSError, psutil.Error) as error:
            swap = None
            self.collection_errors["swap_used_bytes"] = str(error)
        row = dict(unix_time=now, cpu_percent=psutil.cpu_percent(None), available_ram_bytes=memory.available,
                   swap_used_bytes=swap, disk_free_bytes=psutil.disk_usage(self.output).free,
                   tree_rss_bytes=rss, tree_pss_bytes=pss, processes=count, threads=threads,
                   cgroup_memory_bytes=int(group_memory) if group_memory and group_memory.isdigit() else None)
        self.system_writer.writerow(row)
        self.system_file.flush()
        self.process_file.flush()
        self.samples += 1
        return row

    def close(self):
        self.process_file.close()
        self.system_file.close()
        scope = ("Worker process group and descendants, including reparented R workers. "
                 "RSS sums shared pages more than once. PSS apportions shared pages. "
                 "Sampling can miss short-lived processes and peaks.")
        if self.runtime == "datasphere":
            scope += " The DataSphere job shares its cgroups across fits; its peak is not a per-fit measure."
        elif os.environ.get("BENCH_CONTAINER") == "1":
            scope += " Container memory.peak includes the supervisor."
        return dict(sample_interval_seconds=self.interval, samples=self.samples, access_denied=self.denied,
                    sampled_peak_tree=self.peak, sampled_cpu_seconds=sum(self.cpu.values()),
                    collection_errors=self.collection_errors,
                    cgroup=cgroup_snapshot(self.runtime), scope=scope)
