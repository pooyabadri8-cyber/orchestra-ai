# Receipt v5 — termination and cleanup contract

- Harness version **0.4.2** (schema-5 receipts from 0.4.1 and 0.4.2 are verified under one identical rule set), receipt `schema_version` **5** (literal integer).
- Historical schemas: **1, 2, 3, 4**. They are integrity-checked only and are never acceptance-eligible.
- Machine-readable form: `docs/specs/receipt-v5-contract.json`.
- The tests carry an identical copy in `tools/empire_harness/tests/contract_v5.py`, because the sandbox snapshot holds only `*.py` files. A test checks that the two copies are equal.
- Decision record: ADR-017, section "R3 formal contract closure".

The acceptance standard is that an acceptance-eligible receipt represents a structurally valid, internally consistent, policy-compliant execution history. Cryptographic integrity is necessary but not sufficient.

## 1. Versioning

| Rule | Producer verifier (`evidence.py`) | Independent verifier |
|---|---|---|
| `schema_version` is a literal `int`. `True`, `5.0`, `"5"` and `null` are invalid, and `True` is **not** v1. | `receipt_policy.schema_kind` | `assess()` (`sv.__class__ is int`) |
| v5 must be produced by harness `0.4.1` or `0.4.2`, both judged by one identical rule set. A v4 receipt cannot be promoted by editing `schema_version`. | `validate_receipt` (`receipt_policy.V5_PRODUCER_VERSIONS`) | `assess()` (`PRODUCER_VERSIONS`) |
| v1–v4: full integrity check (sidecar, inventory, manifest hashes, SHA256SUMS). Never acceptance. | launcher exit **41** if integrity holds, **40** otherwise | exit **3** if integrity holds, **1** otherwise |
| Any other version, including a future one (6), is unsupported and invalid. | exit 40 | exit 1 |

The v5 mandatory fields (sections 4 and 5) make version-only promotion fail on its own. Archived v4 evidence is never rewritten.

## 2. Termination budget (INV-01, INV-02)

There is exactly one `TerminationBudget` per run:
- **Killed run:** created at the first kill trigger inside `run_bounded`.
- **Normal exit:** created once when teardown starts.

It is never recreated, extended or reset. The bootstrap command record's `termination_budget` is the same object's record. On a normal exit it is `null`; on a killed run its timeline is a prefix (through `reap`) of the final timeline.

`termination = {budget, sweep_attempts, sweeps_during_run}`.

The budget record has exactly these keys:

| Key | Rule |
|---|---|
| `seconds` | Must equal 10.0. |
| `reason` | `teardown after normal exit` on a normal exit. On a killed run, `deadline` or `output hard cap exceeded`, equal to the bootstrap `killed_reason`. |
| `elapsed` | Finite and ≥ 0. |
| `expired` | Literal bool, recomputed from `elapsed`. `elapsed` and `expired` come from **one** clock read. |
| `sweep_attempted` | Equals `sweep_attempts == 1`. |
| `sweep_ok` | The executed sweep's `ok`, or `null`. |
| `sleeps` | An integer ≥ 0. |
| `timeline` | See section 3. |

## 3. Timeline events (event schemas)

Every event has exactly `t`, `event` and `remaining`, plus the payload below. No other key is allowed, and unknown events are invalid.

- `t` and `remaining` come from **one** clock read and are rounded to 1 ms.
- `t` is finite, ≥ 0, non-decreasing (exactly) and ≤ `elapsed` + 0.002.
- `remaining = max(0, seconds − t)` ± 0.002.

| Event | Payload (literal types) | Meaning |
|---|---|---|
| `budget_created` | `reason` (budget reason), `seconds` (number) | First event, at t = 0, exactly once. The payload equals the containing record. |
| `on_kill_start` / `on_kill_end` | — / `error` (str or null) | The kill-callback interval. `error` equals the bootstrap `on_kill_error`. |
| `sweep_start` | — | A sweep attempt begins (at most one per run). |
| `freeze_initiated` | — | **New in v5.** `FROZEN` was written successfully. |
| `freeze` | `state` ∈ {FROZEN, FREEZING, THAWED} | The freezer state observed after polling. It is absent if polling itself failed. |
| `signals` | `killed`, `skipped` (non-negative ints) | Membership was read while FROZEN. The counts equal the sweep record. |
| `thaw` | `ok` (bool) | Mandatory after `freeze_initiated` (see section 7). |
| `sweep_end` | `ok` (bool) | Equals the sweep record's `ok`. |
| `sweep_refused_already_attempted` | — | Destroy found members after the callback sweep. Nothing is sent. |
| `drain_expired` | — | Draining was stopped at the deadline. It is present exactly when `reap.drain_expired` is true. |
| `reap` | `reaped`, `drain_expired` (bool) | Equal to the bootstrap record. |
| `destroy_start` / `destroy_end` | — / `ok`, `preserved`, `expired` (bool) | The destroy interval. It is the last interval, and no event follows `destroy_end`. |

### 3.1 State transitions

The grammar is written as letters: B=`budget_created`, K/k=`on_kill_start`/`on_kill_end`, S/s=`sweep_start`/`sweep_end`, I=`freeze_initiated`, F=`freeze`, G=`signals`, T=`thaw`, R=`sweep_refused_already_attempted`, X=`drain_expired`, P=`reap`, D/d=`destroy_start`/`destroy_end`.

```
Sweep       := S ( I ( F G? )? T )? s
normal exit := B D Sweep? d            (the only sweep may run inside destroy)
killed run  := B K Sweep k X? P D R? d  (the only sweep runs inside the kill callback)
```

Payload-level transition rules:
- `G` requires `F.state == FROZEN`.
- A sweep inside destroy requires `sweep_attempts_before = 0`, complete creation and a non-empty `nonempty_before`.
- `R` appears exactly when `destroy.kill.reason == "already_attempted"`.

The producer verifier implements this as an explicit transition table (`receipt_semantics.TRANSITIONS`). The independent verifier implements it as a recursive-descent parser (`independent_verifier._Grammar`). A test compares both, over more than 5,000 generated sequences, with the regular expressions in the JSON contract, which act as an independent oracle.

### 3.2 Paths A–K

Every path below is produced by the real runtime code in `tests/contract_scenarios.py`:

| Path | History | Example sequence | Valid as |
|---|---|---|---|
| A | normal exit, verified empty, removal | `BDd` | acceptance (PASS) |
| B | normal exit, members left: sweep inside destroy | `BDSIFGTsd` | valid failure |
| C/F | forced termination, freeze, verified signal, thaw | `BKSIFGTskPDd` | valid failure |
| D | `FROZEN` write fails: no freeze, no signal, no thaw | `BKSskXPDRd` | valid failure |
| E | `FROZEN` written, polling fails: no `F`, mandatory thaw | `BKSITskXPDRd` | valid failure |
| E/H | `FREEZING` until the deadline: thaw after expiry | `BDSIFTsd` | valid failure |
| G | thaw write fails (`thaw.ok = false`) | `BKSIFGTskPDd` | valid failure |
| H | budget expired before removal: nothing removed | `BDd` | valid failure |
| I | membership unknown: no signal, no removal | `BDd` | valid failure |
| J | partial cleanup: a deadline stop preserves the rest | `BDd` | valid failure |
| K | duplicate sweep refused | `…PDRd` | valid failure |

## 4. Sweep records (INV-03 to INV-06)

**Executed sweep.** The exact keys are `executed` (true), `protocol`, `attempt` (int 1), `freeze_initiated`, `freeze_state`, `frozen`, `members`, `killed`, `skipped_unverified`, `member_outcomes`, `last_signal_attempt_t`, `thawed`, `remaining`, `ok`, `errors`, `operator_intervention_required`, `budget_remaining_at_start` and `budget_remaining_at_end`.

Rules:
- `frozen == (freeze_state == "FROZEN")`, and `freeze_state` is set only after `freeze_initiated`.
- `thawed` is `null` exactly when there was no freeze initiation. Otherwise it is a bool.
- `members` is read only while frozen.
- `killed` and the skipped PIDs are distinct members.
- `member_outcomes` classifies **every** frozen member exactly once, in processing order: `{pid, outcome, t}` with `outcome` ∈ {`submitted`, `submit_failed`, `identity_denied`, `deadline_denied`} (section 4.1).
- `killed` is exactly the `submitted` PIDs; `skipped_unverified` is exactly the others, in order, with reason `deadline_denied` exactly for deadline-denied members.
- `last_signal_attempt_t` is the `t` of the **last authorised submission boundary** (`submitted` or `submit_failed`), else `null`. It is strictly below `seconds` (no tolerance).
- `ok` is recomputed as `frozen ∧ thawed ∧ remaining == [] ∧ errors == [] ∧ no deadline_denied member`, and `operator_intervention_required = ¬ok`. A deadline-caused incomplete sweep is never successful, even if membership empties afterwards.

### 4.1 Signal submission boundary (harness 0.4.2)

`_signal_verified(pid, tag, budget)` receives the run's ONE shared `TerminationBudget` (never a replacement, never reset) and checks the deadline at four points:
1. before any work on the member;
2. after pidfd acquisition;
3. after identity verification;
4. immediately before `pidfd_send_signal`, through `budget.authorize()`, a single clock read that both permits the submission and yields its recorded time (rounded down, so always < `seconds`).

On denial nothing is submitted, the pidfd is closed (on every path) and the member is recorded `deadline_denied` with its decision time (≥ `seconds`). After the first denial every later member is denied at point 1, without any pidfd, identity or signal work. Thaw remains mandatory; no second sweep is attempted.

| Outcome | Meaning | `t` |
|---|---|---|
| `submitted` | authorised and `pidfd_send_signal` returned | the authorised boundary, < `seconds`, within [`freeze.t` − 0.002, `signals.t`] |
| `submit_failed` | authorised and attempted; the kernel reported the process gone, or the send failed | the boundary, < `seconds` |
| `identity_denied` | no submission: pidfd or owned-cgroup identity not established | decision time |
| `deadline_denied` | no submission: the deadline had passed at a check point | decision time, ≥ `seconds` |

Limitation: the interval between the final clock read and the kernel's handling of the submission cannot be made atomic from user space, and a blocking submission is not interruptible. A submission authorised before the deadline may return after it; it is then recorded as `submitted` with its pre-deadline boundary, and the `signals` event shows when it returned.

**Skipped record.** The exact keys are `{executed: false, reason, ok: null}`. A skip never counts as a sweep and never satisfies successful sweep evidence. Valid reasons:
- `resources.sweep`: `not_needed_verified_empty`, `membership_unknown` or `set_incomplete`;
- `destroy.kill`: `membership_unknown`, `set_incomplete` or `already_attempted`.

**Cross-checks.**
- The number of `sweep_start` events equals the number of `sweep_end` events, which equals `sweep_attempts` ∈ {0, 1}.
- A killed run requires `sweeps_during_run = sweep_attempts = 1`, and the raw `sweeps_during_run[0]` is identical (type-aware) to `resources.sweep`.
- A sweep in destroy means `destroy.kill` is identical to `resources.sweep`.

## 4.2 Ownership binding (harness 0.4.2)

Syntactically valid paths, a common basename, or agreement between the receipt and raw `resources.json` do not establish ownership. Both verifiers reconstruct the run's own controller→directory map from evidence other than the claimed map:

| Element | Source | Cross-check |
|---|---|---|
| tag | `"empire-harness-" + run_id` (the launcher's naming, `CgroupSet(f"empire-harness-{run_id}")`) | raw `resources.json` `cgroup_tag`; raw `unshare_command.json` `stdin_config.cgroup_tag` (the tag handed to the in-sandbox bootstrap) |
| hierarchy | the unique cgroup v1 mount in `files/parent_mountinfo_before.txt` whose super options name the controller (root `/`) | qualification `mount`; feasibility `mount` |
| launcher cgroup | `qualification.controller_mapping[c].launcher_cgroup` | raw `feasibility.controllers[c].current` (recorded earlier); canonical absolute path |
| base | hierarchy + launcher cgroup | qualification `base`; feasibility `base` |
| expected directory | base + `/` + tag | must equal `cgroup_dirs[c]` exactly (type-aware), for exactly the five controllers |
| writes | — | every `qualification.writes` entry lies directly inside an expected directory |
| kernel view | raw `files/probes/resource_probe.stdout.txt` `cgroup` (the workload's own `/proc/self/cgroup`), when the probe ran | equals `membership_from_probe` and launcher cgroup + `/` + tag per controller |

`remaining_dirs`, `subgroups_removed` and `vanished_dirs` are judged against the reconstructed map, never the claimed one. Missing or contradictory binding evidence makes the receipt invalid. Verification is read-only: no path or PID from a receipt is ever accessed, signalled or modified. A complete, self-consistent fabrication of the mount table, qualification, feasibility, probe output and run identity together is not detectable (hashes give integrity, not authenticity).

## 5. Destroy record (INV-07 to INV-14)

**Required fields** for a completed destroy attempt:

| Field | Type and rule |
|---|---|
| `attempted` | Literal true in a receipt. |
| `removed` | Keys exactly memory, pids, cpu, cpuacct, freezer, with literal bools. |
| `subgroups_removed` | Unique owned paths strictly below a controller directory. |
| `remaining_dirs` | Sorted, unique, owned paths (ownership comes from `resources.cgroup_dirs`). |
| `remaining_dirs_known` | Bool. False when enumeration failed (uncertainty is explicit). |
| `vanished_dirs` | Sorted owned paths that disappeared before any removal attempt. |
| `complete_creation` | Bool. With known directory state it is **derivable**: true exactly when every controller is removed, remaining or vanished. |
| `nonempty_before` | `null` (unknown) or a sorted unique PID list, equal to `members_left_before_sweep`. |
| `sweep_attempts_before` | Equals `sweeps_during_run`. |
| `rmdir_attempts` | An int ≥ the number of removed controllers plus removed sub-cgroups. |
| `last_rmdir_attempt_t` | Present exactly when an attempt was made. Taken from the single-read `budget.authorize()` that permitted the attempt: rounded down, strictly below `seconds`, inside the destroy interval. |
| `removal_stopped_by_deadline` | Bool. True implies verified-empty membership, an error and an expired destroy budget. Verified-empty membership with directories remaining implies true. |
| `errors` | A list of strings. |
| `budget` | `{remaining_at_end, expired}`. Expired implies a remaining time of 0. It equals `destroy_end.remaining` (± 0.002) and `destroy_end.expired`. The expiry flag must agree with the time of `destroy_end`. If the destroy budget is expired, the shared budget, recorded later, is expired too. |
| `ok`, `operator_intervention_required` | Recomputed. `operator_intervention_required = ¬ok`. |

**Conditional fields.**
- `kill` is present exactly when `nonempty_before` is null or non-empty.
- `members_after_sweep` (null or a PID list) is present exactly when `nonempty_before` is non-empty.
- If membership is not verified empty, nothing may be removed: `rmdir_attempts = 0` and no `removed` value is true.

**Not attempted** (a blocked run, where no cgroup was created; it is not a receipt): `{attempted: false, reason: "no_cgroup_created", ok: null, operator_intervention_required: false}`. Cleanup evidence is never fabricated as successful.

**Derived success (INV-14).** All of these must hold:
- complete creation;
- all five controllers removed;
- membership verified empty (`nonempty_before == []` or `members_after_sweep == []`);
- `remaining_dirs == []` and known;
- `vanished_dirs == []`;
- `errors == []`;
- no deadline stop;
- destroy budget not expired;
- sufficient `rmdir_attempts`;
- a timeline consistent with the grammar.

`destroy_end.ok` must equal this result, and `destroy_end.preserved` must equal `remaining_dirs ≠ [] ∨ ¬remaining_dirs_known`.

Every v5 success therefore records `remaining_dirs = []`, `removal_stopped_by_deadline = false` and `operator_intervention_required = false`.

## 6. Cross-layer consistency (INV-15) and fail-closed (INV-16)

- **Type-aware raw comparison.** These receipt sections are compared, type-aware, with raw `files/resources.json`: `termination`, `destroy`, `sweep`, `members_left_before_sweep`, `cgroup_dirs`, `usage_at_end`, `effective_limits`, `requested`, `calibration` and `qualification`. `True ≠ 1` and `1 ≠ 1.0`.
- **Unknown membership is explicit.** `members_left_before_sweep` is null exactly when `usage_at_end` records a `membership_error`.
- **Dependent results are recomputed.** `cleanup.cgroups_removed`, `cleanup.ok`, `checks.cgroup_empty_and_removed`, `overall_status` and acceptance eligibility are all derived from the recomputed result.
- **Fail-closed.** Malformed, incomplete, contradictory or unsupported evidence never produces an acceptance-eligible result. Both verifiers catch every exception and return a controlled failure: invalid JSON, invalid UTF-8, duplicate keys, deep nesting and wrong types at any node are all tested.

## 7. Time tolerance and the mandatory thaw exception

- **Value tolerance.** Value comparisons between separately read times allow **0.002 s**. That covers 1 ms rounding on each side, plus the separate reads of the destroy record versus its `destroy_end` event, and of the record's `elapsed` versus the last event.
- **No tolerance on order or destructive actions.** Event order uses no tolerance. Destructive initiations (signal, rmdir) are recorded rounded down and must be strictly before the deadline, so the tolerance never authorises a destructive action after expiry.
- **Thaw exception.** After `freeze_initiated`, a thaw is written even if polling failed or the deadline has passed. It is non-destructive (it sends nothing and removes nothing), and skipping it would leave tasks frozen indefinitely. It is a single bounded write.
- **No hard guarantee for a single blocking syscall.** One blocking kernel syscall cannot be pre-empted from user space. The budget is checked before every wait, retry and destructive action.

## 8. Valid failure versus invalid evidence

A **valid failed history** is internally consistent with this contract, for example a sweep that failed, a refused duplicate sweep, a partial cleanup, or unknown membership. It verifies as valid evidence (launcher exit 0, independent exit 0) with `acceptance_eligible = false`.

**Invalid evidence** contains a contradiction and is rejected: launcher exit 40, independent exit 1.

**Residual.** A forger who edits a *failed* history to claim *less* knowledge can produce another coherent failed history that no other recorded evidence refutes. Examples are `remaining_dirs_known: true → false` and `members_after_sweep: [pid] → null`. Such edits can never yield acceptance; the tests assert this. A complete, self-consistent fabrication of every unsigned file cannot be detected. Hashes give integrity, not authenticity.

## 9. Verification responsibilities

| Layer | Responsibility |
|---|---|
| Runtime (`resources.py`, `bounded_io.py`, `launcher.py`) | Produces the contract: one budget, at most one sweep, `freeze_initiated`, explicit skip records, all mandatory destroy fields on every exit path, deadline checks before every destructive step (four at the signal boundary, one single-read authorisation before every rmdir), per-member outcomes, no fabricated cleanup. |
| Producer verifier (`receipt_semantics.py` with `evidence.py`) | Transition table plus per-record rules; `_ownership_binding`. Used by `launcher.py verify-receipt`. |
| Independent verifier (`independent_verifier.py`) | The same contract written separately: grammar parser, own constants, own mount-table reader and `ownership_findings`. Imports only the standard library. |
| Tests | Expected outcomes come from this contract and from producer-generated histories, not from agreement between the verifiers. They include the systematic mutation matrix, grammar oracle, drift tests and positive controls. |

## 5. Harness 0.5.0 and the `kernel-foundation` mode (Stage 01B-2A)

- 0.5.0 is added to the v5 producer set. Every rule above applies unchanged to 0.5.0 receipts of every mode.
- `kernel-foundation` receipts are valid **only** from producer 0.5.0, never carry a fault injection, carry a `kernel_foundation` section (contract `kernel-foundation-mode/1`), and record `postgres_smoke` as `NOT_RUN_IN_THIS_MODE`. Receipts of any other mode must not carry that section. The mode-specific rules V1–V14 are in `docs/specs/kernel-foundation-mode.md`. Both verifiers implement them separately.

## 6. Harness 0.5.1 (Stage 01B-2A-R1)

- 0.5.1 is added to the v5 producer set under the same rules. `kernel-foundation` receipts are accepted **only** from 0.5.1, and a 0.5.0 kernel receipt is rejected.
- Kernel-mode evidence changes (documented in ADR-019): two probes (`kf_trust_pg`, `kf_trust_kernel`); seven required checks; the dependency manifest is the sanitized view manifest (`kernel-deps-view/1`); the test manifest evidence holds the exact snapshot bytes. Rules V14 and V15 are in `docs/specs/kernel-foundation-mode.md`.

## 7. Harness 0.5.2 (Stage 01B-2A-R2)

- 0.5.2 is added to the v5 producer set under the same rules. `kernel-foundation` receipts are accepted **only** from 0.5.2; 0.5.0 and 0.5.1 kernel receipts are rejected and are never reinterpreted as 0.5.2 evidence.
- Kernel-mode evidence changes (documented in ADR-020): the dependency manifest is `kernel-deps-view/2`, bound to the Architect candidate lock (`d8a6bce0…`), with per-file expected/actual SHA-256 and size and categorized exclusions; the `kernel_foundation` section and the probe output carry `dependency_lock_sha256`. Both verifiers judge the manifest against their own fixed contract and a trusted local lock (rule V8). The contract JSON gains `kernel_mode.dependency_contract`. Existing modes are unchanged.

## 8. Harness 0.5.3 (Stage 01B-2A-R3)

- 0.5.3 is added to the v5 producer set under the same rules.
- `kernel-foundation` receipts are accepted **only** from 0.5.3. 0.5.0–0.5.2 kernel receipts are rejected and never reinterpreted.
- The dependency manifest is `kernel-deps-view/3`:
  - source `direct-wheel` with the fixed wheelhouse identity;
  - wheel and original-RECORD identities;
  - payload `{sha256, size}` per file;
  - exactly one greenlet header exclusion;
  - destination modes and owner.
- The section and the probe output carry `dependency_wheelhouse_sha256`, and the section carries `dependency_source`.
- Both verifiers reject duplicate JSON keys in the dependency manifest.
- The contract JSON's `kernel_mode.dependency_contract` is updated.
- Existing modes are unchanged.

## 9. Harness 0.5.4 (Stage 01B-2B-R1) — probe terminal-state contract `probe-terminal/1`

Schema 5 is retained. The change is dispatched explicitly by `harness.version`; no receipt format is ambiguous.

### 9.1 Terminal states

| (mode, probe) | exit_code | timed_out | killed_reason | stdout_truncated | other fields |
|---|---|---|---|---|---|
| every probe of every mode (ordinary) | `0` | `false` | `null` | `false` | `stderr_truncated false`, `clean true`, `reaped true`, `drain_expired false`, `stdin_complete true`, `on_kill_error null`, `session_leftovers []` |
| `self-test` / `containment_deadline` | `-9` | `true` | `"deadline"` | `false` | as ordinary |
| `self-test` / `containment_flood` | `-9` | `false` | `"output hard cap exceeded"` | `true` | as ordinary |

- `-9` is the return code of a probe killed by `bounded_io.run_bounded`, which sends SIGKILL to the probe's own session.
- The two exceptions were confirmed by all 24 genuine historical PASS receipts (evidence `F01_genuine_terminal_states.txt`).
- No postgres-smoke or kernel-foundation probe has an exception.

### 9.2 Rules applied by the producer and by both verifiers

- **Types are strict.** `True` is not `0`, `"0"` is not `0`, and a missing key is never a success.
- **Command records:**
  - exactly one command record per probe of the mode;
  - duplicates, unnamed records and malformed records are rejected before any keyed dictionary exists, so a later record cannot hide an earlier one;
  - unknown and missing probes are rejected.
- **Field sets by version:**
  - 0.5.4 command records have exactly the key set `command_record_keys_legacy` ∪ `added_terminal_fields`.
  - Earlier v5 command records have exactly `command_record_keys_legacy`. A 0.4.x–0.5.3 label carrying the new fields is rejected as ambiguous.
- **Raw binding.** Every command record equals its raw `files/bootstrap_result.json` probe record on:
  - `raw_bound_fields`;
  - for 0.5.4, also on the added terminal fields;
  - its `stdout_sha256` and `stderr_sha256`, which must match the raw record's text.

  The raw probe set equals the command-record probe set.
- **Self-test containment.** The raw containment summary (deadline and flood) equals the raw probe records. `processes_left` must be `[]`. The child checks `deadline_kills_whole_probe_tree` and `output_bounded_and_truncation_marked` may not contradict the raw records.
- **Effect of a deviation.** `required_evidence_complete` becomes `false`:
  - in `launcher._required_evidence_complete` (the producer), so the run can never be PASS;
  - in `receipt_semantics` and in `independent_verifier.py`, where a PASS claim is rejected.

  A truthful FAIL receipt remains valid failure evidence.
- **In-sandbox unit tests (0.5.4 self-test).** The `unit_tests` probe runs `tests/fixed_runner.py --context sandbox`. Its final stdout JSON line, which must equal the raw probe `result`, must report:
  - the reviewed inventory digest;
  - exactly the selected tests executed;
  - every one passed (`skip`, `fail`, `error`, `expected_failure` and `unexpected_success` all 0);
  - both mandatory sandbox-only tests passed.

  It decides `unit_tests_pass_in_sandbox`.

### 9.3 Producer versions

| Producer | Integrity / acceptance | Fresh qualification (`fresh_qualification_eligible`) | kernel-foundation |
|---|---|---|---|
| 0.4.1–0.5.3 | Verified under their own field set. The legacy terminal fields on the command record and the full terminal fields on the raw record are enforced. | **no** | rejected |
| 0.5.4 | Full `probe-terminal/1` | yes, when acceptance-eligible | **only** from 0.5.4 |

- **Historical regression.** All 239 genuine historical receipts on this runner were re-verified with both 0.5.4 verifiers. Not one changed its acceptance result (evidence `R24/`).
- **Kernel mode.** No genuine 0.5.0–0.5.3 kernel-foundation receipt exists, because the runtime gate was always closed. Restricting the mode to 0.5.4 therefore reclassifies nothing.

## 10. Harness 0.5.5 (Stage 01B-2B-R2) — exact evidence binding

Schema 5 is retained, and dispatch is explicit by `harness.version`. See `r2_evidence_contract` in the JSON contract for the machine-readable rules.

### 10.1 Producer versions

| Producer | In-sandbox unit tests | Kernel mode | Strict JSON | Fresh qualification |
|---|---|---|---|---|
| ≤ 0.5.3 | as before | rejected | no | no |
| 0.5.4 | R1 rule (count 391 + R1 inventory digest + mandatory IDs) | rejected | no | **no** (historical only) |
| 0.5.5 | exact trusted per-context IDs | **only here** | yes | yes |

### 10.2 Trusted references

There are three pure-data files. Each is pinned by SHA-256 in the producer and, independently, in the standalone verifier. Each is read at a fixed path and never imported.

- `tests/inventory_contract.py` — every harness test ID and its context.
- `kernel_trust_reference.py` — the 68 Kernel node IDs, the manifest digest and size, and the approved snapshot contents (28 files: sha256, size, source mode, tree).
- `runner_trust_reference.py` — the actual system libpq of this runner (path, dev, inode, sha256, size, version 160015) and the psycopg version and implementation.

### 10.3 Kernel probe evidence

The probe evidence includes:
- phases (setup, call, teardown) for every node;
- the fixed pytest argv (with `--assert=plain`) and settings;
- the import gate state before it opens;
- the trust reference identities;
- the controls Q08, Q09, Q10, Q11 and Q13.

The child relays every probe key, and the relay must equal the raw stdout. Each probe check needs an explicit True. The 68 Kernel tests stay 68; the named qualification controls are accounted separately.

## 11. Harness 0.5.6 (Stage 01B-2B-R3) — runtime repair

- **Producers and versions**
  - v5 producers add `0.5.6`.
  - Kernel-foundation receipts are valid from `0.5.5` (historical: judged against `kernel_trust_reference_r2.py` and `inventory_contract_r2.py`, never fresh) and from `0.5.6`.
  - Fresh qualification comes only from `0.5.6`.
- **Platform data**
  - `kf_platform_data_trusted` is a required child check for 0.5.6 Kernel receipts only.
  - The probe `platform_data` record has exactly these keys: `name, source, sha256, size, trusted, loaded, loader, problems, load_problems, pyc_consulted`.
  - The record must equal the pinned `platform_data_reference.py`: trusted and loaded, loader `PinnedPlatformDataLoader`, no problems, `pyc_consulted` false, and no `_sysconfigdata*` name denied.
  - `trust_references` adds `platform_data_reference_sha256`.
- **Test facts.** These rules are written independently in both verifiers:
  - *shape:* well-formed phase records over the trusted IDs; outcomes equal the summary of the phase records; counts equal the outcomes; `deselected` is a non-negative int; no duplicate or unexpected node; exit is an int and is 0 only if every outcome passed.
  - *no-skip:* shape holds, `deselected == 0`, and no phase is skipped, xfailed or xpassed. A failed phase is not a skip.
  - *completeness* and *all-passed* are unchanged.
  - A probe check labelled True that its evidence refutes is a contradiction.
- **Kernel reference.** The R3 Kernel reference differs from R2 only in the `tests/kernel/test_f03_roles.py` entry and the resulting tree digest. The 68 IDs and the MANIFEST are unchanged.
