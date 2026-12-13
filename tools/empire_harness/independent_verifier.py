#!/usr/bin/env python3
"""Independent receipt verifier — deliberately imports NOTHING from the harness package.

It re-states the v5 acceptance rules (Stages 01B-1-R .. -R3 and the R3 formal contract closure,
docs/specs/receipt-v5-contract.md) in its own code so that a bug in the producer
(launcher/evidence/receipt_policy/receipt_semantics) cannot silently make producer and verifier agree.
Unit tests compare its tables with the written contract (drift detection) and judge both verifiers
against independently defined expected outcomes; the checking logic itself is separate.

Usage:  python3 -I -B independent_verifier.py <receipt.json> [<receipt.json> ...]
Exit 0 only if every receipt is a structurally and semantically valid v5 receipt whose evidence matches
byte-for-byte and whose status is consistent with its own checks; exit 3 if a receipt is historical
(v1-v4) and its integrity verified (never acceptance-eligible); exit 1 otherwise.
Hashes prove integrity, not authenticity.

kernel-foundation receipts (harness 0.5.3, Stage 01B-2A-R3) additionally need the trusted local lock
``kernel_lock/kernel-wheel-candidate-lock.json`` next to this file (exact SHA-256 ``KF_LOCK_SHA256``); it
must be distributed together with this verifier. Without it such receipts are rejected (controlled
finding); the other modes never read it.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import sys

_COMMON_PARENT = ["parent_ns_unchanged", "parent_mountinfo_unchanged", "platform_outputs_unchanged", "no_host_process_left",
                  "cleanup_ok", "provenance_ok", "cgroup_limits_effective", "cgroup_empty_and_removed",
                  "fixture_positive_control_before", "fixture_positive_control_after", "bootstrap_output_within_bounds",
                  "child_result_parsed", "resource_envelope_qualified_before_launch", "bootstrap_termination_clean",
                  "required_evidence_complete"]
RULES = {
    "fault": _COMMON_PARENT + ["child_failed_with_expected_code", "probe_never_started"],
    "main_parent": _COMMON_PARENT + ["child_exit_zero", "child_ns_differs_from_parent", "seccomp_loaded_matches_reviewed_policy",
                                     "resource_calibration_enforced", "workload_cgroup_membership_verified"],
    "child_any": ["ns_mnt_private", "ns_net_private", "ns_pid_private", "ns_ipc_private", "private_root_built",
                  "view_has_no_socket_inodes", "ipc_sensitive_paths_absent", "fixture_paths_unresolvable",
                  "writable_inventory_only_allowlisted", "storage_budgets_effective", "network_ok", "env_ok",
                  "fd_fixture_closed_before_exec", "probe_only_stdio_fds", "probe_caps_zero", "probe_no_new_privs",
                  "probe_seccomp_filter", "probe_af_unix_denied", "res_cgroup_membership_all_controllers",
                  "res_quota_bytes_enforced", "res_quota_inodes_enforced", "no_leftover_processes_in_pid_ns"],
    "child_selftest": ["ipc_fixture_pathname_socket_unreachable", "ipc_fixture_abstract_socket_unreachable",
                       "ipc_fixture_shm_marker_unreachable", "ipc_private_positive_control", "ipc_ns_inherited_by_descendants",
                       "seccomp_denials_match_policy", "seccomp_and_privs_inherited_by_descendants", "unit_tests_pass_in_sandbox",
                       "deadline_kills_whole_probe_tree", "output_bounded_and_truncation_marked"],
    "child_pg": ["pg_provisioned_with_bootstrap_identity", "pg_client_identity_roles_and_close", "pg_processes_in_run_cgroup",
                 "pg_teardown_exact_identity",
                 "pg_no_process_or_listener_after_teardown"],
    # kernel-foundation (harness 0.5.3 since Stage 01B-2A-R3); written here independently of the harness
    "child_kf": ["kf_provisioned_with_bootstrap_identity", "kf_descriptor_trusted", "kf_roles_effective",
                 "kf_snapshot_manifest_verified", "kf_tests_collected_match_manifest", "kf_no_skipped_or_deselected_tests",
                 "kf_tests_all_passed", "kf_legacy_init_not_imported", "kf_public_sentinel_unchanged",
                 "kf_non_kernel_objects_unchanged", "pg_processes_in_run_cgroup", "pg_teardown_exact_identity",
                 "pg_no_process_or_listener_after_teardown",
                 "kf_startup_trusted", "kf_dependencies_verified", "kf_import_locations_trusted",
                 "kf_trust_mount_owned_root", "kf_trust_mount_sealed_ro", "kf_trust_negative_controls",
                 "kf_trust_mount_absent_after_teardown",
                 "kf_trusted_reference_verified", "kf_import_gate_effective_before_open", "kf_test_phases_complete",
                 "kf_q08_live_identity", "kf_q09_native_extensions", "kf_q10_system_libpq", "kf_q11_resources_metadata",
                 "kf_q13_migration_rollback"],
}
FAULT_EXIT = {"ns-collision": 90, "unexpected-fuse": 92, "ipv6-unknown": 96, "inherited-secret": 97, "visible-socket": 88}
SIDECARS = {"receipt.json", "receipt.json.sha256", "summary.txt", "SHA256SUMS"}
MODES = ("self-test", "postgres-smoke", "kernel-foundation")
KF_MODE = "kernel-foundation"
KF_PRODUCERS = ("0.5.5", "0.5.6")   # 01B-2B-R2: + trusted 68-ID manifest/snapshot reference and Q08-Q13 controls; no genuine earlier kernel receipt exists
IV_PLATFORM_PRODUCERS = ("0.5.6",)   # 01B-2B-R3: + trusted CPython platform-data identity (DEF-R2-01)
KF_FILES = {"files/kernel_snapshot_manifest.json", "files/kernel_dependency_manifest.json", "files/kernel_test_manifest.json"}
KF_ALLOWLIST = frozenset((
    "orchestra/kernel/__init__.py", "orchestra/kernel/__main__.py", "orchestra/kernel/errors.py",
    "orchestra/kernel/bootstrap/__init__.py", "orchestra/kernel/bootstrap/config.py", "orchestra/kernel/bootstrap/container.py",
    "orchestra/kernel/domain/__init__.py", "orchestra/kernel/domain/ids.py", "orchestra/kernel/infrastructure/__init__.py",
    "orchestra/kernel/infrastructure/db.py", "orchestra/kernel/infrastructure/guards.py",
    "orchestra/kernel/infrastructure/inventory.py", "orchestra/kernel/runtime/__init__.py", "orchestra/kernel/runtime/fakes.py",
    "migrations/kernel/env.py", "migrations/kernel/versions/0001_kernel_baseline.py", "tests/kernel/pytest.ini",
    "tests/kernel/conftest.py", "tests/kernel/kernel_testlib.py", "tests/kernel/MANIFEST.json",
    "tests/kernel/test_f01_config.py", "tests/kernel/test_f02_identity_guard.py", "tests/kernel/test_f03_roles.py",
    "tests/kernel/test_f04_migrations.py", "tests/kernel/test_f05_health.py", "tests/kernel/test_f06_fakes_types.py",
    "tests/kernel/test_f07_isolation.py", "tests/kernel/test_f08_failures.py"))
# ---- 01B-2A-R2: fixed Kernel dependency contract, re-stated HERE independently of kernel_bootstrap -------------
# Trusted local reference: the Architect candidate lock that ships next to this file
# (<this directory>/kernel_lock/kernel-wheel-candidate-lock.json). It is accepted only with KF_LOCK_SHA256 and
# only if it agrees with the tables below; when it is missing or different every kernel-foundation receipt is
# rejected with a controlled finding (other modes never read it).
KF_LOCK_REL = ("kernel_lock", "kernel-wheel-candidate-lock.json")
KF_LOCK_SHA256 = "d8a6bce054159f47e41359a1951d7796171fb8354909be52fe2026a733cda355"
KF_WHEELHOUSE_SHA256 = "ee077a32f607a4f942e27c8a81fd4d3dc16e668aab5d49b6fabcb79f2a734aae"
KF_PAYLOAD_COUNT = 1101
KF_PAYLOAD_TREE_SHA256 = "c0c002edb01e5ead95f66bdbf1228dbc8407123c13f2bd7cc6ef48d09e41bd40"
KF_DEPS_CONTRACT = "kernel-deps-view/3"   # R3: direct construction from the reviewed wheels
KF_WHEELHOUSE_NAME = "Orchestra_Empire_Kernel_Wheelhouse_R2.zip"
KF_WHEELHOUSE_SIZE = 7946629
KF_WHEEL_DIR = "orchestra-kernel-wheelhouse-r2/wheels/"
KF_VIEW = {"root": "/harness/snapshot/kernel_deps", "file_mode": "0444", "dir_mode": "0755", "owner": [0, 0],
           "verified_after_write": True}
KF_WHEELS = {  # name: (version, wheel SHA-256, import names)
    "SQLAlchemy": ("2.0.59", "2575064cf25c0860d9a49cb29bc732f465c696782014a892f5778c5cca2d9dc4", ("sqlalchemy",)),
    "psycopg": ("3.3.9", "d2d7d04a1ce6dab4f5b27316bea3b52585cafa2f2d631e5b09dd69823f5c26f6", ("psycopg",)),
    "alembic": ("1.20.1", "9970712cfb81ea26c8658d378aaa5b8f6ff9146e5bb111d70497c164016cf598", ("alembic",)),
    "Mako": ("1.4.3", "723296007c870bfd6b3f0c3230dba7198096e5269297ebf5e4eff9e7ffa39d4f", ("mako",)),
    "MarkupSafe": ("3.0.4", "434139499bb20b502ed3baa1f169e618f924a97e7a777fea1a49446d80106cf6", ("markupsafe",)),
    "typing_extensions": ("4.16.0", "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8",
                          ("typing_extensions",)),
    "greenlet": ("3.5.6", "f98e8215e172f567ce80eeaed9107fb4d32b6c44f26983d9b8334658136a205a", ("greenlet",)),
    "pytest": ("9.1.1", "37a86b45efb9a47a61a36449063e8e18d0cab3161329fc099eb21783169c4f0c", ("_pytest", "py", "pytest")),
    "pluggy": ("1.6.0", "e920276dd6813095e9377c0bc5566d94c932c33b27a3e3945d8389c374dd4746", ("pluggy",)),
    "iniconfig": ("2.3.0", "f631c04d2c48c52b84d0d0549c99ff3859c98df65b3101406327ecc7d53fbf12", ("iniconfig",)),
    "packaging": ("26.3", "d7193f7c8e4e93f444fde0262bf90af30e16fa0ad0ad44cb553c87339b23cd1c", ("packaging",)),
    "Pygments": ("2.21.0", "2363c69b61c4a97c838da3b130dcd6468f4848992b21a82f2a63ec34377137d9", ("pygments",)),
}
KF_HEADER = ("greenlet", "3.5.6", "greenlet-3.5.6.data/headers/greenlet.h",
             "b33e69611490a9e7603add80320c4b65d4e33bea9caff24cbe0884251f48009f", 4755)
KF_HEADER_ROW = "greenlet-3.5.6.data/headers/greenlet.h,sha256=sz5pYRSQqedgOt2AMgxLZdTjO-qcr_JMvgiEJR9IAJ8,4755"
KF_DEPENDENCIES = frozenset(KF_WHEELS)
_KF_LOCK_CACHE: dict = {}
BASE_FILES = {"files/" + n for n in (
    "unshare_command.json", "parent_mountinfo_before.txt", "parent_mountinfo_after.txt",
    "platform_outputs_listing_before.json", "platform_outputs_listing_after.json", "environment_names.json",
    "bootstrap_stderr.log", "bootstrap_result.json", "seccomp_policy_spec_probe.json", "seccomp_policy_spec_ipc.json",
    "seccomp_policy_probe.pfc", "seccomp_policy_ipc.pfc", "provenance.json", "resources.json", "ipc_fixture.json")}
CHILD_MOUNT_FILES = {"files/child_mountinfo_inherited.txt", "files/child_mountinfo_after_masking.txt",
                     "files/child_mountinfo_final.txt"}
PROBES = {"self-test": ("sandbox_probe", "resource_probe", "ipc_probe", "forbidden_syscall_enforced",
                        "forbidden_syscall_control", "child_inheritance", "unit_tests", "containment_deadline",
                        "containment_flood"),
          "postgres-smoke": ("sandbox_probe", "resource_probe", "pg_provision", "pg_client", "pg_teardown"),
          "kernel-foundation": ("sandbox_probe", "resource_probe", "kf_provision", "kf_trust_pg", "kf_inventory_before",
                                "kf_trust_kernel", "kernel_foundation", "kf_inventory_after", "pg_teardown")}
NS = re.compile(r"^(mnt|net|pid|ipc):\[\d+\]$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


def _pairs(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"duplicate key {k!r}")
        d[k] = v
    return d


def _sha(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _read(path: str, mode: str = "r"):
    with open(path, mode) as fh:
        return fh.read()


def _rel_ok(rel) -> bool:
    return isinstance(rel, str) and rel and not rel.startswith("/") and ".." not in rel.split("/") and "\\" not in rel and "//" not in rel


CURRENT_SCHEMA = 5
HISTORICAL = (1, 2, 3, 4)
PRODUCER_VERSIONS = ("0.4.1", "0.4.2", "0.5.0", "0.5.1", "0.5.2", "0.5.3", "0.5.4", "0.5.5", "0.5.6")  # v5; 0.5.4 probe-terminal/1; 0.5.5 exact IDs + trusted Kernel references; kernel-foundation only from 0.5.5


def _integrity(base: str, raw: bytes, files) -> list[str]:
    """Version-independent integrity: receipt sidecar, exact inventory, every manifest hash, SHA256SUMS."""
    errs: list[str] = []
    side = _read(os.path.join(base, "receipt.json.sha256")).split()
    if side != [hashlib.sha256(raw).hexdigest(), "receipt.json"]:
        errs.append("receipt sidecar hash mismatch")
    if not isinstance(files, dict) or not files:
        return errs + ["evidence_files missing"]
    on_disk = set()
    for root, dirs, names in os.walk(base):
        for n in dirs + names:
            p = os.path.join(root, n)
            s_ = os.lstat(p)
            rel = os.path.relpath(p, base)
            if stat.S_ISLNK(s_.st_mode):
                errs.append(f"symlink in evidence: {rel}")
            elif stat.S_ISREG(s_.st_mode):
                on_disk.add(rel)
            elif not stat.S_ISDIR(s_.st_mode):
                errs.append(f"special file in evidence: {rel}")
    if on_disk != set(files) | SIDECARS:
        errs.append(f"inventory mismatch: extra={sorted(on_disk - set(files) - SIDECARS)} missing={sorted(set(files) | SIDECARS - on_disk)}")
    for rel, digest in files.items():
        if not _rel_ok(rel) or not HEX64.match(str(digest)):
            errs.append(f"bad manifest entry {rel!r}")
        elif rel in on_disk and _sha(os.path.join(base, rel)) != digest:
            errs.append(f"hash mismatch {rel}")
    listed = {}
    for line in _read(os.path.join(base, "SHA256SUMS")).splitlines():
        d, _, rel = line.partition("  ")
        if rel in listed:
            errs.append(f"duplicate SHA256SUMS line {rel}")
        listed[rel] = d
    if set(listed) != on_disk - {"SHA256SUMS"}:
        errs.append("SHA256SUMS coverage mismatch")
    for rel, d in listed.items():
        if rel in on_disk and _sha(os.path.join(base, rel)) != d:
            errs.append(f"SHA256SUMS hash mismatch {rel}")
    return errs


def assess(path: str) -> dict:
    """{"errors", "historical", "integrity_ok", "acceptance_eligible"} for one receipt. Historical
    (v1-v4) receipts are integrity-checked and never acceptance-eligible; schema_version must be a
    literal int (True/5.0/"5" are invalid)."""
    out = {"errors": [], "historical": False, "integrity_ok": False, "acceptance_eligible": False}
    st = os.lstat(path)
    if not stat.S_ISREG(st.st_mode):
        out["errors"] = ["receipt is not a regular file"]
        return out
    base = os.path.dirname(os.path.abspath(path))
    raw = _read(path, "rb")
    r = json.loads(raw, object_pairs_hook=_pairs)
    sv = r.get("schema_version") if r.__class__ is dict else None
    if sv.__class__ is int and sv in HISTORICAL:
        integ = _integrity(base, raw, r.get("evidence_files"))
        out.update(historical=True, integrity_ok=not integ,
                   errors=[f"historical receipt (schema_version={sv}): integrity-only review, never acceptance-eligible"] + integ)
        return out
    if not (sv.__class__ is int and sv == CURRENT_SCHEMA):
        out["errors"] = [f"not a v{CURRENT_SCHEMA} receipt (schema_version={sv!r})"]
        return out
    errs = list(_integrity(base, raw, r.get("evidence_files")))
    out["integrity_ok"] = not errs
    h = r.get("harness")
    if not (h.__class__ is dict and h.get("version").__class__ is str and h.get("version") in PRODUCER_VERSIONS):
        errs.append(f"schema {CURRENT_SCHEMA} receipt not produced by harness {' or '.join(PRODUCER_VERSIONS)}")
    errs += _current_receipt_findings(r, base)
    out["errors"] = errs
    out["acceptance_eligible"] = not errs and r.get("overall_status") in ("PASS", "FAILED_CLOSED_AS_EXPECTED")
    out["fresh_qualification_eligible"] = out["acceptance_eligible"] and (h.__class__ is dict and h.get("version") in FRESH_PRODUCERS)
    return out


def verify(path: str) -> list[str]:
    return assess(path)["errors"]


def _current_receipt_findings(r, base) -> list[str]:
    errs: list[str] = []
    mode, fault, status = r.get("mode"), r.get("fault_injection"), r.get("overall_status")
    if mode not in MODES:
        return errs + [f"unknown mode {mode!r}"]
    if fault is not None and fault not in FAULT_EXIT:
        return errs + [f"unknown fault {fault!r}"]
    if mode == KF_MODE:
        if (r.get("harness") or {}).get("version") not in KF_PRODUCERS:
            return errs + ["kernel-foundation receipt from a producer that does not define the mode"]
        if fault is not None:
            return errs + ["kernel-foundation receipt with a fault injection"]
        kfs = r.get("kernel_foundation")
        if not (kfs.__class__ is dict and kfs.get("contract") == "kernel-foundation-mode/1"):
            return errs + ["kernel_foundation section missing or of another contract"]
        if r.get("postgres_smoke") != {"status": "NOT_RUN_IN_THIS_MODE"}:
            errs.append("kernel-foundation receipt carries a postgres_smoke result")
    elif "kernel_foundation" in r:
        return errs + [f"{mode} receipt carries a kernel_foundation section"]
    checks = r.get("checks")
    if not isinstance(checks, dict) or any(not isinstance(v, bool) for v in checks.values()):
        return errs + ["checks malformed"]
    if fault is not None:
        need = RULES["fault"]
        if status not in ("FAILED_CLOSED_AS_EXPECTED", "FAIL"):
            errs.append(f"fault run with status {status}")
        if status == "FAILED_CLOSED_AS_EXPECTED" and (r.get("child_exit") or {}).get("code") != FAULT_EXIT.get(fault):
            errs.append("fault exit code mismatch")
    else:
        need = RULES["main_parent"] + RULES["child_any"] + {"self-test": RULES["child_selftest"], "postgres-smoke": RULES["child_pg"],
                                                             KF_MODE: RULES["child_kf"]}[mode]
        if mode == KF_MODE and (r.get("harness") or {}).get("version") in IV_PLATFORM_PRODUCERS:
            need = need + ["kf_platform_data_trusted"]
        if status not in ("PASS", "FAIL", "BLOCKED"):
            errs.append(f"main run with status {status}")
        if status == "PASS" and (r.get("child_exit") or {}).get("code") != 0:
            errs.append("PASS with nonzero child exit")
    if status in ("PASS", "FAILED_CLOSED_AS_EXPECTED"):
        bad = [k for k in need if checks.get(k) is not True]
        if bad:
            errs.append(f"{status} but required checks not true/missing: {bad}")
        if status == "PASS" and not all(checks.values()):
            errs.append("PASS with a false check")
    ns = r.get("namespaces") or {}
    pb, pa, ch = ns.get("parent_before") or {}, ns.get("parent_after") or {}, ns.get("child") or {}
    if sorted(pb) != ["ipc", "mnt", "net", "pid"] or pb != pa or not all(NS.match(str(v)) for v in pb.values()):
        errs.append("parent namespace evidence invalid or changed")
    if fault is None and status == "PASS" and (sorted(ch) != ["ipc", "mnt", "net", "pid"] or any(ch.get(k) == pb.get(k) for k in pb)):
        errs.append("child namespaces not proven distinct")
    if fault is None and status == "PASS":
        for sec in ("resources", "ipc", "provenance", "fd_hygiene"):
            if not isinstance(r.get(sec), dict) or not r.get(sec):
                errs.append(f"proof section {sec} missing/empty")
        res = r.get("resources") if isinstance(r.get("resources"), dict) else {}
        if (res.get("effective_limits") or {}).get("matches_requested") is not True or (res.get("calibration") or {}).get("ok") is not True:
            errs.append("aggregate resource proof missing")
        ipc = r.get("ipc") if isinstance(r.get("ipc"), dict) else {}
        if mode == "self-test" and not (ipc.get("child_negative_controls") and (ipc.get("parent_positive_before") or {}).get("ok") is True):
            errs.append("IPC proof missing")
        if mode == "postgres-smoke":
            sessions = (((r.get("postgres_smoke") or {}).get("provision") or {}).get("sessions") or [])
            if len(sessions) < 2 or not all(isinstance(x, dict) and x.get("bootstrap_identity") and x.get("close_rc") == 0 for x in sessions):
                errs.append("DB bootstrap-identity proof missing")
    files = r.get("evidence_files")
    if not isinstance(files, dict) or not files:
        return errs + ["evidence_files missing"]
    required = set(BASE_FILES)
    optional: set = set()
    if fault is None:
        required |= CHILD_MOUNT_FILES | {f"files/probes/{n}.{x}" for n in PROBES[mode] for x in ("stdout.txt", "stderr.txt")}
        if mode == KF_MODE:
            required |= KF_FILES
    else:
        optional |= CHILD_MOUNT_FILES
    if required - set(files):
        errs.append(f"required evidence missing from manifest: {sorted(required - set(files))}")
    if set(files) - required - optional:
        errs.append(f"unexpected evidence in manifest: {sorted(set(files) - required - optional)}")
    files = files if isinstance(files, dict) else {}
    errs += semantic_findings(r, lambda rel: _read(os.path.join(base, rel), "rb")
                              if rel in files and _rel_ok(rel) and os.path.isfile(os.path.join(base, rel))
                              and not os.path.islink(os.path.join(base, rel)) else None)
    return errs


# =============================================================================== semantic layer (G3)
# Restated independently of receipt_semantics.py: the decisive facts are recomputed from the recorded
# values and the raw evidence files. "consistency" findings invalidate any receipt (also a FAIL);
# "decisive" findings additionally block PASS / FAILED_CLOSED_AS_EXPECTED. This cannot detect a total,
# self-consistent fabrication of every unsigned file.

_QUAL_SHARED = ("authorization_runner_signature", "ownership_fresh_and_owned", "controller_mapping",
                "no_writes_outside_owned_set", "effective_limits_match_requested", "swap_bounded", "ancestor_limits_not_lower")
QUAL_MAIN = frozenset(_QUAL_SHARED) | {"calibration_enforced"}
QUAL_FAULT = frozenset(_QUAL_SHARED) | {"calibration_skipped_for_fixed_fault_after_envelope_verified"}
ENVELOPE = {"memory_bytes": 1073741824, "pids": 64, "cpu_quota_us": 100000, "cpu_period_us": 100000}
FLOOD_TRUNCATION_OK = ("containment_flood", "stdout")
CAPS = ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")
NEG_EXPECT = {"fixture_dir_stat": "ENOENT", "pathname_socket_connect": "ENOENT", "abstract_socket_connect": "ECONNREFUSED",
              "shm_marker_open": "ENOENT"}


def _h(b):
    return None if b is None else hashlib.sha256(b).hexdigest()


def _js(b):
    try:
        return None if b is None else json.loads(b)
    except ValueError:
        return None


def _probe_json(b):
    if not b:
        return None
    try:
        return json.loads(b.decode("utf-8", "replace").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None


def _att(b):
    if not b:
        return None
    hits = [x for x in b.decode("utf-8", "replace").splitlines() if x.startswith("PRIVDROP_ATTESTATION ")]
    try:
        return json.loads(hits[-1][len("PRIVDROP_ATTESTATION "):]) if hits else None
    except ValueError:
        return None


def _num(v):
    if v is None or isinstance(v, bool):
        raise ValueError("not a number")
    return int(str(v).strip())


def _four(v):
    try:
        out = [int(x) for x in str(v).split()]
    except ValueError:
        return None
    return out if len(out) == 4 else None


# ------------------------------------------------------------------- IPv6 route evidence (own code)
V6_PROC = ("/proc/net/ipv6_route", "/proc/net/if_inet6", "/proc/net/tcp6", "/proc/sys/net/ipv6")
V6_NO_ROUTE = ("ENETUNREACH", "EHOSTUNREACH", "EADDRNOTAVAIL")
V6_REASONS = {"DISABLED": "kernel boot parameter ipv6.disable=1",
              "LOOPBACK_ONLY": "AF_INET6 available; only loopback routes (or none); documentation address unreachable",
              "EXTERNALLY_ROUTED": "non-loopback or default IPv6 route present"}


def v6_routes(text):
    """Own strict parser for /proc/net/ipv6_route; returns None for malformed evidence."""
    rows = []
    for raw_line in text.splitlines():
        cols = raw_line.split()
        if not cols:
            continue
        if len(cols) != 10:
            return None
        addr_ok = all(len(cols[i]) == 32 and all(ch in "0123456789abcdef" for ch in cols[i]) for i in (0, 2, 4))
        plen_ok = all(len(cols[i]) == 2 and all(ch in "0123456789abcdef" for ch in cols[i]) and int(cols[i], 16) <= 128 for i in (1, 3))
        num_ok = all(len(cols[i]) == 8 and all(ch in "0123456789abcdef" for ch in cols[i]) for i in (5, 6, 7, 8))
        dev_ok = re.fullmatch(r"[A-Za-z0-9_.:@-]{1,15}", cols[9]) is not None
        if not (addr_ok and plen_ok and num_ok and dev_ok):
            return None
        rows.append({"destination": cols[0], "prefix_len": int(cols[1], 16), "next_hop": cols[4], "iface": cols[9]})
    return rows


def ipv6_state(v6, cmdline, probe):
    """Independent IPv6 classification from raw evidence. Returns (status, reason)."""
    if not isinstance(v6, dict) or not isinstance(cmdline, str):
        return "UNKNOWN", "IPv6 or boot evidence missing"
    procmap, sock, flag = v6.get("proc"), v6.get("socket"), v6.get("cmdline_disable")
    if not (isinstance(procmap, dict) and sorted(procmap) == sorted(V6_PROC) and all(type(x) is bool for x in procmap.values())
            and isinstance(sock, str) and type(flag) is bool and "routes_raw" in v6):
        return "UNKNOWN", "IPv6 evidence incomplete"
    disable_token = "ipv6.disable=1" in cmdline.split()
    if flag != disable_token:
        return "UNKNOWN", "cmdline_disable vs boot command line"
    text, listed = v6.get("routes_raw"), v6.get("routes")
    if text is not None and not isinstance(text, str):
        return "UNKNOWN", "raw route text malformed"
    if disable_token:
        clean = sock == "EAFNOSUPPORT" and not any(procmap.values()) and text is None and listed is None and probe == "NOT ATTEMPTED"
        return ("DISABLED", V6_REASONS["DISABLED"]) if clean else ("UNKNOWN", "disable token with contradictory IPv6 evidence")
    if sock != "created" or procmap["/proc/net/ipv6_route"] is not True or text is None:
        return "UNKNOWN", "IPv6 present without readable route evidence"
    rows = v6_routes(text)
    if rows is None:
        return "UNKNOWN", "raw route table malformed"
    if rows != listed:
        return "UNKNOWN", "recorded routes differ from raw route table"
    if any(x["iface"] != "lo" or (x["prefix_len"] == 0 and x["destination"] == "0" * 32) for x in rows):
        return "EXTERNALLY_ROUTED", V6_REASONS["EXTERNALLY_ROUTED"]
    if probe not in V6_NO_ROUTE:
        return "UNKNOWN", "documentation probe result not a no-route error"
    return "LOOPBACK_ONLY", V6_REASONS["LOOPBACK_ONLY"]


# ------------------------------------------------------------------- mountinfo (own parser and policy)
GUARDED = ("/mnt/attach", "/mnt/user-data", "/mnt/project")
NEVER_IN_FINAL = ("/mnt", "/run", "/var", "/root", "/home", "/opt", "/sys", "/dev/shm", "/.oldroot")
OCTAL = {"\\040": " ", "\\011": "\t", "\\012": "\n", "\\134": "\\"}
_N = ("ro", "nosuid", "nodev")
_D = ("ro", "nosuid", "noexec")
FINAL_VIEW = {
    "self-test": {"/": ("tmpfs", "empire-harness-root", "/", _N, "rw"), "/usr": ("ext4", None, "/usr", _N, "rw"),
                  "/dev": ("tmpfs", "empire-harness-dev", "/", _D, "rw"),
                  "/proc": ("proc", "proc", "/", ("ro", "nosuid", "nodev", "noexec"), "rw"),
                  "/harness/snapshot": ("ext4", None, None, _N, "rw"),
                  "/harness/scratch": ("tmpfs", "empire-harness-scratch", "/", ("rw", "nosuid", "nodev"), "ro"),
                  "/harness/quota": ("tmpfs", "empire-harness-quota", "/", ("rw", "nosuid", "nodev", "noexec"), "ro")},
}
for _node in ("null", "zero", "full", "random", "urandom"):
    FINAL_VIEW["self-test"]["/dev/" + _node] = ("devtmpfs", "devtmpfs", "/" + _node, _D, "rw")
FINAL_VIEW["postgres-smoke"] = dict(FINAL_VIEW["self-test"])
FINAL_VIEW["postgres-smoke"]["/harness/pg"] = ("tmpfs", "empire-harness-pg", "/", ("rw", "nosuid", "nodev"), "ro")
FINAL_VIEW["kernel-foundation"] = dict(FINAL_VIEW["postgres-smoke"])
FINAL_VIEW["kernel-foundation"]["/harness/trust"] = ("tmpfs", "empire-harness-trust", "/", ("rw", "nosuid", "nodev", "noexec"), "ro")


def _decode(field):
    out, i = [], 0
    while i < len(field):
        if field[i] == "\\":
            esc = field[i:i + 4]
            if esc not in OCTAL:
                raise ValueError(f"bad escape {esc!r}")
            out.append(OCTAL[esc])
            i += 4
        else:
            out.append(field[i])
            i += 1
    return "".join(out)


def read_mountinfo(text):
    """Own strict parser. Each record: dict(id, parent, dev, root, mp, opts, opt_fields, fs, src, sopts)."""
    if not isinstance(text, str):
        raise ValueError("not text")
    recs, seen = [], set()
    for line in text.split("\n"):
        if not line:
            continue
        parts = line.split(" ")
        if "-" not in parts[6:] or "" in parts:
            raise ValueError("record without separator or with empty field")
        cut = parts.index("-", 6)
        if len(parts) - cut != 4:
            raise ValueError("bad tail after separator")
        if not (parts[0].isdigit() and parts[1].isdigit() and re.fullmatch(r"[0-9]+:[0-9]+", parts[2])):
            raise ValueError("bad id/parent/device")
        tags = parts[6:cut]
        if not all(re.fullmatch(r"(?:shared|master|propagate_from):[0-9]+|unbindable", t) for t in tags):
            raise ValueError("bad optional field")
        rec = {"id": int(parts[0]), "parent": int(parts[1]), "dev": parts[2], "root": _decode(parts[3]),
               "mp": _decode(parts[4]), "opts": parts[5].split(","), "opt_fields": tags, "fs": parts[cut + 1],
               "src": _decode(parts[cut + 2]), "sopts": parts[cut + 3].split(",")}
        if not rec["root"].startswith("/") or not rec["mp"].startswith("/") or rec["id"] in seen:
            raise ValueError("relative path or duplicate mount id")
        seen.add(rec["id"])
        recs.append(rec)
    if not recs:
        raise ValueError("empty table")
    return recs


def _within(path, base):
    return path == base or path.startswith(base + "/")


def _is_fuse(rec):
    return rec["fs"] in ("fuse", "fuseblk") or rec["fs"].startswith("fuse.")


def mount_findings(r, boot, read, mode):
    """Yields ('c', msg) for consistency and ('d', msg) for decisive findings; also kept in .last."""
    found = []
    texts = {}
    for name in ("child_mountinfo_inherited", "child_mountinfo_after_masking", "child_mountinfo_final"):
        blob = read(f"files/{name}.txt")
        copy = boot.get(name)
        if blob is None or not isinstance(copy, str) or blob != copy.encode():
            found.append(("c", f"raw {name} vs bootstrap_result copy"))
        texts[name] = None if blob is None else blob.decode("utf-8", "replace")
    try:
        inherited = read_mountinfo(texts["child_mountinfo_inherited"])
        masked = read_mountinfo(texts["child_mountinfo_after_masking"])
        final = read_mountinfo(texts["child_mountinfo_final"])
    except ValueError as exc:
        found.append(("c", f"raw mount table malformed: {exc}"))
        found.append(("d", "mount tables unparseable"))
        mount_findings.last = found
        return found
    for rec in inherited:
        if _is_fuse(rec) and not any(_within(rec["mp"], g) for g in GUARDED):
            found.append(("d", f"inherited FUSE outside guarded roots: {rec['mp']}"))
    results = boot.get("mask_results")
    if r["child_mount_table"].get("mask_results") != results:
        found.append(("c", "mask_results vs bootstrap"))
    if not isinstance(results, dict) or sorted(results) != sorted(GUARDED):
        found.append(("d", "mask results missing"))
        results = {}
    for g in GUARDED:
        had = any(_within(x["mp"], g) for x in inherited)
        res = results.get(g)
        masked_ok = res.__class__ is int and res == 0          # literal int 0; False/0.0 rejected
        masked_absent = res.__class__ is str and res == "absent"
        if not (masked_ok or masked_absent):
            found.append(("c", f"mask status for {g} has invalid type/value {res!r}"))
            found.append(("d", f"mask status for {g}: {res!r}"))
        elif had and not masked_ok:
            found.append(("d", f"mask status for {g}: {res!r}"))
        need = had or masked_ok
        below = [x for x in masked if _within(x["mp"], g)]
        if not need:
            if below:
                found.append(("d", f"mount under absent guarded root {g}"))
            continue
        if len(below) != 1 or below[0]["mp"] != g:
            found.append(("d", f"mask at {g} is not a single root mask: {[x['mp'] for x in below]}"))
            continue
        m = below[0]
        if not (m["fs"] == "tmpfs" and m["src"] == "empire-harness-mask" and {"ro", "nosuid", "nodev", "noexec"} <= set(m["opts"])
                and "rw" not in m["opts"] and {"size=4k", "mode=555"} <= set(m["sopts"])):
            found.append(("d", f"mask at {g} is not a read-only tiny tmpfs mask"))
    if any(_is_fuse(x) for x in masked):
        found.append(("d", "FUSE present after mask step"))
    ident = lambda x: (x["id"], x["mp"], x["dev"], x["fs"], x["src"])  # noqa: E731
    stay = {ident(x) for x in inherited if not any(_within(x["mp"], g) for g in GUARDED)}
    drop = {ident(x) for x in inherited if any(_within(x["mp"], g) for g in GUARDED)}
    after = {ident(x) for x in masked}
    added_masks = {ident(x) for x in masked if x["mp"] in GUARDED}
    if drop & after or stay - after or after - stay - added_masks:
        found.append(("d", "mask step did not exactly remove guarded mounts and add only masks"))
    view = FINAL_VIEW.get(mode, {})
    points = [x["mp"] for x in final]
    if len(points) != len(set(points)) or set(points) != set(view):
        found.append(("d", f"final mount set differs from the {mode} allowlist"))
    for x in final:
        if _is_fuse(x) or any(t.startswith(("shared:", "master:")) for t in x["opt_fields"]):
            found.append(("d", f"final mount {x['mp']} is FUSE or has a propagation peer"))
        if any(_within(x["mp"], b) for b in GUARDED + NEVER_IN_FINAL):
            found.append(("d", f"final mount at forbidden path {x['mp']}"))
        spec = view.get(x["mp"])
        if spec is None:
            continue
        fs, src, root, need_flags, bad_flag = spec
        if x["fs"] != fs or (src and x["src"] != src) or (root and x["root"] != root) \
                or not set(need_flags) <= set(x["opts"]) or bad_flag in x["opts"] \
                or (x["mp"] == "/harness/snapshot" and not x["root"].endswith("/snapshot")):
            found.append(("d", f"final mount {x['mp']} violates its policy"))
    listing = sorted(set(points))
    priv = boot.get("private_root") if isinstance(boot.get("private_root"), dict) else {}
    if r["child_mount_table"].get("private_root_mountpoints") != listing or priv.get("mountpoints") != listing:
        found.append(("c", "recorded private-root mountpoints vs parsed final table"))
    if priv.get("unexpected_mounts") != [] or priv.get("missing_mounts") != []:
        found.append(("d", "private root reports unexpected/missing mounts"))
    pv = boot.get("protected_paths_root_view")
    if not (isinstance(pv, dict) and set(GUARDED) <= set(pv) and all(isinstance(v, dict) and v.get("exists") is False for v in pv.values())):
        found.append(("d", "protected paths not proven absent in final view"))
    mount_findings.last = found
    return found


mount_findings.last = []


# ------------------------------------------------- receipt v5 termination contract (own code)
# Written from docs/specs/receipt-v5-contract.md only; shares no code with receipt_semantics.py. The
# timeline is parsed with a recursive-descent reader of the contract grammar (the producer uses a
# transition table). Times are rounded to 1 ms; value comparisons between separately read times allow
# SERIAL_TOLERANCE = 2 ms; event order is exact; the recorded start times of destructive actions
# (last signal attempt, last rmdir attempt) are rounded down and must be strictly below the budget.
SERIAL_TOLERANCE = 0.002
TEARDOWN_SECONDS = 10.0
CGROUP_CONTROLLERS = frozenset({"memory", "pids", "cpu", "cpuacct", "freezer"})
NORMAL_REASON = "teardown after normal exit"
KILL_REASONS = frozenset({"deadline", "output hard cap exceeded"})
FREEZER = frozenset({"FROZEN", "FREEZING", "THAWED"})
BUDGET_FIELDS = frozenset({"seconds", "reason", "elapsed", "expired", "sweep_attempted", "sweep_ok", "sleeps", "timeline"})
TERMINATION_FIELDS = frozenset({"budget", "sweep_attempts", "sweeps_during_run"})


def _real(x):
    return x.__class__ in (int, float) and x == x and x not in (float("inf"), float("-inf"))


def _intish(x):
    return x.__class__ is int


def _flag(x):
    return x.__class__ is bool


def _reason_tag(x):
    return x.__class__ is str and (x == NORMAL_REASON or x in KILL_REASONS)


def _count(x):
    return x.__class__ is int and x >= 0


def _opt_text(x):
    return x is None or x.__class__ is str


def _fstate(x):
    return x.__class__ is str and x in FREEZER


# event name -> {payload field: validator}
TIMELINE_EVENTS = {
    "budget_created": {"reason": _reason_tag, "seconds": _real},
    "on_kill_start": {}, "on_kill_end": {"error": _opt_text},
    "sweep_start": {}, "freeze_initiated": {}, "freeze": {"state": _fstate},
    "signals": {"killed": _count, "skipped": _count}, "thaw": {"ok": _flag}, "sweep_end": {"ok": _flag},
    "sweep_refused_already_attempted": {}, "drain_expired": {},
    "reap": {"reaped": _flag, "drain_expired": _flag},
    "destroy_start": {}, "destroy_end": {"ok": _flag, "preserved": _flag, "expired": _flag},
}
SWEEP_RECORD = frozenset({"executed", "protocol", "attempt", "freeze_initiated", "freeze_state", "frozen", "members", "killed",
                          "skipped_unverified", "member_outcomes", "last_signal_attempt_t", "thawed", "remaining", "ok", "errors",
                          "operator_intervention_required", "budget_remaining_at_start", "budget_remaining_at_end"})
SKIPPED_RECORD = frozenset({"executed", "reason", "ok"})
PER_MEMBER_FIELDS = frozenset({"pid", "outcome", "t"})
PER_MEMBER_RESULTS = frozenset({"submitted", "submit_failed", "identity_denied", "deadline_denied"})
SWEEP_SKIPS = frozenset({"not_needed_verified_empty", "membership_unknown", "set_incomplete"})
KILL_SKIPS = frozenset({"membership_unknown", "set_incomplete", "already_attempted"})
DESTROY_MUST = frozenset({"attempted", "removed", "subgroups_removed", "remaining_dirs", "remaining_dirs_known", "vanished_dirs",
                          "complete_creation",
                          "nonempty_before", "sweep_attempts_before", "rmdir_attempts", "last_rmdir_attempt_t",
                          "removal_stopped_by_deadline", "errors", "budget", "ok", "operator_intervention_required"})
DESTROY_MAY = frozenset({"kill", "members_after_sweep"})


def strict_equal(a, b):
    """Equality that also requires identical JSON types at every level (True is not 1)."""
    if a.__class__ is not b.__class__:
        return False
    if a.__class__ is dict:
        return sorted(a) == sorted(b) and all(strict_equal(a[k], b[k]) for k in a)
    if a.__class__ is list:
        return len(a) == len(b) and all(strict_equal(x, y) for x, y in zip(a, b))
    return a == b


def _pids(x, allow_none=False):
    if x is None:
        return allow_none
    if x.__class__ is not list:
        return False
    return all(p.__class__ is int and p > 0 for p in x) and all(x[i] < x[i + 1] for i in range(len(x) - 1))


class _Grammar:
    """Recursive-descent reader of the contract's timeline grammar. Records where each part was."""

    def __init__(self, names):
        self.names, self.at, self.marks, self.sweeps = names, 0, {}, []

    def peek(self):
        return self.names[self.at] if self.at < len(self.names) else None

    def take(self, name):
        if self.peek() != name:
            raise ValueError(f"expected {name} at position {self.at}, found {self.peek()}")
        self.marks.setdefault(name, []).append(self.at)
        self.at += 1
        return self.at - 1

    def maybe(self, name):
        return self.take(name) if self.peek() == name else None

    def sweep(self, where):
        start = self.take("sweep_start")
        if self.maybe("freeze_initiated") is not None:
            if self.maybe("freeze") is not None:
                self.maybe("signals")
            self.take("thaw")
        self.sweeps.append((where, start, self.take("sweep_end")))

    def history(self, killed):
        self.take("budget_created")
        if killed:
            self.take("on_kill_start")
            self.sweep("callback")
            self.take("on_kill_end")
            self.maybe("drain_expired")
            self.take("reap")
        self.take("destroy_start")
        if not killed and self.peek() == "sweep_start":
            self.sweep("destroy")        # normal exit: the first and only sweep may run inside destroy
        elif killed:
            self.maybe("sweep_refused_already_attempted")  # after the callback sweep: only a refusal
        self.take("destroy_end")
        if self.at != len(self.names):
            raise ValueError(f"events after destroy_end: {self.names[self.at:]}")


def _clean_abs(p):
    """Canonical absolute path: no empty, '.', or '..' segment and no trailing slash ('/' alone ok)."""
    if p.__class__ is not str or not p.startswith("/"):
        return False
    if p == "/":
        return True
    segs = p[1:].split("/")
    return all(x not in ("", ".", "..") for x in segs)


def ownership_findings(r, res, raw_res, read):
    """F01 ownership binding, written independently. Returns (findings, owned) where ``owned`` is the
    controller->directory map RECONSTRUCTED from evidence other than the claimed cgroup_dirs, or {}.
    Sources: run_id (tag = "empire-harness-" + run_id, the launcher's naming), raw cgroup_tag records
    (resources.json, unshare_command.json), the cgroup v1 mounts in the kernel-reported parent mount
    table taken before the run, the launcher's own cgroup recorded twice (feasibility, qualification),
    the qualification writes and, when the resource probe ran, the workload's own /proc/self/cgroup."""
    found = []

    def bad(msg):
        found.append(("c", msg))

    rid = r.get("run_id")
    tag = None
    if rid.__class__ is str and rid and "/" not in rid and rid not in (".", ".."):
        tag = "empire-harness-" + rid
    else:
        bad("run_id cannot name the run's cgroups")
    if raw_res.get("cgroup_tag").__class__ is not str or raw_res.get("cgroup_tag") != tag:
        bad("resources.json cgroup_tag does not name this run")
    launch = _js(read("files/unshare_command.json"))
    handed = launch.get("stdin_config") if launch.__class__ is dict else None
    if handed.__class__ is not dict or handed.get("cgroup_tag") != tag:
        bad("the tag handed to the bootstrap (unshare_command.json stdin_config) does not name this run")
    try:
        table = read_mountinfo((read("files/parent_mountinfo_before.txt") or b"").decode())
    except (ValueError, UnicodeDecodeError):
        table = []
    hierarchy = {}
    for ctl in sorted(CGROUP_CONTROLLERS):
        rows = [m for m in table if m["fs"] == "cgroup" and ctl in m["sopts"]]
        if len(rows) != 1 or rows[0]["root"] != "/":
            bad(f"parent mount table has no unique cgroup v1 hierarchy for {ctl}")
        else:
            hierarchy[ctl] = rows[0]["mp"]
    qual = res.get("qualification") if res.get("qualification").__class__ is dict else {}
    cmap = qual.get("controller_mapping") if qual.get("controller_mapping").__class__ is dict else {}
    feas = raw_res.get("feasibility") if raw_res.get("feasibility").__class__ is dict else {}
    fctl = feas.get("controllers") if feas.get("controllers").__class__ is dict else {}
    owned, relative = {}, {}
    for ctl in sorted(CGROUP_CONTROLLERS):
        q, f = cmap.get(ctl), fctl.get(ctl)
        if q.__class__ is not dict or f.__class__ is not dict or ctl not in hierarchy:
            bad(f"no qualified mapping for {ctl}")
            continue
        own = q.get("launcher_cgroup")
        mnt = hierarchy[ctl]
        joined = mnt if own == "/" else mnt + own if own.__class__ is str else None
        trimmed = [b.rstrip("/") or "/" for b in (q.get("base"), f.get("base")) if b.__class__ is str]
        if not (_clean_abs(own) and f.get("current") == own and q.get("mount") == mnt and f.get("mount") == mnt
                and _clean_abs(joined) and len(trimmed) == 2 and all(b == joined for b in trimmed)):
            bad(f"{ctl}: qualified base is not the controller hierarchy joined with the launcher's own cgroup")
            continue
        if tag is not None:
            relative[ctl] = ("" if own == "/" else own) + "/" + tag
            owned[ctl] = joined.rstrip("/") + "/" + tag
    whole = len(owned) == 5
    if not (whole and strict_equal(res.get("cgroup_dirs"), owned)):
        bad("cgroup_dirs differ from the run's own cgroups reconstructed from independent evidence")
    wr = qual.get("writes")
    dirs_set = set(owned.values())
    if not (wr.__class__ is list and wr and whole and all(_clean_abs(w) and w.rsplit("/", 1)[0] in dirs_set for w in wr)):
        bad("qualification writes are not all directly inside the run's own cgroups")
    probe_raw = read("files/probes/resource_probe.stdout.txt")
    claimed = res.get("membership_from_probe")
    if probe_raw is not None or claimed is not None:
        probe = _js(probe_raw)
        if not (probe.__class__ is dict and strict_equal(probe.get("cgroup"), claimed) and whole and strict_equal(claimed, relative)):
            bad("workload cgroup membership reported by the kernel (resource probe) is not this run's own cgroups")
    return found, (owned if whole else {})


def teardown_findings(res, raw_res, boot, owned=None):
    """Findings (kind, message) for the v5 termination + cleanup evidence; kind "c" invalidates any
    receipt, "d" blocks acceptance. Sets teardown_findings.destroy_ok to the recomputed success."""
    tol = SERIAL_TOLERANCE
    out = []
    teardown_findings.destroy_ok = False

    def bad(msg, kind="c"):
        out.append((kind, msg))

    for key in ("termination", "destroy", "sweep", "members_left_before_sweep", "cgroup_dirs", "usage_at_end"):
        if key not in res or key not in raw_res or not strict_equal(res[key], raw_res[key]):
            bad(f"resources.{key} absent or not identical (type-aware) to raw resources.json")
    owned = owned if owned.__class__ is dict else {}  # verified by ownership_findings, never the claim

    def is_owned(path, below_only):
        if path.__class__ is not str or "//" in path or "/./" in path or "/../" in path or path.endswith(("/", "/.", "/..")):
            return False
        return any((path == base and not below_only) or path.startswith(base + "/") for base in owned.values())

    tm = res.get("termination") if res.get("termination").__class__ is dict else {}
    if set(tm) != TERMINATION_FIELDS:
        bad("termination field set differs from the contract")
    attempts, during = tm.get("sweep_attempts"), tm.get("sweeps_during_run")
    if not (_intish(attempts) and 0 <= attempts <= 1):
        bad(f"sweep_attempts must be the integer 0 or 1 (got {attempts!r})")
    if not (_intish(during) and _intish(attempts) and 0 <= during <= attempts):
        bad("sweeps_during_run must be an integer between 0 and sweep_attempts")
    raw_list = raw_res.get("sweeps_during_run")
    if raw_list.__class__ is not list or not _intish(during) or len(raw_list) != during:
        bad("raw sweeps_during_run list length vs count")
    bud = tm.get("budget") if tm.get("budget").__class__ is dict else {}
    if set(bud) != BUDGET_FIELDS:
        bad("budget field set differs from the contract")
    secs, spent, gone = bud.get("seconds"), bud.get("elapsed"), bud.get("expired")
    secs_ok = _real(secs) and secs == TEARDOWN_SECONDS
    spent_ok = _real(spent) and spent >= 0
    if not secs_ok:
        bad(f"budget seconds {secs!r} is not the reviewed {TEARDOWN_SECONDS}")
    if not spent_ok:
        bad(f"budget elapsed {spent!r} invalid")
    if not _flag(gone):
        bad("budget expired is not a Boolean")
    elif secs_ok and spent_ok and ((spent >= secs + tol and not gone) or (spent < secs - tol and gone)):
        bad(f"expired={gone} contradicts elapsed {spent} vs seconds {secs}")
    if not (_flag(bud.get("sweep_attempted")) and _intish(attempts) and bud["sweep_attempted"] == (attempts == 1)):
        bad("sweep_attempted vs sweep_attempts")
    if not _count(bud.get("sleeps")):
        bad("sleeps is not a non-negative integer")
    why = bud.get("reason")
    killed = boot.get("killed_reason")
    if killed is None:
        if why != NORMAL_REASON or during != 0:
            bad("normal exit must use the teardown budget and no run-time sweep")
        if "termination_budget" not in boot or boot["termination_budget"] is not None:
            bad("normal-exit bootstrap record must carry termination_budget = null")
    elif not (killed.__class__ is str and killed in KILL_REASONS and why == killed and attempts == 1 and during == 1):
        bad("killed run: budget reason, kill reason and the single callback sweep disagree")
    # ---- timeline: entries, payloads, time, grammar
    line = bud.get("timeline")
    entries = line if line.__class__ is list and line and all(x.__class__ is dict for x in line) else []
    if not entries:
        bad("timeline missing or malformed")
    well = bool(entries)
    last = -1.0
    for n, x in enumerate(entries):
        nm = x.get("event")
        fields = TIMELINE_EVENTS.get(nm) if nm.__class__ is str else None
        if fields is None:
            bad(f"timeline entry {n}: event {nm!r} not in the contract")
            well = False
            continue
        if set(x) != set(fields) | {"t", "event", "remaining"}:
            bad(f"timeline entry {n} ({nm}): payload fields {sorted(x)} not exactly the contract's")
            well = False
        for f, test in fields.items():
            if f in x and not test(x[f]):
                bad(f"timeline entry {n} ({nm}): field {f} has an invalid value {x[f]!r}")
                well = False
        at, left_t = x.get("t"), x.get("remaining")
        if not (_real(at) and _real(left_t) and at >= 0 and left_t >= 0):
            bad(f"timeline entry {n}: t/remaining invalid")
            well = False
            continue
        if at < last:
            bad(f"timeline entry {n} goes back in time")
        last = max(last, at)
        if secs_ok and abs(left_t - max(0.0, secs - at)) > tol:
            bad(f"timeline entry {n} remaining {left_t} vs deadline")
        if spent_ok and at > spent + tol:
            bad(f"timeline entry {n} after recorded elapsed")
    g = _Grammar([x.get("event") for x in entries])
    if well:
        try:
            g.history(killed is not None)
        except ValueError as exc:
            bad(f"timeline violates the contract grammar: {exc}")
            well = False
    pos = g.marks if well else {}
    if well:
        first = entries[0]
        if not (first["t"] <= tol and strict_equal(first.get("reason"), why) and strict_equal(first.get("seconds"), secs)):
            bad("budget_created does not open the record it belongs to (t, reason, seconds)")
    if killed is not None and well:
        early = boot.get("termination_budget")
        pfx = early.get("timeline") if early.__class__ is dict else None
        if not (early.__class__ is dict and set(early) == BUDGET_FIELDS and strict_equal(early.get("reason"), why)
                and strict_equal(early.get("seconds"), secs) and pfx.__class__ is list
                and pos["reap"][0] < len(pfx) <= len(entries) and strict_equal(pfx, entries[:len(pfx)])):
            bad("bootstrap termination_budget is not the same budget (prefix through reap)")
        if not strict_equal(entries[pos["on_kill_end"][0]].get("error"), boot.get("on_kill_error")):
            bad("on_kill_end error vs bootstrap on_kill_error")
        rp_ = entries[pos["reap"][0]]
        if not (strict_equal(rp_.get("reaped"), boot.get("reaped")) and strict_equal(rp_.get("drain_expired"), boot.get("drain_expired"))):
            bad("reap event vs bootstrap reaped/drain_expired")
        if ("drain_expired" in pos) != (rp_.get("drain_expired") is True):
            bad("drain_expired event vs reap payload")
    # ---- sweep records
    de = res.get("destroy") if res.get("destroy").__class__ is dict else {}
    sw = res.get("sweep") if res.get("sweep").__class__ is dict else {}
    before = de.get("nonempty_before")
    killrec = de.get("kill")
    if well and len(g.sweeps) != attempts:
        bad("number of sweeps in the timeline differs from sweep_attempts")
    if attempts == 1:
        if not (_flag(bud.get("sweep_ok")) and strict_equal(bud.get("sweep_ok"), sw.get("ok"))):
            bad("budget sweep_ok vs the sweep record")
        out.extend(_sweep_findings(sw, entries, g.sweeps[0] if well and g.sweeps else None, secs if secs_ok else None))
        if during == 1:
            if not (raw_list.__class__ is list and len(raw_list) == 1 and strict_equal(raw_list[0], sw)):
                bad("callback sweep vs resources.sweep")
            if well and g.sweeps and g.sweeps[0][0] != "callback":
                bad("run-time sweep not inside the kill callback")
        else:
            if not strict_equal(killrec, sw):
                bad("destroy sweep vs resources.sweep")
            if well and g.sweeps and g.sweeps[0][0] != "destroy":
                bad("teardown sweep not inside destroy")
    else:
        if bud.get("sweep_ok") is not None:
            bad("sweep_ok without a sweep")
        if not (set(sw) == SKIPPED_RECORD and sw.get("executed") is False and sw.get("ok") is None and sw.get("reason") in SWEEP_SKIPS):
            bad("resources.sweep is not a skip record although no sweep was attempted")
        expect = "not_needed_verified_empty" if killrec is None else (killrec.get("reason") if killrec.__class__ is dict else "?")
        if sw.get("reason") != expect or (killrec is not None and not strict_equal(killrec, sw)):
            bad("skip reason in resources.sweep vs destroy.kill")
    refused = killrec.__class__ is dict and killrec.get("reason") == "already_attempted"
    if well and ("sweep_refused_already_attempted" in pos) != refused:
        bad("refusal event vs destroy.kill")
    # ---- destroy record
    have = set(de)
    if not (DESTROY_MUST <= have <= DESTROY_MUST | DESTROY_MAY):
        bad(f"destroy field set: missing {sorted(DESTROY_MUST - have)}, unexpected {sorted(have - DESTROY_MUST - DESTROY_MAY)}")
    if de.get("attempted") is not True:
        bad("receipt destroy record is not a completed attempt")
    rem = de.get("removed")
    names_ok = rem.__class__ is dict and set(rem) == CGROUP_CONTROLLERS
    if not names_ok:
        bad("destroy.removed must be keyed exactly by memory, pids, cpu, cpuacct, freezer")
    elif not all(_flag(v) for v in rem.values()):
        bad("destroy.removed values must be literal Booleans")
    done = [k for k in sorted(CGROUP_CONTROLLERS) if names_ok and rem[k] is True]
    every = len(done) == 5
    complete = de.get("complete_creation")
    if not _flag(complete):
        bad("complete_creation is not a Boolean")
    errs = de.get("errors")
    if not (errs.__class__ is list and all(e.__class__ is str for e in errs)):
        bad("destroy.errors must be a list of strings")
    if not _pids(before, allow_none=True):
        bad("nonempty_before must be null or an increasing PID list")
    pre_left = res.get("members_left_before_sweep")
    if not _pids(pre_left, allow_none=True):
        bad("members_left_before_sweep malformed")
    if before.__class__ is list and pre_left.__class__ is list and before != pre_left:
        bad("destroy membership vs members_left_before_sweep")
    occupied = before is None or (before.__class__ is list and len(before) > 0)
    if ("kill" in de) != occupied:
        bad("destroy.kill presence does not follow the membership evidence")
    if ("members_after_sweep" in de) != (before.__class__ is list and len(before) > 0):
        bad("destroy.members_after_sweep presence does not follow the membership evidence")
    after = de.get("members_after_sweep")
    if "members_after_sweep" in de and not _pids(after, allow_none=True):
        bad("members_after_sweep malformed")
    prior = de.get("sweep_attempts_before")
    if not (_intish(prior) and prior == during):
        bad("sweep_attempts_before vs sweeps_during_run")
    if "kill" in de:
        if killrec.__class__ is dict and killrec.get("executed") is True:
            if not (prior == 0 and complete is True and before.__class__ is list and before and attempts == 1):
                bad("destroy ran a sweep it was not allowed to start")
        elif not (killrec.__class__ is dict and set(killrec) == SKIPPED_RECORD and killrec.get("executed") is False
                  and killrec.get("ok") is None and killrec.get("reason") in KILL_SKIPS):
            bad("destroy.kill is neither an executed sweep nor a contract skip record")
        else:
            why_skip = killrec["reason"]
            if why_skip == "membership_unknown" and before is not None:
                bad("membership_unknown skip although membership was read")
            if why_skip == "set_incomplete" and not (complete is False and prior == 0 and before.__class__ is list and before):
                bad("set_incomplete skip contradicts the record")
            if why_skip == "already_attempted" and not (prior == 1 and before.__class__ is list and before):
                bad("already_attempted skip without a prior sweep")
    empty_proved = before == [] or (before.__class__ is list and len(before) > 0 and after == [])
    left_dirs, known, subs = de.get("remaining_dirs"), de.get("remaining_dirs_known"), de.get("subgroups_removed")
    dirs_shape = left_dirs.__class__ is list and all(left_dirs[i] < left_dirs[i + 1] for i in range(len(left_dirs) - 1)) \
        and all(is_owned(x, False) for x in left_dirs)
    if not dirs_shape:
        bad("remaining_dirs must be an increasing list of directories owned by this run")
    if not _flag(known):
        bad("remaining_dirs_known is not a Boolean")
    subs_shape = subs.__class__ is list and len(set(map(str, subs))) == len(subs) and all(is_owned(x, True) for x in subs)
    if not subs_shape:
        bad("subgroups_removed must list unique sub-directories of owned cgroups")
    lost = de.get("vanished_dirs")
    lost_shape = lost.__class__ is list and all(is_owned(x, False) for x in lost) and \
        all(lost[i] < lost[i + 1] for i in range(len(lost) - 1))
    if not lost_shape:
        bad("vanished_dirs must be an increasing list of owned directories")
    if dirs_shape and subs_shape and lost_shape:
        groups = [set(left_dirs), set(subs), set(lost)]
        if sum(len(x) for x in groups) != len(groups[0] | groups[1] | groups[2]):
            bad("a directory appears in more than one of remaining_dirs / subgroups_removed / vanished_dirs")
    if dirs_shape and lost_shape and owned and names_ok:
        for k in sorted(CGROUP_CONTROLLERS):
            listed = owned[k] in left_dirs or owned[k] in lost
            if rem[k] is True and listed:
                bad(f"controller {k} reported removed yet remaining or vanished")
        if known is True and _flag(complete):
            unaccounted = [k for k in sorted(CGROUP_CONTROLLERS) if rem[k] is not True and owned[k] not in left_dirs and owned[k] not in lost]
            if bool(unaccounted) == complete:
                bad(f"complete_creation={complete} but unaccounted controllers are {unaccounted}")
    tries, last_try, stop = de.get("rmdir_attempts"), de.get("last_rmdir_attempt_t"), de.get("removal_stopped_by_deadline")
    if not _count(tries):
        bad("rmdir_attempts must be a non-negative integer")
    if not _flag(stop):
        bad("removal_stopped_by_deadline must be a Boolean")
    floor_needed = len(done) + (len(subs) if subs_shape else 0)
    if not (_count(tries) and tries >= floor_needed):
        bad(f"rmdir_attempts {tries!r} below the {floor_needed} recorded removals")
    if _count(tries) and (last_try is None) != (tries == 0):
        bad("last_rmdir_attempt_t must be present exactly when an rmdir was attempted")
    if last_try is not None:
        if not (_real(last_try) and secs_ok and 0 <= last_try < secs):
            bad(f"an rmdir was initiated at {last_try!r}, not strictly before the deadline")
        elif well and not (entries[pos["destroy_start"][0]]["t"] - tol <= last_try <= entries[pos["destroy_end"][0]]["t"]):
            bad("rmdir attempt time outside the destroy interval")
    if not empty_proved and (tries != 0 or done or subs):
        bad("removal attempted without verified empty membership")
    if stop is True and not errs:
        bad("deadline stop without an error entry")
    if stop is True and not empty_proved:
        bad("deadline stop recorded for a removal that could never start")
    if empty_proved and known is True and dirs_shape and left_dirs and stop is not True:
        bad("directories remain after a permitted removal without a deadline stop")
    use = res.get("usage_at_end") if res.get("usage_at_end").__class__ is dict else {}
    if (pre_left is None) != ("membership_error" in use):
        bad("members_left_before_sweep is null exactly when usage_at_end records a membership_error")
    dbud = de.get("budget") if de.get("budget").__class__ is dict else {}
    rest, dgone = dbud.get("remaining_at_end"), dbud.get("expired")
    dbud_ok = set(dbud) == {"remaining_at_end", "expired"} and _real(rest) and _flag(dgone) and secs_ok and 0 <= rest <= secs
    if not dbud_ok:
        bad("destroy budget malformed")
    else:
        if dgone and rest != 0:
            bad("destroy budget expired with time remaining")
        if stop is True and not dgone:
            bad("deadline stop although the destroy budget had time left")
        if spent_ok and rest + tol < secs - spent:
            bad("destroy budget remaining exceeds the shared budget")
        if dgone and gone is False:
            bad("destroy budget expired before the shared budget record, which says not expired")
        if well:
            end_t = entries[pos["destroy_end"][0]]["t"]
            if (end_t >= secs + tol and not dgone) or (end_t < secs - tol and dgone):
                bad("destroy budget expired flag vs the time of destroy_end")
        if well and abs(entries[pos["destroy_end"][0]]["remaining"] - rest) > tol:
            bad("destroy budget vs shared timeline destroy_end")
        if well and not strict_equal(entries[pos["destroy_end"][0]].get("expired"), dgone):
            bad("destroy budget expired vs destroy_end expired")
    good = (complete is True and every and empty_proved and left_dirs == [] and known is True and lost == [] and errs == []
            and stop is False
            and dbud_ok and dgone is False and _count(tries) and tries >= floor_needed and well)
    if de.get("ok") is not good or not _flag(de.get("ok")):
        bad(f"destroy.ok {de.get('ok')!r} vs recomputed {good}")
    if de.get("operator_intervention_required") is not (not good):
        bad("operator_intervention_required vs recomputed destroy result")
    if well:
        end = entries[pos["destroy_end"][0]]
        if end.get("ok") is not good:
            bad("destroy_end.ok vs recomputed destroy result")
        if end.get("preserved") is not (left_dirs != [] or known is not True):
            bad("destroy_end.preserved vs remaining directories")
    if not (_flag(gone) and gone is False and spent_ok and secs_ok and spent < secs):
        bad("teardown exceeded its single budget", "d")
    teardown_findings.destroy_ok = good
    return out


def _sweep_findings(sw, entries, span, secs):
    """Executed sweep: the record must be complete and agree with its own timeline segment."""
    tol = SERIAL_TOLERANCE
    out = []

    def bad(msg):
        out.append(("c", msg))

    if not (set(sw) == SWEEP_RECORD and sw.get("executed") is True and sw.get("attempt").__class__ is int and sw.get("attempt") == 1
            and sw.get("protocol") == "freeze+verify+pidfd"):
        bad("executed sweep record incomplete or not the first attempt")
    init, seen, frozen, thawed = sw.get("freeze_initiated"), sw.get("freeze_state"), sw.get("frozen"), sw.get("thawed")
    mem, kil, skp, tail = sw.get("members"), sw.get("killed"), sw.get("skipped_unverified"), sw.get("remaining")
    issues, verdict, sent_at = sw.get("errors"), sw.get("ok"), sw.get("last_signal_attempt_t")
    if not (_flag(init) and _flag(frozen) and _flag(verdict)):
        bad("sweep flags are not Booleans")
    if not (seen is None or _fstate(seen)):
        bad("freeze_state not a contract freezer state")
    if frozen is not (seen == "FROZEN"):
        bad("frozen vs observed freezer state")
    if seen is not None and init is not True:
        bad("freezer state observed but freezing never initiated")
    if init is True and not _flag(thawed):
        bad("freezing initiated but no thaw outcome (thaw is mandatory)")
    if init is not True and thawed is not None:
        bad("thaw outcome without any freeze initiation")
    if not _pids(mem, allow_none=True) or (mem is not None and frozen is not True):
        bad("members missing/malformed or read without a frozen set")
    kshape = _pids(kil)
    sshape = skp.__class__ is list and all(x.__class__ is dict and set(x) == {"pid", "reason"} and _intish(x["pid"])
                                           and x["reason"].__class__ is str for x in skp)
    if not (kshape and sshape):
        bad("killed / skipped_unverified malformed")
    per = sw.get("member_outcomes")
    per_shape = per.__class__ is list and all(
        m.__class__ is dict and set(m) == PER_MEMBER_FIELDS and _intish(m["pid"]) and m["pid"] > 0
        and m["outcome"].__class__ is str and m["outcome"] in PER_MEMBER_RESULTS and _real(m["t"]) and m["t"] >= 0 for m in per)
    if not per_shape:
        bad("member_outcomes malformed")
        per = []
    attempted_ts = []
    seen_denial = False
    prev_t = None
    for m in per:
        res, when = m["outcome"], m["t"]
        if prev_t is not None and when < prev_t:
            bad("member outcomes are not in processing (time) order")
        prev_t = when
        if seen_denial and res != "deadline_denied":
            bad(f"PID {m['pid']} processed after the deadline had already denied a member")
        if res == "deadline_denied":
            seen_denial = True
            if not (secs is not None and when >= secs):
                bad(f"deadline denial of PID {m['pid']} dated {when}, before the deadline")
        if res in ("submitted", "submit_failed"):
            attempted_ts.append(when)
            if not (secs is not None and when < secs):
                bad(f"signal submission for PID {m['pid']} authorised at {when}, not strictly before the deadline")
    if per_shape and [m["pid"] for m in per] != (mem if mem.__class__ is list else []):
        bad("member_outcomes must classify each frozen member once, in order")
    if kshape and sshape and per_shape:
        if kil != [m["pid"] for m in per if m["outcome"] == "submitted"]:
            bad("killed is not exactly the submitted members")
        rest = [m for m in per if m["outcome"] != "submitted"]
        if [x["pid"] for x in skp] != [m["pid"] for m in rest]:
            bad("skipped_unverified is not exactly the non-submitted members")
        elif any((x["reason"] == "deadline_denied") != (m["outcome"] == "deadline_denied") for x, m in zip(skp, rest)):
            bad("deadline_denied reason without a deadline_denied outcome (or the reverse)")
    if per_shape and not strict_equal(sent_at, attempted_ts[-1] if attempted_ts else None):
        bad("last_signal_attempt_t is not the final authorised submission boundary")
    if seen_denial and not issues:
        bad("deadline-denied members but no error recorded")
    if sent_at is not None and not (_real(sent_at) and secs is not None and 0 <= sent_at < secs):
        bad(f"a signal was initiated at {sent_at!r}, not strictly before the deadline")
    if not _pids(tail, allow_none=True):
        bad("sweep remaining malformed")
    if not (issues.__class__ is list and all(e.__class__ is str for e in issues)):
        bad("sweep errors malformed")
    should = frozen is True and thawed is True and tail == [] and issues == [] and not seen_denial
    if verdict is not should:
        bad(f"sweep ok {verdict!r} vs recomputed {should}")
    if sw.get("operator_intervention_required") is not (verdict is not True):
        bad("sweep operator_intervention_required vs ok")
    if span is None:
        return out
    _where, a, z = span
    part = {entries[i]["event"]: entries[i] for i in range(a, z + 1)}
    if ("freeze_initiated" in part) != (init is True):
        bad("freeze_initiated event vs record")
    if ("freeze" in part) != (seen is not None) or (seen is not None and part["freeze"].get("state") != seen):
        bad("freeze event vs recorded freezer state")
    if ("thaw" in part) != (init is True) or ("thaw" in part and not strict_equal(part["thaw"].get("ok"), thawed)):
        bad("thaw event vs record (thaw only after a freeze initiation)")
    if ("signals" in part) != (mem is not None):
        bad("signals event vs membership read")
    if "signals" in part:
        if (part.get("freeze") or {}).get("state") != "FROZEN":
            bad("signals without an observed FROZEN state")
        if not (kshape and sshape and part["signals"].get("killed") == len(kil) and part["signals"].get("skipped") == len(skp)):
            bad("signals counts vs record")
        for when in attempted_ts:
            if not (part["freeze"]["t"] - tol <= when <= part["signals"]["t"]):
                bad("a signal submission lies outside the frozen interval")
    elif sent_at is not None:
        bad("signal attempt time without a signals event")
    if not strict_equal(part["sweep_end"].get("ok"), verdict):
        bad("sweep_end ok vs record")
    for k, i in (("budget_remaining_at_start", a), ("budget_remaining_at_end", z)):
        if not (_real(sw.get(k)) and sw[k] >= 0 and abs(entries[i]["remaining"] - sw[k]) <= tol):
            bad(f"{k} vs timeline")
    return out


# ------------------------------------------------------------------ probe terminal states (01B-2B-R1, F01)
# Restated independently of receipt_policy.py / receipt_semantics.py. Derivation: bounded_io kills a probe
# by SIGKILL to its own session (returncode -9); the self-test deadline and flood probes exist to be killed.
# Every other (mode, probe) must exit 0 untouched. Values are type-strict; a missing key is never success.
TERM_RECORD_PRODUCERS = ("0.5.4", "0.5.5", "0.5.6")  # command records carry the full terminal fields
FRESH_PRODUCERS = ("0.5.6",)              # eligible as fresh qualification evidence (0.5.4/0.5.5: historical only)
STRICT_JSON_PRODUCERS = ("0.5.5", "0.5.6")
EXACT_ID_PRODUCERS = ("0.5.5", "0.5.6")
TERM_LEGACY = ("exit_code", "timed_out", "killed_reason", "stdout_truncated", "stderr_truncated")
TERM_ADDED = ("clean", "reaped", "drain_expired", "stdin_complete", "on_kill_error", "session_leftovers")
CMD_KEYS_LEGACY = {"probe", "argv", "uid", "profile", "seccomp", "exit_code", "seconds", "timed_out", "killed_reason",
                   "stdout_total", "stdout_truncated", "stderr_total", "stderr_truncated", "stdout_sha256", "stderr_sha256"}
CMD_KEYS_FULL = CMD_KEYS_LEGACY | set(TERM_ADDED)
RAW_BOUND = ("argv", "uid", "profile", "seccomp", "exit_code", "seconds", "timed_out", "killed_reason",
             "stdout_total", "stdout_truncated", "stderr_total", "stderr_truncated")
TERM_ORDINARY = {"exit_code": 0, "timed_out": False, "killed_reason": None, "stdout_truncated": False,
                 "stderr_truncated": False, "clean": True, "reaped": True, "drain_expired": False,
                 "stdin_complete": True, "on_kill_error": None, "session_leftovers": []}
TERM_SPECIAL = {
    ("self-test", "containment_deadline"): dict(TERM_ORDINARY, exit_code=-9, timed_out=True, killed_reason="deadline"),
    ("self-test", "containment_flood"): dict(TERM_ORDINARY, exit_code=-9, killed_reason="output hard cap exceeded",
                                             stdout_truncated=True),
}


def _term_dev(mode, name, rec, fields):
    want = TERM_SPECIAL.get((mode, name), TERM_ORDINARY)
    if rec.__class__ is not dict:
        return [f"{name}: record not an object"]
    return [f"{name}.{f}={rec.get(f, '<missing>')!r} (required {want[f]!r})" for f in fields
            if f not in rec or not strict_equal(rec[f], want[f])]


# 0.5.4 self-test: the in-sandbox unit tests run through tests/fixed_runner.py against a reviewed inventory
UT_RUNNER = "fixed-inventory/1"
UT_INVENTORY_SHA256 = "73cd272d3b879d8e12c74716fb6ce819955dce6303a8ec42e910a17c355c2869"   # R1 (0.5.4) rule only
UT_SELECTED = 391                                                                            # R1 (0.5.4) rule only
UT_MANDATORY = ("empire_harness.tests.test_policy_contract.TestForbiddenProbeSafety.test_simulated_forbidden_call_under_live_filter",
                "empire_harness.tests.test_policy_contract.TestSandboxIdentityWhenInside.test_if_sandboxed_then_unprivileged_and_af_unix_denied")


# ============================================================== R2 (0.5.5) trusted references, written independently
# Pure-data reference files distributed WITH this verifier (same directory tree), read at fixed relative paths,
# size-bounded, O_NOFOLLOW, accepted only with the SHA-256 pinned HERE, parsed literal by literal (never imported).
IV_INVENTORY_FILE = ("tests", "inventory_contract.py")
IV_INVENTORY_FILE_SHA256 = "7817d52ec16a90423b10b9ef2d1d868cf613cce5c7aadb323a4f9f071e3c377e"
IV_KERNEL_REF_FILE = ("kernel_trust_reference.py",)
IV_KERNEL_REF_SHA256 = "d36f49637a2e1674ab3141234381c2552cf4fbf0322d35bd238b18e34038c1cc"
# R3 (0.5.6): historical R2 references, byte-identical, used ONLY for 0.5.5 receipts
IV_INVENTORY_R2_FILE = ("tests", "inventory_contract_r2.py")
IV_INVENTORY_R2_FILE_SHA256 = "5e1d3ed2f54380769460aa681247a2db33a2668f96a3e01fe78e40d95cd60d5d"
IV_KERNEL_REF_R2_FILE = ("kernel_trust_reference_r2.py",)
IV_KERNEL_REF_R2_SHA256 = "555c2beb1c9613b569535e1db959c4a0ac9714b5b70c9e736a88c2466878c30d"
# R3 (0.5.6): the trusted CPython platform-data identity of the reviewed runner (DEF-R2-01)
IV_PLATFORM_REF_FILE = ("platform_data_reference.py",)
IV_PLATFORM_REF_SHA256 = "edd9e1aad573ce8cb52398c69de2a5bacf740e8f3e48009c38e536d95843937c"
IV_RUNNER_REF_FILE = ("runner_trust_reference.py",)
IV_RUNNER_REF_SHA256 = "ce5bd910cb67317ceee6bb2c313faa578aab9deb5ab3f5de8e01c27e54c46f66"
IV_VIEW_DEPS = "/harness/snapshot/kernel_deps"
IV_VIEW_SRC = "/harness/snapshot/kernel_src"
IV_HEAD_REVISION = "0001_kernel_baseline"
IV_PHASES = ("setup", "call", "teardown")
IV_NODEID = re.compile(r"^tests/kernel/test_f\d\d_[a-z0-9_]+\.py::test_[A-Za-z0-9_]+$")
IV_PYTEST_ARGV = ["-c", IV_VIEW_SRC + "/tests/kernel/pytest.ini", "--rootdir", IV_VIEW_SRC, "--confcutdir",
                  IV_VIEW_SRC + "/tests/kernel", "-p", "no:cacheprovider", "--assert=plain", "-q", IV_VIEW_SRC + "/tests/kernel"]
IV_RELAY = ("checks", "collected", "outcomes", "summary", "manifest_sha256", "snapshot_tree_sha256", "dependency_tree_sha256",
            "dependency_lock_sha256", "dependency_wheelhouse_sha256", "test_manifest_sha256", "startup", "import_gate",
            "pytest_exit", "interpreter", "error", "phases", "test_manifest_count", "pytest_argv", "pytest_settings",
            "trust_references", "import_gate_before_open", "controls")
IV_FUNCTIONAL = {
    "greenlet._greenlet": {"switch_results": [2, 10], "dead": True, "greenlet_type_from_native": True},
    "markupsafe._speedups": {"escaped": "&lt;a href=&#34;x&#34;&gt;&amp;&#39;", "markupsafe_uses_speedups": True},
    "sqlalchemy.cyextension.processors": {"results": ["False", "True", "'42'", "True"]},
    "sqlalchemy.cyextension.collections": {"unique_list": [3, 1, 2]},
    "sqlalchemy.cyextension.immutabledict": {"value": 1, "mutation_refused": True},
    "sqlalchemy.cyextension.resultproxy": {"tuplegetter": [10, 30]},
    "sqlalchemy.cyextension.util": {"distill": [{"a": 1}]},
}
_IV_CACHE: dict = {}


def _strict(text):
    return json.loads(text, object_pairs_hook=_kf_no_dupes)


def _iv_pinned(parts, digest, names):
    """(dict, None) or (None, reason): fixed path, bounded regular file, pinned SHA-256, literal assignments only."""
    import ast
    key = (parts, digest)
    if key in _IV_CACHE:
        return _IV_CACHE[key]
    res = (None, "unreadable")
    try:
        if not re.fullmatch(r"[0-9a-f]{64}", digest or ""):
            raise ValueError("digest not pinned")
        fd = os.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), *parts), os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size > (1 << 20):
                raise OSError("not a bounded regular file")
            raw = b""
            while len(raw) <= (1 << 20):
                b = os.read(fd, 1 << 16)
                if not b:
                    break
                raw += b
        finally:
            os.close(fd)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("bytes differ from the pinned SHA-256")
        tree = ast.parse(raw.decode("utf-8"))
        vals = {}
        for i, node in enumerate(tree.body):
            if i == 0 and node.__class__ is ast.Expr and isinstance(getattr(node, "value", None), ast.Constant):
                continue
            if node.__class__ is not ast.Assign or len(node.targets) != 1 or node.targets[0].__class__ is not ast.Name \
                    or node.targets[0].id in vals:
                raise ValueError("not a literal-assignment module")
            vals[node.targets[0].id] = ast.literal_eval(node.value)
        if set(vals) != set(names):
            raise ValueError("names differ")
        res = (vals, None)
    except (OSError, ValueError, SyntaxError, UnicodeDecodeError) as exc:
        res = (None, f"{type(exc).__name__}: {exc}")
    _IV_CACHE[key] = res
    return res


def _iv_inventory(version="0.5.6"):
    if version not in ("0.5.5", "0.5.6"):
        return None, f"no exact inventory for producer {version!r}"
    parts, digest = ((IV_INVENTORY_R2_FILE, IV_INVENTORY_R2_FILE_SHA256) if version == "0.5.5"
                     else (IV_INVENTORY_FILE, IV_INVENTORY_FILE_SHA256))
    v, err = _iv_pinned(parts, digest, ("INVENTORY", "REASONS"))
    if v is None:
        return None, err
    inv = v["INVENTORY"]
    if inv.__class__ is not dict or not inv or any(c not in ("host", "sandbox", "both") for c in inv.values()):
        return None, "malformed inventory"
    return inv, None


def _iv_kernel_ref(version="0.5.6"):
    parts, digest = ((IV_KERNEL_REF_R2_FILE, IV_KERNEL_REF_R2_SHA256) if version == "0.5.5"
                     else (IV_KERNEL_REF_FILE, IV_KERNEL_REF_SHA256))
    v, err = _iv_pinned(parts, digest,
                        ("KERNEL_REFERENCE_CONTRACT", "KERNEL_TEST_MANIFEST_REL", "KERNEL_TEST_MANIFEST_SHA256",
                         "KERNEL_TEST_MANIFEST_SIZE", "KERNEL_TEST_COUNT", "KERNEL_TEST_NODEIDS", "KERNEL_LIVE_IDENTITY_TEST",
                         "KERNEL_SNAPSHOT_TREE_SHA256", "KERNEL_SNAPSHOT_FILES"))
    if v is None:
        return None, err
    ids, files = v["KERNEL_TEST_NODEIDS"], v["KERNEL_SNAPSHOT_FILES"]
    tree = hashlib.sha256("".join(f"{k}\0{f['sha256']}\n" for k, f in sorted(files.items())).encode()).hexdigest()
    if not (ids.__class__ is list and len(ids) == v["KERNEL_TEST_COUNT"] == len(set(ids)) and tree == v["KERNEL_SNAPSHOT_TREE_SHA256"]
            and set(files) == set(KF_ALLOWLIST) and all(IV_NODEID.match(i) for i in ids)):
        return None, "kernel reference inconsistent"
    return v, None


def _iv_runner_ref():
    return _iv_pinned(IV_RUNNER_REF_FILE, IV_RUNNER_REF_SHA256,
                      ("RUNNER_REFERENCE_CONTRACT", "LIBPQ_PATH", "LIBPQ_SONAME_LINK", "LIBPQ_SHA256", "LIBPQ_SIZE",
                       "LIBPQ_DEV_MAJOR_MINOR", "LIBPQ_INODE", "LIBPQ_VERSION_NUM", "LIBPQ_PACKAGE", "PSYCOPG_VERSION",
                       "PSYCOPG_PQ_IMPL"))


def _iv_platform_ref():
    v, err = _iv_pinned(IV_PLATFORM_REF_FILE, IV_PLATFORM_REF_SHA256,
                        ("PLATFORM_DATA_REFERENCE_CONTRACT", "PLATFORM_DATA_MODULE", "PLATFORM_DATA_SOURCE", "PLATFORM_DATA_SHA256",
                         "PLATFORM_DATA_SIZE", "PLATFORM_DATA_UID", "PLATFORM_DATA_GID", "PLATFORM_DATA_MODE",
                         "PLATFORM_DATA_INTERPRETER", "PLATFORM_DATA_PYTHON_VERSION", "PLATFORM_DATA_ABIFLAGS",
                         "PLATFORM_DATA_PLATFORM", "PLATFORM_DATA_MULTIARCH"))
    if v is None:
        return None, err
    name = v["PLATFORM_DATA_MODULE"]
    if not (v["PLATFORM_DATA_REFERENCE_CONTRACT"] == "platform-data-reference/1" and name.__class__ is str
            and name == "_sysconfigdata_%s_%s_%s" % (v["PLATFORM_DATA_ABIFLAGS"], v["PLATFORM_DATA_PLATFORM"], v["PLATFORM_DATA_MULTIARCH"])
            and v["PLATFORM_DATA_SOURCE"].__class__ is str and v["PLATFORM_DATA_SOURCE"].endswith("/" + name + ".py")
            and re.fullmatch(r"[0-9a-f]{64}", str(v["PLATFORM_DATA_SHA256"]))):
        return None, "platform data reference inconsistent"
    return v, None


def _iv_platform_ok(rec, pref, gate):
    """The probe consumed exactly the pinned platform-data source through the verifying loader; nothing denied."""
    keys = {"name", "source", "sha256", "size", "trusted", "loaded", "loader", "problems", "load_problems", "pyc_consulted"}
    if rec.__class__ is not dict or set(rec) != keys:
        return False
    want = (("name", pref["PLATFORM_DATA_MODULE"]), ("source", pref["PLATFORM_DATA_SOURCE"]), ("sha256", pref["PLATFORM_DATA_SHA256"]),
            ("size", pref["PLATFORM_DATA_SIZE"]), ("trusted", True), ("loaded", True), ("loader", "PinnedPlatformDataLoader"),
            ("problems", []), ("load_problems", []), ("pyc_consulted", False))
    if not all(strict_equal(rec.get(k), v) for k, v in want):
        return False
    denied = gate.get("denied") if gate.__class__ is dict else None
    return denied.__class__ is list and not [d for d in denied if d.__class__ is not str or d.startswith("_sysconfigdata")]


def _iv_outcome_of(v):
    if set(v) == set(IV_PHASES) and all(v[w] == "passed" for w in IV_PHASES):
        return "passed"
    return ",".join(f"{w}:{v.get(w, 'missing')}" for w in IV_PHASES if v.get(w) != "passed") or "incomplete"


def _iv_phase_shape(ph, oc, sm, rc, ids=None):
    """Structural problems of the per-phase test evidence (empty list = well formed, passed or failed)."""
    bad = []
    if ph.__class__ is not dict or oc.__class__ is not dict or sm.__class__ is not dict:
        return ["phases/outcomes/summary not objects"]
    for nid, v in ph.items():
        if nid.__class__ is not str or not IV_NODEID.match(nid) or v.__class__ is not dict or not v \
                or not set(v) <= set(IV_PHASES) or any(x.__class__ is not str or x not in
                                                       ("passed", "failed", "skipped", "xfailed", "xpassed") for x in v.values()):
            bad.append("malformed phase record")
            break
    if not bad:
        if set(oc) != set(ph) or any(x.__class__ is not str or x != _iv_outcome_of(ph[k]) for k, x in oc.items()):
            bad.append("outcomes are not the summary of the phase records")
        tally = {}
        for x in oc.values():
            tally[x] = tally.get(x, 0) + 1
        if not strict_equal(sm.get("outcomes"), tally):
            bad.append("summary counts differ from outcomes")
    if ids is not None and not bad and [n for n in ph if n not in ids]:
        bad.append("phase records outside the trusted IDs")
    d = sm.get("deselected")
    if d.__class__ is not int or d < 0:
        bad.append("deselected count malformed")
    if sm.get("duplicate_phase_reports") != [] or sm.get("unexpected_nodes") != []:
        bad.append("duplicate phase reports or unexpected nodes")
    if rc.__class__ is not int:
        bad.append("pytest exit malformed")
    elif not bad and rc == 0 and any(x != "passed" for x in oc.values()):
        bad.append("pytest exit 0 with a non-passed test")
    return bad


def exact_report_dev(rep, context, inv):
    """Exact-ID accounting of one fixed-runner report (restated; never imports producer code)."""
    ids = sorted(i for i, c in inv.items() if c in (context, "both"))
    n = len(ids)
    keys = {"runner", "context", "inventory_sha256", "ok", "discovered", "import_failures", "duplicates",
            "missing_from_discovery", "not_in_inventory", "invalid_context", "selected", "executed", "counts", "outcomes",
            "executed_equals_selected", "tests_run", "selected_ids_sha256"}
    dev = [] if rep.__class__ is dict and set(rep) == keys else ["report key set"]
    if rep.__class__ is not dict:
        return dev
    inv_digest = hashlib.sha256(json.dumps(inv, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    for k, v in (("runner", UT_RUNNER), ("context", context), ("inventory_sha256", inv_digest), ("ok", True),
                 ("discovered", len(inv)), ("import_failures", []), ("duplicates", []), ("missing_from_discovery", []),
                 ("not_in_inventory", []), ("invalid_context", []), ("selected", n), ("executed", n), ("tests_run", n),
                 ("executed_equals_selected", True),
                 ("selected_ids_sha256", hashlib.sha256("\n".join(ids).encode()).hexdigest()),
                 ("counts", {"pass": n, "fail": 0, "error": 0, "skip": 0, "expected_failure": 0, "unexpected_success": 0})):
        if not strict_equal(rep.get(k), v):
            dev.append(k)
    oc = rep.get("outcomes")
    if oc.__class__ is not dict or sorted(oc) != ids or any(x.__class__ is not str or x != "pass" for x in oc.values()):
        dev.append("outcomes are not exactly the trusted per-context IDs, each pass")
    elif context == "sandbox" and any(oc.get(t) != "pass" for t in UT_MANDATORY):
        dev.append("mandatory sandbox test")
    return dev


def _iv_norm(n):
    return re.sub(r"[-_.]+", "-", str(n)).lower()


def kernel_r2_findings(sec, kp, read, checks, lock, version=None):
    """0.5.5/0.5.6 kernel-foundation evidence judged against the pinned references and the fixed lock. 0.5.5 uses the
    historical R2 Kernel reference; 0.5.6 the current one plus the trusted platform-data identity."""
    out = []
    if version not in ("0.5.5", "0.5.6"):
        return [("c", f"no kernel evidence rule for producer {version!r}")]
    r3 = version == "0.5.6"
    ref, e1 = _iv_kernel_ref(version)
    run, e2 = _iv_runner_ref()
    pref, e3 = _iv_platform_ref() if r3 else ({}, None)
    if ref is None or run is None or pref is None:
        return [("c", f"trusted kernel/runner/platform reference unavailable: {e1 or e2 or e3}")]
    raw_out = read("files/probes/kernel_foundation.stdout.txt") or b""
    try:
        po = _strict(raw_out.decode("utf-8").strip().splitlines()[-1])
    except (ValueError, IndexError, UnicodeDecodeError):
        po = None
    if po.__class__ is not dict:
        out.append(("c", "kernel probe final line is not one strict JSON object"))
        po = {}
    man = read("files/kernel_test_manifest.json") or b""
    man_ok = hashlib.sha256(man).hexdigest() == ref["KERNEL_TEST_MANIFEST_SHA256"] and len(man) == ref["KERNEL_TEST_MANIFEST_SIZE"]
    try:
        mj = _strict(man.decode("utf-8"))
        man_ok = man_ok and mj.__class__ is dict and [t.get("nodeid") for t in mj.get("tests") or [] if t.__class__ is dict] == \
            ref["KERNEL_TEST_NODEIDS"] and mj.get("count") == ref["KERNEL_TEST_COUNT"] and mj.get("count").__class__ is int
    except (ValueError, UnicodeDecodeError, AttributeError):
        man_ok = False
    if not man_ok:
        out.append(("c", "kernel test manifest differs from the pinned 68-ID reference"))
    try:
        snap = _strict((read("files/kernel_snapshot_manifest.json") or b"{}").decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        snap = {}
    files = snap.get("files") if snap.__class__ is dict and snap.get("files").__class__ is dict else {}
    rf = ref["KERNEL_SNAPSHOT_FILES"]
    snap_ok = set(files) == set(rf) and all(
        files[k].__class__ is dict and files[k].get("sha256") == rf[k]["sha256"] and strict_equal(files[k].get("size"), rf[k]["size"])
        and files[k].get("source_mode") == rf[k]["source_mode"] for k in rf) and snap.get("tree_sha256") == ref["KERNEL_SNAPSHOT_TREE_SHA256"]
    if not snap_ok:
        out.append(("c", "kernel snapshot contents differ from the pinned reference"))
    tm = sec.get("test_manifest") if sec.get("test_manifest").__class__ is dict else {}
    if not (tm.get("sha256") == ref["KERNEL_TEST_MANIFEST_SHA256"] and strict_equal(tm.get("count"), ref["KERNEL_TEST_COUNT"])
            and tm.get("source") == "snapshot:" + ref["KERNEL_TEST_MANIFEST_REL"]):
        out.append(("c", "section test_manifest vs pinned reference"))
    pins = ({"kernel_reference_sha256": IV_KERNEL_REF_SHA256, "runner_reference_sha256": IV_RUNNER_REF_SHA256,
             "platform_data_reference_sha256": IV_PLATFORM_REF_SHA256} if r3 else
            {"kernel_reference_sha256": IV_KERNEL_REF_R2_SHA256, "runner_reference_sha256": IV_RUNNER_REF_SHA256})
    if not (strict_equal(sec.get("trust_references"), pins) and strict_equal(po.get("trust_references"), pins)):
        out.append(("c", "trust reference identities vs pinned"))
    for k in IV_RELAY + (("platform_data",) if r3 else ()):
        if not strict_equal(po.get(k), kp.get(k) if kp.__class__ is dict else None):
            out.append(("c", f"kernel probe {k} vs bootstrap relay"))
    ids = ref["KERNEL_TEST_NODEIDS"]
    col = po.get("collected") if po.get("collected").__class__ is list else []
    ph = po.get("phases") if po.get("phases").__class__ is dict else {}
    sm = po.get("summary") if po.get("summary").__class__ is dict else {}
    pc = po.get("checks") if po.get("checks").__class__ is dict else {}
    syntax = all(x.__class__ is str and IV_NODEID.match(x) for x in list(col) + list(ph))
    coll = (syntax and len(col) == len(ids) == len(set(col)) and set(col) == set(ids) and sm.get("collection_errors") == []
            and sm.get("collection_rejected") is False and strict_equal(sm.get("collected"), len(ids))
            and strict_equal(sm.get("expected"), len(ids)) and strict_equal(po.get("test_manifest_count"), len(ids)))
    # R3 (DEF-R2-02), restated independently: a failed phase is NOT a skip. well-formed evidence first, then
    # no-skip (zero deselected, no skipped/xfailed/xpassed phase), then completeness (all three phases passed)
    shape_bad = _iv_phase_shape(ph, po.get("outcomes"), sm, po.get("pytest_exit"), ids)
    for m in shape_bad:
        out.append(("c", "kernel test evidence: " + m))
    phases = (not shape_bad and set(ph) == set(ids)
              and all(v.__class__ is dict and set(v) == set(IV_PHASES) and all(v[w] == "passed" for w in IV_PHASES)
                      for v in ph.values())
              and sm.get("duplicate_phase_reports") == [] and sm.get("unexpected_nodes") == [])
    noskip = (not shape_bad and strict_equal(sm.get("deselected"), 0)
              and all(x not in ("skipped", "xfailed", "xpassed") for v in ph.values() for x in v.values()))
    passed = (coll and noskip and phases and strict_equal(po.get("pytest_exit"), 0) and strict_equal(po.get("outcomes"), {i: "passed" for i in ids})
              and strict_equal(sm.get("outcomes"), {"passed": len(ids)}) and strict_equal(po.get("pytest_argv"), IV_PYTEST_ARGV))
    ts = sec.get("tests") if sec.get("tests").__class__ is dict else {}
    if not (strict_equal(ts.get("collected"), len(col)) and strict_equal(ts.get("outcomes"), sm.get("outcomes"))):
        out.append(("c", "section tests vs probe output"))
    gb = po.get("import_gate_before_open") if po.get("import_gate_before_open").__class__ is dict else {}
    gate = gb.get("refused") is True and gb.get("third_party_loaded") == []
    refv = man_ok and snap_ok and po.get("test_manifest_sha256") == ref["KERNEL_TEST_MANIFEST_SHA256"] \
        and po.get("snapshot_tree_sha256") == ref["KERNEL_SNAPSHOT_TREE_SHA256"]
    ctr = po.get("controls") if po.get("controls").__class__ is dict else {}
    q = {"kf_q08_live_identity": _iv_q08(ctr.get("q08_live_identity")),
         "kf_q09_native_extensions": _iv_q09(ctr.get("q09_native_extensions"), lock),
         "kf_q10_system_libpq": _iv_q10(ctr.get("q10_system_libpq"), run),
         "kf_q11_resources_metadata": _iv_q11(ctr.get("q11_resources_metadata"), lock),
         "kf_q13_migration_rollback": _iv_q13(ctr.get("q13_migration_rollback"))}
    facts = {"kf_trusted_reference_verified": refv, "kf_import_gate_effective_before_open": gate,
             "kf_test_phases_complete": phases and coll, "kf_tests_collected_match_manifest": coll,
             "kf_no_skipped_or_deselected_tests": noskip, "kf_tests_all_passed": passed}
    facts.update({k: v for k, v in q.items()})
    if r3:
        facts["kf_platform_data_trusted"] = _iv_platform_ok(po.get("platform_data"), pref, po.get("import_gate"))
    for name, fact in facts.items():
        # R3: a probe claim the evidence refutes is a contradiction, exactly as for a relayed receipt label
        if pc.get(name) is True and not fact and po:
            out.append(("c", f"probe check {name}=True contradicts its own evidence"))
        fact = fact and pc.get(name) is True
        facts[name] = fact
        if checks.get(name) is True and not fact:
            out.append(("c", f"{name} labelled True, recomputed False"))
    if not all(facts.values()):
        out.append(("d", "kernel R2 proof: " + ",".join(sorted(k for k, v in facts.items() if not v))[:300]))
    return out


def _iv_q08(r):
    return (r.__class__ is dict and r.get("ok") is True
            and strict_equal(r.get("before"), {"session_user": "kernel_migrator", "current_user": "kernel_migrator"})
            and strict_equal(r.get("after"), {"session_user": "kernel_migrator", "current_user": "kernel_owner"})
            and r.get("backend_pid_stable") is True and strict_equal(r.get("guard_mutations"), 1)
            and strict_equal(r.get("wrong_identity"), {"verify": "IdentityMismatch", "mutate": "MutationDenied", "mutations": 0}))


def _iv_native_plan(lock):
    plan = []
    for n in sorted(lock["distributions"]):
        d = lock["distributions"][n]
        for rel in sorted(d["payload_files"]):
            if rel.endswith(".so") and "/tests/" not in rel:
                plan.append((n, d["version"], rel.split(".cpython-")[0].replace("/", "."), rel, d["payload_files"][rel]))
    return plan


def _iv_q09(r, lock):
    if lock is None or r.__class__ is not dict or r.get("ok") is not True:
        return False
    plan = _iv_native_plan(lock)
    mods = r.get("modules") if r.get("modules").__class__ is list else []
    if [m.get("module") for m in mods if m.__class__ is dict] != [p[2] for p in plan] or len(mods) != len(plan) \
            or r.get("expected_modules") != [p[2] for p in plan]:
        return False
    for m, (dist, ver, mod, rel, meta) in zip(mods, plan):
        mp = m.get("mapped") if m.get("mapped").__class__ is list else []
        if not (m.get("ok") is True and m.get("path") == IV_VIEW_DEPS + "/" + rel and m.get("relpath") == rel
                and m.get("distribution") == dist and m.get("version") == ver and m.get("sha256") == meta["sha256"]
                and strict_equal(m.get("size"), meta["size"]) and m.get("extension_loader") is True
                and m.get("loader") == "ExtensionFileLoader" and m.get("functional_ok") is True
                and mod in IV_FUNCTIONAL and strict_equal(m.get("functional"), IV_FUNCTIONAL[mod])
                and len(mp) == 1 and mp[0].__class__ is dict and mp[0].get("path") == m.get("path")
                and mp[0].get("deleted") is False and strict_equal(mp[0].get("inode"), m.get("inode"))):
            return False
    cx = r.get("context") if r.get("context").__class__ is dict else {}
    return (r.get("view_read_only") is True and r.get("sqlalchemy_has_cyextension") is True and r.get("privilege_context_ok") is True
            and cx.get("Seccomp") == "2" and cx.get("NoNewPrivs") == "1" and cx.get("CapEff") == "0000000000000000")


def _iv_q10(r, run):
    if r.__class__ is not dict or r.get("ok") is not True:
        return False
    mp = r.get("mapped") if r.get("mapped").__class__ is list else []
    mf = r.get("mapped_file") if r.get("mapped_file").__class__ is dict else {}
    return (r.get("psycopg_version") == run["PSYCOPG_VERSION"] and r.get("pq_impl") == run["PSYCOPG_PQ_IMPL"]
            and strict_equal(r.get("libpq_version"), run["LIBPQ_VERSION_NUM"]) and r.get("alternative_modules_loaded") == []
            and len(mp) == 1 and mp[0].__class__ is dict and mp[0].get("path") == run["LIBPQ_PATH"]
            and mp[0].get("dev") == run["LIBPQ_DEV_MAJOR_MINOR"] and strict_equal(mp[0].get("inode"), run["LIBPQ_INODE"])
            and mp[0].get("deleted") is False and mf.get("path") == run["LIBPQ_PATH"] and mf.get("dev") == run["LIBPQ_DEV_MAJOR_MINOR"]
            and strict_equal(mf.get("inode"), run["LIBPQ_INODE"]) and mf.get("sha256") == run["LIBPQ_SHA256"]
            and strict_equal(mf.get("size"), run["LIBPQ_SIZE"]))


def _iv_q11(r, lock):
    if lock is None or r.__class__ is not dict or r.get("ok") is not True:
        return False
    want = {_iv_norm(n): d["version"] for n, d in lock["distributions"].items()}
    ds = r.get("distributions") if r.get("distributions").__class__ is list else []
    names = [_iv_norm(d.get("name")) for d in ds if d.__class__ is dict]
    dist_ok = (len(names) == len(ds) == len(set(names)) and set(names) == set(want)
               and all(d.get("version") == want[_iv_norm(d.get("name"))] and d.get("metadata_path").__class__ is str
                       and d["metadata_path"].startswith(IV_VIEW_DEPS + "/") and d["metadata_path"].endswith(".dist-info")
                       and d.get("files_is_none").__class__ is bool for d in ds)
               and r.get("all_search_paths_under_view") is True and r.get("distributions_ok") is True)
    pl = lock["distributions"]["alembic"]["payload_files"]
    pre = "alembic/templates/generic/"
    tm = {k: v for k, v in pl.items() if k.startswith(pre)}
    rs = r.get("alembic_resources") if r.get("alembic_resources").__class__ is dict else {}
    res_ok = (set(rs) == set(tm) and pre + "script.py.mako" in rs
              and all(rs[k].__class__ is dict and rs[k].get("sha256") == tm[k]["sha256"] and strict_equal(rs[k].get("size"), tm[k]["size"])
                      and rs[k].get("match") is True for k in tm)
              and r.get("alembic_template_listing") == sorted(k[len(pre):] for k in tm) and r.get("alembic_resources_ok") is True)
    ps = r.get("pytest_settings") if r.get("pytest_settings").__class__ is dict else {}
    py_ok = (r.get("pytest_version") == lock["distributions"]["pytest"]["version"]
             and r.get("pluggy_version") == lock["distributions"]["pluggy"]["version"] and ps.get("assertmode") == "plain"
             and ps.get("cacheprovider_registered") is False and ps.get("plugin_autoload_disabled") is True
             and ps.get("inifile_ok") is True and r.get("pytest_ok") is True)
    return dist_ok and res_ok and py_ok and r.get("mako_render") == "40 + 2 = 42|&lt;k&amp;q&gt;" and r.get("mako_ok") is True


def _iv_obs(o, state):
    return (o.__class__ is dict and o.get("state") == state and o.get("inventory_sha256").__class__ is str
            and len(o["inventory_sha256"]) == 64 and o.get("kernel_info").__class__ is list
            and (strict_equal(o.get("revision"), [IV_HEAD_REVISION]) if state == "head" else o.get("revision") in (None, [])))


def _iv_q13(r):
    if r.__class__ is not dict or r.get("ok") is not True:
        return False
    pre, base = r.get("pre"), r.get("base")
    st = pre.get("state") if pre.__class__ is dict else None
    tx = r.get("in_transaction") if r.get("in_transaction").__class__ is dict else {}
    fl = r.get("failure") if r.get("failure").__class__ is dict else {}
    steps = r.get("steps") if r.get("steps").__class__ is list else []
    want = (["downgrade_to_base"] if st == "head" else []) + ["upgrade_control", "downgrade_control"] + (["restore_head"] if st == "head" else [])
    return (st in ("head", "base") and _iv_obs(pre, st) and _iv_obs(base, "base")
            and strict_equal(tx.get("revision"), [IV_HEAD_REVISION]) and tx.get("inventory_is_head") is True
            and fl.get("raised") == "MigrationFailed" and "QualificationInjectedFailure" in str(fl.get("message"))
            and strict_equal(r.get("after_failure"), base) and _iv_obs(r.get("after_upgrade"), "head")
            and strict_equal(r.get("after_downgrade"), base) and strict_equal(r.get("final"), pre)
            and [x.get("step") for x in steps if x.__class__ is dict] == want and all(x.get("result") is True for x in steps)
            and all(x.get("noop") is False for x in steps if x.get("step") in ("upgrade_control", "downgrade_control")))


def _unit_test_dev(rec, version):
    if rec.__class__ is not dict:
        return ["unit_tests raw record missing"]
    text = rec.get("stdout")
    try:
        last = _strict(text.strip().splitlines()[-1]) if text.__class__ is str and text.strip() else None
    except ValueError:
        last = None
    rep = rec.get("result")
    if rep.__class__ is not dict or not strict_equal(rep, last):
        return ["runner report is not the final stdout JSON line"]
    if version in EXACT_ID_PRODUCERS:
        inv, err = _iv_inventory(version)
        return [f"trusted inventory: {err}"] if inv is None else exact_report_dev(rep, "sandbox", inv)
    dev = []
    for k, v in (("runner", UT_RUNNER), ("context", "sandbox"), ("inventory_sha256", UT_INVENTORY_SHA256), ("ok", True),
                 ("executed_equals_selected", True), ("selected", UT_SELECTED), ("executed", UT_SELECTED),
                 ("tests_run", UT_SELECTED), ("import_failures", []), ("duplicates", []), ("missing_from_discovery", []),
                 ("not_in_inventory", []), ("invalid_context", [])):
        if not strict_equal(rep.get(k), v):
            dev.append(f"{k}={rep.get(k)!r}")
    if not strict_equal(rep.get("counts"), {"pass": UT_SELECTED, "fail": 0, "error": 0, "skip": 0,
                                            "expected_failure": 0, "unexpected_success": 0}):
        dev.append("counts")
    oc = rep.get("outcomes")
    if oc.__class__ is not dict or len(oc) != UT_SELECTED or set(oc.values()) != {"pass"}:
        dev.append("outcomes")
    elif any(oc.get(t) != "pass" for t in UT_MANDATORY):
        dev.append("mandatory sandbox test")
    return dev


def probe_terminal_review(r, read, mode, main, recs):
    """-> (probes by name, terminal_ok, [(kind, msg)]). Duplicates are refused before keying by name."""
    found = []
    ver = (r.get("harness") or {}).get("version")
    full = ver in TERM_RECORD_PRODUCERS
    named = [x for x in recs if x.__class__ is dict and x.get("probe").__class__ is str and x.get("probe")]
    if len(named) != len(recs):
        found.append(("c", "malformed probe command record"))
    counts = {}
    for x in named:
        counts[x["probe"]] = counts.get(x["probe"], 0) + 1
    dups = sorted(k for k, v in counts.items() if v > 1)
    if dups:
        found.append(("c", f"duplicate probe command records {dups}"))
        return {}, False, found
    probes = {x["probe"]: x for x in named}
    if not main:
        return probes, True, found
    want_keys = CMD_KEYS_FULL if full else CMD_KEYS_LEGACY
    for n, x in probes.items():
        if set(x) != want_keys:
            found.append(("c", f"probe command record {n} keys vs harness {ver} contract"))
    braw = _js(read("files/bootstrap_result.json"))
    raw = braw.get("probes") if braw.__class__ is dict else None
    if raw.__class__ is not dict:
        found.append(("c", "raw bootstrap result lacks probe records"))
        raw = {}
    if set(raw) != set(probes):
        found.append(("c", "raw probe record set vs command records"))
    ok = set(probes) == set(PROBES[mode]) and set(raw) == set(probes) and not found
    for n, x in probes.items():
        rr = raw.get(n)
        if rr.__class__ is not dict:
            ok = False
            continue
        for f in RAW_BOUND + (TERM_ADDED if full else ()):
            if not (f in x and f in rr and strict_equal(x[f], rr[f])):
                found.append(("c", f"{n}.{f} command record vs raw probe record"))
        for st in ("stdout", "stderr"):
            if not (rr.get(st).__class__ is str and x.get(st + "_sha256") == _h(rr[st].encode())):
                found.append(("c", f"{n}.{st}_sha256 vs raw probe record"))
        dev = _term_dev(mode, n, x, TERM_LEGACY + (TERM_ADDED if full else ())) + _term_dev(mode, n, rr, TERM_LEGACY + TERM_ADDED)
        for d in dev:
            found.append(("d", "probe terminal state " + d))
        ok = ok and not dev
    if mode == "self-test":
        cont = braw.get("containment") if braw.__class__ is dict else None
        dl = cont.get("deadline") if cont.__class__ is dict else None
        fl = cont.get("flood") if cont.__class__ is dict else None
        rdl, rfl = raw.get("containment_deadline") or {}, raw.get("containment_flood") or {}
        if dl.__class__ is not dict or fl.__class__ is not dict:
            found.append(("c", "raw containment summary missing"))
            return probes, False, found
        for k in ("timed_out", "killed_reason", "seconds", "clean", "drain_expired"):
            if not (k in dl and strict_equal(dl[k], rdl.get(k))):
                found.append(("c", f"containment.deadline.{k} vs raw probe"))
        for k in ("stdout_total", "stdout_truncated", "killed_reason", "exit_code", "clean"):
            if not (k in fl and strict_equal(fl[k], rfl.get(k))):
                found.append(("c", f"containment.flood.{k} vs raw probe"))
        none_left = dl.get("processes_left").__class__ is list and dl.get("processes_left") == []
        if not none_left:
            found.append(("d", "processes left after the deadline probe"))
        ch = braw.get("checks") if (braw.get("checks")).__class__ is dict else {}
        if ch.get("deadline_kills_whole_probe_tree") is True and not (
                rdl.get("timed_out") is True and rdl.get("killed_reason") == "deadline" and none_left and rdl.get("clean") is True):
            found.append(("c", "child deadline_kills_whole_probe_tree vs raw deadline probe"))
        if ch.get("output_bounded_and_truncation_marked") is True and not (
                rfl.get("stdout_truncated") is True and rfl.get("killed_reason") == "output hard cap exceeded" and rfl.get("clean") is True):
            found.append(("c", "child output_bounded_and_truncation_marked vs raw flood probe"))
        ok = ok and none_left
        if full:
            ut = _unit_test_dev(raw.get("unit_tests"), ver)
            found += [("d", "in-sandbox tests: " + d) for d in ut]
            if ut and (r.get("checks") or {}).get("unit_tests_pass_in_sandbox") is True:
                found.append(("c", "unit_tests_pass_in_sandbox=True contradicts the fixed-inventory runner evidence"))
    return probes, ok, found


def semantic_findings(r, read):
    acceptance = r.get("overall_status") in ("PASS", "FAILED_CLOSED_AS_EXPECTED")
    fault, mode = r.get("fault_injection"), r.get("mode")
    checks = r.get("checks") if isinstance(r.get("checks"), dict) else {}
    out = []

    def consistency(ok, msg):
        if not ok:
            out.append("consistency: " + msg)

    def decisive(ok, msg):
        if acceptance and not ok:
            out.append("decisive: " + msg)

    def only_if(name, fact):            # a True label requires the recomputed fact
        if checks.get(name) is True and not fact:
            out.append(f"consistency: {name} labelled True, recomputed False")

    if (r.get("harness") or {}).get("version") in STRICT_JSON_PRODUCERS:   # R2 (A3): duplicate keys are fabrication
        for rel in ["files/bootstrap_result.json"] + (sorted(KF_FILES) if mode == KF_MODE else []):
            b = read(rel)
            if b is not None:
                try:
                    _strict(b.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    out.append(f"consistency: {rel} is not strict JSON")
        for name in PROBES.get(mode, ()):
            b = read(f"files/probes/{name}.stdout.txt")
            lines = b.decode("utf-8", "replace").strip().splitlines() if b else []
            if lines and lines[-1].lstrip().startswith("{"):
                try:
                    _strict(lines[-1])
                except ValueError:
                    out.append(f"consistency: probe {name} final JSON line is not strict JSON")

    def equals(name, fact):              # label must equal the recomputed fact
        if name in checks and checks[name] != fact:
            out.append(f"consistency: {name}={checks[name]} but recomputed {fact}")

    try:
        # ---- namespaces, kind-specific labels
        ns = r["namespaces"]
        pb, pa, ch = ns.get("parent_before"), ns.get("parent_after"), ns.get("child") or {}

        def labelled(d, full):
            return isinstance(d, dict) and (set(d) == {"mnt", "net", "pid", "ipc"} if full else set(d) <= {"mnt", "net", "pid", "ipc"}) \
                and all(isinstance(v, str) and re.match(r"^" + k + r":\[\d+\]$", v) for k, v in d.items())
        consistency(labelled(pb, True) and labelled(pa, True), "parent namespace labels wrong or malformed")
        consistency(labelled(ch, False) and (not ch or labelled(ch, True)), "child namespace labels wrong or malformed")
        equals("parent_ns_unchanged", pb == pa)
        # ---- parent / child mount tables vs raw files
        mb, ma = read("files/parent_mountinfo_before.txt"), read("files/parent_mountinfo_after.txt")
        pmt = r["parent_mount_table"]
        consistency(mb is not None and pmt.get("sha256_before") == _h(mb), "sha256_before vs raw parent mountinfo")
        consistency(ma is not None and pmt.get("sha256_after") == _h(ma), "sha256_after vs raw parent mountinfo")
        same = mb is not None and mb == ma
        consistency(pmt.get("unchanged") is same, "parent_mount_table.unchanged vs raw tables")
        equals("parent_mountinfo_unchanged", same)
        decisive(same and pb == pa, "parent mount table or namespaces changed")
        if fault is None:
            for key, f in (("sha256_final", "child_mountinfo_final"), ("sha256_inherited", "child_mountinfo_inherited"),
                           ("sha256_after_masking", "child_mountinfo_after_masking")):
                b = read(f"files/{f}.txt")
                consistency(b is not None and r["child_mount_table"].get(key) == _h(b), f"child {key} vs raw")
            kinds_differ = labelled(ch, True) and all(ch[k] != pb[k] for k in ch)
            only_if("child_ns_differs_from_parent", kinds_differ)
            decisive(kinds_differ, "child namespaces not complete and distinct")
        # ---- resources vs raw resources.json and the reviewed envelope
        res, raw_res = r["resources"], _js(read("files/resources.json"))
        consistency(isinstance(raw_res, dict), "raw resources.json missing")
        raw_res = raw_res or {}
        for k in ("requested", "effective_limits", "qualification", "calibration", "destroy"):
            consistency(k in res and k in raw_res and strict_equal(raw_res[k], res[k]), f"resources.{k} vs raw resources.json (type-aware)")
        req, eff = res.get("requested") or {}, res.get("effective_limits") or {}
        consistency(all(type(req.get(k)) is int and req[k] == v for k, v in ENVELOPE.items()), "requested envelope is not the reviewed one")
        try:
            limits_ok = (_num(eff.get("memory.limit_in_bytes")) == ENVELOPE["memory_bytes"]
                         and _num(eff.get("pids.max")) == ENVELOPE["pids"]
                         and _num(eff.get("cpu.cfs_quota_us")) == ENVELOPE["cpu_quota_us"]
                         and _num(eff.get("cpu.cfs_period_us")) == ENVELOPE["cpu_period_us"]
                         and (eff.get("memory.memsw.limit_in_bytes") is None
                              or _num(eff["memory.memsw.limit_in_bytes"]) == ENVELOPE["memory_bytes"]))
        except ValueError:
            limits_ok = False
        consistency(eff.get("matches_requested") is limits_ok, "matches_requested vs recorded limit numbers")
        equals("cgroup_limits_effective", limits_ok)
        decisive(limits_ok, "effective aggregate limits differ from the reviewed envelope")
        q = res.get("qualification") if isinstance(res.get("qualification"), dict) else {}
        qchecks = q.get("checks") if isinstance(q.get("checks"), dict) else {}
        want = QUAL_MAIN if fault is None else QUAL_FAULT
        stray = sorted(k for k in qchecks if k not in want)
        consistency(not stray, f"qualification keys not in this run type's contract: {stray}")
        consistency(all(v is True or v is False for v in qchecks.values()), "qualification values must be literal Booleans")
        qualified = set(qchecks) == want and all(qchecks[k] is True for k in want)
        decisive(set(qchecks) == want, f"qualification key set differs from the contract (missing {sorted(want - set(qchecks))})")
        decisive(all(qchecks.get(k) is True for k in want), "a required qualification value is not literal true")
        consistency(q.get("ok") is qualified, "qualification.ok vs the exact contract")
        consistency(q.get("requested") == {k: req.get(k) for k in ENVELOPE}, "qualification.requested vs requested")
        equals("resource_envelope_qualified_before_launch", qualified and q.get("decided_before_launch") is True)
        decisive(qualified and q.get("decided_before_launch") is True and qchecks.get("effective_limits_match_requested") is True,
                 "envelope not qualified before launch")
        cal = res.get("calibration") or {}
        if fault is None:
            pc, mc, cc = cal.get("pids") or {}, cal.get("memory") or {}, cal.get("cpu") or {}

            def clean_run(x):
                run = x.get("run") or {}
                return run.get("clean", True) is True and not run.get("timed_out")
            started = re.search(r"started (\d+)", str(pc.get("stdout", "")))
            facts = {
                "pids": (pc.get("limit") == 4 and "fork_refused_after" in str(pc.get("stdout", "")) and started is not None
                         and int(started.group(1)) < 8 and str(pc.get("pids.events", "")).strip() not in ("", "max 0") and clean_run(pc)),
                "memory": (mc.get("limit_bytes") == 64 << 20 and mc.get("exit_code") == -9 and "oom_kill 1" in str(mc.get("oom_control", ""))
                           and type(mc.get("max_usage_in_bytes")) is int and mc["max_usage_in_bytes"] <= 64 << 20 and clean_run(mc)),
            }
            thr = re.search(r"nr_throttled (\d+)", str(cc.get("cpu.stat", "")))
            try:
                facts["cpu"] = float(cc["cpu_s"]) < 0.5 * float(cc["wall_s"]) and thr is not None and int(thr.group(1)) > 0 and clean_run(cc)
            except (KeyError, TypeError, ValueError):
                facts["cpu"] = False
            for k, v in facts.items():
                consistency((cal.get(k) or {}).get("enforced") is v, f"calibration.{k}.enforced vs raw observations")
            proven = all(facts.values()) and not cal.get("errors") and not cal.get("leftover_subgroups")
            consistency(cal.get("ok") is proven, "calibration.ok vs raw observations")
            equals("resource_calibration_enforced", proven)
            decisive(proven and qchecks.get("calibration_enforced") is True, "kernel enforcement not proven")
            try:
                decisive(_num((res.get("usage_at_end") or {}).get("memory.max_usage_in_bytes")) <= ENVELOPE["memory_bytes"],
                         "peak memory above envelope")
            except ValueError:
                decisive(False, "peak memory unreadable")
        else:
            consistency(cal.get("ok") is None and "skipped" in cal, "fault run calibration not recorded as skipped")
            decisive(qchecks.get("calibration_skipped_for_fixed_fault_after_envelope_verified") is True, "calibration skip not justified")
        boot0 = (r.get("commands") or [{}])[0]
        own_found, owned_map = ownership_findings(r, res, raw_res, read)
        for kind, msg in own_found:
            consistency(False, msg)
        for kind, msg in teardown_findings(res, raw_res, boot0 if boot0.__class__ is dict else {}, owned_map):
            (consistency if kind == "c" else decisive)(False, msg)
        gone = teardown_findings.destroy_ok
        equals("cgroup_empty_and_removed", res.get("members_left_before_sweep") == [] and gone)
        decisive(res.get("members_left_before_sweep") == [] and gone, "cgroups not verifiably empty and removed")
        de = res.get("destroy") if isinstance(res.get("destroy"), dict) else {}
        # ---- cleanup
        cl = r["cleanup"]
        cl_paths = cl.get("paths") or {}
        cl_ok = bool(cl_paths) and all(isinstance(v, dict) and v.get("removed") is True for v in cl_paths.values()) \
            and cl.get("host_processes_left") == [] and cl.get("cgroups_removed") is True
        consistency(cl.get("ok") is cl_ok, "cleanup.ok vs record")
        consistency(cl.get("cgroups_removed") is (de.get("ok") is True), "cleanup.cgroups_removed vs destroy")
        equals("cleanup_ok", cl_ok)
        equals("no_host_process_left", cl.get("host_processes_left") == [])
        decisive(cl_ok, "cleanup incomplete")
        # ---- command records vs raw files, bounds, exit codes
        cmds = r["commands"]
        boot = cmds[0]
        bounds = (r.get("output_bounds") or {}).get("bootstrap") or {}
        consistency(bool(bounds) and all(boot.get(k) == v for k, v in bounds.items()), "output_bounds.bootstrap vs command record")
        code = (r.get("child_exit") or {}).get("code")
        consistency(code == boot.get("exit_code"), "child_exit.code vs bootstrap exit code")
        in_bounds = boot.get("stdout_truncated") is False and boot.get("killed_reason") is None
        equals("bootstrap_output_within_bounds", in_bounds)
        only_if("bootstrap_termination_clean", boot.get("clean") is True)
        probes, term_ok, term_found = probe_terminal_review(r, read, mode, fault is None, cmds[1:])
        for kind, msg in term_found:
            (consistency if kind == "c" else decisive)(False, msg)
        complete = in_bounds and boot.get("stderr_truncated") is False and boot.get("clean") is True and not any(
            p.get(s + "_truncated") and (n, s) != FLOOD_TRUNCATION_OK for n, p in probes.items() for s in ("stdout", "stderr"))
        complete = complete and term_ok
        only_if("required_evidence_complete", complete)
        decisive(in_bounds and boot.get("clean") is True and complete, "bootstrap bounds/termination/evidence completeness/probe terminal states")
        for n, p in probes.items():
            for s in ("stdout", "stderr"):
                consistency(p.get(s + "_sha256") == _h(read(f"files/probes/{n}.{s}.txt")), f"{n}.{s}_sha256 vs raw probe file")
        if fault is None:
            consistency(set(probes) == set(PROBES[mode]), "probe command set vs mode")
            equals("child_exit_zero", code == 0)
            decisive(code == 0, "child exit non-zero")
        else:
            consistency(not probes, "fault run recorded probe commands")
            equals("child_failed_with_expected_code", code == FAULT_EXIT[fault])
            equals("probe_never_started", not probes)
            decisive(code == FAULT_EXIT[fault], "fault exit code")
        boot_raw = _js(read("files/bootstrap_result.json"))
        if isinstance(boot_raw, dict) and type(boot_raw.get("exit_code")) is int:
            consistency(boot_raw["exit_code"] == code, "raw bootstrap exit code vs child_exit")
        if fault is not None:
            return out
        # ---- identity vs raw sandbox probe output and attestation
        ident = r["identity"]
        sp = _probe_json(read("files/probes/sandbox_probe.stdout.txt")) or {}
        at = _att(read("files/probes/sandbox_probe.stderr.txt")) or {}
        consistency(bool(sp) and bool(at), "raw sandbox probe output/attestation missing")
        for k in ("uid", "gid", "groups", "status"):
            consistency(ident.get(k) == sp.get(k), f"identity.{k} vs raw sandbox probe")
        consistency(ident.get("privdrop_attestation") == at, "identity.privdrop_attestation vs raw attestation")
        status = ident.get("status") or {}
        u4, g4 = _four(status.get("Uid")), _four(status.get("Gid"))
        uid, gid = ident.get("uid"), ident.get("gid")
        consistency(u4 is not None and set(u4) == {uid}, "identity.uid vs status Uid")
        consistency(g4 is not None and set(g4) == {gid}, "identity.gid vs status Gid")
        consistency(at.get("status") == status, "attestation status vs probe status")
        try:
            no_caps = all(int(status[c], 16) == 0 for c in CAPS)
        except (KeyError, TypeError, ValueError):
            no_caps = False
        unprivileged = type(uid) is int and uid != 0 and type(gid) is int and gid != 0 and u4 is not None and 0 not in u4
        only_if("probe_uid_nonroot", unprivileged)
        only_if("probe_caps_zero", no_caps)
        only_if("probe_no_new_privs", status.get("NoNewPrivs") == "1")
        only_if("probe_seccomp_filter", status.get("Seccomp") == "2")
        decisive(unprivileged and ident.get("groups") == [] and no_caps and status.get("NoNewPrivs") == "1"
                 and status.get("Seccomp") == "2", f"probe privileges (uid={uid}, gid={gid})")
        decisive(at.get("profile") == "probe" and at.get("fds_at_exec") == [0, 1, 2], "attestation profile/fds")
        for n, p in probes.items():
            if p.get("profile") == "probe":
                consistency(p.get("uid") == uid, f"probe {n} uid vs identity.uid")
        sc = r["seccomp"]
        loaded = sc.get("bpf_sha256_loaded_by_sandbox_probe")
        consistency(loaded == at.get("seccomp_bpf_sha256"), "loaded seccomp hash vs raw attestation")
        consistency(sc.get("status_field") == status.get("Seccomp"), "seccomp.status_field vs status")
        reviewed = loaded is not None and loaded == ((sc.get("profiles") or {}).get("probe") or {}).get("bpf_sha256")
        only_if("seccomp_loaded_matches_reviewed_policy", reviewed)
        decisive(reviewed, "loaded seccomp program is not the reviewed policy")
        fh = r["fd_hygiene"]
        consistency((fh.get("sandbox_probe_attestation") or {}).get("inherited_fds_closed") == at.get("inherited_fds_closed"),
                    "fd_hygiene vs raw attestation")
        passed = (fh.get("fixture") or {}).get("passed_fds") or []
        fds_ok = bool(passed) and set(passed) <= set(at.get("inherited_fds_closed") or []) and at.get("fds_at_exec") == [0, 1, 2]
        only_if("fd_fixture_closed_before_exec", fds_ok)
        decisive(fds_ok, "inherited descriptors not proven closed")
        # ---- network vs raw bootstrap result
        net, rnet = r["network"], (boot_raw or {}).get("network") or {}
        for k in ("interfaces", "ipv4_routes", "ipv6", "ipv6_status", "ipv6_reason", "ipv6_doc_probe", "tcp_listeners",
                  "child_net_ns", "parent_net_ns", "cmdline"):
            consistency(k in net and net.get(k) == rnet.get(k), f"network.{k} vs raw")
        consistency(net.get("child_net_ns") == ch.get("net") and net.get("parent_net_ns") == pb.get("net"), "network ns vs namespaces")
        v6_status, v6_reason = ipv6_state(net.get("ipv6"), net.get("cmdline"), net.get("ipv6_doc_probe"))
        consistency(net.get("ipv6_status") == v6_status, f"ipv6_status vs independently recomputed {v6_status} ({v6_reason})")
        if v6_status != "UNKNOWN":
            consistency(net.get("ipv6_reason") == v6_reason, "ipv6_reason vs recomputed classification")
        lo_only = (net.get("interfaces") == ["lo"] and net.get("ipv4_routes") == [] and net.get("tcp_listeners") == []
                   and v6_status in ("DISABLED", "LOOPBACK_ONLY"))
        only_if("network_ok", lo_only)
        decisive(v6_status in ("DISABLED", "LOOPBACK_ONLY"), f"recomputed IPv6 state {v6_status}")
        decisive(lo_only, "network not loopback-only")
        # ---- raw child mount tables (independent parser and policy)
        for finding in mount_findings(r, boot_raw or {}, read, mode):
            (consistency if finding[0] == "c" else decisive)(False, finding[1])
        mfin = [f for f in mount_findings.last if f[0] == "d"]
        only_if("private_root_only_expected_mounts", not any("final" in f[1] for f in mfin))
        only_if("protected_roots_masked_ro_empty", not any("mask" in f[1] for f in mfin))
        only_if("no_unexpected_fuse", not any("inherited FUSE" in f[1] for f in mfin))
        if mode == "self-test":
            ipc, rip = r["ipc"], _js(read("files/ipc_fixture.json")) or {}
            for k in ("parent_positive_before", "parent_positive_after", "child_negative_controls", "view_socket_scan", "ipc_namespace"):
                consistency(ipc.get(k) == rip.get(k), f"ipc.{k} vs raw ipc_fixture.json")
            neg = ipc.get("child_negative_controls") or {}
            scan = ipc.get("view_socket_scan") or {}
            af = ipc.get("af_unix_in_probe_profile") or {}
            ipns = ipc.get("ipc_namespace") or {}
            consistency(ipns.get("child") == ch.get("ipc") and ipns.get("parent") == pb.get("ipc"), "ipc namespace vs namespaces")
            only_if("ipc_fixture_pathname_socket_unreachable", neg.get("pathname_socket_connect") == "ENOENT")
            only_if("ipc_fixture_abstract_socket_unreachable", neg.get("abstract_socket_connect") == "ECONNREFUSED")
            only_if("ipc_fixture_shm_marker_unreachable", neg.get("shm_marker_open") == "ENOENT")
            only_if("view_has_no_socket_inodes", scan.get("complete") is True and scan.get("sockets") == [])
            only_if("probe_af_unix_denied", bool(af) and set(af.values()) == {"EPERM"})
            decisive(neg == {**neg, **NEG_EXPECT} and all((ipc.get(k) or {}).get("ok") is True
                                                         for k in ("parent_positive_before", "parent_positive_after"))
                     and scan.get("complete") is True and scan.get("sockets") == [] and bool(af) and set(af.values()) == {"EPERM"},
                     "IPC proof")
        elif mode == KF_MODE:
            for kind, msg in kernel_findings(r, boot_raw or {}, read, checks):
                (consistency if kind == "c" else decisive)(False, msg)
            lk, _lerr = _kf_lock()
            for kind, msg in kernel_r2_findings(r.get("kernel_foundation") or {},
                                                ((boot_raw or {}).get("kernel_foundation") or {}).get("kernel_probe") or {},
                                                read, checks, lk, (r.get("harness") or {}).get("version")):
                (consistency if kind == "c" else decisive)(False, msg)
        else:
            pg, rpg = r["postgres_smoke"], (boot_raw or {}).get("postgres") or {}
            for k in ("provision", "client", "teardown", "pg_cgroup_membership", "expected_identity", "postgres_processes_after_teardown"):
                consistency(pg.get(k) == rpg.get(k), f"postgres_smoke.{k} vs raw")
            exp = pg.get("expected_identity") or {}
            sess = (pg.get("provision") or {}).get("sessions") or []
            boot_proof = len(sess) >= 2 and all(isinstance(x, dict) and isinstance(x.get("bootstrap_identity"), dict)
                                                and x.get("close_rc") == 0 for x in sess)
            last = (sess[-1] if sess else {}).get("full_identity_after_provenance") or {}
            nonce_proof = bool(exp) and all(last.get(k) == exp.get(k) for k in
                                            ("data_directory", "database", "nonce", "port", "socket_directory", "system_identifier"))
            cli = pg.get("client") or {}
            rt = cli.get("runtime_identity") or {}
            cli_proof = cli.get("ok") is True and set((cli.get("close_rc") or {"?": 1}).values()) == {0} and all(
                rt.get(k) == exp.get(k) for k in ("nonce", "system_identifier", "data_directory"))
            td = pg.get("teardown") or {}
            gone_pg = td.get("ok") is True and pg.get("postgres_processes_after_teardown") == [] \
                and pg.get("socket_listed_after_teardown") is False
            mem = pg.get("pg_cgroup_membership") or {}
            procs = mem.get("processes") or []
            in_cg = mem.get("ok") is True and bool(procs) and all(x.get("inside") is True for x in procs) and mem.get("outside") == []
            only_if("pg_provisioned_with_bootstrap_identity", boot_proof and nonce_proof)
            only_if("pg_client_identity_roles_and_close", cli_proof)
            only_if("pg_no_process_or_listener_after_teardown", gone_pg)
            only_if("pg_processes_in_run_cgroup", in_cg)
            decisive(boot_proof and nonce_proof and cli_proof and gone_pg and in_cg, "DB proof")
    except Exception as exc:  # noqa: BLE001 - malformed evidence is a controlled finding, never a crash
        out.append(f"consistency: malformed or missing mandatory field ({type(exc).__name__}: {exc})")
    return out


# ------------------------------------------------------------- kernel-foundation (own recomputation)
def _kf_no_dupes(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError("duplicate key")
        d[k] = v
    return d


def _kf_lock():
    """(lock, None) or (None, reason). Reads the trusted local lock once; accepts exact bytes only."""
    if "v" in _KF_LOCK_CACHE:
        return _KF_LOCK_CACHE["v"]
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), *KF_LOCK_REL)
    res = (None, "unreadable")
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("not a regular file")
            chunks = []
            while True:
                b = os.read(fd, 1 << 20)
                if not b:
                    break
                chunks.append(b)
                if sum(len(c) for c in chunks) > (1 << 20):
                    raise OSError("too large")
        finally:
            os.close(fd)
        raw = b"".join(chunks)
        if hashlib.sha256(raw).hexdigest() != KF_LOCK_SHA256:
            res = (None, "lock bytes differ from the fixed lock identity")
        else:
            lock = json.loads(raw, object_pairs_hook=_kf_no_dupes)
            why = _kf_lock_contract_errors(lock)
            res = (None, why) if why else (lock, None)
    except (OSError, ValueError) as exc:
        res = (None, f"{type(exc).__name__}: {exc}")
    _KF_LOCK_CACHE["v"] = res
    return res


def _kf_lock_contract_errors(lock):
    """The lock must agree with this verifier's own tables (identity, imports, counts, tree, header)."""
    if lock.__class__ is not dict or lock.get("contract") != "orchestra-kernel-wheel-candidate-lock/1" \
            or lock.get("status") != "REVIEWED_CANDIDATE_NOT_INSTALL_AUTHORIZATION" \
            or lock.get("wheelhouse_sha256") != KF_WHEELHOUSE_SHA256:
        return "lock header"
    ds = lock.get("distributions")
    if ds.__class__ is not dict or set(ds) != set(KF_WHEELS):
        return "lock distribution set"
    allp = {}
    for n, (ver, wsha, names) in KF_WHEELS.items():
        d = ds[n] if ds[n].__class__ is dict else {}
        if d.get("version") != ver or d.get("wheel_sha256") != wsha or sorted(d.get("import_names") or []) != list(names):
            return f"lock identity of {n}"
        pf = d.get("payload_files") if d.get("payload_files").__class__ is dict else {}
        di = str(d.get("wheel_record_path", "")).rsplit("/", 1)[0]
        for rel, e in pf.items():
            first = str(rel).split("/")[0]
            mod = first[:-3] if first.endswith(".py") else first
            if e.__class__ is not dict or not HEX64.match(str(e.get("sha256"))) or e.get("size").__class__ is not int \
                    or not _rel_ok(rel) or (first != di and mod not in names) or rel in allp \
                    or rel.endswith((".pth", ".pyc")) or "__pycache__" in rel.split("/"):
                return f"lock payload entry {rel!r}"
            allp[rel] = e
        exc = d.get("excluded_data_files")
        want = {KF_HEADER[2]: {"sha256": KF_HEADER[3], "size": KF_HEADER[4]}} if (n, ver) == KF_HEADER[:2] else {}
        if exc != want:
            return f"lock exclusions of {n}"
    tree = hashlib.sha256("".join(k + "\0" + allp[k]["sha256"] + "\n" for k in sorted(allp)).encode()).hexdigest()
    if len(allp) != KF_PAYLOAD_COUNT or tree != KF_PAYLOAD_TREE_SHA256:
        return "lock payload count or tree digest"
    return None


def _kf_deps_findings(deps, lock):
    """Own re-statement of the kernel-deps-view/3 rules (no harness code): direct-wheel source with the fixed
    wheelhouse identity; exact 12-distribution set; wheel identity, wheel size, original RECORD SHA-256 and RECORD
    row count from the lock; exact payload inventory (lock SHA-256 and size per file; missing, extra, modified or
    substituted entries rejected); EXACTLY one greenlet header exclusion and zero elsewhere; payload count, tree
    digest, view location, destination modes and ownership; strict key sets and types. This is a structural
    check of recorded evidence: it does not re-read the wheelhouse."""
    e = []
    if deps.__class__ is not dict:
        return ["manifest is not an object"]
    if set(deps) != {"contract", "ok", "problems", "source", "lock", "interpreter", "view", "distributions",
                     "top_level", "count", "tree_sha256", "expected_tree_sha256"}:
        e.append("unexpected or missing manifest keys")
    if deps.get("contract") != KF_DEPS_CONTRACT or deps.get("ok") is not True or deps.get("problems") != []:
        e.append("contract/ok")
    src = deps.get("source") if deps.get("source").__class__ is dict else {}
    if (set(src) != {"type", "wheelhouse_name", "wheelhouse_sha256", "wheelhouse_size", "wheel_dir", "input_dir"}
            or src.get("type") != "direct-wheel" or src.get("wheelhouse_name") != KF_WHEELHOUSE_NAME
            or src.get("wheelhouse_sha256") != KF_WHEELHOUSE_SHA256 or src.get("wheel_dir") != KF_WHEEL_DIR
            or src.get("wheelhouse_size").__class__ is not int or src.get("wheelhouse_size") != KF_WHEELHOUSE_SIZE
            or src.get("input_dir").__class__ is not str or not src.get("input_dir").startswith("/")):
        e.append("source is not the fixed direct-wheel wheelhouse")
    if deps.get("lock") != {"contract": "orchestra-kernel-wheel-candidate-lock/1", "sha256": KF_LOCK_SHA256,
                            "status": "REVIEWED_CANDIDATE_NOT_INSTALL_AUTHORIZATION", "wheelhouse_sha256": KF_WHEELHOUSE_SHA256,
                            "path": "/".join(KF_LOCK_REL)}:
        e.append("not bound to the fixed lock identity")
    view = deps.get("view")
    if view.__class__ is not dict or view != KF_VIEW or view.get("verified_after_write") is not True \
            or any(v.__class__ is not KF_VIEW[k].__class__ for k, v in view.items()):
        e.append("view location, ownership or modes")
    it = deps.get("interpreter") if deps.get("interpreter").__class__ is dict else {}
    if (set(it) != {"path", "realpath", "sha256", "flags"} or it.get("flags") != ["-I", "-S", "-B"]
            or HEX64.match(str(it.get("sha256"))) is None or it.get("path") != "/usr/local/bin/python3.13"):
        e.append("interpreter record")
    ds = deps.get("distributions")
    if ds.__class__ is not dict or set(ds) != KF_DEPENDENCIES:
        return e + ["distribution set is not exactly the fixed 12"]
    seen, top = {}, {}
    for n, (ver, wsha, names) in sorted(KF_WHEELS.items()):
        ld, d = lock["distributions"][n], ds[n]
        di = ld["wheel_record_path"].rsplit("/", 1)[0]
        if d.__class__ is not dict or set(d) != {"version", "wheel_filename", "wheel_member", "wheel_sha256", "wheel_size",
                                                 "wheel_record_sha256", "record_rows", "dist_info", "import_names",
                                                 "payload", "excluded"}:
            e.append(f"{n}: entry keys")
            continue
        want = {"version": ver, "wheel_filename": ld["wheel_filename"], "wheel_member": KF_WHEEL_DIR + ld["wheel_filename"],
                "wheel_sha256": wsha, "wheel_size": ld["wheel_size"], "wheel_record_sha256": ld["wheel_record_sha256"],
                "record_rows": len(ld["payload_files"]) + len(ld["excluded_data_files"]) + 1, "dist_info": di,
                "import_names": list(names)}
        if ld.get("wheel_sha256") != wsha or any(d[k].__class__ is not v.__class__ or d[k] != v for k, v in want.items()):
            e.append(f"{n}: wheel, RECORD or import identity differs from the fixed contract")
        pl = d["payload"] if d["payload"].__class__ is dict else {}
        if set(pl) != set(ld["payload_files"]):
            e.append(f"{n}: payload file set differs from the lock")
            continue
        for rel, x in pl.items():
            want_f = ld["payload_files"][rel]
            if (x.__class__ is not dict or set(x) != {"sha256", "size"} or x["sha256"].__class__ is not str
                    or x["size"].__class__ is not int or x["sha256"] != want_f["sha256"] or x["size"] != want_f["size"]):
                e.append(f"{n}: payload {rel} differs from the lock")
                break
            seen[rel] = want_f["sha256"]
            if top.setdefault(rel.split("/")[0], n) != n:
                e.append(f"{rel.split('/')[0]}: shared top level")
        ex = d["excluded"]
        need = 1 if (n, ver) == KF_HEADER[:2] else 0
        if ex.__class__ is not list or len(ex) != need:
            e.append(f"{n}: header exclusion cardinality {len(ex) if ex.__class__ is list else 'malformed'} (required {need})")
            continue
        for x in ex:
            good = {"category": "excluded_data", "path": KF_HEADER[2], "scheme": "headers", "sha256": KF_HEADER[3],
                    "size": KF_HEADER[4], "record_row": KF_HEADER_ROW, "record_row_count": 1, "in_view": False}
            if x.__class__ is not dict or set(x) != set(good) or any(x[k].__class__ is not v.__class__ or x[k] != v
                                                                     for k, v in good.items()):
                e.append(f"{n}: header exclusion differs from the fixed greenlet header contract")
    tree = hashlib.sha256("".join(k + "\0" + seen[k] + "\n" for k in sorted(seen)).encode()).hexdigest()
    if not (len(seen) == KF_PAYLOAD_COUNT == deps.get("count") and tree == KF_PAYLOAD_TREE_SHA256
            == deps.get("tree_sha256") == deps.get("expected_tree_sha256")):
        e.append("payload count or tree digest differs from the fixed contract")
    if deps.get("top_level") != top:
        e.append("top-level map")
    for first, n in top.items():
        mod = first[:-3] if first.endswith(".py") else first.split(".")[0] if first.endswith(".so") else first
        if first.endswith(".data") or mod in ("orchestra", "migrations", "tests", "site", "sitecustomize", "usercustomize") \
                or (not first.endswith(".dist-info") and (mod not in KF_WHEELS[n][2] or mod in sys.stdlib_module_names)):
            e.append(f"{first}: top-level name not allowed")
    return e


def kernel_findings(r, boot_raw, read, checks):
    """('c'|'d', message) findings for a kernel-foundation receipt, from raw evidence only."""
    out = []
    sec = r.get("kernel_foundation") or {}
    raw = boot_raw.get("kernel_foundation") or {}
    snap = _js(read("files/kernel_snapshot_manifest.json")) or {}
    try:   # R3: duplicate keys in the dependency manifest are fabricated evidence
        deps = json.loads(read("files/kernel_dependency_manifest.json") or b"{}", object_pairs_hook=_kf_no_dupes)
    except ValueError:
        deps = {"malformed": True}
    tman = _js(read("files/kernel_test_manifest.json")) or {}
    files = snap.get("files") if snap.get("files").__class__ is dict else {}
    tree = hashlib.sha256("".join(k + "\0" + str((v or {}).get("sha256")) + "\n" for k, v in sorted(files.items())).encode()).hexdigest()
    snap_ok = set(files) == KF_ALLOWLIST and tree == snap.get("tree_sha256") == (sec.get("snapshot") or {}).get("tree_sha256")
    if not snap_ok:
        out.append(("c", "kernel snapshot manifest vs allowlist/tree digest"))
    # F02 (01B-2A-R1) + R2: the dependency manifest is judged against THIS verifier's fixed contract and the
    # trusted local lock -- never against versions or hashes the receipt states about itself
    lock, lock_err = _kf_lock()
    if lock is None:
        out.append(("c", f"trusted Kernel dependency lock unavailable: {lock_err}"))
        dep_errs = ["no trusted lock"]
    else:
        try:
            dep_errs = _kf_deps_findings(deps, lock)
        except Exception as exc:  # noqa: BLE001 - malformed evidence is a controlled finding
            dep_errs = [f"malformed dependency manifest ({type(exc).__name__})"]
    deps_ok = not dep_errs
    for msg in dep_errs[:3]:
        out.append(("d", f"kernel dependency manifest: {msg}"))
    dtree = KF_PAYLOAD_TREE_SHA256 if deps_ok else None
    if sec.get("dependency_lock_sha256") != KF_LOCK_SHA256:
        out.append(("d", "kernel_foundation section not bound to the fixed dependency lock"))
    if sec.get("dependency_wheelhouse_sha256") != KF_WHEELHOUSE_SHA256 or sec.get("dependency_source") != "direct-wheel":
        out.append(("d", "kernel_foundation section not bound to the fixed direct-wheel wheelhouse"))
    tests = tman.get("tests") if tman.get("tests").__class__ is list else []
    expected = [t.get("nodeid") for t in tests if t.__class__ is dict]
    man_ok = bool(expected) and len(expected) == len(tests) == len(set(expected)) == tman.get("count") and all(
        t.get("critical") is True and t.get("expected") == "passed" for t in tests)
    if not man_ok:
        out.append(("c", "kernel test manifest malformed"))
    po = _probe_json(read("files/probes/kernel_foundation.stdout.txt")) or {}
    kp = raw.get("kernel_probe") or {}
    for k in ("collected", "outcomes", "snapshot_tree_sha256", "dependency_tree_sha256", "dependency_lock_sha256",
              "dependency_wheelhouse_sha256", "pytest_exit", "checks"):
        if po.get(k) != kp.get(k):
            out.append(("c", f"kernel probe {k} vs raw probe output"))
    collected = po.get("collected") if po.get("collected").__class__ is list else []
    outcomes = po.get("outcomes") if po.get("outcomes").__class__ is dict else {}
    pc = po.get("checks") if po.get("checks").__class__ is dict else {}
    seen = po.get("snapshot_tree_sha256") == tree and pc.get("kf_snapshot_manifest_verified") is True
    coll = man_ok and sorted(collected) == sorted(expected) and len(collected) == len(set(collected))
    noskip = coll and set(outcomes) == set(expected) and not [o for o in outcomes.values() if o in ("skipped", "xfailed", "xpassed")]
    passed = noskip and po.get("pytest_exit") == 0 and all(o == "passed" for o in outcomes.values())
    legacy = pc.get("kf_legacy_init_not_imported") is True
    # F02: startup contract, dependency view seen by the probe, import locations, -I -S -B on every
    # Python subprocess of the mode (command records: the wrapper and the wrapped interpreter)
    st = po.get("startup") if po.get("startup").__class__ is dict else {}
    fl = st.get("flags") if st.get("flags").__class__ is dict else {}
    flags_ok = True
    for i, x in enumerate(r.get("commands") or []):
        argv = x.get("argv") if x.__class__ is dict and x.get("argv").__class__ is list else []
        if "--" not in argv:
            flags_ok = False
            continue
        inner = argv[argv.index("--") + 1:]
        if inner[1:4] != ["-I", "-S", "-B"] or (i > 0 and argv[1:4] != ["-I", "-S", "-B"]):
            flags_ok = False
    startup = (pc.get("kf_startup_trusted") is True and st.get("violations") == [] and fl.get("isolated") == 1
               and fl.get("no_site") == 1 and fl.get("dont_write_bytecode") is True and flags_ok)
    deps_seen = (deps_ok and pc.get("kf_dependencies_verified") is True and po.get("dependency_tree_sha256") == dtree
                 and po.get("dependency_lock_sha256") == KF_LOCK_SHA256
                 and po.get("dependency_wheelhouse_sha256") == KF_WHEELHOUSE_SHA256)
    ig = po.get("import_gate") if po.get("import_gate").__class__ is dict else {}
    locations = pc.get("kf_import_locations_trusted") is True and ig.get("location_violations") == []
    # F03: trust mount ownership, seal, negative controls, absence after teardown
    tm = boot_raw.get("trust_mount") if boot_raw.get("trust_mount").__class__ is dict else {}
    ent = tm.get("entries") if tm.get("entries").__class__ is list else []
    owned = (tm.get("uid") == 0 and tm.get("gid") == 0 and tm.get("mode") == "0o755" and tm.get("dev") is not None
             and tm.get("dev") not in (tm.get("harness_dev"), tm.get("pg_dev")) and len(ent) == 1
             and ent[0].get("source") == "empire-harness-trust" and ent[0].get("fstype") == "tmpfs"
             and {"nosuid", "nodev", "noexec"} <= set(ent[0].get("options") or []))
    seal = raw.get("trust_seal") if raw.get("trust_seal").__class__ is dict else {}
    lines = seal.get("mountinfo") if seal.get("mountinfo").__class__ is list else []
    sealed = (seal.get("remount_rc") == 0 and len(lines) == 1 and len(str(lines[0]).split()) > 5
              and {"ro", "nosuid", "nodev", "noexec"} <= set(str(lines[0]).split()[5].split(",")))
    controls = True
    for name, role in (("kf_trust_pg", "pg"), ("kf_trust_kernel", "kernel")):
        t = _probe_json(read(f"files/probes/{name}.stdout.txt")) or {}
        att = t.get("attempts") if t.get("attempts").__class__ is dict else {}
        controls = controls and (t.get("ok") is True and t.get("role") == role and t.get("descriptor_readable") is True
                                 and t.get("descriptor_unchanged") is True and t.get("trust_listing_exact") is True
                                 and len(att) == 10 and all(v in ("EACCES", "EPERM", "EROFS", "EXDEV", "EBUSY")
                                                            for v in att.values()))
    mi_after = read("files/parent_mountinfo_after.txt") or b""
    absent = (b"empire-harness-trust" not in mi_after
              and (((r.get("cleanup") or {}).get("paths") or {}).get("newroot") or {}).get("removed") is True)
    if (sec.get("tests") or {}).get("collected") != len(collected):
        out.append(("c", "kernel_foundation.tests.collected vs probe output"))
    ib = _probe_json(read("files/probes/kf_inventory_before.stdout.txt")) or {}
    ia = _probe_json(read("files/probes/kf_inventory_after.stdout.txt")) or {}
    inv = ib.get("ok") is True and ia.get("ok") is True and bool(ib.get("digest"))
    sb, sa = (ib.get("sections") or {}), (ia.get("sections") or {})
    sentinel = inv and bool(sb.get("sentinel")) and sb.get("sentinel") == sa.get("sentinel")
    same = inv and ib.get("digest") == ia.get("digest") and sb == sa
    roles = inv and [x[0] for x in sb.get("roles") or [] if x.__class__ is list and str(x[0]).startswith("kernel_")] == [
        "kernel_migrator", "kernel_owner", "kernel_runtime"]
    isec = sec.get("inventory") or {}
    if isec.get("before_digest") != ib.get("digest") or isec.get("after_digest") != ia.get("digest"):
        out.append(("c", "kernel inventory digests vs raw inventory probes"))
    sess = (raw.get("provision") or {}).get("sessions") or []
    boot = len(sess) >= 2 and all(x.__class__ is dict and (x.get("bootstrap_identity")).__class__ is dict and x.get("close_rc") == 0
                                  for x in sess)
    desc = (raw.get("descriptor") or {}).get("trusted_mode_owner") is True
    td = raw.get("teardown") or {}
    gone = td.get("ok") is True and raw.get("postgres_processes_after_teardown") == [] and raw.get("socket_listed_after_teardown") is False
    mem = raw.get("pg_cgroup_membership") or {}
    procs = mem.get("processes") or []
    in_cg = mem.get("ok") is True and bool(procs) and all(x.get("inside") is True for x in procs) and mem.get("outside") == []
    for name, fact in (("kf_provisioned_with_bootstrap_identity", boot), ("kf_descriptor_trusted", desc),
                       ("kf_roles_effective", roles), ("kf_snapshot_manifest_verified", snap_ok and seen),
                       ("kf_tests_collected_match_manifest", coll), ("kf_no_skipped_or_deselected_tests", noskip),
                       ("kf_tests_all_passed", passed), ("kf_legacy_init_not_imported", legacy),
                       ("kf_public_sentinel_unchanged", sentinel), ("kf_non_kernel_objects_unchanged", same),
                       ("pg_teardown_exact_identity", td.get("ok") is True), ("pg_no_process_or_listener_after_teardown", gone),
                       ("pg_processes_in_run_cgroup", in_cg), ("kf_startup_trusted", startup),
                       ("kf_dependencies_verified", deps_seen), ("kf_import_locations_trusted", locations),
                       ("kf_trust_mount_owned_root", owned), ("kf_trust_mount_sealed_ro", sealed),
                       ("kf_trust_negative_controls", controls), ("kf_trust_mount_absent_after_teardown", absent)):
        if checks.get(name) is True and not fact:
            out.append(("c", f"{name} labelled True, recomputed False"))
    if not all((snap_ok, seen, deps_ok, coll, noskip, passed, legacy, sentinel, same, roles, boot, desc, gone, in_cg,
                startup, deps_seen, locations, owned, sealed, controls, absent)):
        out.append(("d", "kernel-foundation proof"))
    return out


def main(argv) -> int:
    if not argv:
        print(__doc__)
        return 2
    codes = []
    for p in argv:
        try:
            a = assess(p)
        except Exception as exc:  # noqa: BLE001 - malformed input must give a controlled result
            a = {"errors": [f"cannot verify: {type(exc).__name__}: {exc}"], "historical": False, "integrity_ok": False,
                 "acceptance_eligible": False}
        print(json.dumps({"receipt": p, "ok": not a["errors"], **a}))
        # 0 valid v5 evidence; 3 historical receipt whose integrity verified (never acceptance); 1 otherwise
        codes.append(0 if not a["errors"] else (3 if a["historical"] and a["integrity_ok"] else 1))
    return 1 if 1 in codes else (3 if 3 in codes else 0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
