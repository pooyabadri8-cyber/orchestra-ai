"""Stage 01B-1-R3 formal contract closure: receipt schema v5 termination/cleanup contract.

Expected outcomes come from the written contract (docs/specs/receipt-v5-contract.json) and from the
scenario/mutation definitions, never from one verifier's answer: each verifier is judged on its own.
Evidence classes: synthetic fixtures and producer-generated histories under virtual time (simulated
evidence); live evidence is in test_live_termination and the fresh v5 receipts."""
from __future__ import annotations

import ast
import copy
import json
import os
import random
import re
import shutil
import tempfile
import unittest

from empire_harness import bounded_io, common, evidence, independent_verifier as iv, receipt_policy as rp
from empire_harness import receipt_semantics as rs
from empire_harness import resources
from empire_harness.tests import contract_mutations as cm
from empire_harness.tests import contract_scenarios as cs
from empire_harness.tests import receipt_fixtures as rf

HERE = os.path.dirname(os.path.abspath(__file__))
CONTRACT_PATH = os.path.normpath(os.path.join(HERE, "..", "..", "..", "docs", "specs", "receipt-v5-contract.json"))
STALE = ("hash mismatch", "SHA256SUMS mismatch", "sidecar", "receipt.json hash does not match", "SHA256SUMS hash mismatch",
         "inventory mismatch", "coverage")
LOG = os.environ.get("EMPIRE_CONTRACT_LOG")  # optional JSONL evidence of every case (expected vs actual)

from empire_harness.tests.contract_v5 import CONTRACT  # noqa: E402  (pure data; see its docstring)

_SCENARIOS = None


def _inside_harness_sandbox() -> bool:
    """True inside the self-test sandbox (seccomp filter active). There the probe timeout is 180 s on one
    CPU, so the exhaustive matrix (about 1.5-2.5 min on the host) runs a deterministic 1-in-10 sample;
    the COMPLETE matrix is executed on the host on Python 3.12 and 3.13 (gate evidence)."""
    try:
        with open("/proc/self/status") as fh:
            return any(line.split() == ["Seccomp:", "2"] for line in fh)
    except OSError:
        return False


MATRIX_STRIDE = 10 if _inside_harness_sandbox() else 1


def scenarios():
    global _SCENARIOS
    if _SCENARIOS is None:
        _SCENARIOS = cs.build_all()
    return _SCENARIOS


def _log(rec):
    if LOG:
        with open(LOG, "a") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")


class Harness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, sc, *, labels_from=None, receipt_mut=None, raw_mut=None):
        # keep only the newest case directory: every case is verified before the next is written, and the
        # sandbox scratch area is byte/inode-quota limited
        prev = os.path.join(self.tmp.name, f"r{self.n}")
        if os.path.isdir(prev):
            shutil.rmtree(prev)
        self.n += 1
        m, f = cs.receipt_mutators(sc, labels_from=labels_from)

        def mutate(r):
            m(r)
            if receipt_mut:
                receipt_mut(r)

        def files_mutate(files):
            f(files)
            if raw_mut:
                raw = json.loads(files["files/resources.json"])
                raw_mut(raw)
                files["files/resources.json"] = json.dumps(raw)
        return rf.write_run(os.path.join(self.tmp.name, f"r{self.n}"), mutate=mutate, files_mutate=files_mutate)

    def outcome(self, p):
        rep = evidence.verify_receipt(p)
        a = iv.assess(p)
        return rep, a

    def assert_rejected(self, p, label, *, category="mutation"):
        rep, a = self.outcome(p)
        _log({"category": category, "case": label, "expected": "reject",
              "producer": {"ok": rep["ok"], "acceptance_eligible": rep["acceptance_eligible"], "errors": rep["errors"]},
              "independent": {"ok": not a["errors"], "acceptance_eligible": a["acceptance_eligible"],
                              "integrity_ok": a["integrity_ok"], "errors": a["errors"]}})
        self.assertFalse(rep["ok"], f"{label}: producer verifier accepted")
        self.assertFalse(rep["acceptance_eligible"], label)
        self.assertTrue(a["errors"], f"{label}: independent verifier accepted")
        self.assertFalse(a["acceptance_eligible"], label)
        # integrity holds (all hashes recomputed): the rejection is semantic
        self.assertTrue(a["integrity_ok"], f"{label}: integrity broken, not a semantic case: {a['errors']}")
        self.assertFalse([e for e in rep["errors"] if any(s in e for s in STALE)], f"{label}: stale hash in producer: {rep['errors']}")
        self.assertTrue(any(e.startswith(("semantic contradiction", "decisive")) for e in rep["errors"]), (label, rep["errors"]))
        self.assertTrue(any(e.startswith(("consistency:", "decisive:")) or "not produced by harness" in e for e in a["errors"]),
                        (label, a["errors"]))

    def assert_valid(self, p, label, *, acceptance, category="positive_control"):
        rep, a = self.outcome(p)
        _log({"category": category, "case": label, "expected": "accept" if acceptance else "valid_failure",
              "producer": {"ok": rep["ok"], "acceptance_eligible": rep["acceptance_eligible"], "errors": rep["errors"]},
              "independent": {"ok": not a["errors"], "acceptance_eligible": a["acceptance_eligible"], "errors": a["errors"]}})
        self.assertTrue(rep["ok"], f"{label}: producer rejected a legitimate history: {rep['errors']}")
        self.assertEqual(a["errors"], [], f"{label}: independent rejected a legitimate history")
        self.assertIs(rep["acceptance_eligible"], acceptance, label)
        self.assertIs(a["acceptance_eligible"], acceptance, label)


# ============================================================================ contract drift (section 7)
class TestContractDrift(unittest.TestCase):
    @unittest.skipUnless(os.path.isfile(CONTRACT_PATH), "docs tree not present (inside the sandbox snapshot only *.py exists)")
    def test_test_contract_equals_the_documented_contract(self):
        with open(CONTRACT_PATH) as fh:
            self.assertEqual(json.load(fh), CONTRACT)

    def test_versions(self):
        self.assertEqual(common.HARNESS_VERSION, CONTRACT["harness_version"])
        self.assertEqual(common.RECEIPT_SCHEMA_VERSION, CONTRACT["schema_version"])
        self.assertEqual(rp.SCHEMA_VERSION, CONTRACT["schema_version"])
        self.assertEqual(list(rp.HISTORICAL_SCHEMAS), CONTRACT["historical_schemas"])
        self.assertEqual(iv.CURRENT_SCHEMA, CONTRACT["schema_version"])
        self.assertEqual(list(iv.HISTORICAL), CONTRACT["historical_schemas"])
        self.assertEqual(list(iv.PRODUCER_VERSIONS), CONTRACT["v5_producer_versions"])
        self.assertEqual(list(rp.V5_PRODUCER_VERSIONS), CONTRACT["v5_producer_versions"])
        self.assertIn(common.HARNESS_VERSION, CONTRACT["v5_producer_versions"])

    def test_constants(self):
        C = CONTRACT
        for prod, ind, want in (
            (rs.TIME_PRECISION_S, iv.SERIAL_TOLERANCE, C["time_tolerance_s"]),
            (bounded_io.TERM_BUDGET_S, iv.TEARDOWN_SECONDS, C["termination_budget_s"]),
            (sorted(rs.CONTROLLER_KEYS), sorted(iv.CGROUP_CONTROLLERS), sorted(C["controllers"])),
            (sorted(resources.CONTROLLERS), sorted(iv.CGROUP_CONTROLLERS), sorted(C["controllers"])),
            (rs.REASON_NORMAL, iv.NORMAL_REASON, C["budget_reasons"]["normal_exit"]),
            (sorted(rs.REASONS_KILLED), sorted(iv.KILL_REASONS), sorted(C["budget_reasons"]["killed"])),
            (sorted(rs.FREEZER_STATES), sorted(iv.FREEZER), sorted(C["freezer_states"])),
            (sorted(rs.TERMINATION_KEYS), sorted(iv.TERMINATION_FIELDS), sorted(C["termination_keys"])),
            (sorted(rs.BUDGET_KEYS), sorted(iv.BUDGET_FIELDS), sorted(C["budget_keys"])),
            (sorted(rs.SWEEP_EXEC_KEYS), sorted(iv.SWEEP_RECORD), sorted(C["sweep_executed_keys"])),
            (sorted(rs.SKIP_KEYS), sorted(iv.SKIPPED_RECORD), sorted(C["sweep_skip_keys"])),
            (sorted(rs.MEMBER_OUTCOME_KEYS), sorted(iv.PER_MEMBER_FIELDS), sorted(C["member_outcome_keys"])),
            (sorted(rs.MEMBER_OUTCOMES), sorted(iv.PER_MEMBER_RESULTS), sorted(C["member_outcomes"])),
            (sorted(resources.SignalOutcome.KINDS), sorted(iv.PER_MEMBER_RESULTS), sorted(C["member_outcomes"])),
            (sorted(rs.SKIP_REASONS_SWEEP), sorted(iv.SWEEP_SKIPS), sorted(C["sweep_skip_reasons"]["resources.sweep"])),
            (sorted(rs.SKIP_REASONS_KILL), sorted(iv.KILL_SKIPS), sorted(C["sweep_skip_reasons"]["destroy.kill"])),
            (sorted(rs.DESTROY_REQUIRED), sorted(iv.DESTROY_MUST), sorted(C["destroy_required_keys"])),
            (sorted(rs.DESTROY_CONDITIONAL), sorted(iv.DESTROY_MAY), sorted(C["destroy_conditional_keys"])),
        ):
            self.assertEqual(prod, want)
            self.assertEqual(ind, want)

    def test_event_vocabulary_and_payload_fields(self):
        events = CONTRACT["events"]
        self.assertEqual(sorted(rs.EVENT_PAYLOADS), sorted(events))
        self.assertEqual(sorted(iv.TIMELINE_EVENTS), sorted(events))
        for name, fields in events.items():
            self.assertEqual(rs.EVENT_PAYLOADS[name], fields, name)
            self.assertEqual(sorted(iv.TIMELINE_EVENTS[name]), sorted(fields), name)

    def test_payload_type_validators_against_the_contract_types(self):
        # independent oracle for the contract's type tags
        samples = {
            "number": ([0, 1, 1.5, 10.0], [True, False, "1", None, float("inf"), float("nan"), [], {}]),
            "nonneg_int": ([0, 3], [True, -1, 1.0, "1", None]),
            "bool": ([True, False], [0, 1, "true", None]),
            "str_or_null": ([None, "", "x"], [0, True, []]),
            "budget_reason": (["teardown after normal exit", "deadline", "output hard cap exceeded"], ["x", None, True, 1]),
            "freezer_state": (["FROZEN", "FREEZING", "THAWED"], ["frozen", None, 1, True]),
        }
        for name, fields in CONTRACT["events"].items():
            for fld, tag in fields.items():
                good, badv = samples[tag]
                for v in good:
                    self.assertTrue(rs._typed(tag, v), (name, fld, v))
                    self.assertTrue(iv.TIMELINE_EVENTS[name][fld](v), (name, fld, v))
                for v in badv:
                    self.assertFalse(rs._typed(tag, v), (name, fld, v))
                    self.assertFalse(iv.TIMELINE_EVENTS[name][fld](v), (name, fld, v))

    def test_independent_verifier_is_standalone(self):
        tree = ast.parse(open(iv.__file__).read())
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods.add((n.module or "").split(".")[0])
        # R2: ``ast`` (stdlib) parses the pinned pure-data trust references literal by literal
        self.assertEqual(mods, {"__future__", "ast", "hashlib", "json", "os", "re", "stat", "sys"})
        src = open(iv.__file__).read()
        self.assertIsNone(re.search(r"^\s*(import|from)\s+empire_harness", src, flags=re.M))

    def test_destroy_records_of_every_history_follow_the_field_contract(self):
        req, cond = set(CONTRACT["destroy_required_keys"]), CONTRACT["destroy_conditional_keys"]
        for name, sc in scenarios().items():
            d = sc.resources["destroy"]
            self.assertTrue(req <= set(d) <= req | set(cond), (name, sorted(set(d) ^ req)))
            self.assertEqual("kill" in d, d["nonempty_before"] is None or d["nonempty_before"] != [], name)
            self.assertEqual("members_after_sweep" in d, isinstance(d["nonempty_before"], list) and d["nonempty_before"] != [], name)
            if d["ok"]:
                self.assertEqual((d["remaining_dirs"], d["removal_stopped_by_deadline"], d["operator_intervention_required"]),
                                 ([], False, False), name)


# ============================================================================ grammar oracle (sections 5, 7)
LETTERS = CONTRACT["event_letters"]
BY_LETTER = {v: k for k, v in LETTERS.items()}


def _oracle(seq_letters, killed):
    pat = CONTRACT["grammar"]["killed" if killed else "normal_exit"].replace(" ", "")
    return re.fullmatch(pat, seq_letters) is not None


def _producer_accepts(names, killed):
    return rs.transition_walk(names) == rs.FINAL_STATE and ("on_kill_start" in names) == killed


def _independent_accepts(names, killed):
    try:
        iv._Grammar(list(names)).history(killed)
        return True
    except ValueError:
        return False


def _grammar_corpus():
    sweeps = ["Ss", "SITs", "SIFTs", "SIFGTs"]
    valid = {"BDd"} | {"BD" + w + "d" for w in sweeps}
    valid |= {"BK" + w + "k" + x + "PD" + r + "d" for w in sweeps for x in ("", "X") for r in ("", "R")}
    alphabet = sorted(BY_LETTER)
    corpus = set(valid)
    for v in valid:
        for i in range(len(v) + 1):
            for ch in alphabet:
                corpus.add(v[:i] + ch + v[i:])
        for i in range(len(v)):
            corpus.add(v[:i] + v[i + 1:])
            corpus.add(v[:i] + v[i] + v[i:])
            if i + 1 < len(v):
                corpus.add(v[:i] + v[i + 1] + v[i] + v[i + 2:])
    rng = random.Random(cm.SEED)
    for _ in range(3000):
        corpus.add("".join(rng.choice(alphabet) for _ in range(rng.randint(0, 14))))
    return sorted(corpus)


class TestStateMachineAgainstOracle(unittest.TestCase):
    def test_both_state_machines_equal_the_contract_grammar(self):
        n = 0
        for seq in _grammar_corpus():
            names = [BY_LETTER[ch] for ch in seq]
            for killed in (False, True):
                want = _oracle(seq, killed)
                self.assertEqual(_producer_accepts(names, killed), want, (seq, killed, "producer"))
                self.assertEqual(_independent_accepts(names, killed), want, (seq, killed, "independent"))
                n += 1
        self.assertGreater(n, 5000)


# ============================================================================ positive controls (8.4)
class TestPositiveControls(Harness):
    def test_every_legitimate_history(self):
        for name, sc in scenarios().items():
            with self.subTest(name):
                self.assert_valid(self.write(sc), name, acceptance=sc.expect == "accept")

    def test_required_histories_are_present(self):
        names = set(scenarios())
        for need in ("A_normal_success", "B_normal_exit_sweep_in_destroy", "C_forced_termination_sweep_ok",
                     "D_sweep_fails_before_freezing", "E_freeze_then_poll_failure", "E2_freezing_until_deadline_thaw_after_expiry",
                     "G_thaw_fails", "H_budget_expired_before_removal", "I_unknown_membership", "J_partial_cleanup",
                     "K_duplicate_sweep_refused", "L1_deadline_during_identity", "L2_blocking_submission",
                     "L3_deadline_between_members"):
            self.assertIn(need, names)
        e2 = scenarios()["E2_freezing_until_deadline_thaw_after_expiry"].resources["termination"]["budget"]["timeline"]
        thaw = [e for e in e2 if e["event"] == "thaw"][0]
        self.assertGreaterEqual(thaw["t"], 10.0, "mandatory thaw happened after the deadline")
        e = scenarios()["E_freeze_then_poll_failure"].resources["sweep"]
        self.assertEqual((e["freeze_initiated"], e["freeze_state"], e["thawed"], e["killed"]), (True, None, True, []))


# ============================================================================ latest findings (8.1)
class TestLatestFindings(Harness):
    def test_five_reproduced_findings_rejected(self):
        a = scenarios()["A_normal_success"]
        owned = a.resources["cgroup_dirs"]["memory"]

        def tl(r):
            return r["termination"]["budget"]["timeline"]
        cases = {
            "1 destroy_end ok=false, preserved=true while destroy.ok=true": lambda r: tl(r)[-1].update(ok=False, preserved=True),
            "2 non-empty remaining_dirs with successful cleanup": lambda r: r["destroy"].update(remaining_dirs=[owned]),
            "3 thaw inserted into a zero-sweep normal-exit history": lambda r: tl(r).insert(
                2, {"t": tl(r)[1]["t"], "event": "thaw", "remaining": tl(r)[1]["remaining"], "ok": True}),
            "4 mandatory rmdir_attempts missing": lambda r: r["destroy"].pop("rmdir_attempts"),
            "5 mandatory removal_stopped_by_deadline missing": lambda r: r["destroy"].pop("removal_stopped_by_deadline"),
        }
        for label, mut in cases.items():
            with self.subTest(label):
                s2 = copy.copy(a)
                s2.resources = copy.deepcopy(a.resources)
                mut(s2.resources)
                self.assert_rejected(self.write(s2, labels_from=a), label, category="latest_finding")


# ============================================================================ mutation matrix (8.2)
# Edits that produce a DIFFERENT, still coherent FAILED history and cannot be refuted from any other
# recorded evidence (knowledge-degrading edits of failed runs). They must stay valid-failure evidence
# and are never acceptance-eligible. Documented in ADR-017 as a residual limitation.
RESIDUAL_ALTERNATE_FAILURES = ("destroy.remaining_dirs_known [negated_bool]", "destroy.members_after_sweep [null]")
MATRIX_BASES = ("A_normal_success", "A2_normal_success_with_subgroup", "B_normal_exit_sweep_in_destroy",
                "C_forced_termination_sweep_ok", "E_freeze_then_poll_failure", "J_partial_cleanup", "J4_vanished_controller",
                "K_duplicate_sweep_refused", "L1_deadline_during_identity", "L3_deadline_between_members")


class TestMutationMatrix(Harness):
    def _run(self, base, muts, category):
        sc = scenarios()[base]
        failures, residual, count = [], [], 0
        for label, mut in muts[::MATRIX_STRIDE]:
            s2 = copy.copy(sc)
            s2.resources = copy.deepcopy(sc.resources)
            try:
                mut(s2.resources)
            except (KeyError, IndexError, TypeError, AttributeError):
                continue  # mutation not applicable to this history
            p = self.write(s2, labels_from=sc)
            count += 1
            full = f"{base}: {label}"
            if label.endswith(RESIDUAL_ALTERNATE_FAILURES) and sc.expect != "accept":  # also seeded-fuzz hits of them
                rep, a = self.outcome(p)
                _log({"category": category + "/residual", "case": full, "expected": "valid_failure_never_accepted",
                      "producer": {"ok": rep["ok"], "acceptance_eligible": rep["acceptance_eligible"]},
                      "independent": {"ok": not a["errors"], "acceptance_eligible": a["acceptance_eligible"]}})
                self.assertFalse(rep["acceptance_eligible"] or a["acceptance_eligible"], full)
                residual.append(full)
                continue
            try:
                self.assert_rejected(p, full, category=category)
            except AssertionError as exc:
                failures.append(f"{full}: {str(exc)[:300]}")
        self.assertEqual(failures, [], f"{len(failures)} of {count} {category} mutations not rejected by both verifiers")
        return count

    def test_field_matrix(self):
        total = sum(self._run(b, cm.field_mutations(scenarios()[b]), "field") for b in MATRIX_BASES)
        self.assertGreater(total, 1500 // MATRIX_STRIDE)

    def test_timeline_matrix(self):
        total = sum(self._run(b, cm.timeline_mutations(scenarios()[b]), "timeline") for b in MATRIX_BASES)
        self.assertGreater(total, 900 // MATRIX_STRIDE)

    def test_boundary_values(self):
        total = sum(self._run(b, cm.boundary_mutations(scenarios()[b]), "boundary") for b in MATRIX_BASES)
        self.assertGreater(total, 60 // MATRIX_STRIDE)

    def test_seeded_fuzz(self):
        total = sum(self._run(b, cm.seeded_fuzz(scenarios()[b]), "seeded_fuzz") for b in MATRIX_BASES)
        self.assertGreater(total, 300 // MATRIX_STRIDE)


# ============================================================================ compositional (8.3)
class TestCompositional(Harness):
    def _case(self, base, label, res_mut=None, receipt_mut=None, raw_mut=None, raw_only=False):
        sc = scenarios()[base]
        s2 = copy.copy(sc)
        s2.resources = copy.deepcopy(sc.resources)
        if res_mut and not raw_only:
            res_mut(s2.resources)
        p = self.write(s2, labels_from=sc, receipt_mut=receipt_mut, raw_mut=raw_mut)
        self.assert_rejected(p, f"{base}: {label}", category="compositional")

    def test_timeline_and_destroy(self):
        def failed_flags(r):  # coordinated "failure" claim over a fully successful record
            r["destroy"].update(ok=False, operator_intervention_required=True)
            r["termination"]["budget"]["timeline"][-1].update(ok=False)
        self._case("A_normal_success", "destroy.ok, operator flag and destroy_end.ok flipped together", failed_flags)

        def preserved_claim(r):
            r["destroy"].update(ok=False, operator_intervention_required=True)
            r["termination"]["budget"]["timeline"][-1].update(ok=False, preserved=True)
        self._case("A_normal_success", "failure + preservation claimed with no remaining directory", preserved_claim)

        def forged_success(r):  # J -> "success" but leave the deadline stop and its expired budget
            d = r["destroy"]
            d.update(ok=True, operator_intervention_required=False, remaining_dirs=[], errors=[])
            d["removed"] = {k: True for k in d["removed"]}
            r["termination"]["budget"]["timeline"][-1].update(ok=True, preserved=False)
        self._case("J_partial_cleanup", "partial cleanup rewritten as success, deadline evidence kept", forged_success)

    def test_sweep_and_membership(self):
        def hide_kill(r):  # killed list emptied coherently with the signals event, attempt time kept
            r["sweep"]["killed"] = []
            for e in r["termination"]["budget"]["timeline"]:
                if e["event"] == "signals":
                    e["killed"] = 0
        self._case("C_forced_termination_sweep_ok", "killed PIDs erased (count adjusted, attempt time kept)", hide_kill)

        def failed_sweep_as_ok(r):
            r["sweep"].update(ok=True, operator_intervention_required=False)
            r["termination"]["budget"]["sweep_ok"] = True
        self._case("K_duplicate_sweep_refused", "failed sweep relabelled ok in record and budget", failed_sweep_as_ok)

        def membership_cleared(r):
            r["destroy"]["nonempty_before"] = []
            r["members_left_before_sweep"] = []
        self._case("K_duplicate_sweep_refused", "membership erased while the refusal evidence remains", membership_cleared)

        def thaw_without_freeze(r):
            r["sweep"].update(freeze_initiated=False, freeze_state=None, frozen=False, members=None, killed=[],
                              last_signal_attempt_t=None)
        self._case("C_forced_termination_sweep_ok", "freeze erased from the record, thaw/signals kept in the timeline",
                   thaw_without_freeze)

    def test_budget_and_cleanup(self):
        def late(r):
            b = r["termination"]["budget"]
            b.update(elapsed=10.5, expired=True)
        self._case("A_normal_success", "shared budget expired coherently, destroy still claims time left", late)

        def deadline_story(r):
            d = r["destroy"]
            d.update(removal_stopped_by_deadline=True, errors=["x"], ok=False, operator_intervention_required=True,
                     budget={"remaining_at_end": 0.0, "expired": True})
            r["termination"]["budget"]["timeline"][-1].update(ok=False, expired=True)
        self._case("A_normal_success", "coherent deadline-stop story on a timeline that ended early", deadline_story)

        def signal_after_deadline(r):
            r["sweep"]["last_signal_attempt_t"] = 10.0
        self._case("C_forced_termination_sweep_ok", "signal initiation recorded exactly at the deadline", signal_after_deadline)

        def rmdir_after_deadline(r):
            r["destroy"]["last_rmdir_attempt_t"] = 10.0
        self._case("J_partial_cleanup", "rmdir initiation recorded exactly at the deadline", rmdir_after_deadline)

    def test_receipt_and_raw(self):
        self._case("A_normal_success", "receipt rmdir_attempts differs from raw",
                   receipt_mut=lambda r: r["resources"]["destroy"].update(rmdir_attempts=6))
        self._case("A_normal_success", "raw holds 5.0 where the receipt holds 5 (type-aware)",
                   raw_mut=lambda raw: raw["destroy"].update(rmdir_attempts=5.0))
        self._case("A_normal_success", "raw sweep_attempts False vs receipt 0 (bool == int)",
                   raw_mut=lambda raw: raw["termination"].update(sweep_attempts=False))
        self._case("C_forced_termination_sweep_ok", "raw run-time sweep differs from resources.sweep",
                   raw_mut=lambda raw: raw["sweeps_during_run"][0].update(killed=[]))
        self._case("C_forced_termination_sweep_ok", "bootstrap copy of the budget is a different budget",
                   receipt_mut=lambda r: r["commands"][0]["termination_budget"]["timeline"][1].update(event="drain_expired"))

    def test_version_and_mandatory_fields(self):
        def v4_shape(r):
            for k in ("remaining_dirs", "remaining_dirs_known", "vanished_dirs", "last_rmdir_attempt_t", "attempted"):
                r["resources"]["destroy"].pop(k)
        self._case("A_normal_success", "v4-shaped destroy record under schema 5", receipt_mut=v4_shape,
                   raw_mut=lambda raw: [raw["destroy"].pop(k) for k in ("remaining_dirs", "remaining_dirs_known", "vanished_dirs",
                                                                       "last_rmdir_attempt_t", "attempted")])


# ============================================================================ versioning (4.1, 4.2)
class TestVersioning(Harness):
    def setUp(self):
        super().setUp()
        self.a = scenarios()["A_normal_success"]

    def test_invalid_schema_version_types_and_future_version(self):
        for v in (True, 5.0, "5", None, 6, 0, -5, [5]):
            with self.subTest(v=v):
                p = self.write(self.a, receipt_mut=lambda r, v=v: r.update(schema_version=v))
                rep, a = self.outcome(p)
                self.assertFalse(rep["ok"] or rep["acceptance_eligible"] or rep["historical"], (v, rep))
                self.assertTrue(a["errors"])
                self.assertFalse(a["acceptance_eligible"] or a["historical"], v)
                self.assertEqual(rp.schema_kind(v), "invalid")
                self.assertEqual(iv.main([p]), 1)

    def test_true_is_not_historical_v1(self):
        self.assertEqual(rp.schema_kind(True), "invalid")
        self.assertEqual(rp.schema_kind(1), "historical")
        self.assertEqual(rp.schema_kind(4), "historical")
        self.assertEqual(rp.schema_kind(5), "current")

    def test_historical_receipts_integrity_only_never_acceptance(self):
        from empire_harness import launcher
        for v in (1, 2, 3, 4):
            with self.subTest(v=v):
                p = self.write(self.a, receipt_mut=lambda r, v=v: r.update(schema_version=v))
                rep, a = self.outcome(p)
                self.assertTrue(rep["historical"] and rep["integrity_ok"])
                self.assertFalse(rep["ok"] or rep["acceptance_eligible"])
                self.assertTrue(a["historical"] and a["integrity_ok"])
                self.assertFalse(a["acceptance_eligible"])
                self.assertEqual(iv.main([p]), 3)
                self.assertEqual(launcher.main(["verify-receipt", p]), common.EXIT_RECEIPT_HISTORICAL)
                _log({"category": "historical", "case": f"v{v} intact", "producer": rep, "independent": a})
                # a historical receipt does not bypass integrity checks
                with open(os.path.join(os.path.dirname(p), "summary.txt"), "a") as fh:
                    fh.write("tampered\n")
                rep2, a2 = self.outcome(p)
                self.assertFalse(rep2["integrity_ok"] or rep2["acceptance_eligible"])
                self.assertFalse(a2["integrity_ok"] or a2["acceptance_eligible"])
                self.assertEqual(iv.main([p]), 1)
                self.assertEqual(launcher.main(["verify-receipt", p]), common.EXIT_RECEIPT)

    def test_version_only_promotion_of_v4_is_rejected(self):
        def v4_receipt(r):
            r["harness"]["version"] = "0.4.0"
            d = r["resources"]["destroy"]
            for k in ("remaining_dirs", "remaining_dirs_known", "vanished_dirs", "last_rmdir_attempt_t", "attempted"):
                d.pop(k)
            r["resources"]["termination"]["budget"]["timeline"][-1].pop("preserved")
            r["resources"]["termination"]["budget"]["timeline"][-1].pop("expired")
            r["resources"]["sweep"] = {"skipped": "no sweep needed: cgroup verifiably empty", "ok": True}
        p = self.write(self.a, receipt_mut=v4_receipt)  # schema_version stays 5: promoted by its version field only
        rep, a = self.outcome(p)
        self.assertFalse(rep["ok"] or rep["acceptance_eligible"])
        self.assertTrue(a["errors"])
        self.assertFalse(a["acceptance_eligible"])
        p2 = self.write(self.a, receipt_mut=lambda r: r["harness"].update(version="0.4.0"))
        rep2, a2 = self.outcome(p2)
        self.assertFalse(rep2["ok"] or rep2["acceptance_eligible"])
        self.assertTrue(any("not produced by harness 0.4.1 or 0.4.2" in e for e in a2["errors"]))

    def test_missing_v5_fields(self):
        for k in CONTRACT["destroy_required_keys"]:
            with self.subTest(k):
                s2 = copy.copy(self.a)
                s2.resources = copy.deepcopy(self.a.resources)
                s2.resources["destroy"].pop(k)
                self.assert_rejected(self.write(s2, labels_from=self.a), f"missing destroy.{k}", category="versioning")


# ============================================================================ INV-16 fail-closed
class TestFailClosed(Harness):
    def _bad_receipt(self, content: bytes):
        p = self.write(scenarios()["A_normal_success"])
        base = os.path.dirname(p)
        os.chmod(p, 0o600)
        with open(p, "wb") as fh:
            fh.write(content)
        rf.rehash_sums(base)
        return p

    def test_malformed_inputs_are_controlled_failures(self):
        nested = b"[" * 5000 + b"]" * 5000
        for label, content in (("not json", b"{"), ("json list", b"[]"), ("json null", b"null"), ("invalid utf-8", b"\xff\xfe"),
                               ("duplicate keys", b'{"schema_version": 5, "schema_version": 5}'), ("deep nesting", nested),
                               ("huge number", b'{"schema_version": 1e999}'), ("empty", b"")):
            with self.subTest(label):
                p = self._bad_receipt(content)
                rep = evidence.verify_receipt(p)  # must not raise
                self.assertFalse(rep["ok"] or rep["acceptance_eligible"], label)
                self.assertEqual(iv.main([p]), 1, label)

    def test_wrong_types_everywhere_never_crash(self):
        a = scenarios()["A_normal_success"]
        rng = random.Random(cm.SEED)
        junk = [None, True, 0, -1, 1.5, "x", [], {}, [None], {"x": None}]
        for i in range(120):
            s2 = copy.copy(a)
            s2.resources = copy.deepcopy(a.resources)
            nodes = [p for p, _ in cm._leaves(s2.resources) if p]
            path = nodes[rng.randrange(len(nodes))]
            cm._set(s2.resources, path, copy.deepcopy(junk[rng.randrange(len(junk))]))
            p = self.write(s2, labels_from=a)
            rep = evidence.verify_receipt(p)
            iv.main([p])  # controlled result, never an exception
            self.assertIsInstance(rep["errors"], list)


# ============================================================================ runtime contract
class TestRuntimeContract(unittest.TestCase):
    def test_t_floor_never_reaches_the_deadline_before_expiry(self):
        from empire_harness.tests.test_termination import FakeClock
        clock = FakeClock()
        b = bounded_io.TerminationBudget(10.0, clock=clock, sleep=clock.sleep)
        clock.t = b.started_at + 9.99999
        self.assertFalse(b.expired())
        self.assertLess(b.t_floor(), 10.0)
        clock.t = b.started_at + 10.0
        self.assertTrue(b.expired())

    def test_record_uses_one_clock_read(self):
        ticks = iter([0.0, 0.0, 9.9996, 10.0004])  # init, budget_created, record; a 2nd record read would see 10.0004
        b = bounded_io.TerminationBudget(10.0, clock=lambda: next(ticks), sleep=lambda d: None)
        rec = b.record()
        self.assertEqual((rec["elapsed"], rec["expired"]), (10.0, False))

    def test_every_event_written_by_the_runtime_is_in_the_contract(self):
        names = set()
        for sc in scenarios().values():
            names |= {e["event"] for e in sc.resources["termination"]["budget"]["timeline"]}
            for e in sc.resources["termination"]["budget"]["timeline"]:
                self.assertEqual(set(e) - {"t", "event", "remaining"}, set(CONTRACT["events"][e["event"]]), e)
        self.assertEqual(names, set(CONTRACT["events"]), "every contract event is produced by some generated history")

    def test_blocked_path_reports_unavailable_cleanup_not_success(self):
        src = open(os.path.join(HERE, "..", "launcher.py")).read()
        self.assertIn('{"attempted": False, "reason": "no_cgroup_created", "ok": None,', src)
        self.assertNotIn('{"ok": True, "note": "nothing created"}', src)


if __name__ == "__main__":
    unittest.main()
