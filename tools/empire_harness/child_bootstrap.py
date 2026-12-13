"""Trusted bootstrap: PID 1 of the fresh mount+net+pid+ipc namespaces created by the launcher.

Reads one JSON config on stdin, prints one JSON result on stdout. It performs ONLY the fixed setup
steps below; there is no generic "run a shell as root" path. Every failure exits with a dedicated
code before any probe/test command is started (fail closed).

  0  guard: child mnt/net/pid/ipc namespace IDs must differ from the parent's -> else exit 90
  1  record inherited mount table
  2  mount --make-rprivate / ; no shared:/master: may remain                  -> else exit 91
  3  platform mounts: refuse FUSE outside protected roots                      -> else exit 92
     unmount everything under protected roots, deepest first                  -> else exit 93
     cover each existing protected root with an empty ro tmpfs; verify        -> else exit 94
  4  PRIVATE ROOT (R1): build a new tmpfs root containing only read-only /usr, a minimal synthesized
     /etc, a bound minimal /dev, a fresh /proc, the read-only harness snapshot and size+inode limited
     tmpfs areas (scratch; pg; quota fixture); pivot_root into it and detach the old root, so /run,
     /var, /tmp, /dev/shm, /home, /mnt ... of the host simply do not exist in the child  -> else exit 89
     verify the view: expected mounts only, sensitive paths absent, fixture unresolvable, no socket
     inode anywhere in the view, only scratch(/pg/quota) writable                  -> else exit 88 / 95
  5  network: private, loopback-only interface list, no IPv4/IPv6 route         -> else exit 96
  6  environment allowlist                                                      -> else exit 97
  7  fixed probes through privilege_drop.py (uid != 0, no caps, no_new_privs, seccomp profile,
     only stdio fds), each in its own session with a deadline and bounded output
  8  reap, verify no process from this run remains besides PID 1
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import stat
import sys
import time

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

from empire_harness import bounded_io, environment, mount_isolation, network_isolation  # noqa: E402
from empire_harness.common import (  # noqa: E402
    CHILD_CHECKS_FAILED, CHILD_CONFIG, CHILD_ENV, CHILD_GUARD_NS, CHILD_IPC_VIEW, CHILD_MASK_VERIFY, CHILD_NETWORK,
    CHILD_PRIVATE_ROOT, CHILD_PROPAGATION, CHILD_SEAL, CHILD_UNEXPECTED_FUSE, CHILD_UNMOUNT, DEV_NODES, ETC_ALLOWLIST,
    IPC_SENSITIVE_PATHS, MASK_SOURCE, PG_BYTES, PG_INODES, PROBE_STREAM_CAP, PROBE_STREAM_HARD_CAP, PROBE_TIMEOUT_S,
    PROTECTED_PATHS, PROTECTED_ROOTS, QUOTA_FIXTURE_BYTES, QUOTA_FIXTURE_INODES, ROOT_VIEW_BYTES, ROOT_VIEW_INODES,
    SCRATCH_BYTES, SCRATCH_INODES, TRUST_BYTES, TRUST_INODES, TRUST_SOURCE, VIEW_HARNESS, VIEW_PG, VIEW_QUOTA,
    VIEW_SCRATCH, VIEW_SNAPSHOT, VIEW_TRUST,
    namespaces_private, ns_ids, sha256_bytes, utc_now,
)

LOG: list[str] = []
RESULT: dict = {"steps": [], "checks": {}, "probes": {}, "started_utc": utc_now()}
SECRETS: list[str] = []


def log(msg: str) -> None:
    line = f"[{utc_now()}] {msg}"
    LOG.append(line)
    print(line, file=sys.stderr, flush=True)


def scrub(text: str) -> str:
    for s in SECRETS:
        text = text.replace(s, "[REDACTED]")
    return text


def emit_and_exit(code: int, reason: str = "") -> None:
    RESULT["exit_code"] = code
    RESULT["exit_reason"] = reason
    RESULT["finished_utc"] = utc_now()
    RESULT["log"] = LOG
    data = scrub(json.dumps(RESULT, sort_keys=True, default=str))
    sys.stdout.write(data)
    sys.stdout.flush()
    os._exit(code)


def fail(code: int, reason: str) -> None:
    log(f"FAIL-CLOSED ({code}): {reason}")
    emit_and_exit(code, reason)


def _sid(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/stat") as fh:
            data = fh.read()
        return int(data[data.rindex(")") + 2:].split()[3])
    except (OSError, ValueError):
        return None


def _reap(wait_s: float = 2.0) -> list[int]:
    """Reap exited orphans re-parented to PID 1 (never blocks on a running process)."""
    reaped, deadline = [], time.monotonic() + wait_s
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return reaped
        if pid:
            reaped.append(pid)
            continue
        zombies = [p for p in _pids() if p != 1 and _state(p) == "Z"]
        if not zombies or time.monotonic() > deadline:
            return reaped
        time.sleep(0.05)


def _state(pid: int) -> str | None:
    try:
        with open(f"/proc/{pid}/stat") as fh:
            data = fh.read()
        return data[data.rindex(")") + 2]
    except (OSError, ValueError):
        return None


def _pids() -> list[int]:
    return sorted(int(p) for p in os.listdir("/proc") if p.isdigit())


def main() -> None:
    try:
        cfg = json.loads(sys.stdin.read())
        parent_ns = cfg["parent_ns"]
        evidence_dir, snapshot_host, newroot = cfg["evidence_dir"], cfg["snapshot"], cfg["newroot"]
        mode, fault = cfg["mode"], cfg.get("fault")
        tu, tg = cfg["test_uid"], cfg["test_gid"]
    except (ValueError, KeyError) as exc:
        fail(CHILD_CONFIG, f"bad config: {exc}")
    RESULT["mode"], RESULT["fault"] = mode, fault
    pg_mode = mode in ("postgres-smoke", "kernel-foundation")  # kernel-foundation uses the same private PG tmpfs
    kf_mode = mode == "kernel-foundation"
    # F02 (01B-2A-R1): every Python subprocess of the kernel-foundation mode starts with -I -S -B
    pyflags = ["-I", "-S", "-B"] if kf_mode else ["-I", "-B"]

    # ---- 0. guard -------------------------------------------------------------------------------
    child = ns_ids()
    if fault == "ns-collision":
        log("FAULT INJECTION ns-collision: pretending the parent namespace IDs equal ours")
        parent_ns = dict(child)
    RESULT["namespaces"] = {"parent": parent_ns, "child": child, "pid_of_bootstrap": os.getpid()}
    for k, private in namespaces_private(parent_ns, child).items():
        RESULT["checks"][f"ns_{k}_private"] = private
    if not all(RESULT["checks"][f"ns_{k}_private"] for k in ("mnt", "net", "pid", "ipc")):
        fail(CHILD_GUARD_NS, f"namespace not private: parent={parent_ns} child={child}")
    log(f"GUARD OK parent={parent_ns} child={child}")

    def guard():
        now = ns_ids()
        if any(now[k] == parent_ns[k] for k in ("mnt", "net", "pid", "ipc")):
            raise SystemExit(CHILD_GUARD_NS)

    ops = mount_isolation.MountOps(guard, log)

    # ---- 1. inherited mount table ------------------------------------------------------------------
    inherited = mount_isolation.read_mountinfo_text()
    RESULT["child_mountinfo_inherited"] = inherited
    RESULT["child_mountinfo_inherited_sha256"] = sha256_bytes(inherited.encode())
    mounts = mount_isolation.parse_mountinfo(inherited)

    # ---- 2. propagation ------------------------------------------------------------------------------
    rc = ops.make_rprivate()
    after_priv = mount_isolation.parse_mountinfo(mount_isolation.read_mountinfo_text())
    peers = mount_isolation.peers(after_priv)
    RESULT["mount_propagation"] = {"make_rprivate_rc": rc, "remaining_peers": peers,
                                   "inherited_peer_count": len(mount_isolation.peers(mounts))}
    RESULT["checks"]["propagation_private"] = rc == 0 and not peers
    if not RESULT["checks"]["propagation_private"]:
        fail(CHILD_PROPAGATION, f"propagation not private: rc={rc} peers={peers}")

    # ---- 3. platform mounts --------------------------------------------------------------------------
    mounts = after_priv
    if fault == "unexpected-fuse":
        log("FAULT INJECTION unexpected-fuse: adding a synthetic FUSE record outside protected roots")
        mounts = mounts + [mount_isolation.Mount(999999, 1, "0:999", "/", "/srv/injected-fuse", ("rw",), (), "fuse.injected", "fault-injection")]
    unexpected = mount_isolation.unexpected_fuse(mounts, PROTECTED_ROOTS)
    RESULT["unexpected_fuse"] = [m.as_dict() for m in unexpected]
    RESULT["checks"]["no_unexpected_fuse"] = not unexpected
    if unexpected:
        fail(CHILD_UNEXPECTED_FUSE, f"FUSE mount(s) outside protected roots: {[m.mountpoint for m in unexpected]}")
    targets = mount_isolation.unmount_order(mount_isolation.protected_mounts(mounts, PROTECTED_ROOTS))
    RESULT["platform_unmount_targets"] = [m.as_dict() for m in targets]
    unmount_rcs = {f"{m.mount_id}:{m.mountpoint}": ops.unmount(m.mountpoint) for m in targets}
    RESULT["platform_unmount_rcs"] = unmount_rcs
    RESULT["checks"]["platform_unmounts_ok"] = all(v == 0 for v in unmount_rcs.values())
    if not RESULT["checks"]["platform_unmounts_ok"]:
        fail(CHILD_UNMOUNT, f"unmount failed: {unmount_rcs}")
    mask_results = {}
    for root in PROTECTED_ROOTS:
        mask_results[root] = ops.mask(root) if os.path.isdir(root) and not os.path.islink(root) else "absent"
    RESULT["mask_results"] = mask_results
    masked_text = mount_isolation.read_mountinfo_text()
    masked = mount_isolation.parse_mountinfo(masked_text)
    RESULT["child_mountinfo_after_masking"] = masked_text
    RESULT["child_mountinfo_after_masking_sha256"] = sha256_bytes(masked_text.encode())
    under = mount_isolation.protected_mounts(masked, PROTECTED_ROOTS)
    paths = {p: mount_isolation.path_state(p) for p in PROTECTED_PATHS}
    RESULT["protected_paths_masked_view"] = paths
    ok_masks = True
    for root in PROTECTED_ROOTS:
        if mask_results[root] == "absent":
            ok_masks &= not os.path.isdir(root)
            continue
        mine = [m for m in under if m.mountpoint == root]
        ok_masks &= (mask_results[root] == 0 and len(mine) == 1 and mine[0].fstype == "tmpfs" and mine[0].read_only
                     and mine[0].source == MASK_SOURCE and paths[root].get("listdir") == []
                     and paths[root].get("statvfs_readonly") is True and paths[root].get("access_W_OK") is False)
    RESULT["checks"]["protected_roots_masked_ro_empty"] = bool(ok_masks)
    RESULT["checks"]["no_writable_platform_mount"] = not [m for m in under if not m.read_only]
    if not (ok_masks and RESULT["checks"]["no_writable_platform_mount"]):
        fail(CHILD_MASK_VERIFY, "protected mount masking could not be verified")

    # ---- 4. private root (R1) -------------------------------------------------------------------------
    allow_writable = [VIEW_SCRATCH, VIEW_QUOTA] + ([VIEW_PG] if pg_mode else []) + ([VIEW_TRUST] if kf_mode else [])
    pr: dict = {"ops": {}}
    rcs = pr["ops"]
    try:
        rcs["root_tmpfs"] = ops.tmpfs(newroot, f"size={ROOT_VIEW_BYTES},nr_inodes={ROOT_VIEW_INODES},mode=0755,nosuid,nodev", "empire-harness-root")
        skeleton = ["usr", "etc", "proc", "dev", ".oldroot", "harness", "harness/snapshot", "harness/scratch", "harness/quota"]
        if pg_mode:
            skeleton.append("harness/pg")
        if kf_mode:
            skeleton.append("harness/trust")
        if fault == "visible-socket":
            skeleton.append("harness/injected")
        for d in skeleton:
            os.mkdir(os.path.join(newroot, d), 0o755)
        links = {}
        for name in ("bin", "sbin", "lib", "lib32", "lib64", "libx32"):
            host = "/" + name
            if os.path.islink(host):
                os.symlink(os.readlink(host), os.path.join(newroot, name))
                links[name] = os.readlink(host)
            elif os.path.isdir(host):
                os.mkdir(os.path.join(newroot, name), 0o755)
                rcs[f"bind_{name}"] = ops.bind(host, os.path.join(newroot, name))
                rcs[f"ro_{name}"] = ops.remount_bind(os.path.join(newroot, name), "ro,nosuid,nodev")
                links[name] = "bound-ro"
        pr["top_level_links"] = links
        etc_copied = []
        for f in ETC_ALLOWLIST:
            src = os.path.join("/etc", f)
            if os.path.isfile(src) and not os.path.islink(src):
                shutil.copyfile(src, os.path.join(newroot, "etc", f), follow_symlinks=False)
                os.chmod(os.path.join(newroot, "etc", f), 0o644)
                etc_copied.append(f)
        os.symlink("/usr/share/zoneinfo/Etc/UTC", os.path.join(newroot, "etc", "localtime"))
        pr["etc_synthesized_from"] = etc_copied
        rcs["bind_usr"] = ops.bind("/usr", os.path.join(newroot, "usr"))
        rcs["ro_usr"] = ops.remount_bind(os.path.join(newroot, "usr"), "ro,nosuid,nodev")
        dev = os.path.join(newroot, "dev")
        rcs["dev_tmpfs"] = ops.tmpfs(dev, "size=64k,nr_inodes=64,mode=0755,nosuid,noexec", "empire-harness-dev")
        for n in DEV_NODES:
            open(os.path.join(dev, n), "w").close()
            rcs[f"bind_dev_{n}"] = ops.bind(f"/dev/{n}", os.path.join(dev, n))
            rcs[f"ro_dev_{n}"] = ops.remount_bind(os.path.join(dev, n), "ro,nosuid,noexec")
        for name, target in (("fd", "/proc/self/fd"), ("stdin", "/proc/self/fd/0"), ("stdout", "/proc/self/fd/1"), ("stderr", "/proc/self/fd/2")):
            os.symlink(target, os.path.join(dev, name))
        rcs["ro_dev"] = ops.remount_bind(dev, "ro,nosuid,noexec")
        rcs["proc"] = ops.proc(os.path.join(newroot, "proc"))
        rcs["bind_snapshot"] = ops.bind(snapshot_host, os.path.join(newroot, "harness/snapshot"))
        rcs["ro_snapshot"] = ops.remount_bind(os.path.join(newroot, "harness/snapshot"), "ro,nosuid,nodev")
        rcs["scratch_tmpfs"] = ops.tmpfs(os.path.join(newroot, "harness/scratch"),
                                         f"size={SCRATCH_BYTES},nr_inodes={SCRATCH_INODES},mode=0700,uid={tu},gid={tg},nosuid,nodev",
                                         "empire-harness-scratch")
        rcs["quota_tmpfs"] = ops.tmpfs(os.path.join(newroot, "harness/quota"),
                                       f"size={QUOTA_FIXTURE_BYTES},nr_inodes={QUOTA_FIXTURE_INODES},mode=0700,uid={tu},gid={tg},nosuid,nodev,noexec",
                                       "empire-harness-quota")
        if pg_mode:
            rcs["pg_tmpfs"] = ops.tmpfs(os.path.join(newroot, "harness/pg"),
                                        f"size={PG_BYTES},nr_inodes={PG_INODES},mode=0711,uid={cfg['pg_uid']},gid={cfg['pg_gid']},nosuid,nodev",
                                        "empire-harness-pg")
        if kf_mode:
            # F03: independent root-owned tmpfs for the trusted descriptor (never inside the PG tmpfs)
            rcs["trust_tmpfs"] = ops.tmpfs(os.path.join(newroot, "harness/trust"),
                                           f"size={TRUST_BYTES},nr_inodes={TRUST_INODES},mode=0755,uid=0,gid=0,nosuid,nodev,noexec",
                                           TRUST_SOURCE)
        if fault == "visible-socket":
            log("FAULT INJECTION visible-socket: exposing the parent's synthetic fixture inside the view")
            rcs["bind_injected"] = ops.bind(cfg["fixture"]["dir"], os.path.join(newroot, "harness/injected"))
        rcs["ro_root"] = ops.remount_bind(newroot, "ro,nosuid,nodev")
        rcs["pivot_root"] = ops.pivot(newroot, os.path.join(newroot, ".oldroot"))
        os.chdir("/")
        rcs["detach_old_root"] = ops.umount_lazy("/.oldroot")
        rcs["ro_proc"] = ops.remount_bind("/proc", "ro,nosuid,nodev,noexec")
    except (OSError, SystemExit) as exc:
        RESULT["private_root"] = pr
        fail(CHILD_PRIVATE_ROOT, f"private root construction failed: {exc}")
    sys.path.insert(0, VIEW_SNAPSHOT)
    # 01B-2B-R2 (B5 readiness defect): the package object was imported from the pre-pivot snapshot path, which no
    # longer exists after pivot_root; without this, every LATER submodule import (receipt_policy for the exact-ID
    # unit-test decision, kernel_foundation_child in kernel mode) failed with ImportError. Point the package at the
    # same verified, read-only snapshot as seen from the private root (identical bytes, bind-mounted).
    import empire_harness as _pkg
    _pkg.__path__[:] = [os.path.join(VIEW_SNAPSHOT, "empire_harness")]
    RESULT["checks"]["private_root_built"] = all(v == 0 for v in rcs.values())
    if not RESULT["checks"]["private_root_built"]:
        RESULT["private_root"] = pr
        fail(CHILD_PRIVATE_ROOT, f"private root mount operation failed: {rcs}")

    # ---- 4b. verify the private view -----------------------------------------------------------------
    final_text = mount_isolation.read_mountinfo_text()
    final = mount_isolation.parse_mountinfo(final_text)
    RESULT["child_mountinfo_final"] = final_text
    expected_mps = {"/", "/usr", "/dev", "/proc", VIEW_SNAPSHOT, VIEW_SCRATCH, VIEW_QUOTA, *[f"/dev/{n}" for n in DEV_NODES]}
    expected_mps |= {"/" + k for k, v in pr["top_level_links"].items() if v == "bound-ro"}
    if pg_mode:
        expected_mps.add(VIEW_PG)
    if kf_mode:
        expected_mps.add(VIEW_TRUST)
    if fault == "visible-socket":
        expected_mps.add(VIEW_HARNESS + "/injected")
    actual_mps = {m.mountpoint for m in final}
    pr["mountpoints"] = sorted(actual_mps)
    pr["unexpected_mounts"] = sorted(actual_mps - expected_mps)
    pr["missing_mounts"] = sorted(expected_mps - actual_mps)
    RESULT["checks"]["private_root_only_expected_mounts"] = not pr["unexpected_mounts"] and not pr["missing_mounts"]
    RESULT["checks"]["old_root_detached"] = not any(m.mountpoint.startswith("/.oldroot") for m in final) and os.listdir("/.oldroot") == []
    view_paths = {p: mount_isolation.path_state(p) for p in PROTECTED_PATHS}
    RESULT["protected_paths_root_view"] = view_paths
    RESULT["checks"]["protected_paths_not_writable"] = not any(v["exists"] for v in view_paths.values())
    RESULT["checks"]["no_fuse_visible"] = not mount_isolation.visible_fuse(final)
    sensitive = {p: os.path.lexists(p) for p in IPC_SENSITIVE_PATHS}
    pr["ipc_sensitive_paths_present"] = sensitive
    RESULT["checks"]["ipc_sensitive_paths_absent"] = not any(sensitive.values())
    fx = cfg.get("fixture") or {}
    fx_seen = {k: os.path.lexists(v) for k, v in fx.items() if k in ("dir", "socket", "marker")}
    pr["fixture_paths_resolvable"] = fx_seen
    RESULT["checks"]["fixture_paths_unresolvable"] = len(fx_seen) == 3 and not any(fx_seen.values())
    RESULT["checks"]["host_run_root_unresolvable"] = not os.path.lexists(cfg["run_root"]) and not os.path.lexists(evidence_dir)
    pr["etc_listing"] = sorted(os.listdir("/etc"))
    RESULT["checks"]["etc_minimal"] = set(pr["etc_listing"]) <= set(ETC_ALLOWLIST) | {"localtime"}
    t0 = time.monotonic()
    scan = mount_isolation.scan_for_sockets("/", skip=("/proc",))
    scan["seconds"] = round(time.monotonic() - t0, 3)
    RESULT["view_socket_scan"] = scan
    RESULT["private_root"] = pr
    if scan["sockets"] or not scan["complete"]:
        RESULT["checks"]["view_has_no_socket_inodes"] = False
        fail(CHILD_IPC_VIEW, f"socket inode(s) visible in the private view: {scan['sockets'][:10]} complete={scan['complete']}")
    RESULT["checks"]["view_has_no_socket_inodes"] = True
    inventory = mount_isolation.writable_inventory(final)
    RESULT["workspace"] = {"allow_writable": allow_writable, "writable_inventory_root_view": inventory}
    RESULT["checks"]["seal_ok"] = all(m.read_only for m in mount_isolation.reachable_mounts(final) if m.mountpoint not in allow_writable)
    RESULT["checks"]["writable_inventory_only_allowlisted"] = sorted(w["mountpoint"] for w in inventory) == sorted(allow_writable)
    budgets = {}
    for mp, b, i in ((VIEW_SCRATCH, SCRATCH_BYTES, SCRATCH_INODES), (VIEW_QUOTA, QUOTA_FIXTURE_BYTES, QUOTA_FIXTURE_INODES),
                     *([(VIEW_PG, PG_BYTES, PG_INODES)] if pg_mode else []),
                     *([(VIEW_TRUST, TRUST_BYTES, TRUST_INODES)] if kf_mode else []), ("/", ROOT_VIEW_BYTES, ROOT_VIEW_INODES)):
        st = os.statvfs(mp)
        budgets[mp] = {"bytes": st.f_blocks * st.f_frsize, "inodes": st.f_files, "expected_bytes": b, "expected_inodes": i,
                       "readonly": bool(st.f_flag & os.ST_RDONLY)}
    RESULT["storage_budgets"] = budgets
    RESULT["checks"]["storage_budgets_effective"] = all(v["bytes"] == v["expected_bytes"] and v["inodes"] == v["expected_inodes"]
                                                        for v in budgets.values())
    if kf_mode:
        # F03: the trust mount is its own root:root 0755 tmpfs on a device distinct from /harness and /harness/pg
        tst = os.lstat(VIEW_TRUST)
        RESULT["trust_mount"] = {"uid": tst.st_uid, "gid": tst.st_gid, "mode": oct(tst.st_mode & 0o7777),
                                 "dev": tst.st_dev, "harness_dev": os.lstat(VIEW_HARNESS).st_dev, "pg_dev": os.lstat(VIEW_PG).st_dev,
                                 "entries": [{"source": m.source, "fstype": m.fstype, "options": sorted(m.mount_opts)}
                                             for m in final if m.mountpoint == VIEW_TRUST]}
        tm = RESULT["trust_mount"]
        RESULT["checks"]["kf_trust_mount_owned_root"] = (
            stat.S_ISDIR(tst.st_mode) and (tst.st_uid, tst.st_gid) == (0, 0) and (tst.st_mode & 0o7777) == 0o755
            and tm["dev"] not in (tm["harness_dev"], tm["pg_dev"]) and len(tm["entries"]) == 1
            and tm["entries"][0]["source"] == TRUST_SOURCE and tm["entries"][0]["fstype"] == "tmpfs"
            and {"nosuid", "nodev", "noexec"} <= set(tm["entries"][0]["options"]))
    view_checks = ("private_root_only_expected_mounts", "old_root_detached", "protected_paths_not_writable", "no_fuse_visible",
                   "ipc_sensitive_paths_absent", "fixture_paths_unresolvable", "host_run_root_unresolvable", "etc_minimal",
                   "seal_ok", "writable_inventory_only_allowlisted", "storage_budgets_effective")
    if not all(RESULT["checks"][k] for k in view_checks):
        fail(CHILD_SEAL, f"private view verification failed: {[k for k in view_checks if not RESULT['checks'][k]]}")

    # ---- 5. network ------------------------------------------------------------------------------------
    override = {"socket": "EINVAL", "proc": {}} if fault == "ipv6-unknown" else None
    if override:
        log("FAULT INJECTION ipv6-unknown: forcing an inconsistent IPv6 evidence set")
    net = network_isolation.collect_state(parent_ns["net"], ipv6_override=override)
    ok, fails = network_isolation.evaluate(net)
    RESULT["network"] = net
    RESULT["network_failures"] = fails
    RESULT["checks"]["network_ok"] = ok
    if not ok:
        fail(CHILD_NETWORK, f"network isolation not established: {fails}")

    with open("/proc/1/cmdline", "rb") as fh:
        pid1 = fh.read().replace(b"\0", b" ").decode(errors="replace")
    RESULT["checks"]["proc_is_child_pid_ns"] = os.getpid() == 1 and "child_bootstrap.py" in pid1

    # ---- 6. environment -----------------------------------------------------------------------------
    home, tmpd = os.path.join(VIEW_SCRATCH, "home"), os.path.join(VIEW_SCRATCH, "tmp")
    for d in (home, tmpd):
        os.mkdir(d, 0o700)
        os.chown(d, tu, tg)
    env = environment.build_child_env(home=home, tmpdir=tmpd, mode=mode, run_id=cfg["run_id"])
    if fault == "inherited-secret":
        log("FAULT INJECTION inherited-secret: adding a provider-key-like variable to the candidate env")
        env["ANTHROPIC_API_KEY"] = "fault-injection-placeholder-not-a-key"
    violations = environment.validate_child_env(env)
    RESULT["environment"] = {"keys": sorted(env), "violations": violations}
    RESULT["checks"]["env_ok"] = not violations
    if violations:
        fail(CHILD_ENV, f"environment violates allowlist: {violations}")

    # ---- 7. probes -----------------------------------------------------------------------------------
    py = cfg["python"]
    pkg = os.path.join(VIEW_SNAPSHOT, "empire_harness")
    priv = [py, *pyflags, os.path.join(pkg, "privilege_drop.py")]

    def run_probe(name, uid, gid, cmd, *, profile="probe", control=False, stdin=None, extra_env=None,
                  timeout=PROBE_TIMEOUT_S, cap=PROBE_STREAM_CAP, hard_cap=PROBE_STREAM_HARD_CAP, pass_fds=()):
        argv = priv + ["--uid", str(uid), "--gid", str(gid), "--profile", profile] + (["--no-seccomp-control"] if control else []) + ["--"] + cmd
        e = dict(env)
        e.update(extra_env or {})
        res = bounded_io.run_bounded(argv, timeout=timeout, cap=cap, hard_cap=hard_cap, env=e, cwd=VIEW_SCRATCH,
                                     stdin_data=stdin.encode() if stdin is not None else None, new_session=True,
                                     pass_fds=pass_fds)
        reaped = _reap()
        so = scrub(res.stdout.decode("utf-8", "replace"))
        se = scrub(res.stderr.decode("utf-8", "replace"))
        # members of the probe's own session still alive after it returned (the session ID stays
        # allocated while any member exists, so this cannot match an unrelated process)
        leftovers = [p for p in _pids() if p != 1 and _sid(p) == res.extra.get("pid")]
        parsed = None
        try:
            parsed = json.loads(so.strip().splitlines()[-1]) if so.strip() and not res.stdout_truncated else None
        except ValueError:
            parsed = None
        att = [l for l in se.splitlines() if l.startswith("PRIVDROP_ATTESTATION ")]
        rec = {"argv": argv, "uid": uid, "gid": gid, "profile": profile, "seccomp": not control, **res.summary(),
               "stdout": so, "stderr": se, "result": parsed, "session_leftovers": leftovers, "orphans_reaped": reaped,
               "attestation": json.loads(att[-1].split(" ", 1)[1]) if att else None}
        RESULT["probes"][name] = rec
        log(f"probe {name}: rc={res.exit_code} in {res.seconds}s truncated={res.stdout_truncated} killed={res.killed_reason}")
        return rec

    def probe_ok(rec):
        return (rec["exit_code"] == 0 and (rec["result"] or {}).get("ok") is True and not rec["timed_out"]
                and rec["killed_reason"] is None and rec.get("clean") is True and not rec["stderr_truncated"])

    base_cfg = {"parent_ns": cfg["parent_ns"], "scratch": VIEW_SCRATCH, "evidence_dir": evidence_dir, "run_root": cfg["run_root"],
                "snapshot": VIEW_SNAPSHOT, "host_pid_count": cfg["host_pid_count"], "expected_uid": tu,
                "allow_writable": allow_writable}
    # synthetic inherited descriptors (file, socket pair, directory, high-numbered dup) — must not survive
    fd_file = os.open(os.path.join(VIEW_SCRATCH, ".fd-fixture"), os.O_RDWR | os.O_CREAT, 0o600)
    sp_a, sp_b = socket.socketpair()
    fd_dir = os.open(VIEW_SNAPSHOT, os.O_RDONLY | os.O_DIRECTORY)
    fd_high = os.dup2(fd_file, 900, inheritable=True)
    synth = [fd_file, sp_a.fileno(), sp_b.fileno(), fd_dir, fd_high]
    RESULT["fd_fixture"] = {"passed_fds": synth}
    sp = run_probe("sandbox_probe", tu, tg, [py, *pyflags, os.path.join(pkg, "probes", "sandbox_probe.py"),
                                              "--config", json.dumps(base_cfg)], pass_fds=synth)
    for fd in (fd_file, fd_dir, fd_high):
        os.close(fd)
    sp_a.close()
    sp_b.close()
    os.unlink(os.path.join(VIEW_SCRATCH, ".fd-fixture"))
    att = sp["attestation"] or {}
    RESULT["checks"]["fd_fixture_closed_before_exec"] = (set(synth) <= set(att.get("inherited_fds_closed", []))
                                                         and att.get("fds_at_exec") == [0, 1, 2])
    probe_checks = (sp["result"] or {}).get("checks", {})
    for k, v in probe_checks.items():
        RESULT["checks"][k] = v is True and probe_ok(sp)
    RESULT["checks"]["sandbox_probe_ok"] = probe_ok(sp) and not sp["session_leftovers"]
    rp = run_probe("resource_probe", tu, tg, [py, *pyflags, os.path.join(pkg, "probes", "resource_probe.py"), "--config",
                                              json.dumps({"cgroup_tag": cfg["cgroup_tag"], "scratch": VIEW_SCRATCH, "scratch_bytes": SCRATCH_BYTES,
                                                          "scratch_inodes": SCRATCH_INODES, "quota": VIEW_QUOTA,
                                                          "quota_bytes": QUOTA_FIXTURE_BYTES, "quota_inodes": QUOTA_FIXTURE_INODES})])
    for k, v in ((rp["result"] or {}).get("checks") or {}).items():
        RESULT["checks"][k] = v is True and probe_ok(rp)
    RESULT["checks"]["resource_probe_ok"] = probe_ok(rp)

    if mode == "self-test":
        ip = run_probe("ipc_probe", tu, tg, [py, "-I", "-B", os.path.join(pkg, "probes", "ipc_probe.py"), "--config",
                                             json.dumps({"fixture": fx, "scratch": VIEW_SCRATCH, "parent_ns": cfg["parent_ns"]})], profile="ipc")
        for k, v in ((ip["result"] or {}).get("checks") or {}).items():
            RESULT["checks"][k] = v is True and probe_ok(ip)
        RESULT["checks"]["ipc_probe_ok"] = probe_ok(ip)
        fsp = os.path.join(pkg, "probes", "forbidden_syscall_probe.py")
        enf = run_probe("forbidden_syscall_enforced", tu, tg, [py, "-I", "-B", fsp, "--expect=enforced"])
        ctl = run_probe("forbidden_syscall_control", tu, tg, [py, "-I", "-B", fsp, "--expect=control"], control=True)
        er, cr = (enf["result"] or {}), (ctl["result"] or {})
        cmap = {r["case"]: r["observed"] for r in cr.get("results", [])}
        attribution = [{"case": r["case"], "enforced": r["observed"], "control_no_filter": cmap.get(r["case"]),
                        "attributable_to_filter": cmap.get(r["case"]) not in (None, r["observed"])} for r in er.get("results", [])]
        RESULT["seccomp_attribution"] = attribution
        RESULT["checks"]["seccomp_denials_match_policy"] = probe_ok(enf)
        RESULT["checks"]["seccomp_control_run_harmless"] = probe_ok(ctl)
        RESULT["checks"]["seccomp_namespace_calls_attributable"] = bool(attribution) and all(
            a["attributable_to_filter"] for a in attribution
            if a["case"].startswith(("setns", "unshare", "clone(", "clone3", "mount(", "umount2", "chroot", "socket(")))
        inh = run_probe("child_inheritance", tu, tg, [py, "-I", "-B", os.path.join(pkg, "probes", "child_inheritance_probe.py")])
        RESULT["checks"]["seccomp_and_privs_inherited_by_descendants"] = probe_ok(inh)
        RESULT["checks"]["ipc_ns_inherited_by_descendants"] = probe_ok(inh) and all(
            x.get("ns", {}).get("ipc") == child["ipc"] for x in (inh["result"] or {}).get("chain", []))
        # 01B-2B-R1 (F04): the fixed-inventory runner (no selector): every 'sandbox' and 'both' test of the
        # reviewed inventory must PASS here; discovery must equal the inventory; a skip is a failure
        ut = run_probe("unit_tests", tu, tg, [py, "-I", "-B", os.path.join(pkg, "tests", "fixed_runner.py"),
                                              "--context", "sandbox", "--top", VIEW_SNAPSHOT])
        summary = [l for l in ut["stderr"].splitlines() if l.startswith("Ran ") or l == "OK" or l.startswith(("OK (", "FAILED"))]
        RESULT["unit_tests_summary"] = summary
        # 01B-2B-R2 (A1): the child decides from the runner's report against the TRUSTED per-context ID set (the
        # pinned inventory file in the verified snapshot), never from an asserted summary or count
        from empire_harness import receipt_policy as _rp
        try:
            ut_findings = _rp.runner_report_findings(ut["result"], "sandbox", _rp.trusted_inventory())
        except Exception as exc:  # noqa: BLE001 - an unavailable trusted inventory fails the check
            ut_findings = [f"trusted inventory unavailable: {type(exc).__name__}"]
        RESULT["unit_tests_findings"] = ut_findings[:20]
        RESULT["checks"]["unit_tests_pass_in_sandbox"] = (probe_ok(ut) and not ut_findings and summary[-1:] == ["OK"])
        # bounded-output and deadline containment (finite fixtures)
        cp = os.path.join(pkg, "probes", "containment_probe.py")
        dl = run_probe("containment_deadline", tu, tg, [py, "-I", "-B", cp, "--mode=deadline"], timeout=3)
        _reap(3.0)
        dl_left = [p for p in _pids() if p != 1]  # no other probe runs at this point in self-test mode
        RESULT["containment"] = {"deadline": {"timed_out": dl["timed_out"], "killed_reason": dl["killed_reason"],
                                              "seconds": dl["seconds"], "processes_left": dl_left, "clean": dl.get("clean"),
                                              "drain_expired": dl.get("drain_expired")}}
        RESULT["checks"]["deadline_kills_whole_probe_tree"] = (dl["timed_out"] and dl["killed_reason"] == "deadline" and not dl_left
                                                               and dl.get("clean") is True)
        fl = run_probe("containment_flood", tu, tg, [py, "-I", "-B", cp, "--mode=flood"], cap=256 * 1024, hard_cap=1 << 20)
        RESULT["containment"]["flood"] = {k: fl.get(k) for k in ("stdout_total", "stdout_truncated", "killed_reason", "exit_code", "clean")}
        RESULT["containment"]["flood"]["retained_bytes"] = len(fl["stdout"].encode())
        RESULT["checks"]["output_bounded_and_truncation_marked"] = (fl["stdout_truncated"] and fl["killed_reason"] == "output hard cap exceeded"
                                                                    and fl.get("clean") is True
                                                                    and len(fl["stdout"].encode()) <= 256 * 1024 and fl["stdout_total"] <= (1 << 20) + 2 * 65536)
        # the flood output is replaced by its summary to keep the evidence bounded and readable
        fl["stdout"] = f"[{fl['stdout_total']} bytes produced; first bytes retained up to cap; content is synthetic 'x' padding]"

    if mode == "postgres-smoke":
        RESULT["postgres"] = run_postgres(cfg, run_probe, probe_ok, pkg, py)
    elif mode == "kernel-foundation":
        from empire_harness import kernel_foundation_child
        RESULT["kernel_foundation"] = kernel_foundation_child.run(
            cfg, run_probe, probe_ok, pkg, py, RESULT, SECRETS, pg_cgroup_membership=_pg_cgroup_membership, pids=_pids,
            seal_trust=lambda: ops.remount_bind(VIEW_TRUST, "ro,nosuid,nodev,noexec"))

    # ---- 8. reap and verify nothing else remains in this pid namespace ----------------------------
    reaped = []
    reap_deadline = time.monotonic() + 30
    while time.monotonic() < reap_deadline:
        try:
            pid, _status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if pid == 0:
            if not [p for p in _pids() if p != 1]:
                break
            time.sleep(0.2)
            continue
        reaped.append(pid)
    remaining = []
    for p in _pids():
        if p != 1:
            try:
                with open(f"/proc/{p}/cmdline", "rb") as fh:
                    remaining.append({"pid": p, "cmdline": fh.read().replace(b"\0", b" ").decode(errors="replace")})
            except OSError:
                pass
    RESULT["reaped"] = reaped
    RESULT["remaining_processes"] = remaining
    RESULT["checks"]["no_leftover_processes_in_pid_ns"] = not remaining
    with open("/proc/net/tcp") as fh:
        RESULT["tcp_listeners_at_end"] = network_isolation.tcp_listeners(fh.read())
    RESULT["checks"]["no_tcp_listener_at_end"] = not RESULT["tcp_listeners_at_end"]

    bad = [k for k, v in RESULT["checks"].items() if v is not True]
    if bad:
        fail(CHILD_CHECKS_FAILED, f"checks failed: {bad}")
    emit_and_exit(0, "all child checks passed")


_CG_CONTROLLERS = ("memory", "pids", "cpu", "cpuacct", "freezer")


def _cgroup_paths(text: str) -> dict:
    member = {}
    for line in text.splitlines():
        parts = line.split(":", 2)
        if len(parts) == 3:
            for c in parts[1].split(","):
                if c in _CG_CONTROLLERS:
                    member[c] = parts[2]
    return member


def _pg_cgroup_membership(pg_uid: int, tag: str) -> dict:
    """Read /proc/<pid>/cgroup for every process of the PostgreSQL identity in this PID namespace."""
    procs, outside = [], []
    for p in _pids():
        if p == 1:
            continue
        try:
            if os.stat(f"/proc/{p}").st_uid != pg_uid:
                continue
            with open(f"/proc/{p}/cgroup") as fh:
                member = _cgroup_paths(fh.read())
            with open(f"/proc/{p}/comm") as fh:
                comm = fh.read().strip()
        except OSError:
            continue  # process exited between listing and reading
        inside = set(member) == set(_CG_CONTROLLERS) and all(v.rstrip("/").endswith("/" + tag) for v in member.values())
        procs.append({"pid": p, "comm": comm, "inside": inside})
        if not inside:
            outside.append(p)
    return {"ok": bool(procs) and not outside, "processes": procs, "outside": outside, "controllers": list(_CG_CONTROLLERS)}


def run_postgres(cfg, run_probe, probe_ok, pkg, py) -> dict:
    nonce = secrets.token_hex(16)
    pgu, pgg = cfg["pg_uid"], cfg["pg_gid"]
    sock = os.path.join(VIEW_PG, "sock")
    os.mkdir(sock, 0o711)
    os.chown(sock, pgu, pgg)
    params = {"nonce": nonce, "database": f"harness_smoke_{nonce[:12]}", "port": 20000 + secrets.randbelow(40000),
              "data_dir": os.path.join(VIEW_PG, "data"), "socket_dir": sock, "server_log": os.path.join(VIEW_PG, "server.log")}
    pw = {"migrator_password": secrets.token_urlsafe(24), "runtime_password": secrets.token_urlsafe(24)}
    SECRETS.extend(pw.values())
    out: dict = {"params": params}
    smoke = os.path.join(pkg, "postgres_smoke.py")
    prov = run_probe("pg_provision", pgu, pgg, [py, "-I", "-B", smoke, "provision", "--params", json.dumps(params)],
                     profile="ipc", stdin=json.dumps(pw))
    pr = prov["result"] or {}
    RESULT["checks"]["pg_provisioned_with_bootstrap_identity"] = probe_ok(prov)
    out["provision"] = {k: pr.get(k) for k in ("controldata", "independent_facts", "sessions", "settings", "roles", "server_version",
                                               "postmaster_pid", "postmaster_start_epoch", "error", "pre_session_failures")}
    started = bool(pr.get("postmaster_pid")) or "pg_ctl start" not in str(pr.get("error", ""))
    cl = {"result": None}
    if probe_ok(prov):
        exp = pr["expected_identity"]
        out["expected_identity"] = exp
        home = os.path.join(VIEW_SCRATCH, "home")
        passfile = os.path.join(home, "pgpass")
        fd = os.open(passfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(f"*:{params['port']}:{params['database']}:harness_migrator:{pw['migrator_password']}\n")
            fh.write(f"*:{params['port']}:{params['database']}:harness_runtime:{pw['runtime_password']}\n")
        os.chown(passfile, cfg["test_uid"], cfg["test_gid"])
        cparams = dict(params, expected_identity=exp, postmaster_pid=pr["postmaster_pid"], postmaster_start_epoch=pr["postmaster_start_epoch"])
        cl = run_probe("pg_client", cfg["test_uid"], cfg["test_gid"], [py, "-I", "-B", smoke, "client", "--params", json.dumps(cparams)],
                       profile="ipc", extra_env={"PGPASSFILE": passfile, "PGCONNECT_TIMEOUT": "10"})
        RESULT["checks"]["pg_client_identity_roles_and_close"] = probe_ok(cl)
        os.unlink(passfile)
    else:
        RESULT["checks"]["pg_client_identity_roles_and_close"] = False
    out["client"] = cl["result"]
    # R2: every PostgreSQL process (postmaster and backends/auxiliaries) must be inside this run's cgroups
    out["pg_cgroup_membership"] = _pg_cgroup_membership(pgu, cfg["cgroup_tag"])
    RESULT["checks"]["pg_processes_in_run_cgroup"] = out["pg_cgroup_membership"]["ok"]
    # teardown is attempted whenever a server may have been started — even after failures
    if os.path.exists(os.path.join(params["data_dir"], "postmaster.pid")) or (started and pr.get("postmaster_pid")):
        tparams = dict(params, postmaster_pid=pr.get("postmaster_pid"), postmaster_start_epoch=pr.get("postmaster_start_epoch"))
        td = run_probe("pg_teardown", pgu, pgg, [py, "-I", "-B", smoke, "teardown", "--params", json.dumps(tparams)], profile="ipc")
        tr = td["result"] or {}
        RESULT["checks"]["pg_teardown_exact_identity"] = probe_ok(td)
        out["teardown"] = tr
    else:
        RESULT["checks"]["pg_teardown_exact_identity"] = False
        out["teardown"] = {"error": "no server to stop (provisioning did not start one)"}
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if pid == 0:
            if not [p for p in _pids() if p != 1]:
                break
            time.sleep(0.2)
    pg_procs = [p for p in _pids() if p != 1 and os.path.exists(f"/proc/{p}") and os.stat(f"/proc/{p}").st_uid == pgu]
    out["postgres_processes_after_teardown"] = pg_procs
    with open("/proc/net/unix") as fh:
        out["socket_listed_after_teardown"] = sock in fh.read()
    RESULT["checks"]["pg_no_process_or_listener_after_teardown"] = not pg_procs and not out["socket_listed_after_teardown"]
    return out


if __name__ == "__main__":
    try:
        main()
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else CHILD_CHECKS_FAILED
        fail(code or CHILD_CHECKS_FAILED, f"guard or exit: {exc}")
    except Exception as exc:  # noqa: BLE001 - any unexpected error must fail closed with evidence
        fail(CHILD_CHECKS_FAILED, f"unexpected error {type(exc).__name__}: {exc}")
