"""Aggregate resource containment (R2) with Linux cgroup v1, the only cgroup controllers available on
this runner (the cgroup2 mount carries no controllers; recorded by preflight).

Model: for each controller (memory, pids, cpu, cpuacct, freezer) the launcher creates ONE uniquely
named child cgroup directly beneath the cgroup the launcher itself is already in. No existing cgroup
file is ever written: only files of the newly created child. The workload (``unshare`` and therefore
everything below it) is attached in ``preexec_fn`` before ``exec``, i.e. before any probe can fork.
Teardown freezes the child, SIGKILLs the frozen members (frozen tasks cannot exit, so their PIDs
cannot be reused mid-sweep), thaws, waits until empty and removes only the child directories.

Limitation (stated in ADR-015): this is not an explicitly platform-delegated cgroup v2 subtree.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

from empire_harness import mount_isolation
from empire_harness import receipt_policy as rp

CONTROLLERS = ("memory", "pids", "cpu", "cpuacct", "freezer")
CG_ROOT = "/sys/fs/cgroup"


class ResourceBlocked(RuntimeError):
    """Required aggregate controls are unavailable -> RESOURCE_CONTAINMENT_BLOCKED."""


def current_cgroup(ctrl: str, text: str | None = None) -> str | None:
    if text is None:
        with open("/proc/self/cgroup") as fh:
            text = fh.read()
    for line in text.splitlines():
        parts = line.split(":", 2)
        if len(parts) == 3 and ctrl in parts[1].split(","):
            return parts[2]
    return None


def controller_mounts(mounts) -> dict:
    """controller -> mountpoint for cgroup v1 hierarchies (one controller per hierarchy here)."""
    out = {}
    for m in mounts:
        if m.fstype == "cgroup":
            for opt in m.super_opts:
                if opt in CONTROLLERS:
                    out[opt] = m.mountpoint
    return out


def feasibility(mountinfo_text: str | None = None, cgroup_text: str | None = None) -> dict:
    """Read-only check that every required controller is mounted (v1) and that the launcher's
    current cgroup directory exists and is writable by us. Never creates anything."""
    mi = mountinfo_text if mountinfo_text is not None else mount_isolation.read_mountinfo_text()
    mounts = mount_isolation.parse_mountinfo(mi)
    cmap = controller_mounts(mounts)
    v2_controllers = None
    for m in mounts:
        if m.fstype == "cgroup2":
            try:
                with open(os.path.join(m.mountpoint, "cgroup.controllers")) as fh:
                    v2_controllers = fh.read().split()
            except OSError:
                v2_controllers = []
    rep = {"controllers": {}, "cgroup2_controllers": v2_controllers, "ok": True, "missing": []}
    for c in CONTROLLERS:
        cur = current_cgroup(c, cgroup_text)
        mp = cmap.get(c)
        base = os.path.join(mp, cur.lstrip("/")) if mp and cur else None
        ok = bool(base) and os.path.isdir(base) and os.access(base, os.W_OK)
        rep["controllers"][c] = {"mount": mp, "current": cur, "base": base, "ok": ok}
        if not ok:
            rep["ok"] = False
            rep["missing"].append(c)
    return rep


class CgroupStateError(RuntimeError):
    """Membership/state of an owned cgroup could not be read or is inconsistent (never treated as empty)."""


class CgroupSet:
    def __init__(self, tag: str, feas: dict):
        if not feas.get("ok"):
            raise ResourceBlocked(f"controllers unavailable: {feas.get('missing')}")
        if "/" in tag or tag in ("", ".", ".."):
            raise ValueError("bad cgroup tag")
        self.tag = tag
        self.dirs = {c: os.path.join(feas["controllers"][c]["base"], tag) for c in CONTROLLERS}
        self.created: dict[str, str] = {}
        self.ownership: dict[str, dict] = {}
        self.write_log: list[str] = []
        self.sweep_attempts = 0      # R3 G2: at most one identity-safe sweep per set
        self.last_sweep: dict | None = None
        self.bases = {c: feas["controllers"][c]["base"] for c in CONTROLLERS}
        self.mounts = {c: feas["controllers"][c].get("mount") for c in CONTROLLERS}

    # -- lifecycle ------------------------------------------------------------------------------
    def create(self) -> None:
        for c, d in self.dirs.items():
            os.mkdir(d, 0o755)  # fails if it exists: never adopt a foreign cgroup
            self.created[c] = d
            st = os.stat(d)
            self.ownership[c] = {"path": d, "st_uid": st.st_uid, "st_dev": st.st_dev, "st_ino": st.st_ino,
                                 "created_by_this_run": True}

    @property
    def complete(self) -> bool:
        return set(self.created) == set(CONTROLLERS)

    def _w(self, c: str, f: str, v) -> None:
        if c not in self.created or "/" in f:
            raise CgroupStateError(f"refusing write outside the owned set: {c}/{f}")
        path = os.path.join(self.dirs[c], f)
        self.write_log.append(path)
        with open(path, "w") as fh:
            fh.write(str(v))

    def _r(self, c: str, f: str) -> str:
        with open(os.path.join(self.dirs[c], f)) as fh:
            return fh.read().strip()

    def configure(self, *, memory: int, pids: int, cpu_quota_us: int, cpu_period_us: int) -> dict:
        self._w("memory", "memory.limit_in_bytes", memory)
        memsw = None
        if os.path.exists(os.path.join(self.dirs["memory"], "memory.memsw.limit_in_bytes")):
            self._w("memory", "memory.memsw.limit_in_bytes", memory)  # memory+swap == memory: no extra swap
            memsw = int(self._r("memory", "memory.memsw.limit_in_bytes"))
        self._w("memory", "memory.oom_control", 0)  # OOM killer enabled inside the child only
        self._w("pids", "pids.max", pids)
        self._w("cpu", "cpu.cfs_period_us", cpu_period_us)
        self._w("cpu", "cpu.cfs_quota_us", cpu_quota_us)
        eff = {
            "memory.limit_in_bytes": int(self._r("memory", "memory.limit_in_bytes")),
            "memory.memsw.limit_in_bytes": memsw,
            "pids.max": self._r("pids", "pids.max"),
            "cpu.cfs_period_us": int(self._r("cpu", "cpu.cfs_period_us")),
            "cpu.cfs_quota_us": int(self._r("cpu", "cpu.cfs_quota_us")),
            "freezer.state": self._r("freezer", "freezer.state"),
        }
        eff["matches_requested"] = (eff["memory.limit_in_bytes"] == memory and eff["pids.max"] == str(pids)
                                    and eff["cpu.cfs_quota_us"] == cpu_quota_us and eff["cpu.cfs_period_us"] == cpu_period_us
                                    and (memsw is None or memsw == memory))
        return eff

    def attach_current_process(self) -> None:
        """Called in preexec_fn of the workload (before exec): attach to every controller, then
        verify from /proc/self/cgroup that the attachment is complete. A partial attachment raises,
        so the workload is never exec'ed outside its envelope."""
        pid = str(os.getpid())
        for c in CONTROLLERS:
            with open(os.path.join(self.dirs[c], "cgroup.procs"), "w") as fh:
                fh.write(pid)
        verify_self_membership(self.tag)

    # -- membership (strict) --------------------------------------------------------------------
    def membership(self, created_only: bool = False) -> dict:
        """controller -> {cgroup_dir: [pids]} including every descendant sub-cgroup. Any read or parse
        error raises CgroupStateError: unknown membership is never reported as empty."""
        out: dict = {}
        for c in CONTROLLERS:
            if c not in self.created:
                if created_only:
                    continue
                raise CgroupStateError(f"controller {c} was never created (incomplete creation)")
            per: dict = {}
            for d in _walk_dirs(self.dirs[c]):
                try:
                    with open(os.path.join(d, "cgroup.procs")) as fh:
                        raw = fh.read()
                    per[d] = sorted(int(x) for x in raw.split())
                except (OSError, ValueError) as exc:
                    raise CgroupStateError(f"cannot read membership of {d}: {exc}") from exc
            out[c] = per
        return out

    def procs(self) -> set[int]:
        m = self.membership()
        return {p for per in m.values() for pids in per.values() for p in pids}

    def subgroups(self) -> list[str]:
        return [d for c in self.created if os.path.exists(self.created[c])
                for d in _walk_dirs(self.created[c]) if d != self.created[c]]

    def stats(self) -> dict:
        def safe(c, f):
            try:
                return self._r(c, f)
            except OSError as exc:
                return f"unavailable({exc.errno})"
        return {
            "memory.max_usage_in_bytes": safe("memory", "memory.max_usage_in_bytes"),
            "memory.memsw.max_usage_in_bytes": safe("memory", "memory.memsw.max_usage_in_bytes"),
            "memory.failcnt": safe("memory", "memory.failcnt"),
            "memory.oom_control": safe("memory", "memory.oom_control").replace("\n", "; "),
            "pids.current": safe("pids", "pids.current"),
            "pids.events": safe("pids", "pids.events"),
            "cpuacct.usage_ns": safe("cpuacct", "cpuacct.usage"),
            "cpu.stat": safe("cpu", "cpu.stat").replace("\n", "; "),
        }

    # -- identity-safe termination ---------------------------------------------------------------
    def kill_all(self, budget) -> dict:
        """Identity-safe sweep of THIS set only, inside the run's ONE shared TerminationBudget
        (bounded_io.TerminationBudget). At most one sweep is ever attempted per CgroupSet: a second
        call is REFUSED (timeline event ``sweep_refused_already_attempted``), sends nothing and returns
        a skip record. Protocol (receipt v5 contract, docs/specs/receipt-v5-contract.md):
        1. write FROZEN to the owned freezer cgroup (``freeze_initiated``), then poll for FROZEN, each
           sleep capped by the remaining budget (``freeze`` records the observed state). If FROZEN is
           not observed: signal nothing.
        2. read the full membership twice; it must be readable, stable and consistent across all
           controllers (a frozen task can neither exit nor fork, so its PID cannot be reused).
        3. for every member, only while the deadline has not passed: pidfd_open(pid) FIRST, confirm via
           /proc/<pid>/cgroup that the process is in this set's freezer cgroup, then
           pidfd_send_signal(SIGKILL), re-checking the shared deadline after the pidfd, after the identity
           check and at the submission boundary (_signal_verified). ``member_outcomes`` records one
           outcome per member; ``last_signal_attempt_t`` is the last AUTHORISED submission boundary.
           A PID whose identity cannot be confirmed is never signalled.
        4. thaw (MANDATORY whenever FROZEN was written, even after the deadline) and poll, within the
           same budget, until verifiably empty.
        Any failure or expired budget -> ok False and operator_intervention_required True."""
        if budget is None:
            raise ValueError("kill_all requires the run's shared TerminationBudget")
        if self.sweep_attempts:
            budget.mark("sweep_refused_already_attempted")
            return {"executed": False, "reason": "already_attempted", "ok": None}
        self.sweep_attempts += 1
        budget.sweep_attempted = True
        rep = {"executed": True, "protocol": "freeze+verify+pidfd", "attempt": self.sweep_attempts,
               "freeze_initiated": False, "freeze_state": None, "frozen": False, "members": None, "killed": [],
               "skipped_unverified": [], "member_outcomes": [], "last_signal_attempt_t": None, "thawed": None,
               "remaining": None,
               "ok": False, "errors": [], "budget_remaining_at_start": round(budget.remaining(), 3)}
        budget.mark("sweep_start")
        try:
            if budget.expired():
                raise CgroupStateError("termination budget already expired before the sweep")
            self._w("freezer", "freezer.state", "FROZEN")
            rep["freeze_initiated"] = True
            budget.mark("freeze_initiated")
            state = None
            while True:
                state = self._r("freezer", "freezer.state")
                if state == "FROZEN" or not budget.sleep(0.05):
                    break
            rep["freeze_state"] = state
            rep["frozen"] = state == "FROZEN"
            budget.mark("freeze", state=state)
            if not rep["frozen"]:
                rep["errors"].append(f"freezer did not reach FROZEN within the shared budget (state={state}); nothing signalled")
            else:
                m1, m2 = self.membership(), self.membership()
                if m1 != m2:
                    raise CgroupStateError("membership changed while frozen")
                rep["members"] = sorted(_consistent_members(m1))
                # every member gets exactly one recorded outcome; after the deadline each member is
                # deadline-denied at check point (1) without any pidfd, identity or signal work
                for pid in rep["members"]:
                    out = _signal_verified(pid, self.tag, budget)
                    if not isinstance(out, SignalOutcome):
                        raise CgroupStateError(f"unclassified signal outcome for PID {pid}")
                    t = out.submit_t if out.kind in ("submitted", "submit_failed") else out.decision_t
                    rep["member_outcomes"].append({"pid": pid, "outcome": out.kind, "t": t})
                    if out.kind == "submitted":
                        rep["killed"].append(pid)
                        rep["last_signal_attempt_t"] = out.submit_t
                    else:
                        rep["skipped_unverified"].append({"pid": pid, "reason": str(out)})
                        if out.kind == "submit_failed":
                            rep["last_signal_attempt_t"] = out.submit_t
                denied = sum(1 for m in rep["member_outcomes"] if m["outcome"] == "deadline_denied")
                if denied:
                    rep["errors"].append(f"shared deadline reached during signalling: {denied} member(s) not signalled")
                budget.mark("signals", killed=len(rep["killed"]), skipped=len(rep["skipped_unverified"]))
        except (OSError, CgroupStateError) as exc:
            rep["errors"].append(f"{type(exc).__name__}: {exc}")
        finally:
            # Thaw is MANDATORY whenever FROZEN was written (freeze_initiated), even if polling failed
            # or the shared deadline has already passed: it is not destructive, and leaving tasks
            # frozen would wedge them (and the reaping parent) indefinitely. One bounded write.
            if rep["freeze_initiated"]:
                try:
                    self._w("freezer", "freezer.state", "THAWED")
                    rep["thawed"] = True
                except OSError as exc:
                    rep["thawed"] = False
                    rep["errors"].append(f"thaw failed: {exc}")
                budget.mark("thaw", ok=rep["thawed"])
        try:
            while True:
                left = self.procs()
                if not left or not budget.sleep(0.05):
                    break
            rep["remaining"] = sorted(left)
        except CgroupStateError as exc:
            rep["errors"].append(f"post-sweep membership unknown: {exc}")
            rep["remaining"] = None
        if rep["remaining"]:
            rep["errors"].append("members remain when the shared budget ended")
        # a sweep with any deadline-denied member is never successful, even if membership later empties
        rep["ok"] = (rep["frozen"] is True and rep["thawed"] is True and rep["remaining"] == [] and not rep["errors"]
                     and all(m["outcome"] != "deadline_denied" for m in rep["member_outcomes"]))
        rep["operator_intervention_required"] = not rep["ok"]
        rep["budget_remaining_at_end"] = round(budget.remaining(), 3)
        budget.mark("sweep_end", ok=rep["ok"])
        self.last_sweep = rep
        budget.sweep_result = rep
        return rep

    def destroy(self, budget) -> dict:
        """Remove ONLY the directories this run created (deepest sub-cgroups first), inside the SAME
        shared budget. Every mandatory v5 field is initialised up front, so every exit path (early
        preservation included) reports the same complete record. If membership is non-empty the
        identity-safe sweep may run only if no sweep was attempted yet (a later attempt is refused by
        kill_all and recorded); unknown or still non-empty membership -> nothing is removed. The
        deadline is checked before every rmdir attempt and retry. Never a blanket kill."""
        if budget is None:
            raise ValueError("destroy requires the run's shared TerminationBudget")
        rep: dict = {"attempted": True, "removed": {c: False for c in CONTROLLERS}, "subgroups_removed": [],
                     "remaining_dirs": [], "remaining_dirs_known": True, "vanished_dirs": [], "complete_creation": self.complete,
                     "nonempty_before": None, "sweep_attempts_before": self.sweep_attempts, "rmdir_attempts": 0,
                     "last_rmdir_attempt_t": None, "removal_stopped_by_deadline": False, "errors": []}
        budget.mark("destroy_start")

        def members():
            m = self.membership(created_only=True)
            return sorted({p for per in m.values() for pids in per.values() for p in pids})
        try:
            rep["nonempty_before"] = members()
        except CgroupStateError as exc:
            rep["errors"].append(f"membership unknown: {exc}")
        if rep["nonempty_before"] is None:
            rep["kill"] = {"executed": False, "reason": "membership_unknown", "ok": None}
            rep["errors"].append("membership unknown; nothing signalled or removed; cgroups left in place")
            return self._finish(rep, budget, verified_empty=False)
        if rep["nonempty_before"]:
            if self.sweep_attempts:
                # never a second sweep: the refusal is recorded in the shared timeline, nothing is sent
                budget.mark("sweep_refused_already_attempted")
                rep["kill"] = {"executed": False, "reason": "already_attempted", "ok": None}
            elif not self.complete:
                rep["kill"] = {"executed": False, "reason": "set_incomplete", "ok": None}
            else:
                rep["kill"] = self.kill_all(budget)
            try:
                rep["members_after_sweep"] = members()
            except CgroupStateError as exc:
                rep["members_after_sweep"] = None
                rep["errors"].append(f"membership unknown after sweep: {exc}")
            if rep["members_after_sweep"] != []:
                rep["errors"].append("cgroups not verifiably empty; nothing removed; left in place")
                return self._finish(rep, budget, verified_empty=False)
        # No destructive cleanup operation is ever INITIATED after the shared deadline: the budget is
        # checked before every rmdir attempt and every retry (_rmdir_retry).
        if budget.expired():
            rep["errors"].append("shared budget expired before cgroup removal began; nothing removed")
            rep["removal_stopped_by_deadline"] = True
            return self._finish(rep, budget, verified_empty=True)
        stopped = False
        for c, d in self.created.items():
            try:
                subs = sorted(_walk_dirs(d), key=lambda p: -p.count("/"))
            except CgroupStateError as exc:
                rep["errors"].append(str(exc))
                continue
            for sub in subs:
                if sub == d:
                    continue
                outcome = _rmdir_retry(sub, budget, rep)
                if outcome == "removed":
                    rep["subgroups_removed"].append(sub)
                elif outcome == "gone-before-attempt":
                    rep["vanished_dirs"].append(sub)
                    rep["errors"].append(f"sub-cgroup vanished before any removal attempt: {sub}")
                else:
                    rep["errors"].append(f"sub-cgroup not removed ({outcome}): {sub}")
                if outcome == "expired":
                    stopped = True
                    break
            if stopped:
                break
        if not stopped:
            for c, d in self.created.items():
                outcome = _rmdir_retry(d, budget, rep)
                rep["removed"][c] = outcome == "removed"
                if outcome == "gone-before-attempt":
                    rep["vanished_dirs"].append(d)
                if outcome != "removed":
                    rep["errors"].append(f"{c} cgroup not removed ({outcome})")
                if outcome == "expired":
                    stopped = True
                    break
        rep["removal_stopped_by_deadline"] = stopped
        return self._finish(rep, budget, verified_empty=True)

    def _finish(self, rep: dict, budget, *, verified_empty: bool) -> dict:
        """Single exit of destroy(): enumerate what really remains, derive ok from the complete record
        (never from one flag) and close the destroy interval in the shared timeline."""
        try:
            rep["remaining_dirs"] = sorted(set(d for d in self.created.values() if os.path.exists(d)) | set(self.subgroups()))
        except CgroupStateError as exc:
            rep["remaining_dirs"] = sorted(d for d in self.created.values() if os.path.exists(d))
            rep["remaining_dirs_known"] = False
            rep["errors"].append(f"remaining directories unknown: {exc}")
        now = budget.clock()  # one read: the expired flag and remaining time cannot disagree
        expired = now >= budget.deadline
        rep["budget"] = {"remaining_at_end": round(max(0.0, budget.deadline - now), 3), "expired": expired}
        rep["vanished_dirs"] = sorted(set(rep["vanished_dirs"]))
        rep["ok"] = (self.complete is True and all(rep["removed"][c] is True for c in CONTROLLERS) and verified_empty
                     and rep["remaining_dirs"] == [] and rep["remaining_dirs_known"] is True and not rep["errors"]
                     and rep["vanished_dirs"] == []
                     and rep["removal_stopped_by_deadline"] is False and not expired)
        rep["operator_intervention_required"] = not rep["ok"]
        budget.mark("destroy_end", ok=rep["ok"], preserved=bool(rep["remaining_dirs"]) or not rep["remaining_dirs_known"],
                    expired=expired)
        return rep


def _rmdir_retry(path: str, budget, rep: dict) -> str:
    """rmdir of a cgroup directory is refused by the kernel (EBUSY) while it has members, so this
    can never remove a populated cgroup. The shared budget is checked BEFORE every attempt (the first
    included) and before every retry; no attempt is initiated once it has expired. Each attempt is
    counted in rep["rmdir_attempts"] and its initiation time (rounded down) is kept in
    rep["last_rmdir_attempt_t"]. Returns "removed", "expired" or "gone-before-attempt"."""
    attempts = 0
    while True:
        if not os.path.exists(path):
            return "removed" if attempts else "gone-before-attempt"
        t = budget.authorize()  # one clock read: the recorded time and the permission cannot disagree
        if t is None:
            return "expired"
        attempts += 1
        rep["rmdir_attempts"] += 1
        rep["last_rmdir_attempt_t"] = t
        try:
            os.rmdir(path)
        except OSError:
            if not budget.sleep(0.05):
                return "removed" if not os.path.exists(path) else "expired"


def _walk_dirs(top: str) -> list[str]:
    out = []
    for root, dirs, _files in os.walk(top, onerror=_raise):
        out.append(root)
    return out


def _raise(exc):
    raise CgroupStateError(f"cannot list cgroup directory: {exc}")


def _consistent_members(m: dict) -> set[int]:
    """Union of members, required to be identical across controllers (every task is attached to all
    five at creation; a difference means partial attachment or foreign interference)."""
    sets = {c: {p for pids in per.values() for p in pids} for c, per in m.items()}
    union = set().union(*sets.values()) if sets else set()
    bad = {c: sorted(union - s) for c, s in sets.items() if s != union}
    if bad:
        raise CgroupStateError(f"inconsistent membership across controllers: {bad}")
    return union


def _cgroup_lines(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        parts = line.split(":", 2)
        if len(parts) == 3:
            for c in parts[1].split(","):
                if c in CONTROLLERS:
                    out[c] = parts[2]
    return out


def in_set(cgroup_text: str, tag: str, controllers=CONTROLLERS) -> bool:
    """True if, for every listed controller, the process's cgroup path contains ``tag`` as exactly
    one path segment (the run's cgroup itself or one of its sub-cgroups)."""
    m = _cgroup_lines(cgroup_text)
    return all(c in m and m[c].strip("/").split("/").count(tag) == 1 for c in controllers)


def _read_text(path: str) -> str:
    with open(path) as fh:
        return fh.read()


def verify_self_membership(tag: str, controllers=CONTROLLERS) -> None:
    with open("/proc/self/cgroup") as fh:
        text = fh.read()
    if not in_set(text, tag, controllers):
        raise CgroupStateError(f"partial cgroup attachment: {_cgroup_lines(text)}")


class SignalOutcome(str):
    """Result of processing ONE frozen member. The string value keeps the historical outcome text
    ("killed", "gone", "identity unreadable", ...); ``kind`` classifies it for the receipt:
      submitted       - the signal submission was authorised and pidfd_send_signal returned;
      submit_failed   - authorised and attempted, but the kernel reported the process gone;
      identity_denied - no submission: pidfd or identity could not be established;
      deadline_denied - no submission: the shared deadline had passed at a check point.
    ``submit_t`` is the authorised submission boundary (rounded down, < deadline) for the first two
    kinds and None otherwise; ``decision_t`` is when the outcome was decided (rounded down)."""

    KINDS = ("submitted", "submit_failed", "identity_denied", "deadline_denied")

    def __new__(cls, text: str, kind: str, submit_t, decision_t):
        if kind not in cls.KINDS:
            raise ValueError(f"unknown signal outcome kind {kind!r}")
        obj = super().__new__(cls, text)
        obj.kind, obj.submit_t, obj.decision_t = kind, submit_t, decision_t
        return obj


def _signal_verified(pid: int, tag: str, budget, *, _pidfd_open=None, _send=None, _read_cgroup=None) -> SignalOutcome:
    """pidfd FIRST, identity check second, signal through the pidfd third, all inside the run's ONE
    shared TerminationBudget. The deadline is checked (1) before any work on the member, (2) after
    pidfd acquisition, (3) after identity verification and (4) immediately before the submission,
    where the single-read ``budget.authorize()`` also yields the recorded submission time. A delayed
    pidfd or identity step can therefore never authorise a signal after the deadline. The pidfd is
    closed on every path. Limitation: the instant between the final clock read and the kernel's
    handling of pidfd_send_signal cannot be made atomic from userspace."""
    if budget is None:
        raise ValueError("_signal_verified requires the run's shared TerminationBudget")

    def denied(text, kind="identity_denied"):
        return SignalOutcome(text, kind, None, budget.t_floor())
    if budget.authorize() is None:                       # (1) before processing the member
        return denied("deadline_denied", "deadline_denied")
    pidfd_open = _pidfd_open or getattr(os, "pidfd_open", None)
    send = _send or getattr(signal, "pidfd_send_signal", None)
    if pidfd_open is None or send is None:
        return denied("pidfd unsupported")
    try:
        fd = pidfd_open(pid)
    except ProcessLookupError:
        return denied("gone")
    except OSError as exc:
        return denied(f"pidfd_open failed ({exc.errno})")
    try:
        if budget.authorize() is None:                   # (2) after pidfd acquisition
            return denied("deadline_denied", "deadline_denied")
        try:
            text = _read_cgroup(pid) if _read_cgroup else _read_text(f"/proc/{pid}/cgroup")
        except OSError:
            return denied("identity unreadable")
        if not in_set(text, tag, ("freezer",)):
            return denied("not in owned cgroup (foreign or reused PID)")
        if budget.authorize() is None:                   # (3) after identity verification
            return denied("deadline_denied", "deadline_denied")
        t = budget.authorize()                           # (4) the submission boundary itself
        if t is None:
            return denied("deadline_denied", "deadline_denied")
        try:
            send(fd, signal.SIGKILL)
        except ProcessLookupError:
            return SignalOutcome("gone_at_submit", "submit_failed", t, budget.t_floor())
        except OSError as exc:
            return SignalOutcome(f"send failed ({exc.errno})", "submit_failed", t, budget.t_floor())
        return SignalOutcome("killed", "submitted", t, budget.t_floor())
    finally:
        os.close(fd)


# ------------------------------------------------------------------------------- calibration

_PIDS_CODE = ("import subprocess\nps=[];n=0\nfor i in range(8):\n try:\n  ps.append(subprocess.Popen(['/usr/bin/sleep','5']));n+=1\n"
              " except OSError as e:\n  print('fork_refused_after',n,'errno',e.errno);break\nprint('started',n)\n"
              "[p.kill() for p in ps];[p.wait() for p in ps]")
_MEM_CODE = "b=bytearray(160<<20)\nfor i in range(0,len(b),4096): b[i]=1\nprint('allocated_without_limit')"
_CPU_CODE = "import time\nt=time.time()\nwhile time.time()-t<1.0: pass"
CALIB_TIMEOUT_S = 30.0


def _calib_set(cgs: "CgroupSet", name: str) -> "CgroupSet":
    """A sub-cgroup of the run's set under ALL five controllers (incl. freezer), so a calibration
    workload is always inside the full envelope and can be swept identity-safely."""
    sub = CgroupSet(f"calib-{name}", {"ok": True, "controllers": {c: {"base": cgs.dirs[c]} for c in CONTROLLERS}})
    sub.create()
    return sub


def calibrate(cgs: CgroupSet, uid: int, gid: int, *, timeout_s: float = CALIB_TIMEOUT_S,
              python_flags: tuple = ("-I", "-B")) -> dict:
    """Finite, contained kernel-enforcement calibration in tiny sub-cgroups of THIS run's cgroups:
    pids.max=4 against 8 sleeps; memory 64 MiB against one 160 MiB allocation (expected OOM kill of
    that single process); cpu quota 20% against a 1 s busy loop. Runs as the test uid. Membership in
    all five controllers is verified inside the child BEFORE the calibration code executes; a
    partial attachment, timeout, unreadable result or leftover sub-cgroup makes ``ok`` False."""
    from empire_harness import bounded_io  # local import: bounded_io has no dependency on this module
    res: dict = {"timeout_s": timeout_s, "errors": []}
    budgets: dict = {}

    def sweep(sub, budget):
        rep = sub.kill_all(budget)
        if not rep.get("ok"):
            raise CgroupStateError(f"calibration sweep failed: {rep.get('errors')}")

    def run(sub: CgroupSet, settings: dict, code: str) -> tuple:
        for (c, f), v in settings.items():
            sub._w(c, f, v)

        def pre():
            sub.attach_current_process()  # attaches to all five and verifies; raises on partial attachment
            os.setgroups([])
            os.setresgid(gid, gid, gid)
            os.setresuid(uid, uid, uid)
        r = bounded_io.run_bounded([sys.executable, *python_flags, "-c", code], timeout=timeout_s, cap=4096, hard_cap=65536,
                                   env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, cwd="/", preexec_fn=pre,
                                   on_kill=lambda _p, budget: sweep(sub, budget))
        budgets[sub.tag] = r.budget  # the run's one termination budget, if it was killed
        return r, sub

    def rd(sub, c, f):
        return sub._r(c, f)

    subs = []
    try:
        sub = _calib_set(cgs, "pids"); subs.append(sub)
        r, _ = run(sub, {("pids", "pids.max"): 4}, _PIDS_CODE)
        out = r.stdout.decode(errors="replace").strip()
        ev = rd(sub, "pids", "pids.events")
        res["pids"] = {"limit": 4, "stdout": out, "pids.events": ev, "run": r.summary(),
                       "enforced": r.clean and not r.timed_out and "fork_refused_after" in out and ev != "max 0"}
        sub = _calib_set(cgs, "mem"); subs.append(sub)
        r, _ = run(sub, {("memory", "memory.limit_in_bytes"): 64 << 20, ("memory", "memory.memsw.limit_in_bytes"): 64 << 20}, _MEM_CODE)
        oom = rd(sub, "memory", "memory.oom_control")
        res["memory"] = {"limit_bytes": 64 << 20, "attempted_bytes": 160 << 20, "exit_code": r.exit_code,
                         "max_usage_in_bytes": int(rd(sub, "memory", "memory.max_usage_in_bytes")),
                         "oom_control": oom.replace("\n", "; "), "run": r.summary(),
                         "enforced": (r.clean and not r.timed_out and r.exit_code == -signal.SIGKILL and "oom_kill 1" in oom
                                      and b"allocated_without_limit" not in r.stdout)}
        sub = _calib_set(cgs, "cpu"); subs.append(sub)
        r, _ = run(sub, {("cpu", "cpu.cfs_period_us"): 100000, ("cpu", "cpu.cfs_quota_us"): 20000}, _CPU_CODE)
        used = int(rd(sub, "cpuacct", "cpuacct.usage")) / 1e9
        stat_txt = rd(sub, "cpu", "cpu.stat")
        res["cpu"] = {"quota_fraction": 0.2, "wall_s": r.seconds, "cpu_s": round(used, 3), "cpu.stat": stat_txt.replace("\n", "; "),
                      "run": r.summary(), "enforced": r.clean and not r.timed_out and used < 0.5 * r.seconds and "nr_throttled 0" not in stat_txt}
    except (OSError, ValueError, CgroupStateError, subprocess.SubprocessError) as exc:
        res["errors"].append(f"{type(exc).__name__}: {exc}")
    cleanup = []
    for sub in subs:
        b = budgets.get(sub.tag) or bounded_io.TerminationBudget(bounded_io.TERM_BUDGET_S, reason="calibration teardown")
        d = sub.destroy(b)
        cleanup.append({"tag": sub.tag, "ok": d.get("ok"), "errors": d.get("errors")})
    res["subgroup_cleanup"] = cleanup
    try:
        leftover = cgs.subgroups()
    except CgroupStateError as exc:
        leftover = [f"unknown: {exc}"]
    res["leftover_subgroups"] = leftover
    res["ok"] = (not res["errors"] and not leftover and all(c["ok"] for c in cleanup)
                 and all(isinstance(res.get(k), dict) and res[k].get("enforced") is True for k in ("pids", "memory", "cpu")))
    return res


# ------------------------------------------------------------------------- qualification (G1)

def _int(v):
    if isinstance(v, bool):
        raise ValueError("bool is not a number")
    return int(str(v).strip())


def ancestor_limits(cgs: CgroupSet) -> dict:
    """Read (never write) the limits of the base cgroup and every ancestor up to the hierarchy root."""
    files = {"memory": ("memory.limit_in_bytes", "memory.memsw.limit_in_bytes"), "pids": ("pids.max",),
             "cpu": ("cpu.cfs_quota_us", "cpu.cfs_period_us")}
    out = {}
    for c, names in files.items():
        root, d = cgs.mounts.get(c), os.path.normpath(cgs.bases[c])
        if not root or not (d == os.path.normpath(root) or d.startswith(os.path.normpath(root) + "/")):
            raise ValueError(f"controller {c}: base {d} is not under its mount {root}")
        chain = []
        while True:
            entry = {"dir": d}
            for n in names:
                try:
                    entry[n] = _read_text(os.path.join(d, n)).strip()
                except OSError:
                    entry[n] = None
            chain.append(entry)
            if d == os.path.normpath(root):
                break
            d = os.path.dirname(d)
        out[c] = chain
    return out


def qualify(cgs: CgroupSet, effective: dict, requested: dict, calibration: dict | None, *, fault: str | None,
            authorization: dict, runner_cmdline: bytes | None = None, meminfo: str | None = None,
            swaps: str | None = None, ancestors: dict | None = None, euid: int | None = None,
            cgroup_text: str | None = None, pre_calibration: bool = False) -> dict:
    """Decide, BEFORE any workload is started, whether the effective aggregate envelope is qualified.
    Unknown, malformed, missing or false inputs fail closed. Returns a structured decision."""
    rep: dict = {"decided_before_launch": True, "checks": {}, "reasons": [], "requested": requested}
    chk = rep["checks"]

    def fail(name, why):
        chk[name] = False
        rep["reasons"].append(f"{name}: {why}")

    # 1. authorization: explicit record + runner signature (writable files alone are not authorization)
    try:
        if runner_cmdline is None:
            with open("/proc/1/cmdline", "rb") as fh:
                runner_cmdline = fh.read()
        cmd = runner_cmdline
        argv = [a.decode("utf-8", "replace") for a in cmd.split(b"\0") if a]
        sig = (authorization or {}).get("runner_signature") or {}
        ok = bool(sig) and bool(argv) and argv[0] == sig.get("pid1_argv0") and sig.get("pid1_flag") in argv[1:]
        rep["runner"] = {"pid1_argv0": argv[0] if argv else None, "signature_matched": ok}
        chk["authorization_runner_signature"] = ok
        if not ok:
            rep["reasons"].append("authorization_runner_signature: runner does not match the authorized runner")
    except OSError as exc:
        fail("authorization_runner_signature", exc)
    rep["authorization"] = authorization
    # 2. ownership: complete, freshly created by this run, owned by our euid, unchanged inode
    try:
        me = os.geteuid() if euid is None else euid
        own_ok = cgs.complete
        for c, info in cgs.ownership.items():
            st = os.stat(info["path"])
            own_ok = own_ok and info["created_by_this_run"] and st.st_uid == me == info["st_uid"] \
                and (st.st_dev, st.st_ino) == (info["st_dev"], info["st_ino"]) \
                and os.path.dirname(info["path"]) == os.path.normpath(cgs.bases[c])
        chk["ownership_fresh_and_owned"] = bool(own_ok)
        if not own_ok:
            rep["reasons"].append("ownership_fresh_and_owned: incomplete, foreign or replaced cgroup directory")
    except OSError as exc:
        fail("ownership_fresh_and_owned", exc)
    # 2b. controller mapping: each controller on its own v1 mount, base == mount + launcher's own cgroup path
    try:
        mapping = {}
        for c in CONTROLLERS:
            cur, mp = current_cgroup(c, cgroup_text), cgs.mounts.get(c)
            expect = os.path.normpath(os.path.join(mp, cur.lstrip("/"))) if (mp and cur) else None
            mapping[c] = {"mount": mp, "launcher_cgroup": cur, "base": cgs.bases[c],
                          "ok": expect is not None and expect == os.path.normpath(cgs.bases[c])}
        rep["controller_mapping"] = mapping
        chk["controller_mapping"] = all(m["ok"] for m in mapping.values())
        if not chk["controller_mapping"]:
            rep["reasons"].append(f"controller_mapping: {mapping}")
    except (OSError, AttributeError) as exc:
        fail("controller_mapping", exc)
    # 3. no writes outside the owned set
    outside = [p for p in cgs.write_log if not any(p.startswith(d + "/") for d in cgs.created.values())]
    chk["no_writes_outside_owned_set"] = not outside
    if outside:
        rep["reasons"].append(f"no_writes_outside_owned_set: {outside}")
    rep["writes"] = list(cgs.write_log)
    # 4. effective limits == requested (exact, numeric)
    try:
        mem = _int(requested["memory_bytes"])
        eff_ok = (_int(effective["memory.limit_in_bytes"]) == mem and str(effective["pids.max"]).strip() == str(_int(requested["pids"]))
                  and _int(effective["cpu.cfs_quota_us"]) == _int(requested["cpu_quota_us"])
                  and _int(effective["cpu.cfs_period_us"]) == _int(requested["cpu_period_us"])
                  and effective.get("matches_requested") is True)
        chk["effective_limits_match_requested"] = eff_ok
        if not eff_ok:
            rep["reasons"].append(f"effective_limits_match_requested: {effective}")
    except (KeyError, TypeError, ValueError) as exc:
        fail("effective_limits_match_requested", f"malformed/missing: {exc}")
        mem = None
    # 5. swap bounded: memsw == memory, or independently measured no usable swap
    try:
        mi = meminfo if meminfo is not None else _read_text("/proc/meminfo")
        sw = swaps if swaps is not None else _read_text("/proc/swaps")
        swap_total = next(int(l.split()[1]) for l in mi.splitlines() if l.startswith("SwapTotal:"))
        active = [l for l in sw.splitlines()[1:] if l.strip()]
        memsw = effective.get("memory.memsw.limit_in_bytes")
        accounted = memsw is not None and mem is not None and _int(memsw) == mem
        rep["swap"] = {"memsw_limit_equals_memory": accounted, "SwapTotal_kB": swap_total, "active_swap_devices": len(active)}
        chk["swap_bounded"] = accounted or (swap_total == 0 and not active)
        if not chk["swap_bounded"]:
            rep["reasons"].append("swap_bounded: swap accounting unverified and swap present")
    except (OSError, StopIteration, ValueError, TypeError) as exc:
        fail("swap_bounded", exc)
    # 6. ancestors: no ancestor imposes a LOWER limit (then the requested envelope would not be the effective one)
    try:
        anc = ancestors if ancestors is not None else ancestor_limits(cgs)
        rep["ancestors"] = anc
        low = []
        for e in anc.get("memory", []):
            v = e.get("memory.limit_in_bytes")
            if v is None or _int(v) < mem:
                low.append(("memory", e.get("dir"), v))
        for e in anc.get("pids", []):
            v = e.get("pids.max")
            if v not in (None, "", "max") and _int(v) < _int(requested["pids"]):
                low.append(("pids", e.get("dir"), v))
        for e in anc.get("cpu", []):
            q, per = e.get("cpu.cfs_quota_us"), e.get("cpu.cfs_period_us")
            if q not in (None, "-1") and per and _int(q) / _int(per) < _int(requested["cpu_quota_us"]) / _int(requested["cpu_period_us"]):
                low.append(("cpu", e.get("dir"), q))
        chk["ancestor_limits_not_lower"] = bool(anc.get("memory")) and not low
        if not chk["ancestor_limits_not_lower"]:
            rep["reasons"].append(f"ancestor_limits_not_lower: {low or 'ancestor chain unreadable'}")
    except (KeyError, TypeError, ValueError) as exc:
        fail("ancestor_limits_not_lower", exc)
    # 7. calibration (main runs) — fault-only runs may skip it ONLY after 1-6 passed
    if pre_calibration:
        rep["stage"] = "pre-calibration envelope check"
    elif fault is None:
        cal_ok = isinstance(calibration, dict) and calibration.get("ok") is True and all(
            isinstance(calibration.get(k), dict) and calibration[k].get("enforced") is True for k in ("pids", "memory", "cpu"))
        chk["calibration_enforced"] = cal_ok
        if not cal_ok:
            rep["reasons"].append(f"calibration_enforced: {None if calibration is None else {k: calibration.get(k) for k in ('ok', 'errors', 'leftover_subgroups')}}")
    else:
        prior = set(chk) == set(rp.QUALIFICATION_COMMON) and all(v is True for v in chk.values())
        chk["calibration_skipped_for_fixed_fault_after_envelope_verified"] = prior
        rep["calibration_skip"] = {"fault": fault, "allowed": prior,
                                   "reason": "fixed pre-probe negative case; envelope verified before skipping" if prior
                                   else "envelope not verified; skip not permitted"}
    expected = set(rp.QUALIFICATION_COMMON) if pre_calibration else set(rp.qualification_keys(fault))
    rep["expected_checks"] = sorted(expected)
    rep["ok"] = set(chk) == expected and all(chk[k] is True for k in expected)
    return rep
