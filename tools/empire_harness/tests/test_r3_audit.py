"""R3 independent-audit remediation tests (findings 01-04).

Verifier cases start from a valid synthetic PASS run, edit the receipt AND the corresponding raw
evidence (resources.json / bootstrap_result.json) together, then recompute every affected hash, so
only semantic verification can reject them; both verifiers must reject for a semantic reason.
Cleanup cases use virtual time, a disposable fake cgroup tree and an rmdir spy: nothing on the host
is signalled or removed."""
import copy
import json
import os
import tempfile
import unittest
from unittest import mock

from empire_harness import bounded_io, independent_verifier as iv, mount_semantics as ms, resources
from empire_harness.tests import receipt_fixtures as rf
from empire_harness.tests import test_r3_semantics as t3
from empire_harness.tests.test_termination import FakeClock
from empire_harness.tests.test_termination_budget import Tree


class AuditBase(t3.Base):
    def tamper_resources(self, mutate, **kw):
        """Apply ``mutate(resources_section)`` to the receipt and raw resources.json, re-hash all."""
        p = self.run_dir(**kw)
        raw = t3.read_json(p, "files/resources.json")
        mutate(raw)
        t3.rewrite_raw(p, "files/resources.json", json.dumps(raw), lambda r: mutate(r["resources"]))
        return p

    def tamper_mask(self, value):
        p = self.run_dir()
        br = t3.read_json(p, "files/bootstrap_result.json")
        br["mask_results"]["/mnt/attach"] = value
        t3.rewrite_raw(p, "files/bootstrap_result.json", json.dumps(br),
                       lambda r: r["child_mount_table"]["mask_results"].__setitem__("/mnt/attach", value))
        return p


def tb(res):
    return res["termination"]["budget"]


class TestFinding01Termination(AuditBase):
    def test_baseline_accepted(self):
        self.accept(self.run_dir())
        self.accept(self.run_dir(fault="ns-collision"))

    def test_impossible_elapsed_and_seconds(self):
        cases = {
            "architect repro: seconds 0.01, elapsed 9999, expired false": lambda x: tb(x).update({"seconds": 0.01, "elapsed": 9999.0, "expired": False}),
            "elapsed 9999 with policy seconds, expired false": lambda x: tb(x).update({"elapsed": 9999.0, "expired": False}),
            "elapsed just over budget, expired false": lambda x: tb(x).update({"elapsed": 10.5, "expired": False}),
            "expired true but elapsed tiny": lambda x: tb(x).update({"expired": True}),
            "negative elapsed": lambda x: tb(x).update({"elapsed": -0.5}),
            "elapsed NaN-like string": lambda x: tb(x).update({"elapsed": "0.003"}),
            "seconds as bool": lambda x: tb(x).update({"seconds": True}),
            "seconds wrong policy": lambda x: tb(x).update({"seconds": 600.0}),
            "expired as int": lambda x: tb(x).update({"expired": 0}),
            "sleeps negative": lambda x: tb(x).update({"sleeps": -1}),
            "unknown budget reason": lambda x: tb(x).update({"reason": "operator said fine"}),
            "kill reason on normal exit": lambda x: tb(x).update({"reason": "deadline"}),
            "extra budget field": lambda x: tb(x).update({"hard_deadline_override": 99}),
        }
        for label, mut in cases.items():
            self.reject(self.tamper_resources(mut), f"F01 {label}")

    def test_contradictory_timeline(self):
        def entry(i, **kw):
            return lambda x: tb(x)["timeline"][i].update(kw)
        cases = {
            "reversed order": lambda x: tb(x)["timeline"].reverse(),
            "event earlier than previous": entry(2, t=0.0005, remaining=9.9995),
            "remaining contradicts deadline": entry(2, remaining=50.0),
            "remaining slightly off beyond precision": entry(2, remaining=9.990),
            "event after recorded elapsed": lambda x: tb(x)["timeline"].append({"t": 8.0, "event": "destroy_end", "remaining": 2.0}),
            "unknown event": lambda x: tb(x)["timeline"].insert(1, {"t": 0.0, "event": "teleport", "remaining": 10.0}),
            "sweep event without attempt": lambda x: tb(x)["timeline"].insert(1, {"t": 0.0, "event": "sweep_start", "remaining": 10.0}),
            "kill events on normal exit": lambda x: tb(x)["timeline"].__setitem__(slice(1, 1),
                [{"t": 0.0, "event": "on_kill_start", "remaining": 10.0}, {"t": 0.0, "event": "on_kill_end", "remaining": 10.0}]),
            "second budget_created": lambda x: tb(x)["timeline"].insert(1, {"t": 0.0, "event": "budget_created", "remaining": 10.0}),
            "destroy_end missing": lambda x: tb(x)["timeline"].pop(),
            "empty timeline": lambda x: tb(x).update({"timeline": []}),
            "t as bool": entry(1, t=False),
        }
        for label, mut in cases.items():
            self.reject(self.tamper_resources(mut), f"F01 timeline {label}")

    def test_invalid_sweep_attempt_types(self):
        cases = {
            "sweep_attempts False": lambda x: x["termination"].update({"sweep_attempts": False}),
            "sweep_attempts 0.0": lambda x: x["termination"].update({"sweep_attempts": 0.0}),
            "sweep_attempts '0'": lambda x: x["termination"].update({"sweep_attempts": "0"}),
            "sweep_attempts 2": lambda x: x["termination"].update({"sweep_attempts": 2}),
            "sweeps_during_run True": lambda x: x["termination"].update({"sweeps_during_run": True}),
            "sweep_attempted 0": lambda x: tb(x).update({"sweep_attempted": 0}),
            "sweep_attempted None": lambda x: tb(x).update({"sweep_attempted": None}),
            "sweep_ok without sweep": lambda x: tb(x).update({"sweep_ok": True}),
        }
        for label, mut in cases.items():
            self.reject(self.tamper_resources(mut), f"F01 {label}")


class TestFinding02Destroy(AuditBase):
    def test_controller_keys_and_values(self):
        cases = {
            "five arbitrary keys": lambda x: x["destroy"].update({"removed": {k: True for k in "abcde"}}),
            "four controllers": lambda x: x["destroy"]["removed"].pop("freezer"),
            "six keys": lambda x: x["destroy"]["removed"].update({"hugetlb": True}),
            "truthy int": lambda x: x["destroy"]["removed"].update({"freezer": 1}),
            "string true": lambda x: x["destroy"]["removed"].update({"cpu": "true"}),
            "false but ok": lambda x: x["destroy"]["removed"].update({"pids": False}),
        }
        for label, mut in cases.items():
            self.reject(self.tamper_resources(mut), f"F02 removed {label}")

    def test_incomplete_creation_operator_and_membership(self):
        cases = {
            "incomplete creation reported as success": lambda x: x["destroy"].update({"complete_creation": False}),
            "complete_creation as int": lambda x: x["destroy"].update({"complete_creation": 1}),
            "false operator intervention (true while ok)": lambda x: x["destroy"].update({"operator_intervention_required": True}),
            "operator intervention missing": lambda x: x["destroy"].pop("operator_intervention_required"),
            "membership evidence non-empty": lambda x: x["destroy"].update({"nonempty_before": [4242]}),
            "membership unknown but ok": lambda x: x["destroy"].update({"nonempty_before": None}),
            "errors present but ok": lambda x: x["destroy"].update({"errors": ["sub-cgroup not removed"]}),
            "removal stopped by deadline but ok": lambda x: x["destroy"].update({"removal_stopped_by_deadline": True}),
            "too few rmdir attempts for five removals": lambda x: x["destroy"].update({"rmdir_attempts": 2}),
            "sweep in destroy without counted attempt": lambda x: x["destroy"].update({"kill": {"ok": True}}),
            "sweep_attempts_before wrong": lambda x: x["destroy"].update({"sweep_attempts_before": 1}),
        }
        for label, mut in cases.items():
            self.reject(self.tamper_resources(mut), f"F02 {label}")

    def test_destroy_budget_vs_shared_budget(self):
        cases = {
            "destroy budget expired": lambda x: x["destroy"].update({"budget": {"remaining_at_end": 0.0, "expired": True}}),
            "destroy remaining differs from destroy_end": lambda x: x["destroy"]["budget"].update({"remaining_at_end": 5.0}),
            "destroy remaining above budget": lambda x: x["destroy"]["budget"].update({"remaining_at_end": 11.0}),
            "destroy expired flag vs remaining": lambda x: x["destroy"]["budget"].update({"expired": True}),
            "destroy budget missing": lambda x: x["destroy"].pop("budget"),
        }
        for label, mut in cases.items():
            self.reject(self.tamper_resources(mut), f"F02 {label}")

    def test_truthful_failed_destroy_is_valid_failure_evidence(self):
        def m(x):
            # a truthful incomplete set: freezer was never created, so it is neither removed nor remaining
            x["destroy"].update({"ok": False, "operator_intervention_required": True, "complete_creation": False,
                                 "rmdir_attempts": 4})
            x["destroy"]["removed"]["freezer"] = False
            x["termination"]["budget"]["timeline"][-1]["ok"] = False
        p = self.run_dir()
        raw = t3.read_json(p, "files/resources.json")
        m(raw)

        def mr(r):
            m(r["resources"])
            r["cleanup"]["cgroups_removed"] = False
            r["cleanup"]["ok"] = False
            r["checks"]["cgroup_empty_and_removed"] = False
            r["checks"]["cleanup_ok"] = False
            r["overall_status"] = "FAIL"
        t3.rewrite_raw(p, "files/resources.json", json.dumps(raw), mr)
        from empire_harness import evidence
        rep = evidence.verify_receipt(p)
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertFalse(rep["acceptance_eligible"])
        self.assertEqual(iv.verify(p), [])


class TestFinding04MaskTypes(AuditBase):
    BAD = {"false": False, "true": True, "0.0": 0.0, "1.0": 1.0, "arbitrary string": "masked", "null": None, "int 1": 1}

    def test_receipts_with_invalid_mask_types_rejected(self):
        for label, value in self.BAD.items():
            self.reject(self.tamper_mask(value), f"F04 mask_results {label}")

    def test_valid_values_only(self):
        inh_text = "".join(l + "\n" for l in rf.INHERITED_MI.splitlines() if " /mnt/project " not in l)
        msk_text = "".join(l + "\n" for l in rf.MASKED_MI.splitlines() if " /mnt/project " not in l)
        inh, msk = ms.parse(inh_text), ms.parse(msk_text)
        self.assertEqual(ms.check_after_masking(inh, msk, {**rf.MASK_RESULTS, "/mnt/project": "absent"}), [])
        for label, value in self.BAD.items():
            errs = ms.check_after_masking(ms.parse(rf.INHERITED_MI), ms.parse(rf.MASKED_MI), {**rf.MASK_RESULTS, "/mnt/attach": value})
            self.assertTrue(errs, f"producer accepted mask result {label}")

    def test_independent_mask_types(self):
        r, files = rf.build()
        boot = json.loads(files["files/bootstrap_result.json"])
        read = lambda rel: files[rel].encode() if rel in files else None  # noqa: E731
        self.assertEqual(iv.mount_findings(r, boot, read, "self-test"), [])
        for label, value in self.BAD.items():
            b2 = copy.deepcopy(boot)
            b2["mask_results"]["/mnt/attach"] = value
            r2 = copy.deepcopy(r)
            r2["child_mount_table"]["mask_results"]["/mnt/attach"] = value
            self.assertTrue(iv.mount_findings(r2, b2, read, "self-test"), f"independent accepted mask result {label}")


# ===================================================================== FINDING 03: no rmdir after deadline
REAL_RMDIR = os.rmdir


class TestFinding03NoDestructiveActionAfterDeadline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tree = Tree(self.tmp.name, tag="empire-harness-f03")
        self.cgs = self.tree.cgs
        self.clock = FakeClock()
        self.attempts = []  # (virtual time, path)

    def tearDown(self):
        self.tmp.cleanup()

    def budget(self, seconds):
        return bounded_io.TerminationBudget(seconds, clock=self.clock, sleep=self.clock.sleep, reason="test")

    def spy(self, succeed=True, advance_after_success=0.0):
        def rmdir(path):
            self.attempts.append((self.clock.t, path))
            if not succeed:
                raise OSError(16, "Device or resource busy")
            for n in os.listdir(path):
                os.unlink(os.path.join(path, n))
            REAL_RMDIR(path)
            self.clock.sleep(advance_after_success)
        return rmdir

    def test_budget_expired_before_destroy_begins(self):
        b = self.budget(0.0)
        with mock.patch.object(resources.os, "rmdir", self.spy()):
            rep = self.cgs.destroy(b)
        self.assertEqual(self.attempts, [], "no rmdir may be initiated with an expired budget")
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["operator_intervention_required"])
        self.assertTrue(rep["removal_stopped_by_deadline"])
        self.assertEqual(rep["removed"], {c: False for c in resources.CONTROLLERS})
        self.assertTrue(all(os.path.isdir(d) for d in self.cgs.created.values()), "all cgroups preserved")
        self.assertEqual(self.cgs.sweep_attempts, 0)

    def test_budget_expires_between_two_controller_directories(self):
        b = self.budget(1.0)
        with mock.patch.object(resources.os, "rmdir", self.spy(advance_after_success=2.0)):
            rep = self.cgs.destroy(b)
        self.assertEqual(len(self.attempts), 1, "only the first controller directory was attempted")
        self.assertTrue(all(t < b.deadline for t, _ in self.attempts))
        first = next(iter(self.cgs.created))
        self.assertTrue(rep["removed"][first])
        self.assertFalse(any(v for c, v in rep["removed"].items() if c != first))
        self.assertTrue(rep["removal_stopped_by_deadline"])
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["operator_intervention_required"])
        preserved = [d for c, d in self.cgs.created.items() if c != first]
        self.assertTrue(all(os.path.isdir(d) for d in preserved))
        self.assertEqual(sorted(rep["remaining_dirs"]), sorted(preserved))

    def test_multiple_failed_removal_attempts_stop_at_deadline(self):
        b = self.budget(0.3)
        with mock.patch.object(resources.os, "rmdir", self.spy(succeed=False)):
            rep = self.cgs.destroy(b)
        self.assertGreater(len(self.attempts), 1, "failed removals are retried")
        self.assertTrue(all(t < b.deadline for t, _ in self.attempts), "no attempt initiated at or after the deadline")
        self.assertEqual(rep["rmdir_attempts"], len(self.attempts))
        self.assertEqual(len({p for _, p in self.attempts}), 1, "stopped before moving on to the next directory")
        self.assertLessEqual(b.elapsed(), 0.3 + 1e-9)
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["operator_intervention_required"])
        self.assertTrue(all(os.path.isdir(d) for d in self.cgs.created.values()))

    def test_partial_cleanup_preserves_state_and_reports_it(self):
        sub = os.path.join(self.cgs.dirs["memory"], "calib-x")
        os.mkdir(sub)
        open(os.path.join(sub, "cgroup.procs"), "w").close()
        b = self.budget(1.0)
        with mock.patch.object(resources.os, "rmdir", self.spy(advance_after_success=0.6)):
            rep = self.cgs.destroy(b)
        # sub-cgroup removed (t=0), first controller removed (t=0.6), then the deadline passes
        self.assertEqual(rep["subgroups_removed"], [sub])
        self.assertEqual(sum(rep["removed"].values()), 1)
        self.assertTrue(all(t < b.deadline for t, _ in self.attempts))
        self.assertFalse(rep["ok"])
        self.assertTrue(rep["operator_intervention_required"])
        left = [d for d in self.cgs.created.values() if os.path.isdir(d)]
        self.assertEqual(len(left), 4)
        self.assertEqual(sorted(rep["remaining_dirs"]), sorted(left))

    def test_thaw_still_happens_after_deadline(self):
        """Documented exception: thaw after a freeze attempt is mandatory and non-destructive."""
        self.tree.set_members([4242])
        real = self.cgs._r
        b = self.budget(0.2)
        with mock.patch.object(self.cgs, "_r", lambda c, f: "FREEZING" if f == "freezer.state" else real(c, f)), \
                mock.patch.object(resources, "_signal_verified", lambda pid, tag, budget: self.fail("no signal expected")):
            rep = self.cgs.kill_all(b)
        self.assertTrue(b.expired())
        self.assertTrue(rep["thawed"])
        with open(os.path.join(self.cgs.dirs["freezer"], "freezer.state")) as fh:
            self.assertEqual(fh.read(), "THAWED")


if __name__ == "__main__":
    unittest.main()
