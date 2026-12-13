# Empire secure execution harness (Stage 01B-1, remediated in 01B-1-R, 01B-1-R2 and 01B-1-R3 — version 0.4.2, receipt schema 5)

A standard-library-only, fail-closed harness that runs fixed probe/test commands in fresh private
mount, network, PID and IPC namespaces, as an unprivileged identity with no capabilities,
`no_new_privs` and a seccomp filter, with platform mounts removed and every other mount read-only.
It is separate from the `orchestra` application package and from the legacy test suite
(`tests/`, 574 cases), which it never runs.

Decision record: `docs/adr/ADR-014-secure-execution-harness.md` ·
Runbook: `docs/runbooks/empire-secure-harness.md` · Threat model: `threat_model.md`.

## Commands (run as root from the repository root)

```bash
python3 -I -B tools/empire_harness/launcher.py --help
python3 -I -B tools/empire_harness/launcher.py --version
python3 -I -B tools/empire_harness/launcher.py preflight          # read-only readiness report
python3 -I -B tools/empire_harness/launcher.py self-test          # 1 probe run + 4 deliberate-failure runs
python3 -I -B tools/empire_harness/launcher.py postgres-smoke     # fresh disposable PostgreSQL cluster
python3 -I -B tools/empire_harness/launcher.py verify-receipt <run>/evidence/receipt.json
```

Exit codes: `0` pass · `2` usage · `3` `POSTGRES_SMOKE_BLOCKED` · `10` preflight failed (nothing
started) · `20` isolation/run failed · `40` receipt invalid · `50` internal error. Child bootstrap
codes `90`–`99` (namespace guard, propagation, unexpected FUSE, unmount, mask verification, seal,
network, environment, checks, config) are all reached before any probe command starts.

Unit tests run through the fixed-inventory runner (0.5.4, Stage 01B-2B-R1). It has no test selector:

- `tests/inventory_contract.py` lists every test ID with its mandatory execution context (`host`, `sandbox` or `both`).
- The run fails if discovery differs from the inventory, or if any selected test is skipped, fails or errors.
- `self-test` runs the `sandbox` + `both` set inside the sandbox as `nobody`.
- The host runs the `host` + `both` set:

```bash
/usr/local/bin/python3.13 -I -B tools/empire_harness/tests/fixed_runner.py --context host --top tools
```

The plain `unittest discover` command still works for development, but it is not regression evidence: it skips the two sandbox-only tests on the host.

## Layout

| File | Role |
|---|---|
| `launcher.py` | Trusted parent: preflight, per-run directories, `unshare`, parent before/after checks, evidence, cleanup, CLI |
| `child_bootstrap.py` | PID 1 inside the new namespaces: guard, propagation, platform-mount masking, read-only seal, network/env checks, runs the fixed probes |
| `privilege_drop.py` | Exec wrapper: bounding/ambient/inheritable caps cleared, groups cleared, `setresgid/setresuid`, `no_new_privs`, seccomp, verification, `execve` |
| `seccomp_policy.py` | libseccomp `ctypes` adapter and the reviewed policy (deny-list + clone flag rules + `clone3`→`ENOSYS`) |
| `mount_isolation.py` | mountinfo parser (escapes, exact root matching, deepest-first order, FUSE detection) and fixed mount operations |
| `network_isolation.py` | `/proc/net` route parsers, IPv6 classification (`DISABLED` / `LOOPBACK_ONLY` / `EXTERNALLY_ROUTED` / `UNKNOWN`) |
| `environment.py` | Explicit environment construction; secret-like name detection (names only, never values) |
| `evidence.py` | Receipt schema, evidence writer with secret scanning/redaction, SHA-256 manifests, independent verification |
| `preflight.py` | Read-only host preflight and the fail-closed verdict over check evidence |
| `postgres_smoke.py` | Disposable cluster provisioning, same-connection identity gate, teardown |
| `probes/` | `sandbox_probe`, `forbidden_syscall_probe` (enforced + negative control), `child_inheritance_probe` |
| `tests/` | Unit and negative tests (`unittest`) |

The directive's proposed `namespace_bootstrap.sh` is implemented as `child_bootstrap.py` so that
the whole trusted path is one auditable Python file using the same parsers as the tests.

## Per-run directories

`/tmp/orchestra-empire-harness/<run_id>/` (root-owned `0711`, verified to be on the local root
filesystem and not a platform mount): `evidence/` (`0700`, parent only, kept), `snapshot/` (read-only
copy of this package's `*.py` files only), `scratch/` (`0700`, test uid; the only test-writable
location), `pg/` (PostgreSQL-owned, DB run only). Everything except `evidence/` is removed after the
evidence is written.

## Stage 01B-1-R additions

- `bounded_io.py`: bounded capture, hard-cap and deadline kills (R2)
- `resources.py`: per-run cgroup v1 containment and kernel-enforcement calibration (R2)
- `provenance.py`: local-storage provenance gate for the run base (R3)
- `ipc_fixture.py`, `probes/ipc_probe.py`: parent-owned IPC endpoints and child negative controls (R1)
- `probes/resource_probe.py`, `probes/containment_probe.py`: budgets, deadline and flood containment (R2)
- `receipt_policy.py`, `independent_verifier.py`: receipt schema v2 and standalone verification (R5)
- `seccomp_policy.py`: `probe`/`ipc` profiles and the R6 deny-list additions

This is a trusted development/test harness for fixed, reviewed probes, not a production sandbox for hostile
agents. See `docs/adr/ADR-015-secure-harness-security-remediation.md`.

## Stage 01B-1-R2 additions

- `resources.qualify()`: fail-closed qualification of the resource envelope before any workload (G1)
- `bounded_io.py`, `resources.py`: absolute deadlines, bounded waits, identity-safe pidfd sweep of a verified frozen set (G2)
- `receipt_semantics.py` + semantic layer of `independent_verifier.py`: recomputation of decisive facts from raw evidence; receipt schema v3 (G3)
- See `docs/adr/ADR-016-secure-harness-final-gate-corrections.md`.

## Stage 01B-1-R3 additions

- `receipt_policy.QUALIFICATION_KEYS_MAIN/FAULT`: exact qualification contracts (G3-A)
- `mount_semantics.py`: strict mountinfo parser and reviewed private-root mount policy (G3-B)
- `network_isolation.py`: exact raw `/proc/net/ipv6_route` recording, strict parser, raw-evidence classification (G3-B)
- `bounded_io.TerminationBudget`: one shared termination/cleanup deadline; `CgroupSet` performs at most one sweep (G2)
- Receipt schema v4. See `docs/adr/ADR-017-verifier-completeness-termination-assurance.md`.
- R3 audit remediation: strict termination/destroy semantics in both verifiers (`receipt_semantics._termination_and_destroy`, `independent_verifier.teardown_findings`), no `rmdir` after the deadline (`resources._rmdir_retry`), strict mask result types, regression tests in `tests/test_r3_audit.py`.

## R3 formal contract closure (0.4.1, receipt schema 5)

- Contract: `docs/specs/receipt-v5-contract.md` (normative) and `.json` (machine-readable). The tests' copy is `tests/contract_v5.py`.
- Runtime:
  - `freeze_initiated` event;
  - explicit skip records;
  - complete destroy record on every exit path (`CgroupSet._finish`);
  - `vanished_dirs`, `remaining_dirs_known`, and the `last_*_attempt_t` initiation times;
  - single-read budget `record` and `mark`.
- Verifiers: `receipt_semantics.TRANSITIONS` (transition table) and `independent_verifier._Grammar` (grammar parser), both with type-aware raw comparison.
- Tests:
  - `tests/test_r3_contract.py`: drift, grammar oracle, positive controls, latest findings, mutation matrix, compositional, versioning, fail-closed;
  - `tests/contract_scenarios.py`: runtime-generated histories A–K;
  - `tests/contract_mutations.py`: matrix generator.

## Ownership-binding and deadline-enforcement closure (0.4.2, schema 5)

- **Ownership binding:** `receipt_semantics._ownership_binding` and `independent_verifier.ownership_findings` (spec section 4.2).
- **Signal boundary:** `bounded_io.TerminationBudget.authorize`, `resources._signal_verified(pid, tag, budget)` with four deadline checks, `resources.SignalOutcome`, and `member_outcomes` in sweep records (spec section 4.1).
- **Tests:**
  - `tests/test_r3_ownership_deadline.py` (O01–O10, D01–D13, consistency);
  - `tests/signal_doubles.py` (classified outcomes for mocks);
  - scenarios L1–L3 in `tests/contract_scenarios.py`.

## Kernel-foundation mode (0.5.0, Stage 01B-2A — source only, NOT EXECUTED)

- `launcher.py kernel-foundation` (no arguments) runs the fixed Kernel probe against a disposable cluster. It exits `5` (`EXIT_KERNEL_BLOCKED`) before creating anything unless every dependency in `kernel_foundation.DEPENDENCY_PLAN` is approved and installed. Today SQLAlchemy, psycopg, Alembic and Mako are absent, so the mode is BLOCKED.
- New modules: `kernel_foundation.py` (mode data, snapshot allowlist and manifest, read-only dependency manifest), `kernel_pg.py` (provision, inventory, teardown), `kernel_foundation_child.py` (child sequence) and `probes/kernel_foundation_probe.py` (fixed pytest runner).
- Contracts: `docs/specs/kernel-foundation-mode.md`; decision record: `docs/adr/ADR-018-kernel-foundation.md`.
- Mode contract tests: `tests/test_kernel_foundation_contract.py` (synthetic, not executed in 01B-2A).

## Kernel-foundation remediation (0.5.1, Stage 01B-2A-R1 — source only, NOT EXECUTED)

- F01: snapshot and dependency inputs are read only through pinned, descriptor-relative traversal (`kernel_bootstrap.py`), and the test manifest comes from the verified snapshot bytes.
- F02: every Python process of the mode runs `-I -S -B`. The launcher must itself be started as `python3 -I -S -B tools/empire_harness/launcher.py kernel-foundation`. The probe uses a stdlib-only bootstrap, a sanitized dependency view and an import gate.
- F03: the trusted descriptor lives on its own root-owned `/harness/trust` tmpfs, sealed read-only after writing, with negative-control probes `kf_trust_pg` and `kf_trust_kernel` (`probes/trust_probe.py`).
- Tests: `tests/test_kernel_snapshot_traversal.py`, `tests/test_kernel_interpreter_trust.py`, and the extended `tests/test_kernel_foundation_contract.py`. Decision record: `docs/adr/ADR-019-kernel-snapshot-interpreter-trust-boundaries.md`.

## Kernel-foundation dependency trust binding (0.5.2, Stage 01B-2A-R2 — source only, NOT EXECUTED)

- `kernel_lock/kernel-wheel-candidate-lock.json` (Architect candidate lock, `d8a6bce0…`) and `kernel_lock/requirements-kernel-candidate.txt` are shipped verbatim and are the fixed reference for the 12 Kernel dependencies (ADR-020).
- `kernel_bootstrap.load_kernel_lock`, `dependency_manifest_problems`, `verify_dependency_view` and `kernel_foundation.build_dependency_view` bind every view file to the lock; `independent_verifier` re-states the contract in its own code.
- Tests D01–D26: `tests/test_kernel_dependency_trust.py` with `tests/kernel_lock_fixtures.py` (NOT EXECUTED).
- Execution stays blocked: `kernel_foundation.KERNEL_RUNTIME_AUTHORIZED = False`.

## Direct-wheel dependency view (0.5.3, Stage 01B-2A-R3 — source only, NOT EXECUTED)

- `kernel_foundation.load_verified_wheelhouse` reads the fixed Wheelhouse R2 archive once and validates every wheel in memory against the lock. `build_dependency_view` writes the same verified bytes into the read-only view (ADR-021).
- The manifest contract is `kernel-deps-view/3`, with source `direct-wheel`. There is no installation and no site-packages source.
- Tests: `tests/test_kernel_dependency_trust.py`, with ID families S, A, Z, H and V (NOT EXECUTED).
