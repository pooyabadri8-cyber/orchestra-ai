# ADR-018 — Kernel foundation and the `kernel-foundation` harness mode (Stage 01B-2A)

- Status: **Proposed** (Stage 01B-2A source; awaiting the Chief System Architect's independent review).
- Builds on: ADR-014 to ADR-017. They stay in force unchanged; this ADR adds one harness mode and does not relax any existing invariant.
- Scope: `orchestra/kernel/`, `migrations/kernel/`, `tests/kernel/`, `.env.kernel.example`, `docs/`, and a minimal, explicitly listed integration in `tools/empire_harness/`.
- Harness version: **0.5.1** (receipt schema **5**, unchanged). 0.5.0 added the `kernel-foundation` mode, and 0.5.1 (Stage 01B-2A-R1, **ADR-019**) remediates its snapshot traversal (F01), interpreter startup trust (F02) and descriptor location (F03). Receipts from 0.4.1, 0.4.2, 0.5.0 and 0.5.1 are judged by the same v5 rules. A `kernel-foundation` receipt is valid only from 0.5.1.
- Amended by: **ADR-019** (01B-2A-R1). Where the two differ, ADR-019 wins.
- Execution status in Stage 01B-2A: **NOT EXECUTED.** No new code was imported or run. Kernel execution is **BLOCKED**: SQLAlchemy, psycopg, Alembic and Mako are not installed, and installing them was not authorized. See `docs/specs/kernel-foundation-dependencies.md`.

## D1 — A separate Kernel package, isolated from the legacy package

- **Location.** The Kernel lives in `orchestra/kernel/`. It imports nothing from the legacy `orchestra` modules, and it never imports a third-party module at import time; drivers are imported inside functions.
- **Sandbox loading.** The legacy `orchestra/__init__.py` is excluded from the sanitized snapshot. Inside the sandbox, `orchestra` is therefore a PEP 420 namespace package, so no legacy code runs.
- **Layers.**
  - `bootstrap/`: configuration and the container.
  - `domain/`: the value types `KernelId`, `UtcTimestamp` and `CostUnits`.
  - `infrastructure/`: connection, guard, catalog inventory, health and migration orchestration.
  - `runtime/`: deterministic fakes only.

## D2 — Fail-closed configuration

- **Keys.** The Kernel accepts exactly four keys:
  - `ORCHESTRA_KERNEL_ENV`: `local` or `test`.
  - `ORCHESTRA_KERNEL_SIDE_EFFECTS`: must be `disabled`.
  - `ORCHESTRA_KERNEL_TARGET_DESCRIPTOR`: must be the fixed path `/harness/trust/kernel/descriptor.json`, on the dedicated root-owned trust mount (ADR-019 F03; it was `/harness/pg/kernel/descriptor.json` in 0.5.0).
  - `ORCHESTRA_KERNEL_DATABASE_URL`: optional. If set, it must equal the URL derived from the descriptor.
- **Rejections.** The Kernel rejects:
  - unknown `ORCHESTRA_KERNEL_*` keys;
  - ambient DSN keys and provider key prefixes;
  - any `PGPASSFILE` outside the scratch tmpfs.
- **Descriptor trust.** The descriptor must be a regular, non-symlink file owned by uid 0 with mode 0444, inside a directory that is owned by uid 0 and not group- or other-writable. It is read with `O_NOFOLLOW`, with an inode check. Its keys are an exact set, and it must have no duplicate keys.
- **Order of checks.** Every rejection happens before any database contact. The CLI accepts exactly one command: `health`, `upgrade` or `downgrade`.

## D3 — One verified physical connection; identity before every mutation

- **One connection.** SQLAlchemy uses a `StaticPool` with a one-shot `creator`. Any reconnect raises `ReconnectDenied`. The driver is psycopg over the private Unix socket, with `autocommit=False` and `sslmode=disable`; there is no TCP.
- **The guard.** `MutationGuard.verify()` reads `kernel_identity.whoami()` (whose session user comes from `SESSION_USER`) plus the effective role `CURRENT_USER` (SQL special identity expressions, unqualified; corrected in Stage 01B-2A-R3) on that same connection and compares 12 fields against the trusted descriptor:
  - system identifier, nonce, database, data directory, socket directory and port;
  - postmaster start epoch;
  - session user and current user;
  - `server_addr` is NULL and the server is not in recovery;
  - the backend PID equals the driver's backend PID.
- **Process ancestry.** The backend's parent process must be the descriptor's postmaster.
- **What the guard refuses.** `mutate()` refuses autocommit, an unverified session and a changed backend.
- **Alembic.** Alembic receives the verified connection object, never a URL. `env.py` and the revision call `guard.assert_bound(connection)` before every statement.

## D4 — Roles and schemas

| Object | Owner / attributes | Purpose |
|---|---|---|
| `kernel_owner` | NOLOGIN, INHERIT | Owns `kernel` and `kernel_migrations` |
| `kernel_migrator` | LOGIN, NOINHERIT, member of `kernel_owner` | Migrations only, via `SET LOCAL ROLE kernel_owner` on the verified connection |
| `kernel_runtime` | LOGIN, NOINHERIT | `health` only: USAGE on `kernel`, SELECT on `kernel.kernel_info` and on the version table |
| `kernel` | created by revision 0001 | The migrated schema |
| `kernel_migrations` | created by the harness, AUTHORIZATION `kernel_owner` | The Alembic version table, outside the migrated schema |
| `kernel_identity` | created by the harness, owned by `postgres` | Provenance nonce and the SECURITY DEFINER `whoami()`; EXECUTE for the three Kernel roles only |
| `public.legacy_sentinel` | created by the harness | Simulated legacy data; the Kernel must never read or change it |

## D5 — Migration 0001 and its downgrade

- **Upgrade.** The upgrade creates only:
  - the `kernel` schema;
  - `kernel.kernel_info`, a singleton with four named constraints;
  - the singleton row;
  - the ACLs listed in the revision docstring.
- **Downgrade preconditions.** The downgrade first compares the live catalog with the exact expected inventory: schema ACL, relations, constraints, columns, functions, types, triggers, policies, rules and external dependents. Any difference raises `InventoryUnexpected` before the first DROP, and the whole transaction is rolled back.
- **Downgrade statements.** It then runs `DROP TABLE kernel.kernel_info RESTRICT` and `DROP SCHEMA kernel RESTRICT`. It never uses CASCADE.
- **Version table grant.** The SELECT grant on the version table is kept on downgrade. That table belongs to the migration metadata, and health must still be able to report `[]` at base.
- **`migrate()` wrapper.** `migrate()` accepts only an exact head or exact base pre-state, re-verifies the identity after the role switch and after the DDL, checks the exact post-state, and commits only then.

## D6 — The `kernel-foundation` harness mode

- **Fixed command.** `launcher.py kernel-foundation` takes no arguments.
- **Fixed probe order:**
  1. `sandbox_probe`;
  2. `resource_probe`;
  3. `kf_provision` (OS user postgres);
  4. `kf_trust_pg` (ADR-019 F03);
  5. `kf_inventory_before`;
  6. `kf_trust_kernel` (ADR-019 F03);
  7. `kernel_foundation` (OS user nobody, `ipc` seccomp profile, `/usr/local/bin/python3.13 -I -S -B` per ADR-019 F02, no arguments);
  8. `kf_inventory_after`;
  9. `pg_teardown`.
- **Sanitized snapshot.** It contains exactly 28 allowlisted files (`kernel_foundation.SNAPSHOT_ALLOWLIST`) and a manifest of SHA-256, size and mode. `.git`, `.env`, `pyproject.toml`, `CLAUDE.md`, the legacy `orchestra/__init__.py`, the legacy `tests/conftest.py` and every other legacy file are absent.
- **What the probe does.**
  - It verifies the startup contract, the snapshot and the sanitized dependency view before it imports anything outside the standard library (ADR-019 F02); the test manifest comes from the verified snapshot bytes (ADR-019 F01).
  - It runs pytest with a fixed argv: `-c tests/kernel/pytest.ini`, `--rootdir` set to the snapshot, `--confcutdir tests/kernel`, `-p no:cacheprovider`, and plugin autoload disabled.
  - Collection must equal `tests/kernel/MANIFEST.json`: 63 statically derived node IDs (the 57 from 01B-2A unchanged, plus 6 from 01B-2A-R1), with nothing skipped, xfailed or deselected.
- **Database inventory.** `kf_inventory_before` and `kf_inventory_after` compute a read-only digest of all non-Kernel state: roles, memberships, databases, schemas, relations, functions, sentinel rows, provenance, default ACLs, event triggers and extensions. The two digests must be identical.
- **Unchanged invariants.** Resource limits, seccomp profiles, namespaces and the cleanup and termination contracts are unchanged. The kernel mode uses the PostgreSQL mount policy of `postgres-smoke` plus the dedicated `/harness/trust` tmpfs (ADR-019 F03).
- **Dependency gate.** Every planned distribution must be approved, and a read-only, descriptor-relative dry run of the dependency view (RECORD hashes, versions, import names) must succeed. Otherwise the launcher exits with `EXIT_KERNEL_BLOCKED` (5) **before** creating any run directory, cgroup, namespace or database. It never imports a package to find its version.

## D7 — Mode-specific verification in both verifiers

The producer verifier (`evidence.py` and `receipt_semantics.py`) and the stdlib-only `independent_verifier.py`, which has its own constants and does not import the harness, each enforce:

- **Producer and fault.** A `kernel-foundation` receipt must come from producer 0.5.1 (ADR-019) and must have no fault injection.
- **Sections.** The `kernel_foundation` section must use contract `kernel-foundation-mode/1`, and `postgres_smoke` must be exactly `NOT_RUN_IN_THIS_MODE`.
- **No mode confusion.** A `self-test` or `postgres-smoke` receipt with a `kernel_foundation` section is invalid. A kernel receipt relabelled as another mode is invalid.
- **Exact sets.** The probe set and the evidence inventory must match exactly, including three new files: the snapshot manifest, the dependency manifest and the test manifest.
- **Recomputation.** Every `kf_*` label is recomputed from raw evidence:
  - the snapshot tree digest;
  - the allowlist;
  - dependency approval;
  - the manifest's node IDs against the probe's own stdout;
  - outcomes;
  - inventory digests and sentinel rows;
  - provisioner sessions;
  - descriptor trust;
  - teardown and cgroup membership.

## Consequences

- The Kernel cannot be qualified until a separate decision approves exact dependency versions and hashes and authorizes installing them (proposed as Stage 01B-2B).
- Changes to accepted 0.4.2 files are limited to the integration list in the Stage 01B-2A evidence (`incremental_vs_0.4.2.diff`).
