"""Local-storage provenance gate (01B-1-R R3): unit fixtures plus a safe live check when available."""
import os
import unittest

from empire_harness import mount_isolation as mi
from empire_harness import provenance as pv
from empire_harness.common import RUN_BASE

DEV = os.makedev(254, 0)
MI = "1 0 254:0 / / rw,relatime - ext4 /dev/vda rw\n"
PATH = "/tmp/orchestra-empire-harness"
ANCESTRY = [{"path": "/tmp"}, {"path": PATH}]
GOOD_STAT = {"st_dev": DEV, "st_uid": 0, "st_mode": 0o40711, "is_dir": True}
BLOCK = {"is_block": True, "st_rdev": DEV}


def ev(mountinfo=MI, mid=1, ancestry=ANCESTRY, pstat=GOOD_STAT, sstat=BLOCK, sysname="vda", root_owned=True, path=PATH):
    return pv.evaluate(path, mi.parse_mountinfo(mountinfo), resolved_mount_id=mid, ancestry=ancestry, path_stat=pstat,
                       source_stat=sstat, sysfs_block_name=sysname, require_root_owned=root_owned)


class TestProvenance(unittest.TestCase):
    def test_allowed_local_storage(self):
        r = ev()
        self.assertTrue(r["ok"], r["failures"])

    def test_remote_and_shared_filesystems_rejected(self):
        for fstype, src in (("nfs4", "server:/export"), ("cifs", "//srv/share"), ("9p", "hostshare"), ("virtiofs", "myfs"),
                            ("fuse.rclone", "remote:"), ("overlay", "overlay"), ("ceph", "mon:/"), ("fuse.sshfs", "h:/")):
            r = ev(mountinfo=f"1 0 0:50 / / rw - {fstype} {src} rw\n", sstat=None, sysname=None)
            self.assertFalse(r["ok"], fstype)
            self.assertTrue(any("remote/shared" in f or "not in local allowlist" in f for f in r["failures"]), (fstype, r["failures"]))

    def test_unknown_filesystem_type_rejected(self):
        self.assertFalse(ev(mountinfo="1 0 254:0 / / rw - btrfs /dev/vda rw\n")["ok"])
        self.assertFalse(ev(mountinfo="1 0 0:30 / / rw - tmpfs tmpfs rw\n", sstat=None, sysname=None)["ok"])

    def test_loop_or_network_block_device_rejected(self):
        for name in ("loop0", "nbd0", "rbd1"):
            r = ev(sysname=name)
            self.assertFalse(r["ok"], name)

    def test_bind_alias_rejected(self):
        r = ev(mountinfo="1 0 254:0 /srv/other / rw - ext4 /dev/vda rw\n")
        self.assertFalse(r["ok"])
        self.assertTrue(any("bind of sub-tree" in f for f in r["failures"]))

    def test_protected_root_alias_rejected(self):
        r = ev(mountinfo="1 0 254:0 / /mnt/user-data/x rw - ext4 /dev/vda rw\n", path="/mnt/user-data/x/run",
               ancestry=[{"path": "/mnt"}, {"path": "/mnt/user-data"}, {"path": "/mnt/user-data/x"}, {"path": "/mnt/user-data/x/run"}])
        self.assertFalse(r["ok"])
        self.assertTrue(any("protected" in f for f in r["failures"]))

    def test_symlink_in_ancestry_rejected(self):
        r = ev(ancestry=[{"path": "/tmp", "is_symlink": True}, {"path": PATH}])
        self.assertFalse(r["ok"])
        self.assertTrue(any("symlink" in f for f in r["failures"]))

    def test_missing_or_unknown_provenance_rejected(self):
        self.assertFalse(ev(mid=None)["ok"])
        self.assertFalse(ev(mid=99)["ok"])
        self.assertFalse(ev(sysname=None)["ok"])
        self.assertFalse(ev(sstat=None)["ok"])
        self.assertFalse(ev(sstat={"is_block": False, "st_rdev": DEV})["ok"])
        self.assertFalse(ev(ancestry=[{"path": "/tmp", "missing": True}])["ok"])
        self.assertFalse(ev(pstat=None)["ok"])

    def test_mount_change_detected(self):
        self.assertFalse(ev(pstat={**GOOD_STAT, "st_dev": os.makedev(254, 1)})["ok"])
        self.assertFalse(ev(sstat={"is_block": True, "st_rdev": os.makedev(8, 0)})["ok"])

    def test_nested_mount_and_read_only_and_ownership(self):
        self.assertFalse(ev(mountinfo=MI + f"2 1 0:40 / {PATH}/inner rw - tmpfs t rw\n")["ok"])
        self.assertFalse(ev(mountinfo="1 0 254:0 / / ro - ext4 /dev/vda ro\n")["ok"])
        self.assertFalse(ev(pstat={**GOOD_STAT, "st_uid": 1000})["ok"])
        self.assertFalse(ev(pstat={**GOOD_STAT, "st_mode": 0o40777})["ok"])
        self.assertTrue(ev(pstat={**GOOD_STAT, "st_mode": 0o41777}, root_owned=False)["ok"])

    def test_non_canonical_path_rejected(self):
        self.assertFalse(ev(path="/tmp/../tmp/orchestra-empire-harness")["ok"])
        self.assertFalse(ev(path="relative/path")["ok"])

    def test_malformed_mountinfo_is_controlled(self):
        r = pv.check(PATH, mountinfo_text="this is not mountinfo\n")
        self.assertFalse(r["ok"])
        self.assertTrue(any("malformed mountinfo" in f for f in r["failures"]))

    @unittest.skipUnless(os.path.isdir(RUN_BASE) and os.geteuid() == 0, "live run base not present (e.g. inside the sandbox)")
    def test_live_run_base_is_local_disposable_storage(self):
        r = pv.check(RUN_BASE, require_root_owned=True)
        self.assertTrue(r["ok"], r["failures"])
        self.assertIn(r["mount"]["fstype"], pv.LOCAL_FS_ALLOWLIST)


if __name__ == "__main__":
    unittest.main()
