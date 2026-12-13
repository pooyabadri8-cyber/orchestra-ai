"""Fixed test inventory and in-sandbox test evidence (Stage 01B-2B-R1, F04)."""
from __future__ import annotations

import copy
import io
import json
import os
import unittest

from empire_harness import evidence, independent_verifier as iv, receipt_policy as rp
from empire_harness.tests import fixed_runner, inventory_contract
from empire_harness.tests.test_probe_terminal_contract import _Writer

INV = inventory_contract.INVENTORY
UT = "files/probes/unit_tests.stdout.txt"


class InventoryContract(unittest.TestCase):
    def test_inventory_equals_discovery(self):
        here = os.path.dirname(os.path.abspath(__file__))
        top = os.path.dirname(os.path.dirname(here))
        ids = {t.id() for t in fixed_runner._flatten(unittest.TestLoader().discover(here, top_level_dir=top))}
        self.assertFalse([i for i in ids if i.startswith("unittest.loader.")], "import failure during discovery")
        self.assertEqual(ids, set(INV), "the fixed inventory differs from the discovered tests")

    def test_contexts_and_reasons(self):
        self.assertTrue(set(INV.values()) <= {"host", "sandbox", "both"})
        self.assertEqual(set(inventory_contract.REASONS), {i for i, c in INV.items() if c != "both"})
        self.assertTrue(all(isinstance(r, str) and len(r) > 20 for r in inventory_contract.REASONS.values()))
        self.assertEqual({i for i, c in INV.items() if c == "sandbox"}, set(rp.SANDBOX_MANDATORY_TESTS))

    def test_verifier_constants_bind_this_inventory(self):
        """R2: both verifiers pin the inventory FILE bytes (independently) and derive every count from it; the R1
        count/digest constants remain only for the historical 0.5.4 rule."""
        import hashlib
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "inventory_contract.py"), "rb") as fh:
            file_sha = hashlib.sha256(fh.read()).hexdigest()
        self.assertEqual(rp.HARNESS_INVENTORY_FILE_SHA256, file_sha)
        self.assertEqual(iv.IV_INVENTORY_FILE_SHA256, file_sha)
        self.assertEqual(rp.trusted_inventory(), INV)
        self.assertEqual(iv._iv_inventory()[0], INV)
        self.assertEqual(rp.inventory_digest(INV), fixed_runner.inventory_sha256(INV))
        self.assertEqual((rp.R1_TEST_INVENTORY_SHA256, rp.R1_SANDBOX_SELECTED_TESTS), (iv.UT_INVENTORY_SHA256, iv.UT_SELECTED))
        self.assertEqual(iv.UT_MANDATORY, rp.SANDBOX_MANDATORY_TESTS)
        self.assertEqual(iv.UT_RUNNER, fixed_runner.RUNNER)
        self.assertEqual(rp.FIXED_TEST_RUNNER, fixed_runner.RUNNER)

    def test_no_selector_interface(self):
        for argv in ([], ["--context", "sandbox"], ["--context", "all", "--top", "/x"], ["-k", "x"],
                     ["--context", "host", "--top", "/x", "-k", "test_a"], ["--context", "sandbox", "--pattern", "x"]):
            with self.subTest(argv=argv):
                self.assertEqual(fixed_runner.main(argv), 2)

    def test_evaluate_fails_on_skip_failure_and_extra_or_missing(self):
        class T(unittest.TestCase):
            def test_pass(self):
                pass

            def test_skip(self):
                self.skipTest("nope")

            def test_fail(self):
                self.fail("x")

            def test_sub(self):
                with self.subTest(i=1):
                    self.fail("sub")

        def run(*names):
            r = unittest.TextTestRunner(stream=io.StringIO(), resultclass=fixed_runner._Recorder).run(
                unittest.TestSuite(T(n) for n in names))
            return fixed_runner.evaluate([T(n).id() for n in names], r)
        self.assertTrue(run("test_pass")["ok"])
        for names in (("test_pass", "test_skip"), ("test_pass", "test_fail"), ("test_sub",)):
            with self.subTest(names=names):
                self.assertFalse(run(*names)["ok"])
        r = unittest.TextTestRunner(stream=io.StringIO(), resultclass=fixed_runner._Recorder).run(unittest.TestSuite([T("test_pass")]))
        self.assertFalse(fixed_runner.evaluate([T("test_pass").id(), "x.y.z"], r)["ok"], "a selected test that never ran")
        self.assertFalse(fixed_runner.evaluate([], r)["ok"], "an executed test that was not selected")


class InSandboxEvidence(_Writer):
    """0.5.4 self-test receipts: the unit_tests runner report decides unit_tests_pass_in_sandbox."""

    def mut_report(self, fn):
        def m(r, br, files):
            rec = br["probes"]["unit_tests"]
            rep = copy.deepcopy(rec["result"])
            fn(rep)
            rec["result"] = rep
            rec["stdout"] = "test output\n" + json.dumps(rep, sort_keys=True) + "\n"
            files[UT] = rec["stdout"]
            for c in r["commands"][1:]:
                if c["probe"] == "unit_tests":
                    c["stdout_sha256"] = evidence.sha256_bytes(rec["stdout"].encode())
        return m

    def test_positive(self):
        self.accepted(self.write("self-test"))

    def test_negatives(self):
        mand = rp.SANDBOX_MANDATORY_TESTS[0]
        cases = {
            "mandatory test skipped": lambda rep: (rep["outcomes"].__setitem__(mand, "skip"),
                                                   rep["counts"].__setitem__("pass", rep["counts"]["pass"] - 1),
                                                   rep["counts"].__setitem__("skip", 1)),
            "mandatory test missing": lambda rep: (rep["outcomes"].pop(mand),),
            "a test failed": lambda rep: (rep["outcomes"].__setitem__(next(iter(rep["outcomes"])), "fail"),),
            "other inventory": lambda rep: rep.update(inventory_sha256="0" * 64),
            "host context": lambda rep: rep.update(context="host"),
            "fewer selected": lambda rep: rep.update(selected=rep["selected"] - 1, executed=rep["executed"] - 1,
                                                     tests_run=rep["tests_run"] - 1),
            "not ok": lambda rep: rep.update(ok=False),
            "undiscovered tests": lambda rep: rep.update(missing_from_discovery=["x"]),
            "boolean count": lambda rep: rep.update(selected=True),
            "other runner": lambda rep: rep.update(runner="unittest"),
        }
        for label, fn in cases.items():
            with self.subTest(label):
                self.rejected(self.write("self-test", self.mut_report(fn)), label)

    def test_result_must_be_the_runner_stdout(self):
        def m(r, br, _f):
            br["probes"]["unit_tests"]["result"]["ok"] = True
            br["probes"]["unit_tests"]["result"]["extra"] = 1   # differs from the stdout JSON line
        self.rejected(self.write("self-test", m), "result not from stdout")

    def test_truthful_in_sandbox_failure_is_valid_fail_evidence(self):
        mut = self.mut_report(lambda rep: (rep["outcomes"].__setitem__(next(iter(rep["outcomes"])), "fail"),
                                           rep["counts"].__setitem__("pass", rep["counts"]["pass"] - 1),
                                           rep["counts"].__setitem__("fail", 1), rep.update(ok=False)))

        def m(r, br, files):
            mut(r, br, files)
            r["checks"]["unit_tests_pass_in_sandbox"] = False
            r["overall_status"] = "FAIL"
        p = self.write("self-test", m)
        rep, a = evidence.verify_receipt(p), iv.assess(p)
        self.assertEqual(rep["errors"], [])
        self.assertEqual(a["errors"], [])
        self.assertFalse(rep["acceptance_eligible"] or a["acceptance_eligible"])


if __name__ == "__main__":
    unittest.main()
