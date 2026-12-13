"""R3 G2 live check on the AUTHORIZED runner only: a forced termination through the real cgroup v1
freezer + pidfd sweep and teardown, all inside ONE shared budget.

Skipped unless: running as root, the runner matches common.RUNNER_AUTHORIZATION's signature, and all
five cgroup v1 controllers are available (so it never runs in an ordinary workstation/container, nor
inside the harness sandbox). It creates one run-owned cgroup set beneath the launcher's own cgroups,
runs tiny finite children inside it and signals only processes proven (pidfd + cgroup identity) to be
members of that set."""
import json
import os
import secrets
import sys
import time
import unittest

from empire_harness import bounded_io, resources
from empire_harness.common import RUNNER_AUTHORIZATION


def _authorized_runner() -> bool:
    try:
        with open("/proc/1/cmdline", "rb") as fh:
            argv = [a.decode() for a in fh.read().split(b"\0") if a]
        sig = RUNNER_AUTHORIZATION["runner_signature"]
        return (os.geteuid() == 0 and bool(argv) and argv[0] == sig["pid1_argv0"] and sig["pid1_flag"] in argv[1:]
                and resources.feasibility()["ok"])
    except (OSError, KeyError, ValueError, resources.mount_isolation.MountinfoError):
        return False


@unittest.skipUnless(_authorized_runner(), "not the authorized runner (root + runner signature + cgroup v1 controllers)")
class TestLiveForcedTermination(unittest.TestCase):
    def setUp(self):
        self.cgs = resources.CgroupSet(f"empire-harness-unittest-{secrets.token_hex(4)}", resources.feasibility())
        self.cgs.create()
        self.destroyed = False

    def tearDown(self):
        if not self.destroyed:  # safety net: same single-sweep rules (no second sweep possible)
            self.cgs.destroy(bounded_io.TerminationBudget(5.0, reason="test safety teardown"))

    def test_forced_termination_single_budget_real_cgroup(self):
        # leader sleeps; a grandchild escapes the session (setsid) and keeps NO pipe: only the cgroup
        # sweep can reach it
        code = ("import subprocess,sys,time\n"
                "subprocess.Popen(['/usr/bin/setsid','/usr/bin/sleep','30'],stdin=subprocess.DEVNULL,"
                "stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)\n"
                "time.sleep(30)")
        sweeps = []

        def on_kill(proc, budget):
            rep = self.cgs.kill_all(budget)
            sweeps.append(rep)
            if not rep.get("ok"):
                raise resources.CgroupStateError(f"sweep failed: {rep.get('errors')}")
        t0 = time.monotonic()
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", code], timeout=1.0, cap=4096, hard_cap=8192,
                                   new_session=True, preexec_fn=self.cgs.attach_current_process, on_kill=on_kill,
                                   term_grace=10.0)
        budget = r.budget
        destroy = self.cgs.destroy(budget)
        self.destroyed = True
        elapsed = time.monotonic() - t0
        rec = budget.record()
        log = os.environ.get("EMPIRE_TERMINATION_LOG")
        if log:
            with open(log, "a") as fh:
                fh.write(json.dumps({"test": self.id(), "elapsed_s": round(elapsed, 3), "run": r.summary(),
                                     "sweep": sweeps[0] if sweeps else None, "destroy": destroy,
                                     "sweep_attempts": self.cgs.sweep_attempts}, default=str) + "\n")
        self.assertTrue(r.timed_out)
        self.assertEqual(len(sweeps), 1)
        sweep = sweeps[0]
        self.assertTrue(sweep["frozen"], sweep)
        self.assertTrue(sweep["thawed"], sweep)
        self.assertEqual(sweep["skipped_unverified"], [], sweep)
        self.assertGreaterEqual(len(sweep["killed"]), 2, "leader and the session-escaping grandchild")
        self.assertEqual(sweep["remaining"], [])
        self.assertTrue(sweep["ok"], sweep)
        self.assertTrue(destroy["ok"], destroy)
        self.assertEqual(self.cgs.sweep_attempts, 1)
        self.assertNotIn("kill", destroy, "teardown did not start a second sweep")
        self.assertFalse(any(os.path.exists(d) for d in self.cgs.created.values()))
        self.assertFalse(rec["expired"])
        self.assertLess(elapsed, 1.0 + 10.0, "execution + one shared budget")
        self.assertTrue(r.reaped and r.clean, r.summary())

    def test_normal_exit_single_cleanup_budget(self):
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", "print('ok')"], timeout=20, cap=4096, hard_cap=8192,
                                   preexec_fn=self.cgs.attach_current_process)
        self.assertIsNone(r.budget, "no forced termination: no termination budget was created")
        budget = bounded_io.TerminationBudget(10.0, reason="teardown after normal exit")
        destroy = self.cgs.destroy(budget)
        self.destroyed = True
        self.assertTrue(destroy["ok"], destroy)
        self.assertEqual(self.cgs.sweep_attempts, 0)
        self.assertEqual([e["event"] for e in budget.timeline].count("budget_created"), 1)
        self.assertFalse(budget.expired())


if __name__ == "__main__":
    unittest.main()
