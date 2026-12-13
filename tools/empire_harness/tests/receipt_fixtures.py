"""Builders for synthetic, self-consistent v4 evidence directories (tests only; no real data).

The receipt and its raw evidence files are generated TOGETHER so that every value the semantic
verifiers recompute (identity, limits, calibration, mount hashes, command hashes, network, IPC, DB
proof) agrees with the raw files. Tests then mutate one side and re-hash everything to prove that a
hash-consistent but semantically false receipt is rejected.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os

from empire_harness import evidence, receipt_policy as rp
from empire_harness.common import CPU_PERIOD_US, CPU_QUOTA_US, FAULT_EXPECTED_EXIT, HARNESS_VERSION, MEMORY_MAX, PIDS_MAX

PARENT = {"mnt": "mnt:[4026531832]", "net": "net:[4026531833]", "pid": "pid:[4026531836]", "ipc": "ipc:[4026531839]"}
CHILD = {"mnt": "mnt:[4026532263]", "net": "net:[4026532266]", "pid": "pid:[4026532265]", "ipc": "ipc:[4026532264]"}
UID = GID = 65534
PG_UID = 102
BPF = "c" * 64
STATUS = {"CapAmb": "0" * 16, "CapBnd": "0" * 16, "CapEff": "0" * 16, "CapInh": "0" * 16, "CapPrm": "0" * 16,
          "Gid": "65534\t65534\t65534\t65534", "Groups": "", "NoNewPrivs": "1", "Seccomp": "2", "Seccomp_filters": "1",
          "Uid": "65534\t65534\t65534\t65534"}
ATT = {"cwd": "/harness/scratch", "fd_close_method": "close_range", "fds_at_exec": [0, 1, 2],
       "inherited_fds_closed": [3, 4, 5, 6, 900], "privdrop": "ok", "profile": "probe", "seccomp_bpf_sha256": BPF, "status": STATUS}
PASSED_FDS = [3, 4, 5, 6, 900]
# the five cgroup v1 hierarchies exactly as the runner's kernel reports them (one per controller)
PARENT_MI = ("22 1 254:0 / / rw,relatime shared:1 - ext4 /dev/vda rw\n"
             + "".join(f"{31 + i} 22 0:{31 + i} / /sys/fs/cgroup/{c} rw,relatime - cgroup cgroup rw,{c}\n"
                       for i, c in enumerate(("memory", "pids", "cpu", "cpuacct", "freezer"))))
NET = {"interfaces": ["lo"], "ipv4_routes": [], "ipv6_status": "DISABLED", "tcp_listeners": [],
       "child_net_ns": CHILD["net"], "parent_net_ns": PARENT["net"], "ipv6_reason": "kernel boot parameter ipv6.disable=1"}
EXP = {"data_directory": "/harness/pg/data", "database": "harness_smoke_abc", "nonce": "n" * 32, "port": 55021,
       "socket_directory": "/harness/pg/sock", "system_identifier": "7716062335546122287"}
CONTROLLERS = ("memory", "pids", "cpu", "cpuacct", "freezer")
CMDLINE_V6_OFF = "console=ttyS0 quiet ipv6.disable=1 rdinit=/process_api -- --firecracker-init"
CMDLINE_V6_ON = "console=ttyS0 quiet rdinit=/process_api -- --firecracker-init"
V6_PROC_FILES = ("/proc/net/ipv6_route", "/proc/net/if_inet6", "/proc/net/tcp6", "/proc/sys/net/ipv6")
V6_LO_RAW = ("00000000000000000000000000000001 80 00000000000000000000000000000000 00 00000000000000000000000000000000 "
             "00000100 00000001 00000000 00000001       lo\n"
             "ff000000000000000000000000000000 08 00000000000000000000000000000000 00 00000000000000000000000000000000 "
             "00000100 00000001 00000000 00000001       lo\n")


def v6_route_list(raw: str) -> list:
    out = []
    for l in raw.splitlines():
        f = l.split()
        if f:
            out.append({"destination": f[0], "prefix_len": int(f[1], 16), "next_hop": f[4], "iface": f[9]})
    return out


def net_state(kind: str = "disabled") -> dict:
    """Synthetic network evidence for an IPv6 state (identical copies go to receipt and raw)."""
    if kind == "disabled":
        v6 = {"cmdline_disable": True, "proc": {p: False for p in V6_PROC_FILES}, "socket": "EAFNOSUPPORT",
              "routes_raw": None, "routes": None}
        return {**NET, "cmdline": CMDLINE_V6_OFF, "ipv6": v6, "ipv6_status": "DISABLED",
                "ipv6_reason": "kernel boot parameter ipv6.disable=1", "ipv6_doc_probe": "NOT ATTEMPTED"}
    v6 = {"cmdline_disable": False, "proc": {p: True for p in V6_PROC_FILES}, "socket": "created",
          "routes_raw": V6_LO_RAW, "routes": v6_route_list(V6_LO_RAW)}
    return {**NET, "cmdline": CMDLINE_V6_ON, "ipv6": v6, "ipv6_status": "LOOPBACK_ONLY",
            "ipv6_reason": "AF_INET6 available; only loopback routes (or none); documentation address unreachable",
            "ipv6_doc_probe": "ENETUNREACH"}


INHERITED_MI = (
    "55 54 254:0 / / rw,relatime - ext4 /dev/vda rw,discard\n"
    "62 55 0:21 / /proc rw,relatime - proc proc rw\n"
    "63 55 0:22 / /sys rw,relatime - sysfs sysfs rw\n"
    "75 55 0:6 / /dev rw,relatime - devtmpfs devtmpfs rw,size=4098608k,mode=755\n"
    "76 75 0:23 / /dev/shm rw,relatime - tmpfs tmpfs rw\n"
    "80 55 0:40 / /run/sandbox-telemetry rw,nosuid,nodev,noexec,relatime - tmpfs tmpfs rw,size=1024k\n"
    "81 55 0:41 / /mnt/attach/outputs rw,nosuid,nodev,relatime - fuse.rclone remote:/outputs rw,user_id=0\n"
    "82 55 0:42 / /mnt/project rw,relatime - tmpfs tmpfs rw,size=131072k\n"
    "83 55 0:41 / /mnt/user-data/outputs rw,nosuid,nodev,relatime - fuse.rclone remote:/outputs rw,user_id=0\n"
    "85 62 0:44 / /proc rw,nosuid,nodev,noexec,relatime - proc proc rw\n")
_MASK = "ro,nosuid,nodev,noexec,relatime - tmpfs empire-harness-mask ro,size=4k,mode=555"
MASKED_MI = "".join(l + "\n" for l in INHERITED_MI.splitlines() if " /mnt/" not in l) + (
    f"81 55 0:45 / /mnt/attach {_MASK}\n82 55 0:46 / /mnt/user-data {_MASK}\n83 55 0:47 / /mnt/project {_MASK}\n")
_DEVBIND = "ro,nosuid,noexec,relatime - devtmpfs devtmpfs rw,size=4098608k,mode=755"


def final_mi(mode: str) -> str:
    t = ("86 54 0:48 / / ro,nosuid,nodev,relatime - tmpfs empire-harness-root rw,size=4096k,nr_inodes=1024,mode=755\n"
         "87 86 254:0 /usr /usr ro,nosuid,nodev,relatime - ext4 /dev/vda rw,discard\n"
         "88 86 0:49 / /dev ro,nosuid,noexec,relatime - tmpfs empire-harness-dev rw,size=64k,nr_inodes=64,mode=755\n"
         f"89 88 0:6 /null /dev/null {_DEVBIND}\n90 88 0:6 /zero /dev/zero {_DEVBIND}\n91 88 0:6 /full /dev/full {_DEVBIND}\n"
         f"92 88 0:6 /random /dev/random {_DEVBIND}\n93 88 0:6 /urandom /dev/urandom {_DEVBIND}\n"
         "94 86 0:50 / /proc ro,nosuid,nodev,noexec,relatime - proc proc rw\n"
         "95 86 254:0 /tmp/orchestra-empire-harness/r-test/snapshot /harness/snapshot ro,nosuid,nodev,relatime - ext4 /dev/vda rw\n"
         "96 86 0:51 / /harness/scratch rw,nosuid,nodev,relatime - tmpfs empire-harness-scratch rw,size=131072k,nr_inodes=8192,mode=700\n"
         "97 86 0:52 / /harness/quota rw,nosuid,nodev,noexec,relatime - tmpfs empire-harness-quota rw,size=1024k,nr_inodes=16,mode=700\n")
    if mode == "postgres-smoke":
        t += "98 86 0:53 / /harness/pg rw,nosuid,nodev,relatime - tmpfs empire-harness-pg rw,size=524288k,nr_inodes=16384,mode=711\n"
    return t


def final_mountpoints(mode: str) -> list:
    return sorted(l.split(" ")[4] for l in final_mi(mode).splitlines())


PROTECTED_VIEW = {p: {"exists": False, "path": p} for p in ("/mnt/attach", "/mnt/attach/outputs", "/mnt/project", "/mnt/user-data",
                                                             "/mnt/user-data/outputs", "/mnt/user-data/uploads")}
MASK_RESULTS = {"/mnt/attach": 0, "/mnt/user-data": 0, "/mnt/project": 0}


RUN_ID = "r-test"
CGROUP_TAG = f"empire-harness-{RUN_ID}"  # launcher naming: CgroupSet(f"empire-harness-{run_id}")
# the launcher's own cgroup per hierarchy (as recorded by feasibility and qualification)
LAUNCHER_CGROUPS = {"memory": "/launcher/session", "pids": "/launcher", "cpu": "/", "cpuacct": "/", "freezer": "/"}
CGROUP_GROUPS = {c: ("" if g == "/" else g) + "/" + CGROUP_TAG for c, g in LAUNCHER_CGROUPS.items()}
CGROUP_DIRS = {c: f"/sys/fs/cgroup/{c}{CGROUP_GROUPS[c]}" for c in CONTROLLERS}
CONTROLLER_MAPPING = {c: {"base": f"/sys/fs/cgroup/{c}" + (g if g != "/" else "/"), "launcher_cgroup": g,
                          "mount": f"/sys/fs/cgroup/{c}", "ok": True} for c, g in LAUNCHER_CGROUPS.items()}
FEASIBILITY = {"ok": True, "missing": [], "controllers": {c: {"base": m["base"], "current": m["launcher_cgroup"], "mount": m["mount"],
                                                              "ok": True} for c, m in CONTROLLER_MAPPING.items()}}
QUAL_WRITES = [f"{CGROUP_DIRS['memory']}/memory.limit_in_bytes", f"{CGROUP_DIRS['memory']}/memory.memsw.limit_in_bytes",
               f"{CGROUP_DIRS['pids']}/pids.max", f"{CGROUP_DIRS['cpu']}/cpu.cfs_quota_us"]


def _sha(s) -> str:
    return hashlib.sha256(s.encode() if isinstance(s, str) else s).hexdigest()


def _run_rec(timed_out=False):
    return {"clean": True, "timed_out": timed_out, "reaped": True, "drain_expired": False}


def build(mode: str = "self-test", fault: str | None = None, network: str = "disabled") -> tuple[dict, dict]:
    """Return (receipt, files) for a self-consistent run."""
    main = fault is None
    req_set, _opt = rp.inventory(mode, fault)
    files: dict = {rel: f"synthetic content of {rel}\n" for rel in sorted(req_set)}
    files["files/parent_mountinfo_before.txt"] = PARENT_MI
    files["files/parent_mountinfo_after.txt"] = PARENT_MI
    code = rp.expected_exit(fault)
    requested = {"memory_bytes": MEMORY_MAX, "pids": PIDS_MAX, "cpu_quota_us": CPU_QUOTA_US, "cpu_period_us": CPU_PERIOD_US,
                 "probe_timeout_s": 180, "run_timeout_s": 600}
    effective = {"memory.limit_in_bytes": MEMORY_MAX, "memory.memsw.limit_in_bytes": MEMORY_MAX, "pids.max": str(PIDS_MAX),
                 "cpu.cfs_quota_us": CPU_QUOTA_US, "cpu.cfs_period_us": CPU_PERIOD_US, "freezer.state": "THAWED",
                 "matches_requested": True}
    qchecks = {"authorization_runner_signature": True, "ownership_fresh_and_owned": True, "controller_mapping": True,
               "no_writes_outside_owned_set": True, "effective_limits_match_requested": True, "swap_bounded": True,
               "ancestor_limits_not_lower": True}
    if main:
        qchecks["calibration_enforced"] = True
        calibration = {
            "pids": {"limit": 4, "stdout": "fork_refused_after 3 errno 11\nstarted 3", "pids.events": "max 2", "run": _run_rec(), "enforced": True},
            "memory": {"limit_bytes": 64 << 20, "attempted_bytes": 160 << 20, "exit_code": -9, "max_usage_in_bytes": 64 << 20,
                       "oom_control": "oom_kill_disable 0; under_oom 0; oom_kill 1", "run": _run_rec(), "enforced": True},
            "cpu": {"quota_fraction": 0.2, "wall_s": 1.05, "cpu_s": 0.22, "cpu.stat": "nr_periods 11; nr_throttled 11; throttled_time 9",
                    "run": _run_rec(), "enforced": True},
            "errors": [], "leftover_subgroups": [], "subgroup_cleanup": [], "timeout_s": 30.0, "ok": True}
    else:
        qchecks["calibration_skipped_for_fixed_fault_after_envelope_verified"] = True
        calibration = {"ok": None, "skipped": "fixed pre-probe fault-injection run; envelope verified first"}
    qualification = {"ok": True, "decided_before_launch": True, "checks": qchecks, "reasons": [],
                     "requested": {k: requested[k] for k in ("memory_bytes", "pids", "cpu_quota_us", "cpu_period_us")},
                     "controller_mapping": copy.deepcopy(CONTROLLER_MAPPING), "writes": list(QUAL_WRITES)}
    files["files/unshare_command.json"] = json.dumps({"argv": ["unshare"], "stdin_config": {"cgroup_tag": CGROUP_TAG}})
    destroy = {"attempted": True, "ok": True, "removed": {c: True for c in CONTROLLERS}, "errors": [], "subgroups_removed": [],
               "remaining_dirs": [], "remaining_dirs_known": True, "vanished_dirs": [], "nonempty_before": [],
               "complete_creation": True, "operator_intervention_required": False, "sweep_attempts_before": 0,
               "rmdir_attempts": 5, "last_rmdir_attempt_t": 0.001, "removal_stopped_by_deadline": False,
               "budget": {"remaining_at_end": 9.998, "expired": False}}
    resources = {"effective_limits": effective, "calibration": calibration, "requested": requested, "destroy": destroy,
                 "qualification": qualification, "usage_at_end": {"memory.max_usage_in_bytes": "67371008"},
                 "storage_budgets": {}, "membership_from_probe": dict(CGROUP_GROUPS) if main else None,
                 "members_left_before_sweep": [],
                 "sweep": {"executed": False, "reason": "not_needed_verified_empty", "ok": None},
                 "cgroup_dirs": dict(CGROUP_DIRS),
                 "termination": {"sweep_attempts": 0, "sweeps_during_run": 0,
                                 "budget": {"seconds": 10.0, "reason": "teardown after normal exit", "elapsed": 0.003,
                                            "expired": False, "sweep_attempted": False, "sweep_ok": None, "sleeps": 0,
                                            "timeline": [
                                                {"t": 0.0, "event": "budget_created", "remaining": 10.0,
                                                 "reason": "teardown after normal exit", "seconds": 10.0},
                                                {"t": 0.001, "event": "destroy_start", "remaining": 9.999},
                                                {"t": 0.002, "event": "destroy_end", "remaining": 9.998, "ok": True,
                                                 "preserved": False, "expired": False}]}}}
    if main:  # the workload's own /proc/self/cgroup, as the resource probe reports it
        files["files/probes/resource_probe.stdout.txt"] = json.dumps({"probe": "resource_probe", "ok": True,
                                                                      "cgroup": dict(CGROUP_GROUPS)}) + "\n"
    files["files/resources.json"] = json.dumps({**resources, "feasibility": copy.deepcopy(FEASIBILITY), "cgroup_tag": CGROUP_TAG,
                                                "sweeps_during_run": []})
    boot = {"exit_code": code, "stdout_total": 100, "stderr_total": 10, "stdout_truncated": False, "stderr_truncated": False,
            "timed_out": False, "killed_reason": None, "seconds": 1.0, "drain_expired": False, "reaped": True,
            "stdin_complete": True, "on_kill_error": None, "clean": True, "termination_budget": None}
    commands = [{"argv": ["unshare"], **boot, "stdout_sha256": "a" * 64, "stderr_sha256": "b" * 64}]
    br: dict = {"exit_code": code}
    receipt = {
        "schema_version": rp.SCHEMA_VERSION, "run_id": RUN_ID, "mode": mode, "fault_injection": fault,
        "started_utc": "t0", "finished_utc": "t1", "repository": {"head": "x"}, "harness": {"version": HARNESS_VERSION},
        "versions": {"python": "3"}, "namespaces": {"parent_before": dict(PARENT), "parent_after": dict(PARENT),
                                                     "child": {} if fault else dict(CHILD)},
        "parent_mount_table": {"sha256_before": _sha(PARENT_MI), "sha256_after": _sha(PARENT_MI), "unchanged": True},
        "child_mount_table": {}, "mount_propagation": {}, "protected_paths": {}, "visible_fuse_mounts": [],
        "writable_mount_inventory": [], "identity": {}, "seccomp": {}, "network": {}, "environment": {},
        "commands": commands, "postgres_smoke": {"status": "NOT_RUN_IN_THIS_MODE"},
        "cleanup": {"ok": True, "paths": {"snapshot": {"removed": True}, "newroot": {"removed": True}, "fixture": {"removed": True}},
                    "host_processes_left": [], "cgroups_removed": True},
        "checks": {k: True for k in rp.required_checks(mode, fault)}, "evidence_files": {},
        "overall_status": "FAILED_CLOSED_AS_EXPECTED" if fault else "PASS",
        "limitations": ["synthetic"], "child_exit": {"code": code}, "resources": resources,
        "ipc": {}, "provenance": {"run_base_ok": True}, "fd_hygiene": {}, "output_bounds": {"bootstrap": boot},
    }
    if main:
        mtexts = {"child_mountinfo_inherited": INHERITED_MI, "child_mountinfo_after_masking": MASKED_MI,
                  "child_mountinfo_final": final_mi(mode)}
        for n, t in mtexts.items():
            files[f"files/{n}.txt"] = t
            br[n] = t
        br["mask_results"] = dict(MASK_RESULTS)
        br["private_root"] = {"mountpoints": final_mountpoints(mode), "unexpected_mounts": [], "missing_mounts": []}
        br["protected_paths_root_view"] = copy.deepcopy(PROTECTED_VIEW)
        receipt["child_mount_table"] = {"sha256_inherited": _sha(mtexts["child_mountinfo_inherited"]),
                                        "sha256_after_masking": _sha(mtexts["child_mountinfo_after_masking"]),
                                        "sha256_final": _sha(mtexts["child_mountinfo_final"]),
                                        "mask_results": dict(MASK_RESULTS), "private_root_mountpoints": final_mountpoints(mode)}
        files["files/probes/sandbox_probe.stdout.txt"] = json.dumps({"uid": UID, "gid": GID, "groups": [], "status": STATUS, "ok": True}) + "\n"
        files["files/probes/sandbox_probe.stderr.txt"] = "PRIVDROP_ATTESTATION " + json.dumps(ATT) + "\n"
        br["probes"] = {}
        ut_report = None
        if mode == "self-test":   # 01B-2B-R1 (F04): the fixed-inventory runner's final stdout JSON line
            from empire_harness.tests import fixed_runner, inventory_contract
            sel = sorted(i for i, cx in inventory_contract.INVENTORY.items() if cx in ("sandbox", "both"))
            ut_report = {"runner": fixed_runner.RUNNER, "context": "sandbox",
                         "inventory_sha256": fixed_runner.inventory_sha256(inventory_contract.INVENTORY), "ok": True,
                         "discovered": len(inventory_contract.INVENTORY), "import_failures": [], "duplicates": [],
                         "missing_from_discovery": [], "not_in_inventory": [], "invalid_context": [],
                         "selected": len(sel), "executed": len(sel), "tests_run": len(sel), "executed_equals_selected": True,
                         "counts": {"pass": len(sel), "fail": 0, "error": 0, "skip": 0, "expected_failure": 0,
                                    "unexpected_success": 0},
                         "outcomes": {i: "pass" for i in sel},
                         "selected_ids_sha256": hashlib.sha256("\n".join(sel).encode()).hexdigest()}
            files["files/probes/unit_tests.stdout.txt"] = "test output\n" + json.dumps(ut_report, sort_keys=True) + "\n"
        for name in rp.PROBES[mode]:
            ipc_role = name in ("ipc_probe", "pg_provision", "pg_client", "pg_teardown")
            term = rp.expected_terminal(mode, name)   # 01B-2B-R1: the (mode, probe) terminal-state contract
            raw = {"argv": ["privilege_drop"], "uid": PG_UID if name in ("pg_provision", "pg_teardown") else UID,
                   "gid": GID, "profile": "ipc" if ipc_role else "probe", "seccomp": True, "seconds": 0.1,
                   "stdout_total": 10, "stderr_total": 1, **copy.deepcopy(term),
                   "stdout": files[f"files/probes/{name}.stdout.txt"], "stderr": files[f"files/probes/{name}.stderr.txt"],
                   "result": None, "orphans_reaped": [], "termination_budget": None, "attestation": None}
            if name == "unit_tests" and ut_report is not None:
                raw["result"] = copy.deepcopy(ut_report)
            br["probes"][name] = raw
            rec = {"probe": name, **{k: copy.deepcopy(raw[k]) for k in rp.RAW_BOUND_FIELDS + rp.TERMINAL_FIELDS_ADDED},
                   "stdout_sha256": _sha(files[f"files/probes/{name}.stdout.txt"]),
                   "stderr_sha256": _sha(files[f"files/probes/{name}.stderr.txt"])}
            commands.append(rec)
        if mode == "self-test":
            dl, fl = br["probes"]["containment_deadline"], br["probes"]["containment_flood"]
            br["containment"] = {"deadline": {k: dl[k] for k in ("timed_out", "killed_reason", "seconds", "clean", "drain_expired")}
                                 | {"processes_left": []},
                                 "flood": {k: fl[k] for k in ("stdout_total", "stdout_truncated", "killed_reason", "exit_code", "clean")}
                                 | {"retained_bytes": 10}}
        receipt["identity"] = {"uid": UID, "gid": GID, "groups": [], "status": dict(STATUS), "privdrop_attestation": copy.deepcopy(ATT)}
        receipt["seccomp"] = {"status_field": "2", "bpf_sha256_loaded_by_sandbox_probe": BPF, "profiles": {"probe": {"bpf_sha256": BPF}}}
        receipt["fd_hygiene"] = {"fixture": {"passed_fds": PASSED_FDS}, "fds_at_probe_start": {},
                                 "sandbox_probe_attestation": {k: ATT[k] for k in ("inherited_fds_closed", "fd_close_method", "fds_at_exec", "cwd")}}
        receipt["network"] = net_state(network)
        br["network"] = net_state(network)
        if mode == "self-test":
            ipc = {"parent_positive_before": {"ok": True, "pathname_socket": "CONNECTED"},
                   "parent_positive_after": {"ok": True, "pathname_socket": "CONNECTED"},
                   "child_negative_controls": {"fixture_dir_stat": "ENOENT", "pathname_socket_connect": "ENOENT",
                                               "abstract_socket_connect": "ECONNREFUSED", "shm_marker_open": "ENOENT"},
                   "child_positive_controls": {"own_pathname_socket": "CONNECTED"},
                   "view_socket_scan": {"complete": True, "entries": 100, "sockets": []},
                   "af_unix_in_probe_profile": {"socket(AF_UNIX)": "EPERM", "socketpair(AF_UNIX)": "EPERM"},
                   "ipc_namespace": {"parent": PARENT["ipc"], "child": CHILD["ipc"]}}
            receipt["ipc"] = ipc
            files["files/ipc_fixture.json"] = json.dumps({k: ipc[k] for k in ("parent_positive_before", "parent_positive_after",
                                                                               "child_negative_controls", "child_positive_controls",
                                                                               "view_socket_scan", "ipc_namespace")})
        else:
            receipt["ipc"] = {"note": "not applicable"}
            pg = {"expected_identity": dict(EXP),
                  "provision": {"sessions": [{"session": 1, "bootstrap_identity": {"backend_pid": 1}, "close_rc": 0},
                                             {"session": 2, "bootstrap_identity": {"backend_pid": 2}, "close_rc": 0,
                                              "full_identity_after_provenance": dict(EXP)}]},
                  "client": {"ok": True, "close_rc": {"migrator": 0, "runtime": 0}, "runtime_identity": {**EXP, "backend_pid": 71}},
                  "teardown": {"ok": True}, "postgres_processes_after_teardown": [], "socket_listed_after_teardown": False,
                  "pg_cgroup_membership": {"ok": True, "processes": [{"pid": 56, "comm": "postgres", "inside": True}], "outside": []}}
            receipt["postgres_smoke"] = {"status": "PASS", "durability_claim": "none", **copy.deepcopy(pg)}
            br["postgres"] = pg
    files["files/bootstrap_result.json"] = json.dumps(br)
    return receipt, files


def base_receipt(mode: str = "self-test", fault: str | None = None) -> dict:
    return build(mode, fault)[0]


def write_run(directory: str, mode: str = "self-test", fault: str | None = None, mutate=None, files_mutate=None,
              network: str = "disabled") -> str:
    """Write a full evidence directory. ``mutate(receipt)`` edits the receipt before hashing (so the
    result is hash-consistent) and ``files_mutate(dict)`` edits the raw files before hashing."""
    os.makedirs(directory, mode=0o700, exist_ok=False)
    receipt, files = build(mode, fault, network)
    if files_mutate:
        files_mutate(files)
    w = evidence.EvidenceWriter(directory)
    for rel, content in files.items():
        w.add(rel, content)
    if mutate:
        receipt = copy.deepcopy(receipt)
        mutate(receipt)
    return str(w.finalize(receipt, "synthetic summary\n", validate=False))


def rewrite_receipt(rpath: str, mutate) -> None:
    """Edit a written receipt and re-hash every sidecar consistently (a forged-but-consistent receipt)."""
    base = os.path.dirname(rpath)
    with open(rpath) as fh:
        r = json.load(fh)
    mutate(r)
    data = json.dumps(r, indent=1, sort_keys=True).encode()
    os.chmod(rpath, 0o600)
    with open(rpath, "wb") as fh:
        fh.write(data)
    with open(os.path.join(base, "receipt.json.sha256"), "w") as fh:
        fh.write(f"{hashlib.sha256(data).hexdigest()}  receipt.json\n")
    rehash_sums(base)


def rewrite_file(rpath: str, rel: str, content: bytes) -> None:
    """Replace a raw evidence file and re-hash the manifest entry, the receipt, its sidecar and
    SHA256SUMS (raw evidence forged, every hash consistent)."""
    base = os.path.dirname(rpath)
    p = os.path.join(base, rel)
    os.chmod(p, 0o600)
    with open(p, "wb") as fh:
        fh.write(content)
    rewrite_receipt(rpath, lambda r: r["evidence_files"].__setitem__(rel, hashlib.sha256(content).hexdigest()))


def rehash_sums(base: str) -> None:
    lines = []
    for root, _d, names in os.walk(base):
        for n in names:
            p = os.path.join(root, n)
            rel = os.path.relpath(p, base)
            if rel == "SHA256SUMS" or os.path.islink(p):
                continue
            with open(p, "rb") as fh:
                lines.append(f"{hashlib.sha256(fh.read()).hexdigest()}  {rel}")
    with open(os.path.join(base, "SHA256SUMS"), "w") as fh:
        fh.write("\n".join(sorted(lines, key=lambda l: l.split('  ', 1)[1])) + "\n")
