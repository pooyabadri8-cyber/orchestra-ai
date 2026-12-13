"""Probe terminal-state contract (Stage 01B-2B-R1, F01) — synthetic receipts only.

The 01B-2B qualification found that BOTH verifiers accepted a receipt whose required Kernel probe had
been killed by the deadline. These tests pin the corrected contract (``probe-terminal/1``) in all three
modes, for the producer (``launcher._required_evidence_complete``), the producer verifier
(``evidence.verify_receipt``) and the standalone ``independent_verifier``.

Semantic negative controls are written hash-consistent (receipt, raw ``files/bootstrap_result.json``,
manifest and SHA256SUMS all agree), so a rejection can only come from the semantic layer. Synthetic
kernel-foundation receipts are fixtures; they are never evidence of a Kernel execution.
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
import types
import unittest

from empire_harness import evidence, independent_verifier as iv, launcher, receipt_policy as rp
from empire_harness.common import HARNESS_VERSION
from empire_harness.tests import receipt_fixtures as rf
from empire_harness.tests import test_kernel_foundation_contract as kfc

KMODE = rp.KERNEL_MODE
MODES = ("self-test", "postgres-smoke", KMODE)
ORDINARY = {"self-test": "unit_tests", "postgres-smoke": "pg_client", KMODE: "kernel_foundation"}
INTEGRITY_WORDS = ("hash mismatch", "SHA256SUMS", "sidecar", "inventory mismatch", "coverage", "does not match the receipt")


def _build(mode):
    return kfc.build(None) if mode == KMODE else rf.build(mode, None)


class _Writer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, mode, mut=None) -> str:
        """``mut(receipt, raw_bootstrap_dict, files)`` edits all three before anything is hashed."""
        receipt, files = _build(mode)
        receipt, files = copy.deepcopy(receipt), dict(files)
        br = json.loads(files["files/bootstrap_result.json"])
        if mut:
            mut(receipt, br, files)
        files["files/bootstrap_result.json"] = json.dumps(br)
        self.n += 1
        d = os.path.join(self.tmp.name, f"t{self.n}")
        os.makedirs(d, mode=0o700)
        w = evidence.EvidenceWriter(d)
        for rel, content in files.items():
            w.add(rel, content)
        return str(w.finalize(receipt, "synthetic terminal-contract summary\n", validate=False))

    def accepted(self, p, fresh=True):
        rep, a = evidence.verify_receipt(p), iv.assess(p)
        self.assertEqual(rep["errors"], [], "producer verifier rejected a consistent receipt")
        self.assertEqual(a["errors"], [], "independent verifier rejected a consistent receipt")
        self.assertTrue(rep["acceptance_eligible"] and a["acceptance_eligible"])
        self.assertIs(rep["fresh_qualification_eligible"], fresh)
        self.assertIs(a["fresh_qualification_eligible"], fresh)
        return rep, a

    def rejected(self, p, label, semantic=True):
        rep, a = evidence.verify_receipt(p), iv.assess(p)
        self.assertFalse(rep["acceptance_eligible"] or rep["ok"], f"{label}: producer verifier accepted")
        self.assertTrue(a["errors"], f"{label}: independent verifier accepted")
        self.assertFalse(a["acceptance_eligible"], label)
        self.assertNotEqual(iv.main([p]), 0, label)
        if semantic:   # the controls are hash-consistent: no finding may be an integrity finding
            for e in rep["errors"] + a["errors"]:
                self.assertFalse(any(w in e for w in INTEGRITY_WORDS), f"{label}: integrity finding {e!r}")
        return rep, a


def _both(name, **changes):
    """Mutator: apply ``changes`` to the command record AND the raw probe record of ``name`` (consistent)."""
    def m(r, br, _files):
        for c in r["commands"][1:]:
            if c.get("probe") == name:
                c.update(copy.deepcopy(changes))
        br["probes"][name].update(copy.deepcopy(changes))
    return m


def _drop(name, *keys):
    def m(r, br, _files):
        for c in r["commands"][1:]:
            if c.get("probe") == name:
                for k in keys:
                    c.pop(k, None)
        for k in keys:
            br["probes"][name].pop(k, None)
    return m


def _cont(br, name):
    """Keep the self-test containment summary equal to the (mutated) raw probe record."""
    cont, pr = br.get("containment"), br["probes"].get(name)
    if not cont or pr is None:
        return
    if name == "containment_deadline":
        cont["deadline"].update({k: pr.get(k) for k in ("timed_out", "killed_reason", "seconds", "clean", "drain_expired")})
    elif name == "containment_flood":
        cont["flood"].update({k: pr.get(k) for k in ("stdout_total", "stdout_truncated", "killed_reason", "exit_code", "clean")})


def _both_cont(name, **changes):
    inner = _both(name, **changes)

    def m(r, br, files):
        inner(r, br, files)
        _cont(br, name)
    return m


class PositiveControls(_Writer):
    def test_consistent_receipts_accepted_and_fresh_in_every_mode(self):
        for mode in MODES:
            with self.subTest(mode):
                p = self.write(mode)
                self.accepted(p)
                with open(p) as fh:
                    r = json.load(fh)
                self.assertEqual(r["harness"]["version"], HARNESS_VERSION)
                for c in r["commands"][1:]:
                    self.assertEqual(set(c), rp.PROBE_RECORD_KEYS_FULL)

    def test_deliberate_deadline_and_flood_probes_are_valid(self):
        p = self.write("self-test")
        self.accepted(p)
        with open(p) as fh:
            cmds = {c["probe"]: c for c in json.load(fh)["commands"][1:]}
        self.assertEqual((cmds["containment_deadline"]["exit_code"], cmds["containment_deadline"]["timed_out"],
                          cmds["containment_deadline"]["killed_reason"]), (-9, True, "deadline"))
        self.assertEqual((cmds["containment_flood"]["exit_code"], cmds["containment_flood"]["stdout_truncated"],
                          cmds["containment_flood"]["killed_reason"]), (-9, True, "output hard cap exceeded"))

    def test_truthful_failure_is_valid_evidence_but_never_acceptance(self):
        """A killed probe, truthfully recorded with required_evidence_complete=False and status FAIL, is
        VALID evidence of a failure (the contract does not hide failures); labelled PASS it is rejected."""
        for mode in MODES:
            with self.subTest(mode):
                kill = _both(ORDINARY[mode], timed_out=True, killed_reason="deadline", exit_code=-9)

                def fail(r, br, files, kill=kill):
                    kill(r, br, files)
                    r["checks"]["required_evidence_complete"] = False
                    r["overall_status"] = "FAIL"
                p = self.write(mode, fail)
                rep, a = evidence.verify_receipt(p), iv.assess(p)
                self.assertEqual(rep["errors"], [])
                self.assertEqual(a["errors"], [])
                self.assertFalse(rep["acceptance_eligible"] or a["acceptance_eligible"])
                self.rejected(self.write(mode, kill), f"{mode}: killed probe labelled PASS")


class OrdinaryProbeNegatives(_Writer):
    """Every applicable case in all three modes, against an ordinary probe of the mode."""

    CASES = {
        "wrong exit code": {"exit_code": 1},
        "negative exit code": {"exit_code": -9},
        "boolean exit code": {"exit_code": False},
        "string exit code": {"exit_code": "0"},
        "null exit code": {"exit_code": None},
        "unexpected timeout": {"timed_out": True},
        "string timeout": {"timed_out": "false"},
        "unexpected kill reason": {"killed_reason": "deadline"},
        "unclean termination": {"clean": False},
        "string clean": {"clean": "true"},
        "unresolved drain": {"drain_expired": True},
        "unreaped process": {"reaped": False},
        "session leftovers": {"session_leftovers": [4242]},
        "incomplete stdin": {"stdin_complete": False},
        "on_kill error": {"on_kill_error": "OSError: x"},
        "unexpected stderr truncation": {"stderr_truncated": True},
        "deadline exception on an ordinary probe": {"exit_code": -9, "timed_out": True, "killed_reason": "deadline"},
        "flood exception on an ordinary probe": {"exit_code": -9, "killed_reason": "output hard cap exceeded",
                                                 "stdout_truncated": True},
    }

    def test_each_case_rejected_by_both_verifiers_in_every_mode(self):
        for mode in MODES:
            for label, changes in self.CASES.items():
                for probe in (ORDINARY[mode], "sandbox_probe"):
                    with self.subTest(mode=mode, case=label, probe=probe):
                        self.rejected(self.write(mode, _both(probe, **changes)), f"{mode}/{probe}: {label}")

    def test_missing_fields_rejected(self):
        for mode in MODES:
            for keys in (("exit_code",), ("timed_out",), ("killed_reason",), ("clean", "reaped"), ("session_leftovers",),
                         ("drain_expired",)):
                with self.subTest(mode=mode, missing=keys):
                    self.rejected(self.write(mode, _drop(ORDINARY[mode], *keys)), f"{mode}: missing {keys}")

    def test_contradictory_raw_bootstrap_record(self):
        for mode in MODES:
            with self.subTest(mode):
                def m(r, br, _f, mode=mode):
                    br["probes"][ORDINARY[mode]].update(timed_out=True, killed_reason="deadline", exit_code=-9)
                self.rejected(self.write(mode, m), f"{mode}: raw says killed, command record says clean")

    def test_command_record_only_claims_kill(self):
        """The 01B-2B F-1 shape (command record killed, raw untouched) in every mode."""
        for mode in MODES:
            with self.subTest(mode):
                def m(r, br, _f, mode=mode):
                    for c in r["commands"][1:]:
                        if c["probe"] == ORDINARY[mode]:
                            c.update(timed_out=True, killed_reason="deadline", exit_code=-9)
                self.rejected(self.write(mode, m), mode)


class RecordSetNegatives(_Writer):
    def test_duplicate_probe_records_rejected_without_overwrite(self):
        for mode in MODES:
            with self.subTest(mode, kind="identical duplicate"):
                def dup(r, br, _f, mode=mode):
                    r["commands"].append(copy.deepcopy([c for c in r["commands"][1:] if c["probe"] == ORDINARY[mode]][0]))
                self.rejected(self.write(mode, dup), f"{mode}: duplicate")
            with self.subTest(mode, kind="contradictory earlier record, clean later record"):
                def dup2(r, br, _f, mode=mode):
                    i = [k for k, c in enumerate(r["commands"]) if c.get("probe") == ORDINARY[mode]][0]
                    good = copy.deepcopy(r["commands"][i])
                    r["commands"][i].update(timed_out=True, killed_reason="deadline", exit_code=-9)
                    r["commands"].append(good)   # a keyed dict would let this later record hide the earlier one
                self.rejected(self.write(mode, dup2), f"{mode}: contradictory duplicate")

    def test_unknown_probe_record_rejected(self):
        for mode in MODES:
            with self.subTest(mode):
                def m(r, br, files, mode=mode):
                    rec = copy.deepcopy([c for c in r["commands"][1:] if c["probe"] == ORDINARY[mode]][0])
                    rec["probe"] = "rogue_probe"
                    r["commands"].append(rec)
                    br["probes"]["rogue_probe"] = copy.deepcopy(br["probes"][ORDINARY[mode]])
                    files["files/probes/rogue_probe.stdout.txt"] = files[f"files/probes/{ORDINARY[mode]}.stdout.txt"]
                    files["files/probes/rogue_probe.stderr.txt"] = files[f"files/probes/{ORDINARY[mode]}.stderr.txt"]
                self.rejected(self.write(mode, m), f"{mode}: unknown probe", semantic=False)

    def test_missing_probe_record_rejected(self):
        for mode in MODES:
            with self.subTest(mode):
                def m(r, br, _f, mode=mode):
                    r["commands"] = [c for c in r["commands"] if c.get("probe") != ORDINARY[mode]]
                    br["probes"].pop(ORDINARY[mode])
                self.rejected(self.write(mode, m), f"{mode}: missing probe")

    def test_malformed_probe_records_rejected(self):
        for mode in MODES:
            for label, bad in (("not an object", ["x"]), ("no probe name", {"exit_code": 0}),
                               ("numeric probe name", {"probe": 7})):
                with self.subTest(mode=mode, case=label):
                    self.rejected(self.write(mode, lambda r, br, _f, bad=bad: r["commands"].append(copy.deepcopy(bad))),
                                  f"{mode}: {label}")

    def test_extra_or_missing_command_record_keys_rejected(self):
        for mode in MODES:
            with self.subTest(mode, kind="invented field"):
                self.rejected(self.write(mode, _both(ORDINARY[mode], verified_by="me")), f"{mode}: invented field")
            with self.subTest(mode, kind="command record lacks the 0.5.4 fields"):
                def m(r, br, _f, mode=mode):
                    for c in r["commands"][1:]:
                        for k in rp.TERMINAL_FIELDS_ADDED:
                            c.pop(k, None)
                self.rejected(self.write(mode, m), f"{mode}: 0.5.4 receipt without terminal fields")


class ContainmentExceptions(_Writer):
    def test_invalid_deliberate_deadline_rejected(self):
        for label, ch in (("not timed out", {"timed_out": False}), ("no kill reason", {"killed_reason": None}),
                          ("exit 0", {"exit_code": 0}), ("wrong reason", {"killed_reason": "output hard cap exceeded"}),
                          ("unclean", {"clean": False}), ("leftovers", {"session_leftovers": [9]}),
                          ("unreaped", {"reaped": False}), ("boolean exit", {"exit_code": True})):
            with self.subTest(label):
                self.rejected(self.write("self-test", _both_cont("containment_deadline", **ch)), f"deadline: {label}")

    def test_invalid_deliberate_flood_rejected(self):
        for label, ch in (("not truncated", {"stdout_truncated": False}), ("no kill reason", {"killed_reason": None}),
                          ("exit 0", {"exit_code": 0}), ("timed out instead", {"timed_out": True}),
                          ("unclean", {"clean": False}), ("drain expired", {"drain_expired": True}),
                          ("stderr truncated too", {"stderr_truncated": True})):
            with self.subTest(label):
                self.rejected(self.write("self-test", _both_cont("containment_flood", **ch)), f"flood: {label}")

    def test_processes_left_after_deadline_rejected(self):
        self.rejected(self.write("self-test", lambda r, br, _f: br["containment"]["deadline"].update(processes_left=[77])),
                      "processes left")

    def test_containment_summary_must_match_raw_probe(self):
        self.rejected(self.write("self-test", lambda r, br, _f: br["containment"]["flood"].update(exit_code=0)), "summary")

    def test_exceptions_never_apply_outside_self_test(self):
        for mode in ("postgres-smoke", KMODE):
            for name in rp.PROBES[mode]:
                self.assertIs(rp.expected_terminal(mode, name), rp.ORDINARY_TERMINAL, f"{mode}/{name}")
                self.assertIs(iv.TERM_SPECIAL.get((mode, name), iv.TERM_ORDINARY), iv.TERM_ORDINARY)
        self.assertEqual(set(rp.TERMINAL_EXCEPTIONS), {("self-test", "containment_deadline"), ("self-test", "containment_flood")})
        self.assertEqual(set(iv.TERM_SPECIAL), set(rp.TERMINAL_EXCEPTIONS))


class FullyRehashed(_Writer):
    def test_fully_rehashed_contradictory_terminal_state(self):
        """A genuine-looking accepted receipt is rewritten AFTER the fact: raw bootstrap record and command
        record both claim the kill, every hash recomputed (rf.rewrite_file / rewrite_receipt)."""
        for mode in MODES:
            with self.subTest(mode):
                p = self.write(mode)
                self.accepted(p)
                bpath = os.path.join(os.path.dirname(p), "files", "bootstrap_result.json")
                with open(bpath) as fh:
                    br = json.load(fh)
                br["probes"][ORDINARY[mode]].update(timed_out=True, killed_reason="deadline", exit_code=-9)
                rf.rewrite_file(p, "files/bootstrap_result.json", json.dumps(br).encode())
                rf.rewrite_receipt(p, lambda r, mode=mode: [c.update(timed_out=True, killed_reason="deadline", exit_code=-9)
                                                            for c in r["commands"][1:] if c["probe"] == ORDINARY[mode]])
                self.rejected(p, f"{mode}: fully rehashed")


class VersionPolicy(_Writer):
    @staticmethod
    def legacy(version):
        def m(r, br, _f):
            r["harness"]["version"] = version
            for c in r["commands"][1:]:
                for k in rp.TERMINAL_FIELDS_ADDED:
                    c.pop(k)
        return m

    def test_legacy_v5_receipts_keep_their_acceptance_but_are_not_fresh(self):
        for mode in ("self-test", "postgres-smoke"):
            for v in ("0.4.2", "0.5.3"):
                with self.subTest(mode=mode, version=v):
                    self.accepted(self.write(mode, self.legacy(v)), fresh=False)

    def test_legacy_receipts_still_enforce_the_terminal_state_they_recorded(self):
        for mode in ("self-test", "postgres-smoke"):
            with self.subTest(mode):
                def m(r, br, f, mode=mode):
                    self.legacy("0.5.3")(r, br, f)
                    _both(ORDINARY[mode], timed_out=True, killed_reason="deadline", exit_code=-9)(r, br, f)
                self.rejected(self.write(mode, m), f"{mode}: 0.5.3 killed probe")

                def raw_only(r, br, f, mode=mode):   # legacy command fields fine, raw record shows unclean end
                    self.legacy("0.5.3")(r, br, f)
                    br["probes"][ORDINARY[mode]]["clean"] = False
                self.rejected(self.write(mode, raw_only), f"{mode}: 0.5.3 raw unclean")

    def test_new_fields_on_a_legacy_label_are_ambiguous(self):
        for mode in ("self-test", "postgres-smoke"):
            with self.subTest(mode):
                self.rejected(self.write(mode, lambda r, br, _f: r["harness"].update(version="0.5.3")), f"{mode}: 0.5.3 + new fields")

    def test_kernel_mode_only_from_054(self):
        """(ID kept from R1.) R3 policy: kernel-foundation receipts only from 0.5.5 (historical, judged against the R2
        reference, never fresh) and the CURRENT producer 0.5.6; every earlier producer label, 0.5.4 included, is rejected
        (no genuine earlier kernel receipt exists)."""
        for v in ("0.5.0", "0.5.1", "0.5.2", "0.5.3"):
            with self.subTest(v):
                self.rejected(self.write(KMODE, self.legacy(v)), f"kernel-foundation from {v}", semantic=False)
        with self.subTest("0.5.4"):
            self.rejected(self.write(KMODE, lambda r, br, _f: r["harness"].update(version="0.5.4")),
                          "kernel-foundation from 0.5.4", semantic=False)
        self.assertEqual(HARNESS_VERSION, "0.5.6")
        self.assertEqual(rp.KERNEL_MODE_PRODUCER_VERSIONS, ("0.5.5", HARNESS_VERSION))
        self.assertEqual(iv.KF_PRODUCERS, ("0.5.5", HARNESS_VERSION))
        self.assertEqual(rp.FRESH_QUALIFICATION_PRODUCERS, (HARNESS_VERSION,))
        self.assertEqual(iv.FRESH_PRODUCERS, (HARNESS_VERSION,))

    def test_constants_agree_between_independent_and_producer_policy(self):
        self.assertEqual(tuple(iv.PRODUCER_VERSIONS), rp.V5_PRODUCER_VERSIONS)
        self.assertEqual(iv.TERM_RECORD_PRODUCERS, rp.TERMINAL_RECORD_PRODUCERS)
        self.assertEqual(iv.FRESH_PRODUCERS, rp.FRESH_QUALIFICATION_PRODUCERS)
        self.assertEqual(iv.TERM_LEGACY, rp.TERMINAL_FIELDS_LEGACY)
        self.assertEqual(iv.TERM_ADDED, rp.TERMINAL_FIELDS_ADDED)
        self.assertEqual(iv.CMD_KEYS_FULL, set(rp.PROBE_RECORD_KEYS_FULL))
        self.assertEqual(iv.CMD_KEYS_LEGACY, set(rp.PROBE_RECORD_KEYS_LEGACY))
        self.assertEqual(iv.RAW_BOUND, rp.RAW_BOUND_FIELDS)
        self.assertEqual(iv.TERM_ORDINARY, rp.ORDINARY_TERMINAL)
        self.assertEqual({k: v for k, v in iv.TERM_SPECIAL.items()}, rp.TERMINAL_EXCEPTIONS)
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "independent_verifier.py")) as fh:
            src = fh.read()
        self.assertNotIn("import empire_harness", src)
        self.assertNotIn("from empire_harness", src)


class ProducerAcceptance(unittest.TestCase):
    """launcher._required_evidence_complete: the producer itself refuses PASS on a bad terminal state."""

    @staticmethod
    def res(**over):
        d = dict(stdout_truncated=False, stderr_truncated=False, killed_reason=None, clean=True)
        d.update(over)
        return types.SimpleNamespace(**d)

    @staticmethod
    def probes(mode):
        out = {n: copy.deepcopy(rp.expected_terminal(mode, n)) for n in rp.PROBES[mode]}
        if mode == "self-test":   # R2: the producer also requires the exact-ID in-sandbox runner report
            receipt, files = rf.build("self-test", None)
            raw = json.loads(files["files/bootstrap_result.json"])["probes"]["unit_tests"]
            out["unit_tests"].update(stdout=raw["stdout"], result=raw["result"])
        return out

    def test_good_probe_sets_complete(self):
        for mode in MODES:
            self.assertTrue(launcher._required_evidence_complete(self.res(), self.probes(mode), None, mode), mode)

    def test_bad_terminal_states_incomplete(self):
        for mode in MODES:
            for label, ch in OrdinaryProbeNegatives.CASES.items():
                with self.subTest(mode=mode, case=label):
                    pr = self.probes(mode)
                    pr[ORDINARY[mode]].update(copy.deepcopy(ch))
                    self.assertFalse(launcher._required_evidence_complete(self.res(), pr, None, mode))
            with self.subTest(mode=mode, case="missing probe"):
                pr = self.probes(mode)
                pr.pop(ORDINARY[mode])
                self.assertFalse(launcher._required_evidence_complete(self.res(), pr, None, mode))
            with self.subTest(mode=mode, case="unknown probe"):
                pr = self.probes(mode)
                pr["rogue_probe"] = copy.deepcopy(rp.ORDINARY_TERMINAL)
                self.assertFalse(launcher._required_evidence_complete(self.res(), pr, None, mode))
            with self.subTest(mode=mode, case="missing field"):
                pr = self.probes(mode)
                pr[ORDINARY[mode]].pop("reaped")
                self.assertFalse(launcher._required_evidence_complete(self.res(), pr, None, mode))

    def test_fault_runs_unchanged(self):
        self.assertTrue(launcher._required_evidence_complete(self.res(), {}, "ns-collision", "self-test"))
        self.assertFalse(launcher._required_evidence_complete(self.res(clean=False), {}, "ns-collision", "self-test"))

    def test_command_records_carry_raw_terminal_fields(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "launcher.py")) as fh:
            src = fh.read()
        self.assertIn("**{k: pr.get(k) for k in receipt_policy.TERMINAL_FIELDS_ADDED}", src)


if __name__ == "__main__":
    unittest.main()
