# ADR-019 — Kernel snapshot, interpreter and trust-boundary remediation (Stage 01B-2A-R1)

- Status: **Proposed** (Stage 01B-2A-R1 source; awaiting the Chief System Architect's review).
- Amends: ADR-018. ADR-014 to ADR-017 are unchanged.
- Harness: **0.5.1** (receipt schema **5**, unchanged). `kernel-foundation` receipts are accepted only from 0.5.1. The mode never executed under 0.5.0, so no 0.5.0 kernel receipt can exist; one claiming that version is rejected by both verifiers.
- Execution status: **NOT EXECUTED.** Source-only stage. Runtime validation is Stage 01B-2B, which remains locked.

## F01 — Snapshot path traversal and TOCTOU

**Threat.** The 0.5.0 code had three gaps:
- `check_inputs()`, `copy_kernel_snapshot()` and `test_manifest()` used path strings. `O_NOFOLLOW` on the last component does not stop a symlink in an intermediate component, so an attacker who controls a directory inside the repository could redirect the read to external content.
- A directory could be swapped between the `lstat` check and the `open`.
- `test_manifest()` re-read `MANIFEST.json` from the mutable repository after the snapshot was made.

**Decision.** A new standard-library-only module, `kernel_bootstrap.py`, provides:
- `open_dir_path()`: pins a canonical absolute directory by walking from `/`, opening every component with `O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC` relative to its parent.
- `read_file_at()`: reads a file relative to a pinned root descriptor.
  - Every component is opened `openat`-style. Intermediate components use `O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC`; the final file uses `O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK`.
  - Validation uses `fstat`, and bytes come from the descriptor.
  - Pre-read and post-read metadata must be equal: device, inode, mode, size, mtime, ctime, nlink, uid and gid.
  - After the read, every component must still resolve, from its pinned parent and without following symlinks, to the inode that was read. This detects parent or directory replacement.
- `DestTree`: an exclusive, descriptor-relative writer. The destination must be empty and owned. Directories are created with `mkdirat` and re-opened `O_NOFOLLOW`; foreign or injected entries are rejected. Files are created `O_EXCL|O_NOFOLLOW` with explicit ownership and mode.
- `verify_tree()`: a descriptor-relative walk plus the exact set and per-file hashes.

`kernel_foundation.copy_kernel_snapshot()` and `check_inputs()` use these primitives. The new `verify_kernel_snapshot()` re-reads the written snapshot and returns the test manifest parsed from the **verified snapshot bytes**, and those exact bytes are the evidence file. The allowlist (28 files) and the source evidence (SHA-256, size, mode) are unchanged, and there is still no recursive copying.

**Residual risk.** Content an attacker writes into the repository **before** the read is snapshotted faithfully. It is visible in the manifest hashes and covered by review, not by this mechanism. Root on the host is trusted.

## F02 — Python interpreter startup trust

**Threat.** `-I` does not disable `site`. `.pth` lines and `sitecustomize` / `usercustomize` can execute before the probe's first instruction, and third-party site-packages on `sys.path` allow shadowing and namespace collisions, including a foreign `orchestra`.

**Decision.**
- **Flags everywhere.** Every Python process of the mode starts with `-I -S -B` (`kernel_foundation.INTERPRETER_FLAGS`):
  - the launcher itself (`cmd_kernel_foundation` refuses otherwise);
  - the parent-side calibration subprocesses (`resources.calibrate(python_flags=…)`, used only in this mode);
  - the child bootstrap and the `privilege_drop` wrapper;
  - `sandbox_probe` and `resource_probe`;
  - `kernel_pg.py` and `trust_probe.py`, both of which refuse to run without the flags;
  - the Kernel probe.
  Other modes keep `-I -B` unchanged.
- **Sanitized dependency view.** The launcher builds `/harness/snapshot/kernel_deps`:
  - it holds only files listed in the RECORD of approved distributions, each RECORD SHA-256 verified;
  - `.pth`, caches and out-of-site scripts are excluded;
  - top-level names must be the approved import names (`kernel_bootstrap.IMPORT_NAMES`) and may not collide with the Kernel, the standard library, startup hooks or each other.
  Its manifest records the interpreter's realpath, SHA-256 and flags.
- **Controlled bootstrap in the probe.**
  1. Load `kernel_bootstrap.py` by file path (never via `sys.path`).
  2. Install `ImportGate` at `sys.meta_path[0]`, admitting standard-library names only.
  3. Check the startup contract: flags, interpreter identity and hash, standard-library-only `sys.path`, no `site` / `sitecustomize` / `usercustomize` module, no arguments.
  4. Verify the snapshot.
  5. Verify the dependency view.
  6. Set `sys.path` to the standard library plus the snapshot and the view, require `orchestra` to resolve to exactly the snapshot, and open the gate to approved names only.
  7. Import pytest.
  8. After the run, check that every loaded module lives in an allowed root.
- **Never used:** `site.addsitedir()`, ambient `PYTHONPATH` and user site.

**Residual risk.** The standard library and the interpreter binary come from the read-only `/usr` bind mount and are trusted; the binary's hash is recorded and checked. pytest's assertion-rewriting finder sits ahead of the gate, but it only handles the snapshot's test files, and the post-hoc location check covers it. The `IMPORT_NAMES` sets for the four not-yet-approved distributions are part of their future approval.

## F03 — Trusted descriptor parent ownership

**Threat.** `/harness/pg` is a tmpfs owned by the PostgreSQL OS user. Root ownership of `/harness/pg/kernel` did not stop that user from renaming or replacing the directory through its writable parent.

**Decision.**
- **New mount.** `/harness/trust` is an independent tmpfs: source `empire-harness-trust`, root:root `0755`, `nosuid,nodev,noexec`, `size=64k`, `nr_inodes=16`. It is wired into:
  - the private-root skeleton;
  - mount creation;
  - the expected mountpoint set;
  - the writable inventory;
  - the storage budget check;
  - an ownership check (`kf_trust_mount_owned_root`);
  - the exact final mount policy in both verifiers.
- **Writing.** The descriptor is written descriptor-relatively (directory root:root `0755`, file root:root `0444`, `O_EXCL|O_NOFOLLOW`).
- **First negative control.** `kf_trust_pg` proves that the PostgreSQL uid cannot create, rename, unlink, replace, chmod, symlink or mkdir there, relying on file permissions alone because it runs before sealing.
- **Seal.** The mount is remounted `ro,nosuid,nodev,noexec` (`kf_trust_mount_sealed_ro`).
- **Second negative control.** `kf_trust_kernel` proves that the Kernel uid can read the descriptor and can modify nothing.
- **Teardown.** The mount lives only in the child's private mount namespace. The parent checks its own mount table and the newroot removal (`kf_trust_mount_absent_after_teardown`).

**Kernel side** (`bootstrap/config.py`). The Kernel requires:
- the exact fixed path `/harness/trust/kernel/descriptor.json`;
- a descriptor-relative walk from `/` with `O_NOFOLLOW`;
- `/harness/trust` on its own device, with a mountinfo entry (`tmpfs`, `empire-harness-trust`, root `/`, matching `major:minor`, `nosuid,nodev,noexec`);
- root:root `0755` directories and a root:root `0444` file on that device;
- unchanged metadata and inode bindings across the read.

The socket and data-directory prefix (`/harness/pg/`) and the descriptor field and identity validation are unchanged.

**Residual risk.** Root inside the sandbox writes the descriptor and is trusted. Mount identity is taken from the kernel's mountinfo for the probe's own mount namespace.

## Evidence-format changes (schema 5, explicitly documented)

- Two new probes, `kf_trust_pg` and `kf_trust_kernel`, so V5 now lists 9 probes.
- Seven new required checks: `kf_startup_trusted`, `kf_dependencies_verified`, `kf_import_locations_trusted`, `kf_trust_mount_owned_root`, `kf_trust_mount_sealed_ro`, `kf_trust_negative_controls`, `kf_trust_mount_absent_after_teardown`.
- `files/kernel_dependency_manifest.json` is now the dependency view manifest (`kernel-deps-view/1`).
- `files/kernel_test_manifest.json` holds the exact snapshot bytes.
- The bootstrap result gains `trust_mount`. The kernel section gains `trust_seal` and `trust_probes`. Probe output gains `startup`, `dependency_tree_sha256`, `test_manifest_sha256` and `import_gate`.
- These changes apply only to `kernel-foundation` receipts, which are accepted only from 0.5.1. Existing modes, their receipts and the historical classification are unchanged.

## Changed accepted 0.4.2 files beyond 01B-2A

`resources.py` gains one optional keyword parameter, `python_flags` (default unchanged), on `calibrate()`. It is used only by the kernel mode. Every other change is in files already modified by 01B-2A or in new files.

## Amendment — Stage 01B-2A-R2 (harness 0.5.2)

The dependency part of F02 is superseded by ADR-020:
- the view is no longer built from installed `RECORD` hashes; every payload file is bound to the Architect candidate lock (`d8a6bce0…`);
- the manifest contract is `kernel-deps-view/2`; `kernel-deps-view/1` receipts (harness 0.5.1) are not acceptable as kernel-foundation evidence;
- `kernel-foundation` receipts are accepted only from 0.5.2; the section and the probe output gain `dependency_lock_sha256`, and the lock bytes are staged at `/harness/snapshot/kernel_dependency_lock.json`.

The F01 snapshot traversal, the F02 startup contract (`-I -S -B`, bootstrap by path, import gate, post-hoc location check) and the F03 trust mount are unchanged; D26 pins their source byte-for-byte against the R1 baseline.

## Amendment — Stage 01B-2A-R3 (harness 0.5.3)

- The dependency view is built directly from the reviewed wheelhouse (ADR-021).
- The probe additionally checks that the view lies on the read-only snapshot mount before verifying it.
- F01, F02 (startup, import gate) and F03 are unchanged. The R1 trust primitives remain byte-identical (pinned by test).
