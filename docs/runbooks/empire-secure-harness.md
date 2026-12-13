# Runbook — Empire secure execution harness (Stage 01B-1, amended by 01B-1-R, 01B-1-R2, 01B-1-R3, the R3 formal contract closure and the ownership/deadline closure)

## Prerequisites (checked by `preflight`; nothing is installed by the harness)

- Linux x86_64, run as **root** in the session (needed to create namespaces and set up mounts).
- `/usr/bin/unshare`, `/usr/bin/mount`, `/usr/bin/umount` (util-linux ≥ 2.39 verified).
- `libseccomp.so.2` (2.5.5 verified) loadable by Python `ctypes`.
- Python 3 (3.12.3 target and 3.13.18 verified) — standard library only.
- `pivot_root` (util-linux), cgroup v1 controllers memory, pids, cpu, cpuacct and freezer writable
  beneath the launcher's own cgroups (otherwise `RESOURCE_CONTAINMENT_BLOCKED`, exit 4).
- The run base `/tmp/orchestra-empire-harness` on local ext4/xfs block storage (provenance gate).
- OS identity `nobody` (test processes) and, for the DB smoke test, `postgres` plus
  `/usr/lib/postgresql/16/bin/{initdb,pg_ctl,postgres,psql,pg_controldata}`.
- `/tmp` on a local, non-FUSE, non-platform filesystem; no FUSE mount outside
  `/mnt/attach`, `/mnt/user-data`, `/mnt/project`.

## Commands

From the repository root:

```bash
python3 -I -B tools/empire_harness/launcher.py preflight
python3 -I -B tools/empire_harness/launcher.py self-test
python3 -I -B tools/empire_harness/launcher.py postgres-smoke
python3 -I -B tools/empire_harness/launcher.py verify-receipt /tmp/orchestra-empire-harness/<run_id>/evidence/receipt.json
```

`self-test` performs six runs, each in fresh mount/net/pid/ipc namespaces and its own cgroups:

- one full probe run: privilege, seccomp, private view, write, PID, network, environment, IPC
  fixture, resource budget, deadline and output-flood containment probes; the forbidden-syscall
  probe with and without the filter; child/grandchild inheritance; and the unit tests run inside
  the sandbox as `nobody`;
- five deliberate failures (`ns-collision` 90, `unexpected-fuse` 92, `ipv6-unknown` 96,
  `inherited-secret` 97, `visible-socket` 88), each of which must stop before any probe starts.

It exits `0` only if the probe run is `PASS` and every deliberate failure is
`FAILED_CLOSED_AS_EXPECTED`.

## Safe usage rules

- Never run the legacy suite through this harness in Stage 01B-1; the harness has no command for it.
- Do not add a "run arbitrary command" option. New probes are new reviewed files plus a fixed
  bootstrap entry.
- Do not weaken a failing check to obtain a pass. A failing check means the environment changed:
  stop and report.
- The launcher prints a `WARNING:` line before creating namespaces or a disposable database.

## Failure modes

| Symptom | Meaning | Action |
|---|---|---|
| exit 10, `PREFLIGHT FAILED` | A prerequisite is missing (tool, libseccomp, root, safe `/tmp`, FUSE outside roots) | Fix the environment or report; nothing was started. |
| exit 3, `POSTGRES_SMOKE_BLOCKED` | PostgreSQL binaries or OS identity missing | Report; do not install in this stage. |
| child exit 90 | Child namespace equals parent (or fault injection) | Stop; investigate `unshare`. No mount was performed. |
| 91 / 92 / 93 / 94 | Propagation, unexpected FUSE, unmount, or mask verification failed | Stop; the platform mount layout changed. |
| 95 | Read-only seal failed or an unexpected writable mount remained | Stop; inspect `writable_inventory_root_view` in `bootstrap_result.json`. |
| 96 | Network not loopback-only, route present, or IPv6 state unknown | Stop; no probe was run. |
| 97 | Environment allowlist violated | Stop. |
| 98 | A probe or post-run check failed | Read `receipt.json → checks` and `files/probes/*`. |
| exit 40 on `verify-receipt` | Receipt or evidence changed or incomplete | Treat the run as untrusted. |
| exit 41 on `verify-receipt` | Schema v1, v2 or v3 receipt | Historical only; never acceptance evidence. |
| exit 4, `RESOURCE_CONTAINMENT_BLOCKED` | A controller is missing, the runner is not the authorized one, ownership/mapping/limits/swap/ancestors did not verify, or calibration failed — decided before any workload | Read `evidence/resource_qualification_failure.json` (`workload_started=false`). If `operator_intervention_required` is true, inspect the listed cgroup directories manually; never blanket-kill. |
| child exit 88 | A socket inode is visible in the private view | Stop; inspect `bootstrap_result.json → view`. |
| child exit 89 | Private root could not be built or verified | Stop. |
| run refused before start, provenance | Run base is not local, owned or stable storage | Fix the run base; never point it at shared storage. |

## Cleanup

Automatic per run: the PID-1 bootstrap exits (every process in the PID namespace dies), the
namespaces disappear, the launcher removes `snapshot/`, `scratch/` and `pg/` of **that run only** and
records the result. DB runs stop the exact postmaster PID/data directory first and verify no process,
socket or TCP listener remains. Evidence directories are kept until an operator removes them:

```bash
ls /tmp/orchestra-empire-harness/
rm -rf /tmp/orchestra-empire-harness/<run_id>     # only after the evidence has been exported/reviewed
```

## Evidence

Per run: `evidence/receipt.json` (schema v2; also `provenance.json`, `resources.json`, `ipc_fixture.json`, both seccomp profiles), `receipt.json.sha256`, `summary.txt`, `SHA256SUMS`,
`files/` (parent and child mount tables, bootstrap output and log, probe stdout/stderr, seccomp
policy spec and PFC dump, environment names, platform output listings, the `unshare` command).
Per command: a `*-session-*.json` record next to the run directories listing every run and status.
Values of environment variables, passwords and database contents are never recorded.

## Independent verification

```bash
python3 -I -B tools/empire_harness/independent_verifier.py <receipt.json> [...]
```

The independent verifier imports nothing from the harness. Use both verifiers; a receipt is acceptance
evidence only if both exit 0.

## Stage 01B-1-R2 notes

- Receipts are schema v3. Both verifiers recompute decisive facts from raw evidence; a receipt is acceptance evidence only if both exit 0 and the status is PASS / FAILED_CLOSED_AS_EXPECTED.
- A FAIL receipt that verifies is valid evidence of a failure, not of success.
- If a cleanup report says `operator_intervention_required`, the owned cgroups were left in place deliberately: check `cgroup.procs` of each listed directory, confirm the processes belong to the run, and remove them by hand. The harness never retries an unsafe sweep.

## Stage 01B-1-R3 notes

- Receipts are schema v4 (harness 0.4.0). Both verifiers require the exact qualification key set, parse the raw child mount tables and recompute the IPv6 state from the raw route evidence.
- `resources.termination` in every receipt shows the single shared budget (timeline, remaining time) and `sweep_attempts` (0 or 1). If a report says `operator_intervention_required`, the owned cgroups were preserved on purpose: inspect `cgroup.procs` of each listed directory before removing anything. The harness never attempts a second sweep.
- Audit remediation: cleanup never starts an `rmdir` after the shared deadline. If `destroy.removal_stopped_by_deadline` is true, the directories in `remaining_dirs` were preserved on purpose. Inspect them as above before removing anything by hand. Thaw is the only action still taken after the deadline.

## R3 formal contract closure notes (harness 0.4.1, receipt v5)

- `launcher.py --version` prints `empire-harness 0.4.1 (receipt schema 5)`.
- `verify-receipt` exit codes:
  - 0: valid v5 evidence (check `acceptance_eligible`);
  - 40: invalid, or a historical receipt whose integrity failed;
  - 41: historical (v1–v4) receipt whose integrity verified; never acceptance.
- `independent_verifier.py` exit codes: 0 (valid v5), 3 (historical, integrity verified), 1 (anything else). Its JSON output includes `historical`, `integrity_ok` and `acceptance_eligible`.
- If a receipt reports `destroy.ok = false`:
  - `destroy.remaining_dirs` lists the preserved owned directories;
  - `remaining_dirs_known = false` means the listing itself failed;
  - `vanished_dirs` lists directories that disappeared on their own;
  - inspect `cgroup.procs` in each before removing anything. The harness never attempts a second sweep, and never starts an rmdir or a signal after the deadline. Thaw is the only post-deadline action.
- A blocked run (no workload) records `cgroup_destroy.attempted = false` when nothing was created. That is not a cleanup success.

## Ownership/deadline closure notes (harness 0.4.2, receipt schema 5)

- `launcher.py --version` prints `empire-harness 0.4.2 (receipt schema 5)`. Both verifiers accept schema-5 receipts from 0.4.1 and 0.4.2 under the same rules.
- **Ownership:** a receipt is rejected if `cgroup_dirs` is not exactly `<controller hierarchy from the mount table><launcher cgroup>/empire-harness-<run_id>`. This applies even when the receipt and raw files agree. Never act on a path from a receipt: verification is read-only by design.
- **Deadline-denied members:** a sweep record lists `member_outcomes`. Members marked `deadline_denied` were deliberately not signalled because the shared deadline had passed. Their cgroups are preserved and need operator inspection. A `submitted` outcome whose `signals` event lies after the deadline means a submission authorised in time returned late (blocking syscall). That is expected and recorded.

## Kernel-foundation mode (harness 0.5.0, Stage 01B-2A)

- `launcher.py --version` prints `empire-harness 0.5.0 (receipt schema 5)`. Both verifiers accept schema-5 receipts from 0.4.1, 0.4.2 and 0.5.0 under the same rules. `kernel-foundation` receipts are accepted only from 0.5.0.
- `launcher.py kernel-foundation` is **not authorized to run** in Stage 01B-2A. Until the Kernel dependencies are approved and installed, it exits `5` (KERNEL_FOUNDATION_BLOCKED) without creating any run directory, cgroup, namespace or database.

## Kernel-foundation remediation (harness 0.5.1, Stage 01B-2A-R1)

- `launcher.py --version` prints `empire-harness 0.5.1 (receipt schema 5)`. `kernel-foundation` receipts are accepted only from 0.5.1.
- When authorized (Stage 01B-2B), the mode is started as `python3 -I -S -B tools/empire_harness/launcher.py kernel-foundation`; it refuses any other startup flags. The command is **not authorized to run** in Stage 01B-2A-R1.
- The trusted descriptor lives at `/harness/trust/kernel/descriptor.json` on a dedicated tmpfs inside the private root. `/harness/pg/` keeps only the PostgreSQL socket and data directory.

## Kernel-foundation dependency trust binding (harness 0.5.2, Stage 01B-2A-R2)

- `launcher.py --version` prints `empire-harness 0.5.2 (receipt schema 5)`. `kernel-foundation` receipts are accepted only from 0.5.2; other modes accept 0.4.1–0.5.2 under the unchanged v5 rules.
- `launcher.py kernel-foundation` is **not authorized to run**. Even with all 12 versions pinned, `KERNEL_RUNTIME_AUTHORIZED = False` makes it exit `5` (KERNEL_FOUNDATION_BLOCKED) before any run directory, cgroup, namespace or database exists.
- The trusted lock `tools/empire_harness/kernel_lock/kernel-wheel-candidate-lock.json` must ship with the harness and with `independent_verifier.py`. Without it, or with different bytes, the launcher blocks and both verifiers reject every kernel-foundation receipt; other modes are unaffected.
- Never edit, regenerate or reformat the lock or `requirements-kernel-candidate.txt`; any change is a new Architect review.
- Installation is a separate, unauthorized step; the proposal is `docs/specs/kernel-foundation-offline-install-proposal.md` (offline, `--require-hashes --no-deps --only-binary=:all: --no-compile`, disposable prefix).

## Direct-wheel dependency view (harness 0.5.3, Stage 01B-2A-R3)

- `launcher.py --version` prints `empire-harness 0.5.3 (receipt schema 5)`.
- `kernel-foundation` receipts are accepted only from 0.5.3. Other modes accept 0.4.1–0.5.3 under the unchanged v5 rules.
- `launcher.py kernel-foundation` is still **not authorized to run** (`KERNEL_RUNTIME_AUTHORIZED = False`, exit `5`).
- When authorized, it needs `/var/lib/orchestra-empire/kernel-wheelhouse/Orchestra_Empire_Kernel_Wheelhouse_R2.zip`:
  - root:root, directory `0755`, file `0644`;
  - SHA-256 `ee077a32…`, 7,946,629 bytes.

  If the archive is missing or different, the run blocks before any run directory exists. There is no fallback to installed packages.
- **Never** install the Kernel dependencies with pip for this mode.
- **Never** place the wheelhouse anywhere else, unpack it, or edit it. Any change is a new Architect review.
- The Stage 01B-2B steps are in `docs/specs/kernel-foundation-01B-2B-qualification-plan.md`.

## Stage 01B-2B-R2 (harness 0.5.5) — qualification runbook additions

1. **Inputs.** Verify the authoritative input hashes. Rebuild the candidate in a fresh copy. Check that `KERNEL_RUNTIME_AUTHORIZED = False`.
2. **Closed-gate regression.** All commands run from the repository root with `/usr/local/bin/python3.13`:
   - `-I -B tools/empire_harness/tests/fixed_runner.py --context host --top tools` → `ok: true`;
   - `-I -S -B tools/empire_harness/launcher.py self-test`, twice;
   - `-I -S -B tools/empire_harness/launcher.py postgres-smoke`;
   - `-I -S -B tools/empire_harness/launcher.py preflight`;
   - `-I -S -B tools/empire_harness/launcher.py kernel-foundation` → exit 5 (gate closed).
   - Then verify every receipt with `launcher.py verify-receipt` and `independent_verifier.py`.
3. **Observation.** Record host state with a read-only `/proc` observer before and after each run. An unreadable source is recorded as `UNAVAILABLE`, never 0.
4. **Authorized runs only.**
   - In a separate copy, apply the one-line gate patch.
   - Run `-I -S -B tools/empire_harness/launcher.py kernel-foundation` twice.
   - Verify both receipts with both verifiers.
   - Restore the gate to `False` immediately.
5. **Cleanup.** Remove only run-owned resources, proven by run ID and owner. Never delete broadly. Keep the wheelhouse unchanged.

## Stage 01B-2B-R3 (harness 0.5.6) — runbook additions

1. **Platform data.** Before any qualification:
   - Record the runner's platform-data module from a clean `env -i python3.13 -I -S -B` interpreter (name, path, SHA-256, size, owner and mode).
   - Compare it with `platform_data_reference.py`.
   - `kernel-foundation` preflight refuses the run if the source differs. A different interpreter build is a reviewed reference change, never an automatic regeneration.
2. **No environment overrides.** `_PYTHON_SYSCONFIGDATA_NAME`, `_PYTHON_SYSCONFIGDATA_PATH`, `_PYTHON_PROJECT_BASE` and `_PYTHON_HOST_PLATFORM` must be absent. The probe environment is built from scratch, and trust is refused if any of them is set.
3. **Reading a failed Kernel receipt.**
   - A structurally valid FAIL (both verifiers report no errors and no acceptance) is honest failure evidence.
   - A contradiction means the evidence is malformed or a claim is refuted.
   - 0.5.5 receipts are judged against `kernel_trust_reference_r2.py` and `inventory_contract_r2.py`, and are never fresh.
4. **Kernel reference.**
   - `kernel_trust_reference.py` pins the R3 snapshot. The only change from R2 is the authorized `test_f03_roles.py` edit.
   - `tests/kernel/MANIFEST.json` is unchanged (`b4787a3d…`, 68 IDs).
