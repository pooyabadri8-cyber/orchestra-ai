"""Stage 01B-2B-R2 (harness 0.5.5): exact evidence binding — table-driven mutation matrix (A1, A2, A3).

Every case states its EXPECTED outcome independently (accept / reject); both verifiers must produce exactly that
outcome. Semantic cases rewrite all linked evidence (raw stdout, bootstrap relay, command-record digests, manifest
and sidecars are recomputed by the writer), so a rejection cannot come from integrity alone. Synthetic Kernel
receipts are fixtures, never evidence of a Kernel execution.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
import unittest

from empire_harness import evidence, independent_verifier as iv, kernel_bootstrap as kb, kernel_evidence as ke
from empire_harness import kernel_foundation as kf, launcher, receipt_policy as rp
from empire_harness.common import HARNESS_VERSION
from empire_harness.tests import receipt_fixtures as rf
from empire_harness.tests import test_kernel_foundation_contract as kfc
from empire_harness.tests.inventory_contract import INVENTORY

KMODE = rp.KERNEL_MODE
SANDBOX_IDS = sorted(i for i, c in INVENTORY.items() if c in ("sandbox", "both"))
HOST_ONLY = sorted(i for i, c in INVENTORY.items() if c == "host")
NONMANDATORY = "empire_harness.tests.test_bounded_io.TestBoundedIO.test_deadline_kills_whole_session"
MANDATORY = rp.SANDBOX_MANDATORY_TESTS[1]
LIVE_ID = kb.kernel_trust_reference()["KERNEL_LIVE_IDENTITY_TEST"]


def _ids_sha(ids):
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, receipt, files) -> str:
        self.n += 1
        d = os.path.join(self.tmp.name, f"m{self.n}")
        os.makedirs(d, mode=0o700)
        w = evidence.EvidenceWriter(d)
        for rel, content in files.items():
            w.add(rel, content)
        return str(w.finalize(receipt, "synthetic R2 matrix summary\n", validate=False))

    def outcome(self, p) -> tuple:
        rep, a = evidence.verify_receipt(p), iv.assess(p)
        return rep["acceptance_eligible"], a["acceptance_eligible"], rep["errors"], a["errors"]

    def expect(self, p, accept: bool, label: str):
        pa, ia, pe, ie = self.outcome(p)
        self.assertIs(pa, accept, f"{label}: producer verifier {'rejected' if accept else 'accepted'}: {pe[:3]}")
        self.assertIs(ia, accept, f"{label}: independent verifier {'rejected' if accept else 'accepted'}: {ie[:3]}")
        if not accept:
            self.assertTrue(pe and ie, label)


# ======================================================================================= A1: exact harness IDs
class ExactHarnessIds(_Base):
    """0.5.5 self-test receipts: the in-sandbox runner report must carry EXACTLY the trusted sandbox+both IDs."""

    def selftest(self, rep_mut=None, raw_line=None):
        receipt, files = rf.build("self-test", None)
        br = json.loads(files["files/bootstrap_result.json"])
        u = br["probes"]["unit_tests"]
        rep = copy.deepcopy(u["result"])
        if rep_mut:
            rep_mut(rep)
        line = raw_line if raw_line is not None else json.dumps(rep, sort_keys=True)
        u["stdout"] = "test output\n" + line + "\n"
        try:
            u["result"] = json.loads(line)
        except ValueError:
            u["result"] = None
        files["files/probes/unit_tests.stdout.txt"] = u["stdout"]
        files["files/bootstrap_result.json"] = json.dumps(br)
        for c in receipt["commands"][1:]:
            if c["probe"] == "unit_tests":
                c["stdout_sha256"] = evidence.sha256_bytes(u["stdout"].encode())
        return self._write(receipt, files)

    @staticmethod
    def swap(old, new):
        def m(rep):
            rep["outcomes"][new] = rep["outcomes"].pop(old)
            ids = sorted(rep["outcomes"])
            rep["selected_ids_sha256"] = _ids_sha(ids)   # fabricated digest made consistent with the substitution
        return m

    def test_matrix(self):
        def dup_key_line(rep):
            line = json.dumps(rep, sort_keys=True)
            return line.replace('"outcomes": {', '"outcomes": {"' + SANDBOX_IDS[0] + '": "pass", ', 1)
        base_rep = json.loads(json.loads(rf.build("self-test", None)[1]["files/bootstrap_result.json"])["probes"]["unit_tests"]["stdout"].strip().splitlines()[-1])
        cases = [
            ("positive control", None, None, True),
            ("A1 repro: nonmandatory ID substituted, count kept", self.swap(NONMANDATORY, "fabricated.nonexistent.test"), None, False),
            ("mandatory ID substituted", self.swap(MANDATORY, "fabricated.nonexistent.mandatory"), None, False),
            ("same-count context swap (host-only ID in)", self.swap(NONMANDATORY, HOST_ONLY[0]), None, False),
            ("omission", lambda r: (r["outcomes"].pop(NONMANDATORY), r.update(executed=r["executed"] - 1, selected=r["selected"] - 1,
                                                                          tests_run=r["tests_run"] - 1),
                                    r["counts"].update(**{"pass": r["counts"]["pass"] - 1})), None, False),
            ("addition", lambda r: (r["outcomes"].__setitem__(HOST_ONLY[0], "pass"),
                                    r.update(executed=r["executed"] + 1, selected=r["selected"] + 1, tests_run=r["tests_run"] + 1),
                                    r["counts"].update(**{"pass": r["counts"]["pass"] + 1})), None, False),
            ("fabricated selected-ID digest", lambda r: r.update(selected_ids_sha256="0" * 64), None, False),
            ("fabricated inventory digest", lambda r: r.update(inventory_sha256="f" * 64), None, False),
            ("duplicate key in nested outcomes", None, dup_key_line(base_rep), False),
            ("malformed final JSON", None, '{"runner": "fixed-inventory/1", ', False),
            ("boolean count", lambda r: r.update(selected=True), None, False),
            ("string outcome type", lambda r: r["outcomes"].__setitem__(NONMANDATORY, 1), None, False),
            ("skip value", lambda r: r["outcomes"].__setitem__(MANDATORY, "skip"), None, False),
            ("unexpected report key", lambda r: r.update(note="x"), None, False),
            ("missing report key", lambda r: r.pop("selected_ids_sha256"), None, False),
            ("wrong discovered count", lambda r: r.update(discovered=r["discovered"] - 1), None, False),
        ]
        for label, mut, line, accept in cases:
            with self.subTest(label):
                self.expect(self.selftest(mut, line), accept, label)

    def test_producer_predicate_rejects_substitution(self):
        """launcher._required_evidence_complete and the child's decision function use the same exact-ID predicate."""
        receipt, files = rf.build("self-test", None)
        u = json.loads(files["files/bootstrap_result.json"])["probes"]["unit_tests"]
        self.assertEqual(rp.unit_test_findings(u, HARNESS_VERSION), [])
        self.assertEqual(rp.runner_report_findings(u["result"], "sandbox", rp.trusted_inventory()), [])
        bad = copy.deepcopy(u)
        bad["result"]["outcomes"]["fabricated.nonexistent.test"] = bad["result"]["outcomes"].pop(NONMANDATORY)
        bad["stdout"] = "x\n" + json.dumps(bad["result"]) + "\n"
        self.assertTrue(rp.unit_test_findings(bad, HARNESS_VERSION))
        self.assertTrue(rp.runner_report_findings(bad["result"], "sandbox", rp.trusted_inventory()))
        probes = {n: copy.deepcopy(rp.expected_terminal("self-test", n)) for n in rp.PROBES["self-test"]}
        probes["unit_tests"].update(stdout=bad["stdout"], result=bad["result"])
        res = type("R", (), dict(stdout_truncated=False, stderr_truncated=False, killed_reason=None, clean=True))()
        self.assertFalse(launcher._required_evidence_complete(res, probes, None, "self-test"))
        probes["unit_tests"].update(stdout=u["stdout"], result=u["result"])
        self.assertTrue(launcher._required_evidence_complete(res, probes, None, "self-test"))

    def test_host_report_accounting(self):
        inv = rp.trusted_inventory()
        ids = sorted(i for i, c in inv.items() if c in ("host", "both"))
        rep = {"runner": rp.FIXED_TEST_RUNNER, "context": "host", "inventory_sha256": rp.inventory_digest(inv), "ok": True,
               "discovered": len(inv), "import_failures": [], "duplicates": [], "missing_from_discovery": [], "not_in_inventory": [],
               "invalid_context": [], "selected": len(ids), "executed": len(ids), "tests_run": len(ids),
               "executed_equals_selected": True, "selected_ids_sha256": _ids_sha(ids),
               "counts": {"pass": len(ids), "fail": 0, "error": 0, "skip": 0, "expected_failure": 0, "unexpected_success": 0},
               "outcomes": {i: "pass" for i in ids}}
        self.assertEqual(rp.runner_report_findings(rep, "host", inv), [])
        self.assertEqual(iv.exact_report_dev(rep, "host", inv), [])
        sb = copy.deepcopy(rep)
        sb["context"] = "sandbox"
        self.assertTrue(rp.runner_report_findings(sb, "sandbox", inv), "a host report is never sandbox evidence")
        self.assertTrue(iv.exact_report_dev(sb, "sandbox", inv))

    def test_missing_or_altered_trust_artifact(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(kb.TrustError):
                rp.trusted_inventory(base_dir=d)                                  # absent
            os.makedirs(os.path.join(d, "tests"))
            src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "inventory_contract.py")
            with open(src, "rb") as fh:
                data = fh.read()
            with open(os.path.join(d, "tests", "inventory_contract.py"), "wb") as fh:
                fh.write(data.replace(b"'both'", b"'host'", 1))                   # altered
            with self.assertRaises(kb.TrustError):
                rp.trusted_inventory(base_dir=d)
            with self.assertRaises(kb.TrustError):
                kb.kernel_trust_reference(ref_dir=d)                              # absent kernel reference
            with self.assertRaises(kb.TrustError):
                kb.parse_pinned_data(b'"""d"""\nX = 1\nX = 2\n', hashlib.sha256(b'"""d"""\nX = 1\nX = 2\n').hexdigest(), ("X",))
            with self.assertRaises(kb.TrustError):
                kb.parse_pinned_data(b"import os\n", hashlib.sha256(b"import os\n").hexdigest(), ())
        saved = (iv.IV_INVENTORY_FILE_SHA256, dict(iv._IV_CACHE))
        try:
            iv.IV_INVENTORY_FILE_SHA256 = "0" * 64          # the reference no longer matches the verifier's pin
            iv._IV_CACHE.clear()
            self.assertIsNone(iv._iv_inventory()[0], "independent verifier accepted an altered inventory reference")
            pa, ia, _pe, ie = self.outcome(self.selftest())
            self.assertTrue(pa, "producer verifier (own, intact pin) should accept the positive control")
            self.assertFalse(ia, "independent verifier must reject without its trusted inventory")
            self.assertTrue(any("trusted inventory" in e for e in ie), ie)
        finally:
            iv.IV_INVENTORY_FILE_SHA256 = saved[0]
            iv._IV_CACHE.clear()
            iv._IV_CACHE.update(saved[1])

    def test_r1_receipts_keep_r1_rule(self):
        """0.5.4 receipts are still judged by the historical R1 rule (count + R1 digest) and are never fresh."""
        self.assertEqual(rp.R1_SANDBOX_SELECTED_TESTS, 391)
        self.assertNotIn("0.5.4", rp.FRESH_QUALIFICATION_PRODUCERS)
        self.assertNotIn("0.5.4", iv.FRESH_PRODUCERS)
        self.assertNotIn("0.5.4", rp.EXACT_INVENTORY_PRODUCERS)


# ======================================================================================= A2/A3: Kernel evidence
def _relay_all(ctx):
    """After editing ctx['probe'], refresh the child relay so the edit is a coordinated (semantic) mutation."""
    ctx["raw"]["kernel_probe"] = None


class KernelEvidenceMatrix(_Base):
    def kernel(self, ctx_mut=None, files_mut=None, receipt_mut=None, relay=True):
        def m(ctx):
            if ctx_mut:
                ctx_mut(ctx)
            if relay:
                _relay_all(ctx)
        receipt, files = kfc.build(m)
        if files_mut:
            files_mut(files)
        if receipt_mut:
            receipt_mut(receipt)
        return self._write(receipt, files)

    @staticmethod
    def substitute_manifest(ctx):
        """Replace the test manifest with a self-consistent one (one node renamed) and rewrite the snapshot manifest
        entry, tree digest, probe-reported digests, collected IDs, outcomes, phases and section, so EVERY
        receipt-internal hash and count agrees; only the pinned reference can expose the substitution."""
        new = "tests/kernel/test_f01_config.py::test_substituted"
        old = ctx["tests"]["tests"][0]["nodeid"]
        ctx["tests"]["tests"][0]["nodeid"] = new
        raw = json.dumps(ctx["tests"]).encode()
        ctx["snapshot"]["files"]["tests/kernel/MANIFEST.json"].update(sha256=hashlib.sha256(raw).hexdigest(), size=len(raw))
        ctx["snapshot"]["tree_sha256"] = kb.tree_digest(ctx["snapshot"]["files"])
        pr = ctx["probe"]
        pr["snapshot_tree_sha256"] = ctx["snapshot"]["tree_sha256"]
        pr["test_manifest_sha256"] = hashlib.sha256(raw).hexdigest()
        pr["collected"] = [new if i == old else i for i in pr["collected"]]
        pr["outcomes"] = {i: "passed" for i in pr["collected"]}
        pr["phases"] = {i: {"setup": "passed", "call": "passed", "teardown": "passed"} for i in pr["collected"]}
        ctx["section"]["test_manifest"] = {"count": 68, "sha256": hashlib.sha256(raw).hexdigest(),
                                           "source": "snapshot:tests/kernel/MANIFEST.json"}

    def test_matrix(self):
        ids = kfc.NODEIDS
        q = lambda key, fn: (lambda ctx: fn(ctx["probe"]["controls"][key]))   # noqa: E731

        def substituted_ids(ctx):
            new = "tests/kernel/test_f01_config.py::test_substituted"
            ctx["probe"]["collected"] = [new] + ids[1:]
            ctx["probe"]["outcomes"] = {i: "passed" for i in ctx["probe"]["collected"]}
            ctx["probe"]["phases"] = {i: {"setup": "passed", "call": "passed", "teardown": "passed"} for i in ctx["probe"]["collected"]}

        def drop_phase(ctx):
            del ctx["probe"]["phases"][LIVE_ID]["teardown"]

        def snapshot_file_substituted(ctx):
            f = ctx["snapshot"]["files"]["orchestra/kernel/infrastructure/db.py"]
            f["sha256"] = "1" * 64
            ctx["snapshot"]["tree_sha256"] = kb.tree_digest(ctx["snapshot"]["files"])
            ctx["probe"]["snapshot_tree_sha256"] = ctx["snapshot"]["tree_sha256"]

        def native_path(m):
            m["modules"][0]["path"] = "/usr/lib/python3/dist-packages/greenlet/_greenlet.so"

        def native_hash(m):
            m["modules"][2]["sha256"] = "2" * 64

        def native_pure_python(m):
            m["modules"][1]["extension_loader"] = False
            m["modules"][1]["loader"] = "SourceFileLoader"

        cases = [
            ("positive control", None, None, None, True, True),
            ("test-manifest substitution with snapshot and receipt hashes rewritten", self.substitute_manifest, None, None, True, False),
            ("collected/outcome/phase IDs substituted (count kept)", substituted_ids, None, None, True, False),
            ("missing teardown phase", drop_phase, None, None, True, False),
            ("setup phase failed", lambda c: c["probe"]["phases"][ids[3]].update(setup="failed"), None, None, True, False),
            ("xfail in call", lambda c: c["probe"]["phases"][ids[5]].update(call="xfailed"), None, None, True, False),
            ("duplicate phase report", lambda c: c["probe"]["summary"].update(duplicate_phase_reports=[[ids[0], "call"]]), None, None, True, False),
            ("unexpected node", lambda c: c["probe"]["summary"].update(unexpected_nodes=["tests/kernel/test_f09_x.py::test_y"]), None, None, True, False),
            ("collection rejected", lambda c: c["probe"]["summary"].update(collection_rejected=True), None, None, True, False),
            ("summary contradicts outcomes", lambda c: c["probe"]["summary"].update(outcomes={"passed": 67, "failed": 1}), None, None, True, False),
            ("boolean pytest exit", lambda c: c["probe"].update(pytest_exit=False), None, None, True, False),
            ("boolean deselected count", lambda c: c["probe"]["summary"].update(deselected=False), None, None, True, False),
            ("malformed node ID", lambda c: c["probe"]["collected"].__setitem__(0, "tests/kernel/../x.py::test_a"), None, None, True, False),
            ("pytest argv differs (selector)", lambda c: c["probe"]["pytest_argv"].append("-k"), None, None, True, False),
            ("assertion rewriting not plain", lambda c: c["probe"]["pytest_settings"].update(assertmode="rewrite"), None, None, True, False),
            ("snapshot file content substituted", snapshot_file_substituted, None, None, True, False),
            ("trust reference identity substituted", lambda c: c["probe"]["trust_references"].update(kernel_reference_sha256="3" * 64), None, None, True, False),
            ("import gate not effective before open", lambda c: c["probe"]["import_gate_before_open"].update(refused=False), None, None, True, False),
            ("Q09 native path substituted", q("q09_native_extensions", native_path), None, None, True, False),
            ("Q09 native hash substituted", q("q09_native_extensions", native_hash), None, None, True, False),
            ("Q09 pure-Python fallback counted as native", q("q09_native_extensions", native_pure_python), None, None, True, False),
            ("Q09 functional result wrong", q("q09_native_extensions", lambda m: m["modules"][0]["functional"].update(switch_results=[2, 11])), None, None, True, False),
            ("Q10 libpq path substituted", q("q10_system_libpq", lambda m: m["mapped"][0].update(path="/tmp/libpq.so.5")), None, None, True, False),
            ("Q10 libpq inode substituted", q("q10_system_libpq", lambda m: m["mapped_file"].update(inode=1)), None, None, True, False),
            ("Q10 libpq hash substituted", q("q10_system_libpq", lambda m: m["mapped_file"].update(sha256="4" * 64)), None, None, True, False),
            ("Q10 libpq version as string", q("q10_system_libpq", lambda m: m.update(libpq_version="160015")), None, None, True, False),
            ("Q10 binary implementation", q("q10_system_libpq", lambda m: m.update(pq_impl="binary")), None, None, True, False),
            ("Q10 deleted mapping", q("q10_system_libpq", lambda m: m["mapped"][0].update(deleted=True)), None, None, True, False),
            ("Q11 metadata version substituted", q("q11_resources_metadata", lambda m: m["distributions"][0].update(version="0.0.1")), None, None, True, False),
            ("Q11 ambient distribution", q("q11_resources_metadata", lambda m: m["distributions"][1].update(metadata_path="/usr/lib/python3/dist-packages/x.dist-info")), None, None, True, False),
            ("Q11 missing Alembic resource", q("q11_resources_metadata", lambda m: m["alembic_resources"].pop("alembic/templates/generic/script.py.mako")), None, None, True, False),
            ("Q08 identity contradicts", q("q08_live_identity", lambda m: m["after"].update(current_user="kernel_migrator")), None, None, True, False),
            ("Q13 missing rollback evidence", q("q13_migration_rollback", lambda m: m.pop("after_failure")), None, None, True, False),
            ("Q13 partial DDL after failure", q("q13_migration_rollback", lambda m: m["after_failure"].update(state="head")), None, None, True, False),
            ("Q13 untyped failure", q("q13_migration_rollback", lambda m: m["failure"].update(raised="RuntimeError")), None, None, True, False),
            ("relay omits a field (child relay)", lambda c: c["raw"].__setitem__("kernel_probe", {k: c["probe"].get(k) for k in kf.PROBE_RELAY_KEYS if k != "controls"}), None, None, False, False),
            ("duplicate JSON key in probe final line", None, lambda f: f.__setitem__("files/probes/kernel_foundation.stdout.txt",
                                                                                      f["files/probes/kernel_foundation.stdout.txt"].replace('{"checks"', '{"pytest_exit": 0, "checks"', 1)), None, True, False),
            ("stale producer version", None, None, lambda r: r["harness"].update(version="0.5.4"), True, False),
            ("section trust reference missing", None, None, lambda r: r["kernel_foundation"].pop("trust_references"), True, False),
        ]
        for label, ctx_mut, files_mut, receipt_mut, relay, accept in cases:
            with self.subTest(label):
                p = self.kernel(ctx_mut, files_mut, receipt_mut, relay=relay)
                self.expect(p, accept, label)

    def test_probe_raw_evidence_missing(self):
        p = self.kernel(files_mut=lambda f: f.__setitem__("files/probes/kernel_foundation.stdout.txt", "no json\n"))
        self.expect(p, False, "missing raw probe evidence")

    def test_findings_predicate_directly(self):
        """kernel_evidence.findings on the positive fixture: no findings, every R2 fact True; one contradiction flips."""
        receipt, files = kfc.build(None)
        br = json.loads(files["files/bootstrap_result.json"])
        kp = br["kernel_foundation"]["kernel_probe"]
        po = json.loads(files["files/probes/kernel_foundation.stdout.txt"].strip().splitlines()[-1])
        lock = kf.read_kernel_lock()[0]
        found, facts = ke.findings(receipt["kernel_foundation"], kp, po, True, files["files/kernel_test_manifest.json"].encode(),
                                   json.loads(files["files/kernel_snapshot_manifest.json"]), lock, receipt["checks"],
                                   version=HARNESS_VERSION)
        self.assertEqual(found, [])
        self.assertTrue(facts and all(facts.values()), facts)
        po2 = copy.deepcopy(po)
        po2["controls"]["q13_migration_rollback"]["final"]["revision"] = None
        found2, facts2 = ke.findings(receipt["kernel_foundation"], po2, po2, True, files["files/kernel_test_manifest.json"].encode(),
                                     json.loads(files["files/kernel_snapshot_manifest.json"]), lock, receipt["checks"],
                                   version=HARNESS_VERSION)
        self.assertFalse(facts2["kf_q13_migration_rollback"])
        self.assertTrue(found2)

    def test_launcher_preflight_pins_kernel_inputs(self):
        """check_inputs / snapshot verification reject a repository whose allowlisted bytes differ from the reference."""
        repo = kfc._REPO
        kf.check_inputs(repo)                                   # the frozen repository matches the reference
        with tempfile.TemporaryDirectory() as d:
            for rel in kf.SNAPSHOT_ALLOWLIST:
                os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
                shutil.copy2(os.path.join(repo, rel), os.path.join(d, rel))
            kf.check_inputs(d)
            with open(os.path.join(d, "tests/kernel/MANIFEST.json"), "ab") as fh:
                fh.write(b"\n")
            with self.assertRaises(kf.KernelBlocked):
                kf.check_inputs(d)

    def test_controls_module_is_stdlib_only_at_import(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "probes", "kernel_qualification_controls.py")) as fh:
            src = fh.read()
        top = [l for l in src.splitlines() if l.startswith(("import ", "from "))]
        self.assertEqual(sorted(top), ["import hashlib", "import json", "import os", "import re", "import sys", "import traceback"])
        self.assertNotIn("subprocess", src)
        self.assertNotIn("CASCADE", src.upper().replace("NO CASCADE", ""))


if __name__ == "__main__":
    unittest.main()
