# ADR-017 — Verifier completeness and termination assurance (Stage 01B-1-R3)

- Status: **Proposed** (Stage 01B-1-R3, amended by the independent-audit remediation, the formal contract closure, and the ownership-binding and deadline-enforcement closure; awaiting the Chief System Architect's independent review)
- Amends: ADR-014, ADR-015 and ADR-016. They stay in force except where this ADR replaces a decision.
- Scope: `tools/empire_harness/` and `docs/` only.
- Harness version: **0.4.2**. Receipt schema: **5** (unchanged; receipts from 0.4.1 and 0.4.2 are verified under one identical rule set). Schemas 1, 2, 3 and 4 are historical: they are integrity-checked and never acceptance-eligible.
- Number chosen after inspecting `docs/adr/`, where ADR-014, ADR-015 and ADR-016 already exist.

## G3-A — Mandatory qualification key sets

`receipt_policy.QUALIFICATION_KEYS_MAIN` and `QUALIFICATION_KEYS_FAULT` define two exact sets of eight keys each. The independent verifier carries its own copies, `QUAL_MAIN` and `QUAL_FAULT`. A test asserts that the producer and independent copies are exactly equal.

| Run type | The eight required keys |
|---|---|
| Main run | `authorization_runner_signature`, `ownership_fresh_and_owned`, `controller_mapping`, `no_writes_outside_owned_set`, `effective_limits_match_requested`, `swap_bounded`, `ancestor_limits_not_lower`, `calibration_enforced` |
| Fault run | the same first seven, plus `calibration_skipped_for_fixed_fault_after_envelope_verified` |

Rules in both verifiers:

- **Acceptance statuses.** For PASS and FAILED_CLOSED_AS_EXPECTED, the key set must equal the contract for the run type exactly, and every value must be the literal Boolean `true`.
- **Every status.** A key outside the run type's contract, or a value that is not a Boolean, makes the receipt invalid whatever its status. This is why a main run cannot present the fault-only skip key, and a fault run cannot present `calibration_enforced`.
- **Recomputation.** `qualification.ok` is recomputed from the contract and checked against the record. The record's own `ok` is never trusted.
- **Failure receipts.** A partial record with only known keys and Boolean values is valid evidence of a failure. It is never acceptance-eligible.
- **Producer side.** `resources.qualify()` uses the same contract to decide `ok`.

## G3-B — Raw mount tables

- **Two parsers.** `mount_semantics.py` (producer) and the independent verifier's own parser are both strict:
  - lines must be well-formed, with numeric ids and a `major:minor` device;
  - the separator must be present, and the fstype, source and superblock fields must follow it;
  - optional fields must be known propagation tags;
  - only the escapes `\040`, `\011`, `\012` and `\134` are allowed;
  - paths must be absolute, mount ids must not repeat, and the table must not be empty.

  Stacked mounts on one path are legitimate. Mount ids are recycled by the kernel, so records are compared by (id, mountpoint, device, fstype, source).
- **Inherited table.** FUSE is allowed only at or beneath `/mnt/attach`, `/mnt/user-data` or `/mnt/project`. Comparison is by exact path components, so `/mnt/attachment` is not protected.
- **After masking.** Masks are required for every protected root that the bootstrap masked (`mask_results == 0`) and for every root that had an inherited mount at or beneath it. A root recorded as `"absent"` must carry no mount. Each required root has exactly one mask and nothing beneath it. A mask must be:
  - `tmpfs`, with source `empire-harness-mask`;
  - mounted `ro,nosuid,nodev,noexec`;
  - with superblock options `size=4k` and `mode=555`.

  In addition: the inherited protected mounts are gone, every other inherited mount is unchanged, nothing else was added, and no FUSE remains anywhere.
- **Final private root.** The mountpoint set must exactly match a fixed allowlist per mode (12 mountpoints for self-test, 13 for postgres-smoke). Each mountpoint has a required fstype, source, mount root, required flags and forbidden flags. There must be no propagation peers, no FUSE, and nothing at or under a protected or forbidden path.
- **Cross-checks.** The raw files must be byte-identical to the copies in `bootstrap_result.json`. The receipt and bootstrap mountpoint lists must equal the parsed set. `unexpected_mounts` and `missing_mounts` must be empty, and `protected_paths_root_view` must show every protected path as absent.
- **Drift.** A test keeps the two final-view policies equal.

## G3-B — IPv6 route evidence

- **Recording.** `network_isolation.collect_state()` records `ipv6.routes_raw`: the exact text of `/proc/net/ipv6_route`, read without newline translation, or `null` only when the file cannot be read. It travels inside `bootstrap_result.json`, which is hash-chained, and in the receipt.
- **Strict parser.** Each line must have:
  - ten fields;
  - 32-hex destination, source and next-hop addresses;
  - 2-hex prefix lengths no greater than 128;
  - 8-hex metric, refcnt, use and flags;
  - a valid interface token.

  Malformed evidence classifies as UNKNOWN; it is never read as an empty table.
- **Classification.** It is recomputed from the boot command-line token, `cmdline_disable`, the proc availability map, the socket result, the raw route text, the structured routes (which must equal the parse of the raw text) and the documentation probe:

  | Status | Conditions |
  |---|---|
  | DISABLED | the token is present; the socket gives `EAFNOSUPPORT`; no proc file exists; raw and structured routes are `null`; the probe was `NOT ATTEMPTED` |
  | LOOPBACK_ONLY | the token is absent; the socket was created; the route file is readable and parseable; the structured routes equal the raw text; no non-loopback or default route; the probe gave a no-route error |
  | EXTERNALLY_ROUTED | a parseable table contains a non-loopback or default route |
  | UNKNOWN | anything else |

  Only DISABLED and LOOPBACK_ONLY are acceptance-eligible.
- **Fixed reasons.** The reason strings for the non-UNKNOWN states are fixed and drift-tested. The collector now re-classifies after the documentation probe, so the recorded status already includes the probe result.

## G2 — One shared termination deadline

- **`bounded_io.TerminationBudget`.** One monotonic absolute deadline (`started_at`, `deadline`, `remaining()`, `sleep()` capped by the remaining time), plus a sweep-attempted flag, the sweep result and a timeline.
- **Budget size.** `TERM_BUDGET_S` is 10 s. It replaces R2's 5 s drain grace, because the sweep now runs inside the budget instead of adding its own 10–20 s windows.
- **Forced termination.** `run_bounded` creates the budget once, at the first termination trigger. It passes the same budget to `on_kill(proc, budget)`, and drain and reap use the same deadline. The deadline is never reset.
- **Normal exit.** The launcher creates exactly one cleanup budget when teardown starts. A run that was killed reuses its termination budget instead.
- **Single sweep.** `CgroupSet.kill_all(budget)` makes at most one sweep attempt per set (`sweep_attempts`). A second call reports the first result and sends nothing. Freezer polling and the post-sweep wait both consume only the remaining budget, and thaw is explicit and recorded.
- **`destroy(budget)`:**
  - unknown membership: nothing is signalled or removed, and the cgroups are preserved;
  - non-empty membership: one sweep, but only if none was attempted yet; otherwise inspect only;
  - removal: `rmdir` retries for all paths share the budget, and an expired budget preserves the remaining state.
- **Every exit path.** The launcher's exception handler and the blocked path reuse the same rules, so a second sweep is impossible.
- **Evidence.** Receipts record `resources.termination`: the budget record, `sweep_attempts` and `sweeps_during_run`. Both verifiers require `sweep_attempts` to be 0 or 1, require the budget flag to agree with it, and, for acceptance, require that the budget had not expired.
- **Limitation.** A single blocking kernel syscall cannot be preempted from userspace. The budget is checked before every wait, retry and destructive action; no hard wall-clock guarantee beyond that is claimed.

## R3 independent-audit remediation (findings 01–04)

The independent review found that hash-consistent receipts could still lie about termination and
cleanup, and that an expired budget did not stop destructive cleanup. Decisions:

### F01 — Termination receipts are recomputed, not trusted
Both verifiers (separate code: `receipt_semantics._termination_and_destroy` and
`independent_verifier.teardown_findings`) now require:
- the exact key sets of `resources.termination` and of the budget record;
- `seconds` a real number (never a bool) equal to the policy `TERM_BUDGET_S` (10 s); `elapsed` finite and non-negative; `sleeps` a non-negative literal integer;
- `expired` a literal Boolean **recomputed** from `elapsed` against `seconds`. A record such as `seconds 0.01, elapsed 9999, expired false` is a contradiction;
- `sweep_attempts` a literal integer in {0, 1} (`False`, `0.0`, `"0"` and `2` are invalid); `sweeps_during_run` a literal integer not above it; `sweep_attempted` a literal Boolean equal to `sweep_attempts == 1`; `sweep_ok` consistent with the recorded sweep;
- `reason` one of the three known reasons and equal to the bootstrap kill reason (a normal exit carries the teardown reason);
- timeline: known events only; `t` and `remaining` real numbers; `t` **non-decreasing exactly**; exactly one `budget_created`, first, at t = 0; `t <= elapsed`; `remaining = max(0, seconds - t)`; sweep events equal to `sweep_attempts` and paired; exactly one `destroy_start`/`destroy_end` pair in order; at most one kill-callback pair; no kill or reap events after a normal exit;
- acceptance additionally requires `expired = false` and `elapsed < seconds`.

**Serialization precision.** Every time value is rounded to 1 ms, and `t` and `remaining` of one event come from two consecutive monotonic reads. Value comparisons therefore allow **0.002 s** (`TIME_PRECISION_S` / `SERIAL_TOLERANCE`) and nothing more. Event ordering uses no tolerance, because rounding is monotone.

### F02 — Destroy completeness is checked field by field
- `destroy.removed` must be keyed **exactly** by memory, pids, cpu, cpuacct and freezer, with literal Boolean values. Length alone is never used.
- `complete_creation` is a literal Boolean; `errors` is a list; `nonempty_before` is null or a list of integers equal to `members_left_before_sweep`; `sweep_attempts_before` equals `sweeps_during_run`; a sweep inside destroy implies `sweep_attempts = sweeps_during_run + 1`.
- The optional new fields `rmdir_attempts` (an integer, at least one per removed directory) and `removal_stopped_by_deadline` (a Boolean) are validated when present. They are optional so that schema-4 receipts made before this remediation stay verifiable; all new receipts carry them.
- The destroy budget `{remaining_at_end, expired}` must have exactly those keys, be consistent with itself, not exceed the shared budget, and equal the `destroy_end` timeline entry within 0.002 s.
- `destroy.ok` is recomputed as: complete creation, all five removed, no errors, membership known and empty, removal not stopped by the deadline, destroy budget not expired. `operator_intervention_required` must equal `not ok`. A truthful failed destroy is still valid evidence of a failure. It is never acceptance-eligible.

### F03 — No destructive action after the deadline
- `CgroupSet.destroy(budget)` checks the shared budget before removal begins. If the budget has expired, nothing is removed, all cgroups are preserved and `operator_intervention_required` is set.
- `_rmdir_retry(path, budget)` checks expiration **before every `rmdir` attempt and before every retry**. Its waits are `budget.sleep`, capped by the remaining time. On expiry it stops, and destroy stops initiating further removals, preserving every remaining directory (`remaining_dirs`, `removal_stopped_by_deadline = true`, `rmdir_attempts` recorded).
- **Thaw exception.** After a freeze attempt, `kill_all` always writes `THAWED`, even past the deadline. Thawing is non-destructive (it removes nothing and signals nothing), and skipping it would leave tasks frozen indefinitely in a preserved cgroup, which would make operator recovery harder. It is one bounded write and is recorded in the timeline.

### F04 — Mask result types
`mask_results` values must be exactly the integer `0` (type `int`, not `bool`) or the string `"absent"`. `False`, `True`, `0.0`, `1.0`, any other string, `null` and other integers are rejected by `mount_semantics.check_after_masking`, by `receipt_semantics` (receipt against raw bootstrap result, exact types) and independently by `independent_verifier`.

### Verification of the remediation
- `tests/test_r3_audit.py`: every adversarial category edits the receipt **and** the raw evidence, then recomputes all hashes. Both verifiers must reject for a semantic (not stale-hash) reason. It also contains the four F03 tests (expired before destroy, expiry between two controller directories, repeated failed removals, partial cleanup with preserved state), using virtual time and an `rmdir` spy, plus a test of the thaw exception.
- The architect's reproductions were re-run before and after the fix on copies of real receipts, with all hashes recomputed. Before the fix, 18 of 24 cases were accepted. After it, all 24 are rejected by both verifiers.

## R3 formal contract closure (harness 0.4.1, receipt schema 5)

The previous closure patched individual examples. The independent review then found five more
contradictions that both verifiers accepted, all reproduced on the reviewed baseline before any change
(`red_baseline.log` in the evidence):
- a `destroy_end` event reporting failure and preservation while the record claimed success;
- non-empty `remaining_dirs` alongside success;
- a `thaw` event in a history with no sweep;
- a missing `rmdir_attempts`;
- a missing `removal_stopped_by_deadline`.

This closure replaces the event-name and event-count checks with an explicit, versioned contract:
- normative text: `docs/specs/receipt-v5-contract.md`;
- machine-readable form: `docs/specs/receipt-v5-contract.json`.

### Decisions
1. **Versioning.**
   - `HARNESS_VERSION = "0.4.1"`, `SCHEMA_VERSION = 5`, `HISTORICAL_SCHEMAS = (1, 2, 3, 4)`.
   - `schema_version` must be a literal `int`. This also fixes a latent bug where `True in (1, 2, 3)` made `True` historical.
   - A v5 receipt must come from harness 0.4.1.
   - Historical receipts keep full integrity checks and are never acceptance-eligible: launcher exit 41 or 40, independent exit 3 or 1.
2. **Causal timeline.**
   - One grammar covers the normal and killed paths, each with at most one nested sweep and refusal only after a callback sweep.
   - Exact payload contracts are defined per event; unknown events or fields are invalid.
   - The new `freeze_initiated` event separates writing `FROZEN` from observing it, so a thaw after a polling failure is provably legitimate and a thaw without a freeze initiation is provably not.
   - `destroy_end` carries `ok`, `preserved` and `expired`.
3. **Mandatory cleanup fields.**
   - Every completed destroy attempt carries the full required set (section 5 of the contract), initialised up front, with one exit (`CgroupSet._finish`) that enumerates what really remains.
   - The new fields are `attempted`, `remaining_dirs_known`, `vanished_dirs` and `last_rmdir_attempt_t`.
   - A run that never created a cgroup reports cleanup as not attempted (`ok: null`), never as a success.
4. **Skip records are not sweeps.** A skipped sweep is `{executed: false, reason, ok: null}`. The old "no sweep needed" record with `ok: true` is gone.
5. **Bounded per-attempt evidence.**
   - `last_signal_attempt_t` and `last_rmdir_attempt_t` are recorded when each action is initiated, rounded down, and must be strictly before the deadline.
   - The 0.002 s tolerance applies only to comparisons of values from separate clock reads, never to destructive initiation or to event order.
   - `TerminationBudget.mark` and `record` each use a single clock read.
6. **Two independent implementations.**
   - The producer uses a transition table (`receipt_semantics.TRANSITIONS`).
   - The independent verifier uses a recursive-descent grammar (`_Grammar`) with its own constants. It still imports only the standard library.
   - Correctness is judged against the contract: a regex grammar oracle, positive controls generated by the real runtime code, and the mutation matrix. Agreement between the two verifiers is not treated as proof.

### Invariants and where they are enforced
| ID | Invariant | Runtime | Producer verifier / independent verifier | Main tests |
|---|---|---|---|---|
| INV-01 | One budget per run, never recreated | `run_bounded`, launcher | `budget_created` unique, first, equals the record; bootstrap copy is a prefix of the same budget | contract matrix, live termination |
| INV-02 | Time consistency | `mark` and `record` use one read | non-decreasing exact; remaining vs deadline ± 0.002; ≤ elapsed | boundary cases |
| INV-03 | Sweep cardinality ∈ {0, 1} | `kill_all` refusal | event counts equal `sweep_attempts`; refusal is not a sweep | scenario K, matrix |
| INV-04 | Freeze then signal; no signal after the deadline | `kill_all` | `signals` requires FROZEN; counts; `last_signal_attempt_t` < seconds | C/F, boundary |
| INV-05 | Thaw causality, mandatory thaw | `kill_all` `finally` | thaw exactly when `freeze_initiated`; `thaw.ok` equals `thawed` | E, E/H, G, finding 3 |
| INV-06 | Sweep evidence consistency | skip records | executed vs skip; `budget.sweep_ok`; raw run-time sweep | matrix, compositional |
| INV-07 | Destroy cardinality and nesting | — | grammar | grammar oracle |
| INV-08 | `destroy_end` vs result | `_finish` | `ok`, `preserved`, `expired` | finding 1 |
| INV-09 | Exact controller keys | — | five keys, literal bools | matrix |
| INV-10 | Directory preservation and ownership | `_finish` enumeration | owned, sorted, unique; removed / remaining / vanished partition | finding 2, J/J4, matrix |
| INV-11 | Removal attempt consistency | `_rmdir_retry` | attempts ≥ removals; `last_rmdir_attempt_t` | boundary |
| INV-12 | Deadline-safe destruction | expiry checked before every rmdir and retry | deadline stop rules | J, J2, H, F03 tests |
| INV-13 | Membership consistency | — | unknown is never empty; `members_after_sweep`; `membership_error` | I, matrix |
| INV-14 | Derived success | `_finish` | recomputed `ok` and operator flag | positive controls, matrix |
| INV-15 | Cross-layer consistency | — | type-aware raw comparison; cleanup, checks, status | compositional |
| INV-16 | Fail-closed | — | both verifiers catch every exception | `TestFailClosed` |

### Test changes made by this closure (justified, not weakened)
- `test_termination_budget.test_second_kill_all_call_sends_nothing`: now asserts the contract's skip record and the recorded refusal. "Nothing signalled" and "one attempt" are still asserted.
- `test_r3_audit.test_truthful_failed_destroy_is_valid_failure_evidence`: the fixture claimed incomplete creation while all five controllers were removed. Under the derivable-creation invariant that is itself a contradiction, so the fixture now leaves the freezer uncreated, which is genuinely truthful.
- `test_r3_contract` samples one in ten matrix cases only inside the self-test sandbox (180 s probe timeout, one CPU). The complete matrix is gate evidence from the host on Python 3.12 and 3.13.

### Residual limitations added
- **Knowledge-degrading edits of a failed history** produce another coherent failed history that no recorded evidence refutes. Examples: claiming `remaining_dirs_known = false`, or `members_after_sweep = null`, where the value was known. They are never acceptance-eligible.
- **Dropping a removed sub-cgroup from `subgroups_removed`** is not detectable either, because retries make `rmdir_attempts` legitimately exceed removals.
- **Ambiguity at the deadline boundary.** Within the 1 ms rounding at exactly t = seconds, `expired` can be true or false. It is therefore recorded redundantly (destroy record and `destroy_end`), so a single-field flip is detectable.
- **The previous residuals stand.** Hashes are not authenticity; there is no live readable-IPv6 evidence on this runner; no hard bound on a single blocking syscall; the harness is not a hostile-agent sandbox; PostgreSQL durability is not claimed; kernel isolation is not a hypervisor.

## R3 ownership-binding and deadline-enforcement closure (harness 0.4.2, schema 5 unchanged)

The Chief System Architect accepted the formal-contract direction and independently reproduced two blocking findings. Both were reproduced again here on the unchanged reviewed baseline before any correction (`red_green/` in the evidence).

### F01 — Resource ownership binding
**Finding.** A real acceptance-eligible receipt whose `cgroup_dirs` were replaced, consistently in the receipt and raw `resources.json`, by foreign-run paths (`/foreign/<c>/other-run`) stayed acceptance-eligible in both verifiers. On the baseline, 27 of 39 ownership forgeries of three real receipts (self-test PASS, fixed fault, PostgreSQL PASS) were accepted by both; the three genuine copies were (correctly) accepted too.

**Root invariant.** Every directory claimed as owned, removed, preserved or vanished must be attributable to this run and to its qualified resource set. Path syntax, a shared basename, or receipt/raw agreement do not establish that.

**Decision.** Both verifiers (separately: `receipt_semantics._ownership_binding`, `independent_verifier.ownership_findings`) reconstruct the expected map from evidence the claimed map is not part of:
- the tag from `run_id` (the launcher's naming), checked against two raw tag records;
- each controller's hierarchy from the kernel-reported parent mount table;
- the launcher's own cgroup, recorded twice (feasibility, then qualification);
- the qualification writes;
- when the probe ran, the workload's own kernel-reported cgroups.

`cgroup_dirs` must equal the reconstruction exactly; directory records are judged against the reconstruction. No producer change was needed: every binding source already existed in all three receipt classes.

### F02 — Signal initiation after the deadline
**Finding.** With a 1.0 s budget and identity verification taking 1.1 s, the signal was submitted at 1.1 s, recorded as `last_signal_attempt_t = 0.0`, and the sweep reported `ok: true`. The caller-side check did not protect the actual submission boundary.

**Decision.**
1. `TerminationBudget.authorize()`: one clock read that both permits one destructive operation and returns its time (rounded down), or `None` after the deadline. It is also used before every rmdir attempt.
2. `_signal_verified(pid, tag, budget)` receives the ONE shared budget and checks it before the member, after pidfd acquisition, after identity verification and at the submission boundary. On denial it sends nothing, closes the pidfd and returns `deadline_denied`.
3. `SignalOutcome` (a `str` subclass, so historical outcome texts are unchanged) classifies each member as `submitted`, `submit_failed`, `identity_denied` or `deadline_denied`, with its authorised submission time and decision time.
4. The executed-sweep record gains `member_outcomes` (one bounded entry per frozen member). `last_signal_attempt_t` is the last authorised boundary. Any deadline denial makes the sweep unsuccessful, whatever happens to membership afterwards.

### Version and compatibility policy
- **Schema 5 is kept.** The corrected behaviour fits it: one added executed-sweep field (`member_outcomes`) and stricter verification. No existing field changes meaning for receipts without an executed sweep.
- **Harness version becomes 0.4.2**, so fresh evidence is distinguishable. Schema-5 receipts from 0.4.1 and 0.4.2 are verified under the SAME rules.
- **A 0.4.1 receipt with an executed sweep** lacks `member_outcomes` and is invalid. None was ever delivered as acceptance evidence: all twenty 0.4.1 receipts have no executed sweep, and all twenty re-verify under the new rules (compatibility evidence, not acceptance evidence).
- **Fresh acceptance evidence** is regenerated from the final 0.4.2 snapshot.

### Tests added or adapted
- `tests/test_r3_ownership_deadline.py`:
  - O01–O10 on all three receipt classes;
  - D01–D13 on the real submission boundary (virtual or scripted clocks, counting submission spy, descriptor-closure checks, budget-identity checks);
  - semantic-consistency combinations.
- `tests/contract_scenarios.py`:
  - three new histories using the real boundary: L1 deadline during identity, L2 blocking submission, L3 deadline between members;
  - histories are recorded against the fixture run's own cgroups.
- The fixture gained a coherent ownership story (mount table, launcher cgroups, writes, probe output, bootstrap tag).
- **Existing tests:** mocks of `_signal_verified` gained the budget parameter and return classified outcomes through `tests/signal_doubles.py`, which passes through the same `authorize()` gate. Every assertion is unchanged.
- **Contract matrix:** now includes L1 and L3, so every `member_outcomes` field is mutated systematically.

### Residual limitations added
- **No atomic userspace enforcement.** The final clock read and the kernel's handling of `pidfd_send_signal` cannot be made atomic from user space. A blocking submission authorised before the deadline may return after it; this is recorded, not hidden.
- **Coherent relabelling of a sweep outcome.** A forger can relabel a sweep outcome coherently, for example a deadline denial as an identity denial with a pre-deadline time. That produces another internally consistent history. It cannot yield acceptance: an executed sweep never occurs on an acceptance-eligible path (a killed run, or members left at exit, is always a failure).
- **Complete fabrication of the binding evidence.** Fabricating the mount table, qualification, feasibility, probe output and run identity together is not detectable without signatures.

## Consequences

- Every adversarial case is rejected by both verifiers after all hashes are recomputed (`tests/test_r3_semantics.py`, `tests/test_r3_audit.py`, `tests/test_r3_contract.py`, the systematic v5 mutation matrix).
- The termination contract is proven with virtual-time tests (`tests/test_termination_budget.py`) and with one live forced termination on the authorized runner (`tests/test_live_termination.py`).
- This runner boots with `ipv6.disable=1`, so live runs record `routes_raw = null`. The readable branch is covered by synthetic fixtures and unit tests.
- Stage 01B-2 remains LOCKED. The harness is not a hostile-agent sandbox, makes no durability claim, and hashes give integrity, not authenticity.
