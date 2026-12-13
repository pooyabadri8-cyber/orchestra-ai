"""Stage 01B-2A-R3 regression tests: direct-wheel dependency view, archive safety, exact greenlet header
contract, kernel-deps-view/3 receipts, SQL identity expressions and the closed execution gate
(ADR-021; R2 tests D01-D26 are mapped in the evidence file regression_mapping.md).

STATUS: written in Stage 01B-2A-R3 and NOT EXECUTED in that stage (source-only directive: running pytest,
running the new extraction code, installing packages and executing downloaded code were prohibited). No
red/green result exists for any test in this file.

Levels (standard library only; disposable directories; no privileges, no network, no database, no
third-party import):
* artifact/archive level: ``SyntheticWheelhouse`` (synthetic wheels, synthetic lock and contract);
* view level: ``build_dependency_view`` into a fresh temporary destination;
* receipt level: synthetic kernel-foundation receipts judged by BOTH verifiers, with manifests derived from
  the REAL Architect lock.
IDs: S = SQL, A = artifact integrity, Z = archive safety, H = greenlet header, V = dependency view.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import io
import os
import re
import stat
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

from empire_harness import evidence, independent_verifier as iv, kernel_bootstrap as kb, kernel_foundation as kf
from empire_harness import kernel_pg
from empire_harness.tests import kernel_lock_fixtures as klf
from empire_harness.tests.contract_v5 import CONTRACT
from empire_harness.tests.kernel_lock_fixtures import Member
from empire_harness.tests.test_kernel_foundation_contract import _KernelBase

OWNER = (os.getuid(), os.getgid())
REPO = os.path.dirname(os.path.dirname(klf.HARNESS_DIR))
REJECTED = (kf.KernelBlocked, kb.TrustError)


class _Wheels(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.base = os.path.realpath(self.tmp.name)
        self.wh = klf.SyntheticWheelhouse()

    def tearDown(self):
        for root, dirs, files in os.walk(self.base):
            for n in dirs + files:
                p = os.path.join(root, n)
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
        self.tmp.cleanup()

    def load(self, wheel_mut=None, outer_mut=None, pin="mutated", hook=kb._noop):
        outer, raw, _lock, contract = self.wh.build(wheel_mut, outer_mut, pin)
        sub = os.path.join(self.base, f"in{len(os.listdir(self.base))}")
        os.mkdir(sub, 0o755)
        d = klf.install_input(sub, outer)
        lock = kb.load_kernel_lock(raw, contract=contract)
        return kf.load_verified_wheelhouse(lock, input_dir=d, contract=contract, owner_uid=os.getuid(), hook=hook), contract

    def rejected(self, label, **kw):
        with self.assertRaises(REJECTED, msg=label):
            self.load(**kw)

    def dest(self):
        p = os.path.join(self.base, f"view{len(os.listdir(self.base))}")
        os.mkdir(p, 0o755)
        return p


def _replace(ms, name, data):
    for m in ms:
        if m.name == name:
            m.data = data
    return ms


def _rehash(ms, record_path):
    rec = [m for m in ms if m.name == record_path][0]
    rec.data = klf.record_text([m for m in ms if m is not rec], record_path)


# ============================================================================ S: SQL identity (static)
class S_IdentitySql(unittest.TestCase):
    def test_s01_kernel_pg_whoami_uses_session_user_special_expression(self):
        sql = kernel_pg.KERNEL_WHOAMI
        self.assertIn("SESSION_USER::text,", sql)
        self.assertNotIn("session_user()", sql.lower())
        self.assertNotIn("pg_catalog.session_user", sql.lower())
        self.assertIn("SECURITY DEFINER", sql)
        self.assertIn("SET search_path = pg_catalog, pg_temp", sql)

    def test_s02_guard_identity_sql_uses_current_user_special_expression(self):
        with open(os.path.join(REPO, "orchestra", "kernel", "infrastructure", "guards.py")) as fh:
            src = fh.read()
        node = [n for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "IDENTITY_SQL"][0]
        sql = ast.literal_eval(node.value)
        self.assertIn("CURRENT_USER::text AS current_user_name", sql)
        self.assertIn("AS identity", sql)
        self.assertNotIn("pg_catalog.current_user", sql.lower())

    def test_s03_identity_tests_registered_in_the_kernel_manifest(self):
        with open(os.path.join(REPO, "tests", "kernel", "MANIFEST.json")) as fh:
            ids = {t["nodeid"] for t in __import__("json").load(fh)["tests"]}
        f = "tests/kernel/test_f02_identity_guard.py::"
        for t in ("test_identity_sql_uses_sql_special_identity_expressions",
                  "test_session_identity_and_effective_role_stay_distinct_after_set_role",
                  "test_wrong_effective_role_or_session_identity_is_rejected_without_mutation",
                  "test_failed_identity_validation_prevents_mutation_on_the_same_connection",
                  "test_live_identity_expressions_report_session_and_effective_role"):
            self.assertIn(f + t, ids)


# ============================================================================ A: artifact integrity
class A_ArtifactIntegrity(_Wheels):
    def test_a01_correct_wheelhouse_is_accepted(self):
        v, contract = self.load()
        self.assertEqual(set(v["payload"]), set(kb.lock_payload(v["lock"])))
        self.assertEqual(v["tree_sha256"], contract["payload_tree_sha256"])
        self.assertEqual(v["source"]["type"], "direct-wheel")
        self.assertEqual(len(v["distributions"]["greenlet"]["excluded"]), 1)
        self.assertNotIn(klf.HEADER_PATH, v["payload"])

    def test_a02_wrong_wheelhouse_digest(self):
        self.rejected("A02", outer_mut=lambda ms: ms.append(Member("orchestra-kernel-wheelhouse-r2/extra.txt", b"x")),
                      pin="pristine")

    def test_a03_missing_wheel(self):
        self.rejected("A03", outer_mut=lambda ms: ms.pop())

    def test_a04_additional_wheel(self):
        self.rejected("A04", outer_mut=lambda ms: ms.append(Member(klf.WHEEL_DIR + "evil-1.0-py3-none-any.whl", b"PK")))
        self.rejected("A04 elsewhere", outer_mut=lambda ms: ms.append(Member("orchestra-kernel-wheelhouse-r2/x.whl", b"PK")))

    def test_a05_wrong_wheel_digest(self):
        self.rejected("A05", wheel_mut={"alpha": lambda ms, rp: _replace(ms, "alpha/mod.py", b"X = 3\n")}, pin="pristine")

    def test_a06_wrong_platform_tag(self):
        spec = copy.deepcopy(klf.SYNTHETIC)
        spec["greenlet"] = ("3.5.6", "cp312-cp312-manylinux_2_28_x86_64", ["cp312-cp312-manylinux_2_28_x86_64"], "false",
                            spec["greenlet"][4])
        self.wh = klf.SyntheticWheelhouse(spec)
        self.rejected("A06 filename tag")
        self.wh = klf.SyntheticWheelhouse()
        di = self.wh.dist_info("alpha")
        self.rejected("A06 WHEEL tag", wheel_mut={"alpha": lambda ms, rp: (
            _replace(ms, f"{di}/WHEEL", b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py2-none-any\n"), _rehash(ms, rp))})

    def test_a07_incorrect_metadata(self):
        di = self.wh.dist_info("alpha")
        self.rejected("A07", wheel_mut={"alpha": lambda ms, rp: (
            _replace(ms, f"{di}/METADATA", b"Metadata-Version: 2.1\nName: alpha\nVersion: 9.9\n\n"), _rehash(ms, rp))})

    def test_a08_incorrect_record_digest(self):
        def m(ms, rp):
            rec = [x for x in ms if x.name == rp][0]
            rec.data = rec.data.replace(klf.rec_hash(b"X = 2\n").encode(), klf.rec_hash(b"other").encode())
        self.rejected("A08", wheel_mut={"alpha": m})

    def test_a09_duplicate_record_rows(self):
        def m(ms, rp):
            rec = [x for x in ms if x.name == rp][0]
            rec.data = rec.data + f"alpha/mod.py,{klf.rec_hash(b'X = 2')},6\n".encode()
        self.rejected("A09", wheel_mut={"alpha": m})

    def test_a10_missing_record_entries(self):
        def m(ms, rp):
            rec = [x for x in ms if x.name == rp][0]
            rec.data = b"\n".join(ln for ln in rec.data.split(b"\n") if not ln.startswith(b"alpha/mod.py,"))
        self.rejected("A10", wheel_mut={"alpha": m})

    def test_a11_modified_payload_with_recomputed_record(self):
        mut = {"alpha": lambda ms, rp: (_replace(ms, "alpha/mod.py", b"X = 'evil'\n"), _rehash(ms, rp))}
        self.rejected("A11 reviewed reference unchanged", wheel_mut=mut, pin="pristine")
        outer, raw, lock, contract = self.wh.build(mut, pin="mutated")
        _o, _r, _l, pristine = self.wh.build(pin="pristine")
        with self.assertRaises(REJECTED):      # attacker re-derives the lock; the fixed contract still differs
            kb.load_kernel_lock(raw, contract=dict(pristine, lock_sha256=contract["lock_sha256"]))


# ============================================================================ Z: archive safety
class Z_ArchiveSafety(_Wheels):
    def test_z01_absolute_member_path(self):
        self.rejected("Z01 outer", outer_mut=lambda ms: ms.append(Member("/etc/evil.txt", b"x")))
        self.rejected("Z01 wheel", wheel_mut={"alpha": lambda ms, rp: ms.append(Member("/abs.py", b"x"))})

    def test_z02_traversal_member_path(self):
        self.rejected("Z02 outer", outer_mut=lambda ms: ms.append(Member("orchestra-kernel-wheelhouse-r2/../x.txt", b"x")))
        self.rejected("Z02 wheel", wheel_mut={"alpha": lambda ms, rp: ms.append(Member("alpha/../../x.py", b"x"))})
        with self.assertRaises(kf.KernelBlocked):
            kf.safe_member_name("a\\b.py")

    def test_z03_duplicate_normalized_member_path(self):
        self.rejected("Z03 case-fold", wheel_mut={"alpha": lambda ms, rp: ms.append(Member("alpha/MOD.py", b"x"))})
        self.rejected("Z03 NFD", wheel_mut={"alpha": lambda ms, rp: ms.append(Member("alpha/café.py", b"x"))})

    def test_z04_symlink_member(self):
        self.rejected("Z04", wheel_mut={"alpha": lambda ms, rp: setattr(ms[0], "mode", stat.S_IFLNK | 0o777)})

    def test_z05_non_regular_member(self):
        self.rejected("Z05", wheel_mut={"alpha": lambda ms, rp: setattr(ms[0], "mode", stat.S_IFIFO | 0o644)})
        self.rejected("Z05 outer", outer_mut=lambda ms: setattr(ms[-1], "mode", stat.S_IFCHR | 0o644))

    def test_z06_encrypted_member(self):
        # 01B-2B-R1 (F02): the encryption bit is set in the SERIALIZED local and central headers after writing
        # (zipfile.writestr resets ZipInfo.flag_bits). The member carries no encrypted payload: the test proves
        # that an archive DECLARING an encrypted member is refused, which is the policy under test.
        seen = {}

        def mut(ms, _rp):
            ms[0].flag_bits = 0x1
            seen["name"] = ms[0].name
        wheel, _ms = self.wh.wheel("alpha", mut)
        self.assertEqual(klf.serialized_flags(wheel)[seen["name"]][0] & 1, 1, "local header lacks the encryption bit")
        self.assertEqual(klf.serialized_flags(wheel)[seen["name"]][1] & 1, 1, "central header lacks the encryption bit")
        with zipfile.ZipFile(io.BytesIO(wheel)) as z:   # reopened: zipfile sees the declared encryption
            self.assertEqual(z.getinfo(seen["name"]).flag_bits & 1, 1)
        with self.assertRaises(REJECTED, msg="Z06") as cm:
            self.load(wheel_mut={"alpha": mut})
        self.assertIn("encrypted member", str(cm.exception))

    def test_z07_oversized_member(self):
        with mock.patch.dict(kf.ARCHIVE_LIMITS, {"member_bytes": 8}):
            self.rejected("Z07")
        with mock.patch.dict(kf.ARCHIVE_LIMITS, {"outer_member_bytes": 8}):
            self.rejected("Z07 outer")

    def test_z08_excessive_cumulative_decompression(self):
        with mock.patch.dict(kf.ARCHIVE_LIMITS, {"decompressed_total": 512}):
            self.rejected("Z08")

    def test_z09_archive_replacement_after_verification(self):
        def hook(event, _arg):
            if event == "after_read":
                p = os.path.join(self.base, [d for d in os.listdir(self.base) if d.startswith("in")][-1],
                                 "wheelhouse-input", kb.KERNEL_WHEELHOUSE_NAME)
                os.rename(p, p + ".old")
                with open(p, "wb") as fh:
                    fh.write(b"PK-substituted")
        self.rejected("Z09", hook=hook)
        v, _contract = self.load()
        calls = []
        real = kb.read_file_at
        with mock.patch.object(kb, "read_file_at", lambda fd, rel, **k: (calls.append(rel), real(fd, rel, **k))[1]):
            kf.build_dependency_view(v, self.dest(), owner=OWNER)
        self.assertNotIn(kb.KERNEL_WHEELHOUSE_NAME, calls, "the archive path was reopened after verification")

    def test_z10_symlinked_or_writable_input(self):
        outer, raw, _l, contract = self.wh.build()
        d = klf.install_input(self.base, outer)
        lock = kb.load_kernel_lock(raw, contract=contract)
        link = os.path.join(self.base, "link-input")
        os.symlink(d, link)
        with self.assertRaises(kf.KernelBlocked):
            kf.load_verified_wheelhouse(lock, input_dir=link, contract=contract, owner_uid=os.getuid())
        os.chmod(d, 0o777)
        with self.assertRaises(kf.KernelBlocked):
            kf.load_verified_wheelhouse(lock, input_dir=d, contract=contract, owner_uid=os.getuid())


# ============================================================================ Z-F: fixture effectiveness (01B-2B-R1, F02)
class Z_FixtureEffectiveness(_Wheels):
    """Every adversarial ZIP fixture must demonstrably contain, in its serialized bytes, the condition it
    claims to test; and the encrypted-member policy is exercised on the validator directly."""

    LIMITS = dict(max_members=64, max_member_bytes=1 << 20, max_total=1 << 22, label="fixture.zip")

    def archive(self, **member_kw):
        return klf.zip_bytes([klf.Member("pkg/a.py", b"A = 1\n", **member_kw), klf.Member("pkg/b.py", b"B = 2\n")])

    def test_zf01_unencrypted_control_accepted(self):
        data = self.archive()
        self.assertEqual(klf.serialized_flags(data)["pkg/a.py"][0] & 1, 0)
        self.assertEqual(klf.serialized_flags(data)["pkg/a.py"][1] & 1, 0)
        z, files = kf.zip_index(data, **self.LIMITS)
        self.assertEqual(sorted(files), ["pkg/a.py", "pkg/b.py"])
        self.assertEqual(kf.read_member(z, files["pkg/a.py"], limit=1 << 20, budget=[0]), b"A = 1\n")
        v, _c = self.load()   # the unmutated synthetic wheelhouse is accepted end to end
        self.assertEqual(sorted(v["distributions"]), ["alpha", "greenlet", "single"])

    def test_zf02_encryption_flag_present_rejected_for_encryption(self):
        data = self.archive(flag_bits=0x1)
        self.assertEqual(klf.serialized_flags(data)["pkg/a.py"], (klf.serialized_flags(data)["pkg/a.py"][0] | 1,
                                                                  klf.serialized_flags(data)["pkg/a.py"][1] | 1))
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            self.assertTrue(z.getinfo("pkg/a.py").flag_bits & 1)
        with self.assertRaises(kf.KernelBlocked) as cm:
            kf.zip_index(data, **self.LIMITS)
        self.assertIn("encrypted member 'pkg/a.py'", str(cm.exception))
        with self.assertRaises(kf.KernelBlocked):   # strong-encryption bit (0x40) is refused as well
            kf.zip_index(self.archive(flag_bits=0x40), **self.LIMITS)

    def test_zf03_contradictory_local_and_central_flags_rejected(self):
        for kw, where in (({"local_flag_bits": 0x1}, "local only"), ({"central_flag_bits": 0x1}, "central only")):
            with self.subTest(where):
                data = self.archive(**kw)
                lb, cb = klf.serialized_flags(data)["pkg/a.py"]
                self.assertNotEqual(lb & 1, cb & 1, "fixture did not produce contradictory headers")
                with self.assertRaises(kf.KernelBlocked):
                    z, files = kf.zip_index(data, **self.LIMITS)
                    for info in files.values():
                        kf.read_member(z, info, limit=1 << 20, budget=[0])

    def test_zf04_malformed_header_rejected(self):
        data = bytearray(self.archive())
        _n, _c, lpos = klf.central_records(bytes(data))[0]
        data[lpos:lpos + 4] = b"PK\x05\x06"   # destroy the first local header signature
        self.assertNotEqual(bytes(data[lpos:lpos + 4]), klf.LOCAL_SIG)
        with self.assertRaises(kf.KernelBlocked):
            z, files = kf.zip_index(bytes(data), **self.LIMITS)
            for info in files.values():
                kf.read_member(z, info, limit=1 << 20, budget=[0])
        with self.assertRaises(kf.KernelBlocked):
            kf.zip_index(b"PK\x03\x04 not an archive", **self.LIMITS)

    def test_zf05_fixture_construction_failure_is_loud(self):
        with self.assertRaises(klf.FixtureError):
            klf.set_serialized_flags(self.archive(), {"pkg/missing.py": (1, 1)})
        broken = bytearray(self.archive())
        _n, cpos, _l = klf.central_records(bytes(broken))[0]
        broken[cpos:cpos + 4] = b"XXXX"   # the central record the helper must walk is gone
        with self.assertRaises((klf.FixtureError, zipfile.BadZipFile)):
            klf.central_records(bytes(broken))

    def test_zf06_other_adversarial_fixtures_are_serialized(self):
        """Audit of the Z01-Z05 fixtures: the targeted name, file type or attribute is in the bytes."""
        def names(data):
            return [n for n, _c, _l in klf.central_records(data)]

        def attr(data, name):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                i = z.getinfo(name)
                return i.external_attr >> 16, i.create_system
        cases = {
            "Z01": (lambda ms, rp: ms.append(Member("/abs.py", b"x")), lambda d: "/abs.py" in names(d)),
            "Z02": (lambda ms, rp: ms.append(Member("alpha/../../x.py", b"x")), lambda d: "alpha/../../x.py" in names(d)),
            "Z03": (lambda ms, rp: ms.append(Member("alpha/MOD.py", b"x")), lambda d: {"alpha/MOD.py", "alpha/mod.py"} <= set(names(d))),
            "Z03-NFD": (lambda ms, rp: ms.append(Member("alpha/cafe\u0301.py", b"x")), lambda d: "alpha/cafe\u0301.py" in names(d)),
            "Z04": (lambda ms, rp: setattr(ms[0], "mode", stat.S_IFLNK | 0o777),
                    lambda d: stat.S_ISLNK(attr(d, "alpha/__init__.py")[0]) and attr(d, "alpha/__init__.py")[1] == 3),
            "Z05": (lambda ms, rp: setattr(ms[0], "mode", stat.S_IFIFO | 0o644),
                    lambda d: stat.S_ISFIFO(attr(d, "alpha/__init__.py")[0])),
        }
        for label, (mut, present) in cases.items():
            with self.subTest(label):
                data, _ms = self.wh.wheel("alpha", mut)
                self.assertTrue(present(data), f"{label}: the targeted condition is not in the serialized archive")
                self.rejected(label, wheel_mut={"alpha": mut})


# ============================================================================ H: greenlet header
class H_GreenletHeader(_Wheels):
    def test_h01_exact_legitimate_header(self):
        v, contract = self.load()
        ex = v["distributions"]["greenlet"]["excluded"]
        self.assertEqual(ex, [{"category": "excluded_data", "path": klf.HEADER_PATH, "scheme": "headers",
                               "sha256": contract["header"]["sha256"], "size": contract["header"]["size"],
                               "record_row": contract["header"]["record_row"], "record_row_count": 1, "in_view": False}])
        for n in ("alpha", "single"):
            self.assertEqual(v["distributions"][n]["excluded"], [])
        h = kb.GREENLET_HEADER
        self.assertEqual((h["sha256"], h["size"], h["record_row"]),
                         ("b33e69611490a9e7603add80320c4b65d4e33bea9caff24cbe0884251f48009f", 4755,
                          "greenlet-3.5.6.data/headers/greenlet.h,sha256=sz5pYRSQqedgOt2AMgxLZdTjO-qcr_JMvgiEJR9IAJ8,4755"))
        self.assertEqual(iv.KF_HEADER_ROW, h["record_row"])

    def test_h02_missing_header(self):
        self.rejected("H02", wheel_mut={"greenlet": lambda ms, rp: (ms.remove([m for m in ms if m.name == klf.HEADER_PATH][0]),
                                                                     _rehash(ms, rp))})

    def test_h03_missing_header_record_row(self):
        def m(ms, rp):
            rec = [x for x in ms if x.name == rp][0]
            rec.data = b"\n".join(ln for ln in rec.data.split(b"\n") if not ln.startswith(klf.HEADER_PATH.encode()))
        self.rejected("H03", wheel_mut={"greenlet": m})

    def test_h04_duplicate_header_record_row(self):
        def m(ms, rp):
            rec = [x for x in ms if x.name == rp][0]
            rec.data = rec.data + f"{klf.HEADER_PATH},{klf.rec_hash(klf.HEADER_BYTES)},{len(klf.HEADER_BYTES)}\n".encode()
        self.rejected("H04", wheel_mut={"greenlet": m})

    def test_h05_incorrect_header_digest_or_size(self):
        evil = klf.HEADER_BYTES + b"/* evil */\n"
        self.rejected("H05 recomputed RECORD", wheel_mut={"greenlet": lambda ms, rp: (_replace(ms, klf.HEADER_PATH, evil),
                                                                                      _rehash(ms, rp))})
        _o, raw, _l, contract = self.wh.build()
        h = dict(contract["header"], size=contract["header"]["size"] + 1)
        with self.assertRaises(REJECTED):
            kb.load_kernel_lock(raw, contract=dict(contract, header=h))

    def test_h06_missing_exclusion_in_receipt(self):
        _raw, lock = klf.real_lock()
        m = klf.real_manifest()
        m["distributions"]["greenlet"]["excluded"] = []
        self.assertTrue(kb.dependency_manifest_problems(m, lock))
        self.assertTrue(iv._kf_deps_findings(m, lock))

    def test_h07_duplicate_exclusion_in_receipt(self):
        _raw, lock = klf.real_lock()
        m = klf.real_manifest()
        m["distributions"]["greenlet"]["excluded"] *= 2
        self.assertTrue(kb.dependency_manifest_problems(m, lock))
        self.assertTrue(iv._kf_deps_findings(m, lock))
        m = klf.real_manifest()
        m["distributions"]["pytest"]["excluded"] = list(klf.real_manifest()["distributions"]["greenlet"]["excluded"])
        self.assertTrue(kb.dependency_manifest_problems(m, lock))
        self.assertTrue(iv._kf_deps_findings(m, lock))
        m = klf.real_manifest()
        m["distributions"]["greenlet"]["excluded"][0]["record_row_count"] = 2
        self.assertTrue(kb.dependency_manifest_problems(m, lock))
        self.assertTrue(iv._kf_deps_findings(m, lock))

    def test_h08_header_incorrectly_admitted_into_view(self):
        _raw, lock = klf.real_lock()
        m = klf.real_manifest()
        m["distributions"]["greenlet"]["payload"][kb.GREENLET_HEADER["archive_path"]] = {"sha256": kb.GREENLET_HEADER["sha256"],
                                                                                         "size": kb.GREENLET_HEADER["size"]}
        klf.finish_manifest(m)
        self.assertTrue(kb.dependency_manifest_problems(m, lock))
        self.assertTrue(iv._kf_deps_findings(m, lock))
        v, _c = self.load()
        d = self.dest()
        kf.build_dependency_view(v, d, owner=OWNER)
        self.assertFalse(os.path.exists(os.path.join(d, "greenlet-3.5.6.data")))
        self.assertTrue(kb.top_level_violations({"greenlet-3.5.6.data": "greenlet"}))


# ============================================================================ V: dependency view
class V_DependencyView(_Wheels):
    def test_v01_exact_payload_inventory(self):
        v, contract = self.load()
        d = self.dest()
        m = kf.build_dependency_view(v, d, owner=OWNER)
        files = sorted(os.path.relpath(os.path.join(r, n), d) for r, _x, fs in os.walk(d) for n in fs)
        self.assertEqual(files, sorted(v["payload"]))
        self.assertEqual(m["count"], contract["payload_count"])
        self.assertFalse([f for f in files if f.endswith(("/RECORD", ".pyc", ".pth", ".h")) and f != "greenlet/greenlet.h"])
        for f in files:
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(d, f)).st_mode), 0o444, f)
        fd = kb.open_dir_path(d)
        try:
            self.assertEqual(kb.verify_dependency_view(fd, m, v["lock"], contract=contract)["tree_sha256"], m["tree_sha256"])
        finally:
            os.close(fd)
        self.assertEqual(kb.KERNEL_PAYLOAD_COUNT, 1101)
        self.assertEqual(len(kb.lock_payload(klf.real_lock()[1])), 1101)

    def test_v02_missing_payload(self):
        self.rejected("V02 wheel", wheel_mut={"alpha": lambda ms, rp: (ms.remove([m for m in ms if m.name == "alpha/mod.py"][0]),
                                                                       _rehash(ms, rp))}, pin="pristine")
        _raw, lock = klf.real_lock()
        m = klf.real_manifest()
        del m["distributions"]["Mako"]["payload"][sorted(m["distributions"]["Mako"]["payload"])[0]]
        klf.finish_manifest(m)
        self.assertTrue(kb.dependency_manifest_problems(m, lock))
        self.assertTrue(iv._kf_deps_findings(m, lock))

    def test_v03_unexpected_payload(self):
        self.rejected("V03", wheel_mut={"alpha": lambda ms, rp: (ms.append(Member("alpha/extra.py", b"E = 1\n")),
                                                                 _rehash(ms, rp))}, pin="pristine")
        _raw, lock = klf.real_lock()
        m = klf.real_manifest()
        m["distributions"]["Mako"]["payload"]["mako/evil.py"] = {"sha256": "3" * 64, "size": 1}
        klf.finish_manifest(m)
        self.assertTrue(kb.dependency_manifest_problems(m, lock))
        self.assertTrue(iv._kf_deps_findings(m, lock))

    def test_v04_namespace_collision(self):
        self.rejected("V04 stdlib shadow", wheel_mut={"alpha": lambda ms, rp: (ms.append(Member("json.py", b"x")), _rehash(ms, rp))})
        self.rejected("V04 kernel namespace",
                      wheel_mut={"alpha": lambda ms, rp: (ms.append(Member("orchestra/__init__.py", b"x")), _rehash(ms, rp))})
        self.rejected("V04 cross-distribution",
                      wheel_mut={"single": lambda ms, rp: (ms.append(Member("alpha/__init__.py", b"y")), _rehash(ms, rp))})

    def test_v05_startup_hook_injection(self):
        for rel in ("alpha/evil.pth", "sitecustomize.py", "alpha-1.0.data/purelib/evil.pth"):
            with self.subTest(rel):
                self.rejected(f"V05 {rel}", wheel_mut={"alpha": lambda ms, rp, r=rel: (ms.append(Member(r, b"import os\n")),
                                                                                    _rehash(ms, rp))})

    def test_v06_existing_destination_collision(self):
        v, _c = self.load()
        d = self.dest()
        with open(os.path.join(d, "preexisting"), "w") as fh:
            fh.write("x")
        with self.assertRaises(kf.KernelBlocked):
            kf.build_dependency_view(v, d, owner=OWNER)

    def test_v07_destination_symlink_substitution(self):
        v, _c = self.load()
        real = self.dest()
        link = os.path.join(self.base, "view-link")
        os.symlink(real, link)
        with self.assertRaises(kf.KernelBlocked):
            kf.build_dependency_view(v, link, owner=OWNER)

    def test_v08_no_ambient_site_fallback(self):
        self.assertFalse(hasattr(kf, "SITE_DIRS"))
        for f in ("kernel_foundation.py", "launcher.py"):
            with open(os.path.join(klf.HARNESS_DIR, f)) as fh:
                src = fh.read()
            self.assertNotIn("/usr/local/lib/python3.13/site-packages", src, f)
            self.assertNotIn("SITE_DIRS", src, f)
        with self.assertRaises(kf.KernelBlocked):
            kf.load_verified_wheelhouse(klf.real_lock()[1], input_dir=os.path.join(self.base, "absent"), owner_uid=os.getuid())

    def test_v09_no_package_import_before_verification(self):
        before = set(sys.modules)
        self.load()
        self.assertFalse({"alpha", "single", "greenlet"} & (set(sys.modules) - before))
        with open(os.path.join(klf.HARNESS_DIR, "probes", "kernel_foundation_probe.py")) as fh:
            src = fh.read()
        order = [src.index(s) for s in ("sys.meta_path.insert(0, gate)", "kb.verify_tree(", "kb.load_kernel_lock(",
                                         "kb.view_mount_problems(", "kb.verify_dependency_view(", "gate.open(", "import pytest")]
        self.assertEqual(order, sorted(order))

    def test_v10_fixed_lock_substitution(self):
        raw, _lock = klf.real_lock()
        with self.assertRaises(kb.TrustError):
            kb.load_kernel_lock(raw.replace(b'"2.0.59"', b'"2.0.58"', 1))

    def test_v14_mount_check_reports_writable_view(self):
        d = self.dest()
        fd = kb.open_dir_path(d)
        try:
            self.assertTrue(kb.view_mount_problems(fd, fd))     # a writable temp dir is NOT a read-only mount
        finally:
            os.close(fd)


class V_Receipts(_KernelBase):
    def deps_mut(self, fn):
        def m(ctx):
            fn(ctx["deps"])
            klf.finish_manifest(ctx["deps"])
            ctx["probe"]["dependency_tree_sha256"] = ctx["deps"]["tree_sha256"]
        return m

    def test_v00_positive_control_both_verifiers(self):
        _raw, lock = klf.real_lock()
        self.assertEqual(kb.dependency_manifest_problems(klf.real_manifest(), lock), [])
        self.assertEqual(iv._kf_deps_findings(klf.real_manifest(), lock), [])
        rep, a = self.verdicts(self.write())
        self.assertEqual(rep["errors"], [])
        self.assertEqual(a["errors"], [])

    def test_v10_fixed_lock_substitution_in_receipt(self):
        self.assert_both_reject(self.write(self.deps_mut(lambda d: d["lock"].update(sha256="0" * 64))), "V10 manifest")
        self.assert_both_reject(self.write(lambda c: c["section"].update(dependency_lock_sha256="0" * 64)), "V10 section")
        self.assert_both_reject(self.write(self.deps_mut(lambda d: d["source"].update(wheelhouse_sha256="0" * 64))), "V10 wheelhouse")
        self.assert_both_reject(self.write(lambda c: c["probe"].update(dependency_wheelhouse_sha256="0" * 64)), "V10 probe")
        self.assert_both_reject(self.write(self.deps_mut(lambda d: d["source"].update(type="installed-site"))), "V10 source type")

    def test_v11_fully_rehashed_contradictory_receipt(self):
        def fn(d):
            for rel, e in d["distributions"]["SQLAlchemy"]["payload"].items():
                if rel.endswith(".so"):
                    e.update(sha256="4" * 64)
            d["distributions"]["alembic"].update(version="1.19.0")
        self.assert_both_reject(self.write(self.deps_mut(fn)), "V11")
        self.assert_both_reject(self.write(self.deps_mut(lambda d: d["distributions"]["psycopg"].update(
            wheel_record_sha256="5" * 64))), "V11 RECORD identity")
        self.assert_both_reject(self.write(self.deps_mut(lambda d: d["view"].update(file_mode="0644"))), "V11 mode claim")
        self.assert_both_reject(self.write(self.deps_mut(lambda d: d["distributions"]["Mako"].update(approved_version="1.4.3"))),
                                "V11 unknown key")

    def test_v11_duplicate_json_keys_in_manifest(self):
        def files_mut(f):
            raw = f["files/kernel_dependency_manifest.json"]
            f["files/kernel_dependency_manifest.json"] = raw[:-1] + ', "count": 1101}'
        self.assert_both_reject(self.write(files_mut=files_mut), "V11 duplicate key")

    def test_v12_producer_and_independent_contract_drift(self):
        raw, lock = klf.real_lock()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), kb.KERNEL_LOCK_SHA256)
        pairs = ((kb.KERNEL_LOCK_SHA256, iv.KF_LOCK_SHA256), (kb.KERNEL_WHEELHOUSE_SHA256, iv.KF_WHEELHOUSE_SHA256),
                 (kb.KERNEL_WHEELHOUSE_SIZE, iv.KF_WHEELHOUSE_SIZE), (kb.KERNEL_WHEELHOUSE_NAME, iv.KF_WHEELHOUSE_NAME),
                 (kb.KERNEL_WHEELHOUSE_WHEEL_DIR, iv.KF_WHEEL_DIR), (kb.KERNEL_PAYLOAD_TREE_SHA256, iv.KF_PAYLOAD_TREE_SHA256),
                 (kb.KERNEL_PAYLOAD_COUNT, iv.KF_PAYLOAD_COUNT), (kb.DEPS_VIEW_CONTRACT, iv.KF_DEPS_CONTRACT),
                 (kb.KERNEL_LOCK_REL, "/".join(iv.KF_LOCK_REL)), (kb.GREENLET_HEADER["record_row"], iv.KF_HEADER_ROW))
        for a, b in pairs:
            self.assertEqual(a, b)
        for n, (ver, _fname, wsha) in kb.KERNEL_WHEELS.items():
            self.assertEqual((ver, wsha, tuple(sorted(kb.IMPORT_NAMES[n]))), iv.KF_WHEELS[n])
        self.assertEqual(kb.load_kernel_lock(raw), lock)
        self.assertEqual(iv._kf_lock()[0], lock)
        dc = CONTRACT["kernel_mode"]["dependency_contract"]
        self.assertEqual((dc["manifest"], dc["source"], dc["wheelhouse_sha256"], dc["wheelhouse_size"]),
                         (kb.DEPS_VIEW_CONTRACT, kb.DEPS_SOURCE_TYPE, kb.KERNEL_WHEELHOUSE_SHA256, kb.KERNEL_WHEELHOUSE_SIZE))
        self.assertIs(dc["execution_authorized"], kf.KERNEL_RUNTIME_AUTHORIZED)
        self.assertEqual(CONTRACT["kernel_mode"]["producer_versions"], ["0.5.5", kf.MODE_HARNESS_VERSION])
        self.assertEqual(CONTRACT["kernel_mode"]["current_producer"], kf.MODE_HARNESS_VERSION)
        with open(os.path.join(klf.HARNESS_DIR, "kernel_lock", "requirements-kernel-candidate.txt")) as fh:
            pins = {m.group(1): (m.group(2), m.group(3)) for m in
                    re.finditer(r"^([A-Za-z0-9_.-]+)==(\S+) --hash=sha256:([0-9a-f]{64})$", fh.read(), re.M)}
        self.assertEqual(pins, {n: (w[0], w[2]) for n, w in kb.KERNEL_WHEELS.items()})
        with open(os.path.join(klf.HARNESS_DIR, "independent_verifier.py")) as fh:
            tree = ast.parse(fh.read())
        imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {
            n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        self.assertFalse([m for m in imported if "empire_harness" in m or "kernel_" in m], imported)

    def test_v12_missing_trusted_contract(self):
        with mock.patch.object(kb, "KERNEL_LOCK_REL", "kernel_lock/absent.json"):
            with self.assertRaises(kf.KernelBlocked):
                kf.read_kernel_lock()
        p = self.write()
        with mock.patch.object(iv, "KF_LOCK_REL", ("kernel_lock", "absent.json")), mock.patch.dict(iv._KF_LOCK_CACHE, {}, clear=True):
            a = iv.assess(p)
        self.assertTrue([e for e in a["errors"] if "trusted Kernel dependency lock unavailable" in e], a["errors"])
        with mock.patch.object(kf, "read_kernel_lock", side_effect=kf.KernelBlocked("absent")):
            rep = evidence.verify_receipt(p)
        self.assertFalse(rep["ok"] or rep["acceptance_eligible"])


class V13_AuthorizationClosed(unittest.TestCase):
    def test_v13_authorization_remains_closed(self):
        self.assertIs(kf.KERNEL_RUNTIME_AUTHORIZED, False)
        self.assertTrue([p for p in kf.dependency_plan_problems() if "not authorized" in p])
        with open(os.path.join(klf.HARNESS_DIR, "launcher.py")) as fh:
            src = fh.read()
        body = src[src.index("def cmd_kernel_foundation"):]
        self.assertLess(body.index("dependency_plan_problems()"), body.index("run_isolated(kernel_foundation.MODE)"))
        iso = src[src.index("def _run_isolated"):]
        self.assertLess(iso.index("dependency_plan_problems()"), iso.index("load_verified_wheelhouse("))
        self.assertLess(iso.index("load_verified_wheelhouse("), iso.index("_ensure_run_base()"))
        kfsrc = open(os.path.join(klf.HARNESS_DIR, "kernel_foundation.py")).read()
        self.assertEqual(len(re.findall(r"^KERNEL_RUNTIME_AUTHORIZED = False$", kfsrc, re.M)), 1)
        self.assertNotIn("os.environ", kfsrc.split("def dependency_plan_problems")[1].split("def read_kernel_lock")[0])


class R1_ProtectionsUnchanged(unittest.TestCase):
    """Carried from R2 (D26): R1 trust primitives byte-identical to the verified R1 baseline."""
    PROTECTED = {
        "tools/empire_harness/kernel_bootstrap.py": {
            "open_dir_path": "92875eafed33f06491fa8a0ca0c8693de19acf3dd8b28228e61c85fb1f4ae2d1",
            "read_file_at": "ba460d36b9ac7553a629217442e74b7ebf61181a1ab61ea8a42ad5376705bfe6",
            "list_tree": "a4b13a48a2b0b9ffdaf00629e18d5a6b2479a42e3f121935eee720d2a6110adc",
            "tree_digest": "a1765da206f809af6f2d36fa025b70e389bb745eff2cf355c32fa6b865e7063f",
            "verify_tree": "332ab27431f7dd0d6a40eb474e4ef6ea6ececbd44e8210a60f0de91150b5ec98",
            "DestTree": "6fef5b57052e227ddc120b3142bf56a4539e1aa99a06cf6ffdf345e1128be286",
            "stdlib_dirs": "c9187c22febcc108001e35a89b42906eb313579ca5c5ae6f528d00300a0c0a58",
            "startup_violations": "d04d850fbe6b9220137f5645edadd465102549ce8db422296b16693b43cc062d",
            "module_location_violations": "9341ef4df046b720d771b8a007b0f2995dc0ce05697a604e145bf628882c8ddc",
            # 01B-2B-R3 (DEF-R2-01, authorized): ImportGate additionally admits EXACTLY the pinned CPython platform-data
            # module through PinnedPlatformDataLoader (was ffebe962...). allowed()/open()/locked-phase refusal are
            # unchanged; test_r3_platform_data.py proves both the new admission and every prior refusal
            "ImportGate": "e5cf6ed14fca5296cc53f354c179854938569830140c93ee8c5f9a87108bca14",
            "load_json_verified": "aa1602a0d3edb4316b7dbfd3ffe6d3f929910ff40d1cfc4112d0063f777f2771",
            "split_rel": "fbdc135cb6ac85916d8006a1b66d5312875ba931a6c5af2b73856869daab5331"},
        "tools/empire_harness/kernel_foundation.py": {
            "python_argv": "78459936b312b4966ec893cb469d1bd53e9856dccedab1a707a83389c466b59e",
            "probe_argv": "71071d72cbb888f04c3b3ef0406e4d39bfcb1f5b94f11a7f2f64fc1d560b96cd",
            "check_inputs": "eaa3cbfe086c251b6d6b3b3b1d456aa84cedc97708debb1962c88c77f91aaec0",
            "copy_kernel_snapshot": "f3b1713f67b61d435587db999a0a5924657ca2a2487cc18a4f323a038f23cb3a",
            # 01B-2B-R2 (A2, authorized): verify_kernel_snapshot additionally pins the snapshot and the test-manifest
            # bytes to the trusted kernel reference (was 24b376b4...); every other primitive stays byte-identical
            "verify_kernel_snapshot": "e1836c5c7b94e3618fed2e707b02904b1b8861b1a12a5e77d84051f1291f175a"},
        "orchestra/kernel/bootstrap/config.py": {
            "check_descriptor_trust": "1d6c03740bcdcdf94dd039d4f8c217bebe8d1cab49c85702f435fdd3f448093e",
            "trust_mount_entry": "2319c304558cff029e9be750f47bc10bd9ce72daaabeb12a75d0bfd15dc23162",
            "check_trust_mount": "6481e5d73b8c73d7ae424eedd61bdd894dba5f20191029308274087269c813aa",
            "read_descriptor_at": "e0a0daead9a9d244eebeb34cb1066aa5f46fc8098d21706f2cf156d1a7aa6f06",
            "read_trusted_descriptor": "d11d503d893777dd01883d9a0c705795059474dbf154cf32df9b8461217c1f6c"},
    }

    def test_r1_trust_primitives_byte_identical(self):
        for rel, names in self.PROTECTED.items():
            with open(os.path.join(REPO, *rel.split("/"))) as fh:
                src = fh.read()
            nodes = {n.name: n for n in ast.parse(src).body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
            for name, want in names.items():
                with self.subTest(f"{rel}:{name}"):
                    self.assertEqual(hashlib.sha256(ast.get_source_segment(src, nodes[name]).encode()).hexdigest(), want)

    def test_r1_mount_policy_unchanged(self):
        from empire_harness import mount_semantics as ms
        self.assertEqual(ms.FINAL_POLICY_KF["/harness/snapshot"][3], ("ro", "nosuid", "nodev"))


if __name__ == "__main__":
    unittest.main()
