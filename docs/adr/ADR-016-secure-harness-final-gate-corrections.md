# ADR-016 — Secure execution harness: final gate corrections (Stage 01B-1-R2)

- Status: **Proposed** (Stage 01B-1-R2; awaiting independent Chief System Architect review)
- Amends: ADR-014 and ADR-015. Both stay in force except where this ADR replaces a decision.
- Scope: `tools/empire_harness/` and `docs/` only.
- Harness version: 0.3.0. Receipt schema: 3. Schemas 1 and 2 are historical: they are integrity-checked and never acceptance-eligible.

## Context

The independent review of v0.2.0 found three gaps:

- **G1:** the decisions from `configure()` and `calibrate()` were made only after the workload had run.
- **G2:** the drain deadline in `bounded_io` could be extended, waits were unbounded, and `on_kill` errors were swallowed. In the cgroup sweep, unknown membership read as empty, and PIDs were signalled even when the freezer never reached FROZEN.
- **G3:** both verifiers trusted the positive check labels. A copy of a receipt changed to UID 0 and a 1 TiB memory limit, with every hash recomputed, was accepted by both.

## Decisions

### G1 — Qualification before any workload

- **Gate.** `resources.qualify()` runs before `unshare` is started. For a PostgreSQL run, that means before any database exists. Any input that is unknown, malformed, missing or false fails closed.
- **What the gate checks:**
  - **Authorization:** an explicit authorization record (`common.RUNNER_AUTHORIZATION`, from the Chairman's authorization and the Chief Architect's conditional permission). The current runner must match the authorized runner signature (PID 1 is `/process_api --firecracker-init`). Being able to write cgroup files is not, on its own, treated as authorization.
  - **Ownership:** the cgroup set is complete, was created by this run, is owned by our euid, and still has the same (dev, inode) as at creation.
  - **Controller mapping:** for each controller, base = v1 mount + the launcher's own cgroup path.
  - **No outside writes:** nothing was written outside the owned set. `_w` refuses such writes, and every write is logged.
  - **Effective limits:** the effective limits equal the requested ones exactly.
  - **Swap:** swap is bounded. Either memsw equals memory, or the runner independently shows `SwapTotal 0` with no active swap device.
  - **Ancestors:** no ancestor cgroup imposes a lower limit.
  - **Calibration:** kernel enforcement is proven by calibration, for the main run only.
- **Calibration is contained.** Each calibration workload runs in a sub-cgroup under **all five** controllers, freezer included. Membership is verified inside the child before the calibration code runs; a partial attachment raises and nothing is exec'ed. Each workload is finite, has a 30 s deadline, and its sub-cgroups are swept identity-safely and removed. Any sub-cgroup left over fails the calibration.
- **Fault-only runs** skip calibration only after checks 1–7 pass. The skip is recorded in the qualification record.
- **When the gate fails:**
  - a structured `resource_qualification_failure.json` is written, with its `.sha256`, recording `workload_started=false` and `database_provisioning_started=false` (it is not a receipt);
  - only owned objects are torn down;
  - the result is `RESOURCE_CONTAINMENT_BLOCKED` (exit 4).
- **Workload attachment.** The workload attaches to its cgroups in `preexec_fn` and verifies `/proc/self/cgroup`. A partial attachment aborts before exec.

### G2 — Strict termination and identity-safe cleanup

- **`bounded_io` deadlines:**
  - Absolute monotonic deadlines: execution = start + timeout; termination = first kill + 5 s. They are set once and never reset; a second kill changes nothing.
  - If a descendant keeps a pipe open, the pipes are closed when the termination deadline passes, and the result carries `drain_expired=true` and `clean=false`.
  - Every wait is bounded. A child that cannot be reaped gives `reaped=false` and `exit_code=None`.
- **`bounded_io` input and hooks:**
  - stdin follows a bounded protocol: at most 1 MiB, written non-blocking inside the selector loop.
  - `on_kill` errors are recorded in `on_kill_error`.
  - `clean` = reaped, both pipes reached EOF, stdin delivered, and no hook error.
- **Cleanup protocol (`CgroupSet`):**
  1. **Membership is strict.** It covers every descendant sub-cgroup, and any read error raises `CgroupStateError`. Unknown is never treated as empty.
  2. **Freeze first.** `kill_all` freezes the set and waits, bounded, for FROZEN. If FROZEN is not reached, nothing is signalled.
  3. **Stable membership.** Membership is read twice. It must be stable, and identical across all five controllers.
  4. **Identity-safe signalling.** For each member: `pidfd_open` first, then confirm through `/proc/<pid>/cgroup` that the process is in the owned freezer cgroup, then `pidfd_send_signal`. A PID whose identity cannot be confirmed is never signalled.
  5. **Failure handling.** Any failure gives `ok=false` and `operator_intervention_required=true`. There is no retry and no blanket kill.
- **Teardown.** `destroy` removes only the directories this run created, deepest sub-cgroups first. The kernel refuses `rmdir` on a populated cgroup.
- **Receipt checks.** New checks are `bootstrap_termination_clean` and `required_evidence_complete`: no truncated stdout or stderr anywhere, except the flood probe's deliberate truncation. A probe only counts as OK if it terminated cleanly.
- **Process trees.** A descendant that leaves its session is not reachable by the group kill. It is contained by the PID namespace (PID 1 exit) and the cgroup sweep, and `bounded_io` never reports such a case as clean.

### G3 — Semantic receipt verification

- **Two implementations.** Both verifiers now recompute the decisive facts from recorded values and raw evidence: `receipt_semantics.py` (producer side) and an independent re-statement inside `independent_verifier.py`, which still imports nothing from the harness.
- **What is recomputed and compared:**
  - **Identity:** UID, GID, groups, capabilities, NoNewPrivs and Seccomp from the receipt, compared with the raw sandbox probe output and its privilege-drop attestation.
  - **Resources:** the requested envelope against policy; effective limits against requested; the qualification record; calibration's raw observations; teardown. All are compared with raw `resources.json`.
  - **Namespaces:** each id must carry the prefix of its own kind.
  - **Mount tables:** parent and child mount-table hashes are compared with the raw tables.
  - **Other sections:** network routes and interfaces, IPC controls, cleanup, command records against probe files, exit codes, and the PostgreSQL DB proof against raw `bootstrap_result.json`.
- **Two kinds of rule.** Consistency rules apply to every receipt; a violation means the evidence is invalid. Decisive rules must additionally hold for PASS and FAILED_CLOSED_AS_EXPECTED. A truthful FAIL receipt is valid evidence of a failure.
- **Producer side.** The launcher runs the same semantic validation when it finalizes a receipt. A contradiction turns the run into FAIL.
- **Limit.** This detects contradictions. It cannot detect a total, self-consistent fabrication of every unsigned file; hashes are not authentication.

## Consequences

- The Architect's reproduction (UID 0, 1 TiB, and both together, all hashes recomputed) is now rejected by both verifiers, as are the negative cases in `tests/test_semantic_receipts.py`.
- Runner authorization status: cgroup v1 children beneath the launcher's own cgroups, on the authorized dedicated microVM. This is not a platform-delegated cgroup v2 subtree.
- Stage 01B-2 remains LOCKED. The harness is not a hostile-agent sandbox, and no durability claim is made.
