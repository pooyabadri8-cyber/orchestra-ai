"""G3: semantic receipt verification. Every mutation below keeps ALL hashes consistent (receipt,
sidecar, manifest, SHA256SUMS are recomputed), so only semantic checks can catch it. Both the
producer verifier and the standalone independent verifier must reject each one."""
import json
import os
import tempfile
import unittest

from empire_harness import evidence, independent_verifier as iv
from empire_harness.tests import receipt_fixtures as rf

TIB = 1099511627776


def _file_sha(rpath, rel):
    with open(os.path.join(os.path.dirname(rpath), rel), "rb") as fh:
        return rf._sha(fh.read())


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def run_dir(self, **kw):
        self.n += 1
        return rf.write_run(os.path.join(self.tmp.name, f"r{self.n}"), **kw)

    def both_reject(self, p, fragment=None, ind_fragment=None):
        rep = evidence.verify_receipt(p)
        self.assertFalse(rep["ok"], rep)
        self.assertFalse(rep["acceptance_eligible"])
        if fragment:
            self.assertTrue(any(fragment in e for e in rep["errors"]), rep["errors"])
        ind = iv.verify(p)
        self.assertTrue(ind, "independent verifier must reject")
        if ind_fragment:
            self.assertTrue(any(ind_fragment in e for e in ind), ind)
        self.assertNotEqual(iv.main([p]), 0)
        return rep, ind

    def both_accept(self, p):
        rep = evidence.verify_receipt(p)
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertEqual(iv.verify(p), [])
        return rep


class TestBaseline(Base):
    def test_synthetic_runs_are_valid(self):
        for mode, fault in (("self-test", None), ("postgres-smoke", None), ("self-test", "ns-collision"), ("self-test", "visible-socket")):
            rep = self.both_accept(self.run_dir(mode=mode, fault=fault))
            self.assertTrue(rep["acceptance_eligible"])


class TestArchitectReproduction(Base):
    """The tamper the Architect reproduced against v0.2.0 (both verifiers then returned exit 0)."""

    def test_uid_zero(self):
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r["identity"].__setitem__("uid", 0))
        self.both_reject(p, "identity.uid", "identity.uid")

    def test_one_tib_memory_limit(self):
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r["resources"]["effective_limits"].__setitem__("memory.limit_in_bytes", TIB))
        self.both_reject(p, "effective_limits", "effective_limits")

    def test_combined(self):
        p = self.run_dir()

        def m(r):
            r["identity"]["uid"] = 0
            r["resources"]["effective_limits"]["memory.limit_in_bytes"] = TIB
        rf.rewrite_receipt(p, m)
        rep, ind = self.both_reject(p)
        self.assertTrue(any("identity.uid" in e for e in rep["errors"]) and any("effective_limits" in e for e in rep["errors"]))
        self.assertTrue(any("identity.uid" in e for e in ind) and any("effective_limits" in e for e in ind))

    def test_uid_zero_with_status_rewritten_too(self):
        # the forger also rewrites the /proc status fields: the raw probe output still contradicts it
        p = self.run_dir()

        def m(r):
            r["identity"]["uid"] = 0
            r["identity"]["status"]["Uid"] = "0\t0\t0\t0"
            r["identity"]["privdrop_attestation"]["status"]["Uid"] = "0\t0\t0\t0"
        rf.rewrite_receipt(p, m)
        self.both_reject(p, "raw sandbox probe", "raw sandbox probe")

    def test_one_tib_also_in_raw_resources_json(self):
        # receipt and raw resources.json both say 1 TiB: the reviewed envelope / matches_requested still reject
        p = self.run_dir(files_mutate=lambda f: f.__setitem__("files/resources.json", f["files/resources.json"].replace(
            '"memory.limit_in_bytes": 1073741824', f'"memory.limit_in_bytes": {TIB}')))
        rf.rewrite_receipt(p, lambda r: r["resources"]["effective_limits"].__setitem__("memory.limit_in_bytes", TIB))
        self.both_reject(p, "matches_requested", "matches_requested")


class TestSemanticNegatives(Base):
    def test_wrong_namespace_labels(self):
        p = self.run_dir()

        def m(r):
            pb = r["namespaces"]["parent_before"]
            pb["mnt"], pb["net"] = pb["net"], pb["mnt"]
            r["namespaces"]["parent_after"] = dict(pb)
        rf.rewrite_receipt(p, m)
        self.both_reject(p, "wrong kind", "labels")

    def test_child_namespace_label_wrong(self):
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r["namespaces"]["child"].__setitem__("ipc", "net:[4026532264]"))
        self.both_reject(p)

    def test_parent_mount_table_raw_mismatch(self):
        p = self.run_dir()
        rf.rewrite_file(p, "files/parent_mountinfo_after.txt", b"99 1 0:99 / /evil rw - tmpfs t rw\n")
        self.both_reject(p, "sha256_after", "sha256_after")

    def test_child_mount_table_raw_mismatch(self):
        p = self.run_dir()
        rf.rewrite_file(p, "files/child_mountinfo_final.txt", b"changed\n")
        self.both_reject(p, "sha256_final", "sha256_final")

    def test_raw_probe_file_changed(self):
        p = self.run_dir()
        rf.rewrite_file(p, "files/probes/ipc_probe.stdout.txt", b"forged\n")
        self.both_reject(p, "ipc_probe.stdout_sha256", "ipc_probe.stdout_sha256")

    def test_raw_sandbox_output_says_root(self):
        p = self.run_dir()
        rf.rewrite_file(p, "files/probes/sandbox_probe.stdout.txt",
                        json.dumps({"uid": 0, "gid": 0, "groups": [], "status": rf.STATUS, "ok": True}).encode() + b"\n")
        self.both_reject(p)

    def test_capability_and_privilege_fields(self):
        for field, value in (("CapEff", "000001ffffffffff"), ("NoNewPrivs", "0"), ("Seccomp", "0")):
            p = self.run_dir()

            def m(r, field=field, value=value):
                r["identity"]["status"][field] = value
                r["identity"]["privdrop_attestation"]["status"][field] = value
            rf.rewrite_receipt(p, m)
            self.both_reject(p)

    def test_contradictory_resource_numbers(self):
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r["resources"]["effective_limits"].__setitem__("pids.max", "4096"))
        self.both_reject(p)
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r["resources"]["requested"].__setitem__("memory_bytes", TIB))
        self.both_reject(p, "requested", "requested")

    def test_missing_nested_proofs(self):
        for mutate in (lambda r: r["resources"].pop("qualification"),
                       lambda r: r["resources"]["calibration"].pop("memory"),
                       lambda r: r["resources"]["qualification"]["checks"].pop("calibration_enforced"),
                       lambda r: r["identity"].pop("status"),
                       lambda r: r["ipc"].pop("child_negative_controls"),
                       lambda r: r.__setitem__("network", {})):
            p = self.run_dir()
            rf.rewrite_receipt(p, mutate)
            self.both_reject(p)

    def test_false_nested_proofs_with_positive_labels(self):
        for mutate in (lambda r: r["resources"]["calibration"]["memory"].__setitem__("exit_code", 0),
                       lambda r: r["resources"]["qualification"]["checks"].__setitem__("authorization_runner_signature", False),
                       lambda r: r["resources"]["destroy"]["removed"].__setitem__("freezer", False),
                       lambda r: r["cleanup"].__setitem__("host_processes_left", [4242]),
                       lambda r: r["ipc"]["child_negative_controls"].__setitem__("pathname_socket_connect", "CONNECTED"),
                       lambda r: r["ipc"]["view_socket_scan"].__setitem__("sockets", ["/run/x.sock"]),
                       lambda r: r["commands"][0].__setitem__("clean", False),
                       lambda r: r["commands"][0].__setitem__("stderr_truncated", True)):
            p = self.run_dir()
            rf.rewrite_receipt(p, mutate)
            self.both_reject(p)

    def test_network_route_present(self):
        route = [{"dest": "0.0.0.0", "iface": "eth0"}]
        p = self.run_dir(files_mutate=lambda f: f.__setitem__("files/bootstrap_result.json", f["files/bootstrap_result.json"].replace(
            '"ipv4_routes": []', '"ipv4_routes": ' + json.dumps(route))))
        rf.rewrite_receipt(p, lambda r: r["network"].__setitem__("ipv4_routes", route))
        self.both_reject(p, "network", "network")

    def test_db_proof_false_or_mismatched(self):
        for mutate in (lambda r: r["postgres_smoke"]["pg_cgroup_membership"].__setitem__("outside", [57]),
                       lambda r: r["postgres_smoke"]["provision"]["sessions"][1]["full_identity_after_provenance"].__setitem__("nonce", "x" * 32),
                       lambda r: r["postgres_smoke"]["client"]["close_rc"].__setitem__("runtime", 1),
                       lambda r: r["postgres_smoke"].__setitem__("postgres_processes_after_teardown", [56])):
            p = self.run_dir(mode="postgres-smoke")
            rf.rewrite_receipt(p, mutate)
            self.both_reject(p)

    def test_fault_run_exit_or_skip_contradiction(self):
        p = self.run_dir(fault="ns-collision")
        rf.rewrite_receipt(p, lambda r: (r["child_exit"].__setitem__("code", 0), r["commands"][0].__setitem__("exit_code", 0),
                                         r["output_bounds"]["bootstrap"].__setitem__("exit_code", 0)))
        self.both_reject(p)
        p = self.run_dir(fault="ns-collision")
        rf.rewrite_receipt(p, lambda r: r["resources"]["qualification"]["checks"].__setitem__(
            "calibration_skipped_for_fixed_fault_after_envelope_verified", False))
        self.both_reject(p)

    def test_invalid_evidence_vs_valid_failure(self):
        # a truthful FAIL receipt (uid 0 recorded everywhere, label False, status FAIL) is VALID evidence
        # of a failure: accepted as evidence, never acceptance-eligible
        def m(r):
            r["identity"]["uid"] = 0
            for k in ("status",):
                r["identity"][k]["Uid"] = "0\t0\t0\t0"
            r["identity"]["privdrop_attestation"]["status"]["Uid"] = "0\t0\t0\t0"
            r["checks"]["probe_uid_nonroot"] = False
            r["overall_status"] = "FAIL"
            for c in r["commands"][1:]:
                if c.get("profile") == "probe":
                    c["uid"] = 0
        status0 = {**rf.STATUS, "Uid": "0\t0\t0\t0"}
        att0 = {**rf.ATT, "status": status0}
        p = self.run_dir(mutate=m, files_mutate=lambda f: (
            f.__setitem__("files/probes/sandbox_probe.stdout.txt", json.dumps({"uid": 0, "gid": rf.GID, "groups": [], "status": status0, "ok": False}) + "\n"),
            f.__setitem__("files/probes/sandbox_probe.stderr.txt", "PRIVDROP_ATTESTATION " + json.dumps(att0) + "\n")))
        # 01B-2B-R1: the raw bootstrap probe records tell the same truth (uid 0, the rewritten sandbox output)
        bpath = os.path.join(os.path.dirname(p), "files", "bootstrap_result.json")
        with open(bpath) as fh:
            br = json.load(fh)
        for name, pr in br["probes"].items():
            if pr.get("profile") == "probe":
                pr["uid"] = 0
            with open(os.path.join(os.path.dirname(p), "files", "probes", f"{name}.stdout.txt")) as fh:
                pr["stdout"] = fh.read()
            with open(os.path.join(os.path.dirname(p), "files", "probes", f"{name}.stderr.txt")) as fh:
                pr["stderr"] = fh.read()
        rf.rewrite_file(p, "files/bootstrap_result.json", json.dumps(br).encode())
        # commands hashes must match the rewritten raw files
        rf.rewrite_receipt(p, lambda r: [c.update({"stdout_sha256": _file_sha(p, f"files/probes/{c['probe']}.stdout.txt"),
                                                   "stderr_sha256": _file_sha(p, f"files/probes/{c['probe']}.stderr.txt")})
                                         for c in r["commands"][1:]])
        rep = evidence.verify_receipt(p)
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertFalse(rep["acceptance_eligible"])
        self.assertEqual(iv.verify(p), [])
        # the same values labelled PASS are invalid
        rf.rewrite_receipt(p, lambda r: (r["checks"].__setitem__("probe_uid_nonroot", True), r.__setitem__("overall_status", "PASS")))
        self.both_reject(p)

    def test_historical_v2_receipt_never_eligible(self):
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r.__setitem__("schema_version", 2))
        rep = evidence.verify_receipt(p)
        self.assertTrue(rep["historical"])
        self.assertFalse(rep["acceptance_eligible"])
        self.assertTrue(iv.verify(p))


if __name__ == "__main__":
    unittest.main()
