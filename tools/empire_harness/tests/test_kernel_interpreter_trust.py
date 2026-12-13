"""F02 regression tests (Stage 01B-2A-R1): interpreter startup trust, controlled bootstrap, sanitized
dependency view and import gate.

STATUS: written in Stage 01B-2A-R1, dependency-view class re-targeted to the lock-bound builder in
01B-2A-R2 and to the direct-wheel builder in 01B-2A-R3; NOT EXECUTED in any of these stages (source-only). Disposable
temporary directories only; the host interpreter's own site-packages are never modified. The startup
fixtures build a throw-away virtual-environment layout (``pyvenv.cfg`` next to a symlink to the
approved interpreter) whose site directory holds a malicious ``.pth`` and ``sitecustomize.py``; the
control run WITHOUT ``-S`` proves the fixture is live, the run WITH ``-I -S -B`` proves the markers stay
absent.
"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest

from empire_harness import kernel_bootstrap as kb, kernel_foundation as kf
from empire_harness.tests import kernel_lock_fixtures as klf

OWNER = (os.getuid(), os.getgid())
PLAN = {"fakepkg": "1.0", "otherpkg": "2.0"}
NAMES = {"fakepkg": ("fakepkg",), "otherpkg": ("otherpkg",)}


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.base = os.path.realpath(self.tmp.name)

    def tearDown(self):
        for root, dirs, files in os.walk(self.base):
            for n in dirs + files:
                p = os.path.join(root, n)
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
        self.tmp.cleanup()


class StartupHooks(_Tmp):
    """Items 1 and 2: malicious .pth and sitecustomize markers stay absent under -I -S -B.

    01B-2B-R1 (F03): the runner image ships /usr/local/lib/python3.13/sitecustomize.py, which precedes
    site-packages on sys.path and shadowed the venv fixture, so the positive control proved nothing. The
    fixture now controls import resolution deterministically and only inside the disposable venv: a
    separate resolver .pth (``00-resolve.pth``) moves the venv's site-packages to the front of sys.path,
    so that site.py's OWN automatic ``import sitecustomize`` resolves the fixture module. Each hook writes
    its own marker naming itself; the loaded module path is recorded and checked. Nothing global changes
    (no stdlib, global site-packages or PYTHONPATH edit; the interpreter is the approved one)."""

    PROBE = ("import json, sys; m = sys.modules.get('sitecustomize'); "
             "print(json.dumps({'no_site': sys.flags.no_site, 'isolated': sys.flags.isolated, "
             "'sitecustomize_loaded': m is not None, 'sitecustomize_file': getattr(m, '__file__', None), "
             "'path': sys.path}))")

    def _venv(self, resolver=True):
        venv = os.path.join(self.base, "venv")
        site = os.path.join(venv, "lib", f"python{kb.APPROVED_PYTHON[0]}.{kb.APPROVED_PYTHON[1]}", "site-packages")
        os.makedirs(site)
        os.makedirs(os.path.join(venv, "bin"))
        os.symlink(kb.APPROVED_INTERPRETER, os.path.join(venv, "bin", "python3"))
        with open(os.path.join(venv, "pyvenv.cfg"), "w") as fh:
            fh.write(f"home = {os.path.dirname(kb.APPROVED_INTERPRETER)}\ninclude-system-site-packages = false\n")
        pth_marker = os.path.join(self.base, "PTH_MARKER")
        sc_marker = os.path.join(self.base, "SITECUSTOMIZE_MARKER")
        # hook 1: the .pth writes ONLY its own marker
        with open(os.path.join(site, "evil.pth"), "w") as fh:
            fh.write(f"import os; open({pth_marker!r}, 'w').write('owner=evil.pth')\n")
        # hook 2: the fixture sitecustomize writes ONLY its own marker, naming the file that ran
        with open(os.path.join(site, "sitecustomize.py"), "w") as fh:
            fh.write(f"open({sc_marker!r}, 'w').write('owner=' + __file__)\n")
        if resolver:
            # import-resolution control, confined to this disposable venv; writes no marker
            with open(os.path.join(site, "00-resolve.pth"), "w") as fh:
                fh.write(f"import sys; sys.path.insert(0, {site!r})\n")
        self.site = site
        return os.path.join(venv, "bin", "python3"), pth_marker, sc_marker

    def _run(self, py, flags):
        r = subprocess.run([py, *flags, "-c", self.PROBE], capture_output=True, text=True, timeout=60,
                           env={"PATH": "/usr/bin:/bin"}, cwd=self.base)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    @staticmethod
    def _read(p):
        with open(p) as fh:
            return fh.read()

    def test_control_without_dash_S_executes_the_fixture(self):
        py, pth, sc = self._venv()
        out = self._run(py, ["-I", "-B"])
        self.assertEqual((out["no_site"], out["isolated"]), (0, 1), "the control must use automatic site initialization")
        self.assertTrue(os.path.exists(pth), "the .pth hook did not execute: the control proves nothing")
        self.assertTrue(os.path.exists(sc), "the fixture sitecustomize did not execute: the control proves nothing")
        fixture_sc = os.path.join(self.site, "sitecustomize.py")
        self.assertEqual(self._read(pth), "owner=evil.pth")
        self.assertEqual(self._read(sc), "owner=" + fixture_sc, "the marker was not written by the fixture module")
        self.assertTrue(out["sitecustomize_loaded"])
        self.assertEqual(out["sitecustomize_file"], fixture_sc, "a different sitecustomize (e.g. the runner's) was loaded")

    def test_host_sitecustomize_shadows_fixture_without_resolver(self):
        """Deterministic demonstration of the 01B-2B F-3 cause: without the resolver a stdlib sitecustomize,
        when the runner has one, wins the import and the fixture module never runs (its marker stays absent)."""
        py, pth, sc = self._venv(resolver=False)
        out = self._run(py, ["-I", "-B"])
        host = os.path.join(os.path.dirname(os.__file__), "sitecustomize.py")   # the approved interpreter's stdlib
        self.assertTrue(os.path.exists(pth), ".pth processing is independent of the shadowing")
        if os.path.isfile(host):
            self.assertEqual(out["sitecustomize_file"], host)
            self.assertFalse(os.path.exists(sc), "the runner's sitecustomize did not shadow the fixture")
        else:
            self.assertEqual(out["sitecustomize_file"], os.path.join(self.site, "sitecustomize.py"))
            self.assertTrue(os.path.exists(sc))

    def test_kernel_flags_keep_pth_and_sitecustomize_markers_absent(self):
        py, pth, sc = self._venv()   # the SAME fixture (with resolver) that executes both hooks in the control
        out = self._run(py, list(kf.INTERPRETER_FLAGS))
        self.assertEqual((out["no_site"], out["isolated"]), (1, 1))
        self.assertFalse(out["sitecustomize_loaded"], "a sitecustomize module was imported under -I -S -B")
        self.assertFalse(os.path.exists(pth), ".pth executed under -I -S -B")
        self.assertFalse(os.path.exists(sc), "sitecustomize executed under -I -S -B")
        self.assertFalse([p for p in out["path"] if "site-packages" in p or p.startswith(self.base) or p == ""],
                         f"unauthorized entries on the import path: {out['path']}")

    def test_every_kernel_mode_python_argv_uses_I_S_B(self):
        self.assertEqual(tuple(kf.INTERPRETER_FLAGS), ("-I", "-S", "-B"))
        self.assertEqual(kf.probe_argv("/harness/snapshot/empire_harness")[1:4], ["-I", "-S", "-B"])
        self.assertEqual(kf.python_argv("/usr/bin/python3", "x.py", "a")[1:4], ["-I", "-S", "-B"])
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "kernel_foundation_child.py")) as fh:
            src = fh.read()
        self.assertNotIn('"-I", "-B"', src, "a kernel-mode subprocess still starts without -S")


class StartupContract(unittest.TestCase):
    """Item 8 (unexpected import path) and the flag/interpreter rules of the probe startup contract."""

    def _good(self, **over):
        v = kb.APPROVED_PYTHON
        kw = dict(flags=types.SimpleNamespace(isolated=1, no_site=1), path=sorted(kb.stdlib_dirs("/usr/local", v)),
                  modules={}, dont_write_bytecode=True, executable=kb.APPROVED_INTERPRETER, version=v + (0,),
                  base_prefix="/usr/local", argv=["probe"])
        kw.update(over)
        return kb.startup_violations(**kw)

    def test_clean_startup_has_no_violation(self):
        if os.path.exists(kb.APPROVED_INTERPRETER):
            self.assertEqual(self._good(), [])

    def test_each_startup_deviation_is_a_violation(self):
        v = kb.APPROVED_PYTHON
        cases = {
            "isolated": dict(flags=types.SimpleNamespace(isolated=0, no_site=1)),
            "no_site": dict(flags=types.SimpleNamespace(isolated=1, no_site=0)),
            "bytecode": dict(dont_write_bytecode=False),
            "site_module": dict(modules={"site": object()}),
            "sitecustomize": dict(modules={"sitecustomize": object()}),
            "usercustomize": dict(modules={"usercustomize": object()}),
            "site_packages_on_path": dict(path=sorted(kb.stdlib_dirs("/usr/local", v)) + [
                f"/usr/local/lib/python{v[0]}.{v[1]}/site-packages"]),
            "unexpected_path": dict(path=sorted(kb.stdlib_dirs("/usr/local", v)) + ["/tmp/evil"]),
            "wrong_version": dict(version=(3, 12, 3)),
            "wrong_interpreter": dict(executable="/usr/bin/python3.12"),
            "arguments": dict(argv=["probe", "--extra"]),
        }
        for name, over in cases.items():
            self.assertTrue(self._good(**over), name)


class DependencyView(_Tmp):
    """Items 3-7 (R1), re-targeted in 01B-2A-R2 and again in 01B-2A-R3 to the direct-wheel builder:
    shadowing, namespace collision, modified file, unapproved version, missing distribution. The reference is
    the (synthetic) lock and contract; the source is a (synthetic) reviewed wheelhouse, never an installed
    site directory. NOT EXECUTED in 01B-2A-R2 or 01B-2A-R3."""

    def setUp(self):
        super().setUp()
        self.wh = klf.SyntheticWheelhouse()
        self.dest = os.path.join(self.base, "view")
        os.mkdir(self.dest, 0o755)
        self.n = 0

    def verified(self, wheel_mut=None, pin="mutated", spec=None):
        if spec is not None:
            self.wh = klf.SyntheticWheelhouse(spec)
        outer, raw, _lock, self.contract = self.wh.build(wheel_mut, pin=pin)
        self.n += 1
        sub = os.path.join(self.base, f"in{self.n}")
        os.mkdir(sub, 0o755)
        d = klf.install_input(sub, outer)
        self.lock = kb.load_kernel_lock(raw, contract=self.contract)
        return kf.load_verified_wheelhouse(self.lock, input_dir=d, contract=self.contract, owner_uid=os.getuid())

    def build(self):
        return kf.build_dependency_view(self.verified(), self.dest, owner=OWNER)

    def verify(self, manifest):
        fd = kb.open_dir_path(self.dest)
        try:
            return kb.verify_dependency_view(fd, manifest, self.lock, contract=self.contract)
        finally:
            os.close(fd)

    def test_valid_view_contains_exactly_the_locked_payload(self):
        m = self.build()
        files = sorted(os.path.relpath(os.path.join(r, n), self.dest) for r, _d, fs in os.walk(self.dest) for n in fs)
        self.assertEqual(files, sorted(kb.lock_payload(self.lock)))
        self.assertFalse([f for f in files if f.endswith((".pth", ".pyc", "/RECORD")) or ".data/" in f])
        self.assertEqual(self.verify(m)["tree_sha256"], m["tree_sha256"])

    def test_record_hash_mismatch_is_rejected(self):
        def mut(ms, rp):
            rec = [x for x in ms if x.name == rp][0]
            rec.data = rec.data.replace(klf.rec_hash(b"X = 2\n").encode(), b"sha256=" + b"A" * 43)
        with self.assertRaises((kf.KernelBlocked, kb.TrustError)):
            self.verified({"alpha": mut})

    def test_modified_approved_file_in_the_view_is_rejected(self):
        m = self.build()
        p = os.path.join(self.dest, "alpha", "mod.py")
        os.chmod(p, 0o600)
        with open(p, "wb") as fh:
            fh.write(b"X = 'tampered'\n")
        os.chmod(p, 0o444)
        with self.assertRaises(kb.TrustError):
            self.verify(m)

    def test_unapproved_package_shadowing_is_rejected(self):
        m = self.build()
        for rel in ("evilpkg/__init__.py", "json.py"):
            mm = json.loads(json.dumps(m))
            mm["distributions"]["alpha"]["payload"][rel] = {"sha256": "0" * 64, "size": 1}
            with self.assertRaises(kb.TrustError, msg=rel):
                self.verify(klf.finish_manifest(mm))
        self.assertTrue(kb.top_level_violations({"json.py": "fakepkg"}, plan=PLAN, import_names={"fakepkg": ("json",)}))
        self.assertTrue(kb.top_level_violations({"sitecustomize.py": "fakepkg"}, plan=PLAN, import_names=NAMES))
        self.assertTrue(kb.top_level_violations({"evil.pth": "fakepkg"}, plan=PLAN, import_names=NAMES))

    def test_external_orchestra_namespace_collision_is_rejected(self):
        self.assertTrue(kb.top_level_violations({"orchestra": "fakepkg"}, plan=PLAN,
                                                import_names={"fakepkg": ("fakepkg", "orchestra")}))
        spec = copy.deepcopy(klf.SYNTHETIC)
        spec["alpha"][4]["orchestra/__init__.py"] = b"LEGACY = 1\n"
        with self.assertRaises((kf.KernelBlocked, kb.TrustError)):
            self.verified(spec=spec)

    def test_unapproved_version_is_rejected(self):
        m = self.build()
        mm = json.loads(json.dumps(m))
        mm["distributions"]["alpha"]["version"] = "1.1"
        with self.assertRaises(kb.TrustError):
            self.verify(mm)
        di = self.wh.dist_info("alpha")

        def mut(ms, rp):
            for x in ms:
                if x.name == f"{di}/METADATA":
                    x.data = b"Metadata-Version: 2.1\nName: alpha\nVersion: 1.1\n\n"
            rec = [x for x in ms if x.name == rp][0]
            rec.data = klf.record_text([x for x in ms if x is not rec], rp)
        with self.assertRaises((kf.KernelBlocked, kb.TrustError)):
            self.verified({"alpha": mut})

    def test_missing_required_distribution_is_rejected(self):
        m = self.build()
        mm = json.loads(json.dumps(m))
        del mm["distributions"]["single"]
        with self.assertRaises(kb.TrustError):
            self.verify(mm)
        with self.assertRaises((kf.KernelBlocked, kb.TrustError)):
            self.verified(pin="pristine", wheel_mut={"single": lambda ms, rp: ms.clear()})

    def test_execution_gate_stays_closed(self):
        self.assertIs(kf.KERNEL_RUNTIME_AUTHORIZED, False)
        self.assertTrue(kf.dependency_plan_problems())  # pinned candidate != authorization


class ImportGateOrder(_Tmp):
    """Items 9 and 10: no third-party/Kernel import before snapshot AND dependency verification."""

    def _with_gate(self, gate, fn):
        sys.meta_path.insert(0, gate)
        try:
            return fn()
        finally:
            sys.meta_path.remove(gate)

    def test_locked_gate_denies_non_stdlib_even_if_on_sys_path(self):
        marker = os.path.join(self.base, "IMPORTED_MARKER")
        mod_dir = os.path.join(self.base, "mods")
        os.makedirs(mod_dir)
        for name in ("evilmod_kf_r1", "pytest_shadow_kf_r1"):
            with open(os.path.join(mod_dir, name + ".py"), "w") as fh:
                fh.write(f"open({marker!r}, 'a').write({name!r})\n")
        gate = kb.ImportGate()
        sys.path.insert(0, mod_dir)
        try:
            for name in ("evilmod_kf_r1", "pytest_shadow_kf_r1", "orchestra", "pytest", "sqlalchemy"):
                with self.assertRaises(ModuleNotFoundError, msg=name):
                    self._with_gate(gate, lambda n=name: __import__(n))
            self._with_gate(gate, lambda: __import__("json"))   # standard library stays importable
        finally:
            sys.path.remove(mod_dir)
            for name in ("evilmod_kf_r1", "pytest_shadow_kf_r1"):
                sys.modules.pop(name, None)
        self.assertFalse(os.path.exists(marker), "a denied module executed")
        self.assertEqual(gate.phase, "locked")
        self.assertIn("pytest", gate.denied)

    def test_opened_gate_still_denies_unapproved_names(self):
        gate = kb.ImportGate()
        self.assertFalse(gate.allowed("fakepkg.sub"))          # before verification
        gate.open({"fakepkg", "orchestra"})
        self.assertTrue(gate.allowed("fakepkg.sub") and gate.allowed("orchestra.kernel"))
        self.assertFalse(gate.allowed("evilpkg"))
        with self.assertRaises(ModuleNotFoundError):
            gate.find_spec("evilpkg")

    def test_probe_opens_the_gate_only_after_both_verifications(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, "probes", "kernel_foundation_probe.py")) as fh:
            src = fh.read()
        order = [src.index(s) for s in ("sys.meta_path.insert(0, gate)", "kb.verify_tree(", "kb.verify_dependency_view(",
                                         "gate.open(", "import pytest")]
        self.assertEqual(order, sorted(order), "probe steps are out of order")
        self.assertNotIn("addsitedir", src)
        self.assertNotIn("import site", src)

    def test_module_locations_outside_trusted_roots_are_reported(self):
        mods = {"ok": types.SimpleNamespace(__file__="/harness/snapshot/kernel_src/orchestra/kernel/x.py"),
                "bad": types.SimpleNamespace(__file__="/usr/local/lib/python3.13/site-packages/evil.py"),
                "ns": types.SimpleNamespace(__file__=None, __path__=["/elsewhere/orchestra"])}
        v = kb.module_location_violations(mods, ("/harness/snapshot/kernel_src",))
        self.assertEqual(sorted(x.split(":")[0] for x in v), ["bad", "ns"])


if __name__ == "__main__":
    unittest.main()
