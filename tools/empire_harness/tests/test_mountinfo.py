"""Mount-table parsing and protected-root logic (directive 13.1, 13.3)."""
import unittest

from empire_harness import mount_isolation as mi
from empire_harness.common import PROTECTED_ROOTS, is_under

FIXTURE = """\
55 54 254:0 / / rw,relatime - ext4 /dev/vda rw
81 55 0:41 / /mnt/attach/outputs rw,nosuid,nodev,relatime shared:12 - fuse.rclone rclone-filestore:cse_x:/mnt/attach/outputs rw,user_id=0
82 55 0:42 / /mnt/project rw,relatime - tmpfs tmpfs rw,size=131072k
83 55 0:41 / /mnt/user-data/outputs rw,nosuid,nodev,relatime master:12 - fuse.rclone rclone-filestore:cse_x:/mnt/attach/outputs rw
84 55 0:50 / /mnt/user-data/outputs/deep\\040dir rw - tmpfs tmpfs rw
85 55 0:51 / /mnt/user-data-evil rw - tmpfs tmpfs rw
86 55 0:52 / /srv/with\\011tab\\134slash rw - ext4 /dev/vdz rw
"""


class TestParser(unittest.TestCase):
    def setUp(self):
        self.mounts = mi.parse_mountinfo(FIXTURE)
        self.by_mp = {m.mountpoint: m for m in self.mounts}

    def test_escaped_space_tab_backslash(self):
        self.assertIn("/mnt/user-data/outputs/deep dir", self.by_mp)
        self.assertIn("/srv/with\ttab\\slash", self.by_mp)

    def test_fields(self):
        m = self.by_mp["/mnt/attach/outputs"]
        self.assertEqual((m.mount_id, m.parent_id, m.fstype), (81, 55, "fuse.rclone"))
        self.assertTrue(m.is_fuse)
        self.assertEqual(m.propagation_peers, ("shared:12",))
        self.assertFalse(m.read_only)

    def test_malformed_rejected(self):
        with self.assertRaises(mi.MountinfoError):
            mi.parse_mountinfo("garbage line without separator\n")
        with self.assertRaises(mi.MountinfoError):
            mi.parse_mountinfo("")

    def test_peers_reported(self):
        self.assertEqual({p["mountpoint"] for p in mi.peers(self.mounts)}, {"/mnt/attach/outputs", "/mnt/user-data/outputs"})


class TestProtectedRoots(unittest.TestCase):
    def setUp(self):
        self.mounts = mi.parse_mountinfo(FIXTURE)

    def test_exact_matching_no_lookalike(self):
        self.assertTrue(is_under("/mnt/user-data/outputs", "/mnt/user-data"))
        self.assertTrue(is_under("/mnt/user-data", "/mnt/user-data"))
        self.assertFalse(is_under("/mnt/user-data-evil", "/mnt/user-data"))
        self.assertFalse(is_under("/mnt/projectX", "/mnt/project"))
        self.assertFalse(is_under("/mnt", "/mnt/project"))
        prot = {m.mountpoint for m in mi.protected_mounts(self.mounts, PROTECTED_ROOTS)}
        self.assertNotIn("/mnt/user-data-evil", prot)
        self.assertEqual(prot, {"/mnt/attach/outputs", "/mnt/project", "/mnt/user-data/outputs",
                                "/mnt/user-data/outputs/deep dir"})

    def test_deepest_first(self):
        order = [m.mountpoint for m in mi.unmount_order(mi.protected_mounts(self.mounts, PROTECTED_ROOTS))]
        self.assertEqual(order[0], "/mnt/user-data/outputs/deep dir")
        self.assertLess(order.index("/mnt/user-data/outputs/deep dir"), order.index("/mnt/user-data/outputs"))
        # stacked mounts on one path: newest (highest id) first
        stacked = mi.parse_mountinfo("1 0 0:1 / /a rw - tmpfs t rw\n2 1 0:2 / /a/b rw - tmpfs t rw\n3 2 0:3 / /a/b rw - tmpfs t rw\n")
        self.assertEqual([m.mount_id for m in mi.unmount_order(stacked)], [3, 2, 1])

    def test_unexpected_fuse_outside_roots_is_reported(self):
        self.assertEqual(mi.unexpected_fuse(self.mounts, PROTECTED_ROOTS), [])
        bad = mi.parse_mountinfo(FIXTURE + "90 55 0:60 / /home/fuse rw - fuse.sshfs remote:/ rw\n")
        self.assertEqual([m.mountpoint for m in mi.unexpected_fuse(bad, PROTECTED_ROOTS)], ["/home/fuse"])
        lookalike = mi.parse_mountinfo(FIXTURE + "91 55 0:61 / /mnt/attachments rw - fuseblk dev rw\n")
        self.assertEqual([m.mountpoint for m in mi.unexpected_fuse(lookalike, PROTECTED_ROOTS)], ["/mnt/attachments"])

    def test_missing_protected_path_reported(self):
        st = mi.path_state("/mnt/definitely-not-present-empire-harness")
        self.assertEqual(st, {"path": "/mnt/definitely-not-present-empire-harness", "exists": False})

    def test_shadowed(self):
        stacked = mi.parse_mountinfo("1 0 0:1 / / rw - ext4 d rw\n2 1 0:2 / /x rw - tmpfs t rw\n3 2 0:3 / /x ro - tmpfs t ro\n")
        self.assertEqual(mi.shadowed_ids(stacked), {2})


if __name__ == "__main__":
    unittest.main()
