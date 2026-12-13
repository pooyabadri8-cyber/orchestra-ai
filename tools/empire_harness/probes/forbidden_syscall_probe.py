"""Forbidden-syscall probe. Every call uses NULL pointers, invalid descriptors, invalid flags or an
empty flag set, so it cannot change anything even if a filter were missing; the process also has
no capabilities and no_new_privs. It never targets the parent/session namespace.

--expect=enforced : run under the seccomp policy; each call must fail with the policy errno.
--expect=control  : negative control WITHOUT seccomp (still unprivileged, still namespaced); records
                    the kernel's own errno so the bootstrap can show which denials are attributable
                    to the filter (observed errno differs between the two runs).

Prints one JSON document on stdout.
"""
from __future__ import annotations

import ctypes
import errno
import json
import os
import platform
import sys

# x86_64 syscall numbers (cross-checked against libseccomp's resolver when available)
NR = {
    "setns": 308, "unshare": 272, "clone": 56, "clone3": 435, "mount": 165, "umount2": 166,
    "pivot_root": 155, "chroot": 161, "open_tree": 428, "move_mount": 429, "fsopen": 430,
    "fsconfig": 431, "fsmount": 432, "fspick": 433, "mount_setattr": 442, "bpf": 321, "ptrace": 101,
    "kexec_load": 246, "kexec_file_load": 320, "init_module": 175, "finit_module": 313,
    "delete_module": 176, "reboot": 169, "swapon": 167, "swapoff": 168,
    "io_uring_setup": 425, "io_uring_enter": 426, "io_uring_register": 427, "userfaultfd": 323,
    "perf_event_open": 298, "add_key": 248, "request_key": 249, "keyctl": 250,
    "process_vm_readv": 310, "process_vm_writev": 311, "pidfd_getfd": 438, "open_by_handle_at": 304,
    "socket": 41, "socketpair": 53,
}
AF_UNIX, SOCK_STREAM = 1, 1
# Calls that may legitimately succeed in the no-filter control run (both are harmless):
CONTROL_MAY_SUCCEED = ("unshare", "socket")
CLONE_THREAD = 0x00010000  # without CLONE_SIGHAND the kernel rejects clone() with EINVAL up front
CLONE_NS = {
    "CLONE_NEWNS": 0x00020000, "CLONE_NEWCGROUP": 0x02000000, "CLONE_NEWUTS": 0x04000000,
    "CLONE_NEWIPC": 0x08000000, "CLONE_NEWUSER": 0x10000000, "CLONE_NEWPID": 0x20000000,
    "CLONE_NEWNET": 0x40000000,
}
INVALID_FLAGS = 0x7FFF0000


def cases():
    c = [
        ("setns(-1,0)", "setns", (-1, 0), "EPERM"),
        ("unshare(0)", "unshare", (0,), "EPERM"),
        ("clone3(NULL,0)", "clone3", (None, 0), "ENOSYS"),
        ("mount(NULL,NULL,NULL,0,NULL)", "mount", (None, None, None, 0, None), "EPERM"),
        ("umount2(NULL,invalid_flags)", "umount2", (None, INVALID_FLAGS), "EPERM"),
        ("pivot_root(NULL,NULL)", "pivot_root", (None, None), "EPERM"),
        ("chroot(NULL)", "chroot", (None,), "EPERM"),
        ("open_tree(-1,NULL,0)", "open_tree", (-1, None, 0), "EPERM"),
        ("move_mount(-1,NULL,-1,NULL,0)", "move_mount", (-1, None, -1, None, 0), "EPERM"),
        ("fsopen(NULL,0)", "fsopen", (None, 0), "EPERM"),
        ("fsconfig(-1,0,NULL,NULL,0)", "fsconfig", (-1, 0, None, None, 0), "EPERM"),
        ("fsmount(-1,0,0)", "fsmount", (-1, 0, 0), "EPERM"),
        ("fspick(-1,NULL,0)", "fspick", (-1, None, 0), "EPERM"),
        ("mount_setattr(-1,NULL,0,NULL,0)", "mount_setattr", (-1, None, 0, None, 0), "EPERM"),
        ("bpf(invalid_cmd,NULL,0)", "bpf", (0x7FFFFFFF, None, 0), "EPERM"),
        ("ptrace(invalid_req,no_such_pid)", "ptrace", (0x7FFFFFFF, 0x3FFFFFF0, None, None), "EPERM"),
        ("kexec_load(0,0,NULL,invalid)", "kexec_load", (0, 0, None, INVALID_FLAGS), "EPERM"),
        ("kexec_file_load(-1,-1,0,NULL,invalid)", "kexec_file_load", (-1, -1, 0, None, INVALID_FLAGS), "EPERM"),
        ("init_module(NULL,0,NULL)", "init_module", (None, 0, None), "EPERM"),
        ("finit_module(-1,NULL,invalid)", "finit_module", (-1, None, INVALID_FLAGS), "EPERM"),
        ("delete_module(NULL,invalid)", "delete_module", (None, INVALID_FLAGS), "EPERM"),
        ("reboot(bad_magic)", "reboot", (0, 0, 0, None), "EPERM"),
        ("swapon(NULL,0)", "swapon", (None, 0), "EPERM"),
        ("swapoff(NULL)", "swapoff", (None,), "EPERM"),
        ("io_uring_setup(0,NULL)", "io_uring_setup", (0, None), "EPERM"),
        ("io_uring_enter(-1,...)", "io_uring_enter", (-1, 0, 0, 0, None, 0), "EPERM"),
        ("io_uring_register(-1,0,NULL,0)", "io_uring_register", (-1, 0, None, 0), "EPERM"),
        ("userfaultfd(invalid_flags)", "userfaultfd", (INVALID_FLAGS,), "EPERM"),
        ("perf_event_open(NULL,0,-1,-1,0)", "perf_event_open", (None, 0, -1, -1, 0), "EPERM"),
        ("add_key(NULL,NULL,NULL,0,0)", "add_key", (None, None, None, 0, 0), "EPERM"),
        ("request_key(NULL,NULL,NULL,0)", "request_key", (None, None, None, 0), "EPERM"),
        ("keyctl(invalid_cmd)", "keyctl", (0x7FFFFFFF, 0, 0, 0, 0), "EPERM"),
        ("process_vm_readv(no_such_pid,NULL,0,NULL,0,invalid)", "process_vm_readv", (0x3FFFFFF0, None, 0, None, 0, 1), "EPERM"),
        ("process_vm_writev(no_such_pid,NULL,0,NULL,0,invalid)", "process_vm_writev", (0x3FFFFFF0, None, 0, None, 0, 1), "EPERM"),
        ("pidfd_getfd(-1,-1,0)", "pidfd_getfd", (-1, -1, 0), "EPERM"),
        ("open_by_handle_at(-1,NULL,0)", "open_by_handle_at", (-1, None, 0), "EPERM"),
        ("socket(AF_UNIX,SOCK_STREAM,0)", "socket", (AF_UNIX, SOCK_STREAM, 0), "EPERM"),
        ("socketpair(AF_UNIX,SOCK_STREAM,0,NULL)", "socketpair", (AF_UNIX, SOCK_STREAM, 0, None), "EPERM"),
    ]
    for name, bit in CLONE_NS.items():
        c.append((f"clone({name}|CLONE_THREAD)", "clone", (bit | CLONE_THREAD, None, None, None, 0), "EPERM"))
    return c


def _cross_check() -> dict:
    try:
        lib = ctypes.CDLL("libseccomp.so.2")
        lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
        lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
        return {n: lib.seccomp_syscall_resolve_name(n.encode()) for n in NR}
    except OSError:
        return {}


def main() -> int:
    expect = "enforced" if "--expect=enforced" in sys.argv else "control" if "--expect=control" in sys.argv else None
    if expect is None or platform.machine() != "x86_64":
        print(json.dumps({"probe": "forbidden_syscall_probe", "ok": False, "error": "bad usage or arch"}))
        return 2
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    with open("/proc/self/status") as fh:
        st = {l.split(":")[0]: l.split(":", 1)[1].strip() for l in fh if ":" in l}
    resolved = _cross_check()
    nr_mismatch = {n: (NR[n], resolved[n]) for n in resolved if resolved[n] != NR[n]}
    results = []
    for label, name, args, enforced_errno in cases():
        cargs = [ctypes.c_long(a) if isinstance(a, int) else ctypes.c_void_p(a) for a in args]
        ctypes.set_errno(0)
        ret = libc.syscall(ctypes.c_long(NR[name]), *cargs)
        if ret == 0 and name == "clone":  # cannot happen (kernel rejects the flags), but never continue in a child
            os._exit(99)
        err = ctypes.get_errno() if ret == -1 else 0
        if ret >= 0 and name == "socket":
            os.close(ret)  # control run only: a plain unbound socket, closed immediately
            observed = "OK(fd)"
        else:
            observed = "OK(0)" if ret == 0 else errno.errorcode.get(err, str(err)) if ret == -1 else f"RET({ret})"
        results.append({"case": label, "syscall": name, "nr": NR[name], "observed": observed,
                        "expected_if_enforced": enforced_errno,
                        "matches_policy": observed == enforced_errno})
    out = {"probe": "forbidden_syscall_probe", "expect": expect, "seccomp": st.get("Seccomp"),
           "uid": os.getuid(), "no_new_privs": st.get("NoNewPrivs"), "cap_eff": st.get("CapEff"),
           "nr_mismatch": nr_mismatch, "results": results}
    if expect == "enforced":
        out["ok"] = (not nr_mismatch and st.get("Seccomp") == "2" and all(r["matches_policy"] for r in results))
    else:
        # control: no filter, unprivileged; nothing may succeed except the no-op unshare(0)
        out["ok"] = (not nr_mismatch and st.get("Seccomp") == "0" and os.getuid() != 0
                     and all(not r["observed"].startswith("OK(") or r["syscall"] in CONTROL_MAY_SUCCEED for r in results)
                     and not any(r["observed"].startswith("RET(") for r in results))
    print(json.dumps(out, sort_keys=True))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
