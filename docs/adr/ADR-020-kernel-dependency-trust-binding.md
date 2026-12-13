# ADR-020 — Kernel dependency trust binding: exact 12-distribution contract and wheel-to-runtime binding

- Status: **Proposed — source only, NOT EXECUTED** (Stage 01B-2A-R2, harness 0.5.2, receipt schema 5)
- Supersedes: the dependency part of ADR-019 F02 (`kernel-deps-view/1`, RECORD-based copy)
- Authorization: Stage 01B-2A-R2 directive (Chairman / Chief System Architect). Installation **not authorized**; Stage 01B-2B and Stage 02 **locked**.

## Context

In R1, the dependency view was built from each installed distribution's `RECORD`. The builder verified each file against the hash that the same RECORD stated. Anyone who can write to `site-packages` can modify a file and recompute its RECORD row, so the view would accept attacker bytes.

Four distributions also had no approved version (`None`), and Pygments, which pytest 9.1.1 requires, was missing.

Both verifiers judged versions by comparing `version` with `approved_version`, and both of those fields came from the receipt being verified.

The Architect has since reviewed Wheelhouse R2 (`ee077a32…`) and fixed a candidate lock (`d8a6bce0…`). The lock lists, for every distribution: wheel identity, wheel SHA-256, import names, and per-file SHA-256 and size of all 1,101 payload files. It has exactly one excluded file, the greenlet C header.

## Decision

1. **Fixed contract, embedded twice.** The 12 distributions, their versions, wheel filenames and wheel SHA-256s, import names, console scripts, payload count (1,101), payload tree digest (`c0c002ed…`), lock SHA-256 and the header exception are constants in two places:
   - `kernel_bootstrap` (producer side);
   - `independent_verifier`, re-stated in its own code with no harness import.

   Test D24 and the static audit check that the two copies agree with each other, with the lock, with `requirements-kernel-candidate.txt` and with `receipt-v5-contract.json`.
2. **Trusted lock artifact.** The lock ships verbatim as `tools/empire_harness/kernel_lock/kernel-wheel-candidate-lock.json` and is never regenerated. Every consumer accepts only bytes whose SHA-256 equals the embedded constant, and then re-checks the parsed content against the embedded tables:
   - the launcher reads it through `read_kernel_lock`, descriptor-relatively;
   - the probe reads it from `/harness/snapshot/kernel_dependency_lock.json`;
   - the producer semantic verifier;
   - the independent verifier, which reads its own copy next to its file.

   If the lock is missing or different, the consumer fails closed: `KernelBlocked` for the launcher and a controlled finding for the verifiers. Non-Kernel modes never read it.
3. **Binding rule.** A file enters the view only when its path is a lock payload path and its bytes equal the lock's SHA-256 and size. The installed `RECORD` is never a trust anchor. It is parsed only to classify installer output outside the site directory, and none of its out-of-site paths is ever opened.
4. **Five categories.** Every file below a locked distribution's dist-info, its import roots and its `.data` directory falls into exactly one category. Anything else is rejected.

   | Category | What it covers | Where it goes |
   |---|---|---|
   | original payload | lock payload files | copied into the view, mode `0444` |
   | `installer_metadata` | `RECORD`, `INSTALLER`, `REQUESTED` in the dist-info | recorded with hash; not copied; never establishes authenticity |
   | `installer_bytecode` | `__pycache__/*.pyc` under the distribution's package directories, or `__pycache__/<module>.cpython-313*.pyc` at the site root for its single-file modules | recorded; never read; never copied |
   | `installer_console_script` | `(../)+bin/<name>` RECORD rows, only for the reviewed console scripts (`py.test`, `pytest`, `pygmentize`, `alembic`, `mako-render`) | recorded; never opened |
   | `excluded_data` | the greenlet header (see 5) | recorded; never copied |

   No `.pth` file is processed, no console script or bytecode is copied, and no extra module or extension is accepted. The ambient `site-packages` is never on any import path.
5. **Greenlet header (exact exception).** The exception is fixed by every one of these values:

   | Field | Value |
   |---|---|
   | distribution | `greenlet` |
   | version | `3.5.6` |
   | wheel | `greenlet-3.5.6-cp313-cp313-manylinux_2_24_x86_64.manylinux_2_28_x86_64.whl` (`f98e8215…`) |
   | archive path | `greenlet-3.5.6.data/headers/greenlet.h` |
   | SHA-256 | `b33e6961…` |
   | size | 4755 |
   | wheel RECORD row | `…,sha256=sz5pYRSQqedgOt2AMgxLZdTjO-qcr_JMvgiEJR9IAJ8,4755` |

   It covers two layouts:
   - **Wheel layout** (a raw `greenlet-3.5.6.data/` directory in the site): the file is read and must match the SHA-256 and size exactly.
   - **Installer layout** (pip `../../../include/python3.13/greenlet/greenlet.h`, uv on this runner `../../../../include/...`, venv `include/site/...`): only the RECORD row is checked, for SHA-256 and size. The path is never followed.

   There is no general `.data` exemption: any other `.data` directory, scheme or file is rejected. The header never enters the view.
6. **Manifest `kernel-deps-view/2`.** The manifest is bound to the lock identity. It records, per distribution:
   - identity;
   - per payload file: `expected_sha256` from the lock, actual `sha256` and `size`;
   - exclusions by category;
   - category counts, the top-level map, the payload count, and the tree digest with its expected value.

   Both verifiers judge it against their own fixed contract and lock. They reject missing, extra, modified, substituted or fully rehashed records, unknown keys (including a fabricated `approved_version`), wrong versions or wheel hashes, and a section or probe output not bound to the lock SHA-256. Hashes prove integrity against the reviewed reference, not provenance.
7. **Execution gate.** `DEPENDENCY_PLAN` now holds all 12 pinned versions. That is candidate identity only. `kernel_foundation.KERNEL_RUNTIME_AUTHORIZED = False` keeps `dependency_plan_problems()` non-empty, so the launcher still exits `5` before creating anything. Only a reviewed source change under an explicit Stage 01B-2B authorization may open it.
8. **Versioning.** Harness 0.5.2, receipt schema 5, version-specific dispatch. `kernel-foundation` receipts are accepted only from 0.5.2, and 0.5.0 and 0.5.1 kernel receipts are rejected. Historical modes and receipts are unchanged.

## Consequences

- An attacker with write access to `site-packages` can no longer get modified bytes into the view by recomputing `RECORD`.
- The verifiers no longer trust receipt-stated versions or hashes.
- The view is exactly the 1,101 payload files: about 24.4 MB, stored at mode `0444`. It omits `RECORD` and `INSTALLER`, so `importlib.metadata.files()` returns `None` inside the probe. This runtime effect is untested (NOT EXECUTED).
- Strictness: an installer that writes other dist-info files (for example `direct_url.json` for URL installs) is rejected. The offline install proposal avoids that case.

## Alternatives (proposals, not implemented)

- **Wheel-direct view.** Build the view straight from the verified wheel archives, with no installation at all. This removes the installed tree from the trust path entirely, but it changes the construction method, so it needs Architect approval.
- **Disposable dependency prefix.** Install into `/opt/orchestra-kernel-deps/<lock-sha>` instead of the ambient site directory. See `docs/specs/kernel-foundation-offline-install-proposal.md`. `SITE_DIRS` is unchanged in R2.

## Residual risks

- The trust root is the lock bytes and the two embedded constants. A party able to change the harness source can change all of them. That is outside this ADR, under the existing source review.
- PEP 740 provenance is available for 7 of the 12 distributions and was verified cryptographically for none. The lock records reviewed identity, not publisher authenticity.
- The installed header and console scripts outside the site directory are never opened, so their on-disk bytes are unverified. They are non-importable and never in the view.
- Nothing in this ADR has been executed. D01–D26 are NOT EXECUTED.

## Amendment — Stage 01B-2A-R3 (harness 0.5.3)

The installed-site construction is superseded by ADR-021: `SITE_DIRS`, the binding of installed distributions, the five installer categories, the installed-layout header rule and the offline install proposal. The view is now built directly from the reviewed Wheelhouse R2.

What remains in force:
- the fixed lock and both embedded constant sets;
- the payload contract: 1,101 files, tree `c0c002ed…`;
- the exact greenlet header exception, now additionally requiring exactly one exact RECORD row and exactly one exclusion;
- the closed execution gate.

The manifest contract is `kernel-deps-view/3`. `kernel-deps-view/2` (0.5.2) receipts are no longer acceptable as kernel-foundation evidence.
