"""Privilege drop + seccomp, then execve of one fixed command.

Run by the trusted child bootstrap (root inside the private namespaces) as:

    python3 -I -B privilege_drop.py --uid U --gid G --profile {probe,ipc} [--no-seccomp-control] -- /abs/cmd args...

Order of operations (each verified, any failure exits non-zero before the command starts):
 1. umask 077, core dumps off, resource limits.
 2. Drop every capability from the bounding set (needs CAP_SETPCAP, so before the uid change).
 3. Clear ambient capabilities; clear supplementary groups; setresgid; setresuid (non-zero uid
    clears permitted/effective capabilities); clear the inheritable set with capset(2).
 4. PR_SET_NO_NEW_PRIVS = 1.
 5. Load the seccomp policy (skipped only for the explicitly labelled negative-control run of the
    forbidden-syscall probe, which uses harmless invalid arguments only).
 6. Verify /proc/self/status: uid/gid, no groups, Cap{Inh,Prm,Eff,Bnd,Amb} == 0, NoNewPrivs == 1,
    Seccomp == 2 (unless control).
 7. Close EVERY descriptor above 2 (close_range(3, ~0U), verified by /proc/self/fd enumeration with an
    enumerate-and-close fallback) and execve the command (no PATH search). Only stdio survives.
"""
from __future__ import annotations

import ctypes
import json
import os
import resource
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

from empire_harness import seccomp_policy  # noqa: E402

PR_CAPBSET_DROP = 24
PR_SET_NO_NEW_PRIVS = 38
PR_CAP_AMBIENT = 47
PR_CAP_AMBIENT_CLEAR_ALL = 4
_LINUX_CAPABILITY_VERSION_3 = 0x20080522

EXIT_PRIVDROP = 70
EXIT_SECCOMP = 71
EXIT_VERIFY = 72
EXIT_USAGE = 73
EXIT_FD = 74

ZERO_CAPS = "0000000000000000"
RLIMITS = {
    "RLIMIT_CORE": (0, 0),
    "RLIMIT_NOFILE": (1024, 1024),
    "RLIMIT_NPROC": (512, 512),
    "RLIMIT_CPU": (900, 900),
    "RLIMIT_FSIZE": (512 << 20, 512 << 20),
    "RLIMIT_AS": (4 << 30, 4 << 30),      # per-process address space (defence in depth only)
}
CLOSE_RANGE_UNSHARE = 2


class _CapHeader(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]


class _CapData(ctypes.Structure):
    _fields_ = [("effective", ctypes.c_uint32), ("permitted", ctypes.c_uint32), ("inheritable", ctypes.c_uint32)]


def _libc():
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    libc.prctl.restype = ctypes.c_int
    return libc


def _check(rc: int, what: str):
    if rc != 0:
        e = ctypes.get_errno()
        raise OSError(e, f"{what}: {os.strerror(e)}")


def status_fields() -> dict:
    keys = ("Uid", "Gid", "Groups", "CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb", "NoNewPrivs", "Seccomp", "Seccomp_filters")
    out = {}
    with open("/proc/self/status") as fh:
        for line in fh:
            k, _, v = line.partition(":")
            if k in keys:
                out[k] = v.strip()
    return out


def verify_unprivileged(st: dict, uid: int, gid: int, expect_seccomp: bool) -> list[str]:
    """Pure check over /proc/self/status fields; returns the list of violations (empty == ok)."""
    bad = []
    if st.get("Uid", "").split() != [str(uid)] * 4:
        bad.append(f"Uid {st.get('Uid')!r}")
    if st.get("Gid", "").split() != [str(gid)] * 4:
        bad.append(f"Gid {st.get('Gid')!r}")
    if st.get("Groups", None) != "":
        bad.append(f"Groups {st.get('Groups')!r}")
    for k in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
        if st.get(k) != ZERO_CAPS:
            bad.append(f"{k} {st.get(k)!r}")
    if st.get("NoNewPrivs") != "1":
        bad.append(f"NoNewPrivs {st.get('NoNewPrivs')!r}")
    if expect_seccomp and st.get("Seccomp") != "2":
        bad.append(f"Seccomp {st.get('Seccomp')!r}")
    if uid == 0:
        bad.append("uid 0 is never an unprivileged identity")
    return bad


def close_all_above_stdio() -> dict:
    """Close every fd >= 3. Prefer close_range(2); fall back to enumerating /proc/self/fd."""
    libc = _libc()
    method = "close_range"
    try:
        fn = libc.close_range
        fn.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_int]
        fn.restype = ctypes.c_int
        rc = fn(3, 0xFFFFFFFF, 0)
        if rc != 0:
            raise OSError(ctypes.get_errno(), "close_range")
    except (AttributeError, OSError):
        method = "enumerate"
        for name in os.listdir("/proc/self/fd"):
            fd = int(name)
            if fd > 2:
                try:
                    os.close(fd)
                except OSError:
                    pass
    remaining = [int(n) for n in os.listdir("/proc/self/fd")]
    # the listing itself used one transient fd that is already closed again
    remaining = [fd for fd in remaining if fd <= 2 or _is_open(fd)]
    return {"method": method, "remaining": sorted(remaining)}


def _is_open(fd: int) -> bool:
    try:
        os.fstat(fd)
        return True
    except OSError:
        return False


def drop(uid: int, gid: int) -> None:
    if uid == 0 or gid == 0:
        raise ValueError("refusing to 'drop' to root")
    libc = _libc()
    os.umask(0o077)
    for name, lim in RLIMITS.items():
        resource.setrlimit(getattr(resource, name), lim)
    with open("/proc/sys/kernel/cap_last_cap") as fh:
        last = int(fh.read())
    for cap in range(last + 1):
        _check(libc.prctl(PR_CAPBSET_DROP, cap, 0, 0, 0), f"PR_CAPBSET_DROP {cap}")
    _check(libc.prctl(PR_CAP_AMBIENT, PR_CAP_AMBIENT_CLEAR_ALL, 0, 0, 0), "PR_CAP_AMBIENT_CLEAR_ALL")
    os.setgroups([])
    os.setresgid(gid, gid, gid)
    os.setresuid(uid, uid, uid)
    hdr = _CapHeader(_LINUX_CAPABILITY_VERSION_3, 0)
    data = (_CapData * 2)()
    _check(libc.capset(ctypes.byref(hdr), data), "capset(zero)")
    _check(libc.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0), "PR_SET_NO_NEW_PRIVS")


def main(argv: list[str]) -> int:
    if "--" not in argv:
        print("usage: privilege_drop.py --uid U --gid G [--no-seccomp-control] -- /abs/cmd ...", file=sys.stderr)
        return EXIT_USAGE
    i = argv.index("--")
    opts, cmd = argv[:i], argv[i + 1:]
    try:
        uid = int(opts[opts.index("--uid") + 1])
        gid = int(opts[opts.index("--gid") + 1])
    except (ValueError, IndexError):
        print("missing --uid/--gid", file=sys.stderr)
        return EXIT_USAGE
    control = "--no-seccomp-control" in opts
    profile = opts[opts.index("--profile") + 1] if "--profile" in opts else None
    if profile not in seccomp_policy.PROFILES:
        print("--profile must be one of " + ",".join(seccomp_policy.PROFILES), file=sys.stderr)
        return EXIT_USAGE
    if not cmd or not os.path.isabs(cmd[0]):
        print("command must be an absolute path", file=sys.stderr)
        return EXIT_USAGE
    scripts = [a for a in cmd[1:] if a.endswith(".py")]
    if control and not (len(scripts) == 1 and scripts[0].endswith("/probes/forbidden_syscall_probe.py")
                        and cmd[-1] == "--expect=control" and cmd.count("--expect=control") == 1):
        print("--no-seccomp-control is reserved for the forbidden-syscall negative-control probe", file=sys.stderr)
        return EXIT_USAGE
    if os.geteuid() != 0:
        print("privilege_drop must start as root inside the private namespaces", file=sys.stderr)
        return EXIT_PRIVDROP
    try:
        drop(uid, gid)
    except (OSError, ValueError) as exc:
        print(f"PRIVDROP_FAILED: {exc}", file=sys.stderr)
        return EXIT_PRIVDROP
    seccomp_info = None
    if not control:
        try:
            seccomp_info = seccomp_policy.build(load=True, profile=profile)
        except seccomp_policy.SeccompUnavailable as exc:
            print(f"SECCOMP_BLOCKED: {exc}", file=sys.stderr)
            return EXIT_SECCOMP
    st = status_fields()
    bad = verify_unprivileged(st, uid, gid, expect_seccomp=not control)
    if bad:
        print(f"VERIFY_FAILED: {bad}", file=sys.stderr)
        return EXIT_VERIFY
    inherited = sorted(fd for fd in (int(n) for n in os.listdir("/proc/self/fd")) if fd > 2 and _is_open(fd))
    fdrep = close_all_above_stdio()
    if fdrep["remaining"] != [0, 1, 2]:
        print(f"FD_HYGIENE_FAILED: {fdrep}", file=sys.stderr)
        return EXIT_FD
    attestation = {"privdrop": "ok", "status": st, "seccomp_control_run": control, "profile": profile,
                   "seccomp_bpf_sha256": seccomp_info["bpf_sha256"] if seccomp_info else None,
                   "inherited_fds_closed": inherited, "fd_close_method": fdrep["method"], "fds_at_exec": fdrep["remaining"],
                   "cwd": os.getcwd()}
    print("PRIVDROP_ATTESTATION " + json.dumps(attestation, sort_keys=True), file=sys.stderr, flush=True)
    os.execve(cmd[0], cmd, dict(os.environ))
    return EXIT_PRIVDROP  # not reached


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
