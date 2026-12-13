"""Receipt schema v2 policy (R5): what a receipt MUST contain, per mode and expected fault.

Used by the producer (launcher) and by ``evidence.validate_receipt``. ``independent_verifier.py``
re-states these rules on its own (it does not import this module) so that a single bug cannot make
both the producer and the verifier agree on a wrong result.
"""
from __future__ import annotations

import json

from empire_harness.common import FAULT_EXPECTED_EXIT, FAULTS

SCHEMA_VERSION = 5
# 01B-1 (v1), 01B-1-R v0.2.0 (v2), 01B-1-R2 v0.3.0 (v3) and 01B-1-R3 v0.4.0 (v4): integrity-checked,
# never acceptance-eligible. Membership is tested by literal-int type, never by ==/in (True == 1).
HISTORICAL_SCHEMAS = (1, 2, 3, 4)
# Harness versions whose output is a schema-5 receipt, verified under ONE identical rule set (0.4.2 =
# ownership-binding and deadline-boundary closure; no schema change). A 0.4.1 receipt that contains an
# executed sweep lacks member_outcomes and is invalid under these rules.
V5_PRODUCER_VERSIONS = ("0.4.1", "0.4.2", "0.5.0", "0.5.1", "0.5.2", "0.5.3", "0.5.4", "0.5.5", "0.5.6")
# The kernel-foundation mode is accepted only from harness 0.5.4 (01B-2B-R1: probe terminal-state contract
# on top of the 0.5.3 direct-wheel view, kernel-deps-view/3). No genuine kernel-foundation receipt was ever
# produced by 0.5.0-0.5.3 (the runtime gate was closed), so restricting the mode reclassifies no artifact.
KERNEL_MODE_PRODUCER_VERSIONS = ("0.5.5", "0.5.6")   # 01B-2B-R2: trusted manifest/snapshot + qualification controls;
# 0.5.5 stays verifiable against its HISTORICAL (R2) Kernel reference and is never fresh; 0.5.6 (R3) adds the trusted
# platform-data identity and the corrected failed-receipt semantics
# (no genuine 0.5.4 kernel-foundation receipt exists: the runtime gate was always closed)

# --------------------------------------------------------------------- probe terminal-state contract (R1)
# Stage 01B-2B-R1 / F01. Every reviewed probe of a main run must end in exactly the terminal state its
# (mode, probe) entry defines. Values are compared type-strictly (True is not 1, "0" is not 0, a missing
# key is never a default success). Only the two self-test containment probes have intentional
# termination exceptions; their outcomes are derived from bounded_io.run_bounded (SIGKILL to the probe's
# own session => returncode -9) and from 24 genuine historical PASS receipts (evidence F01).
TERMINAL_CONTRACT = "probe-terminal/1"
# producers whose probe command records carry the full terminal-state fields (exact key set below);
# earlier v5 producers are checked on the fields they recorded plus the raw bootstrap probe records
TERMINAL_RECORD_PRODUCERS = ("0.5.4", "0.5.5", "0.5.6")
# producers whose receipts are eligible for FRESH qualification (older ones stay integrity/acceptance
# verifiable under their own rules, but never count as new qualification evidence)
FRESH_QUALIFICATION_PRODUCERS = ("0.5.6",)   # R3: 0.5.4/0.5.5 receipts keep their classification, never fresh
# 0.5.5 (R2, A3): acceptance-critical JSON (bootstrap result, kernel files, probe final lines) parsed strictly
STRICT_JSON_PRODUCERS = ("0.5.5", "0.5.6")
# 0.5.5 (R2, A1): in-sandbox unit-test outcomes bound to the EXACT trusted per-context ID set
EXACT_INVENTORY_PRODUCERS = ("0.5.5", "0.5.6")
# R3: producers whose Kernel evidence binds the trusted CPython platform-data module (DEF-R2-01)
PLATFORM_DATA_PRODUCERS = ("0.5.6",)
TERMINAL_FIELDS_LEGACY = ("exit_code", "timed_out", "killed_reason", "stdout_truncated", "stderr_truncated")
TERMINAL_FIELDS_ADDED = ("clean", "reaped", "drain_expired", "stdin_complete", "on_kill_error", "session_leftovers")
TERMINAL_FIELDS_FULL = TERMINAL_FIELDS_LEGACY + TERMINAL_FIELDS_ADDED
PROBE_RECORD_KEYS_LEGACY = frozenset(("probe", "argv", "uid", "profile", "seccomp", "exit_code", "seconds", "timed_out",
                                      "killed_reason", "stdout_total", "stdout_truncated", "stderr_total", "stderr_truncated",
                                      "stdout_sha256", "stderr_sha256"))
PROBE_RECORD_KEYS_FULL = PROBE_RECORD_KEYS_LEGACY | frozenset(TERMINAL_FIELDS_ADDED)
# fields a command record must carry with exactly the raw files/bootstrap_result.json probe record's value
RAW_BOUND_FIELDS = ("argv", "uid", "profile", "seccomp", "exit_code", "seconds", "timed_out", "killed_reason",
                    "stdout_total", "stdout_truncated", "stderr_total", "stderr_truncated")
ORDINARY_TERMINAL = {"exit_code": 0, "timed_out": False, "killed_reason": None, "stdout_truncated": False,
                     "stderr_truncated": False, "clean": True, "reaped": True, "drain_expired": False,
                     "stdin_complete": True, "on_kill_error": None, "session_leftovers": []}
TERMINAL_EXCEPTIONS = {
    ("self-test", "containment_deadline"): {**ORDINARY_TERMINAL, "exit_code": -9, "timed_out": True, "killed_reason": "deadline"},
    ("self-test", "containment_flood"): {**ORDINARY_TERMINAL, "exit_code": -9, "killed_reason": "output hard cap exceeded",
                                         "stdout_truncated": True},
}


# ------------------------------------------------------------------ in-sandbox fixed test inventory (R1 / R2)
FIXED_TEST_RUNNER = "fixed-inventory/1"
SANDBOX_MANDATORY_TESTS = (
    "empire_harness.tests.test_policy_contract.TestForbiddenProbeSafety.test_simulated_forbidden_call_under_live_filter",
    "empire_harness.tests.test_policy_contract.TestSandboxIdentityWhenInside.test_if_sandboxed_then_unprivileged_and_af_unix_denied",
)
# Historical R1 rule for genuine 0.5.4 receipts (count + R1 inventory digest + mandatory IDs). Kept verbatim so
# the 13 genuine R1 receipts keep their classification; never used for fresh 0.5.5 evidence.
R1_TEST_INVENTORY_SHA256 = "73cd272d3b879d8e12c74716fb6ce819955dce6303a8ec42e910a17c355c2869"
R1_SANDBOX_SELECTED_TESTS = 391

# R2 (A1): the trusted inventory is the pure-data file tests/inventory_contract.py, read (never imported) at a fixed
# path next to this module and accepted only with the SHA-256 pinned here (independently pinned in the standalone
# verifier). Every count is DERIVED from it; no count is maintained by hand.
INVENTORY_FILE_PARTS = ("tests", "inventory_contract.py")
HARNESS_INVENTORY_FILE_SHA256 = "7817d52ec16a90423b10b9ef2d1d868cf613cce5c7aadb323a4f9f071e3c377e"
# R3: the exact R2 inventory (480 IDs) is kept byte-identical for 0.5.5 receipts only
INVENTORY_R2_FILE_PARTS = ("tests", "inventory_contract_r2.py")
HARNESS_INVENTORY_R2_FILE_SHA256 = "5e1d3ed2f54380769460aa681247a2db33a2668f96a3e01fe78e40d95cd60d5d"
RUNNER_REPORT_KEYS = frozenset(("runner", "context", "inventory_sha256", "ok", "discovered", "import_failures", "duplicates",
                                "missing_from_discovery", "not_in_inventory", "invalid_context", "selected", "executed",
                                "counts", "outcomes", "executed_equals_selected", "tests_run", "selected_ids_sha256"))
OUTCOME_KINDS = ("pass", "fail", "error", "skip", "expected_failure", "unexpected_success")


def trusted_inventory(base_dir: str | None = None, version: str | None = None) -> dict:
    """{test_id: context} from the pinned inventory file of ``version`` (default: this harness); TrustError if absent,
    altered or malformed. 0.5.5 receipts are bound to the historical R2 inventory, 0.5.6 to the current one."""
    import os
    from empire_harness import kernel_bootstrap as kb
    base = base_dir or os.path.dirname(os.path.abspath(__file__))
    parts, digest = ((INVENTORY_R2_FILE_PARTS, HARNESS_INVENTORY_R2_FILE_SHA256) if version == "0.5.5"
                     else (INVENTORY_FILE_PARTS, HARNESS_INVENTORY_FILE_SHA256))
    if version not in (None, "0.5.5", "0.5.6"):
        raise kb.TrustError(f"no exact inventory for producer {version!r}")
    data = kb.parse_pinned_data(kb.read_pinned_file(os.path.join(base, *parts)), digest, ("INVENTORY", "REASONS"))
    inv = data["INVENTORY"]
    if not isinstance(inv, dict) or not inv or not all(isinstance(k, str) and v in ("host", "sandbox", "both")
                                                        for k, v in inv.items()):
        raise kb.TrustError("trusted inventory is malformed")
    return inv


def inventory_digest(inv: dict) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(inv, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def ids_digest(ids) -> str:
    import hashlib
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def runner_report_findings(rep, context: str, inv: dict) -> list[str]:
    """Exact-ID accounting of one fixed-runner report against the trusted inventory (host or sandbox context)."""
    if not isinstance(rep, dict):
        return ["runner report is not an object"]
    want_ids = sorted(i for i, c in inv.items() if c in (context, "both"))
    n = len(want_ids)
    f = []
    if set(rep) != RUNNER_REPORT_KEYS:
        f.append(f"runner report keys differ (missing {sorted(RUNNER_REPORT_KEYS - set(rep))}, unexpected {sorted(set(rep) - RUNNER_REPORT_KEYS)})")
    want = {"runner": FIXED_TEST_RUNNER, "context": context, "inventory_sha256": inventory_digest(inv), "ok": True,
            "discovered": len(inv), "import_failures": [], "duplicates": [], "missing_from_discovery": [],
            "not_in_inventory": [], "invalid_context": [], "selected": n, "executed": n, "tests_run": n,
            "executed_equals_selected": True, "selected_ids_sha256": ids_digest(want_ids),
            "counts": {"pass": n, "fail": 0, "error": 0, "skip": 0, "expected_failure": 0, "unexpected_success": 0}}
    for k, v in want.items():
        if not strict_equal(rep.get(k), v):
            f.append(f"runner report {k}={str(rep.get(k))[:80]!r}, required {str(v)[:80]!r}")
    oc = rep.get("outcomes")
    if not isinstance(oc, dict) or sorted(oc) != want_ids or any(type(v) is not str or v != "pass" for v in oc.values()):
        f.append("runner outcomes are not exactly the trusted per-context IDs, each 'pass'")
    elif context == "sandbox" and any(oc.get(t) != "pass" for t in SANDBOX_MANDATORY_TESTS):
        f.append("a mandatory sandbox-only test did not pass in the sandbox")
    return f


def _final_json(text):
    from empire_harness import kernel_bootstrap as kb
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        return kb.strict_json(text.strip().splitlines()[-1])
    except ValueError:
        return None


def unit_test_findings(raw_unit_tests, version: str) -> list[str]:
    """Deviations of the raw unit_tests probe record from the in-sandbox inventory contract of ``version``."""
    if not isinstance(raw_unit_tests, dict):
        return ["unit_tests raw probe record missing"]
    last = _final_json(raw_unit_tests.get("stdout"))
    rep = raw_unit_tests.get("result")
    if not isinstance(rep, dict) or not strict_equal(rep, last):
        return ["unit_tests result is not the runner's final stdout JSON line (or duplicate keys)"]
    if version in EXACT_INVENTORY_PRODUCERS:
        from empire_harness import kernel_bootstrap as kb
        try:
            inv = trusted_inventory(version=version)
        except kb.TrustError as exc:
            return [f"trusted harness inventory unavailable: {exc}"]
        return runner_report_findings(rep, "sandbox", inv)
    # ---- R1 rule (0.5.4), unchanged
    f = []
    want = {"runner": FIXED_TEST_RUNNER, "context": "sandbox", "inventory_sha256": R1_TEST_INVENTORY_SHA256,
            "ok": True, "executed_equals_selected": True, "selected": R1_SANDBOX_SELECTED_TESTS,
            "executed": R1_SANDBOX_SELECTED_TESTS, "tests_run": R1_SANDBOX_SELECTED_TESTS,
            "import_failures": [], "duplicates": [], "missing_from_discovery": [], "not_in_inventory": [], "invalid_context": []}
    for k, v in want.items():
        if not strict_equal(rep.get(k), v):
            f.append(f"unit_tests {k}={rep.get(k)!r}, required {v!r}")
    counts = {"pass": R1_SANDBOX_SELECTED_TESTS, "fail": 0, "error": 0, "skip": 0, "expected_failure": 0, "unexpected_success": 0}
    if not strict_equal(rep.get("counts"), counts):
        f.append(f"unit_tests counts={rep.get('counts')!r}")
    oc = rep.get("outcomes")
    if not isinstance(oc, dict) or len(oc) != R1_SANDBOX_SELECTED_TESTS or any(v != "pass" for v in oc.values()):
        f.append("unit_tests outcomes are not all 'pass' for exactly the selected tests")
    elif any(oc.get(t) != "pass" for t in SANDBOX_MANDATORY_TESTS):
        f.append("a mandatory sandbox-only test did not pass in the sandbox")
    return f


def expected_terminal(mode: str, probe: str) -> dict:
    """The exact terminal state required for ``probe`` in ``mode`` (ordinary unless an explicit exception)."""
    return TERMINAL_EXCEPTIONS.get((mode, probe), ORDINARY_TERMINAL)


def strict_equal(a, b) -> bool:
    """Type-strict equality (bool is not int, str is not int, list items compared recursively)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(strict_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(strict_equal(a[k], b[k]) for k in a)
    return a == b


def terminal_findings(mode: str, probe: str, rec, fields=TERMINAL_FIELDS_FULL) -> list[str]:
    """Deviations of one probe record from its terminal-state contract, over ``fields``."""
    if not isinstance(rec, dict):
        return [f"probe {probe}: record is not an object"]
    want = expected_terminal(mode, probe)
    out = []
    for f in fields:
        if f not in rec:
            out.append(f"probe {probe}: terminal field {f} missing")
        elif not strict_equal(rec[f], want[f]):
            out.append(f"probe {probe}: {f}={rec[f]!r}, contract requires {want[f]!r}")
    return out


def schema_kind(v) -> str:
    """'current', 'historical' or 'invalid' for a schema_version value; bool/float/str are invalid."""
    if type(v) is not int:
        return "invalid"
    if v == SCHEMA_VERSION:
        return "current"
    return "historical" if v in HISTORICAL_SCHEMAS else "invalid"

# R3 (G3-A): the FINAL resource-qualification record must carry exactly these keys, each the literal
# Boolean true, for an acceptance status. The pre-calibration record is not a receipt.
QUALIFICATION_COMMON = ("authorization_runner_signature", "ownership_fresh_and_owned", "controller_mapping",
                        "no_writes_outside_owned_set", "effective_limits_match_requested", "swap_bounded",
                        "ancestor_limits_not_lower")
QUALIFICATION_KEYS_MAIN = frozenset(QUALIFICATION_COMMON + ("calibration_enforced",))
QUALIFICATION_KEYS_FAULT = frozenset(QUALIFICATION_COMMON + ("calibration_skipped_for_fixed_fault_after_envelope_verified",))


def qualification_keys(fault) -> frozenset:
    return QUALIFICATION_KEYS_MAIN if fault is None else QUALIFICATION_KEYS_FAULT
MODES = ("self-test", "postgres-smoke", "kernel-foundation")
KERNEL_MODE = "kernel-foundation"  # harness 0.5.4 only (01B-2B-R1); never valid as self-test/postgres-smoke
STATUS_VALUES = ("PASS", "FAIL", "BLOCKED", "FAILED_CLOSED_AS_EXPECTED")

PARENT_CHECKS = (
    "parent_ns_unchanged", "parent_mountinfo_unchanged", "platform_outputs_unchanged", "no_host_process_left",
    "cleanup_ok", "provenance_ok", "cgroup_limits_effective", "cgroup_empty_and_removed",
    "fixture_positive_control_before", "fixture_positive_control_after", "bootstrap_output_within_bounds",
    "child_result_parsed", "resource_envelope_qualified_before_launch", "bootstrap_termination_clean",
    "required_evidence_complete",
)
MAIN_PARENT_CHECKS = PARENT_CHECKS + (
    "child_exit_zero", "child_ns_differs_from_parent", "seccomp_loaded_matches_reviewed_policy",
    "resource_calibration_enforced", "workload_cgroup_membership_verified",
)
FAULT_CHECKS = PARENT_CHECKS + ("child_failed_with_expected_code", "probe_never_started")

CHILD_COMMON = (
    "ns_mnt_private", "ns_net_private", "ns_pid_private", "ns_ipc_private", "propagation_private",
    "no_unexpected_fuse", "platform_unmounts_ok", "protected_roots_masked_ro_empty", "no_writable_platform_mount",
    "private_root_built", "private_root_only_expected_mounts", "old_root_detached", "protected_paths_not_writable",
    "no_fuse_visible", "ipc_sensitive_paths_absent", "fixture_paths_unresolvable", "host_run_root_unresolvable",
    "etc_minimal", "view_has_no_socket_inodes", "seal_ok", "writable_inventory_only_allowlisted",
    "storage_budgets_effective", "network_ok", "proc_is_child_pid_ns", "env_ok", "fd_fixture_closed_before_exec",
    "sandbox_probe_ok", "resource_probe_ok", "no_leftover_processes_in_pid_ns", "no_tcp_listener_at_end",
    # sandbox probe (unprivileged view)
    "probe_only_stdio_fds", "probe_cwd_is_scratch", "probe_uid_nonroot", "probe_caps_zero", "probe_no_new_privs",
    "probe_seccomp_filter", "probe_umask_077", "probe_core_dumps_disabled", "probe_resource_limits_set",
    "probe_ns_differs_from_parent", "probe_pid_view_isolated", "probe_writable_inventory_only_scratch",
    "probe_no_fuse_visible", "probe_protected_paths_not_writable", "probe_protected_paths_absent",
    "probe_ipc_sensitive_paths_absent", "probe_af_unix_denied", "probe_writes_only_in_scratch",
    "probe_cannot_write_evidence", "probe_host_run_root_unresolvable", "probe_scratch_roundtrip",
    "probe_umount_mask_denied", "probe_env_allowlisted", "probe_network_loopback_only",
    # resource probe
    "res_cgroup_membership_all_controllers", "res_scratch_budget_effective", "res_quota_bytes_enforced",
    "res_quota_inodes_enforced", "res_quota_fixture_cleaned", "res_per_process_ceilings_set",
)
CHILD_SELFTEST = CHILD_COMMON + (
    "ipc_probe_ok", "ipc_fixture_dir_unresolvable", "ipc_fixture_pathname_socket_unreachable",
    "ipc_fixture_abstract_socket_unreachable", "ipc_fixture_shm_marker_unreachable", "ipc_private_positive_control",
    "ipc_no_writable_dev_shm", "ipc_ns_differs_from_parent", "ipc_probe_unprivileged_with_filter",
    "seccomp_denials_match_policy", "seccomp_control_run_harmless", "seccomp_namespace_calls_attributable",
    "seccomp_and_privs_inherited_by_descendants", "ipc_ns_inherited_by_descendants", "unit_tests_pass_in_sandbox",
    "deadline_kills_whole_probe_tree", "output_bounded_and_truncation_marked",
)
CHILD_PG = CHILD_COMMON + (
    "pg_provisioned_with_bootstrap_identity", "pg_client_identity_roles_and_close", "pg_processes_in_run_cgroup",
    "pg_teardown_exact_identity", "pg_no_process_or_listener_after_teardown",
)

CHILD_KF = CHILD_COMMON + (
    "kf_provisioned_with_bootstrap_identity", "kf_descriptor_trusted", "kf_roles_effective",
    "kf_snapshot_manifest_verified", "kf_tests_collected_match_manifest", "kf_no_skipped_or_deselected_tests",
    "kf_tests_all_passed", "kf_legacy_init_not_imported", "kf_public_sentinel_unchanged",
    "kf_non_kernel_objects_unchanged", "pg_processes_in_run_cgroup", "pg_teardown_exact_identity",
    "pg_no_process_or_listener_after_teardown",
    "kf_startup_trusted", "kf_dependencies_verified", "kf_import_locations_trusted",
    "kf_trust_mount_owned_root", "kf_trust_mount_sealed_ro", "kf_trust_negative_controls",
    "kf_trust_mount_absent_after_teardown",
    # 01B-2B-R2 (kernel-foundation exists only from 0.5.5)
    "kf_trusted_reference_verified", "kf_import_gate_effective_before_open", "kf_test_phases_complete",
    "kf_q08_live_identity", "kf_q09_native_extensions", "kf_q10_system_libpq", "kf_q11_resources_metadata",
    "kf_q13_migration_rollback",
)

PROBES = {
    "self-test": ("sandbox_probe", "resource_probe", "ipc_probe", "forbidden_syscall_enforced", "forbidden_syscall_control",
                  "child_inheritance", "unit_tests", "containment_deadline", "containment_flood"),
    "postgres-smoke": ("sandbox_probe", "resource_probe", "pg_provision", "pg_client", "pg_teardown"),
    "kernel-foundation": ("sandbox_probe", "resource_probe", "kf_provision", "kf_trust_pg", "kf_inventory_before",
                          "kf_trust_kernel", "kernel_foundation", "kf_inventory_after", "pg_teardown"),
}
KF_FILES = ("files/kernel_snapshot_manifest.json", "files/kernel_dependency_manifest.json",
            "files/kernel_test_manifest.json")
BASE_FILES = (
    "files/unshare_command.json", "files/parent_mountinfo_before.txt", "files/parent_mountinfo_after.txt",
    "files/platform_outputs_listing_before.json", "files/platform_outputs_listing_after.json",
    "files/environment_names.json", "files/bootstrap_stderr.log", "files/bootstrap_result.json",
    "files/seccomp_policy_spec_probe.json", "files/seccomp_policy_spec_ipc.json", "files/seccomp_policy_probe.pfc",
    "files/seccomp_policy_ipc.pfc", "files/provenance.json", "files/resources.json", "files/ipc_fixture.json",
)
CHILD_MOUNT_FILES = ("files/child_mountinfo_inherited.txt", "files/child_mountinfo_after_masking.txt",
                     "files/child_mountinfo_final.txt")
SIDECARS = ("receipt.json", "receipt.json.sha256", "summary.txt", "SHA256SUMS")
# top-level sections that must carry real content for the given kind of run
PROOF_SECTIONS_MAIN = ("resources", "ipc", "provenance", "fd_hygiene")
PROOF_SECTIONS_PG = ("postgres_smoke",)
PROOF_SECTIONS_KF = ("kernel_foundation",)


# R3 (0.5.6, DEF-R2-01): required only for producers that record the trusted platform-data identity
CHILD_KF_R3 = ("kf_platform_data_trusted",)


def required_checks(mode: str, fault: str | None, version: str | None = None) -> tuple:
    """``version`` = producing harness version; ``None`` means THIS harness (the launcher's own receipt)."""
    if fault is not None:
        return FAULT_CHECKS
    out = MAIN_PARENT_CHECKS + {"self-test": CHILD_SELFTEST, "postgres-smoke": CHILD_PG, KERNEL_MODE: CHILD_KF}[mode]
    if mode == KERNEL_MODE and (version is None or version in PLATFORM_DATA_PRODUCERS):
        out = out + CHILD_KF_R3
    return out


def probe_files(mode: str) -> tuple:
    return tuple(f"files/probes/{n}.{s}" for n in PROBES[mode] for s in ("stdout.txt", "stderr.txt"))


def inventory(mode: str, fault: str | None) -> tuple[set, set]:
    """(required, optional) evidence files for a run."""
    req = set(BASE_FILES)
    opt: set = set()
    if fault is None:
        req |= set(CHILD_MOUNT_FILES) | set(probe_files(mode))
        if mode == KERNEL_MODE:
            req |= set(KF_FILES)
    else:
        opt |= set(CHILD_MOUNT_FILES)
    return req, opt


def expected_exit(fault: str | None) -> int:
    return 0 if fault is None else FAULT_EXPECTED_EXIT[fault]


def valid_fault(fault) -> bool:
    return fault is None or fault in FAULTS
