"""Seccomp policy for the unprivileged test process, built with the already-installed libseccomp
through a small ctypes adapter. No Python or system package is installed.

Policy (default ALLOW, explicit denials; two profiles, see PROFILES):
* EPERM for the namespace, mount, kernel-module, kexec, reboot, swap, bpf and ptrace syscalls below.
* EPERM for clone(2) whose flags contain any CLONE_NEW* namespace bit (one rule per bit).
* ENOSYS for clone3(2): its flags live in user memory and cannot be inspected by seccomp, so it is
  refused with the errno that makes glibc fall back to clone(2), where the flags are checked.
* Syscalls from a foreign architecture/ABI hit libseccomp's bad-arch action (KILL by default; the
  attribute is read back and recorded).

The filter is installed with no_new_privs already set and is inherited across fork/clone/execve.
"""
from __future__ import annotations

import ctypes
import errno
import json
import os
import platform
import sys

from empire_harness.common import canonical_json, sha256_bytes

POLICY_VERSION = "empire-harness-seccomp/2"
PROFILES = ("probe", "ipc")  # probe: AF_UNIX denied; ipc: AF_UNIX allowed (IPC control probe + PostgreSQL roles)

DENY_EPERM = (
    "setns", "unshare", "mount", "umount2", "pivot_root", "chroot",
    "open_tree", "move_mount", "fsopen", "fsconfig", "fsmount", "fspick", "mount_setattr",
    "bpf", "ptrace",
    "kexec_load", "kexec_file_load", "init_module", "finit_module", "delete_module",
    "reboot", "swapon", "swapoff",
    # added in /2 (R1/R6 review): io_uring can create sockets/open files outside seccomp's view;
    # kernel keyrings are shared per uid across the host; cross-process memory access; handle opens.
    "io_uring_setup", "io_uring_enter", "io_uring_register", "userfaultfd", "perf_event_open",
    "add_key", "request_key", "keyctl", "process_vm_readv", "process_vm_writev", "pidfd_getfd",
    "open_by_handle_at",
)
AF_UNIX = 1
# Syscalls whose first argument is an address family; denied for AF_UNIX in the "probe" profile.
# seccomp cannot inspect sockaddr pathnames, so pathname confidentiality comes from the private
# filesystem view, not from this rule.
AF_UNIX_DENY = ("socket", "socketpair")
# CLONE_NEWTIME (0x80) is deliberately absent: in clone(2) that bit belongs to the exit-signal field
# (CSIGNAL) and a time namespace can only be requested through clone3/unshare, both denied.
CLONE_NS_FLAGS = {
    "CLONE_NEWNS": 0x00020000,
    "CLONE_NEWCGROUP": 0x02000000,
    "CLONE_NEWUTS": 0x04000000,
    "CLONE_NEWIPC": 0x08000000,
    "CLONE_NEWUSER": 0x10000000,
    "CLONE_NEWPID": 0x20000000,
    "CLONE_NEWNET": 0x40000000,
}
CLONE3_ERRNO = "ENOSYS"

# libseccomp ABI constants (seccomp.h, libseccomp 2.5)
SCMP_ACT_ALLOW = 0x7FFF0000
SCMP_ACT_ERRNO_BASE = 0x00050000
SCMP_CMP_EQ = 4
SCMP_CMP_MASKED_EQ = 7
SCMP_FLTATR_ACT_BADARCH = 2
SCMP_FLTATR_CTL_NNP = 3
SCMP_ARCH_X32 = 0x4000003E  # AUDIT_ARCH_X86_64 without __AUDIT_ARCH_64BIT
NR_SCMP_ERROR = -1


def act_errno(code: int) -> int:
    return SCMP_ACT_ERRNO_BASE | (code & 0xFFFF)


def policy_spec(profile: str = "probe") -> dict:
    """Canonical, machine-readable description of the policy. Its hash is the policy identity."""
    if profile not in PROFILES:
        raise ValueError(f"unknown seccomp profile {profile!r}")
    return {
        "policy_version": POLICY_VERSION,
        "profile": profile,
        "deny_af_unix": list(AF_UNIX_DENY) if profile == "probe" else [],
        "default_action": "ALLOW",
        "deny_eperm": list(DENY_EPERM),
        "clone_deny_if_any_flag": dict(sorted(CLONE_NS_FLAGS.items())),
        "clone3": CLONE3_ERRNO,
        "architectures": ["x86_64 (native)", "x32 (mirrored rules)"],
        "bad_arch_action": "libseccomp default (expected KILL)",
        "inherited_by_children": True,
    }


def policy_hash(profile: str = "probe") -> str:
    return sha256_bytes(canonical_json(policy_spec(profile)))


class SeccompUnavailable(RuntimeError):
    pass


class _ArgCmp(ctypes.Structure):
    _fields_ = [("arg", ctypes.c_uint), ("op", ctypes.c_int), ("datum_a", ctypes.c_uint64), ("datum_b", ctypes.c_uint64)]


class _Version(ctypes.Structure):
    _fields_ = [("major", ctypes.c_uint), ("minor", ctypes.c_uint), ("micro", ctypes.c_uint)]


def _lib():
    if platform.machine() != "x86_64":
        raise SeccompUnavailable(f"policy reviewed for x86_64 only, not {platform.machine()}")
    try:
        lib = ctypes.CDLL("libseccomp.so.2", use_errno=True)
    except OSError as exc:
        raise SeccompUnavailable(f"libseccomp.so.2 not loadable: {exc}") from exc
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_rule_add_array.restype = ctypes.c_int
    lib.seccomp_rule_add_array.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint, ctypes.POINTER(_ArgCmp)]
    lib.seccomp_load.restype = ctypes.c_int
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_export_bpf.restype = ctypes.c_int
    lib.seccomp_export_bpf.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.seccomp_export_pfc.restype = ctypes.c_int
    lib.seccomp_export_pfc.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.seccomp_attr_get.restype = ctypes.c_int
    lib.seccomp_attr_get.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_uint32)]
    lib.seccomp_version.restype = ctypes.POINTER(_Version)
    lib.seccomp_arch_add.restype = ctypes.c_int
    lib.seccomp_arch_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    return lib


def library_version() -> str:
    v = _lib().seccomp_version().contents
    return f"{v.major}.{v.minor}.{v.micro}"


def resolve_all() -> dict:
    lib = _lib()
    out = {}
    for name in DENY_EPERM + ("clone", "clone3") + AF_UNIX_DENY:
        nr = lib.seccomp_syscall_resolve_name(name.encode())
        if nr == NR_SCMP_ERROR or nr < 0:
            raise SeccompUnavailable(f"syscall {name!r} not resolvable on this architecture")
        out[name] = nr
    return out


def _export(lib, ctx, fn) -> bytes:
    fd = os.memfd_create("empire-harness-seccomp", 0)
    try:
        rc = fn(ctx, fd)
        if rc != 0:
            raise SeccompUnavailable(f"export failed rc={rc}")
        os.lseek(fd, 0, os.SEEK_SET)
        chunks = []
        while True:
            b = os.read(fd, 65536)
            if not b:
                break
            chunks.append(b)
        return b"".join(chunks)
    finally:
        os.close(fd)


def build(load: bool, profile: str = "probe") -> dict:
    """Build the filter; when ``load`` is True, install it in the calling process (irreversible).
    With load=False it is a dry build used by preflight. Raises SeccompUnavailable on any error."""
    if profile not in PROFILES:
        raise SeccompUnavailable(f"unknown profile {profile!r}")
    lib = _lib()
    nrs = resolve_all()
    ctx = lib.seccomp_init(SCMP_ACT_ALLOW)
    if not ctx:
        raise SeccompUnavailable("seccomp_init failed")
    try:
        # Mirror every rule for the x32 ABI as well, so x32 syscall numbers cannot bypass them on
        # kernels built with CONFIG_X86_X32_ABI (the current kernel is not; recorded by preflight).
        rc = lib.seccomp_arch_add(ctx, SCMP_ARCH_X32)
        if rc != 0:
            raise SeccompUnavailable(f"seccomp_arch_add(x32) failed rc={rc}")
        eperm = act_errno(errno.EPERM)
        for name in DENY_EPERM:
            rc = lib.seccomp_rule_add_array(ctx, eperm, nrs[name], 0, None)
            if rc != 0:
                raise SeccompUnavailable(f"rule for {name} rejected rc={rc}")
        for flag_name, bit in CLONE_NS_FLAGS.items():
            cmp_ = (_ArgCmp * 1)(_ArgCmp(0, SCMP_CMP_MASKED_EQ, bit, bit))
            rc = lib.seccomp_rule_add_array(ctx, eperm, nrs["clone"], 1, cmp_)
            if rc != 0:
                raise SeccompUnavailable(f"clone rule for {flag_name} rejected rc={rc}")
        rc = lib.seccomp_rule_add_array(ctx, act_errno(errno.ENOSYS), nrs["clone3"], 0, None)
        if rc != 0:
            raise SeccompUnavailable(f"clone3 rule rejected rc={rc}")
        if profile == "probe":
            for name in AF_UNIX_DENY:
                cmp_ = (_ArgCmp * 1)(_ArgCmp(0, SCMP_CMP_EQ, AF_UNIX, 0))
                rc = lib.seccomp_rule_add_array(ctx, eperm, nrs[name], 1, cmp_)
                if rc != 0:
                    raise SeccompUnavailable(f"AF_UNIX rule for {name} rejected rc={rc}")
        badarch = ctypes.c_uint32(0)
        nnp = ctypes.c_uint32(0)
        if lib.seccomp_attr_get(ctx, SCMP_FLTATR_ACT_BADARCH, ctypes.byref(badarch)) != 0:
            raise SeccompUnavailable("cannot read bad-arch action")
        lib.seccomp_attr_get(ctx, SCMP_FLTATR_CTL_NNP, ctypes.byref(nnp))
        bpf = _export(lib, ctx, lib.seccomp_export_bpf)
        pfc = _export(lib, ctx, lib.seccomp_export_pfc).decode("utf-8", "replace")
        info = {
            "policy_version": POLICY_VERSION,
            "profile": profile,
            "policy_spec_sha256": policy_hash(profile),
            "bpf_sha256": sha256_bytes(bpf),
            "bpf_instructions": len(bpf) // 8,
            "bad_arch_action": hex(badarch.value),
            "bad_arch_is_kill": badarch.value in (0x00000000, 0x80000000),  # KILL_THREAD / KILL_PROCESS
            "libseccomp_ctl_nnp": nnp.value,
            "libseccomp_version": library_version(),
            "syscall_numbers": nrs,
            "pfc": pfc,
            "loaded": False,
        }
        if not info["bad_arch_is_kill"]:
            raise SeccompUnavailable(f"unexpected bad-arch action {info['bad_arch_action']}")
        if load:
            rc = lib.seccomp_load(ctx)
            if rc != 0:
                raise SeccompUnavailable(f"seccomp_load failed rc={rc}")
            info["loaded"] = True
        return info
    finally:
        lib.seccomp_release(ctx)


if __name__ == "__main__":  # dry build; prints the policy and its PFC rendering
    i = build(load=False, profile=(sys.argv[1] if len(sys.argv) > 1 else "probe"))
    print(json.dumps({k: v for k, v in i.items() if k != "pfc"}, indent=1))
    print(i["pfc"])
