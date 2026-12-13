"""Seccomp policy contract (both profiles), privilege verification, FD hygiene and forbidden-probe
safety (directive 7, 13.x and 01B-1-R R1/R6)."""
import ctypes
import errno
import json
import os
import subprocess
import sys
import unittest
from unittest import mock

from empire_harness import privilege_drop, seccomp_policy
from empire_harness.probes import forbidden_syscall_probe as fsp

REQUIRED_DENIALS = {"setns", "unshare", "mount", "umount2", "pivot_root", "chroot", "open_tree", "move_mount",
                    "fsopen", "fsmount", "mount_setattr", "bpf", "ptrace", "kexec_load", "init_module",
                    "finit_module", "delete_module", "reboot", "swapon", "swapoff"}
R6_ADDITIONS = {"io_uring_setup", "io_uring_enter", "io_uring_register", "userfaultfd", "perf_event_open", "add_key",
                "request_key", "keyctl", "process_vm_readv", "process_vm_writev", "pidfd_getfd", "open_by_handle_at"}
ALL_NEW_FLAGS = {"CLONE_NEWNS", "CLONE_NEWCGROUP", "CLONE_NEWUTS", "CLONE_NEWIPC", "CLONE_NEWUSER", "CLONE_NEWPID", "CLONE_NEWNET"}
TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def _status():
    with open("/proc/self/status") as fh:
        return {l.split(":")[0]: l.split(":", 1)[1].strip() for l in fh if ":" in l}


def _af_unix_allowed() -> bool:
    try:
        import socket
        socket.socket(socket.AF_UNIX, socket.SOCK_STREAM).close()
        return True
    except OSError:
        return False


class TestPolicyContract(unittest.TestCase):
    def test_required_and_added_syscalls_denied_in_both_profiles(self):
        for prof in seccomp_policy.PROFILES:
            spec = seccomp_policy.policy_spec(prof)
            self.assertTrue((REQUIRED_DENIALS | R6_ADDITIONS) <= set(spec["deny_eperm"]), prof)
            self.assertEqual(spec["default_action"], "ALLOW")
            self.assertEqual(spec["clone3"], "ENOSYS")
        self.assertEqual(seccomp_policy.policy_spec("probe")["deny_af_unix"], ["socket", "socketpair"])
        self.assertEqual(seccomp_policy.policy_spec("ipc")["deny_af_unix"], [])
        with self.assertRaises(ValueError):
            seccomp_policy.policy_spec("permissive")

    def test_clone_namespace_flags_covered(self):
        flags = seccomp_policy.CLONE_NS_FLAGS
        self.assertEqual(set(flags), ALL_NEW_FLAGS)
        for name, bit in flags.items():
            self.assertEqual(bin(bit).count("1"), 1, name)
        self.assertNotIn(0x80, flags.values(), "CLONE_NEWTIME collides with CSIGNAL in clone(2)")

    def test_policy_hash_stable_and_sensitive(self):
        h = seccomp_policy.policy_hash("probe")
        self.assertEqual(h, seccomp_policy.policy_hash("probe"))
        self.assertNotEqual(h, seccomp_policy.policy_hash("ipc"))
        with mock.patch.object(seccomp_policy, "DENY_EPERM", seccomp_policy.DENY_EPERM[1:]):
            self.assertNotEqual(h, seccomp_policy.policy_hash("probe"))

    def test_dry_build_and_pfc(self):
        for prof in seccomp_policy.PROFILES:
            info = seccomp_policy.build(load=False, profile=prof)
            self.assertFalse(info["loaded"])
            self.assertTrue(info["bad_arch_is_kill"])
            for name in REQUIRED_DENIALS | R6_ADDITIONS | {"clone3"}:
                self.assertIn(f'"{name}"', info["pfc"], (prof, name))
            self.assertIn("ERRNO(38)", info["pfc"])
            self.assertIn("filter for arch x32", info["pfc"])
            self.assertEqual('"socket"' in info["pfc"], prof == "probe", prof)
        with self.assertRaises(seccomp_policy.SeccompUnavailable):
            seccomp_policy.build(load=False, profile="nope")

    def test_missing_libseccomp_is_blocked(self):
        with mock.patch("ctypes.CDLL", side_effect=OSError("not found")):
            with self.assertRaises(seccomp_policy.SeccompUnavailable):
                seccomp_policy.build(load=False)

    def test_unsupported_rule_is_blocked(self):
        real = seccomp_policy._lib

        def lib_with_unknown_syscall():
            lib = real()
            lib.seccomp_syscall_resolve_name = lambda name: -1
            return lib
        with mock.patch.object(seccomp_policy, "_lib", lib_with_unknown_syscall):
            with self.assertRaises(seccomp_policy.SeccompUnavailable):
                seccomp_policy.build(load=False)

    def test_probe_numbers_match_libseccomp(self):
        nrs = seccomp_policy.resolve_all()
        for name, nr in fsp.NR.items():
            self.assertEqual(nrs[name], nr, name)


class TestVerifyUnprivileged(unittest.TestCase):
    GOOD = {"Uid": "65534\t65534\t65534\t65534", "Gid": "65534\t65534\t65534\t65534", "Groups": "",
            "CapInh": "0" * 16, "CapPrm": "0" * 16, "CapEff": "0" * 16, "CapBnd": "0" * 16, "CapAmb": "0" * 16,
            "NoNewPrivs": "1", "Seccomp": "2"}

    def test_good(self):
        self.assertEqual(privilege_drop.verify_unprivileged(self.GOOD, 65534, 65534, True), [])

    def test_each_violation(self):
        for k, bad in (("CapEff", "000001fffeffffff"), ("CapBnd", "0000000000000001"), ("CapPrm", "1" * 16),
                       ("CapAmb", "0000000000000400"), ("CapInh", "0000000000000001"), ("NoNewPrivs", "0"),
                       ("Seccomp", "0"), ("Groups", "0"), ("Uid", "0\t0\t0\t0")):
            self.assertTrue(privilege_drop.verify_unprivileged({**self.GOOD, k: bad}, 65534, 65534, True), k)
        self.assertTrue(privilege_drop.verify_unprivileged({}, 65534, 65534, True))
        self.assertTrue(privilege_drop.verify_unprivileged(self.GOOD, 0, 65534, True), "uid 0 never passes")

    def test_control_mode_only_relaxes_seccomp(self):
        st = {**self.GOOD, "Seccomp": "0"}
        self.assertEqual(privilege_drop.verify_unprivileged(st, 65534, 65534, False), [])
        self.assertTrue(privilege_drop.verify_unprivileged({**st, "CapEff": "1" * 16}, 65534, 65534, False))

    def test_refuses_drop_to_root(self):
        with self.assertRaises(ValueError):
            privilege_drop.drop(0, 0)

    def test_usage_guards(self):
        base = ["--uid", "65534", "--gid", "65534"]
        cases = [
            base + ["--profile", "probe", "--no-seccomp-control", "--", "/usr/bin/python3", "-I", "/x/probes/sandbox_probe.py"],
            base + ["--profile", "probe", "--", "relative/cmd"],
            base + ["--", "/usr/bin/true"],                       # profile missing
            base + ["--profile", "everything", "--", "/usr/bin/true"],
        ]
        for argv in cases:
            self.assertEqual(privilege_drop.main(argv), privilege_drop.EXIT_USAGE, argv)


class TestFdHygiene(unittest.TestCase):
    def test_close_all_above_stdio_in_child(self):
        """Synthetic inherited descriptors (file, directory, high-numbered dup, and a socket pair
        when AF_UNIX is permitted for the test process) must all be closed."""
        code = (
            "import os,sys,json,socket\n"
            f"sys.path.insert(0,{TOOLS!r})\n"
            "from empire_harness import privilege_drop\n"
            "fds=[os.open('/dev/null',os.O_RDONLY), os.open('/',os.O_RDONLY|os.O_DIRECTORY)]\n"
            "fds.append(os.dup2(fds[0],777))\n"
            "try:\n a,b=socket.socketpair(); fds+= [a.detach(), b.detach()]\n"
            "except OSError: pass\n"
            "rep=privilege_drop.close_all_above_stdio()\n"
            "os.write(1,json.dumps({'opened':fds,'rep':rep}).encode())\n"
        )
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, timeout=60)
        out = json.loads(r.stdout)
        self.assertIn(777, out["opened"])
        self.assertEqual(out["rep"]["remaining"], [0, 1, 2], out)
        self.assertIn(out["rep"]["method"], ("close_range", "enumerate"))


class TestForbiddenProbeSafety(unittest.TestCase):
    def test_every_policy_denial_is_probed(self):
        probed = {c[1] for c in fsp.cases()}
        self.assertTrue(set(seccomp_policy.DENY_EPERM) <= probed)
        self.assertTrue({"clone3", "socket", "socketpair"} <= probed)
        clone_flags = {c[2][0] & ~fsp.CLONE_THREAD for c in fsp.cases() if c[1] == "clone"}
        self.assertEqual(clone_flags, set(seccomp_policy.CLONE_NS_FLAGS.values()))

    def test_arguments_are_harmless(self):
        CLONE_SIGHAND = 0x00000800
        for label, name, args, _exp in fsp.cases():
            for a in args:
                self.assertTrue(a is None or isinstance(a, int), label)
            if name == "clone":
                self.assertTrue(args[0] & fsp.CLONE_THREAD and not args[0] & CLONE_SIGHAND, label)
                self.assertTrue(all(a in (None, 0) for a in args[1:]), label)
            if name == "unshare":
                self.assertEqual(args, (0,))
            if name in ("process_vm_readv", "process_vm_writev"):
                self.assertEqual(args[1], None)
                self.assertEqual(args[3], None)

    def test_simulated_forbidden_call_under_live_filter(self):
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall.restype = ctypes.c_long
        ctypes.set_errno(0)
        rc = libc.syscall(ctypes.c_long(308), ctypes.c_long(-1), ctypes.c_long(0))  # setns(-1, 0)
        err = ctypes.get_errno()
        self.assertEqual(rc, -1)
        if _status().get("Seccomp") == "2":
            self.assertEqual(err, errno.EPERM)
        else:
            self.assertEqual(err, errno.EBADF)
            self.skipTest("not inside the harness sandbox; filter attribution not applicable")


@unittest.skipUnless(os.path.exists("/proc/self/status"), "Linux only")
class TestSandboxIdentityWhenInside(unittest.TestCase):
    def test_if_sandboxed_then_unprivileged_and_af_unix_denied(self):
        st = _status()
        if st.get("Seccomp") != "2":
            self.skipTest("not running inside the harness sandbox")
        self.assertNotEqual(os.getuid(), 0)
        self.assertEqual(st["CapEff"], "0" * 16)
        self.assertEqual(st["NoNewPrivs"], "1")
        self.assertFalse(_af_unix_allowed(), "unit tests run under the AF_UNIX-denying probe profile")


if __name__ == "__main__":
    unittest.main()
