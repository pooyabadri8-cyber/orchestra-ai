"""R3 G3-A / G3-B adversarial tests. Every tamper case starts from a valid synthetic v4 run, edits the
receipt and/or raw evidence, then recomputes EVERY affected hash (evidence file, manifest entry,
receipt sidecar, SHA256SUMS) and copied field, so only semantic verification can reject it. Both the
producer verifier and the standalone independent verifier must reject each acceptance-eligible case,
and the rejection must carry a semantic (not a stale-hash) reason."""
import ast
import copy
import hashlib
import json
import os
import tempfile
import unittest

from empire_harness import evidence, independent_verifier as iv, mount_semantics as ms, network_isolation as ni
from empire_harness import receipt_policy as rp
from empire_harness.tests import receipt_fixtures as rf

QUAL_MAIN = sorted(rp.QUALIFICATION_KEYS_MAIN)
QUAL_FAULT = sorted(rp.QUALIFICATION_KEYS_FAULT)
STALE = ("hash mismatch", "SHA256SUMS mismatch", "receipt.json hash does not match", "sidecar hash mismatch")


def rewrite_raw(rpath: str, rel: str, content: str, receipt_mutate=None) -> None:
    """Replace a raw evidence file and re-hash everything; ``receipt_mutate`` updates copied fields."""
    data = content.encode()
    base = os.path.dirname(rpath)
    p = os.path.join(base, rel)
    os.chmod(p, 0o600)
    with open(p, "wb") as fh:
        fh.write(data)

    def m(r):
        r["evidence_files"][rel] = hashlib.sha256(data).hexdigest()
        if receipt_mutate:
            receipt_mutate(r)
    rf.rewrite_receipt(rpath, m)


def read_json(rpath, rel):
    with open(os.path.join(os.path.dirname(rpath), rel)) as fh:
        return json.load(fh)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.n = 0
        self.outcomes = []

    def tearDown(self):
        self.tmp.cleanup()

    def run_dir(self, **kw):
        self.n += 1
        return rf.write_run(os.path.join(self.tmp.name, f"r{self.n}"), **kw)

    def accept(self, p):
        rep = evidence.verify_receipt(p)
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertTrue(rep["acceptance_eligible"])
        self.assertEqual(iv.verify(p), [])

    def reject(self, p, label):
        rep = evidence.verify_receipt(p)
        ind = iv.verify(p)
        self.assertFalse(rep["ok"], f"{label}: producer accepted")
        self.assertFalse(rep["acceptance_eligible"], label)
        self.assertTrue(ind, f"{label}: independent verifier accepted")
        self.assertFalse(any(any(s in e for s in STALE) for e in rep["errors"]), f"{label}: stale hash, not semantic: {rep['errors']}")
        self.assertFalse(any(any(s in e for s in STALE) for e in ind), f"{label}: stale hash, not semantic: {ind}")
        self.assertTrue(any("semantic" in e or "decisive" in e or "contradiction" in e for e in rep["errors"]), (label, rep["errors"]))
        self.assertTrue(any(e.startswith(("consistency:", "decisive:")) for e in ind), (label, ind))
        self.assertNotEqual(iv.main([p]), 0)
        log = os.environ.get("EMPIRE_TAMPER_LOG")  # optional evidence log of both verifiers' reasons
        if log:
            with open(log, "a") as fh:
                fh.write(json.dumps({"case": label, "test": self.id(), "hashes_recomputed": True,
                                     "producer": {"ok": rep["ok"], "acceptance_eligible": rep["acceptance_eligible"],
                                                  "errors": rep["errors"]},
                                     "independent": {"ok": not ind, "errors": ind}}) + "\n")


# =============================================================================== G3-A qualification
class TestQualificationContract(Base):
    def test_contract_drift_exact_equality(self):
        self.assertEqual(set(iv.QUAL_MAIN), set(rp.QUALIFICATION_KEYS_MAIN))
        self.assertEqual(set(iv.QUAL_FAULT), set(rp.QUALIFICATION_KEYS_FAULT))
        self.assertEqual(len(rp.QUALIFICATION_KEYS_MAIN), 8)
        self.assertEqual(len(rp.QUALIFICATION_KEYS_FAULT), 8)

    def test_independent_verifier_imports_no_harness_code(self):
        with open(iv.__file__) as fh:
            src = fh.read()
        mods = set()
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.Import):
                mods |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                mods.add((node.module or "").split(".")[0])
        self.assertTrue(mods <= {"__future__", "ast", "hashlib", "json", "os", "re", "stat", "sys"}, mods)   # R2: ast (stdlib)

    def tamper_qual(self, mutate, fault=None):
        """Apply ``mutate(qualification)`` to BOTH the receipt and raw resources.json, re-hash all."""
        p = self.run_dir(fault=fault)
        raw = read_json(p, "files/resources.json")
        mutate(raw["qualification"])
        rewrite_raw(p, "files/resources.json", json.dumps(raw), lambda r: mutate(r["resources"]["qualification"]))
        return p

    def contract_reason(self, p, label):
        """The rejection must come from the exact-key-set contract itself in BOTH verifiers."""
        rep, ind = evidence.verify_receipt(p), iv.verify(p)
        self.assertTrue(any("qualification" in e and ("contract" in e or "literal" in e or "lacks" in e) for e in rep["errors"]),
                        (label, rep["errors"]))
        self.assertTrue(any("qualification" in e and ("contract" in e or "literal" in e) for e in ind), (label, ind))

    def _each_removed(self, fault, keys):
        for k in keys:
            for set_ok_false in (True, False):
                def mut(q, k=k, f=set_ok_false):
                    q["checks"].pop(k)
                    if f:
                        q["ok"] = False
                p = self.tamper_qual(mut, fault)
                label = f"{'fault' if fault else 'main'} without {k} (ok={'False' if set_ok_false else 'left True'}; receipt+raw)"
                self.reject(p, label)
                self.contract_reason(p, label)

    def test_main_each_of_eight_keys_removed(self):
        self.assertEqual(len(QUAL_MAIN), 8)
        self._each_removed(None, QUAL_MAIN)

    def test_fault_each_of_eight_keys_removed(self):
        self.assertEqual(len(QUAL_FAULT), 8)
        self._each_removed("ns-collision", QUAL_FAULT)

    def test_values_and_wrong_mode(self):
        cases = {
            "unknown extra key": lambda q: q["checks"].__setitem__("operator_says_ok", True),
            "string true": lambda q: q["checks"].__setitem__("swap_bounded", "true"),
            "integer 1": lambda q: q["checks"].__setitem__("swap_bounded", 1),
            "false": lambda q: (q["checks"].__setitem__("swap_bounded", False), q.__setitem__("ok", False)),
            "null": lambda q: q["checks"].__setitem__("swap_bounded", None),
            "main with fault skip key": lambda q: q["checks"].__setitem__("calibration_skipped_for_fixed_fault_after_envelope_verified", True),
            "main with skip key replacing calibration": lambda q: (q["checks"].pop("calibration_enforced"),
                                                                  q["checks"].__setitem__("calibration_skipped_for_fixed_fault_after_envelope_verified", True)),
        }
        for label, mut in cases.items():
            p = self.tamper_qual(mut)
            self.reject(p, label + " (receipt+raw)")
            self.contract_reason(p, label)
        p = self.tamper_qual(lambda q: (q["checks"].pop("calibration_skipped_for_fixed_fault_after_envelope_verified"),
                                        q["checks"].__setitem__("calibration_enforced", True)), "visible-socket")
        self.reject(p, "fault receipt with calibration_enforced (receipt+raw)")
        self.contract_reason(p, "fault receipt with calibration_enforced")
        # receipt-only edit: caught as a copy mismatch against raw evidence as well
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r["resources"]["qualification"]["checks"].pop("swap_bounded"))
        self.reject(p, "receipt-only key removal")

    def test_pass_with_qualification_removed(self):
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r["resources"].pop("qualification"))
        self.reject(p, "PASS without qualification (receipt only)")
        p = self.run_dir()
        raw = read_json(p, "files/resources.json")
        raw.pop("qualification")
        rewrite_raw(p, "files/resources.json", json.dumps(raw), lambda r: r["resources"].pop("qualification"))
        self.reject(p, "PASS without qualification (receipt and raw)")

    def test_partial_qualification_valid_only_as_failure(self):
        p = self.run_dir()

        def m(r):
            q = r["resources"]["qualification"]
            q["checks"].pop("calibration_enforced")
            q["ok"] = False
            r["checks"]["resource_envelope_qualified_before_launch"] = False
            r["overall_status"] = "FAIL"
        raw = read_json(p, "files/resources.json")
        raw["qualification"]["checks"].pop("calibration_enforced")
        raw["qualification"]["ok"] = False
        rewrite_raw(p, "files/resources.json", json.dumps(raw), m)
        rep = evidence.verify_receipt(p)
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertFalse(rep["acceptance_eligible"])
        self.assertEqual(iv.verify(p), [])
        # the same record with a non-Boolean value is invalid even as a FAIL
        raw["qualification"]["checks"]["swap_bounded"] = "true"
        rewrite_raw(p, "files/resources.json", json.dumps(raw),
                    lambda r: r["resources"]["qualification"]["checks"].__setitem__("swap_bounded", "true"))
        self.assertFalse(evidence.verify_receipt(p)["ok"])
        self.assertTrue(iv.verify(p))

    def test_duplicate_json_key_still_rejected(self):
        p = self.run_dir()
        with open(p) as fh:
            raw = fh.read().replace('"swap_bounded": true', '"swap_bounded": true, "swap_bounded": true', 1)
        with open(p, "w") as fh:
            fh.write(raw)
        h = hashlib.sha256(raw.encode()).hexdigest()
        with open(os.path.join(os.path.dirname(p), "receipt.json.sha256"), "w") as fh:
            fh.write(f"{h}  receipt.json\n")
        rf.rehash_sums(os.path.dirname(p))
        self.assertFalse(evidence.verify_receipt(p)["ok"])
        self.assertNotEqual(iv.main([p]), 0)


# =============================================================================== G3-B mountinfo
class TestMountinfoParsers(unittest.TestCase):
    PARSERS = (("producer", lambda t: [(e.mount_id, e.mountpoint, e.fstype, e.source, e.opts, e.optional) for e in ms.parse(t)]),
               ("independent", lambda t: [(e["id"], e["mp"], e["fs"], e["src"], tuple(e["opts"]), tuple(e["opt_fields"]))
                                          for e in iv.read_mountinfo(t)]))

    def test_escapes_decoded_identically(self):
        t = "10 1 0:5 / /mnt/a\\040b\\011c\\012d\\134e rw shared:3 - tmpfs src\\040x rw\n"
        for name, parse in self.PARSERS:
            (mid, mp, fs, src, opts, optional), = parse(t)
            self.assertEqual(mp, "/mnt/a b\tc\nd\\e", name)
            self.assertEqual(src, "src x", name)
            self.assertEqual(tuple(optional), ("shared:3",), name)

    def test_malformed_rejected_by_both(self):
        bad = ["x 1 0:5 / / rw - tmpfs t rw\n", "10 1 05 / / rw - tmpfs t rw\n", "10 1 0:5 / / rw tmpfs t rw\n",
               "10 1 0:5 / / rw - tmpfs t\n", "10 1 0:5 / /a\\041 rw - tmpfs t rw\n", "10 1 0:5 / /a\\04 rw - tmpfs t rw\n",
               "10 1 0:5 / / rw bogus:1 - tmpfs t rw\n", "10 1 0:5 / /a rw - tmpfs t rw\n10 1 0:6 / /b rw - tmpfs t rw\n",
               "10 1 0:5 rel / rw - tmpfs t rw\n", "", "10  1 0:5 / / rw - tmpfs t rw\n"]
        for t in bad:
            with self.assertRaises(ValueError, msg=f"producer accepted {t!r}"):
                ms.parse(t)
            with self.assertRaises(ValueError, msg=f"independent accepted {t!r}"):
                iv.read_mountinfo(t)

    def test_prefix_lookalike_is_not_protected(self):
        t = "10 1 0:5 / /mnt/attachment rw - fuse.x s rw\n"
        self.assertTrue(ms.check_inherited(ms.parse(t)))
        self.assertTrue(ms.check_inherited(ms.parse(t.replace("attachment", "attach/outputs"))) == [])
        self.assertFalse(ms.at_or_under("/mnt/attachment", "/mnt/attach"))
        self.assertFalse(iv._within("/mnt/attachment", "/mnt/attach"))

    def test_final_policy_drift(self):
        for mode in ("self-test", "postgres-smoke"):
            prod = {mp: (fs, src, root, tuple(sorted(need)), tuple(forbid)) for mp, (fs, src, root, need, forbid) in ms.final_policy(mode).items()}
            ind = {mp: (fs, src, root, tuple(sorted(need)), (bad,)) for mp, (fs, src, root, need, bad) in iv.FINAL_VIEW[mode].items()}
            self.assertEqual(prod, ind, mode)
        self.assertEqual(set(ms.PROTECTED_ROOTS), set(iv.GUARDED))
        self.assertEqual(set(ms.FORBIDDEN_FINAL), set(iv.NEVER_IN_FINAL))

    def test_valid_fixtures_pass_policy(self):
        for mode in ("self-test", "postgres-smoke"):
            inh, msk, fin = ms.parse(rf.INHERITED_MI), ms.parse(rf.MASKED_MI), ms.parse(rf.final_mi(mode))
            self.assertEqual(ms.check_inherited(inh), [])
            self.assertEqual(ms.check_after_masking(inh, msk, rf.MASK_RESULTS), [])
            self.assertEqual(ms.check_final(fin, mode)[0], [])

    def test_absent_root_rule(self):
        # a protected root that was absent (mask_results "absent") needs no mask, and may carry none
        inh_text = "".join(l + "\n" for l in rf.INHERITED_MI.splitlines() if " /mnt/project " not in l)
        msk_text = "".join(l + "\n" for l in rf.MASKED_MI.splitlines() if " /mnt/project " not in l)
        absent = {**rf.MASK_RESULTS, "/mnt/project": "absent"}
        self.assertEqual(ms.check_after_masking(ms.parse(inh_text), ms.parse(msk_text), absent), [])
        # ...but a root that HAD inherited mounts must be masked
        self.assertTrue(ms.check_after_masking(ms.parse(rf.INHERITED_MI), ms.parse(msk_text), absent))
        # ...and an absent root must not carry any mount after masking
        self.assertTrue(ms.check_after_masking(ms.parse(inh_text), ms.parse(rf.MASKED_MI), absent))


def _mount_case(mode, name, text, fin_mutation=False):
    return mode, name, text, fin_mutation


class TestMountTamper(Base):
    def tamper_mount(self, mode, rel_name, new_text, extra=None):
        """Change one raw child mount table AND every copy/hash of it consistently."""
        p = self.run_dir(mode=mode)
        br = read_json(p, "files/bootstrap_result.json")
        br[rel_name] = new_text
        mps = None
        if rel_name == "child_mountinfo_final":
            try:
                mps = sorted({e.mountpoint for e in ms.parse(new_text)})
            except ValueError:
                mps = None
            if mps is not None:
                br["private_root"]["mountpoints"] = mps
        if extra:
            extra(br)
        files = {f"files/{rel_name}.txt": new_text, "files/bootstrap_result.json": json.dumps(br)}
        base = os.path.dirname(p)
        for rel, content in files.items():
            os.chmod(os.path.join(base, rel), 0o600)
            with open(os.path.join(base, rel), "w") as fh:
                fh.write(content)
        key = {"child_mountinfo_inherited": "sha256_inherited", "child_mountinfo_after_masking": "sha256_after_masking",
               "child_mountinfo_final": "sha256_final"}[rel_name]

        def m(r):
            for rel, content in files.items():
                r["evidence_files"][rel] = hashlib.sha256(content.encode()).hexdigest()
            r["child_mount_table"][key] = hashlib.sha256(new_text.encode()).hexdigest()
            if mps is not None:
                r["child_mount_table"]["private_root_mountpoints"] = mps
        rf.rewrite_receipt(p, m)
        return p

    def test_baseline_valid(self):
        for mode in ("self-test", "postgres-smoke"):
            self.accept(self.run_dir(mode=mode))

    def test_final_view_tampering_both_modes(self):
        for mode in ("self-test", "postgres-smoke"):
            fin = rf.final_mi(mode)
            cases = {
                "add /mnt/attach/outputs": fin + "99 86 0:41 / /mnt/attach/outputs rw,nosuid,nodev,relatime - fuse.rclone r:/o rw\n",
                "add /run/docker.sock": fin + "99 86 0:7 /docker.sock /run/docker.sock rw,nosuid,nodev - tmpfs tmpfs rw\n",
                "add FUSE mount": fin + "99 86 0:41 / /harness/extra rw,nosuid,nodev - fuse.sshfs h:/ rw\n",
                "/ read-write": fin.replace("/ / ro,nosuid,nodev,relatime - tmpfs", "/ / rw,nosuid,nodev,relatime - tmpfs"),
                "scratch wrong fstype": fin.replace("/harness/scratch rw,nosuid,nodev,relatime - tmpfs empire-harness-scratch",
                                                    "/harness/scratch rw,nosuid,nodev,relatime - ext4 empire-harness-scratch"),
                "remove /harness/snapshot": "".join(l + "\n" for l in fin.splitlines() if "/harness/snapshot" not in l),
                "shared propagation": fin.replace("/usr /usr ro,nosuid,nodev,relatime - ext4", "/usr /usr ro,nosuid,nodev,relatime shared:5 - ext4"),
                "master propagation": fin.replace("/proc ro,nosuid,nodev,noexec,relatime - proc", "/proc ro,nosuid,nodev,noexec,relatime master:2 - proc"),
                "quota exec allowed": fin.replace("/harness/quota rw,nosuid,nodev,noexec,relatime", "/harness/quota rw,nosuid,nodev,relatime"),
                "snapshot writable": fin.replace("/harness/snapshot ro,nosuid,nodev", "/harness/snapshot rw,nosuid,nodev"),
            }
            if mode == "postgres-smoke":
                cases["pg missing"] = "".join(l + "\n" for l in fin.splitlines() if "/harness/pg" not in l)
            else:
                cases["pg present in self-test"] = rf.final_mi("postgres-smoke")
            for label, text in cases.items():
                self.reject(self.tamper_mount(mode, "child_mountinfo_final", text), f"{mode}: {label}")

    def test_masking_tampering(self):
        msk = rf.MASKED_MI
        cases = {
            "nested mount under /mnt/attach": msk + "99 81 0:41 / /mnt/attach/outputs rw,nosuid,nodev,relatime - fuse.rclone r:/o rw\n",
            "writable mask": msk.replace("/mnt/attach ro,nosuid,nodev,noexec,relatime - tmpfs empire-harness-mask ro,size=4k,mode=555",
                                         "/mnt/attach rw,nosuid,nodev,noexec,relatime - tmpfs empire-harness-mask rw,size=4k,mode=555"),
            "big mask": msk.replace("/mnt/project ro,nosuid,nodev,noexec,relatime - tmpfs empire-harness-mask ro,size=4k,mode=555",
                                    "/mnt/project ro,nosuid,nodev,noexec,relatime - tmpfs empire-harness-mask ro,size=1g,mode=777"),
            "mask missing": "".join(l + "\n" for l in msk.splitlines() if " /mnt/user-data " not in l),
            "FUSE left after masking": msk + "99 55 0:41 / /srv/fuse rw,nosuid,nodev,relatime - fuse.rclone r:/o rw\n",
            "platform mount vanished": "".join(l + "\n" for l in msk.splitlines() if " /run/sandbox-telemetry " not in l),
        }
        for label, text in cases.items():
            self.reject(self.tamper_mount("self-test", "child_mountinfo_after_masking", text), label)

    def test_inherited_fuse_outside_roots(self):
        p = self.tamper_mount("self-test", "child_mountinfo_inherited",
                              rf.INHERITED_MI + "86 55 0:43 / /mnt/attachment rw,nosuid,nodev - fuse.rclone r:/x rw\n")
        self.reject(p, "inherited FUSE at a prefix lookalike")

    def test_raw_mountinfo_altered_with_receipt_hash_recomputed(self):
        # raw file changed and its receipt hash/manifest recomputed, but the bootstrap copy left as is
        p = self.run_dir()
        new = rf.final_mi("self-test").replace("/harness/scratch rw", "/harness/scratch ro")
        rewrite_raw(p, "files/child_mountinfo_final.txt", new,
                    lambda r: r["child_mount_table"].__setitem__("sha256_final", hashlib.sha256(new.encode()).hexdigest()))
        self.reject(p, "raw mountinfo altered, receipt hash recomputed")

    def test_recorded_mountpoints_disagree_with_raw(self):
        p = self.run_dir()
        rf.rewrite_receipt(p, lambda r: r["child_mount_table"]["private_root_mountpoints"].remove("/harness/quota"))
        self.reject(p, "receipt mountpoint list differs from parsed raw table")

    def test_protected_path_visible_or_private_root_flags(self):
        p = self.tamper_mount("self-test", "child_mountinfo_final", rf.final_mi("self-test"),
                              extra=lambda br: br["protected_paths_root_view"]["/mnt/attach"].__setitem__("exists", True))
        self.reject(p, "protected path visible in final view")
        p = self.tamper_mount("self-test", "child_mountinfo_final", rf.final_mi("self-test"),
                              extra=lambda br: br["private_root"].__setitem__("unexpected_mounts", ["/x"]))
        self.reject(p, "private_root reports unexpected mounts")


# =============================================================================== G3-B IPv6
V6_ETH = ("20010db8000000000000000000000000 40 00000000000000000000000000000000 00 00000000000000000000000000000000 "
          "00000100 00000001 00000000 00000001     eth0\n")
V6_DEFAULT_LO = ("00000000000000000000000000000000 00 00000000000000000000000000000000 00 00000000000000000000000000000000 "
                 "00000400 00000001 00000000 00200200       lo\n")


def v6_states():
    """Synthetic IPv6 evidence fixtures -> expected classification."""
    off = rf.net_state("disabled")
    on = rf.net_state("loopback")
    ext = copy.deepcopy(on)
    ext["ipv6"]["routes_raw"] = rf.V6_LO_RAW + V6_ETH
    ext["ipv6"]["routes"] = rf.v6_route_list(ext["ipv6"]["routes_raw"])
    dflt = copy.deepcopy(on)
    dflt["ipv6"]["routes_raw"] = rf.V6_LO_RAW + V6_DEFAULT_LO
    dflt["ipv6"]["routes"] = rf.v6_route_list(dflt["ipv6"]["routes_raw"])
    bad = copy.deepcopy(on)
    bad["ipv6"]["routes_raw"] = rf.V6_LO_RAW + "deadbeef 80 lo\n"
    bad["ipv6"]["routes"] = None
    unknown = copy.deepcopy(on)
    unknown["ipv6"]["proc"].pop("/proc/net/tcp6")
    return {"disabled": (off, "DISABLED"), "loopback": (on, "LOOPBACK_ONLY"), "non-loopback route": (ext, "EXTERNALLY_ROUTED"),
            "default route": (dflt, "EXTERNALLY_ROUTED"), "malformed table": (bad, "UNKNOWN"), "incomplete state": (unknown, "UNKNOWN")}


class TestIPv6Classification(unittest.TestCase):
    def test_fixture_classification_and_drift(self):
        for label, (st, want) in v6_states().items():
            prod = ni.classify_ipv6(st["ipv6"], st["cmdline"], st["ipv6_doc_probe"])
            ind = iv.ipv6_state(st["ipv6"], st["cmdline"], st["ipv6_doc_probe"])
            self.assertEqual(prod[0], want, label)
            self.assertEqual(ind[0], want, label)
            if want != "UNKNOWN":
                self.assertEqual(prod, ind, f"{label}: producer and independent reasons drifted")

    def test_contract_constants_drift(self):
        self.assertEqual(set(iv.V6_PROC), set(ni.IPV6_PROC_FILES))
        self.assertEqual(set(iv.V6_NO_ROUTE), set(ni.DOC_PROBE_NO_ROUTE))
        self.assertEqual(iv.V6_REASONS, {"DISABLED": ni.REASON_DISABLED, "LOOPBACK_ONLY": ni.REASON_LOOPBACK,
                                         "EXTERNALLY_ROUTED": ni.REASON_EXTERNAL})

    def test_parsers_agree(self):
        raw = rf.V6_LO_RAW + V6_ETH
        self.assertEqual(ni.parse_ipv6_routes(raw), iv.v6_routes(raw))
        for garbage in ("a b c\n", rf.V6_LO_RAW.replace(" 80 ", " 81 ", 1), rf.V6_LO_RAW.replace("00000100", "0000010", 1)):
            self.assertIsNone(iv.v6_routes(garbage))
            with self.assertRaises(ValueError):
                ni.parse_ipv6_routes(garbage)


class TestIPv6Tamper(Base):
    def tamper_net(self, mutate, base="loopback"):
        """Apply ``mutate(network_dict)`` to BOTH the receipt and the raw bootstrap copy, re-hash all."""
        p = self.run_dir(network=base)
        br = read_json(p, "files/bootstrap_result.json")
        mutate(br["network"])
        rewrite_raw(p, "files/bootstrap_result.json", json.dumps(br), lambda r: mutate(r["network"]))
        return p

    def test_valid_fixtures_accepted(self):
        self.accept(self.run_dir(network="loopback"))
        self.accept(self.run_dir(network="disabled"))

    def test_invalid_fixture_states_rejected_as_pass(self):
        for label, (st, want) in v6_states().items():
            if want in ("DISABLED", "LOOPBACK_ONLY"):
                continue
            p = self.tamper_net(lambda n, st=st: n.update(copy.deepcopy(st)) or n.update({"ipv6_status": "LOOPBACK_ONLY"}))
            self.reject(p, f"PASS claiming LOOPBACK_ONLY for {label}")

    def test_loopback_tampering(self):
        def add_route(extra):
            def m(n):
                n["ipv6"]["routes_raw"] += extra
                n["ipv6"]["routes"] = rf.v6_route_list(n["ipv6"]["routes_raw"])
            return m
        cases = {
            "non-loopback route, label kept": add_route(V6_ETH),
            "default route, label kept": add_route(V6_DEFAULT_LO),
            "routes altered, raw untouched": lambda n: n["ipv6"]["routes"].pop(),
            "raw+routes consistently false, LOOPBACK_ONLY kept": add_route(V6_ETH.replace("eth0", "wlan0")),
            "claims DISABLED with socket and proc present": lambda n: n.update({"ipv6_status": "DISABLED",
                                                                                  "ipv6_reason": ni.REASON_DISABLED}),
            "proc availability evidence removed": lambda n: n["ipv6"]["proc"].pop("/proc/net/ipv6_route"),
            "documentation probe altered": lambda n: n.__setitem__("ipv6_doc_probe", "CONNECTED"),
            "raw route text removed": lambda n: n["ipv6"].pop("routes_raw"),
            "cmdline_disable flag contradicts boot line": lambda n: n["ipv6"].__setitem__("cmdline_disable", True),
        }
        for label, mut in cases.items():
            self.reject(self.tamper_net(mut), label)

    def test_raw_route_only_in_receipt(self):
        # receipt changed, raw bootstrap left alone (hash chain recomputed): copied-field mismatch
        p = self.run_dir(network="loopback")
        rf.rewrite_receipt(p, lambda r: r["network"]["ipv6"].__setitem__("routes_raw", rf.V6_LO_RAW + V6_ETH))
        self.reject(p, "receipt routes_raw differs from raw bootstrap evidence")

    def test_disabled_tampering(self):
        cases = {
            "token removed from boot line": lambda n: n.__setitem__("cmdline", rf.CMDLINE_V6_ON),
            "route text appears while disabled": lambda n: n["ipv6"].__setitem__("routes_raw", rf.V6_LO_RAW),
            "socket created while disabled": lambda n: n["ipv6"].__setitem__("socket", "created"),
        }
        for label, mut in cases.items():
            self.reject(self.tamper_net(mut, base="disabled"), label)


if __name__ == "__main__":
    unittest.main()
