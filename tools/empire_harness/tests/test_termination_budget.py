"""R3 G2: ONE shared absolute termination/cleanup deadline and at most one cgroup sweep per run.

Deterministic virtual time (injected monotonic clock + sleep), a disposable fake cgroup tree in a
temporary directory, and spies for every signalling path. Every test asserts the elapsed virtual
time AND the number of sweep attempts. No real host process is ever signalled; the only real
subprocesses are tiny, finite and owned by the test."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

from empire_harness import bounded_io, launcher, resources
from empire_harness.tests import signal_doubles
from empire_harness.tests.test_termination import VT, FakeClock, FakeProc, SilentSelector  # noqa: F401
from empire_harness.tests import test_termination as tt


class Tree:
    """Fake cgroup v1 tree: five controller dirs, cgroup.procs files and a freezer.state file."""

    def __init__(self, root, tag="empire-harness-r3"):
        ctrl = {}
        for c in resources.CONTROLLERS:
            base = os.path.join(root, c, "launcher")
            os.makedirs(base)
            ctrl[c] = {"mount": os.path.join(root, c), "base": base}
        self.cgs = resources.CgroupSet(tag, {"ok": True, "controllers": ctrl})
        self.cgs.create()
        self.set_members([])
        self.freezer("THAWED")

    def set_members(self, pids, controllers=resources.CONTROLLERS):
        for c in resources.CONTROLLERS:
            with open(os.path.join(self.cgs.dirs[c], "cgroup.procs"), "w") as fh:
                fh.write("\n".join(map(str, pids)) if c in controllers else "")

    def freezer(self, state):
        with open(os.path.join(self.cgs.dirs["freezer"], "freezer.state"), "w") as fh:
            fh.write(state)


REAL_RMDIR = os.rmdir


def fake_rmdir(path):
    """cgroupfs-like rmdir for the fake tree: refuse while cgroup.procs lists members; the kernel's
    virtual control files vanish with the directory."""
    procs = os.path.join(path, "cgroup.procs")
    if os.path.exists(procs):
        with open(procs) as fh:
            if fh.read().strip():
                raise OSError(16, "Device or resource busy")
    for name in os.listdir(path):
        p = os.path.join(path, name)
        if os.path.isdir(p):
            raise OSError(16, "Device or resource busy")  # child cgroup still present
        os.unlink(p)
    REAL_RMDIR(path)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tree = Tree(self.tmp.name)
        self.cgs = self.tree.cgs
        self.clock = FakeClock()
        self.signals = []
        tt.VT = self.clock

    def tearDown(self):
        tt.VT = None
        self.tmp.cleanup()

    def budget(self, seconds=10.0):
        return bounded_io.TerminationBudget(seconds, clock=self.clock, sleep=self.clock.sleep, reason="test")

    def spy(self, outcome="killed", empty_after=True):
        def f(pid, tag, budget):
            self.signals.append(pid)
            out = signal_doubles.outcome(outcome, budget)
            if out.kind == "submitted" and empty_after:
                self.tree.set_members([p for p in self.cgs.procs() if p != pid])
            return out
        return f

    def freezing_forever(self):
        real = self.cgs._r
        return mock.patch.object(self.cgs, "_r", lambda c, f: "FREEZING" if f == "freezer.state" else real(c, f))


class TestSharedBudget(Base):
    def test_callback_consumes_most_budget_sweep_gets_only_remainder(self):
        """on_kill burns 8 s of the 10 s budget, then sweeps; the sweep may use only the last 2 s."""
        self.tree.set_members([4242])
        seen = {}

        def on_kill(proc, budget):
            self.clock.sleep(8.0)                      # slow callback work
            seen["remaining"] = budget.remaining()
            with self.freezing_forever(), mock.patch.object(resources, "_signal_verified", self.spy()):
                seen["sweep"] = self.cgs.kill_all(budget)
        r = bounded_io.run_bounded(["x"], timeout=3, cap=10, hard_cap=10, term_grace=10, on_kill=on_kill,
                                   _clock=self.clock, _sleep=self.clock.sleep, _selector_factory=SilentSelector,
                                   _popen=lambda *a, **k: FakeProc())
        self.assertAlmostEqual(seen["remaining"], 2.0, places=6)
        self.assertEqual(seen["sweep"]["budget_remaining_at_start"], 2.0)
        self.assertAlmostEqual(r.seconds, 3.0 + 10.0, delta=1e-6, msg="exec 3 s + ONE 10 s budget, nothing more")
        self.assertEqual(self.cgs.sweep_attempts, 1)
        self.assertEqual(self.signals, [], "freezer never FROZEN: nothing signalled")
        self.assertTrue(r.budget.record()["sweep_attempted"])

    def test_callback_exceeds_deadline_no_new_window(self):
        self.tree.set_members([4242])
        seen = {}

        def on_kill(proc, budget):
            self.clock.sleep(11.0)                     # overruns the whole budget
            sleeps_before = budget.sleeps
            seen["sweep"] = self.cgs.kill_all(budget)
            seen["sleeps_in_sweep"] = budget.sleeps - sleeps_before
        r = bounded_io.run_bounded(["x"], timeout=3, cap=10, hard_cap=10, term_grace=10, on_kill=on_kill,
                                   _clock=self.clock, _sleep=self.clock.sleep, _selector_factory=SilentSelector,
                                   _popen=lambda *a, **k: FakeProc())
        self.assertEqual(seen["sleeps_in_sweep"], 0, "an expired budget opens no new wait window")
        self.assertFalse(seen["sweep"]["ok"])
        self.assertAlmostEqual(r.seconds, 3.0 + 11.0, delta=1e-6, msg="only the callback's own overrun; no extra waits")
        self.assertEqual(self.cgs.sweep_attempts, 1)
        self.assertTrue(r.drain_expired)
        self.assertFalse(r.clean)

    def test_freezer_never_frozen_zero_signals(self):
        self.tree.set_members([4242])
        b = self.budget(2.0)
        with self.freezing_forever(), mock.patch.object(resources, "_signal_verified", self.spy()):
            rep = self.cgs.kill_all(b)
        self.assertEqual(self.signals, [])
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["operator_intervention_required"])
        self.assertLessEqual(b.elapsed(), 2.0 + 1e-9)
        self.assertEqual(self.cgs.sweep_attempts, 1)
        self.assertTrue(rep["thawed"], "thaw after the freeze attempt is explicit and recorded")

    def test_unreadable_membership_zero_signals(self):
        self.tree.freezer("FROZEN")
        os.remove(os.path.join(self.cgs.dirs["pids"], "cgroup.procs"))
        b = self.budget(2.0)
        with mock.patch.object(resources, "_signal_verified", self.spy()):
            rep = self.cgs.kill_all(b)
        self.assertEqual(self.signals, [])
        self.assertFalse(rep["ok"])
        self.assertIsNone(rep["remaining"], "unknown membership is never reported as empty")
        self.assertLessEqual(b.elapsed(), 2.0 + 1e-9)
        self.assertEqual(self.cgs.sweep_attempts, 1)

    def test_membership_differs_across_controllers_zero_signals(self):
        self.tree.freezer("FROZEN")
        self.tree.set_members([4242], controllers=("memory", "pids", "cpu", "cpuacct"))
        b = self.budget(2.0)
        with mock.patch.object(resources, "_signal_verified", self.spy()):
            rep = self.cgs.kill_all(b)
        self.assertEqual(self.signals, [])
        self.assertFalse(rep["ok"])
        self.assertLessEqual(b.elapsed(), 2.0 + 1e-9)
        self.assertEqual(self.cgs.sweep_attempts, 1)

    def test_foreign_or_reused_pid_zero_signals(self):
        self.tree.freezer("FROZEN")
        self.tree.set_members([4242])
        sent = []
        fd_open = lambda pid: os.open("/dev/null", os.O_RDONLY)  # noqa: E731
        real = resources._signal_verified
        verify = lambda pid, tag, budget: real(pid, tag, budget, _pidfd_open=fd_open, _send=lambda fd, sig: sent.append(sig),  # noqa: E731
                                       _read_cgroup=lambda p: "6:freezer:/system.slice/other.service\n")
        b = self.budget(1.0)
        with mock.patch.object(resources, "_signal_verified", verify):
            rep = self.cgs.kill_all(b)
        self.assertEqual(sent, [], "a PID not proven to be in the owned cgroup is never signalled")
        self.assertEqual(rep["skipped_unverified"][0]["pid"], 4242)
        self.assertFalse(rep["ok"])
        self.assertLessEqual(b.elapsed(), 1.0 + 1e-9)
        self.assertEqual(self.cgs.sweep_attempts, 1)

    def test_failed_sweep_is_never_repeated_by_destroy(self):
        self.tree.freezer("FROZEN")
        self.tree.set_members([4242])
        b = self.budget(2.0)
        calls = []
        real_kill = resources.CgroupSet.kill_all

        def counting(self_, budget):
            calls.append(budget)
            return real_kill(self_, budget)
        with mock.patch.object(resources.CgroupSet, "kill_all", counting), \
                mock.patch.object(resources, "_signal_verified", self.spy(outcome="not in owned cgroup (foreign or reused PID)")):
            first = self.cgs.kill_all(b)
            rep = self.cgs.destroy(b)
        self.assertFalse(first["ok"])
        self.assertEqual(len(calls), 1, "destroy() must not call kill_all a second time after a failed sweep")
        self.assertEqual(self.cgs.sweep_attempts, 1)
        self.assertEqual(self.signals, [4242], "the PID was evaluated exactly once")
        self.assertTrue(rep["operator_intervention_required"])
        self.assertTrue(all(os.path.isdir(d) for d in self.cgs.created.values()), "non-empty cgroups are preserved")
        self.assertLessEqual(b.elapsed(), 2.0 + 1e-9)

    def test_second_kill_all_call_sends_nothing(self):
        self.tree.freezer("FROZEN")
        self.tree.set_members([4242])
        b = self.budget(1.0)
        with mock.patch.object(resources, "_signal_verified", self.spy(outcome="identity unreadable")):
            self.cgs.kill_all(b)
            second = self.cgs.kill_all(b)
        # contract v5 skip record: no outcome, nothing sent, refusal recorded in the timeline
        self.assertEqual(second, {"executed": False, "reason": "already_attempted", "ok": None})
        self.assertEqual([e["event"] for e in b.timeline].count("sweep_refused_already_attempted"), 1)
        self.assertEqual(self.signals, [4242])
        self.assertEqual(self.cgs.sweep_attempts, 1)

    def test_multiple_paths_share_one_rmdir_deadline(self):
        # every controller dir (and a sub-cgroup) refuses rmdir; with R2's per-path windows this took
        # 6 x wait_s; now all removal attempts share the one 1.0 s budget
        for d in self.cgs.created.values():
            open(os.path.join(d, "blocker"), "w").close()
        os.mkdir(os.path.join(self.cgs.dirs["memory"], "calib-x"))
        open(os.path.join(self.cgs.dirs["memory"], "calib-x", "cgroup.procs"), "w").close()
        open(os.path.join(self.cgs.dirs["memory"], "calib-x", "blocker"), "w").close()
        b = self.budget(1.0)
        rep = self.cgs.destroy(b)
        self.assertAlmostEqual(b.elapsed(), 1.0, delta=1e-6)
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["operator_intervention_required"])
        self.assertEqual(self.cgs.sweep_attempts, 0, "empty membership: no sweep at all")

    def test_successful_termination_within_one_budget(self):
        self.tree.freezer("FROZEN")
        self.tree.set_members([4242, 4243])
        b = self.budget(10.0)
        with mock.patch.object(resources, "_signal_verified", self.spy()), mock.patch.object(resources.os, "rmdir", fake_rmdir):
            sweep = self.cgs.kill_all(b)
            rep = self.cgs.destroy(b)
        self.assertTrue(sweep["ok"], sweep)
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(sorted(self.signals), [4242, 4243])
        self.assertEqual(self.cgs.sweep_attempts, 1)
        self.assertFalse(any(os.path.exists(d) for d in self.cgs.created.values()), "no owned cgroup left")
        self.assertLess(b.elapsed(), 10.0)
        events = [e["event"] for e in b.timeline]
        self.assertEqual(events.count("sweep_start"), 1)
        self.assertIn("destroy_end", events)


class TestLauncherExceptionPath(Base):
    """The run_isolated exception handler reuses the run's budget and never repeats the sweep."""

    def test_exception_after_failed_sweep_does_not_repeat_it(self):
        from empire_harness.tests import test_resource_gate as gate
        harness = gate.TestGateOrdering("test_qualified_envelope_reaches_launch")
        harness.setUp()
        try:
            counter = {"kill_all": 0}
            real_kill = resources.CgroupSet.kill_all

            class RealDestroySet(gate.FakeCgroupSet):
                destroy = resources.CgroupSet.destroy

                def kill_all(self_, budget):
                    counter["kill_all"] += 1
                    return real_kill(self_, budget)
            clock = self.clock

            def launch(argv, **kw):
                cgs = launcher_cgs[0]
                for c in resources.CONTROLLERS:
                    with open(os.path.join(cgs.dirs[c], "cgroup.procs"), "w") as fh:
                        fh.write("4242")
                with open(os.path.join(cgs.dirs["freezer"], "freezer.state"), "w") as fh:
                    fh.write("FROZEN")
                budget = bounded_io.TerminationBudget(10.0, clock=clock, sleep=clock.sleep, reason="deadline")
                try:
                    kw["on_kill"](object(), budget)
                except resources.CgroupStateError:
                    pass
                raise RuntimeError("simulated crash after the termination callback")
            launcher_cgs = []

            def make(*a, **k):
                s = RealDestroySet(*a, **k)
                launcher_cgs.append(s)
                return s
            with mock.patch.object(launcher.resources, "CgroupSet", make), \
                    mock.patch.object(launcher.bounded_io, "run_bounded", launch), \
                    mock.patch.object(resources, "_signal_verified", self.spy(outcome="identity unreadable")):
                with self.assertRaises(RuntimeError):
                    launcher.run_isolated("self-test", None)
            cgs = launcher_cgs[0]
            self.assertEqual(counter["kill_all"], 1, "exception teardown must not start a second sweep")
            self.assertEqual(cgs.sweep_attempts, 1)
            self.assertEqual(self.signals, [4242], "each member evaluated once")
            self.assertTrue(all(os.path.isdir(d) for d in cgs.created.values()), "non-empty owned cgroups preserved")
            self.assertLessEqual(self.clock.t - 1000.0, 10.0 + 1e-6, "one shared 10 s budget for sweep + exception teardown")
        finally:
            harness.tearDown()


class TestRealTinyPipes(unittest.TestCase):
    def test_child_and_descendant_hold_pipes_whole_path_in_one_budget(self):
        code = ("import os,subprocess,sys,time\n"
                "subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(5)'],start_new_session=True)\n"
                "time.sleep(30)")
        seen = {}

        def on_kill(proc, budget):
            seen["start"] = budget.remaining()
            budget.sleep(0.5)                     # simulated sweep work, bounded by the budget
            seen["after"] = budget.remaining()
        t = time.monotonic()
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", code], timeout=1.0, cap=1024, hard_cap=4096,
                                   new_session=True, term_grace=1.5, on_kill=on_kill)
        elapsed = time.monotonic() - t
        self.assertLess(elapsed, 1.0 + 1.5 + 0.5, "exec + ONE 1.5 s budget (callback included)")
        self.assertLess(seen["after"], seen["start"])
        self.assertTrue(r.drain_expired)
        self.assertFalse(r.clean, "descendant still holds the pipe: incomplete cleanup is reported")
        rec = r.budget.record()
        self.assertEqual([e["event"] for e in rec["timeline"]].count("budget_created"), 1)
        self.assertTrue(rec["expired"])
        time.sleep(4.2)  # the finite grandchild ends on its own; the test signals nothing


if __name__ == "__main__":
    unittest.main()
