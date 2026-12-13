"""kernel-foundation mode contract (harness 0.5.3, Stage 01B-2A, updated in 01B-2A-R1, -R2 and -R3) —
synthetic receipts only.

STATUS: written in Stage 01B-2A, extended in 01B-2A-R1 (F02 startup/dependency/import facts, F03 trust
mount facts), in 01B-2A-R2 (lock binding) and in 01B-2A-R3 (producer 0.5.3; the dependency manifest is a
``kernel-deps-view/3`` direct-wheel manifest derived from the REAL Architect lock, hash-only), NOT EXECUTED in
any of these stages (execution
of new code was not authorized). No dependency plan is patched any more. These tests need no database, no Kernel dependency and no privileges: they build a
self-consistent kernel-foundation evidence directory from the existing receipt fixtures and check
that BOTH verifiers (producer ``evidence.verify_receipt`` and the stdlib-only ``independent_verifier``)
accept it, and reject every listed forgery (F09/F10 of the 01B-2A matrix).
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
import unittest

from empire_harness import evidence, independent_verifier as iv, kernel_bootstrap as kb, kernel_foundation as kf
from empire_harness import receipt_policy as rp
from empire_harness.tests import kernel_lock_fixtures as klf, receipt_fixtures as rf
from empire_harness.common import HARNESS_VERSION

KMODE = "kernel-foundation"
# synthetic node IDs named after the critical behaviours the 01B-2A directive lists (wrong revision,
# failed migration, wrong identity, real adapter); the real IDs live in tests/kernel/MANIFEST.json
_REF = kb.kernel_trust_reference()        # 01B-2B-R2: the pinned 68-ID manifest and approved snapshot contents
_RUN = kb.runner_trust_reference()
CRITICAL = {"wrong_identity": "tests/kernel/test_f02_identity_guard.py::test_each_wrong_identity_field_means_zero_mutations",
            "failed_migration": "tests/kernel/test_f08_failures.py::test_alembic_failure_rolls_back_and_reports_typed_error",
            "wrong_revision": "tests/kernel/test_f05_health.py::test_degraded_on_wrong_revision_missing_objects_or_row",
            "real_adapter": "tests/kernel/test_f06_fakes_types.py::test_container_builds_fakes_and_denies_real_adapters_before_construction"}
NODEIDS = list(_REF["KERNEL_TEST_NODEIDS"])
assert set(CRITICAL.values()) <= set(NODEIDS)
PROBE_CHECKS = kf.PROBE_CHECKS
FLAGS = ["-I", "-S", "-B"]
TRUST_LINE = ("99 86 0:54 / /harness/trust rw,nosuid,nodev,noexec,relatime - tmpfs empire-harness-trust "
              "rw,size=64k,nr_inodes=16,mode=755\n")
TRUST_ATTEMPTS = ("create_in_trust_root", "create_in_descriptor_dir", "open_descriptor_for_write", "chmod_descriptor",
                  "unlink_descriptor", "rename_descriptor_dir", "rmdir_descriptor_dir", "replace_descriptor_by_rename",
                  "symlink_in_trust_root", "mkdir_in_trust_root")


def _sha(b) -> str:
    return hashlib.sha256(b.encode() if isinstance(b, str) else b).hexdigest()


def _snapshot() -> dict:
    files = {rel: {"sha256": f["sha256"], "size": f["size"], "mode": "0444", "source_mode": f["source_mode"]}
             for rel, f in _REF["KERNEL_SNAPSHOT_FILES"].items()}
    tree = _sha("".join(f"{k}\0{v['sha256']}\n" for k, v in sorted(files.items())))
    return {"contract": kf.CONTRACT_VERSION, "files": files, "count": len(files), "tree_sha256": tree}


def _deps() -> dict:
    """R3: a self-consistent kernel-deps-view/3 (direct-wheel) manifest for the REAL lock (kernel_lock_fixtures)."""
    return klf.real_manifest()


def _trust_probe(role) -> dict:
    return {"ok": True, "role": role, "uid": 26 if role == "pg" else 65534, "descriptor_readable": True,
            "descriptor_unchanged": True, "trust_listing_exact": True,
            "attempts": {a: ("EROFS" if role == "kernel" else "EACCES") for a in TRUST_ATTEMPTS}}


_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
_MANIFEST: list = []


def manifest_bytes() -> bytes:
    """The exact trusted manifest bytes, read lazily from the repository (absent in the *.py-only sandbox
    snapshot, so every test that needs it is classified host-only; the module itself stays importable)."""
    if not _MANIFEST:
        with open(os.path.join(_REPO, _REF["KERNEL_TEST_MANIFEST_REL"]), "rb") as fh:
            _MANIFEST.append(fh.read())
    return _MANIFEST[0]


def _tests() -> dict:
    return json.loads(manifest_bytes())


def _lock() -> dict:
    return kf.read_kernel_lock()[0]


def controls() -> dict:
    """Synthetic qualification-control records that satisfy the 0.5.5 contract (NEVER evidence of execution)."""
    from empire_harness import kernel_evidence as ke
    lock = _lock()
    mods = []
    for i, p in enumerate(ke.native_plan(lock)):
        path = kb.VIEW_DEPS + "/" + p["relpath"]
        mods.append({"distribution": p["distribution"], "version": p["version"], "module": p["module"], "relpath": p["relpath"],
                     "path": path, "loader": "ExtensionFileLoader", "extension_loader": True, "sha256": p["sha256"],
                     "size": p["size"], "functional": copy.deepcopy(ke.FUNCTIONAL[p["module"]]), "functional_ok": True,
                     "mapped": [{"path": path, "dev": "fe:00", "inode": 5000 + i, "deleted": False}], "inode": 5000 + i,
                     "ok": True})
    ctx = {"Uid": "65534\t65534\t65534\t65534", "Gid": "65534\t65534\t65534\t65534", "CapEff": "0000000000000000",
           "CapPrm": "0000000000000000", "CapBnd": "0000000000000000", "NoNewPrivs": "1", "Seccomp": "2"}
    q09 = {"ok": True, "modules": mods, "context": ctx, "expected_modules": [m["module"] for m in mods],
           "view_read_only": True, "sqlalchemy_has_cyextension": True, "privilege_context_ok": True}
    lib = {"path": _RUN["LIBPQ_PATH"], "dev": _RUN["LIBPQ_DEV_MAJOR_MINOR"], "inode": _RUN["LIBPQ_INODE"], "deleted": False}
    q10 = {"ok": True, "psycopg_version": _RUN["PSYCOPG_VERSION"], "pq_impl": _RUN["PSYCOPG_PQ_IMPL"],
           "libpq_version": _RUN["LIBPQ_VERSION_NUM"], "psycopg_file": kb.VIEW_DEPS + "/psycopg/__init__.py",
           "alternative_modules_loaded": [], "mapped": [lib],
           "mapped_file": {"path": _RUN["LIBPQ_PATH"], "dev": _RUN["LIBPQ_DEV_MAJOR_MINOR"], "inode": _RUN["LIBPQ_INODE"],
                           "sha256": _RUN["LIBPQ_SHA256"], "size": _RUN["LIBPQ_SIZE"]}}
    dists = []
    for n, d in sorted(lock["distributions"].items()):
        info = [r for r in d["payload_files"] if r.endswith(".dist-info/METADATA")][0].rsplit("/", 1)[0]
        dists.append({"name": n, "version": d["version"], "metadata_path": kb.VIEW_DEPS + "/" + info, "files_is_none": True})
    pl = lock["distributions"]["alembic"]["payload_files"]
    pre = "alembic/templates/generic/"
    res = {r: {"sha256": m["sha256"], "size": m["size"], "match": True} for r, m in pl.items() if r.startswith(pre)}
    settings = {"assertmode": "plain", "cacheprovider_registered": False, "plugin_autoload_disabled": True,
                "inifile": kb.VIEW_KERNEL_SRC + "/tests/kernel/pytest.ini", "rootdir": kb.VIEW_KERNEL_SRC,
                "plugins": ["python"], "inifile_ok": True}
    q11 = {"ok": True, "distributions": sorted(dists, key=lambda x: x["name"].lower()), "all_search_paths_under_view": True,
           "distributions_ok": True, "alembic_resources": res, "alembic_template_listing": sorted(r[len(pre):] for r in res),
           "alembic_resources_ok": True, "mako_render": "40 + 2 = 42|&lt;k&amp;q&gt;", "mako_ok": True,
           "pytest_version": lock["distributions"]["pytest"]["version"], "pluggy_version": lock["distributions"]["pluggy"]["version"],
           "pytest_settings": settings, "pytest_ok": True}
    q08 = {"ok": True, "before": {"session_user": "kernel_migrator", "current_user": "kernel_migrator"},
           "after": {"session_user": "kernel_migrator", "current_user": "kernel_owner"}, "backend_pid_stable": True,
           "guard_mutations": 1, "wrong_identity": {"verify": "IdentityMismatch", "mutate": "MutationDenied", "mutations": 0}}
    head = {"revision": ["0001_kernel_baseline"], "inventory_sha256": "a" * 64,
            "kernel_info": [{"singleton": 1, "contract": "orchestra-kernel/1", "schema_revision": "0001_kernel_baseline"}],
            "state": "head"}
    base = {"revision": None, "inventory_sha256": "b" * 64, "kernel_info": [], "state": "base"}
    q13 = {"ok": True, "pre": copy.deepcopy(head), "base": copy.deepcopy(base),
           "steps": [{"step": "downgrade_to_base", "result": True}, {"step": "upgrade_control", "result": True, "noop": False},
                     {"step": "downgrade_control", "result": True, "noop": False}, {"step": "restore_head", "result": True}],
           "in_transaction": {"revision": ["0001_kernel_baseline"], "inventory_is_head": True, "inventory_sha256": "a" * 64,
                              "guard_mutations": 1},
           "failure": {"raised": "MigrationFailed",
                       "message": "upgrade failed (QualificationInjectedFailure); transaction rolled back"},
           "after_failure": copy.deepcopy(base), "after_upgrade": copy.deepcopy(head), "after_downgrade": copy.deepcopy(base),
           "final": copy.deepcopy(head)}
    return {"q08_live_identity": q08, "q09_native_extensions": q09, "q10_system_libpq": q10,
            "q11_resources_metadata": q11, "q13_migration_rollback": q13}, settings


def _inventory(phase) -> dict:
    return {"role": "inventory", "phase": phase, "ok": True, "close_rc": 0, "digest": "d" * 64,
            "sections": {"roles": [["kernel_migrator"], ["kernel_owner"], ["kernel_runtime"], ["postgres"]],
                         "sentinel": [["alpha", 1], ["beta", 2], ["gamma", 3]]}}


def platform_record() -> dict:
    """R3: the probe's record of the trusted CPython platform-data module, as a genuine 0.5.6 run reports it."""
    pref = kb.platform_data_reference()
    return {"name": pref["PLATFORM_DATA_MODULE"], "source": pref["PLATFORM_DATA_SOURCE"], "sha256": pref["PLATFORM_DATA_SHA256"],
            "size": pref["PLATFORM_DATA_SIZE"], "trusted": True, "loaded": True, "loader": kb.PLATFORM_DATA_LOADER,
            "problems": [], "load_problems": [], "pyc_consulted": False}


def ke_argv():
    from empire_harness import kernel_evidence as ke
    return ke.FIXED_PYTEST_ARGV


def build(mut=None) -> tuple[dict, dict]:
    """Self-consistent kernel-foundation (receipt, files). ``mut(ctx)`` edits the raw pieces
    (snapshot, deps, tests, probe, inv_before, inv_after, raw, section) before everything is derived."""
    receipt, files = rf.build("postgres-smoke")
    snap = _snapshot()
    deps = _deps()
    ctrl, settings = controls()
    pins = {"kernel_reference_sha256": kb.KERNEL_TRUST_REFERENCE_SHA256, "runner_reference_sha256": kb.RUNNER_TRUST_REFERENCE_SHA256,
            "platform_data_reference_sha256": kb.PLATFORM_DATA_REFERENCE_SHA256}
    probe = {"ok": True, "interpreter": kf.APPROVED_INTERPRETER, "collected": list(NODEIDS),
             "dependency_tree_sha256": deps["tree_sha256"], "dependency_lock_sha256": kb.KERNEL_LOCK_SHA256,
             "dependency_wheelhouse_sha256": kb.KERNEL_WHEELHOUSE_SHA256,
             "startup": {"violations": [], "sys_path": [], "flags": {"isolated": 1, "no_site": 1, "dont_write_bytecode": True}},
             "import_gate": {"denied": ["psycopg_c", "psycopg_binary"], "location_violations": []},
             "outcomes": {n: "passed" for n in NODEIDS}, "snapshot_tree_sha256": snap["tree_sha256"],
             "manifest_sha256": "e" * 64, "pytest_exit": 0, "checks": {k: True for k in PROBE_CHECKS},
             "summary": {"collected": len(NODEIDS), "expected": len(NODEIDS), "outcomes": {"passed": len(NODEIDS)},
                         "deselected": 0, "collection_errors": [], "collection_rejected": False,
                         "duplicate_phase_reports": [], "unexpected_nodes": []},
             "phases": {n: {"setup": "passed", "call": "passed", "teardown": "passed"} for n in NODEIDS},
             "test_manifest_count": len(NODEIDS), "test_manifest_sha256": _REF["KERNEL_TEST_MANIFEST_SHA256"],
             "pytest_argv": list(ke_argv()), "pytest_settings": settings, "trust_references": pins,
             "import_gate_before_open": {"probe_name": "alembic", "refused": True, "third_party_loaded": []},
             "controls": ctrl, "platform_data": platform_record()}
    ctx = {"snapshot": snap, "deps": deps, "tests": _tests(), "probe": probe,
           "trust_pg": _trust_probe("pg"), "trust_kernel": _trust_probe("kernel"),
           "trust_mount": {"uid": 0, "gid": 0, "mode": "0o755", "dev": 91, "harness_dev": 86, "pg_dev": 90,
                           "entries": [{"source": "empire-harness-trust", "fstype": "tmpfs",
                                        "options": ["nodev", "noexec", "nosuid", "relatime", "rw"]}]},
           "flags": list(FLAGS), "parent_mountinfo_after": None,
           "inv_before": _inventory("before"), "inv_after": _inventory("after"), "raw": None, "section": None,
           "probe_records": {}, "raw_probe_records": {}}
    ctx["raw"] = {
        "params": {"database": "kernel_0123456789ab"},
        "provision": {"sessions": [{"session": 1, "bootstrap_identity": {"backend_pid": 11}, "close_rc": 0},
                                   {"session": 2, "bootstrap_identity": {"backend_pid": 12}, "close_rc": 0}]},
        "descriptor": {"trusted_mode_owner": True, "descriptor_redacted": {"nonce": "abcd…"},
                       "path": "/harness/trust/kernel/descriptor.json"},
        "trust_seal": {"remount_rc": 0, "mountinfo": [TRUST_LINE.replace("rw,nosuid", "ro,nosuid").strip()]},
        "kernel_probe": None,
        "inventory": None,
        "teardown": {"ok": True}, "postgres_processes_after_teardown": [], "socket_listed_after_teardown": False,
        "pg_cgroup_membership": {"ok": True, "processes": [{"pid": 56, "comm": "postgres", "inside": True}], "outside": []},
    }
    ctx["section"] = {"status": "PASS", "contract": kf.CONTRACT_VERSION, "min_harness_version": kf.MODE_HARNESS_VERSION,
                      "interpreter": kf.APPROVED_INTERPRETER, "snapshot": None, "dependencies": {}, "test_manifest": {},
                      "tests": None, "inventory": None, "teardown_ok": True, "durability_claim": "none",
                      "dependency_lock_sha256": kb.KERNEL_LOCK_SHA256,
                      "dependency_wheelhouse_sha256": kb.KERNEL_WHEELHOUSE_SHA256, "dependency_source": kb.DEPS_SOURCE_TYPE}
    if mut:
        mut(ctx)
    raw, sec, probe = ctx["raw"], ctx["section"], ctx["probe"]
    if raw["kernel_probe"] is None:
        raw["kernel_probe"] = {k: copy.deepcopy(probe.get(k)) for k in kf.PROBE_RELAY_KEYS}
    if raw["inventory"] is None:
        raw["inventory"] = {"before_digest": ctx["inv_before"]["digest"], "after_digest": ctx["inv_after"]["digest"],
                            "differing_sections": []}
    if sec["snapshot"] is None:
        sec["snapshot"] = {"tree_sha256": ctx["snapshot"]["tree_sha256"], "count": ctx["snapshot"]["count"]}
    if sec["tests"] is None:
        sec["tests"] = {"collected": len(probe["collected"]), "outcomes": copy.deepcopy((probe.get("summary") or {}).get("outcomes")),
                        "pytest_exit": 0}
    if sec["test_manifest"] == {}:
        sec["test_manifest"] = {"count": _REF["KERNEL_TEST_COUNT"], "sha256": _REF["KERNEL_TEST_MANIFEST_SHA256"],
                                "source": "snapshot:" + _REF["KERNEL_TEST_MANIFEST_REL"]}
    sec.setdefault("trust_references", copy.deepcopy(pins))
    if sec["inventory"] is None:
        sec["inventory"] = dict(raw["inventory"])

    for name in rp.PROBES["postgres-smoke"]:
        if name not in rp.PROBES[KMODE]:
            files.pop(f"files/probes/{name}.stdout.txt", None)
            files.pop(f"files/probes/{name}.stderr.txt", None)
    files["files/probes/kf_provision.stdout.txt"] = json.dumps({"role": "provision", "ok": True}) + "\n"
    files["files/probes/kf_inventory_before.stdout.txt"] = json.dumps(ctx["inv_before"]) + "\n"
    files["files/probes/kf_inventory_after.stdout.txt"] = json.dumps(ctx["inv_after"]) + "\n"
    files["files/probes/kernel_foundation.stdout.txt"] = "57 passed\n" + json.dumps(probe, sort_keys=True) + "\n"
    files["files/probes/pg_teardown.stdout.txt"] = json.dumps({"role": "teardown", "ok": True}) + "\n"
    files["files/probes/kf_trust_pg.stdout.txt"] = json.dumps(ctx["trust_pg"]) + "\n"
    files["files/probes/kf_trust_kernel.stdout.txt"] = json.dumps(ctx["trust_kernel"]) + "\n"
    for name in ("kf_provision", "kf_trust_pg", "kf_inventory_before", "kf_trust_kernel", "kf_inventory_after",
                 "kernel_foundation", "pg_teardown"):
        files.setdefault(f"files/probes/{name}.stderr.txt", "")
    files["files/kernel_snapshot_manifest.json"] = json.dumps(ctx["snapshot"])
    files["files/kernel_dependency_manifest.json"] = json.dumps(ctx["deps"])
    # exact trusted bytes unless a test edited the manifest
    files["files/kernel_test_manifest.json"] = (manifest_bytes().decode() if ctx["tests"] == json.loads(manifest_bytes())
                                                else json.dumps(ctx["tests"]))

    commands = [c for c in receipt["commands"] if "probe" not in c]
    raw_probes = {}
    fl = ctx["flags"]
    commands[0]["argv"] = ["/usr/bin/unshare", "--mount", "--", "/usr/bin/python3", *fl,
                           "/run/snapshot/empire_harness/child_bootstrap.py"]
    for name in rp.PROBES[KMODE]:
        pg_role = name in ("kf_provision", "kf_trust_pg", "kf_inventory_before", "kf_inventory_after", "pg_teardown")
        py = kf.APPROVED_INTERPRETER if name == "kernel_foundation" else "/usr/bin/python3"
        argv = ["/usr/bin/python3", *fl, "/harness/snapshot/empire_harness/privilege_drop.py", "--uid", "0", "--",
                py, *fl, f"/harness/snapshot/empire_harness/{name}.py"]
        # 01B-2B-R1: one raw probe record per probe (the ordinary terminal-state contract) and a command record
        # bound to it field by field; probe_records mutates the command record only, raw_probe_records the raw one
        rawrec = {"argv": argv, "uid": rf.PG_UID if pg_role else rf.UID, "gid": rf.GID,
                  "profile": "ipc" if (pg_role or name == "kernel_foundation") else "probe", "seccomp": True,
                  "seconds": 0.1, "stdout_total": 10, "stderr_total": 0, **copy.deepcopy(rp.expected_terminal(KMODE, name)),
                  "stdout": files[f"files/probes/{name}.stdout.txt"], "stderr": files[f"files/probes/{name}.stderr.txt"],
                  "result": None, "orphans_reaped": [], "termination_budget": None, "attestation": None}
        rawrec.update(ctx["raw_probe_records"].get(name, {}))
        raw_probes[name] = rawrec
        rec = {"probe": name, **{k: copy.deepcopy(rawrec[k]) for k in rp.RAW_BOUND_FIELDS + rp.TERMINAL_FIELDS_ADDED},
               "stdout_sha256": _sha(files[f"files/probes/{name}.stdout.txt"]),
               "stderr_sha256": _sha(files[f"files/probes/{name}.stderr.txt"])}
        rec.update(ctx["probe_records"].get(name, {}))
        commands.append(rec)
    receipt["commands"] = commands
    br = json.loads(files["files/bootstrap_result.json"])
    br["probes"] = raw_probes
    br.pop("postgres", None)
    br["kernel_foundation"] = raw
    br["trust_mount"] = ctx["trust_mount"]
    final = rf.final_mi("postgres-smoke") + TRUST_LINE
    br["child_mountinfo_final"] = final
    files["files/child_mountinfo_final.txt"] = final
    br["private_root"]["mountpoints"] = sorted(l.split(" ")[4] for l in final.splitlines())
    receipt["child_mount_table"]["sha256_final"] = _sha(final)
    receipt["child_mount_table"]["private_root_mountpoints"] = br["private_root"]["mountpoints"]
    if ctx["parent_mountinfo_after"] is not None:
        files["files/parent_mountinfo_after.txt"] = ctx["parent_mountinfo_after"]
    files["files/bootstrap_result.json"] = json.dumps(br)
    receipt.update(mode=KMODE, postgres_smoke={"status": "NOT_RUN_IN_THIS_MODE"}, kernel_foundation=sec,
                   harness={"version": HARNESS_VERSION})
    receipt["checks"] = {k: True for k in rp.required_checks(KMODE, None)}
    return receipt, files


class _KernelBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.n = 0

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, mut=None, receipt_mut=None, files_mut=None) -> str:
        prev = os.path.join(self.tmp.name, f"k{self.n}")
        if os.path.isdir(prev):
            shutil.rmtree(prev)
        self.n += 1
        d = os.path.join(self.tmp.name, f"k{self.n}")
        os.makedirs(d, mode=0o700)
        receipt, files = build(mut)
        if files_mut:
            files_mut(files)
        w = evidence.EvidenceWriter(d)
        for rel, content in files.items():
            w.add(rel, content)
        if receipt_mut:
            receipt = copy.deepcopy(receipt)
            receipt_mut(receipt)
        return str(w.finalize(receipt, "synthetic kernel-foundation summary\n", validate=False))

    def verdicts(self, p):
        return evidence.verify_receipt(p), iv.assess(p)

    def assert_both_reject(self, p, label):
        rep, a = self.verdicts(p)
        self.assertFalse(rep["ok"] or rep["acceptance_eligible"], f"{label}: producer verifier accepted: {rep['errors']}")
        self.assertTrue(a["errors"], f"{label}: independent verifier accepted")
        self.assertFalse(a["acceptance_eligible"], label)



class KernelModeContract(_KernelBase):
    # -------------------------------------------------------------------------------- positive control
    def test_consistent_kernel_receipt_is_accepted_by_both(self):
        rep, a = self.verdicts(self.write())
        self.assertEqual(rep["errors"], [])
        self.assertTrue(rep["ok"] and rep["acceptance_eligible"])
        self.assertEqual(a["errors"], [])
        self.assertTrue(a["acceptance_eligible"])

    def test_mode_constants_agree(self):
        self.assertEqual(tuple(rp.PROBES[KMODE]), kf.PROBES)
        self.assertEqual(tuple(iv.PROBES[KMODE]), kf.PROBES)
        self.assertEqual(rp.CHILD_KF[len(rp.CHILD_COMMON):] + rp.CHILD_KF_R3, kf.CHILD_CHECKS)
        self.assertEqual(list(iv.RULES["child_kf"]) + ["kf_platform_data_trusted"], list(kf.CHILD_CHECKS))
        self.assertEqual(set(iv.KF_ALLOWLIST), set(kf.SNAPSHOT_ALLOWLIST))
        self.assertEqual(set(iv.KF_DEPENDENCIES), set(kf.DEPENDENCY_PLAN))
        self.assertEqual(set(rp.KF_FILES), set(kf.EVIDENCE_FILES))
        self.assertEqual(tuple(rp.KERNEL_MODE_PRODUCER_VERSIONS), iv.KF_PRODUCERS)
        self.assertNotIn("orchestra/__init__.py", kf.SNAPSHOT_ALLOWLIST)
        self.assertNotIn("tests/conftest.py", kf.SNAPSHOT_ALLOWLIST)

    # ------------------------------------------------------------------------ mode / producer confusion
    def test_unknown_mode_rejected(self):
        self.assert_both_reject(self.write(receipt_mut=lambda r: r.update(mode="kernel-foundation-x")), "unknown mode")

    def test_kernel_mode_from_earlier_producer_rejected(self):
        for v in ("0.4.2", "0.5.0", "0.5.1", "0.5.2"):   # earlier kernel receipts predate the R3 direct-wheel view
            self.assert_both_reject(self.write(receipt_mut=lambda r, v=v: r["harness"].update(version=v)), f"{v} kernel receipt")

    def test_kernel_receipt_relabelled_as_other_modes_rejected(self):
        for other in ("self-test", "postgres-smoke"):
            self.assert_both_reject(self.write(receipt_mut=lambda r, o=other: r.update(mode=o)), f"relabelled {other}")

    def test_other_mode_receipt_with_kernel_section_rejected(self):
        d = os.path.join(self.tmp.name, "pg")
        p = rf.write_run(d, "postgres-smoke", mutate=lambda r: r.update(kernel_foundation={"contract": kf.CONTRACT_VERSION}))
        self.assert_both_reject(p, "postgres-smoke with kernel section")

    def test_kernel_receipt_with_fault_rejected(self):
        self.assert_both_reject(self.write(receipt_mut=lambda r: r.update(fault_injection="ns-collision")), "kernel + fault")

    def test_kernel_receipt_with_postgres_smoke_result_rejected(self):
        self.assert_both_reject(self.write(receipt_mut=lambda r: r.update(postgres_smoke={"status": "PASS"})), "pg section")

    def test_section_of_another_contract_rejected(self):
        self.assert_both_reject(self.write(receipt_mut=lambda r: r["kernel_foundation"].update(contract="x/1")), "contract")

    # ------------------------------------------------------------------------------ probes / evidence
    def test_unknown_probe_rejected(self):
        def fm(files):
            files["files/probes/rogue_probe.stdout.txt"] = "{}\n"
            files["files/probes/rogue_probe.stderr.txt"] = ""
        self.assert_both_reject(self.write(files_mut=fm), "unknown probe evidence")

    def test_missing_kernel_evidence_file_rejected(self):
        self.assert_both_reject(self.write(files_mut=lambda f: f.pop("files/kernel_dependency_manifest.json")), "missing deps manifest")

    def test_probe_deadline_rejected(self):
        def m(ctx):
            ctx["probe_records"]["kernel_foundation"] = {"timed_out": True, "killed_reason": "deadline", "exit_code": -9}
        self.assert_both_reject(self.write(m), "kernel probe deadline")

    def test_cleanup_failure_rejected(self):
        self.assert_both_reject(self.write(receipt_mut=lambda r: r["cleanup"].update(ok=False)), "cleanup")

    # ------------------------------------------------------------------------------- snapshot tampering
    def test_extra_file_in_snapshot_rejected(self):
        def m(ctx):
            ctx["snapshot"]["files"]["orchestra/__init__.py"] = {"sha256": "0" * 64}
        self.assert_both_reject(self.write(m), "legacy init in snapshot")

    def test_snapshot_digest_seen_by_probe_differs_rejected(self):
        def m(ctx):
            ctx["probe"]["snapshot_tree_sha256"] = "f" * 64
        self.assert_both_reject(self.write(m), "tampered snapshot")

    # ----------------------------------------------------------------------------- test-result forgery
    def test_fabricated_counts_rejected(self):
        self.assert_both_reject(self.write(receipt_mut=lambda r: r["kernel_foundation"]["tests"].update(collected=999)), "counts")

    def test_missing_test_rejected(self):
        def m(ctx):
            ctx["probe"]["collected"] = NODEIDS[:-1]
            ctx["probe"]["outcomes"] = {n: "passed" for n in NODEIDS[:-1]}
        self.assert_both_reject(self.write(m), "test missing from collection")

    def test_extra_test_rejected(self):
        def m(ctx):
            ctx["probe"]["collected"] = NODEIDS + ["tests/kernel/test_f09_rogue.py::test_x"]
            ctx["probe"]["outcomes"] = {n: "passed" for n in ctx["probe"]["collected"]}
        self.assert_both_reject(self.write(m), "extra collected test")

    def test_skipped_critical_test_rejected(self):
        def m(ctx):
            ctx["probe"]["outcomes"][NODEIDS[0]] = "skipped"
        self.assert_both_reject(self.write(m), "skipped")

    def test_failed_critical_kernel_test_rejected(self):
        # wrong revision, failed migration, wrong identity and real adapter each surface as a failed
        # critical test; the receipt is rejected even if every label still claims success
        for label, node in CRITICAL.items():
            def m(ctx, n=node):
                ctx["probe"]["outcomes"][n] = "failed"
                ctx["probe"]["pytest_exit"] = 1
            self.assert_both_reject(self.write(m), f"failed {label}")

    def test_missing_hash_in_snapshot_manifest_rejected(self):
        def m(ctx):
            ctx["snapshot"]["files"]["orchestra/kernel/infrastructure/guards.py"].pop("sha256")
        self.assert_both_reject(self.write(m), "snapshot entry without hash")

    def test_raw_probe_and_bootstrap_disagree_rejected(self):
        def m(ctx):
            ctx["raw"]["kernel_probe"] = {"collected": NODEIDS, "outcomes": {n: "passed" for n in NODEIDS},
                                          "snapshot_tree_sha256": ctx["probe"]["snapshot_tree_sha256"], "pytest_exit": 0,
                                          "checks": {k: True for k in PROBE_CHECKS}}
            ctx["probe"]["outcomes"][NODEIDS[1]] = "failed"
        self.assert_both_reject(self.write(m), "raw probe vs bootstrap")

    def test_legacy_import_rejected(self):
        def m(ctx):
            ctx["probe"]["checks"]["kf_legacy_init_not_imported"] = False
        self.assert_both_reject(self.write(m), "legacy init imported")

    # ------------------------------------------------------------------------ dependencies / database
    def test_unapproved_dependency_rejected(self):
        def m(ctx):   # R2: a distribution missing from the view (derived fields rehashed)
            del ctx["deps"]["distributions"]["alembic"]
            klf.finish_manifest(ctx["deps"])
            ctx["probe"]["dependency_tree_sha256"] = ctx["deps"]["tree_sha256"]
        self.assert_both_reject(self.write(m), "missing alembic")

    def test_non_kernel_change_rejected(self):
        def m(ctx):
            ctx["inv_after"]["digest"] = "a" * 64
            ctx["inv_after"]["sections"]["roles"].append(["intruder"])
        self.assert_both_reject(self.write(m), "non-kernel objects changed")

    def test_sentinel_change_rejected(self):
        def m(ctx):
            ctx["inv_after"]["sections"]["sentinel"] = [["alpha", 9]]
            ctx["inv_after"]["digest"] = "b" * 64
        self.assert_both_reject(self.write(m), "sentinel changed")

    def test_untrusted_descriptor_rejected(self):
        self.assert_both_reject(self.write(lambda c: c["raw"]["descriptor"].update(trusted_mode_owner=False)), "descriptor")

    def test_teardown_failure_rejected(self):
        self.assert_both_reject(self.write(lambda c: c["raw"].update(teardown={"ok": False})), "teardown")

    def test_relabelled_false_check_rejected(self):
        def m(ctx):
            ctx["raw"]["pg_cgroup_membership"] = {"ok": False, "processes": [], "outside": [77]}
        self.assert_both_reject(self.write(m), "cgroup membership")



class KernelModeR1Contract(_KernelBase):
    """01B-2A-R1 additions: F02 (startup, flags, dependency view, import locations) and F03 (trust mount)."""

    def test_startup_violation_rejected(self):
        def m(ctx):
            ctx["probe"]["startup"]["violations"] = ["sys.flags.no_site != 1"]
        self.assert_both_reject(self.write(m), "startup violation hidden behind a true label")

    def test_probe_without_dash_S_rejected(self):
        self.assert_both_reject(self.write(lambda c: c.update(flags=["-I", "-B"])), "kernel-mode subprocess without -S")

    def test_dependency_view_seen_by_probe_differs_rejected(self):
        def m(ctx):
            ctx["probe"]["dependency_tree_sha256"] = "e" * 64
        self.assert_both_reject(self.write(m), "dependency view digest mismatch")

    def test_dependency_view_with_shadowing_package_rejected(self):
        def m(ctx):
            d = ctx["deps"]["distributions"]["pytest"]
            d["payload"]["json.py"] = {"sha256": "1" * 64, "size": 1}
            klf.finish_manifest(ctx["deps"])
            ctx["probe"]["dependency_tree_sha256"] = ctx["deps"]["tree_sha256"]
        self.assert_both_reject(self.write(m), "stdlib-shadowing file in the dependency view")

    def test_dependency_view_with_orchestra_collision_rejected(self):
        def m(ctx):
            d = ctx["deps"]["distributions"]["packaging"]
            d["payload"]["orchestra/__init__.py"] = {"sha256": "2" * 64, "size": 1}
            klf.finish_manifest(ctx["deps"])
            ctx["probe"]["dependency_tree_sha256"] = ctx["deps"]["tree_sha256"]
        self.assert_both_reject(self.write(m), "orchestra namespace collision in the dependency view")

    def test_unapproved_dependency_version_rejected(self):
        def m(ctx):
            ctx["deps"]["distributions"]["alembic"]["version"] = "9.9"
        self.assert_both_reject(self.write(m), "unapproved version")

    def test_import_from_untrusted_location_rejected(self):
        def m(ctx):
            ctx["probe"]["import_gate"]["location_violations"] = ["evil: loaded from '/usr/local/lib/python3.13/site-packages/evil.py'"]
        self.assert_both_reject(self.write(m), "module loaded outside trusted roots")

    def test_trust_mount_owned_by_postgres_rejected(self):
        self.assert_both_reject(self.write(lambda c: c["trust_mount"].update(uid=26)), "pg-owned trust mount")

    def test_trust_mount_sharing_the_pg_device_rejected(self):
        self.assert_both_reject(self.write(lambda c: c["trust_mount"].update(dev=90)), "descriptor on the pg tmpfs")

    def test_unsealed_trust_mount_rejected(self):
        def m(ctx):
            ctx["raw"]["trust_seal"]["mountinfo"] = [TRUST_LINE.strip()]
        self.assert_both_reject(self.write(m), "trust mount still read-write")

    def test_successful_trust_mutation_rejected(self):
        def m(ctx):
            ctx["trust_pg"]["attempts"]["rename_descriptor_dir"] = "SUCCEEDED"
        self.assert_both_reject(self.write(m), "pg uid renamed the descriptor directory")

    def test_trust_mount_left_after_teardown_rejected(self):
        def m(ctx):
            ctx["parent_mountinfo_after"] = rf.PARENT_MI + TRUST_LINE
        self.assert_both_reject(self.write(m), "trust mount leaked to the parent")


if __name__ == "__main__":
    unittest.main()
