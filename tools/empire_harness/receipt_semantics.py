"""Semantic receipt verification (Stage 01B-1-R2, G3).

Boolean check labels are never trusted on their own. Decisive assertions are RECOMPUTED from the
recorded values and compared with the raw evidence files of the run:

* identity: uid/gid/groups/capabilities/no_new_privs/seccomp from the receipt vs the raw sandbox probe
  output and its privilege-drop attestation;
* resources: requested values vs policy; effective limits vs requested; qualification; calibration
  raw observations; teardown — receipt vs ``files/resources.json``;
* namespaces with the correct kind prefix per key; parent/child mount table hashes vs the raw tables;
* network route/interface state, IPC controls, cleanup, command records vs probe files, and the
  PostgreSQL DB proof vs ``files/bootstrap_result.json``.

Two kinds of rule:
* consistency rules hold for EVERY receipt (a FAIL receipt must still tell the truth); a violation
  means the evidence is invalid;
* decisive rules must additionally hold for an acceptance-eligible status (PASS or
  FAILED_CLOSED_AS_EXPECTED); a valid FAIL receipt may legitimately violate them.

Limit: this detects contradictions between values and raw evidence. It cannot detect a total,
consistent fabrication of every unsigned file; hashes give integrity, not authenticity.
"""
from __future__ import annotations

import hashlib
import json
import re

import math

from empire_harness import bounded_io, mount_semantics, network_isolation, receipt_policy as rp
from empire_harness.common import CPU_PERIOD_US, CPU_QUOTA_US, FAULT_EXPECTED_EXIT, MEMORY_MAX, PIDS_MAX

NS_KINDS = ("mnt", "net", "pid", "ipc")
POLICY_REQUEST = {"memory_bytes": MEMORY_MAX, "pids": PIDS_MAX, "cpu_quota_us": CPU_QUOTA_US, "cpu_period_us": CPU_PERIOD_US}
EXPECTED_TRUNCATION = {("containment_flood", "stdout")}
CAP_FIELDS = ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")
IPC_NEGATIVE = {"fixture_dir_stat": "ENOENT", "pathname_socket_connect": "ENOENT", "abstract_socket_connect": "ECONNREFUSED",
                "shm_marker_open": "ENOENT"}
PG_IDENTITY_KEYS = ("data_directory", "database", "nonce", "port", "socket_directory", "system_identifier")
CALIB_MEMORY_LIMIT = 64 << 20


def _sha(b: bytes | None) -> str | None:
    return hashlib.sha256(b).hexdigest() if b is not None else None


def _json(b: bytes | None):
    if b is None:
        return None
    try:
        return json.loads(b)
    except ValueError:
        return None


def _last_json_line(b: bytes | None):
    if b is None:
        return None
    for line in reversed(b.decode("utf-8", "replace").strip().splitlines()):
        try:
            return json.loads(line)
        except ValueError:
            return None
    return None


def _attestation(b: bytes | None):
    if b is None:
        return None
    lines = [l for l in b.decode("utf-8", "replace").splitlines() if l.startswith("PRIVDROP_ATTESTATION ")]
    try:
        return json.loads(lines[-1].split(" ", 1)[1]) if lines else None
    except ValueError:
        return None


def _ids(field) -> list | None:
    try:
        vals = [int(x) for x in str(field).split()]
        return vals if len(vals) == 4 else None
    except ValueError:
        return None


def _int(v):
    if isinstance(v, bool) or v is None:
        raise ValueError
    return int(str(v).strip())


class _Collector:
    def __init__(self, decisive: bool):
        self.errors: list[str] = []
        self.decisive = decisive

    def consistent(self, cond, msg):
        if not cond:
            self.errors.append(f"semantic contradiction: {msg}")

    def decide(self, cond, msg):
        if self.decisive and not cond:
            self.errors.append(f"decisive assertion false for acceptance status: {msg}")

    def label(self, checks: dict, name: str, derived: bool, *, exact: bool = False):
        """A check may only be True if the recomputed fact is True (exact: must be equal)."""
        if name not in checks:
            return
        if exact:
            self.consistent(checks[name] == derived, f"check {name}={checks[name]} but recomputed {derived}")
        else:
            self.consistent(not (checks[name] is True and not derived), f"check {name}=True but recomputed False")


def _strict_json_boundaries(r, read, c, mode) -> None:
    """0.5.5 (R2, A3): acceptance-critical JSON is parsed strictly -- duplicate keys at any depth are fabricated
    evidence, never 'last wins'. Covers the raw bootstrap result, the kernel evidence files and the final JSON
    line of every probe's stdout."""
    from empire_harness import kernel_bootstrap as kb
    rels = ["files/bootstrap_result.json"] + (list(rp.KF_FILES) if mode == rp.KERNEL_MODE else [])
    for rel in rels:
        b = read(rel)
        if b is None:
            continue
        try:
            kb.strict_json(b)
        except (ValueError, UnicodeDecodeError):
            c.consistent(False, f"{rel} is not strict JSON (duplicate keys or malformed)")
    for name in rp.PROBES.get(mode, ()):
        b = read(f"files/probes/{name}.stdout.txt")
        if not b:
            continue
        lines = b.decode("utf-8", "replace").strip().splitlines()
        if lines and lines[-1].lstrip().startswith("{"):
            try:
                kb.strict_json(lines[-1])
            except ValueError:
                c.consistent(False, f"probe {name} final JSON line is not strict JSON (duplicate keys or malformed)")


def semantic_errors(r: dict, read) -> list[str]:
    """``read(rel)`` returns the bytes of an evidence file listed in the manifest (or None)."""
    mode, fault, status = r.get("mode"), r.get("fault_injection"), r.get("overall_status")
    main = fault is None
    c = _Collector(status in ("PASS", "FAILED_CLOSED_AS_EXPECTED"))
    checks = r.get("checks") if isinstance(r.get("checks"), dict) else {}
    try:
        if (r.get("harness") or {}).get("version") in rp.STRICT_JSON_PRODUCERS:
            _strict_json_boundaries(r, read, c, mode)
        _namespaces(r, c, checks, main)
        _mount_tables(r, read, c, checks, main)
        res = _resources(r, read, c, checks, main)
        _cleanup(r, c, checks, res)
        probes = _commands(r, read, c, checks, mode, main, fault)
        br = _json(read("files/bootstrap_result.json"))
        if main:
            _identity(r, read, c, checks, probes)
            _network(r, br, c, checks)
            _mount_semantics(r, br, read, c, checks, mode)
            if mode == "self-test":
                _ipc(r, read, c, checks)
            elif mode == rp.KERNEL_MODE:
                _kernel_foundation(r, br, read, c, checks)
            else:
                _postgres(r, br, c, checks)
    except Exception as exc:  # noqa: BLE001 - INV-16: malformed evidence is a controlled failure, never a crash
        c.errors.append(f"semantic contradiction: malformed or missing mandatory field ({type(exc).__name__}: {exc})")
    return c.errors


# --------------------------------------------------------------------------------------- sections

def _ns_ok(d, require_all=True) -> bool:
    if not isinstance(d, dict) or (require_all and set(d) != set(NS_KINDS)) or not set(d) <= set(NS_KINDS):
        return False
    return all(isinstance(v, str) and re.fullmatch(rf"{k}:\[\d+\]", v) for k, v in d.items())


def _namespaces(r, c, checks, main):
    ns = r["namespaces"]
    pb, pa, ch = ns.get("parent_before"), ns.get("parent_after"), ns.get("child") or {}
    c.consistent(_ns_ok(pb) and _ns_ok(pa), "parent namespace ids malformed or labelled with the wrong kind")
    c.consistent(ch == {} or _ns_ok(ch), "child namespace ids malformed or labelled with the wrong kind")
    c.label(checks, "parent_ns_unchanged", pb == pa, exact=True)
    c.decide(pb == pa, "parent namespaces changed")
    if main:
        distinct = _ns_ok(ch) and all(ch[k] != pb.get(k) for k in NS_KINDS)
        c.label(checks, "child_ns_differs_from_parent", distinct)
        c.decide(distinct, "child namespaces not complete and distinct")


def _mount_tables(r, read, c, checks, main):
    before, after = read("files/parent_mountinfo_before.txt"), read("files/parent_mountinfo_after.txt")
    pmt = r["parent_mount_table"]
    c.consistent(before is not None and after is not None, "raw parent mount tables missing")
    c.consistent(pmt.get("sha256_before") == _sha(before), "parent mount table sha256_before does not match raw evidence")
    c.consistent(pmt.get("sha256_after") == _sha(after), "parent mount table sha256_after does not match raw evidence")
    unchanged = before is not None and before == after
    c.consistent(pmt.get("unchanged") is unchanged, "parent_mount_table.unchanged contradicts raw tables")
    c.label(checks, "parent_mountinfo_unchanged", unchanged, exact=True)
    c.decide(unchanged, "parent mount table changed")
    if main:
        cmt = r["child_mount_table"]
        for key, rel in (("sha256_final", "files/child_mountinfo_final.txt"), ("sha256_inherited", "files/child_mountinfo_inherited.txt"),
                         ("sha256_after_masking", "files/child_mountinfo_after_masking.txt")):
            raw = read(rel)
            c.consistent(raw is not None and cmt.get(key) == _sha(raw), f"child mount table {key} does not match raw evidence")


def _calib_derived(cal: dict) -> dict:
    out = {}
    p = cal.get("pids") or {}
    m = re.search(r"started (\d+)", str(p.get("stdout", "")))
    run_ok = lambda x: (x.get("run") or {}).get("clean", True) is True and not (x.get("run") or {}).get("timed_out")  # noqa: E731
    out["pids"] = (p.get("limit") == 4 and "fork_refused_after" in str(p.get("stdout", "")) and bool(m) and int(m.group(1)) < 8
                   and str(p.get("pids.events", "max 0")).strip() not in ("", "max 0") and run_ok(p))
    mm = cal.get("memory") or {}
    out["memory"] = (mm.get("limit_bytes") == CALIB_MEMORY_LIMIT and mm.get("exit_code") == -9 and "oom_kill 1" in str(mm.get("oom_control"))
                     and isinstance(mm.get("max_usage_in_bytes"), int) and mm["max_usage_in_bytes"] <= CALIB_MEMORY_LIMIT and run_ok(mm))
    cp = cal.get("cpu") or {}
    thr = re.search(r"nr_throttled (\d+)", str(cp.get("cpu.stat", "")))
    try:
        out["cpu"] = (float(cp["cpu_s"]) < 0.5 * float(cp["wall_s"]) and bool(thr) and int(thr.group(1)) > 0 and run_ok(cp))
    except (KeyError, TypeError, ValueError):
        out["cpu"] = False
    return out


def _resources(r, read, c, checks, main) -> dict:
    res = r["resources"]
    raw = _json(read("files/resources.json"))
    c.consistent(isinstance(raw, dict), "raw resources.json missing or malformed")
    raw = raw if isinstance(raw, dict) else {}
    for k in ("effective_limits", "requested", "calibration", "destroy", "qualification"):
        c.consistent(k in res and _same(res.get(k), raw.get(k)), f"resources.{k} does not match raw resources.json (type-aware)")
    req, eff = res.get("requested") or {}, res.get("effective_limits") or {}
    c.consistent(all(req.get(k) == v and not isinstance(req.get(k), bool) for k, v in POLICY_REQUEST.items()),
                 f"requested envelope differs from policy {POLICY_REQUEST}")
    try:
        memsw = eff.get("memory.memsw.limit_in_bytes")
        eff_ok = (_int(eff["memory.limit_in_bytes"]) == POLICY_REQUEST["memory_bytes"]
                  and str(eff["pids.max"]).strip() == str(POLICY_REQUEST["pids"])
                  and _int(eff["cpu.cfs_quota_us"]) == POLICY_REQUEST["cpu_quota_us"]
                  and _int(eff["cpu.cfs_period_us"]) == POLICY_REQUEST["cpu_period_us"]
                  and (memsw is None or _int(memsw) == POLICY_REQUEST["memory_bytes"]))
    except (KeyError, ValueError):
        eff_ok = False
    c.consistent(eff.get("matches_requested") is eff_ok, "effective_limits.matches_requested contradicts the recorded numbers")
    c.label(checks, "cgroup_limits_effective", eff_ok, exact=True)
    c.decide(eff_ok, f"effective limits {eff} differ from the requested envelope")
    q = res.get("qualification")
    c.consistent(isinstance(q, dict) and isinstance(q.get("checks"), dict), "qualification record missing")
    q = q if isinstance(q, dict) else {}
    qc = q.get("checks") if isinstance(q.get("checks"), dict) else {}
    expected = rp.qualification_keys(None if main else "fault")
    unknown = sorted(set(qc) - expected)
    non_bool = sorted(k for k, v in qc.items() if type(v) is not bool)
    c.consistent(not unknown, f"qualification has keys outside the {'main' if main else 'fault'} contract: {unknown}")
    c.consistent(not non_bool, f"qualification values are not literal Booleans: {non_bool}")
    # recomputed from the exact contract, never from the record's own ok flag
    q_ok = set(qc) == expected and all(qc[k] is True for k in expected)
    missing = sorted(expected - set(qc))
    c.decide(not missing, f"qualification record lacks required checks: {missing}")
    c.decide(all(qc.get(k) is True for k in expected), "a required qualification check is not literal true")
    c.consistent(q.get("ok") is q_ok, "qualification.ok contradicts the exact required check set")
    c.consistent(q.get("requested") == {k: req.get(k) for k in POLICY_REQUEST}, "qualification.requested differs from requested")
    c.label(checks, "resource_envelope_qualified_before_launch", q_ok and q.get("decided_before_launch") is True, exact=True)
    c.decide(q_ok and q.get("decided_before_launch") is True, "resource envelope not qualified before launch")
    c.decide(qc.get("effective_limits_match_requested") is True and eff_ok, "qualification did not verify the effective limits")
    cal = res.get("calibration") or {}
    if main:
        der = _calib_derived(cal)
        for k, v in der.items():
            c.consistent((cal.get(k) or {}).get("enforced") is v, f"calibration.{k}.enforced contradicts its raw observations")
        cal_ok = all(der.values()) and not cal.get("errors") and not cal.get("leftover_subgroups")
        c.consistent(cal.get("ok") is cal_ok, "calibration.ok contradicts its raw observations")
        c.label(checks, "resource_calibration_enforced", cal_ok, exact=True)
        c.decide(cal_ok and qc.get("calibration_enforced") is True, "kernel enforcement calibration not proven")
        usage = res.get("usage_at_end") or {}
        try:
            c.decide(_int(usage.get("memory.max_usage_in_bytes")) <= POLICY_REQUEST["memory_bytes"], "peak memory exceeds the envelope")
        except ValueError:
            c.decide(False, "peak memory usage unreadable")
    else:
        c.consistent(cal.get("ok") is None and "skipped" in cal, "fault run must record calibration as explicitly skipped")
        c.decide(qc.get("calibration_skipped_for_fixed_fault_after_envelope_verified") is True,
                 "fault run skipped calibration without a verified envelope")
    owned = _ownership_binding(r, res, raw, read, c)
    d_ok = _termination_and_destroy(r, res, raw, c, owned)
    left = res.get("members_left_before_sweep")
    c.label(checks, "cgroup_empty_and_removed", left == [] and d_ok, exact=True)
    c.decide(left == [] and d_ok, "cgroups not verifiably empty and removed")
    return res


# ------------------------------------------------------------------ receipt v5 termination contract
# Normative text: docs/specs/receipt-v5-contract.md (+ .json). This is the PRODUCER-side checker: an
# explicit transition table over the timeline plus per-record rules. independent_verifier.py checks the
# same contract with separately written code (a grammar parser); neither imports the other.
#
# Tolerance: values are rounded to 1 ms; t/remaining of one event come from ONE clock read, but the
# destroy record and its destroy_end event (and the record's elapsed vs the last event) are separate
# reads, so value comparisons allow TIME_PRECISION_S = 0.002 s. Event ORDER has no tolerance. Times of
# destructive initiations (last signal / last rmdir) are rounded DOWN and must be strictly < seconds:
# the tolerance never authorises a destructive action after the deadline.
TIME_PRECISION_S = 0.002
CONTROLLER_KEYS = ("memory", "pids", "cpu", "cpuacct", "freezer")
TERMINATION_KEYS = frozenset({"budget", "sweep_attempts", "sweeps_during_run"})
BUDGET_KEYS = frozenset({"seconds", "reason", "elapsed", "expired", "sweep_attempted", "sweep_ok", "sleeps", "timeline"})
REASON_NORMAL = "teardown after normal exit"
REASONS_KILLED = frozenset({"deadline", "output hard cap exceeded"})
FREEZER_STATES = frozenset({"FROZEN", "FREEZING", "THAWED"})
# event -> payload field -> type tag ("t", "event", "remaining" are common to every event)
EVENT_PAYLOADS = {
    "budget_created": {"reason": "budget_reason", "seconds": "number"},
    "on_kill_start": {}, "on_kill_end": {"error": "str_or_null"},
    "sweep_start": {}, "freeze_initiated": {}, "freeze": {"state": "freezer_state"},
    "signals": {"killed": "nonneg_int", "skipped": "nonneg_int"}, "thaw": {"ok": "bool"}, "sweep_end": {"ok": "bool"},
    "sweep_refused_already_attempted": {}, "drain_expired": {}, "reap": {"reaped": "bool", "drain_expired": "bool"},
    "destroy_start": {}, "destroy_end": {"ok": "bool", "preserved": "bool", "expired": "bool"},
}
SWEEP_EXEC_KEYS = frozenset({"executed", "protocol", "attempt", "freeze_initiated", "freeze_state", "frozen", "members", "killed",
                             "skipped_unverified", "member_outcomes", "last_signal_attempt_t", "thawed", "remaining", "ok", "errors",
                             "operator_intervention_required", "budget_remaining_at_start", "budget_remaining_at_end"})
SKIP_KEYS = frozenset({"executed", "reason", "ok"})
MEMBER_OUTCOME_KEYS = frozenset({"pid", "outcome", "t"})
MEMBER_OUTCOMES = frozenset({"submitted", "submit_failed", "identity_denied", "deadline_denied"})
SUBMISSION_KINDS = ("submitted", "submit_failed")
SKIP_REASONS_SWEEP = frozenset({"not_needed_verified_empty", "membership_unknown", "set_incomplete"})
SKIP_REASONS_KILL = frozenset({"membership_unknown", "set_incomplete", "already_attempted"})
DESTROY_REQUIRED = frozenset({"attempted", "removed", "subgroups_removed", "remaining_dirs", "remaining_dirs_known", "vanished_dirs",
                              "complete_creation", "nonempty_before", "sweep_attempts_before", "rmdir_attempts",
                              "last_rmdir_attempt_t", "removal_stopped_by_deadline", "errors", "budget", "ok",
                              "operator_intervention_required"})
DESTROY_CONDITIONAL = frozenset({"kill", "members_after_sweep"})


def _build_transitions() -> dict:
    """(state, event) -> next state; exactly the contract grammar. A sweep sub-machine is instantiated in
    two contexts: inside the kill callback ("k:") and inside a normal-exit destroy ("d:"). After a kill
    the destroy interval ("dk:") may only contain the refusal of a second sweep."""
    t = {("start", "budget_created"): "created",
         ("created", "on_kill_start"): "k:open", ("created", "destroy_start"): "d:open",
         ("k:swept", "on_kill_end"): "k:closed", ("k:closed", "drain_expired"): "drained",
         ("k:closed", "reap"): "reaped", ("drained", "reap"): "reaped", ("reaped", "destroy_start"): "dk:open",
         ("dk:open", "sweep_refused_already_attempted"): "dk:refused",
         ("dk:open", "destroy_end"): "done", ("dk:refused", "destroy_end"): "done",
         ("d:open", "destroy_end"): "done", ("d:swept", "destroy_end"): "done"}
    for ctx in ("k", "d"):
        t[(f"{ctx}:open", "sweep_start")] = f"{ctx}:sw0"
        t[(f"{ctx}:sw0", "freeze_initiated")] = f"{ctx}:swI"
        t[(f"{ctx}:sw0", "sweep_end")] = f"{ctx}:swept"
        t[(f"{ctx}:swI", "freeze")] = f"{ctx}:swF"
        t[(f"{ctx}:swI", "thaw")] = f"{ctx}:swT"
        t[(f"{ctx}:swF", "signals")] = f"{ctx}:swG"
        t[(f"{ctx}:swF", "thaw")] = f"{ctx}:swT"
        t[(f"{ctx}:swG", "thaw")] = f"{ctx}:swT"
        t[(f"{ctx}:swT", "sweep_end")] = f"{ctx}:swept"
    return t


def transition_walk(names) -> str | None:
    """Final state after feeding event names through TRANSITIONS, or None at the first illegal step."""
    state = "start"
    for n in names:
        state = TRANSITIONS.get((state, n))
        if state is None:
            return None
    return state


TRANSITIONS = _build_transitions()
FINAL_STATE = "done"


def _num(v) -> bool:
    return type(v) in (int, float) and math.isfinite(v)


def _lit_int(v) -> bool:
    return type(v) is int


def _same(a, b) -> bool:
    """Type-aware deep equality (True != 1, 1 != 1.0): plain == is not enough for evidence."""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _typed(tag, v) -> bool:
    if tag == "number":
        return _num(v)
    if tag == "nonneg_int":
        return _lit_int(v) and v >= 0
    if tag == "bool":
        return type(v) is bool
    if tag == "str_or_null":
        return v is None or type(v) is str
    if tag == "budget_reason":
        return v == REASON_NORMAL or v in REASONS_KILLED if type(v) is str else False
    if tag == "freezer_state":
        return type(v) is str and v in FREEZER_STATES
    return False


def _pid_list(v, *, nullable=False) -> bool:
    if v is None:
        return nullable
    return isinstance(v, list) and all(_lit_int(x) and x > 0 for x in v) and v == sorted(set(v))


def _owned_path(p, dirs: dict, *, strictly_below=False) -> bool:
    if type(p) is not str or not p.startswith("/") or p != _normpath(p):
        return False
    for d in dirs.values():
        if (p == d and not strictly_below) or p.startswith(d + "/"):
            return True
    return False


def _normpath(p: str) -> str:
    parts = []
    for seg in p.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            return ""  # never normalised away: a ".." is simply not a valid owned path
        parts.append(seg)
    return "/" + "/".join(parts)


def _ownership_binding(r, res, raw, read, c) -> dict:
    """F01 ownership binding. The run's own controller->directory map is RECONSTRUCTED from evidence
    other than the claimed map and must equal it exactly (type-aware):
      tag            = "empire-harness-" + run_id (launcher naming), equal to raw resources.json
                       cgroup_tag and to the tag handed to the in-sandbox bootstrap (raw
                       unshare_command.json stdin_config.cgroup_tag);
      hierarchy      = the unique cgroup v1 mount whose super options name the controller, read from
                       the kernel-reported parent mount table taken before the run (root must be "/");
      launcher group = qualification.controller_mapping[c].launcher_cgroup, equal to raw
                       feasibility.controllers[c].current (recorded earlier, before qualification);
      base           = hierarchy + launcher group, equal to both recorded bases;
      expected[c]    = base + "/" + tag.
    Qualification writes must lie directly inside the expected set; when the resource probe ran,
    the kernel-reported cgroup of the workload (raw probe stdout) must equal launcher group + tag.
    Returns the verified map, or {} when any binding evidence is missing or contradictory (the
    receipt is then invalid). Read-only: no path from the receipt is ever accessed."""
    run_id = r.get("run_id")
    tag = f"empire-harness-{run_id}" if type(run_id) is str and run_id and "/" not in run_id and run_id not in (".", "..") else None
    c.consistent(tag is not None, "run_id cannot name a cgroup tag")
    c.consistent(tag is not None and raw.get("cgroup_tag") == tag and type(raw.get("cgroup_tag")) is str,
                 "raw resources.json cgroup_tag is not empire-harness-<run_id>")
    uc = _json(read("files/unshare_command.json"))
    sc = uc.get("stdin_config") if isinstance(uc, dict) else None
    c.consistent(isinstance(sc, dict) and tag is not None and sc.get("cgroup_tag") == tag,
                 "raw unshare_command.json stdin_config.cgroup_tag (the bootstrap's own tag) is not empire-harness-<run_id>")
    mounts = {}
    try:
        entries = mount_semantics.parse((read("files/parent_mountinfo_before.txt") or b"").decode())
    except (mount_semantics.MountinfoSyntaxError, UnicodeDecodeError):
        entries = []
    for ctl in CONTROLLER_KEYS:
        hits = [e for e in entries if e.fstype == "cgroup" and ctl in e.super_opts]
        if len(hits) == 1 and hits[0].root == "/":
            mounts[ctl] = hits[0].mountpoint
        c.consistent(ctl in mounts, f"no unique cgroup v1 hierarchy for {ctl} in the parent mount table")
    q = res.get("qualification") if isinstance(res.get("qualification"), dict) else {}
    cm = q.get("controller_mapping") if isinstance(q.get("controller_mapping"), dict) else {}
    feas = raw.get("feasibility") if isinstance(raw.get("feasibility"), dict) else {}
    fc = feas.get("controllers") if isinstance(feas.get("controllers"), dict) else {}
    expected, groups = {}, {}
    for ctl in CONTROLLER_KEYS:
        m, f = cm.get(ctl), fc.get(ctl)
        lc = m.get("launcher_cgroup") if isinstance(m, dict) else None
        good = (isinstance(m, dict) and isinstance(f, dict) and type(lc) is str and lc.startswith("/") and _normpath(lc) == lc
                and type(f.get("current")) is str and f.get("current") == lc and ctl in mounts
                and m.get("mount") == mounts[ctl] and f.get("mount") == mounts[ctl]
                and type(m.get("base")) is str and type(f.get("base")) is str
                and _normpath(m["base"]) == _normpath(mounts[ctl] + lc) == _normpath(f["base"]) != "")
        c.consistent(good, f"qualified base for {ctl} is not the controller's hierarchy plus the launcher's own cgroup")
        if good and tag is not None:
            groups[ctl] = ("" if lc == "/" else lc) + "/" + tag
            expected[ctl] = _normpath(mounts[ctl] + groups[ctl])
    complete = len(expected) == len(CONTROLLER_KEYS)
    c.consistent(complete and _same(res.get("cgroup_dirs"), expected),
                 "cgroup_dirs are not this run's own cgroups (reconstructed from run_id, the mount table and qualification)")
    writes = q.get("writes")
    c.consistent(isinstance(writes, list) and writes != [] and complete
                 and all(type(w) is str and _normpath(w) == w and w.rsplit("/", 1)[0] in expected.values() for w in writes),
                 "qualification writes are not confined to this run's own cgroups")
    probe = read("files/probes/resource_probe.stdout.txt")
    member = res.get("membership_from_probe")
    if probe is not None or member is not None:
        pj = _json(probe)
        c.consistent(isinstance(pj, dict) and _same(pj.get("cgroup"), member) and complete and _same(member, groups),
                     "kernel-reported workload cgroups (resource probe) are not this run's own cgroups")
    return expected if complete else {}


def _termination_and_destroy(r, res, raw, c, owned) -> bool:
    """Validate the v5 termination history and cleanup record; return the RECOMPUTED destroy success.
    Every flag is checked against the evidence it summarises; no single flag is trusted."""
    P = TIME_PRECISION_S
    # ---- INV-15: receipt sections are the raw resources.json sections, type-aware
    for k in ("termination", "destroy", "sweep", "members_left_before_sweep", "cgroup_dirs", "usage_at_end"):
        c.consistent(k in res and k in raw and _same(res.get(k), raw.get(k)), f"resources.{k} missing or differs (type-aware) from raw resources.json")
    dirs = owned  # verified by _ownership_binding: all directory records are judged against it
    # ---- termination record and budget (INV-01, INV-02, INV-03)
    term = res.get("termination") if isinstance(res.get("termination"), dict) else {}
    c.consistent(set(term) == TERMINATION_KEYS, f"termination record keys {sorted(term)}")
    sa, sdr = term.get("sweep_attempts"), term.get("sweeps_during_run")
    c.consistent(_lit_int(sa) and sa in (0, 1), f"sweep_attempts must be the literal integer 0 or 1, got {sa!r}")
    c.consistent(_lit_int(sdr) and sdr in (0, 1) and _lit_int(sa) and sdr <= sa, f"sweeps_during_run {sdr!r} inconsistent with sweep_attempts {sa!r}")
    raw_runs = raw.get("sweeps_during_run")
    c.consistent(isinstance(raw_runs, list) and _lit_int(sdr) and len(raw_runs) == sdr, "raw sweeps_during_run list differs from the count")
    b = term.get("budget") if isinstance(term.get("budget"), dict) else {}
    c.consistent(set(b) == BUDGET_KEYS, f"termination budget keys {sorted(b)}")
    sec, el, exp = b.get("seconds"), b.get("elapsed"), b.get("expired")
    sec_ok = _num(sec) and sec == bounded_io.TERM_BUDGET_S
    c.consistent(sec_ok, f"budget.seconds {sec!r} is not the policy {bounded_io.TERM_BUDGET_S}")
    el_ok = _num(el) and el >= 0
    c.consistent(el_ok, f"budget.elapsed {el!r} is not a finite non-negative number")
    c.consistent(type(exp) is bool, "budget.expired is not a literal Boolean")
    if sec_ok and el_ok and type(exp) is bool:
        if el >= sec + P:
            c.consistent(exp is True, f"budget.expired=False but elapsed {el} exceeds seconds {sec}")
        if el < sec - P:
            c.consistent(exp is False, f"budget.expired=True but elapsed {el} is below seconds {sec}")
    sat = b.get("sweep_attempted")
    c.consistent(type(sat) is bool and _lit_int(sa) and sat is (sa == 1), "budget.sweep_attempted must equal sweep_attempts == 1")
    c.consistent(_lit_int(b.get("sleeps")) and b.get("sleeps") >= 0, "budget.sleeps is not a non-negative literal integer")
    boot = (r.get("commands") or [{}])[0]
    boot = boot if isinstance(boot, dict) else {}
    killed = boot.get("killed_reason")
    reason = b.get("reason")
    if killed is None:
        c.consistent(reason == REASON_NORMAL, "normal-exit run must use the single teardown budget")
        c.consistent(sdr == 0, "normal-exit run recorded a sweep during the run")
        c.consistent("termination_budget" in boot and boot.get("termination_budget") is None,
                     "normal-exit bootstrap record carries (or omits) a run-time termination budget")
    else:
        c.consistent(type(killed) is str and killed in REASONS_KILLED and reason == killed,
                     f"budget.reason {reason!r} differs from the bootstrap kill reason {killed!r}")
        c.consistent(sdr == 1 and sa == 1, "a killed run must record exactly one sweep, made in the kill callback")
    # ---- timeline: payloads, time, transitions (INV-02, INV-07, event schemas)
    tl = b.get("timeline")
    ok_tl = isinstance(tl, list) and bool(tl) and all(isinstance(e, dict) for e in tl)
    c.consistent(ok_tl, "budget.timeline missing or malformed")
    tl = tl if ok_tl else []
    ev_ok = True
    state, prev_t = "start", -1.0
    idx: dict = {}
    for i, e in enumerate(tl):
        name = e.get("event")
        spec = EVENT_PAYLOADS.get(name) if type(name) is str else None
        if spec is None:
            c.consistent(False, f"timeline[{i}] unknown event {name!r}")
            ev_ok = False
            break
        if set(e) != {"t", "event", "remaining"} | set(spec):
            c.consistent(False, f"timeline[{i}] {name} payload keys {sorted(e)} differ from the contract")
            ev_ok = False
        for fld, tag in spec.items():
            if fld in e and not _typed(tag, e[fld]):
                c.consistent(False, f"timeline[{i}] {name}.{fld}={e[fld]!r} violates type {tag}")
                ev_ok = False
        t, rem = e.get("t"), e.get("remaining")
        if not (_num(t) and _num(rem) and t >= 0 and rem >= 0):
            c.consistent(False, f"timeline[{i}] {name} time fields malformed")
            ev_ok = False
            break
        c.consistent(t >= prev_t, f"timeline[{i}] {name} at {t} is earlier than the previous event")
        prev_t = max(prev_t, t)
        if sec_ok:
            c.consistent(abs(rem - max(0.0, sec - t)) <= P, f"timeline[{i}] {name}: remaining {rem} contradicts the deadline (t {t})")
        if el_ok:
            c.consistent(t <= el + P, f"timeline[{i}] {name} at {t} is after the recorded elapsed {el}")
        nxt = TRANSITIONS.get((state, name))
        if nxt is None:
            c.consistent(False, f"timeline[{i}] {name} is not a permitted transition from state {state!r}")
            ev_ok = False
            break
        state = nxt
        idx.setdefault(name, []).append(i)
    if ev_ok:
        c.consistent(state == FINAL_STATE, f"timeline ends in state {state!r}, not after destroy_end")
    ev_ok = ev_ok and state == FINAL_STATE
    first = tl[0] if tl else {}
    if ev_ok:
        c.consistent(first.get("t") == 0 or (_num(first.get("t")) and first["t"] <= P), "budget_created is not at t=0")
        c.consistent(_same(first.get("reason"), reason) and _same(first.get("seconds"), sec),
                     "budget_created payload differs from the containing budget record")
        c.consistent(("on_kill_start" in idx) is (killed is not None), "kill-callback events do not match the bootstrap kill record")
    # ---- run-time copy of the budget in the bootstrap record (INV-01: one budget, never recreated)
    if killed is not None:
        tb = boot.get("termination_budget")
        pre = tb.get("timeline") if isinstance(tb, dict) else None
        c.consistent(isinstance(tb, dict) and set(tb) == BUDGET_KEYS and _same(tb.get("seconds"), sec) and _same(tb.get("reason"), reason)
                     and isinstance(pre, list) and 0 < len(pre) <= len(tl) and _same(pre, tl[:len(pre)])
                     and ev_ok and len(pre) > idx["reap"][0],
                     "bootstrap termination_budget is not a prefix (through reap) of the one shared budget")
        if ev_ok:
            ke, rp_ = tl[idx["on_kill_end"][0]], tl[idx["reap"][0]]
            c.consistent(_same(ke.get("error"), boot.get("on_kill_error")), "on_kill_end.error differs from bootstrap on_kill_error")
            c.consistent(_same(rp_.get("reaped"), boot.get("reaped")) and _same(rp_.get("drain_expired"), boot.get("drain_expired")),
                         "reap event differs from the bootstrap record")
            c.consistent(("drain_expired" in idx) is (rp_.get("drain_expired") is True), "drain_expired event vs reap.drain_expired")
    # ---- sweep evidence (INV-03 .. INV-06)
    sweep = res.get("sweep") if isinstance(res.get("sweep"), dict) else {}
    d = res.get("destroy") if isinstance(res.get("destroy"), dict) else {}
    nb = d.get("nonempty_before")
    kill = d.get("kill")
    n_starts = len(idx.get("sweep_start", []))
    c.consistent(_lit_int(sa) and n_starts == sa and len(idx.get("sweep_end", [])) == n_starts,
                 "sweep_start/sweep_end events differ from sweep_attempts")
    if sa == 1:
        _check_executed_sweep(sweep, tl, idx, sec if sec_ok else None, c)
        c.consistent(type(b.get("sweep_ok")) is bool and _same(b.get("sweep_ok"), sweep.get("ok")), "budget.sweep_ok differs from the sweep record")
        if sdr == 1:
            c.consistent(isinstance(raw_runs, list) and len(raw_runs) == 1 and _same(raw_runs[0], sweep),
                         "sweep made during the run differs from resources.sweep")
            if ev_ok:
                c.consistent(idx["on_kill_start"][0] < idx["sweep_start"][0] < idx["on_kill_end"][0], "kill-callback sweep not nested in the callback")
        else:
            c.consistent(_same(kill, sweep), "sweep executed in destroy differs from resources.sweep")
            if ev_ok:
                c.consistent(idx["destroy_start"][0] < idx["sweep_start"][0], "destroy sweep not nested in destroy")
    else:
        c.consistent(b.get("sweep_ok") is None, "budget.sweep_ok recorded although no sweep was attempted")
        c.consistent(set(sweep) == SKIP_KEYS and sweep.get("executed") is False and sweep.get("ok") is None
                     and sweep.get("reason") in SKIP_REASONS_SWEEP, "resources.sweep is not a valid skip record")
        want = "not_needed_verified_empty" if kill is None else (kill.get("reason") if isinstance(kill, dict) else None)
        c.consistent(sweep.get("reason") == want and (kill is None or _same(kill, sweep)), "resources.sweep skip reason contradicts the destroy record")
    c.consistent(("sweep_refused_already_attempted" in idx) is (isinstance(kill, dict) and kill.get("reason") == "already_attempted"),
                 "refusal event vs destroy.kill")
    # ---- destroy record (INV-07 .. INV-14)
    keys = set(d)
    c.consistent(DESTROY_REQUIRED <= keys and keys <= DESTROY_REQUIRED | DESTROY_CONDITIONAL,
                 f"destroy record keys: missing {sorted(DESTROY_REQUIRED - keys)} unexpected {sorted(keys - DESTROY_REQUIRED - DESTROY_CONDITIONAL)}")
    c.consistent(d.get("attempted") is True, "a receipt's destroy record must be a completed destroy attempt")
    removed = d.get("removed")
    keys_ok = isinstance(removed, dict) and tuple(sorted(removed)) == tuple(sorted(CONTROLLER_KEYS))
    c.consistent(keys_ok, f"destroy.removed keys {sorted(removed) if isinstance(removed, dict) else removed!r} are not exactly {CONTROLLER_KEYS}")
    c.consistent(keys_ok and all(type(v) is bool for v in removed.values()), "destroy.removed values are not literal Booleans")
    all_removed = keys_ok and all(removed[k] is True for k in CONTROLLER_KEYS)
    n_removed = sum(1 for k in CONTROLLER_KEYS if keys_ok and removed[k] is True)
    cc, errs = d.get("complete_creation"), d.get("errors")
    c.consistent(type(cc) is bool, "destroy.complete_creation is not a literal Boolean")
    c.consistent(isinstance(errs, list) and all(type(x) is str for x in errs), "destroy.errors is not a list of strings")
    c.consistent(_pid_list(nb, nullable=True), "destroy.nonempty_before is not null or a sorted unique PID list")
    left = res.get("members_left_before_sweep")
    c.consistent(_pid_list(left, nullable=True), "members_left_before_sweep malformed")
    if isinstance(nb, list) and isinstance(left, list):
        c.consistent(nb == left, "destroy membership evidence differs from members_left_before_sweep")
    needs_kill = nb is None or (isinstance(nb, list) and nb != [])
    c.consistent(("kill" in d) is needs_kill, "destroy.kill present/absent contrary to the membership evidence")
    c.consistent(("members_after_sweep" in d) is (isinstance(nb, list) and nb != []), "destroy.members_after_sweep presence")
    mas = d.get("members_after_sweep")
    if "members_after_sweep" in d:
        c.consistent(_pid_list(mas, nullable=True), "destroy.members_after_sweep malformed")
    if "kill" in d:
        executed = isinstance(kill, dict) and kill.get("executed") is True
        if not executed:
            c.consistent(isinstance(kill, dict) and set(kill) == SKIP_KEYS and kill.get("executed") is False and kill.get("ok") is None
                         and kill.get("reason") in SKIP_REASONS_KILL, "destroy.kill is neither an executed sweep nor a valid skip record")
            r_ = kill.get("reason") if isinstance(kill, dict) else None
            if r_ == "membership_unknown":
                c.consistent(nb is None, "membership_unknown skip with known membership")
            elif r_ == "set_incomplete":
                c.consistent(cc is False and d.get("sweep_attempts_before") == 0 and isinstance(nb, list) and nb != [], "set_incomplete skip contradicts the record")
            elif r_ == "already_attempted":
                c.consistent(d.get("sweep_attempts_before") == 1 and isinstance(nb, list) and nb != [], "refused sweep without a prior attempt")
        else:
            c.consistent(d.get("sweep_attempts_before") == 0 and cc is True and isinstance(nb, list) and nb != [] and sa == 1,
                         "destroy executed a sweep it was not permitted to start")
    sab = d.get("sweep_attempts_before")
    c.consistent(_lit_int(sab) and sab == sdr, f"destroy.sweep_attempts_before {sab!r} differs from sweeps_during_run {sdr!r}")
    verified_empty = nb == [] or (isinstance(nb, list) and nb != [] and mas == [])
    # remaining / removed directories (INV-10)
    rd, rdk, subs = d.get("remaining_dirs"), d.get("remaining_dirs_known"), d.get("subgroups_removed")
    rd_ok = isinstance(rd, list) and rd == sorted(set(rd)) and all(_owned_path(x, dirs) for x in rd)
    c.consistent(rd_ok, "destroy.remaining_dirs malformed, duplicated, unsorted or not owned by this run")
    c.consistent(type(rdk) is bool, "destroy.remaining_dirs_known is not a literal Boolean")
    subs_ok = isinstance(subs, list) and len(set(subs)) == len(subs) and all(_owned_path(x, dirs, strictly_below=True) for x in subs)
    c.consistent(subs_ok, "destroy.subgroups_removed malformed or not below an owned directory")
    van = d.get("vanished_dirs")
    van_ok = isinstance(van, list) and van == sorted(set(van)) and all(_owned_path(x, dirs) for x in van)
    c.consistent(van_ok, "destroy.vanished_dirs malformed or not owned by this run")
    if rd_ok and subs_ok and van_ok:
        c.consistent(not (set(rd) & set(subs) or set(rd) & set(van) or set(subs) & set(van)),
                     "a directory is reported in more than one of remaining / removed / vanished")
    if rd_ok and van_ok and keys_ok and dirs:
        c.consistent(not any(removed[k] is True and (dirs[k] in rd or dirs[k] in van) for k in CONTROLLER_KEYS),
                     "a controller is reported removed and also remaining or vanished")
        if rdk is True and type(cc) is bool:
            # with known directory state, complete_creation is derivable: a controller directory that is
            # removed, remaining or vanished was created; an incomplete set leaves one unaccounted for
            accounted = all(removed[k] is True or dirs[k] in rd or dirs[k] in van for k in CONTROLLER_KEYS)
            c.consistent(accounted is cc, "complete_creation contradicts the per-controller directory outcomes")
    # removal attempts and deadline (INV-11, INV-12)
    ra, lra, rsd = d.get("rmdir_attempts"), d.get("last_rmdir_attempt_t"), d.get("removal_stopped_by_deadline")
    c.consistent(_lit_int(ra) and ra >= 0, "destroy.rmdir_attempts is not a non-negative literal integer")
    c.consistent(type(rsd) is bool, "destroy.removal_stopped_by_deadline is not a literal Boolean")
    need = n_removed + (len(subs) if subs_ok else 0)
    c.consistent(_lit_int(ra) and ra >= need, f"destroy.rmdir_attempts {ra!r} cannot account for {need} removals")
    if _lit_int(ra):
        c.consistent((lra is None) is (ra == 0), "last_rmdir_attempt_t present iff an rmdir was attempted")
    if lra is not None:
        c.consistent(_num(lra) and lra >= 0 and sec_ok and lra < sec, f"rmdir attempt recorded at {lra!r}, not strictly before the deadline")
        if ev_ok and _num(lra):
            c.consistent(tl[idx["destroy_start"][0]]["t"] - P <= lra <= tl[idx["destroy_end"][0]]["t"], "rmdir attempt outside the destroy interval")
    if not verified_empty:
        c.consistent(ra == 0 and not any(keys_ok and removed[k] is True for k in CONTROLLER_KEYS) and subs == [],
                     "removal attempted although membership was not verified empty")
    if rsd is True:
        c.consistent(isinstance(errs, list) and errs != [], "removal stopped by deadline without an error")
        c.consistent(verified_empty, "removal stopped by the deadline although removal could not start (membership not verified)")
    if verified_empty and rdk is True and rd_ok and rd != []:
        # with verified-empty membership, a directory can only remain when the deadline stopped removal
        c.consistent(rsd is True, "directories remain after verified-empty removal but no deadline stop is recorded")
    usage = res.get("usage_at_end") if isinstance(res.get("usage_at_end"), dict) else {}
    c.consistent((left is None) is ("membership_error" in usage), "members_left_before_sweep null iff a membership read error is recorded")
    # destroy budget vs the shared budget
    db = d.get("budget") if isinstance(d.get("budget"), dict) else {}
    rae, dexp = db.get("remaining_at_end"), db.get("expired")
    db_ok = set(db) == {"remaining_at_end", "expired"} and _num(rae) and type(dexp) is bool and sec_ok and 0 <= rae <= sec
    c.consistent(db_ok, "destroy.budget malformed")
    if db_ok:
        c.consistent(dexp is False or rae == 0, "destroy.budget expired flag contradicts remaining_at_end")
        if rsd is True:
            c.consistent(dexp is True, "removal stopped by the deadline but the destroy budget is not expired")
        if el_ok:
            c.consistent(rae + P >= sec - el, "destroy.budget remaining_at_end exceeds what the shared budget allows")
        if type(exp) is bool:
            c.consistent(not dexp or exp, "destroy budget expired but the shared budget, recorded later, is not")
        if ev_ok:
            t_end = tl[idx["destroy_end"][0]]["t"]
            c.consistent(not (t_end >= sec + P and dexp is False) and not (t_end < sec - P and dexp is True),
                         "destroy budget expired flag contradicts the time of destroy_end")
        if ev_ok:
            de = tl[idx["destroy_end"][0]]
            c.consistent(abs(de["remaining"] - rae) <= P, "destroy.budget differs from the shared budget's destroy_end event")
            c.consistent(_same(de.get("expired"), dexp), "destroy.budget.expired differs from destroy_end.expired")
    # INV-14: derived success; INV-08: destroy_end and preservation agree with it
    d_calc = (cc is True and all_removed and verified_empty and rd == [] and rdk is True and van == [] and errs == [] and rsd is False
              and db_ok and dexp is False and _lit_int(ra) and ra >= need and ev_ok)
    c.consistent(type(d.get("ok")) is bool and d.get("ok") is d_calc, f"destroy.ok {d.get('ok')!r} contradicts the recomputed record ({d_calc})")
    oir = d.get("operator_intervention_required")
    c.consistent(type(oir) is bool and oir is (not d_calc), "destroy.operator_intervention_required contradicts the recomputed record")
    if ev_ok:
        de = tl[idx["destroy_end"][0]]
        c.consistent(de.get("ok") is d_calc, "destroy_end.ok contradicts the recomputed destroy result")
        preserved = (rd != []) or rdk is not True
        c.consistent(de.get("preserved") is preserved, "destroy_end.preserved contradicts remaining_dirs")
    c.decide(type(exp) is bool and not exp and el_ok and sec_ok and el < sec, f"teardown did not complete within the single {sec} s budget (elapsed {el})")
    return d_calc


def _check_executed_sweep(sw, tl, idx, sec, c) -> None:
    """INV-04/05/06: an executed sweep record must match its own nested timeline segment."""
    P = TIME_PRECISION_S
    c.consistent(set(sw) == SWEEP_EXEC_KEYS and sw.get("executed") is True and sw.get("attempt") == 1 and _lit_int(sw.get("attempt"))
                 and sw.get("protocol") == "freeze+verify+pidfd", "resources.sweep is not a complete executed-sweep record")
    fi, fs, fr, th = sw.get("freeze_initiated"), sw.get("freeze_state"), sw.get("frozen"), sw.get("thawed")
    members, killed, skipped = sw.get("members"), sw.get("killed"), sw.get("skipped_unverified")
    remaining, errs, ok, lst = sw.get("remaining"), sw.get("errors"), sw.get("ok"), sw.get("last_signal_attempt_t")
    c.consistent(type(fi) is bool and type(fr) is bool and type(ok) is bool, "sweep Booleans malformed")
    c.consistent(fs is None or (type(fs) is str and fs in FREEZER_STATES), "sweep.freeze_state invalid")
    c.consistent(fr is (fs == "FROZEN"), "sweep.frozen contradicts freeze_state")
    c.consistent(fs is None or fi is True, "freeze state observed without a freeze initiation")
    c.consistent((th is None) is (fi is not True) and (th is None or type(th) is bool), "thaw outcome without a freeze initiation (or missing after one)")
    c.consistent(_pid_list(members, nullable=True) and (members is None or fr is True), "sweep.members malformed or read while not frozen")
    kl_ok = _pid_list(killed) if isinstance(killed, list) else False
    sk_ok = isinstance(skipped, list) and all(isinstance(x, dict) and set(x) == {"pid", "reason"} and _lit_int(x.get("pid"))
                                              and type(x.get("reason")) is str for x in skipped)
    c.consistent(kl_ok and sk_ok, "sweep.killed / skipped_unverified malformed")
    # member_outcomes: one classified outcome per member, in processing order (F02 contract)
    mo = sw.get("member_outcomes")
    mo_ok = isinstance(mo, list) and all(isinstance(m, dict) and set(m) == MEMBER_OUTCOME_KEYS and _lit_int(m.get("pid"))
                                         and m["pid"] > 0 and type(m.get("outcome")) is str and m["outcome"] in MEMBER_OUTCOMES
                                         and _num(m.get("t")) and m["t"] >= 0 for m in mo)
    c.consistent(mo_ok, "sweep.member_outcomes malformed")
    mo = mo if mo_ok else []
    if mo_ok:
        c.consistent([m["pid"] for m in mo] == (members if isinstance(members, list) else []),
                     "member_outcomes do not classify every frozen member exactly once, in order")
        c.consistent(all(mo[i]["t"] <= mo[i + 1]["t"] for i in range(len(mo) - 1)), "member outcome times go back in time")
        kinds = [m["outcome"] for m in mo]
        if "deadline_denied" in kinds:
            first = kinds.index("deadline_denied")
            c.consistent(all(k == "deadline_denied" for k in kinds[first:]), "a member was processed after a deadline denial")
        for m in mo:
            if m["outcome"] in SUBMISSION_KINDS:
                c.consistent(sec is not None and m["t"] < sec, f"signal submission for PID {m['pid']} authorised at {m['t']}, not before the deadline")
            if m["outcome"] == "deadline_denied":
                c.consistent(sec is not None and m["t"] >= sec, f"deadline denial for PID {m['pid']} recorded before the deadline ({m['t']})")
        if kl_ok and sk_ok:
            c.consistent(killed == [m["pid"] for m in mo if m["outcome"] == "submitted"], "sweep.killed differs from the submitted members")
            c.consistent([x["pid"] for x in skipped] == [m["pid"] for m in mo if m["outcome"] != "submitted"],
                         "skipped_unverified differs from the non-submitted members")
            c.consistent(all((x["reason"] == "deadline_denied") is (m["outcome"] == "deadline_denied")
                             for x, m in zip(skipped, [m for m in mo if m["outcome"] != "submitted"])),
                         "deadline-denied reason vs member outcome")
        subs = [m["t"] for m in mo if m["outcome"] in SUBMISSION_KINDS]
        c.consistent(_same(lst, subs[-1] if subs else None), "last_signal_attempt_t is not the last authorised submission boundary")
    if lst is not None:
        c.consistent(_num(lst) and sec is not None and 0 <= lst < sec, f"signal initiated at {lst!r}, not strictly before the deadline")
    denied_any = any(m["outcome"] == "deadline_denied" for m in mo)
    if denied_any:
        c.consistent(isinstance(errs, list) and errs != [], "deadline-denied members without an error entry")
    c.consistent(_pid_list(remaining, nullable=True), "sweep.remaining malformed")
    c.consistent(isinstance(errs, list) and all(type(x) is str for x in errs), "sweep.errors malformed")
    c.consistent(ok is (fr is True and th is True and remaining == [] and errs == [] and not denied_any),
                 "sweep.ok contradicts its own record (a deadline-denied sweep is never successful)")
    c.consistent(sw.get("operator_intervention_required") is (ok is not True), "sweep.operator_intervention_required contradicts ok")
    for k in ("budget_remaining_at_start", "budget_remaining_at_end"):
        c.consistent(_num(sw.get(k)) and sw.get(k) >= 0, f"sweep.{k} malformed")
    # the nested timeline segment
    if "sweep_start" not in idx or "sweep_end" not in idx:
        return
    a, z = idx["sweep_start"][0], idx["sweep_end"][0]
    seg = {tl[i]["event"]: tl[i] for i in range(a, z + 1)}
    c.consistent(("freeze_initiated" in seg) is (fi is True), "freeze_initiated event vs sweep.freeze_initiated")
    c.consistent(("freeze" in seg) is (fs is not None) and (fs is None or seg.get("freeze", {}).get("state") == fs), "freeze event vs sweep.freeze_state")
    c.consistent(("thaw" in seg) is (fi is True) and (fi is not True or _same(seg.get("thaw", {}).get("ok"), th)), "thaw event vs sweep.thawed")
    c.consistent(("signals" in seg) is (members is not None), "signals event vs sweep.members")
    if "signals" in seg:
        g = seg["signals"]
        c.consistent(seg.get("freeze", {}).get("state") == "FROZEN", "signals without an observed FROZEN state")
        c.consistent(kl_ok and sk_ok and g.get("killed") == len(killed) and g.get("skipped") == len(skipped), "signals counts differ from the sweep record")
        for m in mo:
            if m["outcome"] in SUBMISSION_KINDS:
                c.consistent(seg["freeze"]["t"] - P <= m["t"] <= g["t"], "signal submission outside the frozen interval")
    elif lst is not None:
        c.consistent(False, "signal attempt time recorded without a signals event")
    c.consistent(_same(seg["sweep_end"].get("ok"), ok), "sweep_end.ok contradicts the sweep record")
    for k, i in (("budget_remaining_at_start", a), ("budget_remaining_at_end", z)):
        if _num(sw.get(k)):
            c.consistent(abs(tl[i]["remaining"] - sw[k]) <= P, f"sweep.{k} differs from the timeline")


def _cleanup(r, c, checks, res):
    cl = r["cleanup"]
    paths = cl.get("paths") or {}
    left = cl.get("host_processes_left")
    rec = bool(paths) and all((v or {}).get("removed") is True for v in paths.values()) and left == [] \
        and cl.get("cgroups_removed") is True
    c.consistent(cl.get("ok") is rec, "cleanup.ok contradicts its own record")
    c.consistent(cl.get("cgroups_removed") is ((res.get("destroy") or {}).get("ok") is True), "cleanup.cgroups_removed contradicts destroy")
    c.label(checks, "cleanup_ok", rec, exact=True)
    c.label(checks, "no_host_process_left", left == [], exact=True)
    c.decide(rec, "cleanup not complete")


def _probe_records(r, read, c, mode, main, recs, checks) -> tuple[dict, bool]:
    """01B-2B-R1 (F01): probe command records -> {name: record}, plus whether every terminal state meets its
    contract. Duplicates, unnamed and malformed records are rejected BEFORE any keyed dictionary exists, so a
    later record can never overwrite an earlier contradictory one. Each record is bound field by field to the
    raw files/bootstrap_result.json probe record; terminal-state deviations block acceptance."""
    version = (r.get("harness") or {}).get("version")
    full = version in rp.TERMINAL_RECORD_PRODUCERS
    names = []
    for i, x in enumerate(recs):
        if not isinstance(x, dict) or type(x.get("probe")) is not str or not x.get("probe"):
            c.consistent(False, f"command record {i + 1} is not a well-formed probe record")
            continue
        names.append(x["probe"])
    dup = sorted({n for n in names if names.count(n) > 1})
    c.consistent(not dup, f"duplicate probe command records {dup}")
    probes = {} if dup else {x["probe"]: x for x in recs if isinstance(x, dict) and type(x.get("probe")) is str and x.get("probe")}
    if not main:
        return probes, True
    keys = rp.PROBE_RECORD_KEYS_FULL if full else rp.PROBE_RECORD_KEYS_LEGACY
    for n, x in probes.items():
        c.consistent(set(x) == keys, f"command record {n} key set differs from the harness {version} contract "
                                     f"(missing {sorted(keys - set(x))}, unexpected {sorted(set(x) - keys)})")
    br = _json(read("files/bootstrap_result.json"))
    raw = br.get("probes") if isinstance(br, dict) else None
    c.consistent(isinstance(raw, dict), "raw bootstrap_result.json has no probe records")
    raw = raw if isinstance(raw, dict) else {}
    c.consistent(set(raw) == set(probes), f"raw probe records {sorted(raw)} differ from the command records {sorted(probes)}")
    ok = not dup and set(probes) == set(rp.PROBES[mode]) and set(raw) == set(probes)
    fields = rp.TERMINAL_FIELDS_FULL if full else rp.TERMINAL_FIELDS_LEGACY
    for n, x in probes.items():
        rr = raw.get(n)
        if not isinstance(rr, dict):
            ok = False
            continue
        for f in rp.RAW_BOUND_FIELDS + (rp.TERMINAL_FIELDS_ADDED if full else ()):
            c.consistent(f in x and f in rr and rp.strict_equal(x[f], rr[f]), f"command record {n}.{f} differs from the raw probe record")
        c.consistent(isinstance(rr.get("stdout"), str) and x.get("stdout_sha256") == _sha(rr["stdout"].encode()),
                     f"command record {n}.stdout_sha256 does not match the raw probe record")
        c.consistent(isinstance(rr.get("stderr"), str) and x.get("stderr_sha256") == _sha(rr["stderr"].encode()),
                     f"command record {n}.stderr_sha256 does not match the raw probe record")
        found = rp.terminal_findings(mode, n, x, fields) + rp.terminal_findings(mode, n, rr, rp.TERMINAL_FIELDS_FULL)
        for f in found:
            c.decide(False, f"terminal state: {f}")
        ok = ok and not found
    if mode == "self-test":
        ok = _containment_binding(br, raw, c, ok)
        if full:   # 0.5.4 (R1 rule) and 0.5.5 (exact IDs): the fixed-inventory runner evidence decides unit_tests_pass_in_sandbox
            ut = rp.unit_test_findings(raw.get("unit_tests"), version)
            for f in ut:
                c.decide(False, f"in-sandbox tests: {f}")
            c.label(checks, "unit_tests_pass_in_sandbox", not ut)
    return probes, ok


def _containment_binding(br, raw, c, ok) -> bool:
    """The child's containment summary and checks must agree with the raw deadline/flood probe records."""
    cont = br.get("containment") if isinstance(br.get("containment"), dict) else {}
    dl, fl = cont.get("deadline"), cont.get("flood")
    rdl, rfl = raw.get("containment_deadline") or {}, raw.get("containment_flood") or {}
    good = isinstance(dl, dict) and isinstance(fl, dict)
    c.consistent(good, "raw containment summary missing")
    if not good:
        return False
    for k in ("timed_out", "killed_reason", "seconds", "clean", "drain_expired"):
        c.consistent(k in dl and rp.strict_equal(dl[k], rdl.get(k)), f"containment.deadline.{k} differs from the raw probe record")
    for k in ("stdout_total", "stdout_truncated", "killed_reason", "exit_code", "clean"):
        c.consistent(k in fl and rp.strict_equal(fl[k], rfl.get(k)), f"containment.flood.{k} differs from the raw probe record")
    left_ok = dl.get("processes_left") == [] and type(dl.get("processes_left")) is list
    c.decide(left_ok, "processes left after the deadline probe")
    ch = br.get("checks") if isinstance(br.get("checks"), dict) else {}
    dl_fact = (rdl.get("timed_out") is True and rdl.get("killed_reason") == "deadline" and left_ok and rdl.get("clean") is True)
    c.consistent(not (ch.get("deadline_kills_whole_probe_tree") is True and not dl_fact),
                 "child check deadline_kills_whole_probe_tree=True contradicts the raw deadline probe record")
    fl_fact = (rfl.get("stdout_truncated") is True and rfl.get("killed_reason") == "output hard cap exceeded"
               and rfl.get("clean") is True)
    c.consistent(not (ch.get("output_bounded_and_truncation_marked") is True and not fl_fact),
                 "child check output_bounded_and_truncation_marked=True contradicts the raw flood probe record")
    return ok and left_ok


def _commands(r, read, c, checks, mode, main, fault) -> dict:
    cmds = r["commands"]
    c0 = cmds[0]
    ob = (r.get("output_bounds") or {}).get("bootstrap") or {}
    c.consistent(bool(ob) and all(c0.get(k) == v for k, v in ob.items()), "output_bounds.bootstrap differs from the bootstrap command record")
    code = (r.get("child_exit") or {}).get("code")
    c.consistent(code == c0.get("exit_code"), "child_exit.code differs from the bootstrap command exit code")
    within = c0.get("stdout_truncated") is False and c0.get("killed_reason") is None
    c.label(checks, "bootstrap_output_within_bounds", within, exact=True)
    c.decide(within, "bootstrap output truncated or killed")
    clean = c0.get("clean") is True
    c.label(checks, "bootstrap_termination_clean", clean)
    c.decide(clean, "bootstrap termination not verified clean")
    probes, terminal_ok = _probe_records(r, read, c, mode, main, cmds[1:], checks)
    complete = within and c0.get("stderr_truncated") is False and clean and all(
        not p.get(f"{s}_truncated") or (n, s) in EXPECTED_TRUNCATION for n, p in probes.items() for s in ("stdout", "stderr"))
    complete = complete and terminal_ok
    c.label(checks, "required_evidence_complete", complete)
    c.decide(complete, "required evidence truncated or a probe terminal state violates its contract")
    if main:
        c.consistent(set(probes) == set(rp.PROBES[mode]), f"probe command set {sorted(probes)} differs from the mode's probe set")
        c.label(checks, "child_exit_zero", code == 0, exact=True)
        c.decide(code == 0, "child exit code is not 0")
    else:
        c.consistent(not probes, "fault run records probe commands")
        c.label(checks, "child_failed_with_expected_code", code == FAULT_EXPECTED_EXIT[fault], exact=True)
        c.label(checks, "probe_never_started", not probes, exact=True)
        c.decide(code == FAULT_EXPECTED_EXIT[fault], "fault run did not stop with its expected exit code")
    for n, p in probes.items():
        for s in ("stdout", "stderr"):
            c.consistent(p.get(f"{s}_sha256") == _sha(read(f"files/probes/{n}.{s}.txt")),
                         f"command record {n}.{s}_sha256 does not match the raw probe file")
    br = _json(read("files/bootstrap_result.json"))
    if isinstance(br, dict) and isinstance(br.get("exit_code"), int):
        c.consistent(br["exit_code"] == code, "raw bootstrap_result exit_code differs from child_exit.code")
    return probes


def _identity(r, read, c, checks, probes):
    ident = r["identity"]
    so, se = read("files/probes/sandbox_probe.stdout.txt"), read("files/probes/sandbox_probe.stderr.txt")
    sp, att = _last_json_line(so), _attestation(se)
    c.consistent(isinstance(sp, dict) and isinstance(att, dict), "raw sandbox probe output or attestation missing")
    sp, att = sp or {}, att or {}
    for k in ("uid", "gid", "groups", "status"):
        c.consistent(ident.get(k) == sp.get(k), f"identity.{k} does not match the raw sandbox probe output")
    c.consistent(ident.get("privdrop_attestation") == att, "identity.privdrop_attestation does not match the raw attestation")
    st = ident.get("status") or {}
    uids, gids = _ids(st.get("Uid")), _ids(st.get("Gid"))
    uid, gid = ident.get("uid"), ident.get("gid")
    c.consistent(uids is not None and all(x == uid for x in uids), "identity.uid differs from the recorded /proc status Uid fields")
    c.consistent(gids is not None and all(x == gid for x in gids), "identity.gid differs from the recorded /proc status Gid fields")
    c.consistent(att.get("status") == st, "attestation status differs from the probe's status")
    nonroot = isinstance(uid, int) and not isinstance(uid, bool) and uid != 0 and uids is not None and 0 not in uids
    try:
        caps0 = all(int(st[f], 16) == 0 for f in CAP_FIELDS)
    except (KeyError, ValueError, TypeError):
        caps0 = False
    nnp, filt = st.get("NoNewPrivs") == "1", st.get("Seccomp") == "2"
    c.label(checks, "probe_uid_nonroot", nonroot)
    c.label(checks, "probe_caps_zero", caps0)
    c.label(checks, "probe_no_new_privs", nnp)
    c.label(checks, "probe_seccomp_filter", filt)
    c.decide(nonroot and isinstance(gid, int) and gid != 0, f"probe identity is root or malformed (uid={uid}, gid={gid})")
    c.decide(ident.get("groups") == [], "supplementary groups present")
    c.decide(caps0 and nnp and filt, "capabilities, no_new_privs or seccomp state not as required")
    c.decide(att.get("profile") == "probe" and att.get("fds_at_exec") == [0, 1, 2], "attestation profile/fds not as required")
    for n, p in probes.items():
        if p.get("profile") == "probe":
            c.consistent(p.get("uid") == uid, f"probe {n} ran with uid {p.get('uid')} but identity.uid is {uid}")
    sc = r["seccomp"]
    loaded = sc.get("bpf_sha256_loaded_by_sandbox_probe")
    reviewed = ((sc.get("profiles") or {}).get("probe") or {}).get("bpf_sha256")
    c.consistent(sc.get("status_field") == st.get("Seccomp"), "seccomp.status_field differs from the recorded status")
    c.consistent(loaded == att.get("seccomp_bpf_sha256"), "seccomp loaded hash differs from the raw attestation")
    c.label(checks, "seccomp_loaded_matches_reviewed_policy", loaded is not None and loaded == reviewed)
    c.decide(loaded is not None and loaded == reviewed, "loaded seccomp program is not the reviewed policy")
    fd = r["fd_hygiene"]
    closed = att.get("inherited_fds_closed") or []
    passed = (fd.get("fixture") or {}).get("passed_fds") or []
    c.consistent((fd.get("sandbox_probe_attestation") or {}).get("inherited_fds_closed") == att.get("inherited_fds_closed"),
                 "fd_hygiene differs from the raw attestation")
    fd_ok = bool(passed) and set(passed) <= set(closed) and att.get("fds_at_exec") == [0, 1, 2]
    c.label(checks, "fd_fixture_closed_before_exec", fd_ok)
    c.decide(fd_ok, "synthetic inherited descriptors not proven closed")


def _network(r, br, c, checks):
    net = r["network"]
    raw = (br or {}).get("network") or {}
    for k in ("interfaces", "ipv4_routes", "ipv6", "ipv6_status", "ipv6_reason", "ipv6_doc_probe", "tcp_listeners",
              "child_net_ns", "parent_net_ns", "cmdline"):
        c.consistent(k in net and net.get(k) == raw.get(k), f"network.{k} does not match raw bootstrap evidence")
    ns = r["namespaces"]
    c.consistent(net.get("child_net_ns") == (ns.get("child") or {}).get("net"), "network.child_net_ns differs from namespaces.child.net")
    c.consistent(net.get("parent_net_ns") == (ns.get("parent_before") or {}).get("net"), "network.parent_net_ns differs from parent ns")
    # R3 G3-B: recompute the IPv6 classification from the raw route text, proc map, socket result,
    # boot command line and documentation probe — the recorded label is not proof.
    v6 = net.get("ipv6") if isinstance(net.get("ipv6"), dict) else {}
    cmd = net.get("cmdline") if isinstance(net.get("cmdline"), str) else None
    status, reason = network_isolation.classify_ipv6(v6, cmd, net.get("ipv6_doc_probe")) if cmd is not None \
        else (network_isolation.IPV6_UNKNOWN, "boot command line missing")
    c.consistent(net.get("ipv6_status") == status, f"ipv6_status {net.get('ipv6_status')!r} but recomputed {status!r} ({reason})")
    if status != network_isolation.IPV6_UNKNOWN:
        c.consistent(net.get("ipv6_reason") == reason, "ipv6_reason differs from the recomputed classification")
    v6_ok = status in network_isolation.IPV6_PASSING
    ok = (net.get("interfaces") == ["lo"] and net.get("ipv4_routes") == [] and net.get("tcp_listeners") == [] and v6_ok)
    c.label(checks, "network_ok", ok)
    c.decide(v6_ok, f"recomputed IPv6 state {status} is not acceptance-eligible ({reason})")
    c.decide(ok, "network state is not loopback-only without routes")


def _mount_semantics(r, br, read, c, checks, mode):
    """R3 G3-B: parse the three raw child mount tables and check them against the reviewed policy."""
    br = br or {}
    raw = {}
    for name in ("child_mountinfo_inherited", "child_mountinfo_after_masking", "child_mountinfo_final"):
        b = read(f"files/{name}.txt")
        embedded = br.get(name)
        c.consistent(b is not None and isinstance(embedded, str) and b == embedded.encode(),
                     f"files/{name}.txt differs from the copy in bootstrap_result.json")
        raw[name] = b.decode("utf-8", "replace") if b is not None else None
    try:
        inh = mount_semantics.parse(raw["child_mountinfo_inherited"])
        msk = mount_semantics.parse(raw["child_mountinfo_after_masking"])
        fin = mount_semantics.parse(raw["child_mountinfo_final"])
    except mount_semantics.MountinfoSyntaxError as exc:
        c.errors.append(f"semantic verification: raw mount table malformed ({exc})")
        c.decide(False, "raw mount tables could not be parsed")
        return
    mr = br.get("mask_results")
    c.consistent(r["child_mount_table"].get("mask_results") == mr and type(r["child_mount_table"].get("mask_results")) is type(mr),
                 "child_mount_table.mask_results differs from raw bootstrap")
    # R3 audit F04: a mask result is valid only as the literal int 0 or the literal string "absent"
    c.consistent(isinstance(mr, dict) and all((type(v) is int and v == 0) or (type(v) is str and v == "absent") for v in mr.values()),
                 f"mask_results contain invalid types/values: {mr!r}")
    e_inh = mount_semantics.check_inherited(inh)
    e_msk = mount_semantics.check_after_masking(inh, msk, mr)
    e_fin, mps = mount_semantics.check_final(fin, mode)
    for e in e_inh + e_msk + e_fin:
        c.decide(False, f"mount policy: {e}")
    pr = br.get("private_root") if isinstance(br.get("private_root"), dict) else {}
    c.consistent(r["child_mount_table"].get("private_root_mountpoints") == mps, "receipt private_root_mountpoints differ from the parsed raw table")
    c.consistent(pr.get("mountpoints") == mps, "bootstrap private_root.mountpoints differ from the parsed raw table")
    c.decide(pr.get("unexpected_mounts") == [] and pr.get("missing_mounts") == [], "private root reports unexpected or missing mounts")
    view = br.get("protected_paths_root_view")
    view_ok = isinstance(view, dict) and set(mount_semantics.PROTECTED_ROOTS) <= set(view) and all(
        isinstance(v, dict) and v.get("exists") is False for v in view.values())
    c.decide(view_ok, "protected paths are not proven absent from the private root")
    c.label(checks, "no_unexpected_fuse", not e_inh)
    c.label(checks, "protected_roots_masked_ro_empty", not e_msk)
    c.label(checks, "private_root_only_expected_mounts", not e_fin)


def _ipc(r, read, c, checks):
    ipc = r["ipc"]
    raw = _json(read("files/ipc_fixture.json")) or {}
    for k in ("parent_positive_before", "parent_positive_after", "child_negative_controls", "view_socket_scan", "ipc_namespace"):
        c.consistent(ipc.get(k) == raw.get(k), f"ipc.{k} does not match raw ipc_fixture.json")
    neg = ipc.get("child_negative_controls") or {}
    neg_ok = all(neg.get(k) == v for k, v in IPC_NEGATIVE.items())
    pos = all((ipc.get(k) or {}).get("ok") is True for k in ("parent_positive_before", "parent_positive_after"))
    scan = ipc.get("view_socket_scan") or {}
    scan_ok = scan.get("complete") is True and scan.get("sockets") == []
    af = ipc.get("af_unix_in_probe_profile") or {}
    ins = ipc.get("ipc_namespace") or {}
    ns = r["namespaces"]
    c.consistent(ins.get("child") == (ns.get("child") or {}).get("ipc") and ins.get("parent") == (ns.get("parent_before") or {}).get("ipc"),
                 "ipc namespace record differs from namespaces")
    for name, val in (("ipc_fixture_pathname_socket_unreachable", neg.get("pathname_socket_connect") == "ENOENT"),
                      ("ipc_fixture_abstract_socket_unreachable", neg.get("abstract_socket_connect") == "ECONNREFUSED"),
                      ("ipc_fixture_shm_marker_unreachable", neg.get("shm_marker_open") == "ENOENT"),
                      ("view_has_no_socket_inodes", scan_ok), ("probe_af_unix_denied", bool(af) and all(v == "EPERM" for v in af.values()))):
        c.label(checks, name, val)
    c.decide(neg_ok and pos and scan_ok and bool(af) and all(v == "EPERM" for v in af.values()), "IPC isolation proof incomplete")


def _postgres(r, br, c, checks):
    pg = r["postgres_smoke"]
    raw = (br or {}).get("postgres") or {}
    for k in ("provision", "client", "teardown", "pg_cgroup_membership", "expected_identity", "postgres_processes_after_teardown"):
        c.consistent(pg.get(k) == raw.get(k), f"postgres_smoke.{k} does not match raw bootstrap evidence")
    exp = pg.get("expected_identity") or {}
    sessions = (pg.get("provision") or {}).get("sessions") or []
    boot_ok = len(sessions) >= 2 and all(isinstance(s, dict) and isinstance(s.get("bootstrap_identity"), dict) and s.get("close_rc") == 0
                                         for s in sessions)
    full = (sessions[-1] if sessions else {}).get("full_identity_after_provenance") or {}
    full_ok = bool(exp) and all(full.get(k) == exp.get(k) for k in PG_IDENTITY_KEYS)
    cl = pg.get("client") or {}
    rid = cl.get("runtime_identity") or {}
    client_ok = (cl.get("ok") is True and all(v == 0 for v in (cl.get("close_rc") or {"x": 1}).values())
                 and all(rid.get(k) == exp.get(k) for k in ("nonce", "system_identifier", "data_directory")))
    td = pg.get("teardown") or {}
    td_ok = td.get("ok") is True and pg.get("postgres_processes_after_teardown") == [] and pg.get("socket_listed_after_teardown") is False
    m = pg.get("pg_cgroup_membership") or {}
    procs = m.get("processes") or []
    cg_ok = m.get("ok") is True and bool(procs) and all(p.get("inside") is True for p in procs) and m.get("outside") == []
    c.label(checks, "pg_provisioned_with_bootstrap_identity", boot_ok and full_ok)
    c.label(checks, "pg_client_identity_roles_and_close", client_ok)
    c.label(checks, "pg_teardown_exact_identity", td.get("ok") is True)
    c.label(checks, "pg_no_process_or_listener_after_teardown", td_ok)
    c.label(checks, "pg_processes_in_run_cgroup", cg_ok)
    c.decide(boot_ok and full_ok and client_ok and td_ok and cg_ok, "DB proof incomplete or contradictory")


# --------------------------------------------------------------------------- kernel-foundation (0.5.3)

def _last_json_line(b):
    if not b:
        return None
    lines = [l for l in b.decode("utf-8", "replace").splitlines() if l.strip()]
    try:
        v = json.loads(lines[-1]) if lines else None
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _kernel_foundation(r, br, read, c, checks):
    """Recompute every kernel-foundation verdict from raw evidence: snapshot manifest, dependency
    manifest, static test manifest, the probes' own stdout, inventory digests and teardown records."""
    from empire_harness import kernel_bootstrap as kb, kernel_foundation as kf  # stdlib-only modules
    sec = r["kernel_foundation"]
    raw = (br or {}).get("kernel_foundation") or {}
    snap = _json(read("files/kernel_snapshot_manifest.json")) or {}
    try:   # R3: duplicate JSON keys in the dependency manifest are fabricated evidence, never "last wins"
        deps = json.loads(read("files/kernel_dependency_manifest.json") or b"{}", object_pairs_hook=kb._pairs_no_dupes)
    except ValueError:
        deps = {"malformed": True}
    tman = _json(read("files/kernel_test_manifest.json")) or {}
    files = snap.get("files") or {}
    tree = hashlib.sha256("".join(f"{k}\0{v.get('sha256')}\n" for k, v in sorted(files.items())).encode()).hexdigest()
    snap_ok = (set(files) == set(kf.SNAPSHOT_ALLOWLIST) and tree == snap.get("tree_sha256") == (sec.get("snapshot") or {}).get("tree_sha256")
               and not [f for f in files if f in kf.FORBIDDEN_IN_SNAPSHOT or f.startswith(".git")])
    c.consistent(snap_ok, "kernel snapshot manifest differs from the allowlist or its tree digest")
    # F02 (01B-2A-R1) + R2/R3: the kernel-deps-view/3 (direct-wheel) manifest is judged against the FIXED lock
    # shipped with the harness (exact bytes, kb.KERNEL_LOCK_SHA256) and the fixed wheelhouse identity, never
    # against versions or hashes the receipt states itself. This is structural verification of recorded
    # evidence; it does not re-read the wheelhouse and cannot by itself prove that an extraction happened.
    try:
        dep_problems = kb.dependency_manifest_problems(deps, kf.read_kernel_lock()[0])
    except kf.KernelBlocked as exc:
        dep_problems = [f"trusted dependency lock unavailable: {exc}"]
    except (KeyError, TypeError, AttributeError, ValueError) as exc:  # malformed evidence: controlled finding
        dep_problems = [f"dependency manifest malformed ({type(exc).__name__})"]
    deps_ok = not dep_problems
    dtree = kb.KERNEL_PAYLOAD_TREE_SHA256 if deps_ok else None
    c.consistent(deps_ok or r.get("overall_status") != "PASS",
                 "kernel dependency manifest does not match the fixed lock: " + "; ".join(dep_problems[:3]))
    c.consistent(sec.get("dependency_lock_sha256") == kb.KERNEL_LOCK_SHA256 or r.get("overall_status") != "PASS",
                 "kernel_foundation section is not bound to the fixed dependency lock")
    c.consistent((sec.get("dependency_wheelhouse_sha256") == kb.KERNEL_WHEELHOUSE_SHA256
                  and sec.get("dependency_source") == kb.DEPS_SOURCE_TYPE) or r.get("overall_status") != "PASS",
                 "kernel_foundation section is not bound to the fixed direct-wheel wheelhouse")
    expected = [t.get("nodeid") for t in (tman.get("tests") or [])]
    man_ok = bool(expected) and len(expected) == tman.get("count") == len(set(expected)) \
        and all(t.get("critical") is True and t.get("expected") == "passed" for t in tman.get("tests") or [])
    c.consistent(man_ok, "kernel test manifest malformed")
    probe_out = _last_json_line(read("files/probes/kernel_foundation.stdout.txt")) or {}
    kp = raw.get("kernel_probe") or {}
    for k in ("collected", "outcomes", "snapshot_tree_sha256", "dependency_tree_sha256", "dependency_lock_sha256",
              "dependency_wheelhouse_sha256", "pytest_exit", "checks"):
        c.consistent(probe_out.get(k) == kp.get(k), f"kernel probe {k} differs between raw probe output and bootstrap evidence")
    collected = probe_out.get("collected") or []
    outcomes = probe_out.get("outcomes") or {}
    pchecks = probe_out.get("checks") or {}
    snap_seen = probe_out.get("snapshot_tree_sha256") == tree and pchecks.get("kf_snapshot_manifest_verified") is True
    coll_ok = man_ok and sorted(collected) == sorted(expected)
    noskip = coll_ok and set(outcomes) == set(expected) and not [o for o in outcomes.values() if o in ("skipped", "xfailed", "xpassed")]
    passed = noskip and probe_out.get("pytest_exit") == 0 and all(o == "passed" for o in outcomes.values())
    legacy = pchecks.get("kf_legacy_init_not_imported") is True
    # F02: startup contract and -I -S -B on every Python subprocess of the mode
    st = probe_out.get("startup") or {}
    fl = st.get("flags") or {}
    want = list(kf.INTERPRETER_FLAGS)
    flags_ok = True
    for i, x in enumerate(r.get("commands") or []):
        argv = (x.get("argv") or []) if isinstance(x, dict) else []
        inner = argv[argv.index("--") + 1:] if "--" in argv else []
        if inner[1:4] != want or (i > 0 and argv[1:4] != want):
            flags_ok = False
    startup = (pchecks.get("kf_startup_trusted") is True and st.get("violations") == [] and fl.get("isolated") == 1
               and fl.get("no_site") == 1 and fl.get("dont_write_bytecode") is True and flags_ok)
    deps_seen = (deps_ok and pchecks.get("kf_dependencies_verified") is True and probe_out.get("dependency_tree_sha256") == dtree
                 and probe_out.get("dependency_lock_sha256") == kb.KERNEL_LOCK_SHA256
                 and probe_out.get("dependency_wheelhouse_sha256") == kb.KERNEL_WHEELHOUSE_SHA256)
    locations = pchecks.get("kf_import_locations_trusted") is True and (probe_out.get("import_gate") or {}).get("location_violations") == []
    # F03: dedicated trust mount
    tm = (br or {}).get("trust_mount") or {}
    ent = tm.get("entries") or []
    owned = (tm.get("uid") == 0 and tm.get("gid") == 0 and tm.get("mode") == "0o755" and tm.get("dev") is not None
             and tm.get("dev") not in (tm.get("harness_dev"), tm.get("pg_dev")) and len(ent) == 1
             and ent[0].get("source") == kf.TRUST_SOURCE and ent[0].get("fstype") == "tmpfs"
             and {"nosuid", "nodev", "noexec"} <= set(ent[0].get("options") or []))
    seal = raw.get("trust_seal") or {}
    lines = seal.get("mountinfo") or []
    sealed = (seal.get("remount_rc") == 0 and len(lines) == 1 and len(str(lines[0]).split()) > 5
              and {"ro", "nosuid", "nodev", "noexec"} <= set(str(lines[0]).split()[5].split(",")))
    controls = True
    for name, role in (("kf_trust_pg", "pg"), ("kf_trust_kernel", "kernel")):
        t = _last_json_line(read(f"files/probes/{name}.stdout.txt")) or {}
        att = t.get("attempts") or {}
        controls = controls and (t.get("ok") is True and t.get("role") == role and t.get("descriptor_readable") is True
                                 and t.get("descriptor_unchanged") is True and t.get("trust_listing_exact") is True
                                 and len(att) == 10 and all(v in ("EACCES", "EPERM", "EROFS", "EXDEV", "EBUSY") for v in att.values()))
    absent = (kf.TRUST_SOURCE.encode() not in (read("files/parent_mountinfo_after.txt") or b"")
              and (((r.get("cleanup") or {}).get("paths") or {}).get("newroot") or {}).get("removed") is True)
    inv_b = _last_json_line(read("files/probes/kf_inventory_before.stdout.txt")) or {}
    inv_a = _last_json_line(read("files/probes/kf_inventory_after.stdout.txt")) or {}
    inv_ok = bool(inv_b.get("digest")) and inv_b.get("ok") is True and inv_a.get("ok") is True
    sentinel = inv_ok and (inv_b.get("sections") or {}).get("sentinel") == (inv_a.get("sections") or {}).get("sentinel") != []
    same = inv_ok and inv_b.get("digest") == inv_a.get("digest")
    roles = inv_ok and [x[0] for x in (inv_b.get("sections") or {}).get("roles", []) if str(x[0]).startswith("kernel_")] == \
        ["kernel_migrator", "kernel_owner", "kernel_runtime"]
    inv_sec = sec.get("inventory") or {}
    c.consistent(inv_sec.get("before_digest") == inv_b.get("digest") and inv_sec.get("after_digest") == inv_a.get("digest"),
                 "kernel inventory digests differ from the raw inventory probes")
    sessions = (raw.get("provision") or {}).get("sessions") or []
    boot_ok = len(sessions) >= 2 and all(isinstance(s, dict) and isinstance(s.get("bootstrap_identity"), dict) and s.get("close_rc") == 0
                                         for s in sessions)
    desc_ok = (raw.get("descriptor") or {}).get("trusted_mode_owner") is True
    td = raw.get("teardown") or {}
    td_ok = td.get("ok") is True and raw.get("postgres_processes_after_teardown") == [] and raw.get("socket_listed_after_teardown") is False
    m = raw.get("pg_cgroup_membership") or {}
    procs = m.get("processes") or []
    cg_ok = m.get("ok") is True and bool(procs) and all(p.get("inside") is True for p in procs) and m.get("outside") == []
    counts = (sec.get("tests") or {})
    c.consistent(counts.get("collected") == len(collected), "kernel_foundation.tests.collected differs from the probe output")
    for name, derived in (("kf_provisioned_with_bootstrap_identity", boot_ok), ("kf_descriptor_trusted", desc_ok),
                          ("kf_roles_effective", roles), ("kf_snapshot_manifest_verified", snap_ok and snap_seen),
                          ("kf_tests_collected_match_manifest", coll_ok), ("kf_no_skipped_or_deselected_tests", noskip),
                          ("kf_tests_all_passed", passed), ("kf_legacy_init_not_imported", legacy),
                          ("kf_public_sentinel_unchanged", sentinel), ("kf_non_kernel_objects_unchanged", same),
                          ("pg_teardown_exact_identity", td.get("ok") is True),
                          ("pg_no_process_or_listener_after_teardown", td_ok), ("pg_processes_in_run_cgroup", cg_ok),
                          ("kf_startup_trusted", startup), ("kf_dependencies_verified", deps_seen),
                          ("kf_import_locations_trusted", locations), ("kf_trust_mount_owned_root", owned),
                          ("kf_trust_mount_sealed_ro", sealed), ("kf_trust_negative_controls", controls),
                          ("kf_trust_mount_absent_after_teardown", absent)):
        c.label(checks, name, derived)
    c.decide(all((snap_ok, snap_seen, deps_ok, coll_ok, noskip, passed, legacy, sentinel, same, roles, boot_ok, desc_ok,
                  td_ok, cg_ok, startup, deps_seen, locations, owned, sealed, controls, absent)),
             "kernel-foundation proof incomplete or contradictory")
    # 01B-2B-R2 (harness 0.5.5): trusted 68-ID manifest and snapshot contents, per-phase outcomes, fixed pytest
    # settings, import-gate order and the Q08/Q09/Q10/Q11/Q13 qualification controls -- judged against the pinned
    # references and the fixed lock, never against the receipt's own manifest
    from empire_harness import kernel_evidence
    raw_stdout = read("files/probes/kernel_foundation.stdout.txt") or b""
    try:
        po_strict = kb.strict_json(raw_stdout.decode("utf-8").strip().splitlines()[-1])
    except (ValueError, IndexError, UnicodeDecodeError):
        po_strict = None
    try:
        lock_r2 = kf.read_kernel_lock()[0]
    except kf.KernelBlocked:
        lock_r2 = None
    found, _facts = kernel_evidence.findings(sec, kp, po_strict, po_strict is not None,
                                             read("files/kernel_test_manifest.json"), snap, lock_r2, checks,
                                             version=(r.get("harness") or {}).get("version"))
    for kind, msg in found:
        (c.consistent if kind == "c" else c.decide)(False, msg)
