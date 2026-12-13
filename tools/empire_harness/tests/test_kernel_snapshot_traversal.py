"""F01 regression tests (Stage 01B-2A-R1): descriptor-relative snapshot traversal, TOCTOU and the
snapshot-sourced test manifest.

STATUS: written in Stage 01B-2A-R1 and NOT EXECUTED in that stage (source-only directive). They use
disposable temporary directories only, need no privileges (the snapshot owner is the test user) and
never touch the real repository. An attacker-controlled directory is modelled with symlinks and
directory swaps injected through the readers' ``hook`` seam at exact points of the traversal.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

from empire_harness import kernel_bootstrap as kb, kernel_foundation as kf

SENTINEL = b"EXTERNAL-SENTINEL-MUST-NEVER-ENTER-THE-SNAPSHOT"
OWNER = (os.getuid(), os.getgid())


def _content(rel: str) -> bytes:
    if rel == kf.TEST_MANIFEST_REL:
        return json.dumps({"contract": "kernel-tests/1", "count": 1,
                           "tests": [{"nodeid": "tests/kernel/test_f01_config.py::test_x", "critical": True,
                                      "expected": "passed"}]}).encode()
    return f"# synthetic content of {rel}\n".encode()


def synthetic_reference(repo: str) -> dict:
    """A reference describing the synthetic repository exactly (modes as created under the current umask)."""
    import hashlib
    import stat
    files = {rel: {"sha256": hashlib.sha256(_content(rel)).hexdigest(), "size": len(_content(rel)),
                   "source_mode": oct(stat.S_IMODE(os.lstat(os.path.join(repo, rel)).st_mode))}
             for rel in kf.SNAPSHOT_ALLOWLIST}
    man = _content(kf.TEST_MANIFEST_REL)
    return {"KERNEL_REFERENCE_CONTRACT": "kernel-trust-reference/1", "KERNEL_TEST_MANIFEST_REL": kf.TEST_MANIFEST_REL,
            "KERNEL_TEST_MANIFEST_SHA256": hashlib.sha256(man).hexdigest(), "KERNEL_TEST_MANIFEST_SIZE": len(man),
            "KERNEL_TEST_COUNT": 1, "KERNEL_TEST_NODEIDS": ["tests/kernel/test_f01_config.py::test_x"],
            "KERNEL_LIVE_IDENTITY_TEST": "tests/kernel/test_f01_config.py::test_x",
            "KERNEL_SNAPSHOT_TREE_SHA256": kb.tree_digest(files), "KERNEL_SNAPSHOT_FILES": files}


class SnapshotTraversal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        base = os.path.realpath(self.tmp.name)
        self.repo = os.path.join(base, "repo")
        self.outside = os.path.join(base, "outside")
        self.dest = os.path.join(base, "dest")
        for rel in kf.SNAPSHOT_ALLOWLIST:
            p = os.path.join(self.repo, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as fh:
                fh.write(_content(rel))
        # attacker-controlled tree that mirrors the allowlisted layout with sentinel content
        for rel in kf.SNAPSHOT_ALLOWLIST:
            p = os.path.join(self.outside, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as fh:
                fh.write(SENTINEL)
        os.mkdir(self.dest, 0o700)
        # 01B-2B-R2: the Kernel inputs are pinned to the trusted reference. These traversal tests use synthetic
        # content, so the reference is replaced (test-only) by one describing the synthetic repository; the
        # traversal/TOCTOU assertions are unchanged. test_r2_synthetic_repo_rejected_by_the_real_reference shows that
        # the real (pinned) reference rejects this synthetic repository.
        self.ref = synthetic_reference(self.repo)
        patcher = mock.patch.object(kb, "kernel_trust_reference", return_value=self.ref)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        for root, dirs, files in os.walk(self.tmp.name):
            for n in dirs + files:
                p = os.path.join(root, n)
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
        self.tmp.cleanup()

    def _dest_bytes(self) -> list[bytes]:
        out = []
        for root, _d, files in os.walk(self.dest):
            for n in files:
                with open(os.path.join(root, n), "rb") as fh:
                    out.append(fh.read())
        return out

    def assert_sentinel_absent(self):
        self.assertFalse([b for b in self._dest_bytes() if SENTINEL in b], "external content entered the snapshot")

    # -------------------------------------------------------------------------------------- positive
    def test_valid_unchanged_allowlist_is_copied_and_verified(self):
        m = kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER)
        self.assertEqual(set(m["files"]), set(kf.SNAPSHOT_ALLOWLIST))
        self.assertEqual(m["tree_sha256"], kb.tree_digest(m["files"]))
        for rel, meta in m["files"].items():
            st = os.lstat(os.path.join(self.dest, rel))
            self.assertEqual(oct(st.st_mode & 0o777), "0o444", rel)
            self.assertEqual(meta["size"], len(_content(rel)))
        v = kf.verify_kernel_snapshot(self.dest, m)
        self.assertEqual(v["test_manifest"]["tests"][0]["nodeid"], "tests/kernel/test_f01_config.py::test_x")
        self.assertEqual(v["test_manifest_sha256"], m["files"][kf.TEST_MANIFEST_REL]["sha256"])
        self.assert_sentinel_absent()

    # ---------------------------------------------------------------------------------- symlinks
    def test_symlinked_intermediate_directory_is_rejected(self):
        victim = os.path.join(self.repo, "orchestra", "kernel", "bootstrap")
        os.rename(victim, victim + ".orig")
        os.symlink(os.path.join(self.outside, "orchestra", "kernel", "bootstrap"), victim)
        with self.assertRaises(kf.KernelBlocked):
            kf.check_inputs(self.repo)
        with self.assertRaises(kf.KernelBlocked):
            kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER)
        self.assert_sentinel_absent()

    def test_symlinked_top_level_directory_is_rejected(self):
        victim = os.path.join(self.repo, "orchestra")
        os.rename(victim, victim + ".orig")
        os.symlink(os.path.join(self.outside, "orchestra"), victim)
        with self.assertRaises(kf.KernelBlocked):
            kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER)
        self.assert_sentinel_absent()

    def test_symlinked_final_file_is_rejected(self):
        victim = os.path.join(self.repo, "orchestra", "kernel", "errors.py")
        os.unlink(victim)
        os.symlink(os.path.join(self.outside, "orchestra", "kernel", "errors.py"), victim)
        with self.assertRaises(kf.KernelBlocked):
            kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER)
        self.assert_sentinel_absent()

    def test_non_directory_parent_and_non_regular_final_are_rejected(self):
        d = os.path.join(self.repo, "orchestra", "kernel", "domain")
        os.rename(d, d + ".orig")
        with open(d, "wb") as fh:
            fh.write(SENTINEL)
        with self.assertRaises(kf.KernelBlocked):
            kf.check_inputs(self.repo)
        os.unlink(d)
        os.rename(d + ".orig", d)
        f = os.path.join(self.repo, "orchestra", "kernel", "domain", "ids.py")
        os.unlink(f)
        os.mkdir(f)          # a directory where a regular file is required
        with self.assertRaises(kf.KernelBlocked):
            kf.check_inputs(self.repo)

    def test_symlinked_repository_root_is_rejected(self):
        link = os.path.join(os.path.dirname(self.repo), "repo-link")
        os.symlink(self.outside, link)
        with self.assertRaises(kf.KernelBlocked):
            kf.check_inputs(link)

    # -------------------------------------------------------------------------------- traversal
    def test_traversal_outside_the_repository_root_is_rejected(self):
        for bad in ("../outside/orchestra/kernel/errors.py", "/etc/passwd", "orchestra/../../outside/x.py",
                    "orchestra//kernel/x.py", "orchestra/./kernel/x.py"):
            with mock.patch.object(kf, "SNAPSHOT_ALLOWLIST", kf.SNAPSHOT_ALLOWLIST + (bad,)):
                with self.assertRaises((kf.KernelBlocked, kb.TrustError), msg=bad):
                    kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER)
        self.assert_sentinel_absent()

    # -------------------------------------------------------------------------- TOCTOU (races)
    def _swap_dir_to_outside(self, rel_dir: str, use_symlink: bool):
        real = os.path.join(self.repo, rel_dir)
        os.rename(real, real + ".moved")
        if use_symlink:
            os.symlink(os.path.join(self.outside, rel_dir), real)
        else:
            os.mkdir(real)
            for n in os.listdir(os.path.join(self.outside, rel_dir)):
                src = os.path.join(self.outside, rel_dir, n)
                if os.path.isfile(src):
                    with open(src, "rb") as a, open(os.path.join(real, n), "wb") as b:
                        b.write(a.read())

    def test_parent_directory_replacement_during_read_is_detected(self):
        fired = []

        def hook(event, detail=None):
            if event == "file_opened" and detail == "config.py" and not fired:
                fired.append(1)
                self._swap_dir_to_outside("orchestra/kernel/bootstrap", use_symlink=False)
        with self.assertRaises(kf.KernelBlocked):
            kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER, hook=hook)
        self.assertTrue(fired)
        self.assert_sentinel_absent()

    def test_concurrent_directory_replacement_between_validation_and_open_is_rejected(self):
        fired = []

        def hook(event, detail=None):
            # the parent was opened and validated; replace it by a symlink before the final open
            if event == "before_file_open" and detail == "guards.py" and not fired:
                fired.append(1)
                self._swap_dir_to_outside("orchestra/kernel/infrastructure", use_symlink=True)
        with self.assertRaises(kf.KernelBlocked):
            kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER, hook=hook)
        self.assertTrue(fired)
        self.assert_sentinel_absent()

    def test_attacker_directory_cannot_redirect_reads_to_external_content(self):
        # whatever happens on disk after a component was pinned, bytes come only from pinned inodes,
        # and the post-read binding check refuses to report them as the repository's content
        root_fd = kb.open_dir_path(self.repo)
        try:
            def hook(event, detail=None):
                if event == "dir_opened" and detail == "kernel":
                    self._swap_dir_to_outside("orchestra/kernel", use_symlink=True)
            with self.assertRaises(kb.TrustError):
                kb.read_file_at(root_fd, "orchestra/kernel/errors.py", hook=hook)
        finally:
            os.close(root_fd)

    def test_concurrent_file_modification_during_read_is_detected(self):
        target = os.path.join(self.repo, "orchestra", "kernel", "runtime", "fakes.py")

        def hook(event, detail=None):
            if event == "file_opened" and detail == "fakes.py":
                with open(target, "ab") as fh:
                    fh.write(b"# appended during the read\n")
        with self.assertRaises(kf.KernelBlocked):
            kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER, hook=hook)

    # ------------------------------------------------------------------------------ destination
    def test_destination_symlink_injection_is_rejected(self):
        os.symlink(self.outside, os.path.join(self.dest, "orchestra"))
        with self.assertRaises(kf.KernelBlocked):  # destination not empty
            kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER)
        os.unlink(os.path.join(self.dest, "orchestra"))
        tree = kb.DestTree(self.dest, owner=OWNER)
        try:
            os.symlink(os.path.join(self.outside, "orchestra"), os.path.join(self.dest, "orchestra"))
            with self.assertRaises(kb.TrustError):
                tree.write("orchestra/kernel/errors.py", b"x")
        finally:
            tree.close()
        with open(os.path.join(self.outside, "orchestra", "kernel", "errors.py"), "rb") as fh:
            self.assertEqual(fh.read(), SENTINEL, "write followed the injected symlink")

    def test_destination_foreign_directory_injection_is_rejected(self):
        tree = kb.DestTree(self.dest, owner=OWNER)
        try:
            os.mkdir(os.path.join(self.dest, "orchestra"))   # not created by the writer
            with self.assertRaises(kb.TrustError):
                tree.write("orchestra/kernel/errors.py", b"x")
        finally:
            tree.close()

    # ------------------------------------------------------------------------------- manifest
    def test_manifest_modification_after_snapshot_creation_does_not_change_selection(self):
        m = kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER)
        with open(os.path.join(self.repo, kf.TEST_MANIFEST_REL), "wb") as fh:
            fh.write(json.dumps({"contract": "kernel-tests/1", "count": 0, "tests": []}).encode())
        v = kf.verify_kernel_snapshot(self.dest, m)
        self.assertEqual(v["test_manifest"]["count"], 1, "test selection must come from the snapshot")
        snap_manifest = os.path.join(self.dest, kf.TEST_MANIFEST_REL)
        os.chmod(snap_manifest, 0o600)
        with open(snap_manifest, "wb") as fh:
            fh.write(b'{"contract": "kernel-tests/1", "count": 0, "tests": []}')
        with self.assertRaises(kf.KernelBlocked):
            kf.verify_kernel_snapshot(self.dest, m)

    def test_extra_or_missing_snapshot_file_is_rejected(self):
        m = kf.copy_kernel_snapshot(self.repo, self.dest, owner=OWNER)
        extra = os.path.join(self.dest, "orchestra", "extra.py")
        with open(extra, "wb") as fh:
            fh.write(SENTINEL)
        with self.assertRaises(kf.KernelBlocked):
            kf.verify_kernel_snapshot(self.dest, m)
        os.unlink(extra)
        os.chmod(os.path.join(self.dest, "orchestra", "kernel"), 0o700)
        os.unlink(os.path.join(self.dest, "orchestra", "kernel", "errors.py"))
        with self.assertRaises(kf.KernelBlocked):
            kf.verify_kernel_snapshot(self.dest, m)

    def test_r2_synthetic_repo_rejected_by_the_real_reference(self):
        mock.patch.stopall()
        try:
            with self.assertRaises(kf.KernelBlocked) as cm:
                kf.check_inputs(self.repo)
            self.assertIn("trusted reference", str(cm.exception))
        finally:
            p = mock.patch.object(kb, "kernel_trust_reference", return_value=self.ref)
            p.start()
            self.addCleanup(p.stop)

    def test_allowlist_is_unchanged_and_excludes_legacy(self):
        self.assertEqual(len(kf.SNAPSHOT_ALLOWLIST), 28)
        self.assertNotIn("orchestra/__init__.py", kf.SNAPSHOT_ALLOWLIST)
        self.assertNotIn("tests/conftest.py", kf.SNAPSHOT_ALLOWLIST)
        self.assertIn(kf.TEST_MANIFEST_REL, kf.SNAPSHOT_ALLOWLIST)


if __name__ == "__main__":
    unittest.main()
