"""Shared constants and small helpers. Standard library only."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
from pathlib import Path

HARNESS_VERSION = "0.5.5"
RECEIPT_SCHEMA_VERSION = 5

# Platform-managed roots. Everything at or beneath them is removed (child namespace only) and the
# roots themselves are covered with an empty read-only tmpfs before the private root is built.
PROTECTED_ROOTS = ("/mnt/attach", "/mnt/user-data", "/mnt/project")
PROTECTED_PATHS = (
    "/mnt/attach",
    "/mnt/attach/outputs",
    "/mnt/user-data",
    "/mnt/user-data/outputs",
    "/mnt/user-data/uploads",
    "/mnt/project",
)
# Paths that typically hold host IPC endpoints / shared memory. None of them exists in the private
# root; their absence is verified on every run (never by connecting to anything).
IPC_SENSITIVE_PATHS = ("/run", "/var/run", "/var", "/tmp", "/var/tmp", "/dev/shm", "/dev/mqueue",
                       "/home", "/root", "/srv", "/opt", "/mnt", "/media", "/sys")
MASK_SOURCE = "empire-harness-mask"
MASK_OPTIONS = "ro,nosuid,nodev,noexec,size=4k,mode=0555"

# Host-side location for per-run directories. Verified by the provenance gate (R3).
RUN_BASE = "/tmp/orchestra-empire-harness"

# Inside the private root (R1).
VIEW_HARNESS = "/harness"
VIEW_SNAPSHOT = "/harness/snapshot"
VIEW_SCRATCH = "/harness/scratch"
VIEW_PG = "/harness/pg"
VIEW_QUOTA = "/harness/quota"
VIEW_TRUST = "/harness/trust"              # kernel-foundation only: root-owned tmpfs holding the trusted descriptor
TRUST_SOURCE = "empire-harness-trust"
ETC_ALLOWLIST = ("passwd", "group", "nsswitch.conf", "ld.so.cache", "ld.so.conf")
DEV_NODES = ("null", "zero", "full", "random", "urandom")

# Resource envelope (R2). Aggregate limits are enforced by kernel cgroups / tmpfs, per-process
# rlimits are defence in depth only.
MiB = 1 << 20
SCRATCH_BYTES, SCRATCH_INODES = 128 * MiB, 8192
PG_BYTES, PG_INODES = 512 * MiB, 16384
QUOTA_FIXTURE_BYTES, QUOTA_FIXTURE_INODES = 1 * MiB, 16
ROOT_VIEW_BYTES, ROOT_VIEW_INODES = 4 * MiB, 1024
TRUST_BYTES, TRUST_INODES = 64 * 1024, 16    # kernel-foundation trust tmpfs (descriptor only)
MEMORY_MAX = 1024 * MiB
PIDS_MAX = 64
CPU_PERIOD_US, CPU_QUOTA_US = 100000, 100000      # one CPU equivalent

# Stage 01B-1-R2 (G1): cgroup v1 is permitted ONLY on the dedicated, explicitly authorized development
# runner. Writable cgroup files are not authorization; this record is, and the launcher verifies that
# the current runner matches the authorized runner signature before any workload starts.
RUNNER_AUTHORIZATION = {
    "authority": "Founder & Chairman authorization of Stage 01B-1-R2 (2026-12-06); Chief System Architect conditional "
                 "permission for cgroup v1 on this dedicated development environment",
    "scope": "per-run cgroup v1 children (memory, pids, cpu, cpuacct, freezer) created beneath the launcher's own "
             "cgroups on the dedicated disposable development microVM; no writes to existing cgroup files",
    "runner_signature": {"pid1_argv0": "/process_api", "pid1_flag": "--firecracker-init"},
    "conditions": ["authorization", "ownership", "effective aggregate limits", "cleanup"],
}
PROBE_TIMEOUT_S = 180
RUN_TIMEOUT_S = 600
PROBE_STREAM_CAP = 1 * MiB                         # retained per probe stream
PROBE_STREAM_HARD_CAP = 4 * MiB                    # producer killed beyond this
BOOTSTRAP_STDOUT_CAP = 24 * MiB
BOOTSTRAP_STDOUT_HARD_CAP = 32 * MiB
BOOTSTRAP_STDERR_CAP = 1 * MiB
EVIDENCE_TOTAL_CAP = 64 * MiB

# Fixed, absolute tool paths. No PATH lookup for anything executed as root.
UNSHARE = "/usr/bin/unshare"
MOUNT = "/usr/bin/mount"
UMOUNT = "/usr/bin/umount"
PIVOT_ROOT = "/usr/sbin/pivot_root"
PG_BIN_DIR = "/usr/lib/postgresql/16/bin"
PG_TOOLS = ("initdb", "pg_ctl", "postgres", "psql", "pg_controldata")

TEST_USER = "nobody"
PG_OS_USER = "postgres"

NS_KINDS = ("mnt", "net", "pid", "ipc")

# Exit codes (non-zero always means "do not trust the run").
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_PG_BLOCKED = 3
EXIT_KERNEL_BLOCKED = 5            # kernel-foundation: dependencies/interpreter/snapshot inputs not approved
EXIT_RESOURCE_BLOCKED = 4
EXIT_PREFLIGHT = 10
EXIT_ISOLATION = 20
EXIT_RECEIPT = 40
EXIT_RECEIPT_HISTORICAL = 41
EXIT_INTERNAL = 50
# Child bootstrap exit codes; every one of them is reached before any probe command starts.
CHILD_IPC_VIEW = 88
CHILD_PRIVATE_ROOT = 89
CHILD_GUARD_NS = 90
CHILD_PROPAGATION = 91
CHILD_UNEXPECTED_FUSE = 92
CHILD_UNMOUNT = 93
CHILD_MASK_VERIFY = 94
CHILD_SEAL = 95
CHILD_NETWORK = 96
CHILD_ENV = 97
CHILD_CHECKS_FAILED = 98
CHILD_CONFIG = 99

# Fault injections understood by the bootstrap. Every one of them can only make a run fail.
FAULTS = ("ns-collision", "unexpected-fuse", "ipv6-unknown", "inherited-secret", "visible-socket")
FAULT_EXPECTED_EXIT = {"ns-collision": CHILD_GUARD_NS, "unexpected-fuse": CHILD_UNEXPECTED_FUSE,
                       "ipv6-unknown": CHILD_NETWORK, "inherited-secret": CHILD_ENV,
                       "visible-socket": CHILD_IPC_VIEW}


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | os.PathLike) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical_json(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def ns_ids(pid: str = "self") -> dict:
    return {k: os.readlink(f"/proc/{pid}/ns/{k}") for k in NS_KINDS}


def namespaces_private(parent: dict, child: dict) -> dict:
    """Per-kind verdict; a missing/empty ID on either side is never 'private'."""
    return {k: bool(parent.get(k)) and bool(child.get(k)) and parent.get(k) != child.get(k) for k in NS_KINDS}


def read_status(pid: str = "self") -> dict:
    out = {}
    for line in Path(f"/proc/{pid}/status").read_text().splitlines():
        k, _, v = line.partition(":")
        out[k.strip()] = v.strip()
    return out


def is_under(path: str, root: str) -> bool:
    """Exact path-component containment: '/mnt/user-data-x' is NOT under '/mnt/user-data'."""
    root = root.rstrip("/") or "/"
    if root == "/":
        return path.startswith("/")
    return path == root or path.startswith(root + "/")


def path_depth(path: str) -> int:
    return len([p for p in path.split("/") if p])


def open_fds() -> list[int]:
    """Descriptors currently open in this process (the listing's own directory fd excluded)."""
    out = []
    for name in os.listdir("/proc/self/fd"):
        fd = int(name)
        try:
            os.fstat(fd)
        except OSError:
            continue
        out.append(fd)
    return sorted(out)
