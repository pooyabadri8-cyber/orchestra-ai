"""Receipt schema v2: strict mode-aware validation, inventory, tamper and malformed-input handling
(directive 01B-1-R R5). Uses synthetic, self-consistent evidence directories only."""
import json
import os
import tempfile
import unittest

from empire_harness import evidence, independent_verifier, receipt_policy as rp
from empire_harness.tests import receipt_fixtures as rf


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def run_dir(self, **kw) -> str:
        self.n += 1
        return rf.write_run(os.path.join(self.tmp.name, f"run{self.n}"), **kw)

    def assert_rejected(self, rpath, fragment=None):
        rep = evidence.verify_receipt(rpath)
        self.assertFalse(rep["ok"], rep)
        self.assertFalse(rep["acceptance_eligible"])
        if fragment:
            self.assertTrue(any(fragment in e for e in rep["errors"]), rep["errors"])
        ind = independent_verifier.verify(rpath)
        self.assertTrue(ind, "independent verifier must also reject")
        return rep


class TestValidReceipts(Base):
    def test_valid_selftest_pass(self):
        rep = evidence.verify_receipt(self.run_dir())
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertTrue(rep["acceptance_eligible"])

    def test_valid_pg_pass_and_fault_runs(self):
        self.assertTrue(evidence.verify_receipt(self.run_dir(mode="postgres-smoke"))["ok"])
        from empire_harness.common import FAULTS
        for f in FAULTS:
            p = self.run_dir(fault=f)
            rep = evidence.verify_receipt(p)
            self.assertTrue(rep["ok"], (f, rep["errors"]))
            self.assertEqual(rep["overall_status"], "FAILED_CLOSED_AS_EXPECTED")
            self.assertEqual(independent_verifier.verify(p), [])

    def test_independent_verifier_accepts_valid(self):
        self.assertEqual(independent_verifier.verify(self.run_dir()), [])


class TestSemanticRejections(Base):
    def test_rehashed_receipt_with_required_check_omitted(self):
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r["checks"].pop("probe_af_unix_denied"))
        self.assert_rejected(p, "required checks missing")

    def test_rehashed_receipt_with_every_check_removed_but_pass(self):
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r.__setitem__("checks", {"anything": True}))
        self.assert_rejected(p, "required checks missing")

    def test_contradictory_results(self):
        cases = [
            lambda r: r["checks"].__setitem__("seal_ok", False),                      # PASS with false check
            lambda r: r["child_exit"].__setitem__("code", 98),                        # PASS with failing exit
            lambda r: r.__setitem__("overall_status", "FAILED_CLOSED_AS_EXPECTED"),   # not a fault run
            lambda r: r["namespaces"]["child"].__setitem__("mnt", rf.PARENT["mnt"]),  # child == parent
            lambda r: r["namespaces"]["parent_after"].__setitem__("net", "net:[1]"),  # parent changed
        ]
        for mutate in cases:
            p = self.run_dir()
            rf.rewrite_receipt(p, mutate)
            self.assert_rejected(p)

    def test_fault_run_cannot_pass_or_have_wrong_exit(self):
        p = self.run_dir(fault="ns-collision")
        rf.rewrite_receipt(p, lambda r: r.__setitem__("overall_status", "PASS"))
        self.assert_rejected(p, "never be PASS")
        p = self.run_dir(fault="visible-socket")
        rf.rewrite_receipt(p, lambda r: r["child_exit"].__setitem__("code", 90))
        self.assert_rejected(p, "expected child exit")

    def test_malformed_nested_fields(self):
        for mutate in (lambda r: r["namespaces"]["parent_before"].__setitem__("pid", "pid:123"),
                       lambda r: r.__setitem__("checks", ["not", "a", "dict"]),
                       lambda r: r["checks"].__setitem__("seal_ok", "true"),
                       lambda r: r.__setitem__("resources", {}),
                       lambda r: r["ipc"].__setitem__("child_negative_controls", None),
                       lambda r: r.__setitem__("mode", "production"),
                       lambda r: r.__setitem__("fault_injection", "made-up-fault")):
            p = self.run_dir()
            rf.rewrite_receipt(p, mutate)
            self.assert_rejected(p)

    def test_missing_db_proof_in_pg_mode(self):
        p = self.run_dir(mode="postgres-smoke")
        rf.rewrite_receipt(p, lambda r: r["postgres_smoke"]["provision"]["sessions"][0].__setitem__("close_rc", 1))
        self.assert_rejected(p, "DB proof")


class TestInventoryAndIntegrity(Base):
    def test_unexpected_extra_file(self):
        p = self.run_dir()
        with open(os.path.join(os.path.dirname(p), "files", "extra.txt"), "w") as fh:
            fh.write("x")
        rf.rehash_sums(os.path.dirname(p))
        self.assert_rejected(p, "unexpected files")

    def test_missing_required_inventory_entry(self):
        p = self.run_dir(files_mutate=lambda f: f.pop("files/probes/ipc_probe.stdout.txt"))
        self.assert_rejected(p, "required evidence files missing")

    def test_missing_file_on_disk(self):
        p = self.run_dir()
        os.unlink(os.path.join(os.path.dirname(p), "files", "resources.json"))
        self.assert_rejected(p, "missing files")

    def test_symlink_inside_evidence(self):
        p = self.run_dir()
        target = os.path.join(os.path.dirname(p), "files", "provenance.json")
        os.unlink(target)
        os.symlink("ipc_fixture.json", target)  # a link to another synthetic file in the same dir
        self.assert_rejected(p, "symlink")

    def test_escaping_and_duplicate_paths(self):
        for bad in ("../outside.txt", "/etc/passwd", "files/../../x", "files//x"):
            r = rf.base_receipt()
            r["evidence_files"] = {bad: "0" * 64}
            self.assertTrue(evidence.validate_receipt(r), bad)
        w = evidence.EvidenceWriter(self.tmp.name)
        w.add("files/a.txt", "a")
        with self.assertRaises(evidence.ReceiptError):
            w.add("files/a.txt", "again")

    def test_duplicate_sha256sums_line(self):
        p = self.run_dir()
        sums = os.path.join(os.path.dirname(p), "SHA256SUMS")
        with open(sums) as fh:
            first = fh.readline()
        with open(sums, "a") as fh:
            fh.write(first)
        self.assert_rejected(p, "duplicate SHA256SUMS")

    def test_tampered_evidence_file(self):
        p = self.run_dir()
        with open(os.path.join(os.path.dirname(p), "files", "bootstrap_stderr.log"), "a") as fh:
            fh.write("tampered")
        self.assert_rejected(p, "hash mismatch files/bootstrap_stderr.log")

    def test_tampered_receipt_without_rehash(self):
        p = self.run_dir()
        with open(p) as fh:
            r = json.load(fh)
        r["overall_status"] = "FAIL"
        os.chmod(p, 0o600)
        with open(p, "w") as fh:
            json.dump(r, fh)
        self.assert_rejected(p, "receipt.json hash")


class TestMalformedInput(Base):
    def _write(self, content: bytes) -> str:
        d = os.path.join(self.tmp.name, f"m{self.n}")
        self.n += 1
        os.mkdir(d)
        p = os.path.join(d, "receipt.json")
        with open(p, "wb") as fh:
            fh.write(content)
        return p

    def test_controlled_results(self):
        for content in (b"not json", b"[1,2,3]", b'{"schema_version": 2, "schema_version": 2}', b"\xff\xfe", b""):
            p = self._write(content)
            rep = evidence.verify_receipt(p)
            self.assertFalse(rep["ok"])
            self.assertTrue(rep["errors"])
            self.assertNotEqual(independent_verifier.main([p]), 0)

    def test_duplicate_keys_detected(self):
        with self.assertRaises(evidence.DuplicateKey):
            evidence.loads_strict('{"a": 1, "a": 2}')

    def test_historical_v1_never_acceptance_eligible(self):
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r.__setitem__("schema_version", 1))
        rep = evidence.verify_receipt(p)
        self.assertTrue(rep["historical"])
        self.assertFalse(rep["ok"])
        self.assertFalse(rep["acceptance_eligible"])
        self.assertTrue(independent_verifier.verify(p))

    def test_secret_scanning_and_redaction(self):
        w = evidence.EvidenceWriter(self.tmp.name, secrets=["s3cr3t-value"])
        leaks = ("token " + "sk-" + "ant-" + "x" * 24, "postgresql" + "://user:" + "not-a-real-pw" + "@db/prod",
                 "-----BEGIN " + "OPENSSH PRIVATE KEY-----", "123456789" + ":" + "F" * 35)
        for i, leak in enumerate(leaks):
            with self.assertRaises(evidence.ReceiptError):
                w.add(f"files/leak{i}.txt", leak)
        w.add("files/r.txt", "pw=s3cr3t-value")
        with open(os.path.join(self.tmp.name, "files", "r.txt")) as fh:
            self.assertEqual(fh.read(), "pw=[REDACTED]")

    def test_total_evidence_cap(self):
        w = evidence.EvidenceWriter(self.tmp.name, total_cap=10)
        with self.assertRaises(evidence.ReceiptError):
            w.add("files/big.txt", "x" * 11)


class TestVerifierTablesDoNotDrift(unittest.TestCase):
    def test_independent_rules_are_subset_of_policy(self):
        iv = independent_verifier.RULES
        self.assertTrue(set(iv["fault"]) <= set(rp.FAULT_CHECKS))
        self.assertTrue(set(iv["main_parent"]) <= set(rp.MAIN_PARENT_CHECKS))
        self.assertTrue(set(iv["child_any"]) <= set(rp.CHILD_COMMON))
        self.assertTrue(set(iv["child_selftest"]) <= set(rp.CHILD_SELFTEST))
        self.assertTrue(set(iv["child_pg"]) <= set(rp.CHILD_PG))
        from empire_harness.common import FAULT_EXPECTED_EXIT
        self.assertEqual(independent_verifier.FAULT_EXIT, FAULT_EXPECTED_EXIT)

    def test_independent_inventory_equals_policy(self):
        self.assertEqual(independent_verifier.BASE_FILES, set(rp.BASE_FILES))
        self.assertEqual(independent_verifier.CHILD_MOUNT_FILES, set(rp.CHILD_MOUNT_FILES))
        self.assertEqual(independent_verifier.PROBES, rp.PROBES)
        self.assertEqual(set(independent_verifier.MODES), set(rp.MODES))


if __name__ == "__main__":
    unittest.main()
