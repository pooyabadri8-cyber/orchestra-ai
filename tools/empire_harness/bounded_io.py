"""Bounded process execution (R2, hardened in R2-G2): streaming capture with retention caps, a hard
producer cap, and three ABSOLUTE monotonic deadlines that are computed once and never extended:

* execution deadline  = start + timeout
* termination deadline = moment of the first kill + term_grace   (set once, on the first kill)
* every wait / drain is bounded by the earlier applicable deadline

Nothing here buffers unbounded output: each stream retains at most ``cap`` bytes; reading continues
(and is discarded) up to ``hard_cap`` total bytes, after which the producer is killed. Truncation is
always reported. stdin is written non-blocking inside the same selector loop and is limited to
``STDIN_MAX`` bytes, so a child that never reads stdin cannot stall the parent.

If a descendant keeps a pipe open past the termination deadline, the pipes are closed by us, the run
is reported with ``drain_expired`` and ``clean=False`` (descendants not verified) — the call still
returns on time. A failing ``on_kill`` callback is recorded, never silently swallowed.

Termination never uses a PID that may have been reused: the ``Popen`` object is still un-reaped (its
PID is held by the kernel as ours) when we signal it, and process-group kills target a group whose
leader we have not yet reaped. Descendants that leave the session (setsid) are NOT reachable by the
group kill; containment of those is the job of the owner's cgroup/PID namespace (see resources.py and
child_bootstrap.py), and ``clean`` only certifies what this function can observe.
"""
from __future__ import annotations

import math
import os
import selectors
import signal
import subprocess
import time
from dataclasses import dataclass, field

STDIN_MAX = 1 << 20          # strictly bounded input protocol: at most 1 MiB, written non-blocking
# R3 (G2): ONE absolute budget for the whole forced-termination path — default kill, the on_kill
# callback (cgroup sweep incl. freezer polling, membership reads, pidfd signals, thaw, post-sweep
# wait), pipe drain, reap and the caller's cgroup teardown. 10 s replaces R2's 5 s drain grace
# because the sweep now lives INSIDE the same budget instead of adding its own 10-20 s windows.
TERM_BUDGET_S = 10.0
TERM_GRACE_S = TERM_BUDGET_S  # backwards-compatible name


class TerminationBudget:
    """A single monotonic absolute deadline shared by every termination/cleanup phase of one run.
    It is created once and never extended; every wait or sleep is capped by ``remaining()``."""

    def __init__(self, seconds: float, *, clock=time.monotonic, sleep=time.sleep, reason: str = ""):
        self.clock, self._sleep = clock, sleep
        self.started_at = clock()
        self.seconds = float(seconds)
        self.deadline = self.started_at + self.seconds
        self.reason = reason
        self.sweep_attempted = False
        self.sweep_result = None
        self.timeline: list = []
        self.sleeps = 0
        self.mark("budget_created", reason=reason, seconds=self.seconds)

    def remaining(self) -> float:
        return max(0.0, self.deadline - self.clock())

    def expired(self) -> bool:
        return self.clock() >= self.deadline

    def sleep(self, seconds: float) -> bool:
        """Sleep at most ``seconds`` and never past the deadline. Returns False if no time is left."""
        d = min(seconds, self.remaining())
        if d <= 0:
            return False
        self.sleeps += 1
        self._sleep(d)
        return True

    def elapsed(self) -> float:
        return self.clock() - self.started_at

    def mark(self, event: str, **kw) -> None:
        now = self.clock()  # t and remaining from ONE read; only 1 ms rounding remains
        self.timeline.append({"t": round(now - self.started_at, 3), "event": event,
                              "remaining": round(max(0.0, self.deadline - now), 3), **kw})

    def t_floor(self) -> float:
        """Time since creation rounded DOWN to 1 ms, recorded when a destructive action is initiated:
        an action initiated before the deadline can never be recorded at or after it."""
        return math.floor((self.clock() - self.started_at) * 1000) / 1000

    def authorize(self):
        """Gate for initiating ONE destructive operation: a single clock read. Returns the
        initiation time rounded DOWN to 1 ms if the shared deadline has not passed, else None. A
        caller must not initiate the operation on None. The gap between this read and the kernel
        syscall that follows cannot be closed from userspace (scheduling, blocking syscalls)."""
        now = self.clock()
        if now >= self.deadline:
            return None
        return math.floor((now - self.started_at) * 1000) / 1000

    def record(self) -> dict:
        now = self.clock()  # one clock read: elapsed and expired can never contradict each other
        return {"seconds": self.seconds, "reason": self.reason, "elapsed": round(now - self.started_at, 3),
                "expired": now >= self.deadline, "sweep_attempted": self.sweep_attempted,
                "sweep_ok": (self.sweep_result or {}).get("ok") if self.sweep_result is not None else None,
                "sleeps": self.sleeps, "timeline": list(self.timeline)}


@dataclass
class BoundedResult:
    argv: list
    exit_code: int | None
    stdout: bytes
    stderr: bytes
    stdout_total: int
    stderr_total: int
    stdout_truncated: bool
    stderr_truncated: bool
    timed_out: bool
    killed_reason: str | None
    seconds: float
    extra: dict = field(default_factory=dict)
    drain_expired: bool = False
    reaped: bool = True
    stdin_complete: bool = True
    on_kill_error: str | None = None
    budget: "TerminationBudget | None" = None

    @property
    def clean(self) -> bool:
        """True only if the child was reaped, both pipes reached EOF (no process still holds them),
        stdin was fully delivered and no kill hook failed."""
        return self.reaped and not self.drain_expired and self.stdin_complete and self.on_kill_error is None

    def summary(self) -> dict:
        return {"exit_code": self.exit_code, "stdout_total": self.stdout_total, "stderr_total": self.stderr_total,
                "stdout_truncated": self.stdout_truncated, "stderr_truncated": self.stderr_truncated,
                "timed_out": self.timed_out, "killed_reason": self.killed_reason, "seconds": self.seconds,
                "drain_expired": self.drain_expired, "reaped": self.reaped, "stdin_complete": self.stdin_complete,
                "on_kill_error": self.on_kill_error, "clean": self.clean,
                "termination_budget": self.budget.record() if self.budget is not None else None}


def run_bounded(argv, *, timeout: float, cap: int, hard_cap: int, stdin_data: bytes | None = None,
                env=None, cwd=None, pass_fds=(), preexec_fn=None, new_session: bool = False,
                stderr_cap: int | None = None, on_kill=None, term_grace: float = TERM_BUDGET_S,
                _clock=time.monotonic, _sleep=time.sleep, _selector_factory=selectors.DefaultSelector,
                _popen=subprocess.Popen) -> BoundedResult:
    """Run ``argv`` with bounded capture. On the first termination trigger ONE TerminationBudget is
    created; ``on_kill(proc, budget)`` (optional) is then called once with that same budget (e.g. to
    sweep a cgroup) and must use only its remaining time. Drain and reap share the same deadline.
    ``_clock``, ``_sleep``, ``_selector_factory`` and ``_popen`` exist only for deterministic tests."""
    if hard_cap < cap:
        raise ValueError("hard_cap must be >= cap")
    if stdin_data is not None and len(stdin_data) > STDIN_MAX:
        raise ValueError(f"stdin_data exceeds the bounded input protocol ({STDIN_MAX} bytes)")
    stderr_cap = cap if stderr_cap is None else stderr_cap
    t0 = _clock()
    exec_deadline = t0 + timeout
    proc = _popen(argv, stdin=subprocess.PIPE if stdin_data is not None else subprocess.DEVNULL,
                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=cwd,
                  pass_fds=tuple(pass_fds), preexec_fn=preexec_fn, start_new_session=new_session,
                  close_fds=True)
    bufs = {"out": bytearray(), "err": bytearray()}
    totals = {"out": 0, "err": 0}
    caps = {"out": cap, "err": stderr_cap}
    sel = _selector_factory()
    sel.register(proc.stdout, selectors.EVENT_READ, "out")
    sel.register(proc.stderr, selectors.EVENT_READ, "err")
    pending_in = memoryview(stdin_data) if stdin_data is not None else None
    if pending_in is not None:
        os.set_blocking(proc.stdin.fileno(), False)
        if len(pending_in):
            sel.register(proc.stdin, selectors.EVENT_WRITE, "in")
        else:
            proc.stdin.close()
            pending_in = None
    state = {"killed_reason": None, "term_deadline": None, "on_kill_error": None, "budget": None}
    timed_out = False
    stdin_complete = stdin_data is None

    def close_stdin():
        nonlocal pending_in
        if pending_in is not None:
            try:
                sel.unregister(proc.stdin)
            except (KeyError, ValueError):
                pass
            try:
                proc.stdin.close()
            except OSError:
                pass
            pending_in = None

    def kill(reason):
        if state["killed_reason"] is not None:
            return  # deadlines are never reset by a second kill
        state["killed_reason"] = reason
        budget = TerminationBudget(term_grace, clock=_clock, sleep=_sleep, reason=reason)
        state["budget"] = budget
        state["term_deadline"] = budget.deadline  # the one and only termination deadline
        close_stdin()
        if on_kill is not None:
            budget.mark("on_kill_start")
            try:
                on_kill(proc, budget)
            except Exception as exc:  # noqa: BLE001 - recorded; the default kill below still runs
                state["on_kill_error"] = f"{type(exc).__name__}: {exc}"[:500]
            budget.mark("on_kill_end", error=state["on_kill_error"])
        if proc.returncode is None:
            try:
                if new_session:
                    os.killpg(proc.pid, signal.SIGKILL)  # group led by our un-reaped child
                else:
                    proc.kill()
            except ProcessLookupError:
                pass

    def active_deadline():
        return state["term_deadline"] if state["term_deadline"] is not None else exec_deadline

    drain_expired = False
    while sel.get_map():
        now = _clock()
        if state["term_deadline"] is None and now >= exec_deadline:
            timed_out = True
            kill("deadline")
            continue
        if state["term_deadline"] is not None and now >= state["term_deadline"]:
            drain_expired = True  # a descendant still holds a pipe: stop draining, never extend
            state["budget"].mark("drain_expired")
            break
        remaining = active_deadline() - now
        for key, _ in sel.select(timeout=max(0.0, min(remaining, 1.0))):
            name = key.data
            if name == "in":
                try:
                    n = os.write(key.fd, pending_in[:65536])
                except BlockingIOError:
                    continue
                except (BrokenPipeError, OSError):
                    close_stdin()
                    continue
                pending_in = pending_in[n:]
                if not len(pending_in):
                    stdin_complete = True
                    close_stdin()
                continue
            chunk = os.read(key.fd, 65536)
            if not chunk:
                sel.unregister(key.fileobj)
                continue
            totals[name] += len(chunk)
            room = caps[name] - len(bufs[name])
            if room > 0:
                bufs[name] += chunk[:room]
            if totals["out"] + totals["err"] > hard_cap:
                kill("output hard cap exceeded")
    close_stdin()
    for key in list(sel.get_map().values()):
        sel.unregister(key.fileobj)
    sel.close()
    for f in (proc.stdout, proc.stderr):
        try:
            f.close()
        except OSError:
            pass
    # bounded reap: never an unbounded wait
    reaped = _bounded_wait(proc, active_deadline(), _clock)
    if not reaped and state["killed_reason"] is None:
        timed_out = True
        kill("deadline")
        reaped = _bounded_wait(proc, state["term_deadline"], _clock)
    if state["budget"] is not None:
        state["budget"].mark("reap", reaped=reaped, drain_expired=drain_expired)
    # No group kill after the leader is reaped: a reaped PGID number must never be targeted again.
    return BoundedResult(argv=list(argv), exit_code=proc.returncode if reaped else None,
                         stdout=bytes(bufs["out"]), stderr=bytes(bufs["err"]),
                         stdout_total=totals["out"], stderr_total=totals["err"],
                         stdout_truncated=totals["out"] > len(bufs["out"]), stderr_truncated=totals["err"] > len(bufs["err"]),
                         timed_out=timed_out, killed_reason=state["killed_reason"], seconds=round(_clock() - t0, 3),
                         extra={"pid": proc.pid}, drain_expired=drain_expired, reaped=reaped,
                         stdin_complete=stdin_complete, on_kill_error=state["on_kill_error"], budget=state["budget"])


def _bounded_wait(proc, deadline: float, clock) -> bool:
    while True:
        if proc.poll() is not None:
            return True
        left = deadline - clock()
        if left <= 0:
            return False
        try:
            proc.wait(timeout=min(left, 0.2))
            return True
        except subprocess.TimeoutExpired:
            continue
