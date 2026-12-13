# ADR-015 — Secure execution harness: security remediation (Stage 01B-1-R)

- Status: **Proposed** (Stage 01B-1-R; awaiting Chief System Architect review and Chairman approval)
- Amends: ADR-014 (secure execution harness). ADR-014 stays in force except where this ADR replaces a decision.
- Scope: `tools/empire_harness/` and `docs/` only. No legacy application code, tests, `pyproject.toml` or `CLAUDE.md` changes.
- Harness version: 0.2.0. Receipt schema: 2.

## Context

The Architect review of Stage 01B-1 found six gaps (R1–R6):

- host IPC endpoints were reachable from the probe;
- aggregate resource use and output size had no bounds;
- the run base had no local-storage provenance check;
- the PostgreSQL identity checks had a race at the bootstrap boundary;
- receipts could be internally consistent but still incomplete;
- some dangerous syscalls were missing from the deny-list.

The harness must stay a **trusted development/test harness for fixed, reviewed probes**. It is not a production sandbox for hostile agents.

## Decisions

### R1 — IPC confidentiality: private root view, private IPC namespace, AF_UNIX denial

- **Namespaces.** The child now also gets a private IPC namespace (`unshare --ipc`).
- **New root.** The bootstrap builds a new root on a small tmpfs and switches to it with `pivot_root`, then lazily detaches the old root. The view contains only:
  - read-only `/usr`;
  - a synthesized minimal `/etc` (allowlist);
  - a tmpfs `/dev` with only null/zero/full/random/urandom;
  - a fresh read-only `/proc`;
  - a read-only snapshot;
  - three size- and inode-bounded tmpfs areas (scratch, pg, quota).

  `/run`, `/var`, `/tmp`, `/dev/shm`, `/home`, `/mnt` and `/sys` do not exist in the view.
- **Socket scan.** Every run scans the whole view, skipping `/proc`, for socket inodes. If it finds any, the run fails closed with exit 88. The deliberate `visible-socket` fault run proves the check works.
- **Seccomp profiles.** There are now two:
  - `probe` denies `socket`/`socketpair` with `AF_UNIX`;
  - `ipc` allows them, for the IPC probe and the PostgreSQL roles, which need a local socket inside the view.
- **Parent-owned fixture.** The parent owns an IPC fixture: a pathname socket, an abstract socket and a marker token. It runs a positive control before and after the child. The child must fail to reach every endpoint. The abstract socket is unreachable because of the private network namespace, not because of seccomp.

### R2 — Aggregate resource containment and bounded execution

- **Cgroups.** The runner has no delegated cgroup v2 subtree; cgroup2 carries only hugetlb. Each run therefore creates cgroup v1 children for memory, pids, cpu, cpuacct and freezer, beneath the launcher's own cgroups:
  - memory 1 GiB (memsw equal);
  - pids 64;
  - cpu 1 CPU.

  The workload is attached before `exec`. Teardown is freeze → SIGKILL → thaw → rmdir.
- **Calibration.** Before every main run, calibration sub-cgroups prove that the kernel actually enforces each limit: a pids limit, an OOM kill at 64 MiB and CPU throttling. A configured value alone is not taken as proof.
- **Blocked case.** If any controller is missing, the run is `RESOURCE_CONTAINMENT_BLOCKED` (exit 4). RLIMITs are kept as per-process ceilings and are never used as a substitute for aggregate bounds.
- **Bounded execution.** All subprocess I/O goes through `bounded_io.run_bounded`:
  - streaming capture with a per-stream retention cap and a hard cap, beyond which the producer is killed;
  - a deadline that kills the whole session;
  - no signal is ever sent to a reaped PID or PGID.
- **Storage.** Evidence has a total cap. Scratch and quota areas have byte and inode bounds that are proven by ENOSPC.

### R3 — Local-storage provenance of the run base

The run base is accepted only if all of the following hold:

- **Filesystem.** It is on an allowlisted local filesystem (ext4, xfs).
- **Device.** The block device's rdev matches the mount's major:minor. The device has a sysfs entry and is not loop, nbd or rbd.
- **Mount.** The mount root is `/`; there are no nested mounts and no symlinks in the ancestry.
- **Ownership.** The directory is root-owned and not group- or world-writable.

The mount is resolved through the directory fd's `mnt_id`, not by matching path strings. The run directory is pinned by `(st_dev, st_ino)` and re-checked before every write and delete. Deletion is anchored to a directory fd.

### R4 — PostgreSQL identity without a bootstrap race

- **Independent facts first.** Before any SQL, the harness reads facts that do not come from the server:
  - the `pg_controldata` system identifier;
  - `postmaster.pid`;
  - the postmaster's `/proc` exe and cwd;
  - the socket path.
- **First session.** A read-only identity check compares the server's view with those facts, including that the backend's parent is the postmaster. Only then does mutation group 1 run.
- **Second session.** An explicit reconnect is re-verified the same way before group 2. After the provenance nonce exists, every later session verifies the full identity, nonce included, before it mutates anything.
- **Failure rules.** A non-zero close return code fails the run. A failure after any mutation is reported as "mutations may have been applied".
- **Teardown.** Teardown checks pid, data directory, start time, exe and cwd before it signals the postmaster.

### R5 — Receipt schema v2 and independent verification

- **Required content.** Receipts list the required checks for each mode and fault, the exact evidence inventory and the required proof sections (resources, IPC, provenance, FD hygiene, DB proof).
- **Strict verification.** Verification rejects:
  - duplicate JSON keys;
  - symlinks and special files;
  - unexpected or missing files;
  - incomplete or duplicate `SHA256SUMS` lines;
  - statuses that contradict the checks.
- **Version 1 receipts** are historical and never acceptance-eligible (exit 41).
- **Independent verifier.** `independent_verifier.py` imports nothing from the harness and restates the rules itself. A unit test checks that its tables do not drift from the producer's.

### R6 — Seccomp deny-list additions and FD hygiene

- **New denials:**
  - `io_uring_setup`, `io_uring_enter`, `io_uring_register`;
  - `userfaultfd`, `perf_event_open`;
  - `add_key`, `request_key`, `keyctl`;
  - `process_vm_readv`, `process_vm_writev`;
  - `pidfd_getfd`, `open_by_handle_at`.
- **Namespace creation.** `clone` is denied when any `CLONE_NEW*` flag is set; `clone3` returns ENOSYS. The rules are mirrored for x32, and a wrong architecture kills the process.
- **FD hygiene.** Before `exec`, the privilege drop closes every inherited descriptor above stdio with `close_range`, falling back to enumeration. Synthetic inherited descriptors prove this on every run.

## Consequences

- Each run costs about 10 s for self-test and 4 s for the PostgreSQL smoke. The full-view socket scan takes about 1.5 s for about 166k entries.
- **Residual risks** (see `tools/empire_harness/threat_model.md` §4):
  - `/usr` and a minimal `/etc` are still readable;
  - the cgroups are not explicitly delegated;
  - the bootstrap runs as root inside the namespaces;
  - there is no hypervisor boundary and no protection against kernel exploits;
  - hashes prove integrity, not authenticity.
- **Open question for the Architect:** should a delegated cgroup v2 subtree be required in a future stage?
- Stage 01B-2 remains LOCKED.
