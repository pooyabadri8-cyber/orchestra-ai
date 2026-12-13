"""G2: strict absolute deadlines, bounded waits, recorded hook failures and identity-safe cgroup
cleanup. Mocks first (fake clock / selector / process / cgroup tree); the only real subprocesses are
tiny, finite (seconds) and owned by the test. No foreign PID is ever signalled: every signalling path
is replaced by a spy."""
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from empire_harness.tests import signal_doubles
from empire_harness import bounded_io, resources


# ------------------------------------------------------------------------------- fakes for bounded_io
class FakeClock:
    """Virtual monotonic time: advances only through sleep()/select()/wait() (and an optional step)."""

    def __init__(self, step=0.0):
        self.t = 1000.0
        self.step = step

    def __call__(self):
        self.t += self.step
        return self.t

    def sleep(self, d):
        self.t += d


VT = None  # the virtual clock used by SilentSelector / FakeProc in the current test


class SilentSelector:
    """Pipes that never become readable and never close (a descendant holds them forever)."""

    def __init__(self):
        self.map = {}

    def register(self, f, ev, data):
        self.map[f] = mock.Mock(fileobj=f, data=data)

    def unregister(self, f):
        self.map.pop(f, None)

    def get_map(self):
        return self.map

    def select(self, timeout=None):
        if VT is not None and timeout:
            VT.sleep(timeout)
        return []

    def close(self):
        pass


class FakeProc:
    def __init__(self, *a, **k):
        self.pid = 999999  # never signalled for real: kill() is a spy
        self.returncode = None
        self.stdout, self.stderr, self.stdin = mock.Mock(), mock.Mock(), mock.Mock()
        self.killed = 0
        self.reapable = True

    def kill(self):
        self.killed += 1
        if self.reapable:
            self.returncode = -9

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            if VT is not None and timeout:
                VT.sleep(timeout)
            raise subprocess.TimeoutExpired("x", timeout)
        return self.returncode


class TestBoundedDeadlinesMocked(unittest.TestCase):
    def setUp(self):
        global VT
        VT = self.clock = FakeClock()

    def tearDown(self):
        global VT
        VT = None

    def run_fake(self, **kw):
        procs = []
        given = kw.pop("_proc", None)

        def popen(*a, **k):
            procs.append(given or FakeProc())
            return procs[-1]
        r = bounded_io.run_bounded(["x"], cap=10, hard_cap=10, _clock=self.clock, _sleep=self.clock.sleep,
                                   _selector_factory=SilentSelector, _popen=popen, **kw)
        return r, procs[0]

    def test_permanently_open_pipe_returns_and_is_not_clean(self):
        r, proc = self.run_fake(timeout=3, term_grace=2)
        self.assertTrue(r.timed_out)
        self.assertEqual(r.killed_reason, "deadline")
        self.assertTrue(r.drain_expired)
        self.assertFalse(r.clean)
        self.assertEqual(proc.killed, 1, "exactly one kill; the hard deadline is never reset")
        self.assertAlmostEqual(r.seconds, 5.0, delta=0.01, msg="execution 3 s + one shared 2 s termination budget")
        self.assertTrue(r.budget.record()["expired"])

    def test_unreapable_child_bounded_wait(self):
        p = FakeProc()
        p.reapable = False
        r, _ = self.run_fake(timeout=1, term_grace=1, _proc=p)
        self.assertFalse(r.reaped)
        self.assertIsNone(r.exit_code)
        self.assertFalse(r.clean)
        self.assertLessEqual(r.seconds, 2.0 + 1e-6)

    def test_failed_on_kill_is_recorded(self):
        def bad_hook(p, budget):
            raise RuntimeError("sweep failed")
        r, _ = self.run_fake(timeout=1, term_grace=1, on_kill=bad_hook)
        self.assertIn("sweep failed", r.on_kill_error)
        self.assertFalse(r.clean)
        self.assertIn("on_kill_error", r.summary())

    def test_stdin_protocol_bounded(self):
        with self.assertRaises(ValueError):
            bounded_io.run_bounded(["x"], timeout=1, cap=1, hard_cap=1, stdin_data=b"x" * (bounded_io.STDIN_MAX + 1))


class TestBoundedRealTiny(unittest.TestCase):
    def test_descendant_holding_pipe_does_not_postpone_return(self):
        # the leader exits at once; a detached grandchild (own session) keeps stdout open for 4 s
        code = ("import os,subprocess,sys,time\n"
                "subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(4)'],start_new_session=True)\n"
                "time.sleep(30)")
        t = time.monotonic()
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", code], timeout=1.0, cap=1024, hard_cap=4096,
                                   new_session=True, term_grace=1.0)
        self.assertLess(time.monotonic() - t, 3.5, "returned before the descendant released the pipe")
        self.assertTrue(r.timed_out)
        self.assertTrue(r.drain_expired)
        self.assertFalse(r.clean, "descendants not verified: never reported clean")
        time.sleep(3.2)  # let the finite grandchild end on its own (never signalled by the test)

    def test_child_never_reads_stdin(self):
        t = time.monotonic()
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", "import time;time.sleep(30)"], timeout=1.0, cap=64, hard_cap=128,
                                   stdin_data=b"y" * bounded_io.STDIN_MAX, term_grace=1.0)
        self.assertLess(time.monotonic() - t, 3.5)
        self.assertFalse(r.stdin_complete)
        self.assertTrue(r.timed_out)
        self.assertFalse(r.clean)

    def test_normal_child_is_clean(self):
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", "import sys;sys.stdout.write(sys.stdin.read())"],
                                   timeout=20, cap=1 << 20, hard_cap=2 << 20, stdin_data=b"z" * 300000)
        self.assertEqual(r.exit_code, 0)
        self.assertEqual(len(r.stdout), 300000)
        self.assertTrue(r.clean and r.stdin_complete and r.reaped)


# --------------------------------------------------------------------------- fake cgroup tree for kill
class FakeCgroups(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        ctrl = {}
        for c in resources.CONTROLLERS:
            base = os.path.join(self.tmp.name, c, "launcher")
            os.makedirs(base)
            ctrl[c] = {"mount": os.path.join(self.tmp.name, c), "base": base}
        self.cgs = resources.CgroupSet("empire-harness-t", {"ok": True, "controllers": ctrl})
        self.cgs.create()
        for c, d in self.cgs.dirs.items():
            with open(os.path.join(d, "cgroup.procs"), "w") as fh:
                fh.write("")
        with open(os.path.join(self.cgs.dirs["freezer"], "freezer.state"), "w") as fh:
            fh.write("THAWED")
        self.signalled = []

    def tearDown(self):
        self.tmp.cleanup()

    def members(self, pids, controllers=resources.CONTROLLERS):
        for c in controllers:
            with open(os.path.join(self.cgs.dirs[c], "cgroup.procs"), "w") as fh:
                fh.write("\n".join(map(str, pids)))

    def budget(self, seconds=0.3):
        clock = FakeClock()
        return bounded_io.TerminationBudget(seconds, clock=clock, sleep=clock.sleep)

    def spy(self, pid, tag, budget):
        self.signalled.append(pid)
        return signal_doubles.outcome("killed", budget)


class TestIdentitySafeCleanup(FakeCgroups):
    def test_freezer_never_frozen_signals_nothing(self):
        self.members([4242])
        real_r = self.cgs._r

        def r(c, f):
            return "FREEZING" if f == "freezer.state" else real_r(c, f)
        clock = FakeClock()
        budget = bounded_io.TerminationBudget(2, clock=clock, sleep=clock.sleep)
        with mock.patch.object(self.cgs, "_r", r), mock.patch.object(resources, "_signal_verified", self.spy):
            rep = self.cgs.kill_all(budget)
        self.assertLessEqual(budget.elapsed(), 2.0 + 1e-9)
        self.assertEqual(self.signalled, [], "no PID may be signalled without a verified frozen set")
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["operator_intervention_required"])

    def test_unreadable_membership_is_not_empty(self):
        os.remove(os.path.join(self.cgs.dirs["pids"], "cgroup.procs"))
        with self.assertRaises(resources.CgroupStateError):
            self.cgs.procs()
        with mock.patch.object(resources, "_signal_verified", self.spy):
            rep = self.cgs.destroy(self.budget())
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["operator_intervention_required"])
        self.assertEqual(self.signalled, [])
        self.assertEqual(self.cgs.sweep_attempts, 0)

    def test_inconsistent_membership_signals_nothing(self):
        self.members([4242], controllers=("memory", "pids", "cpu", "cpuacct"))  # missing from freezer: partial attachment
        with mock.patch.object(resources, "_signal_verified", self.spy):
            rep = self.cgs.kill_all(self.budget())
        self.assertEqual(self.signalled, [])
        self.assertFalse(rep["ok"])
        self.assertTrue(any("inconsistent" in e for e in rep["errors"]))

    def test_descendant_subgroups_are_included(self):
        sub = os.path.join(self.cgs.dirs["freezer"], "calib-x")
        os.mkdir(sub)
        with open(os.path.join(sub, "cgroup.procs"), "w") as fh:
            fh.write("777")
        self.assertIn(777, self.cgs.procs())
        self.assertIn(sub, self.cgs.subgroups())

    def test_frozen_consistent_set_uses_verified_signal_only(self):
        self.members([4242, 4243])
        with open(os.path.join(self.cgs.dirs["freezer"], "freezer.state"), "w") as fh:
            fh.write("FROZEN")
        outcomes = {4242: "killed", 4243: "not in owned cgroup (foreign or reused PID)"}
        with mock.patch.object(resources, "_signal_verified",
                               lambda pid, tag, budget: (self.signalled.append(pid), signal_doubles.outcome(outcomes[pid], budget))[1]):
            rep = self.cgs.kill_all(self.budget())
        self.assertEqual(rep["killed"], [4242])
        self.assertEqual(rep["skipped_unverified"][0]["pid"], 4243)
        self.assertFalse(rep["ok"], "a member that could not be verified and remains is a cleanup failure")

    def test_partial_creation(self):
        cgs = resources.CgroupSet("empire-harness-p", {"ok": True, "controllers": {c: {"base": os.path.dirname(self.cgs.dirs[c])}
                                                                                    for c in resources.CONTROLLERS}})
        os.mkdir(cgs.dirs["memory"])
        cgs.created["memory"] = cgs.dirs["memory"]
        self.assertFalse(cgs.complete)
        with self.assertRaises(resources.CgroupStateError):
            cgs.membership()
        rep = cgs.destroy(self.budget())
        self.assertFalse(rep["ok"])
        self.assertFalse(rep["complete_creation"])


class TestSignalVerified(unittest.TestCase):
    """pidfd FIRST, identity second, signal through the pidfd third. Fakes only: no real signal."""

    def setUp(self):
        self.sent = []
        self.budget = bounded_io.TerminationBudget(10.0)

    def fake_open(self, pid):
        return os.open("/dev/null", os.O_RDONLY)

    def send(self, fd, sig):
        self.sent.append(sig)

    def test_reused_or_foreign_pid_not_signalled(self):
        out = resources._signal_verified(4242, "empire-harness-t", self.budget, _pidfd_open=self.fake_open, _send=self.send,
                                         _read_cgroup=lambda pid: "6:freezer:/some/other/service\n")
        self.assertIn("foreign or reused", out)
        self.assertEqual(self.sent, [])

    def test_unreadable_identity_not_signalled(self):
        def boom(pid):
            raise OSError("gone")
        out = resources._signal_verified(4242, "empire-harness-t", self.budget, _pidfd_open=self.fake_open, _send=self.send, _read_cgroup=boom)
        self.assertEqual(out, "identity unreadable")
        self.assertEqual(self.sent, [])

    def test_exited_before_pidfd(self):
        def gone(pid):
            raise ProcessLookupError()
        self.assertEqual(resources._signal_verified(4242, "t", self.budget, _pidfd_open=gone, _send=self.send), "gone")
        self.assertEqual(self.sent, [])

    def test_owned_member_signalled_via_pidfd(self):
        out = resources._signal_verified(4242, "empire-harness-t", self.budget, _pidfd_open=self.fake_open, _send=self.send,
                                         _read_cgroup=lambda pid: "6:freezer:/launcher/empire-harness-t/calib-pids\n")
        self.assertEqual(out, "killed")
        self.assertEqual(self.sent, [signal.SIGKILL])

    def test_partial_attachment_detected(self):
        txt = "4:memory:/a/empire-harness-t\n8:pids:/a/empire-harness-t\n3:cpu:/empire-harness-t\n2:cpuacct:/\n6:freezer:/empire-harness-t\n"
        self.assertFalse(resources.in_set(txt, "empire-harness-t"))
        self.assertTrue(resources.in_set(txt.replace("cpuacct:/", "cpuacct:/empire-harness-t"), "empire-harness-t"))


if __name__ == "__main__":
    unittest.main()
