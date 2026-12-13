# ADR-023 — Exact evidence binding and Kernel qualification controls (Stage 01B-2B-R2, harness 0.5.5)

**Status:** proposed for architect review.

## Context

01B-2B-R1 (0.5.4) left two evidence gaps:

1. **In-sandbox unit-test outcomes** were bound by count and two mandatory IDs only. A same-count substitution with linked digests rewritten was accepted (reproduced: `A1_repro`).
2. **The Kernel expected-test set** came from the receipt's own `kernel_test_manifest.json`. An internally consistent fabricated manifest was accepted (reproduced: `A2_repro`).

The live qualification gates Q08–Q13 also lacked raw observations beyond pytest's exit.

## Decision

- **Pinned pure-data trust references.** There are three: harness inventory, Kernel reference and runner reference.
  - Each is read at a fixed path, never imported, and checked against SHA-256 pins kept in the producer and, independently, in the standalone verifier.
  - All counts are derived from these references. No hand-maintained counts are duplicated.
- **Exact per-context ID equality.** It is required by:
  - the producer's success predicate;
  - the child's decision;
  - both verifiers, for 0.5.5.

  The 0.5.4 rule is retained only for historical classification.
- **Pinned Kernel manifest and snapshot.** The 68-ID manifest (bytes and structure) and the approved snapshot contents are pinned in launcher preflight, snapshot verification, the probe and both verifiers.
- **Per-phase collector.** It records setup, call and teardown for every node. A collection discrepancy is emptied before execution. Argv is fixed and uses `--assert=plain`.
- **Fixed qualification controls.** They live in `probes/kernel_qualification_controls.py` (loaded by path, stdlib-only at import). They run in the same unprivileged probe process after verification and pytest:
  - Q08 live identity;
  - Q09 native extensions;
  - Q10 the actual libpq mapping;
  - Q11 metadata and resources;
  - Q13 real Alembic rollback through the reviewed `migrate(..., run_alembic=...)` seam.

  There is no new CLI, privilege, mount or selector. Kernel sources, schema, revisions and the 68 tests are unchanged.
- **Strict JSON.** For 0.5.5, duplicate keys are rejected at acceptance-critical boundaries.
- **Readiness defect fixed.** After `pivot_root` the child repoints the package to the verified snapshot, so later submodule imports work.

## Consequences

- Any test-ID change needs a reviewed inventory change, which changes its pinned digest in both verifiers.
- A different runner needs a reviewed new runner reference.
- Kernel-foundation receipts are accepted only from 0.5.5.
