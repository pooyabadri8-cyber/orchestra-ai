# Kernel foundation — dependency inventory and proposal (Stage 01B-2A)

Status: **BLOCKED for execution.** (Sections up to "01B-2A-R1 change" are the historical 01B-2A inventory; the binding contract is the 01B-2A-R2 section at the end.) Nothing was installed or downloaded, and no network was used. Every version below comes from a read-only scan of `*.dist-info/METADATA` files; no package was imported to find its version. The raw scan is in the Stage 01B-2A evidence (`dependency_inventory.json`).

## What the runner has today (2026-12-07)

| Component | `/usr/bin/python3.12` | `/usr/local/bin/python3.13` (approved interpreter) |
|---|---|---|
| pytest | absent | 9.1.1 |
| pluggy / iniconfig / packaging | absent / absent / 24.0 | 1.6.0 / 2.3.0 / 26.3 |
| greenlet | absent | 3.5.6 |
| MarkupSafe | absent | 3.0.4 |
| typing_extensions | absent | 4.16.0 |
| **SQLAlchemy** | absent | **absent** |
| **psycopg (3)** | absent | **absent** |
| **Alembic** | absent | **absent** |
| **Mako** (Alembic dependency) | absent | **absent** |

System packages (from dpkg status): `libpq5`, `postgresql-16` and `postgresql-client-16`, all at `16.15-0ubuntu0.24.04.1`. `libpq.so.5` resolves to `/usr/lib/x86_64-linux-gnu/libpq.so.5.16`.

The legacy `pyproject.toml` already declares `sqlalchemy>=2.0.30` and `psycopg[binary]>=3.1` for the legacy application, but neither is installed on this runner.

## Proposal (for a separate authorization; NOT applied)

1. **Target.** Install into `/usr/local/lib/python3.13/site-packages`, used only by `/usr/local/bin/python3.13`, which is the interpreter fixed in `kernel_foundation.APPROVED_INTERPRETER`. There is no virtualenv inside the sandbox.
2. **Distributions.**
   - `SQLAlchemy` 2.0.x, no lower than 2.0.30, matching the legacy floor.
   - `psycopg` 3.x, the pure-Python package that uses the system `libpq.so.5` (16.15). This avoids a vendored libpq in `psycopg-binary`. If the runner's libpq cannot be used, `psycopg-binary` is the alternative, and its bundled libpq version must be recorded.
   - `alembic` 1.x.
   - `Mako`, as a dependency of Alembic.
   - The existing `MarkupSafe`, `typing_extensions` and `greenlet` are reused at the versions above if the pinned packages accept them.
3. **Pins and hashes.** Exact versions and SHA-256 hashes are fetched and recorded at authorization time, with a `requirements-kernel.txt` installed using `--require-hashes --no-deps`. The full closure is listed explicitly. Hashes cannot be produced in this stage because network access was not authorized.
4. **Harness update.** After installation, the approved versions go into `tools/empire_harness/kernel_bootstrap.DEPENDENCY_PLAN` (re-exported by `kernel_foundation`), which today has `None` for the four missing packages, together with each distribution's approved top-level import names in `kernel_bootstrap.IMPORT_NAMES`. The launcher refuses the mode until every entry is approved and matches the installed `METADATA`. The receipt records the SHA-256 of every RECORD-listed file.
5. **Isolation.** The Kernel never imports a driver at module import time. The fixed probe imports pytest only after the snapshot is verified, with plugin autoload disabled. That disables third-party plugin auto-registration, so even an installed plugin package is not loaded.

## Proposed optional dependency group (not applied to `pyproject.toml`)

See `docs/specs/kernel-foundation-pyproject-proposal.toml`. `pyproject.toml` is part of the legacy project and was not modified in Stage 01B-2A.

## 01B-2A-R1 change (F02)

The probe no longer sees `/usr/local/lib/python3.13/site-packages` at all. The launcher copies only the RECORD-listed, hash-verified files of the approved distributions into a sanitized, read-only dependency view (`/harness/snapshot/kernel_deps`, manifest `kernel-deps-view/1`). The probe, started with `-I -S -B`, verifies that view before any third-party import (ADR-019).

## 01B-2A-R2 — exact 12-distribution contract and trust binding (harness 0.5.2; ADR-020)

Status: **candidate identity fixed; installation NOT AUTHORIZED; execution BLOCKED** (`kernel_foundation.KERNEL_RUNTIME_AUTHORIZED = False`). Nothing was installed, imported or executed in R2.

Fixed reference: `tools/empire_harness/kernel_lock/kernel-wheel-candidate-lock.json` (SHA-256 `d8a6bce054159f47e41359a1951d7796171fb8354909be52fe2026a733cda355`, shipped verbatim, never regenerated), produced from Wheelhouse R2 (`ee077a32…`). Requirements file: `kernel_lock/requirements-kernel-candidate.txt` (`36d0d139…`).

| Distribution | Version | Import names | Payload files | Console scripts |
|---|---|---|---|---|
| SQLAlchemy | 2.0.59 | sqlalchemy | per lock | — |
| psycopg | 3.3.9 | psycopg | per lock | — |
| alembic | 1.20.1 | alembic | per lock | alembic |
| Mako | 1.4.3 | mako | per lock | mako-render |
| MarkupSafe | 3.0.4 | markupsafe | per lock | — |
| typing_extensions | 4.16.0 | typing_extensions | per lock | — |
| greenlet | 3.5.6 | greenlet | per lock (+1 excluded header) | — |
| pytest | 9.1.1 | pytest, _pytest, py | per lock | py.test, pytest |
| pluggy | 1.6.0 | pluggy | per lock | — |
| iniconfig | 2.3.0 | iniconfig | per lock | — |
| packaging | 26.3 | packaging | per lock | — |
| Pygments | 2.21.0 | pygments | per lock | pygmentize |

Totals: 1,101 payload files (wheel RECORDs and the greenlet header excluded), about 24.4 MB, payload tree digest `c0c002edb01e5ead95f66bdbf1228dbc8407123c13f2bd7cc6ef48d09e41bd40`.

**Candidate vs authorization.** `kernel_bootstrap.DEPENDENCY_PLAN` holds the 12 pinned versions (no `None`). This identifies the reviewed candidate only. Installation requires a separate authorization (see `kernel-foundation-offline-install-proposal.md`). Execution additionally requires a reviewed change of `KERNEL_RUNTIME_AUTHORIZED`.

**Binding categories.** original payload (copied); `installer_metadata` (`RECORD`, `INSTALLER`, `REQUESTED`: recorded, never trusted); `installer_bytecode` (recorded, never read or copied); `installer_console_script` (RECORD rows `(../)+bin/<reviewed script>`: recorded, never opened); `excluded_data` (the greenlet header only). Anything else below a locked distribution is rejected.

**Greenlet header.** `greenlet-3.5.6.data/headers/greenlet.h`, SHA-256 `b33e69611490a9e7603add80320c4b65d4e33bea9caff24cbe0884251f48009f`, 4755 bytes, wheel `f98e8215…`, wheel RECORD row `…,sha256=sz5pYRSQqedgOt2AMgxLZdTjO-qcr_JMvgiEJR9IAJ8,4755`. Wheel layout: read and verified, never in the view. Installer layout (`(../)+include/(site/)?python3.13/greenlet/greenlet.h`): RECORD row SHA-256/size checked, path never followed. No general `.data` exemption.

**Runner observation (R2, read-only).** 8 of the 12 distributions already exist in `/usr/local/lib/python3.13/site-packages` (`INSTALLER=uv`, origin not established by this stage); their payload bytes match the lock (evidence `runner_existing_dist_vs_lock.txt`). SQLAlchemy, psycopg, alembic and Mako are absent. uv recorded the greenlet header as `../../../../include/python3.13/greenlet/greenlet.h`, a path that does not exist on disk.

## 01B-2A-R3 — direct-wheel dependency view (harness 0.5.3; ADR-021)

The R2 installed-site binding and the offline install proposal are **superseded**. There is no installation phase. The dependency view is built directly from the reviewed Wheelhouse R2 archive (`Orchestra_Empire_Kernel_Wheelhouse_R2.zip`, 7,946,629 bytes, SHA-256 `ee077a32f607a4f942e27c8a81fd4d3dc16e668aab5d49b6fabcb79f2a734aae`).

- **Input location.** `/var/lib/orchestra-empire/kernel-wheelhouse/`, root:root, directory `0755`, file `0644`, no symlinks. It is provisioned by an operator in Stage 01B-2B, and is not provisioned in R3.
- **Not used as sources.** Ambient `site-packages`, previously installed distributions, pip-generated RECORD files, user-controlled Python paths, unreviewed wheel directories, and the wheelhouse's own manifest or scripts.
- **Limits** (`kernel_foundation.ARCHIVE_LIMITS`):

  | Limit | Value |
  |---|---|
  | archive read | 16 MiB |
  | outer entries | 64 |
  | outer declared per member | 8 MiB |
  | outer declared total | 64 MiB |
  | wheel decompressed | 8 MiB |
  | entries per wheel | 4,096 |
  | per entry | 16 MiB |
  | cumulative decompressed | 96 MiB |

  The real artifact is well within these: largest wheel 3,437,003 bytes; largest payload file 2,151,392 bytes.
- **Allowed wheel tags.** `py3-none-any` and `cp313-cp313-manylinux{2014,_2_17,_2_24,_2_28}_x86_64`.
- **Header.** Exactly one exclusion, for greenlet 3.5.6 only, including its exact RECORD row. Zero for the other eleven distributions.
- **Static check of the real artifact.** An independent read-only script confirmed that the real archive satisfies every R3 structural rule (`real_wheel_structural_check.txt` in the R3 evidence: 139 checks, 0 failures). No wheel content was imported or executed.
