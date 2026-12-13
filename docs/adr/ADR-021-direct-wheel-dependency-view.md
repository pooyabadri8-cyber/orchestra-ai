# ADR-021 — Direct-wheel dependency view

- **Status:** Proposed. Source only, **NOT EXECUTED** (Stage 01B-2A-R3, harness 0.5.3, receipt schema 5).
- **Supersedes:** the installed-site construction of ADR-020: `SITE_DIRS`, the binding of installed distributions, the five installer categories and the offline install proposal.
- **Keeps from ADR-020:** the fixed lock, the embedded constants and the execution gate.
- **Authorization:** Stage 01B-2A-R3 directive. Package installation is prohibited. Stage 01B-2B and Stage 02 are locked.

## Context

R2 bound an *installed* site directory to the Architect candidate lock. The installed tree, the installer and the installer's `RECORD` remained in the trust chain:
- 8 of the 12 distributions on the runner had been installed by `uv`, and their origin is unknown;
- the header was recorded at a path outside the site directory that did not exist.

Every payload byte the Kernel needs is already in the reviewed Wheelhouse R2 archive (`ee077a32…`). Installation therefore adds trust-chain components without adding content.

## Decision

The trust chain becomes:

**verified Wheelhouse → fixed lock → validated wheel payload → read-only dependency view → Kernel probe → independently verified receipt.**

### 1. Input

The archive must be exactly `Orchestra_Empire_Kernel_Wheelhouse_R2.zip`: 7,946,629 bytes, SHA-256 `ee077a32…`. It lives at the fixed location `/var/lib/orchestra-empire/kernel-wheelhouse`, which must be:
- owned by root, directory `0755` and file `0644`;
- not group- or world-writable;
- free of symlinks in every component.

The directory is pinned with a descriptor-relative walk. The archive is then read **once**, with these checks:
- regular file;
- bounded read;
- metadata unchanged during the read;
- every component re-checked against the inode that was read.

Size and SHA-256 are checked before any parsing. There is no URL, no network access, no member selection by the user, and no pip.

### 2. Outer archive

Opened from the in-memory bytes only. The central directory is validated before any member is decompressed:

| Check | Rule |
|---|---|
| member count | at most 64 |
| names | canonical and NFC; no absolute path, drive letter, backslash, NUL, or empty / `.` / `..` component |
| duplicates | none, also after NFC case-folding |
| entry types | regular files only (directory entries only as parents of files); symlinks and special files rejected |
| encryption | rejected |
| compression | stored or deflate only |
| sizes | declared per member at most 8 MiB, declared total at most 64 MiB |
| wheels | exactly the twelve lock filenames under `orchestra-kernel-wheelhouse-r2/wheels/`; any other `.whl` anywhere rejects the set |

Auxiliary members (scripts, manifests, the R2 proposal patch) are never decompressed. The archive's internal manifest is not an approval authority.

### 3. Each wheel

All checks run on in-memory bytes:

- wheel size and SHA-256 equal the lock and the embedded constants;
- the PEP 427 filename gives exactly the expected distribution and version;
- tags are within the five allowed CPython 3.13 / x86_64 / glibc ≥ 2.28 tags;
- the inner archive passes the same structural rules as the outer one: at most 4,096 entries, at most 16 MiB per entry, at most 96 MiB decompressed cumulatively across everything;
- the file-member set equals the lock's payload, plus the header for greenlet, plus RECORD — nothing missing, nothing extra;
- no unauthorized `.data` member and no startup hook;
- every member is decompressed with a bound and a CRC check;
- the original RECORD's SHA-256 equals the lock;
- RECORD is parsed strictly:

  | Property | Rule |
  |---|---|
  | encoding | UTF-8 CSV, three fields per row |
  | paths | canonical and unique |
  | coverage | every member exactly once |
  | digests and sizes | canonical `sha256=`, equal to the actual bytes |
  | RECORD's own row | empty digest and empty size |

- every payload file equals the lock's SHA-256 and size;
- METADATA name and version are correct;
- WHEEL has `Wheel-Version` 1.x, and its tags equal the filename tags;
- greenlet only:
  - header bytes are the fixed SHA-256 and 4755 bytes;
  - exactly **one** RECORD row for the header, and it equals the fixed text.

  Every other distribution has zero header exclusions.

### 4. Set-level checks

- No path is provided by two wheels.
- Top-level names are allowed: no collision with the standard library, the Kernel or startup hooks.
- There are exactly 1,101 payload files, with tree digest `c0c002ed…`.
- Any failure rejects the whole dependency set.

### 5. Construction from the same bytes

`load_verified_wheelhouse` is both the read-only preflight and the only source. `build_dependency_view` writes the **same in-memory payload bytes**, so there is no second read of any path and no window between verification and extraction.

The destination `<run>/snapshot/kernel_deps` is:
- fresh, empty and root-owned;
- written through `DestTree`: descriptor-relative and exclusive, with `O_EXCL | O_NOFOLLOW`;
- files `0444`, directories `0755`.

The view never contains the header, a wheel RECORD, a script, bytecode or a `.pth`. After writing, the completed destination is re-read descriptor-relatively and checked against the lock payload and the destination modes. Only then is the manifest returned.

### 6. Mount

The view lies inside the existing `/harness/snapshot` bind, `ro,nosuid,nodev`, enforced by the exact final mount policy. The probe additionally checks, before verification and before any third-party import:
- `ST_RDONLY` on the view;
- that the view is on the same device as the snapshot.

The mount is not `noexec`, so native extensions (`.so`) are not blocked by mount flags. Whether they actually load is a runtime fact, deferred to Stage 01B-2B. Mount restrictions were not weakened.

### 7. Manifest `kernel-deps-view/3`

| Field | Content |
|---|---|
| `source` | type `direct-wheel`, wheelhouse name, SHA-256 and size, wheel directory, input directory |
| `lock` | identity |
| `interpreter` | identity and flags |
| `view` | root, file and directory mode, owner, verified-after-write |
| per distribution | version, wheel filename and member, wheel SHA-256 and size, original RECORD SHA-256 and row count, dist-info, import names, payload `{sha256, size}`, header exclusions |
| totals | count, top-level map, tree digest |

Source archive metadata (wheel identity, RECORD identity) and destination modes are separate fields. Archive permissions are never reported as file modes, and no installation claims remain.

### 8. Verification

Both verifiers require all of the following, each using its own code and constants:
- exact lock and wheelhouse identity;
- direct-wheel source;
- exact wheel and RECORD identities;
- exact payload inventory;
- header cardinality: exactly one for greenlet, zero elsewhere;
- correct tree digest;
- strict keys and types;
- no duplicate JSON keys;
- consistency between launcher, probe, manifest and section.

The independent verifier imports no producer logic. A receipt cannot carry its own reference.

This is **structural verification of recorded evidence**. It does not re-read the wheelhouse, and self-reported evidence alone does not cryptographically prove that an extraction happened.

### 9. Versioning and gate

- Harness 0.5.3, schema 5.
- `kernel-foundation` receipts are accepted only from 0.5.3. 0.5.0–0.5.2 kernel receipts are rejected and are never reinterpreted.
- Non-Kernel modes are unchanged.
- `KERNEL_RUNTIME_AUTHORIZED = False` stays in force at both launcher entrypoints, before anything is read or created.

## Distinctions kept explicit

- **Content integrity.** Established against the fixed lock and constants: SHA-256 per wheel, RECORD and payload file.
- **Publisher authenticity.** Not established. PEP 740 provenance exists for 7 of 12 distributions and was cryptographically verified for none.
- **Runtime compatibility.** Not established. Native extension loading, psycopg against the system libpq, and package resources at runtime are Stage 01B-2B items.
- **Production security certification.** Not claimed.

## Tradeoffs

- Memory: about 8 MB of archive plus about 24.4 MB of payload, held during preparation.
- The view omits RECORD, INSTALLER and REQUESTED, so `importlib.metadata.files()` returns `None` in the probe. Entry-point discovery and plugin autoload are disabled; untested.
- The archive must be provisioned at the fixed location by an operator, as a root-owned file. That is an explicit, auditable step instead of an installation.

## Failure behaviour

Any failure raises `KernelBlocked`:
- before any run directory: the archive is read during preflight;
- or during construction: the manifest is never published.

PostgreSQL is not started, no third-party code is imported, and no Kernel workload is launched. Cleanup is limited to the run directory owned by the run (existing ownership rules), and diagnostics are bounded to the error message.

## Residual risks

- Nothing in R3 was executed; all new tests are NOT EXECUTED.
- The trust root is the lock bytes plus the two embedded constant sets in source.
- Provenance is unverified.
- `.so` payloads are trusted as reviewed binaries.
- The runner's `zipfile` and `zlib` implementations are part of the trusted computing base. They only parse; bounds are applied around them.
- The fixed input location must be provisioned correctly. Misprovisioning fails closed.
