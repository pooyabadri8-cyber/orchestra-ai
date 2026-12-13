"""cgroup feasibility parsing (R2) and the private-view socket scan (R1). Pure / disposable fixtures only."""
import os
import socket
import tempfile
import unittest

from empire_harness import ipc_fixture, mount_isolation, resources

CG_TEXT = ("8:pids:/process_api\n4:memory:/process_api/s/claude-code-bash\n1:cpu:/\n2:cpuacct:/\n6:freezer:/\n0::/\n")
MI = ("37 23 0:28 / /sys/fs/cgroup rw - tmpfs tmpfs rw\n"
      "38 37 0:29 / /sys/fs/cgroup/cpu rw - cgroup cgroup rw,cpu\n"
      "39 37 0:30 / /sys/fs/cgroup/cpuacct rw - cgroup cgroup rw,cpuacct\n"
      "41 37 0:32 / /sys/fs/cgroup/memory rw - cgroup cgroup rw,memory\n"
      "43 37 0:34 / /sys/fs/cgroup/freezer rw - cgroup cgroup rw,freezer\n"
      "45 37 0:36 / /sys/fs/cgroup/pids rw - cgroup cgroup rw,pids\n")


def _af_unix_allowed() -> bool:
    try:
        socket.socket(socket.AF_UNIX, socket.SOCK_STREAM).close()
        return True
    except OSError:
        return False


class TestResources(unittest.TestCase):
    def test_current_cgroup_parsing(self):
        self.assertEqual(resources.current_cgroup("pids", CG_TEXT), "/process_api")
        self.assertEqual(resources.current_cgroup("memory", CG_TEXT), "/process_api/s/claude-code-bash")
        self.assertEqual(resources.current_cgroup("cpu", CG_TEXT), "/")
        self.assertIsNone(resources.current_cgroup("hugetlb", CG_TEXT))

    def test_controller_mounts(self):
        cm = resources.controller_mounts(mount_isolation.parse_mountinfo(MI))
        self.assertEqual(cm["memory"], "/sys/fs/cgroup/memory")
        self.assertEqual(set(cm), set(resources.CONTROLLERS))

    def test_missing_controller_blocks(self):
        mi = "\n".join(l for l in MI.splitlines() if "memory" not in l) + "\n"
        rep = resources.feasibility(mi, CG_TEXT)
        self.assertFalse(rep["ok"])
        self.assertIn("memory", rep["missing"])
        with self.assertRaises(resources.ResourceBlocked):
            resources.CgroupSet("x", rep)

    def test_pg_process_cgroup_parsing(self):
        from empire_harness import child_bootstrap as cb
        m = cb._cgroup_paths("8:pids:/a/empire-harness-x\n4:memory:/b/empire-harness-x\n3:cpu,cpuacct:/empire-harness-x\n"
                             "6:freezer:/empire-harness-x\n0::/\n")
        self.assertEqual(set(m), set(cb._CG_CONTROLLERS))
        self.assertTrue(all(v.endswith("/empire-harness-x") for v in m.values()))
        self.assertNotIn("freezer", cb._cgroup_paths("8:pids:/a\n"))

    def test_bad_tag_refused(self):
        feas = {"ok": True, "controllers": {c: {"base": "/nonexistent"} for c in resources.CONTROLLERS}}
        for tag in ("", "..", "a/b", "."):
            with self.assertRaises(ValueError):
                resources.CgroupSet(tag, feas)


class TestSocketScan(unittest.TestCase):
    def test_no_false_positive_on_fifo_and_files(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkfifo(os.path.join(d, "fifo"))
            os.makedirs(os.path.join(d, "a", "b"))
            open(os.path.join(d, "a", "b", "file"), "w").close()
            os.symlink("/nonexistent-target", os.path.join(d, "dangling"))
            rep = mount_isolation.scan_for_sockets(d, skip=())
            self.assertEqual(rep["sockets"], [])
            self.assertTrue(rep["complete"])

    @unittest.skipUnless(_af_unix_allowed(), "AF_UNIX denied for this test process (probe seccomp profile)")
    def test_socket_inode_detected(self):
        with tempfile.TemporaryDirectory() as d:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.bind(os.path.join(d, "x.sock"))
            try:
                rep = mount_isolation.scan_for_sockets(d, skip=())
            finally:
                s.close()
            self.assertEqual(rep["sockets"], [os.path.join(d, "x.sock")])

    def test_incomplete_scan_reported(self):
        with tempfile.TemporaryDirectory() as d:
            for i in range(20):
                open(os.path.join(d, f"f{i}"), "w").close()
            rep = mount_isolation.scan_for_sockets(d, skip=(), limit=5)
            self.assertFalse(rep["complete"])

    @unittest.skipUnless(_af_unix_allowed(), "AF_UNIX denied for this test process (probe seccomp profile)")
    def test_fixture_positive_control_and_cleanup(self):
        with tempfile.TemporaryDirectory() as d:
            fx = ipc_fixture.Fixture(d, "unit")
            fx.create()
            try:
                self.assertTrue(fx.positive_control()["ok"])
                self.assertNotIn("token", fx.describe())
            finally:
                rep = fx.close()
            self.assertTrue(rep["removed"])


if __name__ == "__main__":
    unittest.main()
