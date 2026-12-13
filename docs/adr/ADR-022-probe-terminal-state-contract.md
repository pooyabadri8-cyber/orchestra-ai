# ADR-022 — Probe terminal-state contract and fixed test inventory (Stage 01B-2B-R1, harness 0.5.4)

**Status:** proposed for architect review. Kernel runtime authorization remains CLOSED.

## Context

The 01B-2B qualification attempt (`STAGE_01B2B_FAILED`) found five problems:

1. **F01.** Both receipt verifiers accepted a probe record with `timed_out: true`, `killed_reason: "deadline"`, `exit_code: -9` inside a PASS receipt.
   - The producer recorded only some terminal fields.
   - The verifiers keyed probe records by name, so a duplicate could overwrite an earlier record.
2. **F02.** The Z06 fixture never produced an encrypted member: `zipfile.writestr` resets `ZipInfo.flag_bits`.
3. **F03.** The runner image's stdlib `sitecustomize.py` shadowed the startup-hook fixture.
4. **F04.** The regression ran on the host, where the two sandbox-only tests skip.
5. **F05.** The qualification itself had defects:
   - it ran a later gate (A06) after a failed one (A05);
   - it recorded listener counts from a missing `ss` as 0.

## Decision

1. **`probe-terminal/1` (receipt contract §9).**
   - Every reviewed (mode, probe) has an exact terminal state.
   - Only `self-test/containment_deadline` and `self-test/containment_flood` are intentional kills (`-9`).
   - Values are type-strict.
   - 0.5.4 command records carry `clean`, `reaped`, `drain_expired`, `stdin_complete`, `on_kill_error` and `session_leftovers` copied from the raw probe record. Each record is bound field by field to `files/bootstrap_result.json`.
   - The producer (`_required_evidence_complete`), the producer verifier and the standalone verifier enforce the same invariants. The standalone verifier restates them without importing producer code.
2. **Version dispatch inside schema 5.**
   - 0.4.1–0.5.3 receipts are checked on the fields they could contain, plus their raw records.
   - Only 0.5.4 receipts are `fresh_qualification_eligible`.
   - Kernel-foundation receipts are accepted only from 0.5.4.
   - 239 genuine historical receipts kept their result.
3. **Archive validation hardening, within scope.** `zip_index` now rejects:
   - a missing or malformed local header;
   - a local header that declares encryption;
   - local and central flag bits that differ.

   zipfile reads the encryption bit only from the central directory, so a local-only declaration had been accepted. This gap was exposed by the corrected fixtures; the failing evidence is preserved.
4. **Fixtures prove their condition in the serialized bytes.** ZIP flags are patched after writing. The startup-hook control uses a venv-confined resolver `.pth` so that site.py's own automatic `import sitecustomize` loads the fixture. The loaded file and marker ownership are asserted.
5. **Fixed test inventory.**
   - `inventory_contract.py` and `fixed_runner.py` define every test's mandatory context (`host`, `sandbox`, `both`) and refuse discovery drift and skips. There is no selector.
   - `self-test` runs the sandbox set. Both verifiers bind its report by inventory digest, selected count and the two mandatory sandbox tests.

## Consequences

- The fixed limits, seccomp, mounts, namespaces, deadlines, the dependency contract `kernel-deps-view/3`, the lock and the 68 Kernel tests are unchanged.
- A change to any test ID requires a reviewed change to the inventory, its digest and both verifiers' constants. This is intended.
- Proposal, not implemented: a full-stdlib digest in the trusted descriptor (see the evidence risk register).
