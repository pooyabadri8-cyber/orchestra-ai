"""G1: the resource envelope is qualified BEFORE any workload. Injected failures must never reach the
workload launcher (``bounded_io.run_bounded`` of ``unshare``) nor database provisioning. Disposable
temporary directories stand in for cgroupfs; nothing on the host is touched."""
import functools
import json
import os
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from empire_harness import launcher, postgres_smoke, resources
from empire_harness.common import CPU_PERIOD_US, CPU_QUOTA_US, MEMORY_MAX, PIDS_MAX, RUNNER_AUTHORIZATION

REAL_QUALIFY = resources.qualify
GOOD_CMDLINE = b"/process_api\0--firecracker-init\0--addr\0x\0"
GOOD_MEMINFO = "MemTotal: 8000000 kB\nSwapTotal:             0 kB\n"
NO_SWAPS = "Filename\tType\tSize\tUsed\tPriority\n"
REQ = {"memory_bytes": MEMORY_MAX, "pids": PIDS_MAX, "cpu_quota_us": CPU_QUOTA_US, "cpu_period_us": CPU_PERIOD_US}
GOOD_CAL = {"ok": True, "errors": [], "leftover_subgroups": [], "pids": {"enforced": True}, "memory": {"enforced": True},
            "cpu": {"enforced": True}}


class LaunchAttempted(Exception):
    pass


def good_effective():
    return {"memory.limit_in_bytes": MEMORY_MAX, "memory.memsw.limit_in_bytes": MEMORY_MAX, "pids.max": str(PIDS_MAX),
            "cpu.cfs_quota_us": CPU_QUOTA_US, "cpu.cfs_period_us": CPU_PERIOD_US, "freezer.state": "THAWED", "matches_requested": True}


class FakeTree:
    """A temporary directory laid out like the launcher's own cgroups for five v1 controllers."""

    def __init__(self, root):
        self.root = root
        self.cgroup_text = ""
        ctrl = {}
        for i, c in enumerate(resources.CONTROLLERS):
            mount = os.path.join(root, c)
            base = os.path.join(mount, "launcher")
            os.makedirs(base)
            ctrl[c] = {"mount": mount, "current": "/launcher", "base": base, "ok": True}
            self.cgroup_text += f"{i + 1}:{c}:/launcher\n"
        self.feas = {"ok": True, "missing": [], "controllers": ctrl, "cgroup2_controllers": []}
        self.ancestors = {"memory": [{"dir": "x", "memory.limit_in_bytes": str(6 << 30)}], "pids": [{"dir": "x", "pids.max": "max"}],
                          "cpu": [{"dir": "x", "cpu.cfs_quota_us": "-1", "cpu.cfs_period_us": "100000"}]}


class FakeCgroupSet(resources.CgroupSet):
    effective = None
    destroyed = 0

    def configure(self, **kw):
        return dict(type(self).effective)

    def destroy(self, wait_s=10.0):
        type(self).destroyed += 1
        return {"ok": True, "removed": {c: True for c in resources.CONTROLLERS}, "errors": []}


class TestGateOrdering(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tree = FakeTree(os.path.join(self.tmp.name, "cg"))
        FakeCgroupSet.effective = good_effective()
        FakeCgroupSet.destroyed = 0
        self.calls = {"calibrate": 0, "launch": 0, "provision": 0}
        run_base = os.path.join(self.tmp.name, "runs")
        os.makedirs(run_base)

        class RD:
            def __init__(rd_self, path):
                os.mkdir(path)
                rd_self.path = path

            def recheck(rd_self):
                return {"ok": True}

            def remove_child_tree(rd_self, name):
                return True

        class Fx:
            def __init__(fx_self, *a):
                pass

            def create(fx_self):
                pass

            def positive_control(fx_self):
                return {"ok": True}

            def describe(fx_self):
                return {}

            def close(fx_self):
                return {"removed": True}

        qualify = functools.partial(REAL_QUALIFY, runner_cmdline=GOOD_CMDLINE, meminfo=GOOD_MEMINFO, swaps=NO_SWAPS,
                                    ancestors=self.tree.ancestors, cgroup_text=self.tree.cgroup_text)
        self.qualify = qualify
        self.calibration = dict(GOOD_CAL)

        def calibrate(*a, **k):
            self.calls["calibrate"] += 1
            if isinstance(self.calibration, Exception):
                raise self.calibration
            return self.calibration

        def launch(*a, **k):
            self.calls["launch"] += 1
            raise LaunchAttempted()

        def provision(*a, **k):
            self.calls["provision"] += 1
            raise AssertionError("database provisioning must never be reached")

        user = SimpleNamespace(pw_uid=os.geteuid(), pw_gid=os.getegid())
        self.patches = [
            mock.patch.object(launcher, "RUN_BASE", run_base),
            mock.patch.object(launcher, "_ensure_run_base", lambda: {"ok": True}),
            mock.patch.object(launcher, "_mkdir", lambda p, m, *a: os.mkdir(p, m)),
            mock.patch.object(launcher, "RunDir", RD),
            mock.patch.object(launcher, "copy_snapshot", lambda d: {"tree_sha256": "0" * 64, "files": {}}),
            mock.patch.object(launcher.ipc_fixture, "Fixture", Fx),
            mock.patch.object(launcher.pwd, "getpwnam", lambda n: user),
            mock.patch.object(launcher.resources, "feasibility", lambda: self.tree.feas),
            mock.patch.object(launcher.resources, "CgroupSet", FakeCgroupSet),
            mock.patch.object(launcher.resources, "calibrate", calibrate),
            mock.patch.object(launcher.resources, "qualify", lambda *a, **k: self.qualify(*a, **k)),
            mock.patch.object(launcher.bounded_io, "run_bounded", launch),
            mock.patch.object(postgres_smoke, "provision", provision),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def assert_blocked(self, mode="self-test", fault=None, fragment=None):
        status, path = launcher.run_isolated(mode, fault)
        self.assertEqual(status, "RESOURCE_CONTAINMENT_BLOCKED")
        self.assertEqual(self.calls["launch"], 0, "workload must never be launched")
        self.assertEqual(self.calls["provision"], 0, "database provisioning must never be called")
        with open(path) as fh:
            rec = json.load(fh)
        self.assertFalse(rec["workload_started"])
        self.assertFalse(rec["database_provisioning_started"])
        self.assertEqual(rec["record_type"], "resource_qualification_failure")
        self.assertFalse(rec["qualification"]["ok"])
        self.assertTrue(os.path.isfile(path + ".sha256"))
        self.assertGreaterEqual(FakeCgroupSet.destroyed, 1, "owned cgroups must be torn down")
        if fragment:
            self.assertTrue(any(fragment in r for r in rec["qualification"]["reasons"]), rec["qualification"]["reasons"])
        return rec

    def test_qualified_envelope_reaches_launch(self):
        with self.assertRaises(LaunchAttempted):
            launcher.run_isolated("self-test", None)
        self.assertEqual(self.calls["calibrate"], 1)
        self.assertEqual(self.calls["launch"], 1)

    def test_configure_mismatch(self):
        FakeCgroupSet.effective = {**good_effective(), "pids.max": "128", "matches_requested": False}
        self.assert_blocked(fragment="effective_limits_match_requested")
        self.assertEqual(self.calls["calibrate"], 0, "calibration must not run on an unqualified envelope")

    def test_configure_malformed(self):
        FakeCgroupSet.effective = {**good_effective(), "memory.limit_in_bytes": "garbage"}
        self.assert_blocked(fragment="malformed")

    def test_calibration_false(self):
        self.calibration = {**GOOD_CAL, "ok": False, "memory": {"enforced": False}}
        self.assert_blocked(fragment="calibration_enforced")

    def test_calibration_missing(self):
        self.calibration = {}
        self.assert_blocked(fragment="calibration_enforced")

    def test_calibration_ok_but_one_controller_missing(self):
        self.calibration = {"ok": True, "pids": {"enforced": True}, "memory": {"enforced": True}}
        self.assert_blocked(fragment="calibration_enforced")

    def test_calibration_timeout(self):
        self.calibration = {"ok": False, "errors": [], "pids": {"enforced": False, "run": {"timed_out": True, "clean": True}},
                            "memory": {"enforced": True}, "cpu": {"enforced": True}}
        self.assert_blocked(fragment="calibration_enforced")

    def test_calibration_partial_attachment(self):
        self.calibration = {"ok": False, "errors": ["SubprocessError: partial cgroup attachment"], "leftover_subgroups": []}
        self.assert_blocked(fragment="calibration_enforced")

    def test_calibration_raises(self):
        self.calibration = OSError("cgroup.procs write refused")
        with self.assertRaises(OSError):
            launcher.run_isolated("self-test", None)
        self.assertEqual(self.calls["launch"], 0)
        self.assertGreaterEqual(FakeCgroupSet.destroyed, 1)

    def test_runner_not_authorized(self):
        self.qualify = functools.partial(REAL_QUALIFY, runner_cmdline=b"/sbin/init\0", meminfo=GOOD_MEMINFO, swaps=NO_SWAPS,
                                         ancestors=self.tree.ancestors, cgroup_text=self.tree.cgroup_text)
        self.assert_blocked(fragment="authorization_runner_signature")
        self.assertEqual(self.calls["calibrate"], 0)

    def test_missing_controller(self):
        feas = dict(self.tree.feas, ok=False, missing=["freezer"])
        with mock.patch.object(launcher.resources, "feasibility", lambda: feas):
            with self.assertRaises(resources.ResourceBlocked):
                launcher.run_isolated("self-test", None)
        self.assertEqual(self.calls["launch"], 0)
        self.assertEqual(self.calls["calibrate"], 0)

    def test_postgres_mode_never_provisions_on_failed_gate(self):
        self.calibration = {"ok": False}
        self.assert_blocked(mode="postgres-smoke", fragment="calibration_enforced")

    def test_fault_run_skips_calibration_only_after_envelope_verified(self):
        with self.assertRaises(LaunchAttempted):
            launcher.run_isolated("self-test", "ns-collision")
        self.assertEqual(self.calls["calibrate"], 0)
        FakeCgroupSet.effective = {**good_effective(), "matches_requested": False, "cpu.cfs_quota_us": -1}
        self.calls["launch"] = 0
        rec = self.assert_blocked(fault="ns-collision")
        self.assertEqual(self.calls["calibrate"], 0)
        self.assertNotIn("calibration_skipped_for_fixed_fault_after_envelope_verified", [k for k, v in rec["qualification"]["checks"].items() if v])

    def test_workload_attachment_failure_before_exec(self):
        def launch(*a, **k):
            self.calls["launch"] += 1
            raise subprocess.SubprocessError("Exception occurred in preexec_fn.")
        with mock.patch.object(launcher.bounded_io, "run_bounded", launch):
            status, path = launcher.run_isolated("self-test", None)
        self.assertEqual(status, "RESOURCE_CONTAINMENT_BLOCKED")
        with open(path) as fh:
            rec = json.load(fh)
        self.assertTrue(any("attachment failed" in r for r in rec["qualification"]["reasons"]))


class TestQualifyPure(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tree = FakeTree(os.path.join(self.tmp.name, "cg"))
        self.cgs = resources.CgroupSet("empire-harness-unit", self.tree.feas)
        self.cgs.create()

    def tearDown(self):
        self.tmp.cleanup()

    def q(self, **over):
        kw = dict(runner_cmdline=GOOD_CMDLINE, meminfo=GOOD_MEMINFO, swaps=NO_SWAPS, ancestors=self.tree.ancestors,
                  cgroup_text=self.tree.cgroup_text)
        kw.update(over)
        eff = kw.pop("effective", good_effective())
        cal = kw.pop("calibration", GOOD_CAL)
        return resources.qualify(self.cgs, eff, REQ, cal, fault=kw.pop("fault", None), authorization=RUNNER_AUTHORIZATION, **kw)

    def test_all_good(self):
        rep = self.q()
        self.assertTrue(rep["ok"], rep["reasons"])
        self.assertTrue(rep["decided_before_launch"])

    def test_ancestor_lower_limit(self):
        anc = {**self.tree.ancestors, "memory": [{"dir": "x", "memory.limit_in_bytes": str(512 << 20)}]}
        self.assertFalse(self.q(ancestors=anc)["checks"]["ancestor_limits_not_lower"])
        anc = {**self.tree.ancestors, "pids": [{"dir": "x", "pids.max": "16"}]}
        self.assertFalse(self.q(ancestors=anc)["ok"])

    def test_swap_unverified(self):
        eff = {**good_effective(), "memory.memsw.limit_in_bytes": None}
        self.assertTrue(self.q(effective=eff)["ok"])  # no swap at all on the runner: bounded
        rep = self.q(effective=eff, meminfo="SwapTotal: 1048576 kB\n", swaps=NO_SWAPS + "/swapfile file 1048576 0 -2\n")
        self.assertFalse(rep["checks"]["swap_bounded"])
        self.assertFalse(self.q(meminfo="garbage")["ok"])

    def test_ownership_replaced_directory(self):
        d = self.cgs.dirs["pids"]
        os.mkdir(d + ".other")
        os.rmdir(d)
        os.rename(d + ".other", d)  # same path, different inode: not the directory this run created
        self.assertFalse(self.q()["checks"]["ownership_fresh_and_owned"])

    def test_incomplete_creation(self):
        self.cgs.created.pop("freezer")
        self.assertFalse(self.q()["ok"])

    def test_controller_mapping_mismatch(self):
        bad = self.tree.cgroup_text.replace("memory:/launcher", "memory:/elsewhere")
        self.assertFalse(self.q(cgroup_text=bad)["checks"]["controller_mapping"])

    def test_write_outside_owned_set_refused(self):
        with self.assertRaises(resources.CgroupStateError):
            self.cgs._w("memory", "../../memory.limit_in_bytes", 1)
        self.cgs.write_log.append("/sys/fs/cgroup/memory/memory.limit_in_bytes")
        self.assertFalse(self.q()["checks"]["no_writes_outside_owned_set"])

    def test_fault_skip_requires_verified_envelope(self):
        self.assertTrue(self.q(fault="ns-collision", calibration={"ok": None, "skipped": "x"})["ok"])
        rep = self.q(fault="ns-collision", calibration=None, runner_cmdline=b"/sbin/init\0")
        self.assertFalse(rep["checks"]["calibration_skipped_for_fixed_fault_after_envelope_verified"])


if __name__ == "__main__":
    unittest.main()
