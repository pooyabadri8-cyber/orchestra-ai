#!/usr/bin/env python3
"""ORCHESTRA EMPIRE — Stage 01B-1(-R) secure execution harness: trusted parent launcher.

A trusted development/test harness for FIXED, reviewed probes — not a production sandbox for
arbitrary hostile code, and it exposes no "run an arbitrary command" feature.

Commands
  preflight                 read-only readiness report (no namespaces, mounts, cgroups or writes)
  self-test                 one isolated probe run + five deliberate-failure runs (fresh namespaces each)
  postgres-smoke            one isolated run with a fresh, disposable PostgreSQL cluster
  kernel-foundation         (0.5.6, Stage 01B-2B-R3) the fixed Kernel probe against a disposable cluster;
                            BLOCKED: execution not authorized (gate); dependencies come only from the reviewed wheelhouse
  verify-receipt <path>     strict receipt/evidence verification (schema v2; v1 = historical only)

Per run the launcher: verifies local-storage provenance (R3); creates per-run directories, a sanitized
read-only snapshot and a synthetic IPC fixture (positive control); creates and calibrates per-run
cgroups (memory/pids/cpu/cpuacct/freezer, R2); starts ``unshare`` with bounded output and a deadline,
attached to those cgroups before exec; re-checks its own namespaces, mount table and platform outputs;
sweeps and removes the cgroups; writes evidence only after the child tree has exited; re-checks the
run directory identity before every write/delete; and removes only this run's temporary paths.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import pwd
import secrets
import shutil
import stat
import subprocess
import sys
import time

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

from empire_harness import (  # noqa: E402
    bounded_io, environment, evidence, ipc_fixture, kernel_bootstrap, kernel_foundation, mount_isolation, preflight, provenance,
    receipt_policy, resources, seccomp_policy,
)
from empire_harness.common import (  # noqa: E402
    BOOTSTRAP_STDERR_CAP, BOOTSTRAP_STDOUT_CAP, BOOTSTRAP_STDOUT_HARD_CAP, CPU_PERIOD_US, CPU_QUOTA_US, EXIT_INTERNAL,
    EXIT_ISOLATION, EXIT_KERNEL_BLOCKED, EXIT_OK, EXIT_PG_BLOCKED, EXIT_PREFLIGHT, EXIT_RECEIPT, EXIT_RECEIPT_HISTORICAL,
    EXIT_RESOURCE_BLOCKED, FAULT_EXPECTED_EXIT, FAULTS, HARNESS_VERSION, MEMORY_MAX, PG_BIN_DIR, PG_BYTES, PG_INODES,
    PG_OS_USER, PIDS_MAX, PROBE_STREAM_CAP, RUNNER_AUTHORIZATION, PROBE_STREAM_HARD_CAP, PROBE_TIMEOUT_S, QUOTA_FIXTURE_BYTES,
    QUOTA_FIXTURE_INODES, RECEIPT_SCHEMA_VERSION, RUN_BASE, RUN_TIMEOUT_S, SCRATCH_BYTES, SCRATCH_INODES, TEST_USER,
    UNSHARE, is_under, ns_ids, sha256_bytes, utc_now,
)

SNAPSHOT_SUFFIXES = (".py",)
REPO_ROOT = os.path.dirname(os.path.dirname(_HERE))  # kernel-foundation inputs are read via an exact allowlist only
LIMITATIONS = [
    "Trusted development/test harness for fixed reviewed probes; NOT a production sandbox for arbitrary hostile agents.",
    "Isolation = Linux namespaces + private pivot_root view + privilege drop + seccomp deny-list inside one VM; "
    "not a hypervisor boundary; does not defend against kernel vulnerabilities.",
    "Read confidentiality is NOT certified: /usr (incl. /usr/local) and a minimal copied /etc remain readable in the view.",
    "Aggregate limits use cgroup v1 children created beneath the launcher's own cgroups; no explicitly platform-delegated "
    "cgroup v2 subtree exists on this runner. cgroup v1 is used under the Chairman/Chief Architect conditional permission "
    "for this dedicated development runner only; the launcher refuses other runners (RESOURCE_CONTAINMENT_BLOCKED).",
    "Semantic receipt verification detects contradictions between receipt values and raw evidence; it cannot detect a "
    "total, self-consistent fabrication of all unsigned evidence.",
    "Termination/cleanup shares ONE absolute budget, but a single blocking kernel syscall (e.g. a cgroup write or rmdir) "
    "cannot be preempted from userspace; the budget is checked before every wait, retry and destructive action.",
    "On this runner IPv6 is disabled at boot, so /proc/net/ipv6_route is absent and routes_raw is recorded as null; the "
    "readable-route branch is verified with synthetic fixtures and unit tests only.",
    "The trusted bootstrap runs as root inside the child namespaces (needed for mount setup).",
    "IPv6 state is verified for the current boot only (boot parameter controlled by the platform).",
    "seccomp cannot inspect sockaddr pathnames; pathname-socket confidentiality comes from the private view.",
    "PostgreSQL smoke test makes no durability, WAL-replay, crash-recovery or power-loss claim.",
    "Hashes provide integrity only, not authenticity or independent runtime attestation.",
]


# ----------------------------------------------------------------------------------- utilities

def _git(*args) -> str:
    root = os.path.dirname(os.path.dirname(_HERE))
    try:
        r = subprocess.run(["/usr/bin/git", "-C", root, *args], capture_output=True, text=True, timeout=30,
                           env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent", "GIT_CONFIG_NOSYSTEM": "1"})
        return r.stdout.strip() if r.returncode == 0 else f"unavailable(rc={r.returncode})"
    except (OSError, subprocess.SubprocessError) as exc:
        return f"unavailable({exc})"


def repository_state() -> dict:
    return {"head": _git("rev-parse", "HEAD"), "branch": _git("branch", "--show-current"),
            "worktree_status_porcelain": _git("status", "--porcelain", "--untracked-files=all").splitlines()}


def _mkdir(path: str, mode: int, uid: int = 0, gid: int = 0) -> None:
    os.mkdir(path, mode)
    st = os.lstat(path)
    if not stat.S_ISDIR(st.st_mode):
        raise RuntimeError(f"{path} is not a directory")
    os.chown(path, uid, gid, follow_symlinks=False)
    os.chmod(path, mode)


def _ensure_run_base() -> dict:
    if not os.path.lexists(RUN_BASE):
        _mkdir(RUN_BASE, 0o711)
    rep = provenance.check(RUN_BASE, require_root_owned=True)
    if not rep["ok"]:
        raise RuntimeError(f"run base provenance rejected: {rep['failures']}")
    return rep


class RunDir:
    """The run directory, pinned by (st_dev, st_ino) at creation. Every write/delete re-verifies it."""

    def __init__(self, path: str):
        _mkdir(path, 0o711)
        st = os.lstat(path)
        self.path, self.ident = path, (st.st_dev, st.st_ino)

    def recheck(self) -> dict:
        st = os.lstat(self.path)
        if stat.S_ISLNK(st.st_mode) or (st.st_dev, st.st_ino) != self.ident:
            raise RuntimeError("run directory identity changed")
        rep = provenance.check(self.path, require_root_owned=True)
        if not rep["ok"]:
            raise RuntimeError(f"run directory provenance changed: {rep['failures']}")
        return rep

    def remove_child_tree(self, name: str) -> bool:
        """Delete one known child of the run directory, anchored to the verified directory fd."""
        if "/" in name or name in ("", ".", "..", "evidence"):
            raise ValueError("refusing to delete this name")
        self.recheck()
        fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if (os.fstat(fd).st_dev, os.fstat(fd).st_ino) != self.ident:
                raise RuntimeError("run directory fd identity mismatch")
            try:
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                return True
            if stat.S_ISDIR(st.st_mode):
                shutil.rmtree(name, dir_fd=fd)
            else:
                os.unlink(name, dir_fd=fd)
            try:
                os.stat(name, dir_fd=fd, follow_symlinks=False)
                return False
            except FileNotFoundError:
                return True
        finally:
            os.close(fd)


def copy_snapshot(dest_pkg: str) -> dict:
    """Read-only, sanitized snapshot: only *.py files of this harness package."""
    files = {}
    for dirpath, dirnames, filenames in os.walk(_HERE, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in ("__pycache__",) and not d.startswith("."))
        rel_dir = os.path.relpath(dirpath, _HERE)
        target_dir = dest_pkg if rel_dir == "." else os.path.join(dest_pkg, rel_dir)
        if not os.path.isdir(target_dir):
            _mkdir(target_dir, 0o755)
        for fn in sorted(filenames):
            src = os.path.join(dirpath, fn)
            if not fn.endswith(SNAPSHOT_SUFFIXES) or fn.startswith(".") or os.path.islink(src):
                continue
            rel = os.path.normpath(os.path.join(rel_dir, fn))
            with open(src, "rb") as fsrc:
                data = fsrc.read()
            fd = os.open(os.path.join(dest_pkg, rel), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
            with os.fdopen(fd, "wb") as fdst:
                fdst.write(data)
            files[rel] = sha256_bytes(data)
    tree = "".join(f"{k}\0{v}\n" for k, v in sorted(files.items())).encode()
    return {"files": files, "tree_sha256": sha256_bytes(tree), "count": len(files)}


def platform_outputs_listing() -> dict:
    out = {}
    for p in ("/mnt/user-data/outputs", "/mnt/attach/outputs"):
        try:
            entries = [[n, os.lstat(os.path.join(p, n)).st_size, os.lstat(os.path.join(p, n)).st_mtime_ns] for n in sorted(os.listdir(p))]
            out[p] = {"st_dev": os.stat(p).st_dev, "entries": entries}
        except OSError as exc:
            out[p] = {"error": exc.errno}
    return out


def host_processes_in(child_ns: dict, run_id: str) -> list[dict]:
    hits = []
    for p in os.listdir("/proc"):
        if not p.isdigit() or int(p) == os.getpid():
            continue
        try:
            for k in ("pid", "ipc", "net", "mnt"):
                if child_ns.get(k) and os.readlink(f"/proc/{p}/ns/{k}") == child_ns[k]:
                    hits.append({"pid": int(p), "why": f"in child {k} namespace"})
                    break
            else:
                with open(f"/proc/{p}/cmdline", "rb") as fh:
                    if run_id.encode() in fh.read():
                        hits.append({"pid": int(p), "why": "cmdline mentions run id"})
        except OSError:
            pass
    return hits


def tool_versions(need_pg: bool) -> dict:
    v = {"python": platform.python_version(), "python_executable": sys.executable, "kernel": " ".join(platform.uname()[2:4]),
         "util_linux": subprocess.run([UNSHARE, "--version"], capture_output=True, text=True).stdout.strip(),
         "libseccomp": seccomp_policy.library_version(), "harness": HARNESS_VERSION}
    if need_pg:
        v["postgres"] = subprocess.run([os.path.join(PG_BIN_DIR, "postgres"), "--version"], capture_output=True, text=True).stdout.strip()
    return v


# ------------------------------------------------------------------------------- one isolated run

def run_isolated(mode: str, fault: str | None = None) -> tuple[str, str]:
    """Returns (overall_status, receipt_path). On an unexpected error, the run's own cgroups and
    fixture are torn down before the error propagates (fail closed, nothing left behind)."""
    owned: dict = {}
    try:
        return _run_isolated(mode, fault, owned)
    except BaseException:
        cg, fx = owned.get("cgroups"), owned.get("fixture")
        if cg is not None and not owned.get("cgroups_destroyed"):
            try:
                # R3 G2: reuse the run's budget if one exists; the set itself refuses a second sweep
                budget = owned.get("budget") or bounded_io.TerminationBudget(bounded_io.TERM_BUDGET_S, reason="exception teardown")
                owned["exception_teardown"] = cg.destroy(budget)
            except Exception:  # noqa: BLE001
                pass
        if fx is not None and not owned.get("fixture_closed"):
            try:
                fx.close()
            except Exception:  # noqa: BLE001
                pass
        raise


def _run_isolated(mode: str, fault: str | None, owned: dict) -> tuple[str, str]:
    started = utc_now()
    run_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + f"-{mode}-{fault or 'main'}-{secrets.token_hex(4)}"
    kf_mode = mode == kernel_foundation.MODE
    if kf_mode:
        # decided before any run directory, cgroup, namespace or database exists (read-only checks)
        if fault is not None:
            raise kernel_foundation.KernelBlocked("fault injection is not defined for kernel-foundation")
        problems = kernel_foundation.dependency_plan_problems()
        if problems:
            raise kernel_foundation.KernelBlocked(f"dependencies not approved/present: {problems}")
        # read-only preflight: pinned, descriptor-relative reads of every input (F01, F02). R3: the fixed
        # Wheelhouse R2 archive is read ONCE and every wheel is validated against the fixed lock in memory;
        # the same verified bytes are written later (no second read, no ambient site-packages fallback)
        kernel_foundation.check_inputs(REPO_ROOT)
        kf_lock, kf_lock_raw = kernel_foundation.read_kernel_lock()
        kf_wheels = kernel_foundation.load_verified_wheelhouse(kf_lock)
    base_prov = _ensure_run_base()
    feas = resources.feasibility()
    if not feas["ok"]:
        raise resources.ResourceBlocked(f"RESOURCE_CONTAINMENT_BLOCKED: {feas['missing']}")
    rd = RunDir(os.path.join(RUN_BASE, run_id))
    run_root = rd.path
    run_prov = rd.recheck()
    evidence_dir = os.path.join(run_root, "evidence")
    snapshot = os.path.join(run_root, "snapshot")
    newroot = os.path.join(run_root, "newroot")
    nob = pwd.getpwnam(TEST_USER)
    pgu = pwd.getpwnam(PG_OS_USER) if mode in ("postgres-smoke", kernel_foundation.MODE) else None

    _mkdir(evidence_dir, 0o700)
    _mkdir(snapshot, 0o755)
    _mkdir(os.path.join(snapshot, "empire_harness"), 0o755)
    snap = copy_snapshot(os.path.join(snapshot, "empire_harness"))
    if kf_mode:
        _mkdir(os.path.join(snapshot, "kernel_src"), 0o755)
        _mkdir(os.path.join(snapshot, "kernel_deps"), 0o755)
        kf_snap = kernel_foundation.copy_kernel_snapshot(REPO_ROOT, os.path.join(snapshot, "kernel_src"))
        # the test manifest comes ONLY from the written, re-verified snapshot (never the repository again)
        kf_verified = kernel_foundation.verify_kernel_snapshot(os.path.join(snapshot, "kernel_src"), kf_snap)
        kf_tests = kf_verified["test_manifest"]
        kf_deps = kernel_foundation.build_dependency_view(kf_wheels, os.path.join(snapshot, "kernel_deps"))
        for name, raw in (("kernel_snapshot_manifest.json", json.dumps(kf_snap, sort_keys=True).encode()),
                          ("kernel_deps_manifest.json", json.dumps(kf_deps, sort_keys=True).encode()),
                          # R2: exact lock bytes for the probe, which accepts them only with kb.KERNEL_LOCK_SHA256
                          (os.path.basename(kernel_foundation.VIEW_LOCK), kf_lock_raw)):
            mfd = os.open(os.path.join(snapshot, name), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o444)
            with os.fdopen(mfd, "wb") as fh:
                fh.write(raw)
    _mkdir(newroot, 0o700)
    fx = ipc_fixture.Fixture(run_root, run_id)
    owned["fixture"] = fx
    fx.create()
    fx_before = fx.positive_control()

    cgs = resources.CgroupSet(f"empire-harness-{run_id}", feas)
    owned["cgroups"] = cgs
    requested = {"memory_bytes": MEMORY_MAX, "pids": PIDS_MAX, "cpu_quota_us": CPU_QUOTA_US, "cpu_period_us": CPU_PERIOD_US}
    effective: dict = {}
    calibration: dict | None = None
    setup_errors = []
    try:
        cgs.create()
        effective = cgs.configure(memory=MEMORY_MAX, pids=PIDS_MAX, cpu_quota_us=CPU_QUOTA_US, cpu_period_us=CPU_PERIOD_US)
    except (OSError, ValueError, resources.CgroupStateError) as exc:
        setup_errors.append(f"cgroup setup: {type(exc).__name__}: {exc}")
    # G1: qualify the envelope (authorization, ownership, mapping, effective limits, swap, ancestors)
    # and — for the main run — kernel enforcement, all BEFORE any workload or database is started.
    pre = resources.qualify(cgs, effective, requested, None, fault=fault, authorization=RUNNER_AUTHORIZATION,
                            pre_calibration=True) \
        if not setup_errors else {"ok": False, "reasons": setup_errors, "checks": {}}
    if pre.get("ok") and fault is None:
        calibration = resources.calibrate(cgs, nob.pw_uid, nob.pw_gid,
                                          **({"python_flags": kernel_foundation.INTERPRETER_FLAGS} if kf_mode else {}))
    elif fault is not None:
        calibration = {"ok": None, "skipped": "fixed pre-probe fault-injection run; envelope verified first"}
    qualification = resources.qualify(cgs, effective, requested, calibration, fault=fault, authorization=RUNNER_AUTHORIZATION) \
        if pre.get("ok") else {**pre, "ok": False, "decided_before_launch": True,
                               "reasons": pre.get("reasons", []) + ["calibration not attempted: envelope not qualified"]}
    if not qualification.get("ok"):
        return _blocked_before_workload(run_id, mode, fault, rd, evidence_dir, cgs, fx, owned, started, feas, effective,
                                        requested, calibration, qualification, base_prov, run_prov)

    parent_before = ns_ids()
    mi_before = mount_isolation.read_mountinfo_text()
    outputs_before = platform_outputs_listing()
    host_pid_count = len([p for p in os.listdir("/proc") if p.isdigit()])
    env = environment.build_child_env(home="/harness/scratch/home", tmpdir="/harness/scratch/tmp", mode=mode, run_id=run_id)
    removed = environment.removed_names(os.environ)
    cfg = {"run_id": run_id, "mode": mode, "fault": fault, "python": sys.executable, "parent_ns": parent_before,
           "run_root": run_root, "evidence_dir": evidence_dir, "snapshot": snapshot, "newroot": newroot,
           "fixture": fx.describe(), "cgroup_tag": cgs.tag, "test_uid": nob.pw_uid, "test_gid": nob.pw_gid,
           "pg_uid": pgu.pw_uid if pgu else None, "pg_gid": pgu.pw_gid if pgu else None, "host_pid_count": host_pid_count}
    argv = [UNSHARE, "--mount", "--propagation", "private", "--net", "--pid", "--fork", "--mount-proc", "--ipc",
            "--kill-child", "--", sys.executable, *(kernel_foundation.INTERPRETER_FLAGS if kf_mode else ("-I", "-B")),
            os.path.join(snapshot, "empire_harness", "child_bootstrap.py")]
    print(f"WARNING: creating fresh private mount/net/pid/ipc namespaces and per-run cgroups for run {run_id}"
          + (" and a disposable PostgreSQL cluster" if pgu else "") + (f" [fault injection: {fault}]" if fault else ""),
          file=sys.stderr, flush=True)
    sweeps_during_run: list = []

    def _on_kill(_p, budget):
        owned["budget"] = budget          # the run's one termination budget, shared with teardown
        rep = cgs.kill_all(budget)
        sweeps_during_run.append(rep)
        if not rep.get("ok"):
            raise resources.CgroupStateError(f"identity-safe sweep failed: {rep.get('errors')}")

    try:
        res = bounded_io.run_bounded(argv, timeout=RUN_TIMEOUT_S, cap=BOOTSTRAP_STDOUT_CAP, hard_cap=BOOTSTRAP_STDOUT_HARD_CAP,
                                     stderr_cap=BOOTSTRAP_STDERR_CAP, stdin_data=json.dumps(cfg).encode(), env=env, cwd="/",
                                     preexec_fn=cgs.attach_current_process, on_kill=_on_kill)
    except subprocess.SubprocessError as exc:
        # preexec failed (e.g. partial cgroup attachment): nothing was exec'ed
        return _blocked_before_workload(run_id, mode, fault, rd, evidence_dir, cgs, fx, owned, started, feas, effective,
                                        requested, calibration,
                                        {**qualification, "ok": False, "reasons": [f"workload attachment failed before exec: {exc}"]},
                                        base_prov, run_prov)
    child_out = res.stdout.decode("utf-8", "replace")
    child_err = res.stderr.decode("utf-8", "replace")

    # ---------------------------------------------------------------- after the child tree has exited
    # R3 G2: one budget for the whole teardown — the termination budget if the run was killed,
    # otherwise exactly one cleanup budget created here. destroy() performs at most one sweep.
    budget = res.budget or bounded_io.TerminationBudget(bounded_io.TERM_BUDGET_S, reason="teardown after normal exit")
    owned["budget"] = budget
    cg_stats = cgs.stats()
    try:
        cg_left_before_sweep = sorted(cgs.procs())
    except resources.CgroupStateError as exc:
        cg_left_before_sweep = None
        cg_stats["membership_error"] = str(exc)
    cg_destroy = cgs.destroy(budget)
    owned["cgroups_destroyed"] = True
    # v5: the sweep record is the executed sweep if one happened; otherwise an explicit skip record
    # (ok None: a skipped operation is never evidence of a successful sweep).
    if cgs.last_sweep is not None:
        sweep = cgs.last_sweep
    elif isinstance(cg_destroy.get("kill"), dict):
        sweep = cg_destroy["kill"]
    else:
        sweep = {"executed": False, "reason": "not_needed_verified_empty", "ok": None}
    termination = {"budget": budget.record(), "sweep_attempts": cgs.sweep_attempts,
                   "sweeps_during_run": len(sweeps_during_run)}
    parent_after = ns_ids()
    mi_after = mount_isolation.read_mountinfo_text()
    outputs_after = platform_outputs_listing()
    fx_after = fx.positive_control()
    fx_close = fx.close()
    owned["fixture_closed"] = True
    try:
        child = evidence.loads_strict(child_out) if child_out.strip() and not res.stdout_truncated else {}
    except ValueError:
        child = {}
    child_ns = (child.get("namespaces") or {}).get("child") or {}
    leftovers = host_processes_in(child_ns, run_id)
    probes = child.get("probes") or {}

    # --------------------------------------------------------------------------- evidence (after exit)
    rd.recheck()
    w = evidence.EvidenceWriter(evidence_dir)
    w.add("files/unshare_command.json", {"argv": argv, **res.summary(), "env_keys": sorted(env), "stdin_config": cfg})
    w.add("files/parent_mountinfo_before.txt", mi_before)
    w.add("files/parent_mountinfo_after.txt", mi_after)
    w.add("files/platform_outputs_listing_before.json", outputs_before)
    w.add("files/platform_outputs_listing_after.json", outputs_after)
    w.add("files/environment_names.json", {"child_env_keys": sorted(env), **removed})
    w.add("files/bootstrap_stderr.log", child_err)
    w.add("files/bootstrap_result.json", child if child else {"unparseable_or_truncated_stdout_tail": child_out[-20000:]})
    for key, rel in (("child_mountinfo_inherited", "child_mountinfo_inherited.txt"),
                     ("child_mountinfo_after_masking", "child_mountinfo_after_masking.txt"),
                     ("child_mountinfo_final", "child_mountinfo_final.txt")):
        if isinstance(child.get(key), str):
            w.add(f"files/{rel}", child[key])
    commands = [{"argv": argv, **res.summary(), "stdout_sha256": sha256_bytes(res.stdout), "stderr_sha256": sha256_bytes(res.stderr)}]
    for name, pr in probes.items():
        so, se = pr.get("stdout", ""), pr.get("stderr", "")
        w.add(f"files/probes/{name}.stdout.txt", so)
        w.add(f"files/probes/{name}.stderr.txt", se)
        commands.append({"probe": name, "argv": pr.get("argv"), "uid": pr.get("uid"), "profile": pr.get("profile"),
                         "seccomp": pr.get("seccomp"), "exit_code": pr.get("exit_code"), "seconds": pr.get("seconds"),
                         "timed_out": pr.get("timed_out"), "killed_reason": pr.get("killed_reason"),
                         "stdout_total": pr.get("stdout_total"), "stdout_truncated": pr.get("stdout_truncated"),
                         "stderr_total": pr.get("stderr_total"), "stderr_truncated": pr.get("stderr_truncated"),
                         # 0.5.4 (01B-2B-R1): terminal-state fields copied verbatim from the raw probe record
                         **{k: pr.get(k) for k in receipt_policy.TERMINAL_FIELDS_ADDED},
                         "stdout_sha256": sha256_bytes(so.encode()), "stderr_sha256": sha256_bytes(se.encode())})
    pols = {p: seccomp_policy.build(load=False, profile=p) for p in seccomp_policy.PROFILES}
    for p, info in pols.items():
        w.add(f"files/seccomp_policy_spec_{p}.json", seccomp_policy.policy_spec(p))
        w.add(f"files/seccomp_policy_{p}.pfc", info["pfc"])
    prov_rep = {"run_base": base_prov, "run_root_at_creation": run_prov}
    w.add("files/provenance.json", prov_rep)
    resources_rep = {"feasibility": feas, "cgroup_tag": cgs.tag, "cgroup_dirs": cgs.dirs, "effective_limits": effective,
                     "qualification": qualification, "sweeps_during_run": sweeps_during_run, "termination": termination,
                     "requested": {"memory_bytes": MEMORY_MAX, "pids": PIDS_MAX, "cpu_quota_us": CPU_QUOTA_US,
                                   "cpu_period_us": CPU_PERIOD_US, "probe_timeout_s": PROBE_TIMEOUT_S, "run_timeout_s": RUN_TIMEOUT_S,
                                   "scratch": [SCRATCH_BYTES, SCRATCH_INODES], "pg": [PG_BYTES, PG_INODES],
                                   "quota_fixture": [QUOTA_FIXTURE_BYTES, QUOTA_FIXTURE_INODES],
                                   "probe_stream_cap": PROBE_STREAM_CAP, "probe_stream_hard_cap": PROBE_STREAM_HARD_CAP,
                                   "bootstrap_stdout_cap": BOOTSTRAP_STDOUT_CAP},
                     "usage_at_end": cg_stats, "members_left_before_sweep": cg_left_before_sweep, "sweep": sweep,
                     "destroy": cg_destroy, "calibration": calibration, "storage_budgets": child.get("storage_budgets"),
                     "membership_from_probe": ((probes.get("resource_probe") or {}).get("result") or {}).get("cgroup")}
    w.add("files/resources.json", resources_rep)
    ipc_rep = {"fixture": fx.describe(), "parent_positive_before": fx_before, "parent_positive_after": fx_after,
               "fixture_cleanup": fx_close,
               "child_negative_controls": ((probes.get("ipc_probe") or {}).get("result") or {}).get("negative_controls"),
               "child_positive_controls": ((probes.get("ipc_probe") or {}).get("result") or {}).get("positive_controls"),
               "view_socket_scan": {k: v for k, v in (child.get("view_socket_scan") or {}).items() if k != "unreadable_sample"},
               "private_root": child.get("private_root"),
               "af_unix_in_probe_profile": ((probes.get("sandbox_probe") or {}).get("result") or {}).get("af_unix"),
               "ipc_namespace": {"parent": parent_before.get("ipc"), "child": child_ns.get("ipc")}}
    w.add("files/ipc_fixture.json", ipc_rep)
    if kf_mode:
        w.add("files/kernel_snapshot_manifest.json", kf_snap)
        w.add("files/kernel_dependency_manifest.json", kf_deps)
        w.add("files/kernel_test_manifest.json", kf_verified["test_manifest_text"])  # exact snapshot bytes

    # --------------------------------------------------------------------------- cleanup (this run only)
    cleanup = {}
    for name in ("snapshot", "newroot"):
        try:
            cleanup[name] = {"removed": rd.remove_child_tree(name)}
        except (OSError, RuntimeError, ValueError) as exc:
            cleanup[name] = {"removed": False, "error": str(exc)}
    cleanup["fixture"] = {"removed": fx_close["removed"]}
    cleanup_ok = all(v["removed"] for v in cleanup.values())
    cleanup_summary = {"paths": cleanup, "evidence_kept": evidence_dir, "host_processes_left": leftovers,
                       "cgroups_removed": cg_destroy.get("ok"), "ok": cleanup_ok and not leftovers and cg_destroy.get("ok")}

    # --------------------------------------------------------------------------- verdict
    sp_att = (probes.get("sandbox_probe") or {}).get("attestation") or {}
    parent_checks = {
        "parent_ns_unchanged": parent_before == parent_after,
        "parent_mountinfo_unchanged": sha256_bytes(mi_before.encode()) == sha256_bytes(mi_after.encode()),
        "platform_outputs_unchanged": outputs_before == outputs_after,
        "no_host_process_left": not leftovers,
        "cleanup_ok": bool(cleanup_summary["ok"]),
        "provenance_ok": base_prov["ok"] and run_prov["ok"],
        "cgroup_limits_effective": effective.get("matches_requested") is True,
        "cgroup_empty_and_removed": cg_left_before_sweep == [] and cg_destroy.get("ok") is True,
        "resource_envelope_qualified_before_launch": qualification.get("ok") is True and qualification.get("decided_before_launch") is True,
        "bootstrap_termination_clean": res.clean and not sweeps_during_run,
        "required_evidence_complete": _required_evidence_complete(res, probes, fault, mode),
        "fixture_positive_control_before": fx_before.get("ok") is True,
        "fixture_positive_control_after": fx_after.get("ok") is True,
        "bootstrap_output_within_bounds": not res.stdout_truncated and res.killed_reason is None,
        "child_result_parsed": bool(child),
    }
    if fault:
        checks = dict(parent_checks)
        checks["child_failed_with_expected_code"] = res.exit_code == FAULT_EXPECTED_EXIT[fault]
        checks["probe_never_started"] = not probes
        status = "FAILED_CLOSED_AS_EXPECTED" if all(checks.values()) else "FAIL"
    else:
        checks = {k: bool(v) for k, v in (child.get("checks") or {}).items()}
        checks.update(parent_checks)
        checks["child_exit_zero"] = res.exit_code == 0
        checks["child_ns_differs_from_parent"] = bool(child_ns) and all(child_ns.get(k) != parent_before[k] for k in ("mnt", "net", "pid", "ipc"))
        checks["seccomp_loaded_matches_reviewed_policy"] = sp_att.get("seccomp_bpf_sha256") == pols["probe"]["bpf_sha256"] and sp_att.get("profile") == "probe"
        checks["resource_calibration_enforced"] = calibration.get("ok") is True
        checks["workload_cgroup_membership_verified"] = checks.get("res_cgroup_membership_all_controllers") is True and cg_left_before_sweep == []
        if kf_mode:
            # F03: the trust tmpfs existed only in the child's private mount namespace and is gone with it
            checks["kf_trust_mount_absent_after_teardown"] = (kernel_foundation.TRUST_SOURCE not in mi_after
                                                              and cleanup.get("newroot", {}).get("removed") is True)
        ok, _fails = preflight.evaluate_checks(checks, receipt_policy.required_checks(mode, None))
        status = "PASS" if ok else "FAIL"
    pgd = child.get("postgres")
    pg_summary = ({"status": "PASS" if status == "PASS" else "FAIL", "durability_claim": "none", **(pgd or {})}
                  if mode == "postgres-smoke" else {"status": "NOT_RUN_IN_THIS_MODE"})
    sp = (probes.get("sandbox_probe") or {}).get("result") or {}
    kf_summary = None
    if kf_mode:
        kfd = child.get("kernel_foundation") or {}
        kprobe = kfd.get("kernel_probe") or {}
        kf_summary = {"status": "PASS" if status == "PASS" else "FAIL", "contract": kernel_foundation.CONTRACT_VERSION,
                      "min_harness_version": kernel_foundation.MODE_HARNESS_VERSION,
                      "interpreter": kernel_foundation.APPROVED_INTERPRETER,
                      "snapshot": {"tree_sha256": kf_snap["tree_sha256"], "count": kf_snap["count"]},
                      "snapshot_tree_sha256_seen_by_probe": kprobe.get("snapshot_tree_sha256"),
                      "dependencies": {n: d["version"] for n, d in kf_deps["distributions"].items()},
                      "dependency_view": {"tree_sha256": kf_deps["tree_sha256"], "count": kf_deps["count"],
                                          "interpreter_sha256": kf_deps["interpreter"]["sha256"]},
                      "dependency_tree_sha256_seen_by_probe": kprobe.get("dependency_tree_sha256"),
                      "dependency_lock_sha256": kf_deps["lock"]["sha256"],
                      "dependency_wheelhouse_sha256": kf_deps["source"]["wheelhouse_sha256"],
                      "dependency_source": kf_deps["source"]["type"],
                      "dependency_lock_sha256_seen_by_probe": kprobe.get("dependency_lock_sha256"),
                      "interpreter_flags": list(kernel_foundation.INTERPRETER_FLAGS),
                      "test_manifest": {"count": kf_tests["count"], "sha256": kf_verified["test_manifest_sha256"],
                                        "source": kf_verified["test_manifest_source"]},
                      "tests": {"collected": len(kprobe.get("collected") or []), "outcomes": (kprobe.get("summary") or {}).get("outcomes"),
                                "pytest_exit": kprobe.get("pytest_exit")},
                      "inventory": kfd.get("inventory"), "teardown_ok": checks.get("pg_teardown_exact_identity") is True,
                      # 01B-2B-R2: identities of the pinned trust references this run was judged against
                      "trust_references": {"kernel_reference_sha256": kernel_bootstrap.KERNEL_TRUST_REFERENCE_SHA256,
                                           "runner_reference_sha256": kernel_bootstrap.RUNNER_TRUST_REFERENCE_SHA256,
                                           # 01B-2B-R3
                                           "platform_data_reference_sha256": kernel_bootstrap.PLATFORM_DATA_REFERENCE_SHA256},
                      "durability_claim": "none"}
    receipt = {
        "schema_version": RECEIPT_SCHEMA_VERSION, "run_id": run_id, "mode": mode, "fault_injection": fault,
        "started_utc": started, "finished_utc": utc_now(), "repository": repository_state(),
        "harness": {"version": HARNESS_VERSION, "snapshot_tree_sha256": snap["tree_sha256"], "snapshot_files": snap["files"],
                    "seccomp_policy_spec_sha256": {p: seccomp_policy.policy_hash(p) for p in seccomp_policy.PROFILES},
                    "nature": "trusted development/test harness for fixed probes"},
        "versions": tool_versions(bool(pgu)),
        "namespaces": {"parent_before": parent_before, "parent_after": parent_after, "child": child_ns,
                       "unshare_flags": argv[1:argv.index("--")]},
        "parent_mount_table": {"sha256_before": sha256_bytes(mi_before.encode()), "sha256_after": sha256_bytes(mi_after.encode()),
                               "unchanged": parent_checks["parent_mountinfo_unchanged"]},
        "child_mount_table": {"sha256_inherited": child.get("child_mountinfo_inherited_sha256"),
                              "sha256_after_masking": child.get("child_mountinfo_after_masking_sha256"),
                              "sha256_final": sha256_bytes(child["child_mountinfo_final"].encode()) if isinstance(child.get("child_mountinfo_final"), str) else None,
                              "platform_unmount_rcs": child.get("platform_unmount_rcs"), "mask_results": child.get("mask_results"),
                              "private_root_mountpoints": (child.get("private_root") or {}).get("mountpoints")},
        "mount_propagation": child.get("mount_propagation") or {},
        "protected_paths": {"masked_view": child.get("protected_paths_masked_view"), "private_view": child.get("protected_paths_root_view"),
                            "unprivileged_view": sp.get("protected_paths")},
        "visible_fuse_mounts": sp.get("visible_fuse", []),
        "writable_mount_inventory": sp.get("writable_mount_inventory", []),
        "identity": {"uid": sp.get("uid"), "gid": sp.get("gid"), "groups": sp.get("groups"), "status": sp.get("status"),
                     "privdrop_attestation": sp_att},
        "seccomp": {"policy_version": seccomp_policy.POLICY_VERSION,
                    "profiles": {p: {"spec_sha256": seccomp_policy.policy_hash(p), "bpf_sha256": i["bpf_sha256"],
                                     "bpf_instructions": i["bpf_instructions"]} for p, i in pols.items()},
                    "bpf_sha256_loaded_by_sandbox_probe": sp_att.get("seccomp_bpf_sha256"),
                    "status_field": (sp.get("status") or {}).get("Seccomp"), "attribution": child.get("seccomp_attribution"),
                    "libseccomp": pols["probe"]["libseccomp_version"], "bad_arch_action": pols["probe"]["bad_arch_action"]},
        "network": {k: (child.get("network") or {}).get(k) for k in
                    ("parent_net_ns", "child_net_ns", "interfaces", "ipv4_routes", "ipv6", "ipv6_status", "ipv6_reason",
                     "ipv6_doc_probe", "tcp_listeners", "cmdline")},
        "environment": {"allowlist_keys": sorted(env), **removed, "probe_env_keys": sp.get("env_keys")},
        "commands": commands if not fault else [c for c in commands if "probe" not in c],
        "postgres_smoke": pg_summary,
        **({"kernel_foundation": kf_summary} if kf_mode else {}),
        "cleanup": cleanup_summary,
        "checks": checks,
        "evidence_files": {},
        "overall_status": status,
        "limitations": LIMITATIONS,
        "child_exit": {"code": res.exit_code, "reason": child.get("exit_reason")},
        "resources": {k: resources_rep[k] for k in ("effective_limits", "calibration", "usage_at_end", "storage_budgets",
                                                    "membership_from_probe", "requested", "destroy", "qualification",
                                                    "members_left_before_sweep", "sweep", "termination", "cgroup_dirs")},
        "ipc": {k: ipc_rep[k] for k in ("parent_positive_before", "parent_positive_after", "child_negative_controls",
                                        "child_positive_controls", "view_socket_scan", "af_unix_in_probe_profile", "ipc_namespace")},
        "provenance": {"run_base_ok": base_prov["ok"], "run_root_ok": run_prov["ok"],
                       "backing": {k: base_prov.get(k) for k in ("mount", "block_device")}},
        "fd_hygiene": {"fixture": child.get("fd_fixture"), "sandbox_probe_attestation": {k: sp_att.get(k) for k in
                       ("inherited_fds_closed", "fd_close_method", "fds_at_exec", "cwd")}, "fds_at_probe_start": sp.get("fds_at_start")},
        "output_bounds": {"bootstrap": res.summary(), "containment": child.get("containment")},
        "unit_tests_in_sandbox": child.get("unit_tests_summary"),
    }
    failing = sorted(k for k, v in receipt["checks"].items() if v is not True)
    summary = "\n".join([
        f"ORCHESTRA EMPIRE Stage 01B-1-R3 harness run {run_id} (v{HARNESS_VERSION})",
        f"mode={mode} fault={fault} status={status}",
        f"child exit={res.exit_code} ({child.get('exit_reason')}) seconds={res.seconds}",
        f"parent ns before={parent_before} after={parent_after}",
        f"child ns={child_ns}",
        f"checks: {len(receipt['checks'])} total, failing={failing}",
        f"cgroup peak memory={cg_stats.get('memory.max_usage_in_bytes')} cpu_ns={cg_stats.get('cpuacct.usage_ns')}",
        f"cleanup ok={cleanup_summary['ok']}",
    ]) + "\n"
    rd.recheck()
    try:
        rpath = w.finalize(receipt, summary)
    except evidence.ReceiptError as exc:
        print(f"RECEIPT ERROR: {exc}", file=sys.stderr)
        try:
            rpath = w.finalize({**receipt, "overall_status": "FAIL", "receipt_validation_error": str(exc)[:4000]}, summary, validate=False)
        except evidence.ReceiptError:
            return "FAIL", ""
        return "FAIL", str(rpath)
    print(f"{status}: {rpath}", file=sys.stderr, flush=True)
    return status, str(rpath)


EXPECTED_TRUNCATION = {("containment_flood", "stdout")}  # the flood probe's purpose; its truncation is asserted, not hidden


def _required_evidence_complete(res, probes: dict, fault, mode: str) -> bool:
    """No acceptance-eligible receipt may rest on truncated required evidence (stdout or stderr), and
    (01B-2B-R1, F01) every reviewed probe of a main run must exist exactly once and end in the terminal
    state its (mode, probe) contract defines; a killed, timed-out, unreaped or unclean probe, a wrong or
    non-integer exit code, or session leftovers make the evidence incomplete, so the run cannot PASS."""
    if res.stdout_truncated or res.stderr_truncated or res.killed_reason is not None or not res.clean:
        return False
    for name, pr in (probes or {}).items():
        for stream in ("stdout", "stderr"):
            if pr.get(f"{stream}_truncated") and (name, stream) not in EXPECTED_TRUNCATION:
                return False
    if fault is None:
        if not isinstance(probes, dict) or set(probes) != set(receipt_policy.PROBES[mode]):
            return False
        if any(receipt_policy.terminal_findings(mode, name, pr) for name, pr in probes.items()):
            return False
        # 01B-2B-R2 (A1): a self-test can only PASS when the in-sandbox runner report matches the TRUSTED
        # per-context ID set exactly (the producer applies the same predicate as both verifiers)
        if mode == "self-test" and receipt_policy.unit_test_findings(probes.get("unit_tests"), HARNESS_VERSION):
            return False
    return True


def _blocked_before_workload(run_id, mode, fault, rd, evidence_dir, cgs, fx, owned, started, feas, effective, requested,
                             calibration, qualification, base_prov, run_prov) -> tuple[str, str]:
    """G1: the envelope did not qualify. No namespace, probe or database was started. Write a
    structured failure record (NOT an acceptance receipt), tear down only owned objects, return
    RESOURCE_CONTAINMENT_BLOCKED."""
    # v5: when no cgroup was ever created there is no cleanup evidence; it is represented explicitly as
    # not attempted (ok None), never as a successful cleanup.
    destroy = cgs.destroy(bounded_io.TerminationBudget(bounded_io.TERM_BUDGET_S, reason="blocked-run teardown")) \
        if cgs.created else {"attempted": False, "reason": "no_cgroup_created", "ok": None,
                             "operator_intervention_required": False}
    owned["cgroups_destroyed"] = True
    fx_close = fx.close()
    owned["fixture_closed"] = True
    cleanup = {}
    for name in ("snapshot", "newroot"):
        try:
            cleanup[name] = rd.remove_child_tree(name)
        except (OSError, RuntimeError, ValueError) as exc:
            cleanup[name] = f"error: {exc}"
    record = {"record_type": "resource_qualification_failure", "status": "RESOURCE_CONTAINMENT_BLOCKED", "run_id": run_id,
              "mode": mode, "fault_injection": fault, "started_utc": started, "finished_utc": utc_now(),
              "workload_started": False, "database_provisioning_started": False,
              "qualification": qualification, "requested": requested, "effective_limits": effective,
              "calibration": calibration, "feasibility": feas, "cgroup_destroy": destroy, "fixture_cleanup": fx_close,
              "path_cleanup": cleanup, "provenance": {"run_base_ok": base_prov.get("ok"), "run_root_ok": run_prov.get("ok")},
              "operator_intervention_required": destroy.get("operator_intervention_required") is not False,
              "harness_version": HARNESS_VERSION,
              "note": "Not a receipt; never acceptance evidence."}
    rd.recheck()
    data = json.dumps(record, indent=1, sort_keys=True, default=str).encode()
    path = os.path.join(evidence_dir, "resource_qualification_failure.json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    fd = os.open(path + ".sha256", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(f"{sha256_bytes(data)}  resource_qualification_failure.json\n")
    print(f"RESOURCE_CONTAINMENT_BLOCKED (no workload started): {path}", file=sys.stderr, flush=True)
    return "RESOURCE_CONTAINMENT_BLOCKED", path


# ----------------------------------------------------------------------------------------- commands

def cmd_preflight(_args) -> int:
    rep = preflight.host_preflight(need_postgres=True)
    print(json.dumps(rep, indent=1, sort_keys=True, default=str))
    if not rep["checks"]["aggregate_resource_controls"]["ok"]:
        return EXIT_RESOURCE_BLOCKED
    return EXIT_OK if rep["ready"] else EXIT_PREFLIGHT


def _require(need_pg: bool) -> tuple[dict | None, int]:
    rep = preflight.host_preflight(need_postgres=need_pg)
    if not rep["checks"]["aggregate_resource_controls"]["ok"]:
        print(json.dumps({"status": "RESOURCE_CONTAINMENT_BLOCKED", "detail": rep["checks"]["aggregate_resource_controls"]}, indent=1))
        return None, EXIT_RESOURCE_BLOCKED
    if not rep["ready"]:
        print(json.dumps(rep, indent=1, sort_keys=True, default=str))
        print("PREFLIGHT FAILED: nothing was started.", file=sys.stderr)
        return None, EXIT_PREFLIGHT
    return rep, EXIT_OK


def _session_record(name: str, rec: dict) -> str:
    _ensure_run_base()
    path = os.path.join(RUN_BASE, f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{name}-session-{secrets.token_hex(3)}.json")
    data = json.dumps(rec, indent=1, sort_keys=True, default=str).encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    fd = os.open(path + ".sha256", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(f"{sha256_bytes(data)}  {os.path.basename(path)}\n")
    return path


def cmd_self_test(_args) -> int:
    rep, code = _require(False)
    if rep is None:
        return code
    runs = []
    status, path = run_isolated("self-test")
    runs.append({"kind": "isolation-probes", "fault": None, "status": status, "receipt": path, "expected": "PASS"})
    if status == "RESOURCE_CONTAINMENT_BLOCKED":
        print(json.dumps({"overall": "RESOURCE_CONTAINMENT_BLOCKED", "runs": runs}, indent=1))
        return EXIT_RESOURCE_BLOCKED
    for f in FAULTS:
        s, p = run_isolated("self-test", fault=f)
        runs.append({"kind": "deliberate-preflight-failure", "fault": f, "status": s, "receipt": p,
                     "expected": "FAILED_CLOSED_AS_EXPECTED"})
    ok = all(r["status"] == r["expected"] for r in runs)
    rec = {"command": "self-test", "harness_version": HARNESS_VERSION, "host_preflight": rep, "runs": runs,
           "overall": "PASS" if ok else "FAIL", "utc": utc_now(), "python": sys.executable}
    print(json.dumps({"overall": rec["overall"], "runs": runs, "session_record": _session_record("self-test", rec)}, indent=1))
    return EXIT_OK if ok else EXIT_ISOLATION


def cmd_postgres_smoke(_args) -> int:
    rep = preflight.host_preflight(need_postgres=True)
    if not (rep["checks"].get("postgres_binaries_present", {}).get("ok") and rep["checks"].get("postgres_os_identity", {}).get("ok")):
        print(json.dumps({"status": "POSTGRES_SMOKE_BLOCKED", "missing": {k: v for k, v in rep["checks"].items() if k.startswith("postgres")},
                          "note": "Nothing was installed."}, indent=1, sort_keys=True))
        return EXIT_PG_BLOCKED
    rep2, code = _require(True)
    if rep2 is None:
        return code
    status, path = run_isolated("postgres-smoke")
    if status == "RESOURCE_CONTAINMENT_BLOCKED":
        print(json.dumps({"status": status, "record": path, "note": "no database was provisioned"}, indent=1))
        return EXIT_RESOURCE_BLOCKED
    rec = {"command": "postgres-smoke", "status": status, "receipt": path, "host_preflight": rep2, "utc": utc_now(), "python": sys.executable}
    print(json.dumps({"status": status, "receipt": path, "session_record": _session_record("postgres-smoke", rec)}, indent=1))
    return EXIT_OK if status == "PASS" else EXIT_ISOLATION


def cmd_kernel_foundation(_args) -> int:
    # F02 (01B-2A-R1): the parent of the kernel-foundation mode must itself start without site initialization
    if sys.flags.isolated != 1 or sys.flags.no_site != 1 or not sys.dont_write_bytecode:
        print(json.dumps({"status": "KERNEL_FOUNDATION_BLOCKED",
                          "reason": "run the launcher as: python3 -I -S -B tools/empire_harness/launcher.py kernel-foundation",
                          "note": "Nothing was started."}, indent=1, sort_keys=True))
        return EXIT_KERNEL_BLOCKED
    rep = preflight.host_preflight(need_postgres=True)
    if not (rep["checks"].get("postgres_binaries_present", {}).get("ok") and rep["checks"].get("postgres_os_identity", {}).get("ok")):
        print(json.dumps({"status": "KERNEL_FOUNDATION_BLOCKED", "reason": "postgres prerequisites missing",
                          "note": "Nothing was installed or started."}, indent=1, sort_keys=True))
        return EXIT_KERNEL_BLOCKED
    problems = kernel_foundation.dependency_plan_problems()
    if problems:
        print(json.dumps({"status": "KERNEL_FOUNDATION_BLOCKED", "problems": problems,
                          "note": "Nothing was installed or started; dependency approval is a separate decision."}, indent=1, sort_keys=True))
        return EXIT_KERNEL_BLOCKED
    rep2, code = _require(True)
    if rep2 is None:
        return code
    try:
        status, path = run_isolated(kernel_foundation.MODE)
    except kernel_foundation.KernelBlocked as exc:
        print(json.dumps({"status": "KERNEL_FOUNDATION_BLOCKED", "detail": str(exc), "note": "no workload was started"}, indent=1))
        return EXIT_KERNEL_BLOCKED
    if status == "RESOURCE_CONTAINMENT_BLOCKED":
        print(json.dumps({"status": status, "record": path, "note": "no database was provisioned"}, indent=1))
        return EXIT_RESOURCE_BLOCKED
    rec = {"command": "kernel-foundation", "status": status, "receipt": path, "host_preflight": rep2, "utc": utc_now(),
           "python": sys.executable}
    print(json.dumps({"status": status, "receipt": path, "session_record": _session_record("kernel-foundation", rec)}, indent=1))
    return EXIT_OK if status == "PASS" else EXIT_ISOLATION


def cmd_verify(args) -> int:
    rep = evidence.verify_receipt(args.receipt)
    print(json.dumps(rep, indent=1, sort_keys=True, default=str))
    if rep.get("historical"):
        # historical (v1-v4): integrity verified, never acceptance. Integrity failure stays EXIT_RECEIPT.
        return EXIT_RECEIPT_HISTORICAL if rep.get("integrity_ok") else EXIT_RECEIPT
    return EXIT_OK if rep["ok"] else EXIT_RECEIPT


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="launcher.py", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n", 1)[1])
    ap.add_argument("--version", action="version", version=f"empire-harness {HARNESS_VERSION} (receipt schema {RECEIPT_SCHEMA_VERSION})")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("preflight", help="read-only readiness report").set_defaults(fn=cmd_preflight)
    sub.add_parser("self-test", help="isolated probe run + deliberate-failure runs").set_defaults(fn=cmd_self_test)
    sub.add_parser("postgres-smoke", help="disposable PostgreSQL smoke run").set_defaults(fn=cmd_postgres_smoke)
    sub.add_parser("kernel-foundation", help="fixed Kernel foundation probe (0.5.6; no arguments; execution not authorized)").set_defaults(fn=cmd_kernel_foundation)
    v = sub.add_parser("verify-receipt", help="verify a receipt and its evidence hashes")
    v.add_argument("receipt")
    v.set_defaults(fn=cmd_verify)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except resources.ResourceBlocked as exc:
        print(json.dumps({"status": "RESOURCE_CONTAINMENT_BLOCKED", "detail": str(exc)}))
        return EXIT_RESOURCE_BLOCKED
    except Exception as exc:  # noqa: BLE001 - fail closed with a clear message
        print(f"INTERNAL ERROR (fail closed): {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_INTERNAL


if __name__ == "__main__":
    sys.exit(main())
