# `kernel-foundation` mode — contracts (harness 0.5.3, Stage 01B-2A, remediated in 01B-2A-R1, -R2 and -R3)

Status: source only, **NOT EXECUTED**. Execution is BLOCKED on dependencies (see `kernel-foundation-dependencies.md`). The 01B-2A-R1 remediation (F01 snapshot traversal, F02 interpreter startup trust, F03 descriptor trust mount) is recorded in ADR-019. The 01B-2A-R2 dependency trust binding (exact 12-distribution lock, wheel-to-runtime binding, greenlet header exception, closed execution gate) is recorded in ADR-020. The 01B-2A-R3 direct-wheel dependency view (no installation, no ambient site-packages) and the identity-SQL correction are recorded in ADR-021.

## 1. Probe and snapshot contract

**Invocation.**
- The operator starts the parent as `python3 -I -S -B tools/empire_harness/launcher.py kernel-foundation`. The command refuses to start otherwise.
- Every Python process of the mode starts with **`-I -S -B`**: the child bootstrap, the `privilege_drop` wrapper, every probe, `kernel_pg.py`, `trust_probe.py` and the parent-side calibration subprocesses.
- The Kernel probe is `/usr/local/bin/python3.13 -I -S -B /harness/snapshot/empire_harness/probes/kernel_foundation_probe.py`, run via `privilege_drop` as uid `nobody` with seccomp profile `ipc`. It takes no arguments.

**Probe environment.** The probe environment is the child allowlist (`environment.BASE_KEYS`) plus exactly these keys (`environment.KERNEL_PROBE_KEYS`), checked by `kernel_probe_env_violations()`:

| Key | Value |
|---|---|
| `ORCHESTRA_KERNEL_ENV` | `test` |
| `ORCHESTRA_KERNEL_SIDE_EFFECTS` | `disabled` |
| `ORCHESTRA_KERNEL_TARGET_DESCRIPTOR` | `/harness/trust/kernel/descriptor.json` |
| `PGPASSFILE` | `/harness/scratch/home/pgpass` (0600, owned by the test user, removed after the probe) |

**Snapshot (F01).** The snapshot is at `/harness/snapshot/kernel_src` (read-only bind mount). It holds exactly the 28 files of `kernel_foundation.SNAPSHOT_ALLOWLIST`. The allowlist is unchanged from 01B-2A.

How the launcher builds it (`kernel_bootstrap`):
- **Pinning.** The repository root is pinned by walking its canonical absolute path from `/` with `O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC`.
- **Reading.** Each allowlisted path is opened component by component relative to the parent descriptor (`openat` semantics), with the same flags. The final file is opened `O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK`, validated with `fstat` (regular file, at most 16 MiB) and read from that descriptor.
- **Rejected while reading:**
  - a symlink in any component (including the root path);
  - a non-directory parent;
  - a non-regular final object;
  - `..`, `.`, an empty component or an absolute entry;
  - pre-read and post-read metadata that differ;
  - any component that no longer resolves to the inode that was read.
- **Writing.** The destination is written by `DestTree`. The destination root must be empty, owned by the expected identity and not group/other-writable. Directories are created with `mkdirat` and re-opened `O_NOFOLLOW`; entries not created by the writer (injected symlinks or directories) are rejected. Files are created `O_EXCL|O_NOFOLLOW` and set to `0444`.
- **Manifest.** `/harness/snapshot/kernel_snapshot_manifest.json` records `{contract, files: {rel: {sha256, size, mode, source_mode}}, count, tree_sha256}`.
- **Never copied** (their presence fails the run): `orchestra/__init__.py`, `tests/conftest.py`, `.git`, `.env`, `pyproject.toml`, `CLAUDE.md`.

**Test manifest (F01).** After writing, the launcher re-reads the snapshot descriptor-relatively (`verify_kernel_snapshot`) and checks:
- the exact file set;
- every hash;
- the tree digest.

It then parses `tests/kernel/MANIFEST.json` from **those verified snapshot bytes**, and the evidence file `files/kernel_test_manifest.json` is those exact bytes. The repository is never re-read for test selection.

**Dependency view (F02; lock-bound since R2; direct-wheel since R3 — ADR-021).** The launcher reads the fixed Wheelhouse R2 archive once from `/var/lib/orchestra-empire/kernel-wheelhouse` (root-owned, pinned, size and SHA-256 fixed), validates the outer archive and all twelve wheels in memory against the Architect candidate lock, and writes exactly the lock's payload from those same bytes into the sanitized view `/harness/snapshot/kernel_deps`:
- no ambient site-packages, installed distribution, installer `RECORD` or pip is involved;
- each wheel: identity, size and SHA-256; allowed CPython 3.13 / x86_64 tags; member set equal to the lock; strict original `RECORD` (SHA-256 equal to the lock, full coverage, canonical digests equal to the bytes); METADATA and WHEEL; every payload file equal to the lock's SHA-256 and size;
- the greenlet header: exact bytes and exactly one exact RECORD row, recorded as the only exclusion, never copied; no `.data` exemption exists beyond it;
- bounded decompression (per member and cumulative); no symlink, special, encrypted, duplicate or noncanonical member;
- files `0444`, directories `0755`, written exclusively and descriptor-relatively, then re-verified;
- top-level names must be the distribution's approved import names (`kernel_bootstrap.IMPORT_NAMES`) or its own dist-info;
- top-level names must not collide with the Kernel's top-level names (`orchestra`, `migrations`, `tests`), with the standard library, or with each other;
- `sitecustomize`, `usercustomize` and `site` are rejected.

The view's manifest is `/harness/snapshot/kernel_deps_manifest.json` (`contract kernel-deps-view/3`, bound to the lock and wheelhouse SHA-256, source `direct-wheel`). The exact lock bytes are staged as `/harness/snapshot/kernel_dependency_lock.json`; the probe accepts them only with `kb.KERNEL_LOCK_SHA256`. The manifest records the interpreter path, its realpath, its SHA-256 and the flags. **No site-packages directory is ever on the probe's `sys.path`.**

**Probe order.** No non-standard-library import is possible before step 5:
0. **Load the bootstrap and lock imports.** Load `kernel_bootstrap.py` by file path and install its `ImportGate` at `sys.meta_path[0]`. In phase `locked` it allows only standard-library names.
1. **Startup contract.** The probe checks:
   - `sys.flags.isolated == 1`, `sys.flags.no_site == 1` and `sys.dont_write_bytecode is True`;
   - the interpreter version is 3.13, and the interpreter path and binary SHA-256 equal the dependency manifest;
   - `sys.path` holds only the standard-library directories, with no `site-packages` or `dist-packages`;
   - `site`, `sitecustomize` and `usercustomize` are not in `sys.modules`;
   - there are no arguments.
2. **Snapshot.** Verify the snapshot descriptor-relatively: exact set, hashes, tree digest, forbidden paths absent, read-only. Then load the test manifest from the verified bytes.
3. **Dependency view.** Load the lock (exact bytes, embedded contract), check the manifest against the lock, then verify the view on disk: exactly the lock payload paths with the lock's SHA-256 and size, METADATA name and version, import names, collisions, and the fixed payload tree digest.
4. **Import paths.** Set `sys.path` to the standard library plus `[snapshot root, dependency view]`. `orchestra` must resolve to exactly `[/harness/snapshot/kernel_src/orchestra]`. The gate then opens for the approved import names plus `orchestra`, `conftest`, `kernel_testlib` and the manifest's test modules, and for nothing else.
5. **Run pytest** with a fixed argv: `-c tests/kernel/pytest.ini --rootdir <snapshot> --confcutdir tests/kernel -p no:cacheprovider -q tests/kernel`.
   - Plugin autoload is disabled.
   - `PYTEST_ADDOPTS`, `PYTEST_PLUGINS`, `PYTHONPATH` and `PYTHONSTARTUP` are removed.
6. **Post-hoc import check.** Every loaded module, by file or namespace path, must live in the standard library, the snapshot, the dependency view or the harness snapshot. No startup-hook module may be loaded.

The probe's checks are `kf_startup_trusted`, `kf_snapshot_manifest_verified`, `kf_dependencies_verified`, `kf_tests_collected_match_manifest`, `kf_no_skipped_or_deselected_tests`, `kf_tests_all_passed`, `kf_legacy_init_not_imported` and `kf_import_locations_trusted`. Its last stdout line is one JSON object.

**Trust mount and descriptor (F03).**
- **The mount.** `/harness/trust` is an independent tmpfs: source `empire-harness-trust`, `size=64k`, `nr_inodes=16`, `mode=0755`, uid 0, gid 0, `nosuid,nodev,noexec`. It is part of the private-root skeleton, the expected mountpoint set, the writable inventory, the storage budget check and the exact final mount policy (in both verifiers).
- **Writing the descriptor.** After `kf_provision`, the child (root) writes `kernel/` (root:root `0755`) and `descriptor.json` (root:root `0444`) descriptor-relatively, using `O_EXCL|O_NOFOLLOW`.
- **First negative control.** `kf_trust_pg` (PostgreSQL uid, run before sealing, so file permissions alone are under test) must fail to create, rename, unlink, replace, chmod, symlink or mkdir on the trust mount.
- **Seal.** The child remounts the trust mount `ro,nosuid,nodev,noexec` (`kf_trust_mount_sealed_ro`).
- **Second negative control.** `kf_trust_kernel` (uid `nobody`) must be able to read the descriptor and modify nothing.
- **PostgreSQL paths.** The PostgreSQL tmpfs (`/harness/pg`) never holds the descriptor. Its socket and data-directory prefix are unchanged.
- **Teardown.** The trust mount exists only in the child's private mount namespace. The parent checks that its own mount table after the run contains no `empire-harness-trust` and that the newroot was removed (`kf_trust_mount_absent_after_teardown`).

**Kernel-side descriptor validation (`orchestra/kernel/bootstrap/config.py`).** The Kernel requires all of the following:
- the exact fixed path;
- a descriptor-relative walk from `/` with `O_NOFOLLOW` on every component;
- `/harness/trust` on a device distinct from `/harness`;
- a `/proc/self/mountinfo` entry for `/harness/trust` with `tmpfs`, source `empire-harness-trust`, root `/` and a matching `major:minor`, plus `nosuid,nodev,noexec`;
- `/harness/trust` and `kernel/` both root:root `0755`;
- the file root:root `0444`, with all three on the same device;
- identical metadata before and after the read, and unchanged name-to-inode bindings.

The descriptor's own field and database identity validation is unchanged.

## 2. Mode-specific verification contract

Both verifiers implement every rule below independently. The producer side is in `evidence.validate_receipt` and `receipt_semantics._kernel_foundation`; the independent side is in `independent_verifier._current_receipt_findings` and `kernel_findings`.

| # | Rule |
|---|---|
| V1 | `mode == "kernel-foundation"` requires `harness.version ∈ {"0.5.3"}`. 0.5.0, 0.5.1 and 0.5.2 kernel receipts are rejected. |
| V2 | `fault_injection` must be `null`. |
| V3 | `kernel_foundation.contract == "kernel-foundation-mode/1"`, and `postgres_smoke == {"status": "NOT_RUN_IN_THIS_MODE"}`. |
| V4 | A receipt of any other mode containing `kernel_foundation` is invalid, so relabelling either way fails. |
| V5 | The probe command set equals `(sandbox_probe, resource_probe, kf_provision, kf_trust_pg, kf_inventory_before, kf_trust_kernel, kernel_foundation, kf_inventory_after, pg_teardown)`. |
| V6 | The evidence inventory is the base set, plus the child mount files, plus the probe streams, plus `files/kernel_{snapshot,dependency,test}_manifest.json`. It is exact. |
| V7 | Snapshot manifest file set == allowlist; the recomputed tree digest == manifest == receipt == the digest the probe reported. |
| V8 | **R3:** dependency view manifest `kernel-deps-view/3`, judged against each verifier's OWN fixed contract and trusted local lock (never against receipt-stated values; no duplicate JSON keys): source `direct-wheel` with the fixed wheelhouse name, SHA-256 and size; exact 12-distribution set; version, wheel filename and member, wheel SHA-256 and size, original RECORD SHA-256 and row count, dist-info and import names equal the lock; payload `{sha256, size}` set equals the lock exactly; greenlet has EXACTLY one header exclusion with the fixed path, scheme, SHA-256, size, RECORD row and row count 1, every other distribution zero; view root, file mode `0444`, directory mode `0755`, owner root and verified-after-write; count 1,101, top-level map and tree digest `c0c002ed…`; strict key sets and types; interpreter flags `-I -S -B`. The section's and the probe's lock and wheelhouse SHA-256 equal the fixed values and the section's source is `direct-wheel`. A missing or different trusted lock rejects the receipt (controlled finding). This is structural verification of recorded evidence; the verifiers do not re-read the wheelhouse. |
| V9 | The probe's own stdout (last JSON line) equals the bootstrap record for `collected`, `outcomes`, `snapshot_tree_sha256`, `dependency_tree_sha256`, `dependency_lock_sha256`, `dependency_wheelhouse_sha256`, `pytest_exit` and `checks`. |
| V10 | Collected == manifest node IDs exactly; none skipped, xfailed or xpassed; all passed; pytest exit 0. |
| V11 | Inventory before and after are both `ok`; digests and sections are equal; the sentinel is non-empty and unchanged; the Kernel roles are exact. |
| V12 | There are at least two provisioner sessions with a bootstrap identity and `close_rc == 0`; the descriptor is trusted; teardown is ok with no process or socket left; every PostgreSQL process was inside the run's cgroups. |
| V13 | Every `kf_*` and `pg_*` label that is `true` must be recomputed `true`, and PASS requires all of V7–V12 and V14–V16 to hold. |
| V14 | **F02:** the startup record has no violation and flags `isolated=1`, `no_site=1`, `dont_write_bytecode=true`. Every command record has `-I -S -B` for the wrapped interpreter, and for the wrapper where one exists. The dependency tree seen by the probe equals the manifest. There is no import-location violation. |
| V15 | **F03:** the trust mount is root:root `0755` on its own device (distinct from `/harness` and `/harness/pg`), with one `tmpfs` entry with source `empire-harness-trust` and `nosuid,nodev,noexec`. The seal remount returned 0 and the line shows `ro,nosuid,nodev,noexec`. Both trust probes report all 10 mutation attempts denied, the descriptor readable and unchanged, and the listing exact. The parent mount table after the run has no `empire-harness-trust`, and the newroot was removed. |
| V16 | All existing v5 rules apply unchanged: integrity, termination, ownership, mounts (the KF final policy is the PG policy plus `/harness/trust`), network, identity and cleanup. |

## 3. Role model and migration inventory

Unchanged from 01B-2A; see ADR-018 D4/D5. The only path change is that the descriptor moved from `/harness/pg/kernel/` to `/harness/trust/kernel/`. The socket directory and data directory stay under `/harness/pg/`.

| Role | super | inherit | login | createdb | createrole | bypassrls | replication | Member of |
|---|---|---|---|---|---|---|---|---|
| `kernel_owner` | f | **t** | f | f | f | f | f | — |
| `kernel_migrator` | f | f | **t** | f | f | f | f | `kernel_owner` (via `SET LOCAL ROLE` only) |
| `kernel_runtime` | f | f | **t** | f | f | f | f | — |

Revision `0001_kernel_baseline` creates:
- schema `kernel`;
- table `kernel.kernel_info` with four named constraints, the index `kernel_info_pkey` and one row;
- SELECT on `kernel_migrations.alembic_version` for the runtime role, which is kept on downgrade.

The downgrade runs an exact inventory diff, then `DROP TABLE kernel.kernel_info RESTRICT` and `DROP SCHEMA kernel RESTRICT`. It never uses CASCADE.

## 4. Threat-boundary delta (relative to harness 0.4.2, including 01B-2A-R1)

| Change | Boundary effect | Mitigation / residual |
|---|---|---|
| Fixed probe running pytest and Kernel code | New code runs as `nobody` under the `ipc` seccomp profile. | Same privilege drop, namespaces, cgroups and limits as before. Fixed argv. Autoload disabled. |
| Kernel source in the snapshot (F01) | Repository content enters the sandbox. | Exact allowlist, pinned descriptor-relative reads, TOCTOU binding checks, exclusive descriptor-relative writes, double hash verification, read-only mount, test selection from the verified snapshot only. Residual: an attacker able to rewrite the repository before the read (not during it) changes what is snapshotted, but the change is then visible in the manifest hashes. |
| Interpreter startup (F02) | `site` could run `.pth` and `sitecustomize` code before the first probe instruction. | `-I -S -B` everywhere in the mode, enforced and reported by the probe, `kernel_pg.py`, `trust_probe.py` and the launcher. Stdlib-only bootstrap loaded by path. No site-packages on `sys.path`. Import gate. Post-hoc module-location check. Residual: the standard library under `/usr/local/lib/python3.13` and the interpreter binary are trusted (read-only `/usr` bind; the binary's SHA-256 is recorded and checked). |
| Third-party packages | Larger trusted code base in the probe. | **R2:** only the 1,101 payload files of the 12 locked wheels, each equal to the Architect lock's SHA-256 and size (installed RECORD never trusted), in a sanitized read-only view; both verifiers judge against their own fixed contract. Execution stays blocked by `KERNEL_RUNTIME_AUTHORIZED = False`. |
| Trusted descriptor (F03) | Previously under `/harness/pg`, a tmpfs owned by the PostgreSQL OS user. | Dedicated root-owned `nosuid,nodev,noexec` tmpfs, sealed read-only after writing. The PostgreSQL uid is proven unable to mutate it. The Kernel checks mount identity, ownership, modes, same device and inode bindings. Residual: root inside the sandbox remains trusted. |
| Role passwords in a scratch passfile | Secret on disk inside the sandbox. | 0600, test-user owned, private scratch tmpfs, removed after the probe, scrubbed from evidence. |
| Versions 0.5.0–0.5.3 accepted for schema-5 receipts | The producer set grows. | Same v5 rules. The kernel mode is valid only from 0.5.3. Mode confusion is rejected by both verifiers. |

## 5. Expected test matrix (NOT EXECUTED)

| Group | Tests | Live | Scope |
|---|---|---|---|
| F01 | 19 | 0 | Configuration rejection, descriptor trust rules, CLI fixed commands. **R1:** trust mount path, mount identity, descriptor outside the mount, symlink substitution, wrong mount identity |
| F02 | 15 | 3 | Identity guard. **R3:** special identity expressions, session vs effective role, wrong role/session rejected, failed validation prevents mutation (4 synthetic + 1 live) |
| F03 | 4 | 4 | Roles (unchanged) |
| F04 | 4 | 4 | Migrations (unchanged) |
| F05 | 5 | 1 | Health (unchanged) |
| F06 | 9 | 0 | Fakes and types (unchanged) |
| F07 | 6 | 6 | Isolation. **R1:** descriptor readable but not writable by the Kernel uid; PostgreSQL tmpfs does not hold it |
| F08 | 6 | 0 | Failures (unchanged) |
| Harness F01 (R1) | 16 | — | `tools/empire_harness/tests/test_kernel_snapshot_traversal.py` |
| Harness F02 (R1, dependency-view class re-targeted in R2) | 17 | — | `tools/empire_harness/tests/test_kernel_interpreter_trust.py` |
| Harness R3 S/A/Z/H/V (supersedes R2 D01–D26; mapping in the R3 evidence) | 52 | — | `tools/empire_harness/tests/test_kernel_dependency_trust.py` (fixtures: `kernel_lock_fixtures.py`) |
| Harness F03 (R1) | — | runtime | `kf_trust_pg` and `kf_trust_kernel` negative-control probes, plus Kernel F01 and F07 tests, plus mode-contract cases |
| F09 / F10 | 41 | — | `tools/empire_harness/tests/test_kernel_foundation_contract.py`: positive control and constant agreement, 27 + 12 rejection cases |

All 57 Kernel test IDs from 01B-2A are preserved unchanged. 01B-2A-R1 adds 6 and 01B-2A-R3 adds 5 (F02 identity SQL), for 68 in total. Every test is critical, and the expected outcome is `passed`.
