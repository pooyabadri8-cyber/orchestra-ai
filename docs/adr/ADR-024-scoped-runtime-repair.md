# ADR-024 — Scoped runtime repair: trusted platform data, truthful failed receipts, authorized Kernel test edit (Stage 01B-2B-R3, harness 0.5.6)

**Status:** proposed for architect review.

## Context

The first live Kernel run of Stage 01B-2B-R2 (0.5.5) failed with 66 of 68 tests passing. The run was `20261212T134912Z-kernel-foundation-main-60b463fd`; it is kept as the red baseline. The causes:

1. **DEF-R2-01.** The import gate denied CPython's generated `_sysconfigdata__linux_x86_64-linux-gnu`, so the first live database test failed.
2. **DEF-R2-02.** Both verifiers refused the receipt, but they disagreed on whether it was structurally valid. The producer derived no-skip from "all phases passed", so it read a failure as a skip.
3. **DEF-K-01.** `MEMBER_SQL` used a `LIKE` pattern containing a literal percent sign through `exec_driver_sql`. SQLAlchemy passes an empty parameter mapping, so psycopg 3 parsed `%` as a placeholder.

## Decision

- **Exact trusted platform data.**
  - `platform_data_reference.py` records the module and is pinned in both verifiers.
  - The gate admits that one name, and only through `PinnedPlatformDataLoader`. The loader verifies the source's path (no symlink component), owner, mode, size and hash, then compiles those bytes; any `.pyc` is ignored.
  - Environment overrides, other names, prefixes and origins are refused.
  - The probe records what was consumed, and both verifiers check the record.
- **Truthful failed receipts.** Shape, no-skip, completeness and all-passed are separate facts, written independently in each verifier. Acceptance still requires all of them, plus every existing requirement. A probe claim that its evidence refutes is a contradiction in both verifiers.
- **Authorized test edit.**
  - `MEMBER_SQL` uses `pg_catalog.starts_with(m.rolname::text, 'kernel_') OR pg_catalog.starts_with(r.rolname::text, 'kernel_')`. Its semantics were confirmed on PostgreSQL 16.15, and the assertion is unchanged.
  - The Kernel reference is regenerated. The R2 reference is kept byte-identical as `kernel_trust_reference_r2.py`.
  - `tests/kernel/MANIFEST.json` is unchanged.
- **Version dispatch.** 0.5.5 receipts stay verifiable against their R2 references and inventory and are never fresh. 0.5.6 is the only fresh producer.

## Consequences

- A different runner or interpreter build needs a reviewed new platform-data reference.
- Any further Kernel source or test change needs a new authorization, reference and requalification.
- The inventory grows from 480 to 524 IDs. The R2 inventory file is kept for 0.5.5 receipts.
