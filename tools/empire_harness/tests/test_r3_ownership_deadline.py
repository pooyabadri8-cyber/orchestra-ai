"""Stage 01B-1-R3 ownership-binding (F01) and deadline-enforcement (F02) closure.

Ownership cases edit a hash-consistent synthetic receipt AND every raw file carrying the same field,
then recompute all hashes, so only semantic verification can reject. Deadline cases drive the REAL
_signal_verified / kill_all under a scripted or virtual clock with mocked pidfd primitives: no real
process is ever signalled, and the destructive submission primitive is a counting spy."""
from __future__ import annotations

import copy
import errno
import json
import os
import shutil
import signal
import tempfile
import unittest
from unittest import mock

from empire_harness import bounded_io, evidence, independent_verifier as iv, resources
from empire_harness.tests import contract_scenarios as cs
from empire_harness.tests import receipt_fixtures as rf
from empire_harness.tests.test_termination import FakeClock
from empire_harness.tests.test_termination_budget import Tree

LOG = os.environ.get("EMPIRE_CONTRACT_LOG")
STALE = ("hash mismatch", "sidecar", "inventory mismatch", "coverage")
C = ("memory", "pids", "cpu", "cpuacct", "freezer")
CLASSES = {"self-test PASS": ("self-test", None), "fixed-fault": ("self-test", "ns-collision"), "postgres PASS": ("postgres-smoke", None)}


def _log(rec):
    if LOG:
        with open(LOG, "a") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")


# ======================================================================================= F01
class OwnershipBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def receipt(self, mode, fault, *, dirs=None, raw=None, receipt=None, unshare_tag=None, probe=None):
        """Write a run of the given class; ``dirs`` replaces cgroup_dirs in receipt AND raw evidence.
        Only the newest case directory is kept (the sandbox scratch area is inode-quota limited)."""
        prev = os.path.join(self.tmp.name, f"r{self.n}")
        if os.path.isdir(prev):
            shutil.rmtree(prev)
        self.n += 1

        def mutate(r):
            if dirs is not None:
                r["resources"]["cgroup_dirs"] = dict(dirs)
            if receipt:
                receipt(r)

        def files_mutate(files):
            rr = json.loads(files["files/resources.json"])
            if dirs is not None:
                rr["cgroup_dirs"] = dict(dirs)
            if raw:
                raw(rr)
            files["files/resources.json"] = json.dumps(rr)
            if unshare_tag is not None:
                files["files/unshare_command.json"] = json.dumps({"argv": ["unshare"], "stdin_config": {"cgroup_tag": unshare_tag}})
            if probe is not None and "files/probes/resource_probe.stdout.txt" in files:
                files["files/probes/resource_probe.stdout.txt"] = json.dumps({"probe": "resource_probe", "ok": True, "cgroup": probe}) + "\n"
        return rf.write_run(os.path.join(self.tmp.name, f"r{self.n}"), mode=mode, fault=fault, mutate=mutate, files_mutate=files_mutate)

    def judge(self, p, label, *, expect):
        rep = evidence.verify_receipt(p)
        a = iv.assess(p)
        _log({"category": "ownership", "case": label, "expected": expect,
              "producer": {"ok": rep["ok"], "acceptance_eligible": rep["acceptance_eligible"], "errors": rep["errors"]},
              "independent": {"ok": not a["errors"], "acceptance_eligible": a["acceptance_eligible"],
                              "integrity_ok": a["integrity_ok"], "errors": a["errors"]}})
        if expect == "accept":
            self.assertTrue(rep["ok"] and rep["acceptance_eligible"], (label, rep["errors"]))
            self.assertTrue(not a["errors"] and a["acceptance_eligible"], (label, a["errors"]))
            return
        self.assertFalse(rep["ok"] or rep["acceptance_eligible"], f"{label}: producer accepted")
        self.assertFalse(not a["errors"] or a["acceptance_eligible"], f"{label}: independent accepted")
        self.assertTrue(a["integrity_ok"], f"{label}: not a semantic case: {a['errors']}")
        self.assertFalse([e for e in rep["errors"] if any(s in e for s in STALE)], (label, rep["errors"]))


def _mutations():
    d, tag, g = rf.CGROUP_DIRS, rf.CGROUP_TAG, rf.CGROUP_GROUPS
    other = "empire-harness-r-other"

    def q(fn):
        return dict(receipt=lambda r: fn(r["resources"]["qualification"]), raw=lambda rr: fn(rr["qualification"]))
    return {
        "O02 all five foreign-run directories": dict(dirs={c: f"/foreign/{c}/other-run" for c in C}),
        "O03 one controller foreign": dict(dirs={**d, "memory": "/foreign/memory/other-run"}),
        "O03b one controller under another run's tag": dict(dirs={**d, "pids": d["pids"].replace(tag, other)}),
        "O04 controller directories exchanged": dict(dirs={**d, "memory": d["pids"], "pids": d["memory"]}),
        "O04b cpu and cpuacct exchanged": dict(dirs={**d, "cpu": d["cpuacct"], "cpuacct": d["cpu"]}),
        "O05 incorrect run tag, otherwise valid paths": dict(dirs={c: v.replace(tag, other) for c, v in d.items()}),
        "O05b tag correct in paths but raw cgroup_tag foreign": dict(raw=lambda rr: rr.update(cgroup_tag=other)),
        "O05c tag handed to the bootstrap is foreign": dict(unshare_tag=other),
        "O06 correct tag beneath an unqualified controller base": dict(dirs={**d, "memory": f"/sys/fs/cgroup/memory/{tag}"}),
        "O06b correct tag beneath another launcher cgroup": dict(dirs={**d, "pids": f"/sys/fs/cgroup/pids/elsewhere/{tag}"}),
        "O07 receipt and raw agree, contradict qualification": dict(dirs={c: v.replace(tag, other) for c, v in d.items()},
                                                                   raw=lambda rr: rr.update(cgroup_tag=other)),
        "O07b qualification base moved, mount table unchanged": q(lambda x: x["controller_mapping"]["memory"].update(
            base="/sys/fs/cgroup/memory/elsewhere", launcher_cgroup="/elsewhere")),
        "O07c qualification writes outside the owned set": q(lambda x: x["writes"].append("/sys/fs/cgroup/memory/other/memory.limit_in_bytes")),
        "O08 missing raw cgroup_tag": dict(raw=lambda rr: rr.pop("cgroup_tag")),
        "O08b missing controller_mapping": q(lambda x: x.pop("controller_mapping")),
        "O08c missing feasibility record": dict(raw=lambda rr: rr.pop("feasibility")),
        "O08d missing one controller mapping": q(lambda x: x["controller_mapping"].pop("freezer")),
        "O08e missing qualification writes": q(lambda x: x.pop("writes")),
        "O08f cgroup_dirs missing a controller": dict(dirs={c: v for c, v in d.items() if c != "cpuacct"}),
        "O08g cgroup_dirs with an extra controller": dict(dirs={**d, "hugetlb": f"/sys/fs/cgroup/hugetlb/{tag}"}),
        "O09 dot-dot alias": dict(dirs={**d, "memory": d["memory"].replace(f"/{tag}", f"/../session/{tag}")}),
        "O09b trailing slash": dict(dirs={**d, "pids": d["pids"] + "/"}),
        "O09c double slash": dict(dirs={**d, "cpu": d["cpu"].replace("/cpu/", "/cpu//")}),
        "O09d tag prefix confusion": dict(dirs={c: v + "-evil" for c, v in d.items()}),
        "O09e mount prefix confusion": dict(dirs={**d, "freezer": d["freezer"].replace("/freezer/", "/freezer2/")}),
        "O09f dot segment": dict(dirs={**d, "memory": d["memory"].replace("/launcher/", "/launcher/./")}),
        "O09g value of wrong type": dict(dirs={**d, "memory": [d["memory"]]}),
        "probe membership edited in receipt and raw resources, raw probe unchanged": dict(
            receipt=lambda r: r["resources"].update(membership_from_probe={**g, "memory": "/other/" + tag}),
            raw=lambda rr: rr.update(membership_from_probe={**g, "memory": "/other/" + tag})),
    }


class TestOwnershipBinding(OwnershipBase):
    def test_O01_genuine_mapping_accepted_for_every_receipt_class(self):
        for cls, (mode, fault) in CLASSES.items():
            with self.subTest(cls):
                self.judge(self.receipt(mode, fault), f"O01 genuine [{cls}]", expect="accept")

    def test_O02_to_O09_rejected_for_every_receipt_class(self):
        n = 0
        for cls, (mode, fault) in CLASSES.items():
            for label, kw in _mutations().items():
                if label.startswith("probe") and fault is not None:
                    continue  # fixed-fault runs stop before the resource probe
                with self.subTest(f"{label} [{cls}]"):
                    self.judge(self.receipt(mode, fault, **kw), f"{label} [{cls}]", expect="reject")
                    n += 1
        self.assertGreaterEqual(n, 80)

    def test_probe_and_raw_probe_rewritten_together_to_a_foreign_group(self):
        foreign = {c: v.replace(rf.CGROUP_TAG, "empire-harness-r-other") for c, v in rf.CGROUP_GROUPS.items()}
        p = self.receipt("self-test", None, probe=foreign, receipt=lambda r: r["resources"].update(membership_from_probe=foreign),
                         raw=lambda rr: rr.update(membership_from_probe=foreign))
        self.judge(p, "kernel-reported membership consistently foreign", expect="reject")


class TestOwnershipHistories(unittest.TestCase):
    """O10: genuine owned sub-cgroups and preservation histories keep their classification; directory
    records outside the verified owned set are rejected."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sc = cs.build_all()

    def tearDown(self):
        self.tmp.cleanup()

    def _verify(self, sc, name, mutate=None):
        s2 = copy.copy(sc)
        s2.resources = copy.deepcopy(sc.resources)
        if mutate:
            mutate(s2.resources)
        m, f = cs.receipt_mutators(s2, labels_from=sc)
        p = rf.write_run(os.path.join(self.tmp.name, name), mutate=m, files_mutate=f)
        out = evidence.verify_receipt(p), iv.assess(p)
        shutil.rmtree(os.path.dirname(p))
        return out

    def test_O10_legitimate_owned_histories(self):
        for name, acc in (("A2_normal_success_with_subgroup", True), ("J_partial_cleanup", False), ("J2_deadline_between_removals", False),
                          ("J4_vanished_controller", False), ("K_duplicate_sweep_refused", False)):
            with self.subTest(name):
                rep, a = self._verify(self.sc[name], name)
                self.assertTrue(rep["ok"], rep["errors"])
                self.assertEqual(a["errors"], [])
                self.assertIs(rep["acceptance_eligible"], acc)
                self.assertIs(a["acceptance_eligible"], acc)
        sub = self.sc["A2_normal_success_with_subgroup"].resources["destroy"]["subgroups_removed"][0]
        self.assertTrue(sub.startswith(rf.CGROUP_DIRS["memory"] + "/"), "the recorded sub-cgroup lies inside the owned memory cgroup")

    def test_O10_directory_records_outside_the_owned_set_rejected(self):
        tag = rf.CGROUP_TAG
        cases = {
            "removed sub-cgroup in a foreign tree": ("A2_normal_success_with_subgroup",
                                                     lambda r: r["destroy"].update(subgroups_removed=[f"/foreign/memory/x/{tag}/calib-x"])),
            "remaining dir of another run": ("J_partial_cleanup",
                                             lambda r: r["destroy"].update(remaining_dirs=[rf.CGROUP_DIRS["freezer"].replace(tag, tag + "x")])),
            "vanished dir outside the owned set": ("J4_vanished_controller",
                                                  lambda r: r["destroy"].update(vanished_dirs=["/sys/fs/cgroup/cpu/other"])),
            "remaining dir is the launcher's own cgroup": ("J_partial_cleanup",
                                                         lambda r: r["destroy"].update(remaining_dirs=["/sys/fs/cgroup/freezer"])),
        }
        for label, (base, mut) in cases.items():
            with self.subTest(label):
                rep, a = self._verify(self.sc[base], label, mut)
                self.assertFalse(rep["ok"] or rep["acceptance_eligible"], label)
                self.assertTrue(a["errors"] and not a["acceptance_eligible"], label)


# ======================================================================================= F02
class ScriptedClock:
    """Returns the scripted readings in order, then keeps returning the last one."""

    def __init__(self, readings):
        self.readings, self.i = list(readings), 0

    def __call__(self):
        v = self.readings[min(self.i, len(self.readings) - 1)]
        self.i += 1
        return v

    def sleep(self, d):
        pass


class Prims:
    """Mocked pidfd primitives. ``send`` is the destructive submission: a counting spy."""

    def __init__(self, test, *, identity_text=None, on_open=None, on_identity=None, on_send=None, send_exc=None, open_exc=None):
        self.t, self.sent, self.opened = test, [], []
        self.identity_text = "12:freezer:/launcher/empire-harness-t\n" if identity_text is None else identity_text
        self.on_open, self.on_identity, self.on_send, self.send_exc, self.open_exc = on_open, on_identity, on_send, send_exc, open_exc

    def open(self, pid):
        if self.open_exc:
            raise self.open_exc
        fd = os.open("/dev/null", os.O_RDONLY)
        self.opened.append(fd)
        if self.on_open:
            self.on_open()
        return fd

    def identity(self, pid):
        if self.on_identity:
            self.on_identity()
        return self.identity_text

    def send(self, fd, sig):
        self.t.assertEqual(sig, signal.SIGKILL)
        self.sent.append(fd)
        if self.on_send:
            self.on_send()
        if self.send_exc:
            raise self.send_exc

    def all_closed(self):
        for fd in self.opened:
            try:
                os.fstat(fd)
            except OSError as exc:
                if exc.errno == errno.EBADF:
                    continue
            return False
        return True


class TestSignalBoundary(unittest.TestCase):
    TAG = "empire-harness-t"

    def call(self, budget, prims):
        before = (id(budget), budget.seconds, budget.started_at, budget.deadline)
        made = []
        real_init = bounded_io.TerminationBudget.__init__

        def spy_init(self_, *a, **k):
            made.append(1)
            real_init(self_, *a, **k)
        with mock.patch.object(bounded_io.TerminationBudget, "__init__", spy_init):
            out = resources._signal_verified(4242, self.TAG, budget, _pidfd_open=prims.open, _send=prims.send, _read_cgroup=prims.identity)
        self.assertEqual((id(budget), budget.seconds, budget.started_at, budget.deadline), before, "original budget preserved")
        self.assertEqual(made, [], "no replacement budget is ever created")
        self.assertTrue(prims.all_closed(), "every pidfd closed")
        return out

    def vclock(self, seconds=1.0):
        clock = FakeClock()
        return clock, bounded_io.TerminationBudget(seconds, clock=clock, sleep=clock.sleep, reason="deadline")

    def test_D01_deadline_expired_before_pidfd_acquisition(self):
        clock, b = self.vclock()
        clock.sleep(1.0)
        p = Prims(self)
        out = self.call(b, p)
        self.assertEqual((out.kind, p.sent, p.opened), ("deadline_denied", [], []))
        self.assertIsNone(out.submit_t)

    def test_D02_deadline_expires_during_pidfd_acquisition(self):
        clock, b = self.vclock()
        p = Prims(self, on_open=lambda: clock.sleep(1.1))
        out = self.call(b, p)
        self.assertEqual((out.kind, len(p.sent), len(p.opened)), ("deadline_denied", 0, 1))

    def test_D03_deadline_expires_during_identity_verification(self):
        """The architect's reproduction: 1.0 s budget, identity verification consumes 1.1 s."""
        clock, b = self.vclock()
        p = Prims(self, on_identity=lambda: clock.sleep(1.1))
        out = self.call(b, p)
        self.assertEqual((out.kind, len(p.sent)), ("deadline_denied", 0))
        self.assertGreaterEqual(out.decision_t, 1.0)

    def test_D04_deadline_expires_immediately_before_submission(self):
        # readings: budget start, budget_created, check 1, check 2, check 3, check 4 (== deadline), denial time
        b = bounded_io.TerminationBudget(1.0, clock=ScriptedClock([0.0, 0.0, 0.1, 0.2, 0.3, 1.0, 1.0]), sleep=lambda d: None)
        p = Prims(self)
        out = self.call(b, p)
        self.assertEqual((out.kind, len(p.sent), len(p.opened)), ("deadline_denied", 0, 1))

    def test_D05_verified_member_with_remaining_budget_submitted_exactly_once(self):
        clock, b = self.vclock()
        p = Prims(self)
        out = self.call(b, p)
        self.assertEqual((out, out.kind, len(p.sent)), ("killed", "submitted", 1))
        self.assertLess(out.submit_t, 1.0)

    def test_D06_foreign_or_reused_pid_never_submitted(self):
        clock, b = self.vclock()
        for text in ("6:freezer:/system.slice/other.service\n", "6:freezer:/launcher/empire-harness-t2\n", ""):
            with self.subTest(text=text):
                p = Prims(self, identity_text=text)
                out = self.call(b, p)
                self.assertEqual((out.kind, p.sent), ("identity_denied", []))

    def test_D08_pidfd_closed_on_every_return_and_failure_path(self):
        paths = {
            "success": dict(),
            "foreign": dict(identity_text="6:freezer:/x\n"),
            "identity unreadable": dict(on_identity=lambda: (_ for _ in ()).throw(OSError("gone"))),
            "gone at submission": dict(send_exc=ProcessLookupError()),
            "send failure": dict(send_exc=OSError(errno.EPERM, "denied")),
        }
        for label, kw in paths.items():
            with self.subTest(label):
                clock, b = self.vclock()
                p = Prims(self, **kw)
                out = self.call(b, p)
                self.assertEqual(len(p.opened), 1)
                if label in ("gone at submission", "send failure"):
                    self.assertEqual(out.kind, "submit_failed")
                    self.assertIsNotNone(out.submit_t)
        for label, readings in (("deadline after pidfd", [0.0, 0.0, 0.1, 1.0, 1.0]),
                                ("deadline after identity", [0.0, 0.0, 0.1, 0.2, 1.0, 1.0]),
                                ("deadline at submission", [0.0, 0.0, 0.1, 0.2, 0.3, 1.0, 1.0])):
            with self.subTest(label):
                b = bounded_io.TerminationBudget(1.0, clock=ScriptedClock(readings), sleep=lambda d: None)
                p = Prims(self)
                out = self.call(b, p)
                self.assertEqual((out.kind, len(p.opened), p.sent), ("deadline_denied", 1, []))
        for label, exc in (("pidfd_open: process gone", ProcessLookupError()), ("pidfd_open failed", OSError(errno.EMFILE, "x"))):
            with self.subTest(label):
                clock, b = self.vclock()
                p = Prims(self, open_exc=exc)
                out = self.call(b, p)
                self.assertEqual((out.kind, p.opened, p.sent), ("identity_denied", [], []))

    def test_D11_recorded_time_is_the_checked_submission_boundary(self):
        # identity verification happens at 0.1-0.3; the final checked boundary is read at 0.73456
        b = bounded_io.TerminationBudget(1.0, clock=ScriptedClock([0.0, 0.0, 0.1, 0.2, 0.3, 0.73456, 0.8]), sleep=lambda d: None)
        p = Prims(self)
        out = self.call(b, p)
        self.assertEqual((out.kind, out.submit_t), ("submitted", 0.734))

    def test_D13_blocking_submission_reported_without_interruption_claims(self):
        clock, b = self.vclock()
        p = Prims(self, on_send=lambda: clock.sleep(5.0))  # the kernel call blocks past the deadline
        out = self.call(b, p)
        self.assertEqual((out.kind, len(p.sent)), ("submitted", 1))
        self.assertLess(out.submit_t, 1.0, "authorised before the deadline")
        self.assertGreaterEqual(out.decision_t, 1.0, "the submission returned after it: recorded, not hidden")
        self.assertIn("cannot be made atomic", resources._signal_verified.__doc__)


class TestSweepDeadline(unittest.TestCase):
    """kill_all with the REAL _signal_verified on a disposable fake cgroup tree, virtual time."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tree = Tree(self.tmp.name, tag="empire-harness-sd")
        self.cgs = self.tree.cgs
        self.clock = FakeClock()
        self.budget = bounded_io.TerminationBudget(1.0, clock=self.clock, sleep=self.clock.sleep, reason="deadline")
        self.sent = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_sweep(self, members, *, identity_s=0.0, send_s=0.0, exit_during_identity=False):
        self.tree.set_members(list(members))
        real = resources._signal_verified
        tree, clock = self.tree, self.clock
        current = {}

        def identity(pid):
            clock.sleep(identity_s)
            if exit_during_identity:
                tree.set_members([p for p in tree.cgs.procs() if p != pid])
            return f"12:freezer:/launcher/{tree.cgs.tag}\n"

        def send(fd, sig):
            self.sent.append(current["pid"])
            clock.sleep(send_s)
            tree.set_members([p for p in tree.cgs.procs() if p != current["pid"]])

        def f(pid, tag, budget):
            self.assertIs(budget, self.budget, "the ONE shared budget reaches the submission boundary")
            current["pid"] = pid
            return real(pid, tag, budget, _pidfd_open=lambda p: os.open("/dev/null", os.O_RDONLY), _send=send, _read_cgroup=identity)
        with mock.patch.object(resources, "_signal_verified", f):
            return self.cgs.kill_all(self.budget)

    def test_D07_deadline_between_two_members(self):
        rep = self.run_sweep([4242, 4243], send_s=1.5)
        self.assertEqual(self.sent, [4242], "only the submission authorised within the budget")
        self.assertEqual([m["outcome"] for m in rep["member_outcomes"]], ["submitted", "deadline_denied"])
        self.assertLess(rep["member_outcomes"][0]["t"], 1.0)
        self.assertGreaterEqual(rep["member_outcomes"][1]["t"], 1.0)
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["operator_intervention_required"])

    def test_D09_mandatory_thaw_after_expiration(self):
        rep = self.run_sweep([4242], identity_s=1.5)
        self.assertTrue(self.budget.expired())
        self.assertEqual(self.sent, [])
        self.assertTrue(rep["thawed"])
        with open(os.path.join(self.cgs.dirs["freezer"], "freezer.state")) as fh:
            self.assertEqual(fh.read(), "THAWED")

    def test_D10_no_duplicate_sweep_after_deadline_denial(self):
        rep = self.run_sweep([4242], identity_s=1.5)
        self.assertEqual(self.cgs.sweep_attempts, 1)
        with mock.patch.object(resources, "_signal_verified", lambda *a, **k: self.fail("no second sweep")):
            again = self.cgs.kill_all(self.budget)
            d = self.cgs.destroy(self.budget)
        self.assertEqual(again, {"executed": False, "reason": "already_attempted", "ok": None})
        self.assertEqual(self.cgs.sweep_attempts, 1)
        self.assertEqual(d["kill"]["reason"], "already_attempted")
        self.assertEqual(rep["member_outcomes"][0]["outcome"], "deadline_denied")

    def test_D12_denial_never_masquerades_as_submission_or_success(self):
        """The architect's case at sweep level: identity outlasts the budget and the process then
        exits on its own, so membership becomes empty; the sweep is still not successful."""
        rep = self.run_sweep([4242], identity_s=1.1, exit_during_identity=True)
        self.assertEqual(self.sent, [])
        self.assertEqual(rep["remaining"], [], "membership became empty by itself")
        self.assertEqual(rep["killed"], [])
        self.assertIsNone(rep["last_signal_attempt_t"])
        self.assertEqual(rep["member_outcomes"][0]["outcome"], "deadline_denied")
        self.assertEqual(rep["skipped_unverified"], [{"pid": 4242, "reason": "deadline_denied"}])
        self.assertFalse(rep["ok"])
        self.assertTrue(any("deadline" in e for e in rep["errors"]))

    def test_D11_sweep_records_the_boundary_not_the_evaluation_start(self):
        rep = self.run_sweep([4242], identity_s=0.6)
        self.assertEqual(self.sent, [4242])
        self.assertEqual(rep["last_signal_attempt_t"], rep["member_outcomes"][0]["t"])
        self.assertGreaterEqual(rep["last_signal_attempt_t"], 0.6, "recorded after identity verification, at submission")


# ===================================================================== semantic consistency (4.3)
class TestDeadlineEvidenceConsistency(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sc = cs.build_all()
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def check(self, base, label, mut, *, expect="reject"):
        sc = self.sc[base]
        s2 = copy.copy(sc)
        s2.resources = copy.deepcopy(sc.resources)
        mut(s2.resources)
        # a run-time sweep is also recorded raw: keep that copy identical, so only semantics can reject
        if s2.raw_sweeps_during_run:
            s2.raw_sweeps_during_run = [copy.deepcopy(s2.resources["sweep"])]
        prev = os.path.join(self.tmp.name, f"c{self.n}")
        if os.path.isdir(prev):
            shutil.rmtree(prev)
        self.n += 1
        m, f = cs.receipt_mutators(s2, labels_from=sc)
        p = rf.write_run(os.path.join(self.tmp.name, f"c{self.n}"), mutate=m, files_mutate=f)
        rep, a = evidence.verify_receipt(p), iv.assess(p)
        _log({"category": "deadline_consistency", "case": f"{base}: {label}", "expected": expect,
              "producer": {"ok": rep["ok"], "acceptance_eligible": rep["acceptance_eligible"], "errors": rep["errors"]},
              "independent": {"ok": not a["errors"], "acceptance_eligible": a["acceptance_eligible"], "errors": a["errors"]}})
        if expect == "reject":
            self.assertFalse(rep["ok"], f"{label}: producer accepted")
            self.assertTrue(a["errors"], f"{label}: independent accepted")
            self.assertTrue(a["integrity_ok"], label)
        else:
            self.assertTrue(rep["ok"] and not a["errors"], (label, rep["errors"], a["errors"]))
        self.assertFalse(rep["acceptance_eligible"] or a["acceptance_eligible"], label)

    @staticmethod
    def _sig(r):
        return [e for e in r["termination"]["budget"]["timeline"] if e["event"] == "signals"][0]

    def test_contradictory_signal_timing_and_outcomes(self):
        def denied_as_submitted(r):  # coherent relabel, but the submission time is at/after the deadline
            sw = r["sweep"]
            sw["member_outcomes"][0]["outcome"] = "submitted"
            sw["killed"], sw["skipped_unverified"] = [4242], []
            sw["last_signal_attempt_t"] = sw["member_outcomes"][0]["t"]
            self._sig(r).update(killed=1, skipped=0)

        def denial_with_success(r):
            r["sweep"].update(ok=True, errors=[], operator_intervention_required=False)
            r["termination"]["budget"]["sweep_ok"] = True
            [e for e in r["termination"]["budget"]["timeline"] if e["event"] == "sweep_end"][0]["ok"] = True

        def denial_before_deadline(r):
            r["sweep"]["member_outcomes"][0]["t"] = 0.5

        def lst_at_evaluation_start(r):
            r["sweep"]["last_signal_attempt_t"] = 0.0
            r["sweep"]["member_outcomes"][0]["t"] = 0.0

        def member_dropped(r):
            r["sweep"]["member_outcomes"].pop()

        def processed_after_denial(r):
            mo = r["sweep"]["member_outcomes"]
            mo[0], mo[1] = mo[1], mo[0]

        def submission_count_mismatch(r):
            self._sig(r)["killed"] = 2

        def reason_without_denial(r):
            r["sweep"]["skipped_unverified"][0]["reason"] = "identity unreadable"

        def operator_flag_cleared(r):
            r["sweep"]["operator_intervention_required"] = False

        def submitted_outside_frozen_interval(r):
            r["sweep"]["member_outcomes"][0]["t"] = 0.9
            r["sweep"]["last_signal_attempt_t"] = 0.9

        cases = [
            ("L1_deadline_during_identity", "deadline denial relabelled as a submission (count, killed, time adjusted)", denied_as_submitted),
            ("L1_deadline_during_identity", "deadline-denied sweep claimed successful once membership is empty", denial_with_success),
            ("L1_deadline_during_identity", "deadline denial dated before the deadline", denial_before_deadline),
            ("L1_deadline_during_identity", "reason no longer deadline_denied", reason_without_denial),
            ("L1_deadline_during_identity", "operator intervention cleared on a denied sweep", operator_flag_cleared),
            ("L3_deadline_between_members", "a member's outcome dropped", member_dropped),
            ("L3_deadline_between_members", "a member processed after a deadline denial", processed_after_denial),
            ("L3_deadline_between_members", "signals event counts two submissions", submission_count_mismatch),
            ("C_forced_termination_sweep_ok", "submission moved outside the frozen interval", submitted_outside_frozen_interval),
            ("L2_blocking_submission", "submission time set to evaluation start (before the boundary)", lst_at_evaluation_start),
        ]
        for base, label, mut in cases:
            with self.subTest(label):
                if label.startswith("submission time set to evaluation start"):
                    # 0.0 is a legitimate boundary in this history; the contradiction is lst vs member t
                    self.check(base, label, lambda r: r["sweep"].update(last_signal_attempt_t=None))
                else:
                    self.check(base, label, mut)

    def test_correct_failures_remain_valid(self):
        for base in ("L1_deadline_during_identity", "L2_blocking_submission", "L3_deadline_between_members"):
            with self.subTest(base):
                self.check(base, "unmodified", lambda r: None, expect="valid_failure")


if __name__ == "__main__":
    unittest.main()
