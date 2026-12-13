# Kernel dependencies — offline installation proposal (Stage 01B-2A-R2) — SUPERSEDED

> **Superseded by ADR-021 (Stage 01B-2A-R3).** The dependency view is built directly from the reviewed wheelhouse; no installation phase exists and pip is never invoked. This document is kept for history only and must not be executed.

**Status: PROPOSAL ONLY.**
- Installation is **NOT AUTHORIZED**.
- No command in this document was executed in Stage 01B-2A-R2.
- Stage 01B-2B is locked.

## Inputs (fixed, verified by SHA-256)

| Artifact | SHA-256 |
|---|---|
| `Orchestra_Empire_Kernel_Wheelhouse_R2.zip` | `ee077a32f607a4f942e27c8a81fd4d3dc16e668aab5d49b6fabcb79f2a734aae` |
| `tools/empire_harness/kernel_lock/kernel-wheel-candidate-lock.json` | `d8a6bce054159f47e41359a1951d7796171fb8354909be52fe2026a733cda355` |
| `tools/empire_harness/kernel_lock/requirements-kernel-candidate.txt` | `36d0d139dc0b12206ee85625665269c8c92d42593f4670f28745b14d8be8274d` |

Only the 12 wheels of Wheelhouse R2 are used. No index is contacted, no network is used, and no source distribution is built.

## Target (recommended): an isolated, disposable prefix

```
PREFIX=/opt/orchestra-kernel-deps/d8a6bce05415        # first 12 hex digits of the lock SHA-256
SITE=$PREFIX/lib/python3.13/site-packages             # the site directory the view would be BUILT FROM
```

- **Owner and permissions.** `root:root`, directories `0755`, files `0644`, no group or world write. The prefix must not exist before installation; never reuse one.
- **Import paths.** The prefix is never on `sys.path`, `PYTHONPATH`, a `.pth` file or `site` configuration. The Kernel probe still sees only the sanitized view, built from `SITE` and bound to the lock (ADR-020).
- **Required source change (minimal; part of a future authorized stage, NOT made in R2).** `kernel_foundation.SITE_DIRS = ("/opt/orchestra-kernel-deps/d8a6bce05415/lib/python3.13/site-packages",)`. The builder additionally pins the prefix owner as root and rejects group- or world-writable directories. Until then `SITE_DIRS` stays at the ambient `/usr/local/lib/python3.13/site-packages`.
- **Why not the ambient site directory.** 8 of the 12 distributions are already present there with an unknown origin (`INSTALLER=uv`; see the runner inventory). Their payload bytes match the lock, but installing on top of them would mix installer identities.

## Proposed command (DO NOT EXECUTE without authorization)

```
cd <verified extraction of Wheelhouse R2>/orchestra-kernel-wheelhouse-r2
/usr/local/bin/python3.13 -I -m pip install \
    --no-index --find-links ./wheels \
    --require-hashes --no-deps --only-binary=:all: --no-compile \
    --prefix /opt/orchestra-kernel-deps/d8a6bce05415 \
    -r /path/to/repo/tools/empire_harness/kernel_lock/requirements-kernel-candidate.txt
```

- **`-I`.** Ignores `PYTHON*` variables and the user site. `-S` cannot be used here because pip itself lives in the ambient site directory.
- **`--no-deps`.** The dependency closure is fixed by the lock; pip must not resolve anything.
- **`--no-compile`.** No bytecode is written. Bytecode generated later is only ever recorded as `installer_bytecode`.
- **Installer metadata.** The installer writes `RECORD`, `INSTALLER` and `REQUESTED`, which are expected. `direct_url.json` must not appear because the requirements use names, not URLs. If it appears, the builder rejects the distribution.
- **Header location.** The greenlet header is installed under `$PREFIX/include/python3.13/greenlet/greenlet.h` and recorded as `../../../include/python3.13/greenlet/greenlet.h`. This is the authorized installer-path exclusion.

## Pre-install verification (all read-only)

1. Recompute the SHA-256 of the wheelhouse ZIP, the lock and the requirements file. Compare them with the table above.
2. Extract the wheelhouse into a new, empty directory. Recompute every wheel's SHA-256 and size against the lock (`wheel_sha256`, `wheel_size`).
3. Read every wheel as a ZIP archive. Its members must be exactly payload + `excluded_data_files` + the wheel RECORD, with per-file SHA-256 and size equal to the lock. The R2 evidence `wheel_verification.txt` holds 4,547 checks, 0 failures.
4. Confirm that the interpreter is `/usr/local/bin/python3.13`, CPython 3.13.18, with an unchanged SHA-256 (runner inventory), and that pip is `26.2.1` from the ambient site directory.
5. Confirm that `$PREFIX` does not exist and that its parent is root-owned and not group- or world-writable.

## Post-install verification (read-only; still no import of an installed package)

1. Run `kernel_foundation.build_dependency_view(SITE, None)` as a dry run (lock-bound). It must return `kernel-deps-view/2` with:
   - 1,101 payload files;
   - tree `c0c002ed…`;
   - exclusions only in the four authorized categories.
2. Check the exclusions:
   - **Header:** exactly one `excluded_data` record for greenlet, `layout = installed`, path matching `(../)+include/python3.13/greenlet/greenlet.h`, size 4755.
   - **Console scripts:** only `py.test`, `pytest`, `pygmentize`, `alembic` and `mako-render`, under `$PREFIX/bin`.
3. Check the prefix itself: no `.pth`, `sitecustomize` or `usercustomize` file anywhere under it.
4. Record a fingerprint of the full `$PREFIX` tree (paths + SHA-256) as installation evidence.

## Rollback

The prefix is disposable. To roll back:

1. Remove `$PREFIX` completely (after the Architect approves the deletion).
2. Confirm that no other path changed. The ambient site directory and `/usr/local/bin` were never written.
3. Confirm the rollback by comparing the before and after fingerprints of `/usr/local/lib/python3.13/site-packages`, `/usr/local/bin` and `/usr/local/include`.

## Out of scope

- Executing any of the above.
- Opening the execution gate (`KERNEL_RUNTIME_AUTHORIZED`).
- Building the view directly from the wheels. That is an alternative construction method, proposed in ADR-020.
