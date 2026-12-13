"""Stage 01B-2B-R3 (harness 0.5.6): regression controls for the three demonstrated defects of the failed R2 run.

DEF-R2-01  the import gate admits EXACTLY the pinned CPython platform-data module, through a loader that compiles the
           verified source bytes (cold start in a FRESH interpreter, never a warmed ``sys.modules``).
DEF-R2-02  a failed phase is not a skipped phase: well-formed evidence, no-skip, completeness and all-passed are separate
           facts, recomputed independently by the producer and by the standalone verifier.
DEF-K-01   the single authorized Kernel test edit (``MEMBER_SQL`` without a driver percent placeholder) and the pinned
           R3 Kernel reference; the R2 reference stays historical and can never qualify a fresh 0.5.6 receipt.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest

from empire_harness import evidence, independent_verifier as iv, kernel_bootstrap as kb, kernel_evidence as ke
from empire_harness import kernel_foundation as kf, receipt_policy as rp
from empire_harness.common import HARNESS_VERSION
from empire_harness.tests import test_kernel_foundation_contract as kfc

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.dirname(HERE)
REPO = os.path.dirname(os.path.dirname(HARNESS))
KB_PATH = os.path.join(HARNESS, "kernel_bootstrap.py")
PY = "/usr/local/bin/python3.13"
R2_KERNEL_REF_SHA256 = "555c2beb1c9613b569535e1db959c4a0ac9714b5b70c9e736a88c2466878c30d"
MANIFEST_SHA256 = "b4787a3de902c1db0673dc4329cd456cb13c6fb0bc1ebc7a234a3de550b813a0"


def _pref():
    return kb.platform_data_reference()


# A fresh interpreter (-I -S -B, empty environment unless given) loads kernel_bootstrap by path, installs the gate
# FIRST, applies the reference passed as JSON on stdin, then imports what the case names. It prints one JSON line.
CHILD = r'''
import importlib.util, json, os, sys
cfg = json.loads(sys.stdin.read())
spec = importlib.util.spec_from_file_location("kb_r3_child", cfg["kb"])
kb = importlib.util.module_from_spec(spec); spec.loader.exec_module(kb)
for p in cfg.get("path_front", []):
    sys.path.insert(0, p)
if cfg.get("chdir"):
    os.chdir(cfg["chdir"])
out = {"preloaded": [m for m in sys.modules if m.startswith("_sysconfigdata")]}
gate = kb.ImportGate()
sys.meta_path.insert(0, gate)
ref = cfg["ref"]
rec = gate.trust_platform_data(ref, stdlib_dirs_=cfg.get("stdlib_dirs") or sys.path) if ref is not None else None
out["record_after_trust"] = dict(rec) if rec else None
res = {}
for name in cfg["imports"]:
    try:
        if name == "sysconfig:get_config_vars":
            import sysconfig
            v = sysconfig.get_config_vars()
            res[name] = {"ok": True, "has_vars": bool(v.get("prefix"))}
        else:
            m = __import__(name)
            res[name] = {"ok": True, "file": getattr(m, "__file__", None),
                         "loader": type(getattr(m, "__spec__", None).loader).__name__,
                         "cached": getattr(m.__spec__, "cached", "?"), "marker": getattr(m, "R3_MARKER", None),
                         "has_build_time_vars": "build_time_vars" in vars(m)}
    except BaseException as exc:
        res[name] = {"ok": False, "exc": type(exc).__name__, "msg": str(exc)[:200]}
out["imports"] = res
out["denied"] = list(gate.denied)
out["record"] = dict(gate.platform_record) if gate.platform_record else None
pm = sys.modules.get(ref["PLATFORM_DATA_MODULE"]) if ref else None
out["loader_is_gate_loader"] = pm is not None and pm.__spec__.loader is gate.platform_loader
print(json.dumps(out, sort_keys=True))
'''


def run_child(ref, imports, env=None, **cfg):
    with tempfile.TemporaryDirectory() as d:
        script = os.path.join(d, "child.py")
        with open(script, "w") as fh:
            fh.write(CHILD)
        p = subprocess.run([PY, "-I", "-S", "-B", script], input=json.dumps({"kb": KB_PATH, "ref": ref, "imports": imports, **cfg}),
                           capture_output=True, text=True, timeout=60, env=env if env is not None else {}, cwd=d)
    if p.returncode != 0:
        raise AssertionError(f"child failed rc={p.returncode}: {p.stderr[-800:]}")
    return json.loads(p.stdout.strip().splitlines()[-1])


def _copy_source(dst_dir, data=None):
    """A byte-identical (or substituted) copy of the platform-data source, root-owned 0644 like the original."""
    pref = _pref()
    dst = os.path.join(dst_dir, pref["PLATFORM_DATA_MODULE"] + ".py")
    with open(pref["PLATFORM_DATA_SOURCE"], "rb") as fh:
        raw = fh.read()
    with open(dst, "wb") as fh:
        fh.write(raw if data is None else data)
    os.chmod(dst, 0o644)
    os.chown(dst, pref["PLATFORM_DATA_UID"], pref["PLATFORM_DATA_GID"])
    return dst, raw


class PlatformDataGate(unittest.TestCase):
    """DEF-R2-01: exact trusted platform-data module, cold start, every substitution refused."""

    @classmethod
    def setUpClass(cls):
        cls.ref = _pref()
        cls.name = cls.ref["PLATFORM_DATA_MODULE"]

    def test_reference_pinned_and_matches_runner(self):
        """The pinned reference parses, names the module CPython itself computes, and the runner's bytes match it."""
        self.assertEqual(kb.PLATFORM_DATA_REFERENCE_SHA256, iv.IV_PLATFORM_REF_SHA256)
        self.assertEqual(self.name, kb.expected_platform_data_name())
        self.assertNotIn(self.name, sys.stdlib_module_names)
        self.assertEqual(kb.read_platform_data_source(self.ref)[:0], b"")
        ivref, err = iv._iv_platform_ref()
        self.assertIsNone(err)
        self.assertEqual(ivref, self.ref)
        self.assertEqual(kb.platform_data_problems(self.ref, environ={}, executable=PY, stdlib_dirs_=[os.path.dirname(
            self.ref["PLATFORM_DATA_SOURCE"])]), [])

    def test_cold_start_exact_module_admitted(self):
        """Fresh interpreter, nothing preloaded: sysconfig's lazy import works and executes OUR verifying loader."""
        out = run_child(self.ref, ["sysconfig:get_config_vars", self.name])
        self.assertEqual(out["preloaded"], [])
        self.assertEqual(out["record_after_trust"]["problems"], [])
        self.assertTrue(out["imports"]["sysconfig:get_config_vars"]["ok"], out)
        m = out["imports"][self.name]
        self.assertTrue(m["ok"], out)
        self.assertEqual((m["file"], m["loader"], m["cached"], m["has_build_time_vars"]),
                         (self.ref["PLATFORM_DATA_SOURCE"], kb.PLATFORM_DATA_LOADER, None, True))
        self.assertTrue(out["loader_is_gate_loader"])
        self.assertEqual(out["denied"], [])
        rec = out["record"]
        self.assertEqual((rec["trusted"], rec["loaded"], rec["load_problems"], rec["pyc_consulted"]), (True, True, [], False))
        self.assertEqual(kb.platform_data_record_problems(rec, self.ref, out["denied"]), [])

    def test_red_control_without_trust_the_import_is_denied(self):
        """Red: the R2 gate (no platform trust) denies the module exactly as in the failed live run."""
        out = run_child(None, ["sysconfig:get_config_vars"])
        self.assertFalse(out["imports"]["sysconfig:get_config_vars"]["ok"])
        self.assertIn(self.name, out["denied"])

    def test_other_names_and_prefixes_refused(self):
        names = [self.name + "x", "_sysconfigdata_t_linux_x86_64-linux-gnu", "_sysconfigdata_", "_sysconfigdata__linux",
                 "_sysconfigdata__darwin_darwin", self.name + ".sub", "_sysconfig_evil"]
        out = run_child(self.ref, names)
        for n in names:
            with self.subTest(n):
                self.assertFalse(out["imports"][n]["ok"], out["imports"][n])
        for n in names:
            if n != self.name + ".sub":
                self.assertIn(n, out["denied"])
        self.assertNotIn(self.name, out["denied"])

    def test_environment_overrides_refused(self):
        for k in kb.PLATFORM_DATA_ENV_OVERRIDES:
            with self.subTest(k):
                out = run_child(self.ref, ["sysconfig:get_config_vars", self.name], env={k: self.name})
                self.assertIn(f"environment override {k} present", out["record_after_trust"]["problems"])
                self.assertFalse(out["record"]["trusted"])
                self.assertFalse(out["imports"][self.name]["ok"])
                self.assertIn(self.name, out["denied"])

    def test_same_name_shadow_in_cwd_and_path_front_is_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, self.name + ".py"), "w") as fh:
                fh.write("R3_MARKER = 'shadow'\nbuild_time_vars = {}\n")
            out = run_child(self.ref, [self.name], path_front=[d], chdir=d)
        m = out["imports"][self.name]
        self.assertTrue(m["ok"])
        self.assertIsNone(m["marker"])
        self.assertEqual(m["file"], self.ref["PLATFORM_DATA_SOURCE"])
        self.assertTrue(m["has_build_time_vars"])

    def test_incorrect_origin_refused(self):
        """Byte-identical copy outside the trusted standard-library directories: never trusted."""
        with tempfile.TemporaryDirectory() as d:
            dst, _raw = _copy_source(d)
            ref = dict(self.ref, PLATFORM_DATA_SOURCE=dst)
            out = run_child(ref, [self.name], stdlib_dirs=None)
        self.assertIn("platform data source is not in a trusted standard-library directory", out["record"]["problems"])
        self.assertFalse(out["imports"][self.name]["ok"])

    def test_wrong_bytes_refused_at_load(self):
        ref = dict(self.ref, PLATFORM_DATA_SHA256="0" * 64)
        out = run_child(ref, [self.name])
        self.assertTrue(out["record"]["trusted"])            # identity of NAME/ENV/PATH fine ...
        self.assertFalse(out["imports"][self.name]["ok"])     # ... but the bytes are refused before execution
        self.assertEqual(out["record"]["loaded"], False)
        self.assertTrue(out["record"]["load_problems"])
        self.assertTrue(kb.platform_data_record_problems(out["record"], ref, out["denied"]))

    def test_wrong_owner_mode_or_size_refused(self):
        for k, v in (("PLATFORM_DATA_UID", 1000), ("PLATFORM_DATA_MODE", 0o664), ("PLATFORM_DATA_SIZE", 1)):
            with self.subTest(k):
                out = run_child(dict(self.ref, **{k: v}), [self.name])
                self.assertFalse(out["imports"][self.name]["ok"])
                self.assertTrue(out["record"]["load_problems"])

    def test_symlink_substitution_refused(self):
        with tempfile.TemporaryDirectory() as d:
            link = os.path.join(d, self.name + ".py")
            os.symlink(self.ref["PLATFORM_DATA_SOURCE"], link)
            out = run_child(dict(self.ref, PLATFORM_DATA_SOURCE=link), [self.name], stdlib_dirs=[d])
            self.assertFalse(out["imports"][self.name]["ok"])
            self.assertTrue(out["record"]["load_problems"])
            # a symlinked PARENT directory is refused as well
            ldir = os.path.join(d, "lib")
            os.symlink(os.path.dirname(self.ref["PLATFORM_DATA_SOURCE"]), ldir)
            src = os.path.join(ldir, self.name + ".py")
            out2 = run_child(dict(self.ref, PLATFORM_DATA_SOURCE=src), [self.name], stdlib_dirs=[ldir])
            self.assertFalse(out2["imports"][self.name]["ok"])
            self.assertTrue(out2["record"]["load_problems"])

    def test_cached_bytecode_never_consulted(self):
        """Red/green: a forged .pyc whose header matches the genuine source IS executed by CPython's normal loader
        (even under -B) but NEVER by the trusted loader, which compiles the verified source bytes."""
        import importlib._bootstrap_external as be
        with tempfile.TemporaryDirectory() as d:
            dst, raw = _copy_source(d)
            st = os.stat(dst)
            forged = compile("R3_MARKER = 'forged-bytecode'\nbuild_time_vars = {}\n", dst, "exec")
            os.makedirs(os.path.join(d, "__pycache__"))
            pyc = importlib.util.cache_from_source(dst)
            with open(pyc, "wb") as fh:
                fh.write(be._code_to_timestamp_pyc(forged, st.st_mtime, st.st_size))
            red = run_child(None, [self.name], path_front=[d])
            # red control: without the gate's trust, the gate denies it; so run the plain loader directly
            plain = subprocess.run([PY, "-I", "-S", "-B", "-c", f"import sys; sys.path.insert(0, {d!r}); import "
                                    f"importlib; m = importlib.import_module({self.name!r}); print(getattr(m, 'R3_MARKER', None))"],
                                   capture_output=True, text=True, timeout=60, env={})
            self.assertEqual(plain.stdout.strip(), "forged-bytecode", "control: CPython consumes a matching cached .pyc")
            self.assertFalse(red["imports"][self.name]["ok"])
            ref = dict(self.ref, PLATFORM_DATA_SOURCE=dst)
            green = run_child(ref, [self.name], stdlib_dirs=[d])
            m = green["imports"][self.name]
            self.assertTrue(m["ok"], green)
            self.assertIsNone(m["marker"])
            self.assertTrue(m["has_build_time_vars"])
            self.assertIsNone(m["cached"])

    def test_bytecode_only_replacement_refused(self):
        with tempfile.TemporaryDirectory() as d:
            dst, _raw = _copy_source(d)
            os.makedirs(os.path.join(d, "__pycache__"))
            pyc = importlib.util.cache_from_source(dst)
            import py_compile
            py_compile.compile(dst, cfile=pyc, doraise=True)
            os.unlink(dst)
            out = run_child(dict(self.ref, PLATFORM_DATA_SOURCE=dst), [self.name], stdlib_dirs=[d])
        self.assertFalse(out["imports"][self.name]["ok"])
        self.assertTrue(out["record"]["load_problems"])

    def test_unexpected_loader_or_record_rejected_by_both_verifiers(self):
        good = kfc.platform_record()
        self.assertEqual(kb.platform_data_record_problems(good, self.ref, ["psycopg_c"]), [])
        self.assertTrue(iv._iv_platform_ok(good, self.ref, {"denied": ["psycopg_c"]}))
        cases = {"source loader": dict(good, loader="SourceFileLoader"), "not trusted": dict(good, trusted=False),
                 "not loaded": dict(good, loaded=False), "pyc consulted": dict(good, pyc_consulted=True),
                 "wrong sha": dict(good, sha256="1" * 64), "other name": dict(good, name="_sysconfigdata_x"),
                 "other source": dict(good, source="/tmp/x.py"), "load problem": dict(good, load_problems=["x"]),
                 "string size": dict(good, size=str(good["size"])), "extra key": dict(good, extra=1),
                 "missing key": {k: v for k, v in good.items() if k != "pyc_consulted"}}
        for label, rec in cases.items():
            with self.subTest(label):
                self.assertTrue(kb.platform_data_record_problems(rec, self.ref, []))
                self.assertFalse(iv._iv_platform_ok(rec, self.ref, {"denied": []}))
        with self.subTest("platform module denied"):
            self.assertTrue(kb.platform_data_record_problems(good, self.ref, [self.name]))
            self.assertFalse(iv._iv_platform_ok(good, self.ref, {"denied": [self.name]}))

    def test_locked_gate_still_refuses_third_party_after_trust(self):
        out = run_child(self.ref, ["alembic", "psycopg", "sqlalchemy", "pytest"])
        for n in ("alembic", "psycopg", "sqlalchemy", "pytest"):
            self.assertFalse(out["imports"][n]["ok"])
            self.assertEqual(out["imports"][n]["exc"], "ModuleNotFoundError")
            self.assertIn(n, out["denied"])

    def test_trust_configured_once(self):
        gate = kb.ImportGate()
        first = gate.trust_platform_data(self.ref, environ={}, executable=PY,
                                         stdlib_dirs_=[os.path.dirname(self.ref["PLATFORM_DATA_SOURCE"])])
        self.assertTrue(first["trusted"])
        second = gate.trust_platform_data(dict(self.ref, PLATFORM_DATA_SOURCE="/tmp/x"), environ={}, executable=PY)
        self.assertIn("platform data already configured", second["problems"])
        self.assertEqual(gate.platform_loader.ref["PLATFORM_DATA_SOURCE"], self.ref["PLATFORM_DATA_SOURCE"])

    def test_probe_trusts_before_open_and_checks_consumed_module(self):
        """Static guard: the probe installs platform trust right after the references and before the gate opens."""
        with open(os.path.join(HARNESS, "probes", "kernel_foundation_probe.py")) as fh:
            src = fh.read()
        i_trust, i_open = src.index("gate.trust_platform_data(pref"), src.index("gate.open(")
        i_refs = src.index("pref = kb.platform_data_reference()")
        self.assertLess(i_refs, i_trust)
        self.assertLess(i_trust, i_open)
        self.assertLess(i_trust, src.index("import pytest"))
        self.assertIn("kf_platform_data_trusted", kf.PROBE_CHECKS)
        self.assertIn("platform_data", kf.PROBE_RELAY_KEYS)
        self.assertEqual(rp.required_checks(kf.MODE, None)[-1], "kf_platform_data_trusted")
        self.assertNotIn("kf_platform_data_trusted", rp.required_checks(kf.MODE, None, "0.5.5"))


# ============================================================================================ DEF-R2-02
NODE = kfc.NODEIDS[5]


def _derived(ph):
    return ke.derived_outcome(ph)


def failing(phase_edit=None, *, deselect=0, exit_code=1, checks=None, extra=None, label_pass=False, outcomes_edit=None):
    """A truthful (or deliberately inconsistent) 0.5.6 kernel-foundation FAIL receipt. ``phase_edit(phases)`` edits the
    probe's phase records; outcomes and summary are DERIVED from them unless ``outcomes_edit`` falsifies them."""
    def mut(ctx):
        p = ctx["probe"]
        if phase_edit:
            phase_edit(p["phases"])
        p["outcomes"] = {n: _derived(ph) for n, ph in p["phases"].items()}
        tally = {}
        for v in p["outcomes"].values():
            tally[v] = tally.get(v, 0) + 1
        p["summary"]["outcomes"] = tally
        if outcomes_edit:
            outcomes_edit(p)
        p["summary"]["deselected"] = deselect
        p["pytest_exit"] = exit_code
        vals = [v for ph in p["phases"].values() for v in ph.values()]
        all_ok = all(v == "passed" for v in p["outcomes"].values()) and exit_code == 0 and not deselect
        truth = {"kf_no_skipped_or_deselected_tests": not deselect and not [v for v in vals if v in ke.SKIP_LIKE],
                 "kf_test_phases_complete": sorted(p["phases"]) == sorted(kfc.NODEIDS) and all(
                     set(ph) == set(ke.PHASES) and all(ph[w] == "passed" for w in ke.PHASES) for ph in p["phases"].values()),
                 "kf_tests_all_passed": all_ok}
        truth["kf_tests_all_passed"] = truth["kf_tests_all_passed"] and truth["kf_test_phases_complete"]
        p["checks"].update(truth)
        p["checks"].update(checks or {})
        p["ok"] = all(p["checks"].values())
        if extra:
            extra(p)
        ctx["section"]["status"] = "PASS" if label_pass else "FAIL"
        ctx["raw_probe_records"]["kernel_foundation"] = {"exit_code": 0 if p["ok"] else 1}
        ctx["probe_records"]["kernel_foundation"] = {"exit_code": 0 if p["ok"] else 1}
        ctx["_ok"] = p["ok"]
    receipt, files = kfc.build(mut)
    probe = json.loads(files["files/probes/kernel_foundation.stdout.txt"].strip().splitlines()[-1])
    if not label_pass:
        # what the genuine 0.5.6 child/launcher record for a failed probe: every relayed probe check False, child 98
        for k in kf.PROBE_CHECKS:
            receipt["checks"][k] = False
        receipt["checks"]["child_exit_zero"] = False
        receipt["checks"]["required_evidence_complete"] = False
        receipt["overall_status"] = "FAIL"
        receipt["child_exit"] = {"code": 98, "reason": "checks failed"}
        receipt["commands"][0]["exit_code"] = 98
        if (receipt.get("output_bounds") or {}).get("bootstrap"):
            receipt["output_bounds"]["bootstrap"]["exit_code"] = 98
        br = json.loads(files["files/bootstrap_result.json"])
        br["exit_code"] = 98
        files["files/bootstrap_result.json"] = json.dumps(br)
    else:
        receipt["overall_status"] = "PASS"
    return receipt, files, probe


class FailedReceiptSemantics(kfc._KernelBase):
    """DEF-R2-02: producer and standalone verifier agree on truthful FAILs; contradictions rejected by both."""

    def write_failing(self, *a, **k):
        receipt, files, probe = failing(*a, **k)
        d = os.path.join(self.tmp.name, f"f{self.n}")
        self.n += 1
        os.makedirs(d, mode=0o700)
        w = evidence.EvidenceWriter(d)
        for rel, content in files.items():
            w.add(rel, content)
        return str(w.finalize(receipt, "synthetic kernel-foundation summary\n", validate=False)), probe

    def valid_fail(self, label, *a, **k):
        p, _probe = self.write_failing(*a, **k)
        rep, a2 = self.verdicts(p)
        self.assertEqual(rep["errors"], [], f"{label}: producer")
        self.assertEqual(a2["errors"], [], f"{label}: independent")
        self.assertFalse(rep["acceptance_eligible"] or a2["acceptance_eligible"], label)
        self.assertFalse(rep.get("fresh_qualification_eligible") or a2["fresh_qualification_eligible"], label)

    def contradiction(self, label, *a, **k):
        p, _probe = self.write_failing(*a, **k)
        rep, a2 = self.verdicts(p)
        self.assertTrue(any("contradiction" in e or "consistency" in e for e in rep["errors"]), f"{label}: producer {rep['errors']}")
        self.assertTrue(a2["errors"], f"{label}: independent accepted")
        self.assertFalse(rep["acceptance_eligible"] or a2["acceptance_eligible"], label)

    def test_all_pass_positive_control(self):
        rep, a2 = self.verdicts(self.write())
        self.assertEqual((rep["errors"], a2["errors"]), ([], []))
        self.assertTrue(rep["acceptance_eligible"] and a2["acceptance_eligible"] and a2["fresh_qualification_eligible"])

    def test_call_failure_without_skip_is_a_valid_fail(self):
        self.valid_fail("call failure", lambda ph: ph[NODE].update(call="failed"))

    def test_two_call_failures_like_the_genuine_run(self):
        def edit(ph):
            ph[kfc.NODEIDS[30]]["call"] = "failed"
            ph[kfc.NODEIDS[40]]["call"] = "failed"
        self.valid_fail("two call failures", edit)

    def test_setup_failure_with_absent_call_is_a_valid_fail(self):
        self.valid_fail("setup failure", lambda ph: ph.__setitem__(NODE, {"setup": "failed", "teardown": "passed"}))

    def test_teardown_failure_is_a_valid_fail(self):
        self.valid_fail("teardown failure", lambda ph: ph[NODE].update(teardown="failed"))

    def test_actual_skip_is_a_valid_fail_with_noskip_false(self):
        self.valid_fail("skip", lambda ph: ph.__setitem__(NODE, {"setup": "skipped", "teardown": "passed"}))

    def test_xfail_and_xpass_are_valid_fails_with_noskip_false(self):
        self.valid_fail("xfail", lambda ph: ph[NODE].update(call="xfailed"))
        self.valid_fail("xpass", lambda ph: ph[NODE].update(call="xpassed"))

    def test_deselection_is_a_valid_fail_with_noskip_false(self):
        # pytest reports a deselected test nowhere but in the deselected count, and exits 0 if the rest passed
        self.valid_fail("deselected", lambda ph: ph.pop(NODE), deselect=1, exit_code=0)

    def test_nonzero_exit_with_all_reported_passed_is_a_valid_fail(self):
        self.valid_fail("interrupted after the last test", exit_code=2)

    def test_probe_claiming_noskip_with_a_skip_is_a_contradiction(self):
        self.contradiction("skip claimed absent", lambda ph: ph[NODE].update(call="skipped"),
                           checks={"kf_no_skipped_or_deselected_tests": True})

    def test_probe_claiming_noskip_with_deselection_is_a_contradiction(self):
        self.contradiction("deselect claimed absent", deselect=2, checks={"kf_no_skipped_or_deselected_tests": True})

    def test_missing_phase_record_is_a_contradiction_for_completeness_claim(self):
        self.contradiction("missing phase claimed complete", lambda ph: ph[NODE].pop("teardown"),
                           checks={"kf_test_phases_complete": True})

    def test_duplicate_phase_report_is_malformed(self):
        self.contradiction("duplicate phase", lambda ph: None,
                           extra=lambda p: p["summary"].__setitem__("duplicate_phase_reports", [[NODE, "call"]]))

    def test_unknown_phase_or_outcome_word_is_malformed(self):
        self.contradiction("unknown phase", lambda ph: ph[NODE].__setitem__("cleanup", "passed"))
        self.contradiction("unknown word", lambda ph: ph[NODE].update(call="error"))
        self.contradiction("non-string outcome", lambda ph: ph[NODE].update(call=False))

    def test_wrong_ids_are_rejected(self):
        self.contradiction("foreign id", lambda ph: ph.__setitem__("tests/kernel/test_f99_x.py::test_y", ph.pop(NODE)),
                           checks={"kf_tests_collected_match_manifest": True})

    def test_outcomes_inconsistent_with_phases_are_rejected(self):
        self.contradiction("outcome says passed", lambda ph: ph[NODE].update(call="failed"),
                           outcomes_edit=lambda p: p["outcomes"].__setitem__(NODE, "passed"))
        self.contradiction("outcome non-string", lambda ph: None, outcomes_edit=lambda p: p["outcomes"].__setitem__(NODE, 1))

    def test_inconsistent_summary_or_exit_code_rejected(self):
        self.contradiction("exit 0 with failure", lambda ph: ph[NODE].update(call="failed"), exit_code=0)
        self.contradiction("string exit", lambda ph: ph[NODE].update(call="failed"), exit_code="1")
        self.contradiction("summary counts", lambda ph: ph[NODE].update(call="failed"),
                           extra=lambda p: p["summary"].__setitem__("outcomes", {"passed": 68}))
        self.contradiction("boolean deselected", lambda ph: None, extra=lambda p: p["summary"].__setitem__("deselected", False))

    def test_false_pass_with_coherent_rehashing_rejected(self):
        """A failed phase labelled PASS everywhere (probe checks, receipt checks, status), fully rehashed."""
        p, _probe = self.write_failing(lambda ph: ph[NODE].update(call="failed"), exit_code=0, label_pass=True,
                                       checks={"kf_tests_all_passed": True, "kf_test_phases_complete": True},
                                       outcomes_edit=lambda pr: pr["outcomes"].__setitem__(NODE, "passed"))
        rep, a2 = self.verdicts(p)
        self.assertFalse(rep["acceptance_eligible"] or a2["acceptance_eligible"])
        self.assertTrue(rep["errors"] and a2["errors"])

    def test_derivations_are_written_independently(self):
        """Producer and standalone verifier compute the same facts on every matrix row, with no shared code."""
        with open(os.path.join(HARNESS, "independent_verifier.py")) as fh:
            src = fh.read()
        self.assertNotIn("kernel_evidence", src)
        self.assertNotIn("from empire_harness", src)
        rows = [{}, {"call": "failed"}, {"setup": "failed", "call": None}, {"teardown": "failed"}, {"call": "skipped"},
                {"call": "xfailed"}, {"call": "xpassed"}]
        for edit in rows:
            ph = {"setup": "passed", "call": "passed", "teardown": "passed"}
            ph.update({k: v for k, v in edit.items() if v})
            for k, v in edit.items():
                if v is None:
                    ph.pop(k)
            phases = {NODE: ph}
            oc = {NODE: ke.derived_outcome(ph)}
            sm = {"outcomes": {oc[NODE]: 1}, "deselected": 0, "duplicate_phase_reports": [], "unexpected_nodes": [],
                  "collection_rejected": False, "collection_errors": []}
            rc = 0 if oc[NODE] == "passed" else 1
            with self.subTest(edit):
                self.assertEqual(iv._iv_outcome_of(ph), ke.derived_outcome(ph))
                ok, probs = ke.phase_evidence_shape(phases, oc, sm, rc)
                self.assertEqual((ok, probs), (True, []))
                self.assertEqual(iv._iv_phase_shape(phases, oc, sm, rc), [])


# ============================================================================================ DEF-K-01
def _ref_literals(path):
    with open(path, "rb") as fh:
        tree = ast.parse(fh.read())
    return {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body[1:]}


class KernelReferenceR3(kfc._KernelBase):
    """The single authorized Kernel test edit; old and unauthorized snapshots never qualify a fresh 0.5.6 receipt."""

    def test_member_sql_edit_is_exact(self):
        with open(os.path.join(REPO, "tests", "kernel", "test_f03_roles.py")) as fh:
            src = fh.read()
        consts = {n.targets[0].id: ast.literal_eval(n.value) for n in ast.parse(src).body
                  if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                  and n.targets[0].id == "MEMBER_SQL"}
        sql = consts["MEMBER_SQL"]
        self.assertNotIn("%", sql)
        self.assertNotIn("LIKE", sql.upper())
        self.assertIn("WHERE pg_catalog.starts_with(m.rolname::text, 'kernel_') OR pg_catalog.starts_with(r.rolname::text, 'kernel_')", sql)
        self.assertIn('assert _json(s, MEMBER_SQL) == [["kernel_migrator", "kernel_owner"]]', src)

    def test_no_percent_literal_in_kernel_sql_paths(self):
        hits = []
        for root in ("orchestra/kernel", "tests/kernel", "migrations"):
            for dp, _dn, fn in os.walk(os.path.join(REPO, root)):
                for f in fn:
                    if f.endswith(".py"):
                        with open(os.path.join(dp, f)) as fh:
                            for n in ast.walk(ast.parse(fh.read())):
                                if isinstance(n, ast.Constant) and isinstance(n.value, str) and "%" in n.value:
                                    hits.append((f, n.lineno))
        self.assertEqual(hits, [])

    def test_reference_diff_is_exactly_the_authorized_edit(self):
        old = _ref_literals(os.path.join(HARNESS, "kernel_trust_reference_r2.py"))
        new = _ref_literals(os.path.join(HARNESS, "kernel_trust_reference.py"))
        with open(os.path.join(HARNESS, "kernel_trust_reference_r2.py"), "rb") as fh:
            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), R2_KERNEL_REF_SHA256)
        self.assertEqual(kb.KERNEL_TRUST_REFERENCE_R2_SHA256, R2_KERNEL_REF_SHA256)
        self.assertEqual(iv.IV_KERNEL_REF_R2_SHA256, R2_KERNEL_REF_SHA256)
        self.assertEqual(kb.KERNEL_TRUST_REFERENCE_SHA256, iv.IV_KERNEL_REF_SHA256)
        self.assertNotEqual(kb.KERNEL_TRUST_REFERENCE_SHA256, R2_KERNEL_REF_SHA256)
        self.assertEqual(old["KERNEL_TEST_NODEIDS"], new["KERNEL_TEST_NODEIDS"])
        self.assertEqual(len(new["KERNEL_TEST_NODEIDS"]), 68)
        self.assertEqual(old["KERNEL_TEST_MANIFEST_SHA256"], new["KERNEL_TEST_MANIFEST_SHA256"])
        self.assertEqual(new["KERNEL_TEST_MANIFEST_SHA256"], MANIFEST_SHA256)
        changed = sorted(k for k in old["KERNEL_SNAPSHOT_FILES"] if old["KERNEL_SNAPSHOT_FILES"][k] != new["KERNEL_SNAPSHOT_FILES"][k])
        self.assertEqual(changed, ["tests/kernel/test_f03_roles.py"])
        self.assertEqual(set(old["KERNEL_SNAPSHOT_FILES"]), set(new["KERNEL_SNAPSHOT_FILES"]))
        for k in ("KERNEL_REFERENCE_CONTRACT", "KERNEL_TEST_MANIFEST_REL", "KERNEL_TEST_MANIFEST_SIZE", "KERNEL_TEST_COUNT",
                  "KERNEL_LIVE_IDENTITY_TEST"):
            self.assertEqual(old[k], new[k], k)
        with open(os.path.join(REPO, "tests", "kernel", "MANIFEST.json"), "rb") as fh:
            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), MANIFEST_SHA256)

    def _with_snapshot(self, files_from_ref=None, alter=None, version=None, pins=None):
        def mut(ctx):
            if files_from_ref is not None:
                ctx["snapshot"]["files"] = copy.deepcopy(files_from_ref)
            if alter:
                alter(ctx["snapshot"]["files"])
            ctx["snapshot"]["tree_sha256"] = kb.tree_digest(ctx["snapshot"]["files"])
            ctx["probe"]["snapshot_tree_sha256"] = ctx["snapshot"]["tree_sha256"]
            if pins:
                ctx["probe"]["trust_references"] = dict(pins)
                ctx["section"]["trust_references"] = dict(pins)

        def rmut(r):
            if version:
                r["harness"]["version"] = version
        return self.write(mut, receipt_mut=rmut)

    def test_old_r2_snapshot_cannot_qualify_fresh_056(self):
        old = _ref_literals(os.path.join(HARNESS, "kernel_trust_reference_r2.py"))["KERNEL_SNAPSHOT_FILES"]
        p = self._with_snapshot(files_from_ref=old)
        rep, a = self.verdicts(p)
        self.assertFalse(rep["acceptance_eligible"] or a["acceptance_eligible"] or a["fresh_qualification_eligible"])
        self.assertTrue(rep["errors"] and a["errors"])

    def test_old_reference_identity_claim_rejected(self):
        old = _ref_literals(os.path.join(HARNESS, "kernel_trust_reference_r2.py"))["KERNEL_SNAPSHOT_FILES"]
        pins = {"kernel_reference_sha256": R2_KERNEL_REF_SHA256, "runner_reference_sha256": kb.RUNNER_TRUST_REFERENCE_SHA256,
                "platform_data_reference_sha256": kb.PLATFORM_DATA_REFERENCE_SHA256}
        rep, a = self.verdicts(self._with_snapshot(files_from_ref=old, pins=pins))
        self.assertFalse(rep["acceptance_eligible"] or a["acceptance_eligible"])
        self.assertTrue(rep["errors"] and a["errors"])

    def test_unauthorized_new_snapshot_rejected(self):
        def alter(files):
            files["orchestra/kernel/infrastructure/db.py"] = dict(files["orchestra/kernel/infrastructure/db.py"], sha256="7" * 64)
        rep, a = self.verdicts(self._with_snapshot(alter=alter))
        self.assertFalse(rep["acceptance_eligible"] or a["acceptance_eligible"])
        self.assertTrue(rep["errors"] and a["errors"])

    def test_new_snapshot_relabelled_055_is_never_fresh(self):
        rep, a = self.verdicts(self._with_snapshot(version="0.5.5"))
        self.assertFalse(a["fresh_qualification_eligible"])
        self.assertTrue(rep["errors"] and a["errors"])

    def test_preflight_rejects_old_or_unauthorized_kernel_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            repo = os.path.join(d, "repo")
            for rel in kf.SNAPSHOT_ALLOWLIST:
                src = os.path.join(REPO, rel)
                dst = os.path.join(repo, rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
            kf.check_inputs(repo)                         # exact R3 bytes pass
            f03 = os.path.join(repo, "tests", "kernel", "test_f03_roles.py")
            with open(f03) as fh:
                cur = fh.read()
            old = cur.replace("\"WHERE pg_catalog.starts_with(m.rolname::text, 'kernel_') \"\n"
                              "              \"OR pg_catalog.starts_with(r.rolname::text, 'kernel_')\")",
                              "\"WHERE m.rolname LIKE 'kernel\\\\_%' OR r.rolname LIKE 'kernel\\\\_%'\")")
            self.assertNotEqual(old, cur)
            with open(f03, "w") as fh:
                fh.write(old)
            with self.assertRaises(kf.KernelBlocked):
                kf.check_inputs(repo)                     # the R2 test bytes are no longer approved
            with open(f03, "w") as fh:
                fh.write(cur + "\n# unauthorized\n")
            with self.assertRaises(kf.KernelBlocked):
                kf.check_inputs(repo)


class HistoricalDispatch(unittest.TestCase):
    """0.5.5 keeps its R2 references and inventory; 0.5.6 uses the R3 ones; nothing older is fresh."""

    def test_reference_and_inventory_dispatch(self):
        self.assertEqual(kb.kernel_trust_reference(historical_r2=True)["KERNEL_SNAPSHOT_TREE_SHA256"],
                         "1ce29e4f994bef8ce218496694babbdbd8437630b202a290a2aa69ab82d82be2")
        self.assertNotEqual(kb.kernel_trust_reference()["KERNEL_SNAPSHOT_TREE_SHA256"],
                            "1ce29e4f994bef8ce218496694babbdbd8437630b202a290a2aa69ab82d82be2")
        r2inv = rp.trusted_inventory(version="0.5.5")
        cur = rp.trusted_inventory()
        self.assertEqual(len(r2inv), 480)
        self.assertTrue(set(r2inv) < set(cur))
        self.assertTrue(all(cur[k] == v for k, v in r2inv.items()))
        self.assertEqual(iv._iv_inventory("0.5.5")[0], r2inv)
        self.assertEqual(iv._iv_inventory("0.5.6")[0], cur)
        with self.assertRaises(kb.TrustError):
            rp.trusted_inventory(version="0.5.4")
        self.assertEqual(rp.FRESH_QUALIFICATION_PRODUCERS, (HARNESS_VERSION,))
        self.assertEqual(iv.FRESH_PRODUCERS, (HARNESS_VERSION,))
        self.assertEqual(ke.findings({}, {}, {}, True, b"", {}, None, {}, version="0.5.4")[0][0][0], "c")


if __name__ == "__main__":
    unittest.main()
