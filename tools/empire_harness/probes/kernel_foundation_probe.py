"""Fixed Kernel-foundation probe (Stage 01B-2A source, remediated in 01B-2A-R1, lock-bound dependency view in
01B-2A-R2; trusted manifest/snapshot reference, per-phase collector and qualification controls in 01B-2B-R2).

Invoked ONLY by the harness child as ``/usr/local/bin/python3.13 -I -S -B <this file>`` with no
arguments. ``-S`` means ``site`` never ran: no ``.pth`` file was processed and no ``sitecustomize`` /
``usercustomize`` was imported before the first line of this file (F02). The probe accepts no test
path, no pytest option, no plugin, no expression and no environment-supplied selector.

Order (nothing outside the standard library can be imported until step 5):

  0. load ``kernel_bootstrap.py`` from the fixed harness snapshot path BY FILE (never via sys.path) and
     install its ``ImportGate`` as ``sys.meta_path[0]`` (phase ``locked``: standard library only);
  1. startup contract: ``-I``/``-S``/``-B`` flags, approved interpreter (path and SHA-256 from the
     dependency manifest), ``sys.path`` = standard-library directories only, no ``site`` /
     ``sitecustomize`` / ``usercustomize`` module, no arguments;
  2. verify the Kernel snapshot (exact set, hashes, tree digest, forbidden paths absent, read-only);
  3. verify the sanitized dependency view against the FIXED lock (R2/R3): the lock bytes staged in the
     snapshot are accepted only with ``kb.KERNEL_LOCK_SHA256`` and the embedded contract; the view must lie
     on the read-only snapshot mount; the ``kernel-deps-view/3`` (direct-wheel) manifest is checked against
     the lock and the view on disk must be exactly the lock payload (path, SHA-256, size, mode 0444);
  4. ``sys.path`` := stdlib + [snapshot root, dependency view]; ``orchestra`` must resolve to exactly one
     location inside the snapshot; the gate is opened for the approved names only;
  5. pytest with a fixed argv (``--assert=plain``, cache provider off, plugin autoload disabled); the expected IDs
     are the 68 IDs of the PINNED kernel trust reference (R2), and the snapshot manifest and test-manifest bytes
     must equal that reference; every node must report exactly one passed setup, call and teardown; a
     collection mismatch empties the run before any test executes;
  5b. fixed qualification controls (probes/kernel_qualification_controls.py, loaded by path): Q08 live identity,
     Q09 native extensions, Q10 system libpq, Q11 resources/metadata, Q13 genuine migration rollback;
  6. post-hoc: every loaded module lives in the snapshot, the dependency view or the standard library.

The last stdout line is one JSON object (the harness reads only that line).
"""
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import sys

BOOTSTRAP_PATH = "/harness/snapshot/empire_harness/kernel_bootstrap.py"
CONTROLS_PATH = "/harness/snapshot/empire_harness/probes/kernel_qualification_controls.py"
CHECKS = ("kf_startup_trusted", "kf_snapshot_manifest_verified", "kf_dependencies_verified",
          "kf_tests_collected_match_manifest", "kf_no_skipped_or_deselected_tests", "kf_tests_all_passed",
          "kf_legacy_init_not_imported", "kf_import_locations_trusted",
          # 01B-2B-R2
          "kf_trusted_reference_verified", "kf_import_gate_effective_before_open", "kf_test_phases_complete",
          "kf_q08_live_identity", "kf_q09_native_extensions", "kf_q10_system_libpq", "kf_q11_resources_metadata",
          "kf_q13_migration_rollback",
          # 01B-2B-R3
          "kf_platform_data_trusted")
PHASES = ("setup", "call", "teardown")


def _emit(obj, code):
    sys.stdout.write(json.dumps(obj, sort_keys=True) + "\n")
    sys.stdout.flush()
    os._exit(code)


def _load_bootstrap():
    spec = importlib.util.spec_from_file_location("empire_kernel_bootstrap", BOOTSTRAP_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Collector:
    """R2: one record per (node, phase). Exactly one passed setup, call and teardown per expected node; duplicate
    phase reports, unexpected nodes, collection errors, deselection, skip/xfail/xpass are all recorded. A collection
    that differs from the trusted IDs is emptied BEFORE any test executes."""

    def __init__(self, expected):
        self.expected = list(expected)
        self.collected, self.deselected, self.errors = [], [], []
        self.phases, self.durations = {}, {}
        self.duplicate_phase_reports, self.unexpected_nodes = [], []
        self.collection_rejected = False
        self.settings = {}

    def pytest_configure(self, config):
        names = sorted(str(n) for n, _p in config.pluginmanager.list_name_plugin())
        self.settings = {"assertmode": config.getoption("assertmode"),
                         "cacheprovider_registered": config.pluginmanager.has_plugin("cacheprovider"),
                         "plugin_autoload_disabled": os.environ.get("PYTEST_DISABLE_PLUGIN_AUTOLOAD") == "1",
                         "inifile": str(config.inipath) if config.inipath else None,
                         "rootdir": str(config.rootpath), "plugins": names[:80]}

    def pytest_collection_modifyitems(self, session, config, items):
        self.collected = [i.nodeid for i in items]
        if sorted(self.collected) != sorted(self.expected) or len(self.collected) != len(set(self.collected)):
            self.collection_rejected = True
            items[:] = []          # never execute a collection that differs from the trusted IDs

    def pytest_deselected(self, items):
        self.deselected.extend(i.nodeid for i in items)

    def pytest_collectreport(self, report):
        if report.failed:
            self.errors.append(report.nodeid or "<root>")

    def pytest_runtest_logreport(self, report):
        nid = report.nodeid
        if nid not in self.expected:
            self.unexpected_nodes.append(nid)
        ph = self.phases.setdefault(nid, {})
        if report.when in ph:
            self.duplicate_phase_reports.append([nid, report.when])
        if hasattr(report, "wasxfail"):
            out = "xfailed" if report.skipped else "xpassed"
        else:
            out = report.outcome
        ph[report.when] = out
        self.durations.setdefault(nid, {})[report.when] = round(float(report.duration), 3)

    def outcomes(self) -> dict:
        """Legacy per-node summary: 'passed' only when setup, call and teardown each passed exactly once."""
        out = {}
        for nid, ph in self.phases.items():
            if set(ph) == set(PHASES) and all(ph[w] == "passed" for w in PHASES):
                out[nid] = "passed"
            else:
                bad = [f"{w}:{ph.get(w, 'missing')}" for w in PHASES if ph.get(w) != "passed"]
                out[nid] = ",".join(bad) or "incomplete"
        return out


def main():
    result = {"ok": False, "interpreter": sys.executable, "checks": {k: False for k in CHECKS}}
    c = result["checks"]
    # 0 ------------------------------------------------------------------------------------------
    stdlib_path = list(sys.path)
    try:
        kb = _load_bootstrap()
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"bootstrap unavailable: {type(exc).__name__}: {exc}"
        _emit(result, 1)
    gate = kb.ImportGate()
    sys.meta_path.insert(0, gate)
    try:   # R2: pinned trust references (read + SHA-256 + literal parse; never imported)
        kref = kb.kernel_trust_reference()
        rref = kb.runner_trust_reference()
        pref = kb.platform_data_reference()
    except (kb.TrustError, OSError, ValueError) as exc:
        result["error"] = f"trust reference: {type(exc).__name__}: {exc}"
        _emit(result, 1)
    result["trust_references"] = {"kernel_reference_sha256": kb.KERNEL_TRUST_REFERENCE_SHA256,
                                  "runner_reference_sha256": kb.RUNNER_TRUST_REFERENCE_SHA256,
                                  "platform_data_reference_sha256": kb.PLATFORM_DATA_REFERENCE_SHA256}
    # R3 (DEF-R2-01): admit exactly the pinned CPython platform-data module, through the gate's verifying loader,
    # BEFORE any third-party code can run. A discrepancy leaves it untrusted (then denied like any other name).
    platform_record = gate.trust_platform_data(pref, stdlib_dirs_=stdlib_path)
    platform_preloaded = pref["PLATFORM_DATA_MODULE"] in sys.modules
    # 1 ------------------------------------------------------------------------------------------
    try:
        with open(kb.VIEW_DEPS_MANIFEST, "rb") as fh:
            deps_raw = fh.read()
        deps_manifest = json.loads(deps_raw)
        interp = deps_manifest["interpreter"]
        real = os.path.realpath(sys.executable)
        with open(real, "rb") as fh:
            interp_sha = hashlib.sha256(fh.read()).hexdigest()
    except (OSError, ValueError, KeyError) as exc:
        result["error"] = f"dependency manifest unreadable: {type(exc).__name__}"
        _emit(result, 1)
    violations = kb.startup_violations(flags=sys.flags, path=stdlib_path, modules=sys.modules,
                                       dont_write_bytecode=sys.dont_write_bytecode, executable=sys.executable,
                                       version=sys.version_info, base_prefix=sys.base_prefix, argv=sys.argv)
    if real != interp.get("realpath") or interp_sha != interp.get("sha256"):
        violations.append("interpreter binary differs from the dependency manifest")
    result["startup"] = {"violations": violations, "sys_path": stdlib_path,
                         "flags": {"isolated": sys.flags.isolated, "no_site": sys.flags.no_site,
                                   "dont_write_bytecode": sys.dont_write_bytecode}}
    c["kf_startup_trusted"] = not violations
    if violations:
        result["error"] = "startup contract violated"
        _emit(result, 1)
    # 2 ------------------------------------------------------------------------------------------
    try:
        with open(kb.VIEW_KERNEL_MANIFEST, "rb") as fh:
            snap_raw = fh.read()
        snap = json.loads(snap_raw)
        root_fd = kb.open_dir_path(kb.VIEW_KERNEL_SRC)
        try:
            content = kb.verify_tree(root_fd, snap["files"])
        finally:
            os.close(root_fd)
        if kb.tree_digest(snap["files"]) != snap["tree_sha256"]:
            raise kb.TrustError("snapshot tree digest differs")
        for bad in ("orchestra/__init__.py", "tests/conftest.py", ".git", ".env", "pyproject.toml", "CLAUDE.md"):
            if bad in content or any(r.startswith(bad + "/") for r in content):
                raise kb.TrustError(f"forbidden path in snapshot: {bad}")
        if not (os.statvfs(kb.VIEW_KERNEL_SRC).f_flag & os.ST_RDONLY) or os.access(kb.VIEW_KERNEL_SRC, os.W_OK):
            raise kb.TrustError("snapshot is writable")
        # R2 (A2): the expected IDs are the PINNED reference's 68 IDs; the snapshot manifest and the manifest bytes
        # must equal the reference (never trust a manifest only because it is internally consistent)
        ref_problems = kb.snapshot_reference_problems(snap["files"], kref) + \
            kb.test_manifest_problems(content[kb.TEST_MANIFEST_REL], kref)
        if ref_problems or snap["tree_sha256"] != kref["KERNEL_SNAPSHOT_TREE_SHA256"]:
            raise kb.TrustError("snapshot differs from the trusted reference: " + "; ".join(ref_problems[:3]))
        expected = list(kref["KERNEL_TEST_NODEIDS"])
        result["manifest_sha256"] = hashlib.sha256(snap_raw).hexdigest()
        result["snapshot_tree_sha256"] = snap["tree_sha256"]
        result["test_manifest_sha256"] = hashlib.sha256(content[kb.TEST_MANIFEST_REL]).hexdigest()
        result["test_manifest_count"] = len(expected)
        c["kf_snapshot_manifest_verified"] = True
        c["kf_trusted_reference_verified"] = True
    except (OSError, ValueError, KeyError, kb.TrustError) as exc:
        result["error"] = f"snapshot: {type(exc).__name__}: {exc}"
        _emit(result, 1)
    # 3 ------------------------------------------------------------------------------------------
    try:
        with open(kb.VIEW_LOCK, "rb") as fh:
            lock = kb.load_kernel_lock(fh.read())     # exact bytes only (fixed SHA-256 + embedded contract)
        view_fd = kb.open_dir_path(kb.VIEW_DEPS)
        snap_fd = kb.open_dir_path(kb.VIEW_SNAPSHOT)
        try:
            # R3: the view must already be on the read-only snapshot mount; never remounted or relaxed here
            mount = kb.view_mount_problems(view_fd, snap_fd)
            if mount:
                raise kb.TrustError("; ".join(mount))
            dv = kb.verify_dependency_view(view_fd, deps_manifest, lock)
        finally:
            os.close(snap_fd)
            os.close(view_fd)
        result["dependency_tree_sha256"] = dv["tree_sha256"]
        result["dependency_lock_sha256"] = dv["lock_sha256"]
        result["dependency_wheelhouse_sha256"] = dv["wheelhouse_sha256"]
        result["dependency_manifest_sha256"] = hashlib.sha256(deps_raw).hexdigest()
        c["kf_dependencies_verified"] = True
    except (OSError, ValueError, KeyError, kb.TrustError) as exc:
        result["error"] = f"dependencies: {type(exc).__name__}: {exc}"
        _emit(result, 1)
    # 4 ------------------------------------------------------------------------------------------
    sys.path[:] = stdlib_path + [kb.VIEW_KERNEL_SRC, kb.VIEW_DEPS]
    spec = importlib.machinery.PathFinder.find_spec("orchestra", sys.path)
    locations = list(spec.submodule_search_locations or []) if spec else []
    if spec is None or spec.origin not in (None, "namespace") or locations != [kb.VIEW_KERNEL_SRC + "/orchestra"]:
        result["error"] = f"orchestra namespace resolves to {locations!r}"
        _emit(result, 1)
    test_modules = {n.split("::")[0].rsplit("/", 1)[-1][:-3] for n in expected}
    # R2: the gate must still refuse a non-stdlib name right before it opens (no import is performed)
    probe_name = sorted(dv["import_names"])[0]
    try:
        gate.find_spec(probe_name)
        refused = False
    except ModuleNotFoundError:
        refused = True
    result["import_gate_before_open"] = {"probe_name": probe_name, "refused": refused,
                                         "third_party_loaded": sorted(m for m in sys.modules if m.partition(".")[0]
                                                                      in set(dv["import_names"]))}
    c["kf_import_gate_effective_before_open"] = refused and result["import_gate_before_open"]["third_party_loaded"] == []
    gate.open(set(dv["import_names"]) | {"orchestra", "conftest", "kernel_testlib"} | test_modules)
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    os.environ["EMPIRE_KERNEL_FOUNDATION_PROBE"] = "1"
    for k in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH", "PYTHONSTARTUP"):
        os.environ.pop(k, None)
    os.chdir(kb.VIEW_KERNEL_SRC)
    # 5 ------------------------------------------------------------------------------------------
    try:
        import pytest  # noqa: PLC0415 - only after startup, snapshot and dependency verification
    except ImportError as exc:
        result["error"] = f"pytest unavailable: {exc}"
        _emit(result, 1)
    tests_dir = kb.VIEW_KERNEL_SRC + "/tests/kernel"
    fixed_args = ["-c", tests_dir + "/pytest.ini", "--rootdir", kb.VIEW_KERNEL_SRC, "--confcutdir", tests_dir,
                  "-p", "no:cacheprovider", "--assert=plain", "-q", tests_dir]
    col = Collector(expected)
    rc = pytest.main(list(fixed_args), plugins=[col])
    col.settings["inifile_ok"] = col.settings.get("inifile") == tests_dir + "/pytest.ini"
    outcomes = col.outcomes()
    result["pytest_exit"] = int(rc)
    result["pytest_argv"] = fixed_args
    result["pytest_settings"] = col.settings
    result["collected"] = col.collected
    result["outcomes"] = outcomes
    result["phases"] = col.phases
    result["phase_durations"] = col.durations
    counts = {}
    for o in outcomes.values():
        counts[o] = counts.get(o, 0) + 1
    result["summary"] = {"collected": len(col.collected), "expected": len(expected), "outcomes": counts,
                         "deselected": len(col.deselected), "collection_errors": col.errors,
                         "collection_rejected": col.collection_rejected,
                         "duplicate_phase_reports": col.duplicate_phase_reports[:20],
                         "unexpected_nodes": col.unexpected_nodes[:20]}
    phase_values = [v for ph in col.phases.values() for v in ph.values()]
    c["kf_tests_collected_match_manifest"] = (sorted(col.collected) == sorted(expected) and len(col.collected) == len(expected)
                                              and not col.errors and not col.collection_rejected)
    c["kf_no_skipped_or_deselected_tests"] = (not col.deselected
                                             and not [o for o in phase_values if o in ("skipped", "xfailed", "xpassed")])
    c["kf_test_phases_complete"] = (sorted(col.phases) == sorted(expected) and not col.duplicate_phase_reports
                                    and not col.unexpected_nodes
                                    and all(set(ph) == set(PHASES) and all(ph[w] == "passed" for w in PHASES)
                                            for ph in col.phases.values()))
    c["kf_tests_all_passed"] = (int(rc) == 0 and set(outcomes) == set(expected) and c["kf_test_phases_complete"]
                                and all(o == "passed" for o in outcomes.values()))
    # 5b -----------------------------------------------------------------------------------------
    try:
        cspec = importlib.util.spec_from_file_location("empire_kernel_qualification_controls", CONTROLS_PATH)
        cmod = importlib.util.module_from_spec(cspec)
        cspec.loader.exec_module(cmod)
        controls = cmod.run_all(lock, rref, kb.VIEW_DEPS, col.settings)
    except Exception as exc:  # noqa: BLE001 - recorded, every control check stays False
        controls = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
    result["controls"] = controls
    for check, key in (("kf_q08_live_identity", "q08_live_identity"), ("kf_q09_native_extensions", "q09_native_extensions"),
                       ("kf_q10_system_libpq", "q10_system_libpq"), ("kf_q11_resources_metadata", "q11_resources_metadata"),
                       ("kf_q13_migration_rollback", "q13_migration_rollback")):
        c[check] = (controls.get(key) or {}).get("ok") is True
    mod = sys.modules.get("orchestra")
    c["kf_legacy_init_not_imported"] = (mod is not None and getattr(mod, "__file__", None) is None
                                        and list(getattr(mod, "__path__", [])) == [kb.VIEW_KERNEL_SRC + "/orchestra"]
                                        and not [m for m in sys.modules if m.startswith("orchestra.")
                                                 and not (m == "orchestra.kernel" or m.startswith("orchestra.kernel."))])
    # 6 ------------------------------------------------------------------------------------------
    roots = tuple(stdlib_path) + (kb.VIEW_KERNEL_SRC, kb.VIEW_DEPS, os.path.dirname(BOOTSTRAP_PATH),
                                  os.path.dirname(CONTROLS_PATH))
    loc = kb.module_location_violations(dict(sys.modules), roots)
    result["import_gate"] = {"denied": sorted(set(gate.denied)), "location_violations": loc[:50]}
    c["kf_import_locations_trusted"] = not loc and not [m for m in kb.STARTUP_HOOK_MODULES if m in sys.modules]
    # R3: the platform-data module that was actually consumed is the one the verifying loader executed
    pmod = sys.modules.get(pref["PLATFORM_DATA_MODULE"])
    pspec = getattr(pmod, "__spec__", None)
    result["platform_data"] = dict(platform_record)
    c["kf_platform_data_trusted"] = (not platform_preloaded and pmod is not None
                                     and platform_record["trusted"] is True and platform_record["loaded"] is True
                                     and not platform_record["problems"] and not platform_record["load_problems"]
                                     and getattr(pspec, "loader", None) is gate.platform_loader
                                     and getattr(pspec, "cached", "x") is None
                                     and getattr(pmod, "__file__", None) == pref["PLATFORM_DATA_SOURCE"]
                                     and not [d for d in gate.denied if d.startswith("_sysconfigdata")])
    result["ok"] = all(c[k] is True for k in CHECKS)
    _emit(result, 0 if result["ok"] else 1)


if __name__ == "__main__":
    main()
