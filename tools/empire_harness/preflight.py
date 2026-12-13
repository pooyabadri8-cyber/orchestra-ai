"""Host-side preflight (read-only) and the fail-closed verdict over check evidence.

``host_preflight`` never mounts, never creates namespaces or cgroups and writes nothing: it reads
/proc and /sys, stats files, runs ``unshare --version`` and dry-builds both seccomp profiles in memory.
"""
from __future__ import annotations

import os
import platform
import pwd
import subprocess
import sys

from empire_harness import mount_isolation, provenance, receipt_policy, resources, seccomp_policy
from empire_harness.common import (
    MOUNT,
    PG_BIN_DIR,
    PG_OS_USER,
    PG_TOOLS,
    PIVOT_ROOT,
    PROTECTED_ROOTS,
    RUN_BASE,
    TEST_USER,
    UMOUNT,
    UNSHARE,
)

# Back-compatible aliases (Stage 01B-1 names); the authoritative lists live in receipt_policy.
REQUIRED_CHILD_CHECKS = receipt_policy.CHILD_COMMON
REQUIRED_PROBE_CHECKS = tuple(k for k in receipt_policy.CHILD_COMMON if k.startswith("probe_"))


def evaluate_checks(checks, required) -> tuple[bool, list[str]]:
    """Fail closed: every required check must be present and exactly True; any other recorded
    check that is not True also fails."""
    if not isinstance(checks, dict) or not checks:
        return False, ["no check evidence"]
    fails = [f"missing evidence: {k}" for k in required if k not in checks]
    fails += [f"failed: {k}" for k in required if k in checks and checks[k] is not True]
    fails += [f"failed: {k}" for k, v in checks.items() if k not in required and v is not True]
    return (not fails), fails


def _tool(path: str) -> dict:
    return {"ok": os.path.isfile(path) and os.access(path, os.X_OK), "detail": path}


def _x32_enabled() -> str:
    try:
        import gzip
        with gzip.open("/proc/config.gz", "rt") as fh:
            for line in fh:
                if line.startswith("CONFIG_X86_X32_ABI="):
                    return line.strip()
        return "CONFIG_X86_X32_ABI not set"
    except OSError:
        return "unknown (/proc/config.gz unavailable)"


def host_preflight(*, need_postgres: bool) -> dict:
    checks: dict[str, dict] = {}

    def add(name, ok, detail=""):
        checks[name] = {"ok": bool(ok), "detail": detail}

    add("platform_linux_x86_64", platform.system() == "Linux" and platform.machine() == "x86_64",
        f"{platform.system()} {platform.machine()} kernel {platform.release()}")
    add("python_runtime", sys.version_info >= (3, 11), f"{platform.python_version()} at {sys.executable}")
    add("running_as_root", os.geteuid() == 0, f"euid={os.geteuid()}")
    for name, path in (("tool_unshare", UNSHARE), ("tool_mount", MOUNT), ("tool_umount", UMOUNT), ("tool_pivot_root", PIVOT_ROOT)):
        t = _tool(path)
        add(name, t["ok"], t["detail"])
    try:
        v = subprocess.run([UNSHARE, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
        add("unshare_version", "util-linux" in v, v)
    except (OSError, subprocess.SubprocessError) as exc:
        add("unshare_version", False, str(exc))
    for ns in ("mnt", "net", "pid", "ipc"):
        p = f"/proc/self/ns/{ns}"
        add(f"parent_ns_{ns}_readable", os.path.exists(p), os.readlink(p) if os.path.exists(p) else "")
    try:
        mtext = mount_isolation.read_mountinfo_text()
        mounts = mount_isolation.parse_mountinfo(mtext)
        add("mountinfo_parseable", True, f"{len(mounts)} mounts")
    except (OSError, mount_isolation.MountinfoError) as exc:
        mtext, mounts = None, []
        add("mountinfo_parseable", False, str(exc))
    unexpected = mount_isolation.unexpected_fuse(mounts, PROTECTED_ROOTS)
    add("no_fuse_outside_protected_roots", not unexpected, [m.mountpoint for m in unexpected])
    # R3: provenance of the run base (or of its parent, before the run base exists)
    if os.path.lexists(RUN_BASE):
        prov = provenance.check(RUN_BASE, require_root_owned=True, mountinfo_text=mtext)
    else:
        prov = provenance.check(os.path.dirname(RUN_BASE), require_root_owned=False, mountinfo_text=mtext)
        prov["note"] = f"{RUN_BASE} does not exist yet; its parent was checked and the run base is re-checked after creation"
    add("run_base_local_provenance", prov.get("ok"), {k: prov.get(k) for k in ("path", "failures", "block_device")})
    # R2: aggregate resource controls
    try:
        feas = resources.feasibility(mtext)
    except Exception as exc:  # noqa: BLE001
        feas = {"ok": False, "missing": [str(exc)]}
    add("aggregate_resource_controls", feas.get("ok"),
        {"missing": feas.get("missing"), "cgroup2_controllers": feas.get("cgroup2_controllers"),
         "bases": {c: v.get("base") for c, v in (feas.get("controllers") or {}).items()}})
    for prof in seccomp_policy.PROFILES:
        try:
            info = seccomp_policy.build(load=False, profile=prof)
            add(f"seccomp_dry_build_{prof}", True, f"libseccomp {info['libseccomp_version']}, {info['bpf_instructions']} BPF insns, bad-arch {info['bad_arch_action']}")
        except seccomp_policy.SeccompUnavailable as exc:
            add(f"seccomp_dry_build_{prof}", False, f"SECCOMP_BLOCKED: {exc}")
    checks["kernel_x32_abi"] = {"ok": True, "detail": _x32_enabled(), "informational": True}
    try:
        with open("/proc/sys/kernel/cap_last_cap") as fh:
            add("cap_last_cap_readable", True, fh.read().strip())
    except OSError as exc:
        add("cap_last_cap_readable", False, str(exc))
    try:
        nob = pwd.getpwnam(TEST_USER)
        add("test_identity_exists", nob.pw_uid != 0 and nob.pw_gid != 0, f"{TEST_USER} uid={nob.pw_uid} gid={nob.pw_gid}")
    except KeyError:
        add("test_identity_exists", False, f"{TEST_USER} missing")
    if need_postgres:
        missing = [t for t in PG_TOOLS if not _tool(os.path.join(PG_BIN_DIR, t))["ok"]]
        add("postgres_binaries_present", not missing, f"{PG_BIN_DIR}; missing={missing}")
        try:
            pg = pwd.getpwnam(PG_OS_USER)
            add("postgres_os_identity", pg.pw_uid != 0 and pg.pw_gid != 0, f"uid={pg.pw_uid} gid={pg.pw_gid}")
        except KeyError:
            add("postgres_os_identity", False, f"{PG_OS_USER} missing")
    ready = all(c["ok"] for c in checks.values())
    return {"ready": ready, "checks": checks, "resource_feasibility": feas, "provenance": prov}
