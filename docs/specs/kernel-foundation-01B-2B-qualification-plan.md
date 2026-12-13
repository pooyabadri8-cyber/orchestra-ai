# Stage 01B-2B — Kernel runtime qualification plan (prepared in Stage 01B-2A-R3; NOT EXECUTED)

**Status: PLAN ONLY.**
- Stage 01B-2B is locked.
- Nothing in this document was run during R3.
- It needs an explicit Chairman/Architect authorization, which must open the execution gate in a reviewed source change: `kernel_foundation.KERNEL_RUNTIME_AUTHORIZED`.
- No package installation phase exists. The dependency view is built directly from the reviewed wheelhouse (ADR-021).

Every step records its command, its exit code and its evidence. Any failure stops the stage with `BLOCKED` or `FAIL`. No control is weakened to make a step pass.

| # | Step | Pass criterion | Evidence |
|---|---|---|---|
| Q01 | **Authorization and source integrity.** Verify the authorized patch and ZIP hashes. Apply to the authorized HEAD in a fresh workspace; byte and mode parity. Record the gate change as the only diff beyond R3. | All hashes equal; parity 100% | `source_integrity.txt` |
| Q02 | **Fresh runner inventory.** OS, kernel, glibc, CPython 3.13.18 (path, SHA-256, owner, modes), PostgreSQL 16.15 server and client, `libpq.so.5` (path, SHA-256, owner). Compare with the R2/R3 observations. | Every discrepancy reported; none unexplained | `runner_inventory.txt` |
| Q03 | **Wheelhouse provisioning.** Copy `Orchestra_Empire_Kernel_Wheelhouse_R2.zip` to `/var/lib/orchestra-empire/kernel-wheelhouse/`: root:root, directory `0755`, file `0644`. | SHA-256 `ee077a32…`, size 7,946,629; no symlink in the path | `wheelhouse_provisioning.txt` |
| Q04 | **Resource and isolation preflight.** `launcher.py preflight`; namespaces, cgroups, seccomp, mount policy. | All preflight checks ok | `preflight.json` |
| Q05 | **Existing harness regression tests.** Run the fixed inventory (§R1.3) in BOTH contexts: `fixed_runner.py --context host` on the host, and the `sandbox`+`both` set inside a 0.5.4 `self-test` (`unit_tests` probe). | Each runner `ok: true`; 0 failures, 0 errors, **0 skips**; discovery equals the inventory; both sandbox-only tests passed inside the sandbox | `harness_tests_host.log`, self-test receipt |
| Q06 | **New dependency and archive tests.** Run `test_kernel_dependency_trust.py` (S, A, Z, H, V) and the re-targeted `DependencyView` class, followed by the remaining R1/R2 kernel suites. | 0 failures | `dependency_tests.log` |
| Q07 | **Direct-wheel preflight.** Call `load_verified_wheelhouse()` against the provisioned archive, read-only. | 12 wheels, 1,101 payload files, tree `c0c002ed…`, exactly one greenlet header exclusion | `wheelhouse_verification.json` |
| Q08 | **PostgreSQL identity SQL.** Run the live Kernel test `test_live_identity_expressions_report_session_and_effective_role`, plus the synthetic F02 tests, against a disposable cluster. | `SESSION_USER` / `CURRENT_USER` expressions execute; session and effective role are distinct before and after `SET LOCAL ROLE`; failed checks mutate nothing | `identity_sql.log` |
| Q09 | **Native extension compatibility.** Inside the sandbox, the view's `.so` files (SQLAlchemy, MarkupSafe, greenlet) load from the read-only, `nosuid,nodev` snapshot mount under the `ipc` seccomp profile. | Import succeeds; no mount or seccomp relaxation. Otherwise **BLOCKED** | probe output |
| Q10 | **Pure psycopg against system libpq.** psycopg 3.3.9 selects the pure-Python implementation and loads `/usr/lib/x86_64-linux-gnu/libpq.so.5.16` (16.15). | libpq version 160015 reported; no binary or C extension fallback | probe output |
| Q11 | **Package resources and metadata.** Alembic and Mako templates load. pytest and pluggy start without `RECORD`/`INSTALLER`, with plugin autoload disabled. `importlib.metadata` version lookups work for the 12 distributions. | No missing resource; `files()` = `None` is acceptable and documented | probe output |
| Q12 | **Exact Kernel test collection.** The `kernel-foundation` probe collects exactly the 68 node IDs of `tests/kernel/MANIFEST.json`. | No skip, xfail or deselect; all passed | receipt |
| Q13 | **Migration upgrade, downgrade and rollback.** Run the Kernel F04 live tests: upgrade to head, downgrade to base, and a failed migration rolled back, with the non-Kernel inventory unchanged. | Inventory digests are equal before and after; sentinel unchanged | receipt |
| Q14 | **Two independent Kernel runs.** Two complete `kernel-foundation` runs on fresh run directories and clusters. | Both PASS | two receipts |
| Q15 | **Verification by both receipt verifiers.** `launcher.py verify-receipt` and the standalone `independent_verifier.py` (with its lock file) on both receipts. | Both accept both receipts. Negative controls (a rehashed forged copy) are rejected | verifier outputs |
| Q16 | **Cleanup and source integrity.** No leftover process, cgroup, mount, socket or cluster. The workspace hash is unchanged. The wheelhouse file is unchanged. | All zero or unchanged | `cleanup.txt` |

**Exit criteria.**
- `STAGE_01B2B_RUNTIME_QUALIFIED` only if Q01–Q16 all pass.
- Otherwise `BLOCKED` or `FAIL`, naming the step.


## Revision 01B-2B-R1 (harness 0.5.4) — corrections from the failed 01B-2B attempt

These corrections supersede the plan text above wherever they conflict. The failed attempt is preserved in the 01B-2B evidence and its classification (`STAGE_01B2B_FAILED`) stands.

### R1.1 Strict stop semantics

- On the first mandatory gate failure, the sequence stops. No later qualification gate is executed, even a read-only one.
  - Example: 01B-2B ran A06 after A05 had failed. That is no longer allowed.
- Evidence is preserved and identity-safe cleanup is performed.
- Only explicitly authorized diagnostics may follow, recorded under `diagnostics/` and never in the gate matrix.
- A later successful diagnostic cannot turn a failed gate into PASS.
- Deliberate negative tests and fault injections are expected outcomes, not gate failures.

### R1.2 Observation evidence

- Listeners, sockets and processes are read from `/proc/net/tcp`, `/proc/net/tcp6`, `/proc/net/unix` and `/proc/<pid>/fd` (socket inode → pid and comm only).
- Every observation records the namespace context, timestamp and source.
- A source that cannot be read is `UNAVAILABLE` (with its error) and never 0.
  - 01B-2B used `ss`, which is absent on the runner, and recorded 0. That evidence is invalid.
- The runner inventory records:
  - the interpreter path and SHA-256;
  - the stdlib `sitecustomize.py` path and SHA-256;
  - the startup-hook search order;
  - the approved flags `-I -S -B`.

### R1.3 Regression inventory

- `tools/empire_harness/tests/inventory_contract.py` fixes every test ID and its mandatory context. `fixed_runner.py` enforces it, with no selector.
- Host-side runs are never sandbox evidence.
- A skip of a selected test is a failure.

### R1.4 Probe terminal states

- Every probe must meet `probe-terminal/1` (receipt contract §9).
- The producer refuses PASS on any deviation, and both verifiers reject it.

### R1.5 Cleanup

- Cleanup removes only resources proven to be run-owned: by run ID, owner and recorded creation.
- Broad deletions such as `rm -r /var/lib/orchestra-empire` are not permitted.
- The provisioned wheelhouse is kept while its hash is unchanged.

## Revision 01B-2B-R2 (harness 0.5.5) — evidence producers and evaluators per gate

This revision supersedes the earlier text where they conflict. Every gate has a specific evidence producer and a strict evaluator in BOTH verifiers. A process exit code alone never decides a gate.

| Q | Producer (raw evidence) | Evaluator (trusted expectation) |
|---|---|---|
| Q01 | closed/open source fingerprints, one-line authorization patch | evidence package; the receipt `harness.version` == 0.5.5 |
| Q02 | read-only runner inventory | `runner_trust_reference.py` (libpq identity) |
| Q03 | wheelhouse provisioning record | fixed wheelhouse SHA-256/size |
| Q04 | `launcher preflight` | 23 mandatory checks |
| Q05 | `fixed_runner.py` host report + in-sandbox report (self-test) | exact per-context IDs from the pinned inventory |
| Q06 | dependency/archive tests in the fixed inventory | same |
| Q07 | `load_verified_wheelhouse()` | fixed lock (12 wheels, 1,101 files, tree, greenlet exclusion) |
| Q08 | probe `controls.q08_live_identity` + live test `test_live_identity_expressions_report_session_and_effective_role` (all phases) | exact session/current user before/after SET LOCAL ROLE; wrong identity → zero mutations |
| Q09 | probe `controls.q09_native_extensions` | lock payload path/sha256/size of every non-test `.so`; ExtensionFileLoader; one mapping; fixed functional results |
| Q10 | probe `controls.q10_system_libpq` (`/proc/self/maps`) | pinned runner reference (path/dev/inode/sha256/size/160015), impl `python`, no C/binary module |
| Q11 | probe `controls.q11_resources_metadata` | lock versions of all 12 distributions from the view only; Alembic template bytes; Mako render; pytest/pluggy settings |
| Q12 | probe collected/phases/outcomes/summary | pinned 68 IDs; one passed setup/call/teardown each |
| Q13 | probe `controls.q13_migration_rollback` | real upgrade + injected failure → `MigrationFailed`; exact base after; controls; start state restored |
| Q14 | two genuine `kernel-foundation` receipts | both verifiers, `fresh_qualification_eligible` |
| Q15 | both verifiers + adversarial copies | expected outcome per case |
| Q16 | /proc state before/after, cleanup records, fingerprints | no run-owned residue; sources and wheelhouse unchanged |

**Sequence.** The sequence is the one in directive 01B-2B-R2 §3–§6:
1. closed-gate regression on the frozen candidate;
2. then, in a separate copy, the one-line gate change and two independent runs;
3. then adversarial verification;
4. then gate restoration.

The first unexpected mandatory failure stops that attempt.

## Revision 01B-2B-R3 (harness 0.5.6) — scoped runtime repair

This revision supersedes earlier text where they conflict. It covers the three defects demonstrated by the failed R2 run `20261212T134912Z-kernel-foundation-main-60b463fd`, which is kept as the red baseline:

| Defect | Repair | Closed-gate evidence | Live evidence |
|---|---|---|---|
| DEF-R2-01 platform-data import denied | exact pinned module + `PinnedPlatformDataLoader` | `test_r3_runtime_repair.PlatformDataGate` (cold-start red/green, wrong name, override, shadow, origin, bytes, owner/mode/size, symlink, forged `.pyc`, bytecode-only, unexpected loader record, locked-gate refusals) | `kf_platform_data_trusted` and the `platform_data` record in BOTH Kernel runs; Q08 live identity test passes |
| DEF-R2-02 failed phase read as a skip | separate shape / no-skip / completeness / all-passed facts in both verifiers | `FailedReceiptSemantics` matrix + the genuine 0.5.5 FAIL as historical control | genuine receipts accepted; rehashed negative controls rejected |
| DEF-K-01 percent placeholder in `MEMBER_SQL` | `pg_catalog.starts_with` on both membership sides (authorized single edit) | PostgreSQL 16.15 semantics check, percent-literal scan, `KernelReferenceR3` reference diff and substitution controls | `test_role_attributes_and_membership` passes in both runs |

Q01 now also records the platform-data reference. Q14 needs two NEW successful 0.5.6 runs (136 passes); the failed 0.5.5 run is historical and never counts.
