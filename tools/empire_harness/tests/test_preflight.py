"""Fail-closed verdicts, namespace-collision handling and read-only host preflight negatives
(directive 13.1/13.3 and 01B-1-R R2/R3)."""
import unittest
from unittest import mock

from empire_harness import preflight, receipt_policy as rp
from empire_harness.common import namespaces_private

REQ = rp.required_checks("self-test", None)
ALL_GOOD = {k: True for k in REQ}
GROUPS = {
    "namespace": ("ns_mnt_private", "ns_net_private", "ns_pid_private", "ns_ipc_private", "probe_ns_differs_from_parent"),
    "privilege": ("probe_uid_nonroot", "probe_caps_zero", "probe_no_new_privs", "probe_only_stdio_fds"),
    "seccomp": ("probe_seccomp_filter", "probe_af_unix_denied", "seccomp_denials_match_policy"),
    "mount": ("propagation_private", "protected_roots_masked_ro_empty", "private_root_only_expected_mounts", "seal_ok",
              "writable_inventory_only_allowlisted", "probe_writes_only_in_scratch"),
    "ipc": ("view_has_no_socket_inodes", "ipc_fixture_pathname_socket_unreachable", "ipc_sensitive_paths_absent"),
    "resources": ("cgroup_limits_effective", "resource_calibration_enforced", "res_quota_inodes_enforced", "storage_budgets_effective"),
    "network": ("network_ok", "probe_network_loopback_only"),
}
MI_OK = ("1 0 254:0 / / rw - ext4 /dev/vda rw\n"
         "2 1 0:28 / /sys/fs/cgroup rw - tmpfs tmpfs rw\n")


class TestEvaluate(unittest.TestCase):
    def test_all_true_passes(self):
        self.assertEqual(preflight.evaluate_checks(ALL_GOOD, REQ), (True, []))

    def test_missing_evidence_fails_for_every_group(self):
        for group, keys in GROUPS.items():
            for k in keys:
                self.assertIn(k, REQ, f"{group}/{k} must be a required check")
                checks = {x: v for x, v in ALL_GOOD.items() if x != k}
                ok, fails = preflight.evaluate_checks(checks, REQ)
                self.assertFalse(ok, f"{group}/{k}")
                self.assertIn(f"missing evidence: {k}", fails)

    def test_false_or_non_boolean_fails(self):
        for k in REQ:
            for bad in (False, None, "true", 1):
                self.assertFalse(preflight.evaluate_checks({**ALL_GOOD, k: bad}, REQ)[0], (k, bad))

    def test_extra_failing_check_fails(self):
        ok, fails = preflight.evaluate_checks({**ALL_GOOD, "something_else": False}, REQ)
        self.assertFalse(ok)
        self.assertIn("failed: something_else", fails)

    def test_no_evidence(self):
        self.assertFalse(preflight.evaluate_checks(None, REQ)[0])
        self.assertFalse(preflight.evaluate_checks({}, REQ)[0])

    def test_mode_specific_requirements(self):
        self.assertIn("pg_provisioned_with_bootstrap_identity", rp.required_checks("postgres-smoke", None))
        self.assertNotIn("pg_provisioned_with_bootstrap_identity", rp.required_checks("self-test", None))
        self.assertIn("probe_never_started", rp.required_checks("self-test", "visible-socket"))
        self.assertNotIn("child_exit_zero", rp.required_checks("self-test", "visible-socket"))


class TestNamespaceCollision(unittest.TestCase):
    P = {"mnt": "mnt:[1]", "net": "net:[2]", "pid": "pid:[3]", "ipc": "ipc:[4]"}
    C = {"mnt": "mnt:[9]", "net": "net:[8]", "pid": "pid:[7]", "ipc": "ipc:[6]"}

    def test_private(self):
        self.assertEqual(namespaces_private(self.P, self.C), {"mnt": True, "net": True, "pid": True, "ipc": True})

    def test_collision_detected_for_each_kind(self):
        for k in ("mnt", "net", "pid", "ipc"):
            self.assertFalse(namespaces_private(self.P, {**self.C, k: self.P[k]})[k], k)

    def test_missing_ids_never_private(self):
        self.assertFalse(any(namespaces_private({}, {}).values()))
        self.assertFalse(namespaces_private(self.P, {**self.C, "ipc": ""})["ipc"])


class TestHostPreflightNegative(unittest.TestCase):
    """Simulated missing prerequisites. host_preflight only reads; these also run unprivileged."""

    def test_missing_unshare_binary(self):
        with mock.patch.object(preflight, "UNSHARE", "/nonexistent/empire-harness/unshare"):
            rep = preflight.host_preflight(need_postgres=False)
        self.assertFalse(rep["checks"]["tool_unshare"]["ok"])
        self.assertFalse(rep["checks"]["unshare_version"]["ok"])
        self.assertFalse(rep["ready"])

    def test_missing_pivot_root(self):
        with mock.patch.object(preflight, "PIVOT_ROOT", "/nonexistent/pivot_root"):
            rep = preflight.host_preflight(need_postgres=False)
        self.assertFalse(rep["checks"]["tool_pivot_root"]["ok"])
        self.assertFalse(rep["ready"])

    def test_missing_libseccomp(self):
        with mock.patch("ctypes.CDLL", side_effect=OSError("libseccomp.so.2: cannot open shared object file")):
            rep = preflight.host_preflight(need_postgres=False)
        for prof in ("probe", "ipc"):
            self.assertFalse(rep["checks"][f"seccomp_dry_build_{prof}"]["ok"])
            self.assertIn("SECCOMP_BLOCKED", rep["checks"][f"seccomp_dry_build_{prof}"]["detail"])
        self.assertFalse(rep["ready"])

    def test_missing_postgres_binaries(self):
        with mock.patch.object(preflight, "PG_BIN_DIR", "/nonexistent/pg/bin"):
            rep = preflight.host_preflight(need_postgres=True)
        self.assertFalse(rep["checks"]["postgres_binaries_present"]["ok"])
        self.assertFalse(rep["ready"])

    def test_unexpected_fuse_in_parent_is_refused(self):
        fake = MI_OK + "3 1 0:41 / /home/remote rw - fuse.sshfs host:/ rw\n"
        with mock.patch("empire_harness.mount_isolation.read_mountinfo_text", return_value=fake):
            rep = preflight.host_preflight(need_postgres=False)
        self.assertFalse(rep["checks"]["no_fuse_outside_protected_roots"]["ok"])
        self.assertFalse(rep["ready"])

    def test_missing_cgroup_controllers_block_resources(self):
        with mock.patch("empire_harness.mount_isolation.read_mountinfo_text", return_value=MI_OK):
            rep = preflight.host_preflight(need_postgres=False)
        self.assertFalse(rep["checks"]["aggregate_resource_controls"]["ok"])
        self.assertTrue(rep["checks"]["aggregate_resource_controls"]["detail"]["missing"])
        self.assertFalse(rep["ready"])

    def test_run_base_on_platform_mount_refused(self):
        fake = "1 0 254:0 / / rw - ext4 /dev/vda rw\n2 1 0:41 / /tmp rw - fuse.rclone remote:/ rw\n"
        with mock.patch("empire_harness.mount_isolation.read_mountinfo_text", return_value=fake):
            rep = preflight.host_preflight(need_postgres=False)
        self.assertFalse(rep["checks"]["run_base_local_provenance"]["ok"])
        self.assertFalse(rep["ready"])


if __name__ == "__main__":
    unittest.main()
