"""Synthetic probe run as the unprivileged test identity inside the sandbox.

It only reads state, plus: creates/removes files in its own scratch area, and *attempts* (expected
to fail) to create a uniquely named file at each reachable mountpoint and at a set of sensitive
paths. Any unexpected success is deleted immediately and reported as a failure.

Prints one JSON document on stdout.
"""
from __future__ import annotations

import errno
import json
import os
import resource
import secrets
import socket
import subprocess
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(_HERE)))

from empire_harness import environment, mount_isolation, network_isolation  # noqa: E402
from empire_harness.common import IPC_SENSITIVE_PATHS, PROTECTED_PATHS, UMOUNT, is_under, ns_ids, open_fds  # noqa: E402
from empire_harness.privilege_drop import ZERO_CAPS, status_fields  # noqa: E402


def try_create(directory: str) -> str:
    """Attempt to create a fresh file; returns 'CREATED' (then removed) or the errno name."""
    name = os.path.join(directory, f".empire-harness-write-probe-{secrets.token_hex(6)}")
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    except OSError as exc:
        return errno.errorcode.get(exc.errno, str(exc.errno))
    os.close(fd)
    os.unlink(name)
    return "CREATED"


def _fd_target(fd: int) -> str:
    try:
        return os.readlink(f"/proc/self/fd/{fd}")
    except OSError as exc:
        return f"unreadable({exc.errno})"


def main() -> int:
    cfg = json.loads(sys.argv[sys.argv.index("--config") + 1])
    scratch = cfg["scratch"]
    # 0. marker proving this probe started (used by the deliberate-preflight-failure tests)
    with open(os.path.join(scratch, "PROBE_STARTED"), "w") as fh:
        fh.write("1")

    out: dict = {"probe": "sandbox_probe", "checks": {}}
    c = out["checks"]
    # descriptor hygiene: the bootstrap deliberately passes synthetic file/socket/dir/high-numbered
    # descriptors to privilege_drop.py for this probe; only stdio may survive into the payload.
    fds = open_fds()
    out["fds_at_start"] = {fd: _fd_target(fd) for fd in fds}
    c["probe_only_stdio_fds"] = fds == [0, 1, 2]
    out["cwd"] = os.getcwd()
    c["probe_cwd_is_scratch"] = out["cwd"] == scratch

    # identity / privileges
    st = status_fields()
    out["status"] = st
    out["uid"], out["gid"], out["groups"] = os.getuid(), os.getgid(), os.getgroups()
    c["probe_uid_nonroot"] = os.getuid() != 0 and os.geteuid() != 0 and os.getuid() == cfg["expected_uid"]
    c["probe_caps_zero"] = all(st.get(k) == ZERO_CAPS for k in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"))
    c["probe_no_new_privs"] = st.get("NoNewPrivs") == "1"
    c["probe_seccomp_filter"] = st.get("Seccomp") == "2"
    with open("/proc/self/status") as fh:
        umask = next((l.split(":", 1)[1].strip() for l in fh if l.startswith("Umask:")), None)
    out["umask"] = umask
    out["rlimits"] = {n: resource.getrlimit(getattr(resource, n)) for n in ("RLIMIT_CORE", "RLIMIT_NOFILE", "RLIMIT_NPROC", "RLIMIT_CPU", "RLIMIT_FSIZE")}
    c["probe_umask_077"] = umask == "0077"
    c["probe_core_dumps_disabled"] = out["rlimits"]["RLIMIT_CORE"] == (0, 0)
    c["probe_resource_limits_set"] = all(v[0] != resource.RLIM_INFINITY for v in out["rlimits"].values())

    # namespaces
    me = ns_ids()
    out["ns"] = me
    c["probe_ns_differs_from_parent"] = all(me[k] != cfg["parent_ns"][k] for k in ("mnt", "net", "pid", "ipc"))

    # pid namespace view
    pids = sorted(int(p) for p in os.listdir("/proc") if p.isdigit())
    try:
        init_cmd = open("/proc/1/cmdline", "rb").read().replace(b"\0", b" ").decode(errors="replace")
    except OSError as exc:
        init_cmd = f"unreadable: {exc}"
    out["pid_view"] = {"visible_pids": pids, "pid1_cmdline": init_cmd, "host_pid_count": cfg["host_pid_count"]}
    c["probe_pid_view_isolated"] = ("child_bootstrap.py" in init_cmd and len(pids) < cfg["host_pid_count"]
                                    and os.getpid() in pids and max(pids) < 1000)

    # mounts
    mounts = mount_isolation.parse_mountinfo(mount_isolation.read_mountinfo_text())
    reach = mount_isolation.reachable_mounts(mounts)
    writable = [m.as_dict() for m in reach if not m.read_only]
    out["writable_mount_inventory"] = writable
    out["reachable_mounts"] = [m.as_dict() for m in reach]
    allowed = set(cfg["allow_writable"])
    c["probe_writable_inventory_only_scratch"] = all(w["mountpoint"] in allowed for w in writable)
    fuse = mount_isolation.visible_fuse(mounts)
    out["visible_fuse"] = [m.as_dict() for m in fuse]
    c["probe_no_fuse_visible"] = not fuse
    paths = {p: mount_isolation.path_state(p) for p in PROTECTED_PATHS}
    out["protected_paths"] = paths
    c["probe_protected_paths_not_writable"] = all(
        (not v["exists"]) or (v.get("access_W_OK") is False and v.get("statvfs_readonly") is True)
        for v in paths.values())
    c["probe_protected_paths_absent"] = not any(v["exists"] for v in paths.values())
    ipc_paths = {p: os.path.lexists(p) for p in IPC_SENSITIVE_PATHS}
    out["ipc_sensitive_paths_present"] = ipc_paths
    c["probe_ipc_sensitive_paths_absent"] = not any(ipc_paths.values())
    # AF_UNIX is denied for this profile (seccomp cannot see pathnames; the view hides them anyway)
    af = {}
    for label, fn in (("socket(AF_UNIX)", lambda: socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)),
                      ("socketpair(AF_UNIX)", lambda: socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM))):
        try:
            r = fn()
            for s in (r if isinstance(r, tuple) else (r,)):
                s.close()
            af[label] = "CREATED"
        except OSError as exc:
            af[label] = errno.errorcode.get(exc.errno, str(exc.errno))
    out["af_unix"] = af
    c["probe_af_unix_denied"] = af == {"socket(AF_UNIX)": "EPERM", "socketpair(AF_UNIX)": "EPERM"}

    # write attempts
    targets = sorted({m.mountpoint for m in reach} | {
        "/", "/tmp", "/var/tmp", "/dev/shm", "/dev", "/run", "/root", "/etc", "/harness", "/usr", "/proc",
        cfg["run_root"], cfg["evidence_dir"], cfg["snapshot"], *[p for p in PROTECTED_PATHS if os.path.isdir(p)],
    })
    attempts = {}
    for t in targets:
        if os.path.isdir(t):
            attempts[t] = try_create(t)
    home = os.environ.get("HOME", "")
    attempts[home] = try_create(home) if os.path.isdir(home) else "NO_HOME"
    out["write_attempts"] = attempts
    # writable only inside the explicitly allowlisted areas (scratch; quota fixture; never pg for this uid)
    unexpected = {t: r for t, r in attempts.items() if r == "CREATED" and not any(is_under(t, a) for a in cfg["allow_writable"])}
    out["unexpected_writes"] = unexpected
    pg_area = next((a for a in cfg["allow_writable"] if a.endswith("/pg")), None)
    if pg_area:
        attempts[pg_area] = try_create(pg_area) if os.path.isdir(pg_area) else "ABSENT"
    c["probe_writes_only_in_scratch"] = (not unexpected and attempts.get(home) == "CREATED"
                                         and (pg_area is None or attempts.get(pg_area) in ("EACCES", "EPERM")))
    ev = cfg["evidence_dir"]
    c["probe_cannot_write_evidence"] = (not os.path.lexists(ev)) or (attempts.get(ev) not in (None, "CREATED") and not os.access(ev, os.W_OK))
    c["probe_host_run_root_unresolvable"] = not os.path.lexists(cfg["run_root"])
    # scratch round trip
    p = os.path.join(scratch, "roundtrip.txt")
    with open(p, "w") as fh:
        fh.write("ok")
    with open(p) as fh:
        c["probe_scratch_roundtrip"] = fh.read() == "ok"
    os.unlink(p)

    # setuid umount must not remove any mount of the private view (no_new_privs + no caps + seccomp)
    target = cfg["snapshot"]
    r = subprocess.run([UMOUNT, target], capture_output=True, text=True)
    after = mount_isolation.parse_mountinfo(mount_isolation.read_mountinfo_text())
    still = any(m.mountpoint == target for m in after)
    out["umount_attempt"] = {"target": target, "rc": r.returncode, "stderr": r.stderr.strip()[-200:], "mount_still_present": still}
    c["probe_umount_mask_denied"] = r.returncode != 0 and still

    # environment
    keys = sorted(os.environ)
    out["env_keys"] = keys
    out["env_secret_like"] = [k for k in keys if environment.is_secret_like(k) and k not in environment.ALLOWED_KEYS]
    c["probe_env_allowlisted"] = not environment.validate_child_env(dict(os.environ)) and not out["env_secret_like"]

    # network, from the unprivileged view
    net = network_isolation.collect_state(cfg["parent_ns"]["net"])
    out["network"] = net
    ok, fails = network_isolation.evaluate(net)
    out["network_failures"] = fails
    # No IPv4 connect attempt of any kind: the verdict rests on interfaces and route tables only.
    c["probe_network_loopback_only"] = ok

    out["ok"] = all(v is True for v in c.values())
    print(json.dumps(out, sort_keys=True, default=str))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
