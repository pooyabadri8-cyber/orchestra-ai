# Empire secure execution harness — threat model (Stage 01B-1, amended by 01B-1-R, 01B-1-R2, 01B-1-R3, the R3 formal contract closure and the ownership/deadline closure)

Scope: the harness in `tools/empire_harness/`, as implemented and measured on 5 December 2026
(Ubuntu 24.04.5, kernel 6.18.44 x86_64, util-linux 2.39.3, libseccomp 2.5.5, Python 3.13.18,
PostgreSQL 16.15). Every control below is labelled **VERIFIED** (direct evidence in a run receipt) or
**ASSUMED / NOT VERIFIED**.

## 1. Assets

| Asset | Why it matters |
|---|---|
| Parent/session namespaces and mount table | The platform session must not be modified by any test run. |
| Platform-managed mounts (`/mnt/attach*`, `/mnt/user-data*`, `/mnt/project`) | User deliverables and project data; a test must neither read nor write them. |
| Host filesystem (`/`, `/tmp`, `/etc`, …) | Shared by every session process. |
| Parent-owned evidence directory | The audit record of each run; must not be forgeable by the code under test. |
| Production credentials in the parent environment | Provider keys, messaging tokens, cloud and Git credentials, DSNs. |
| Network egress | No external side effects are allowed in this stage. |
| Any existing PostgreSQL service/data | The legacy suite once targeted `localhost:5432` with destructive operations. |

## 2. Adversary / failure model

1. **Buggy or hostile test code** running as the test process (future agent code, a dependency, or a
   test with destructive defaults such as the legacy `DROP DATABASE … WITH (FORCE)`).
2. **Harness mistakes**: a mount operation applied in the wrong namespace, a silent fallback, an
   incomplete check reported as success.
3. **Environment drift** between boots (e.g. the platform re-enabling IPv6 or adding a FUSE mount).

Out of scope: kernel exploits, hypervisor escape, a malicious root user in the parent session,
supply-chain compromise of system binaries, physical attacks.

## 3. Controls and their status

| Threat | Control | Status |
|---|---|---|
| Mount change leaks into the session | Fresh mount namespace per run; first action compares child vs. parent `mnt/net/pid` IDs and exits 90 before any mount; every mount call re-runs that guard; `--make-rprivate /` and a check that no `shared:`/`master:` peer remains | VERIFIED (receipts; deliberate `ns-collision` run exits 90 with zero mount calls; parent mountinfo SHA-256 identical before/after every run) |
| Test reads/writes platform data | Child-only, deepest-first `umount` of every mount under the protected roots; each root covered by an empty `ro,nosuid,nodev,noexec` tmpfs; FUSE outside the roots is a hard failure | VERIFIED (protected paths absent or empty/read-only/`W_OK=false` from both root and unprivileged views; `unexpected-fuse` run exits 92) |
| Test writes anywhere on the host | Every other reachable mount (including `/`, `/dev`, `/sys`, cgroups, `/proc`, `/run/*`) is re-mounted read-only **in the child only**; only the per-run scratch bind (and, for the DB run, the PostgreSQL-owned area) stays writable | VERIFIED (unprivileged write attempts at every reachable mountpoint: `EROFS`/`EACCES` everywhere except scratch) |
| Test forges evidence | Evidence directory is parent-owned `0700`, masked by an empty read-only tmpfs inside the child, and written only by the parent after the child tree exited | VERIFIED (write attempt → `EROFS`; `verify-receipt` detects tampering in unit tests) |
| Test removes masks / remounts | No capabilities (all five sets zero), `no_new_privs=1` (setuid `umount` is inert), seccomp denies `mount`, `umount2`, `move_mount`, `open_tree`, `fsopen`, `fsconfig`, `fsmount`, `fspick`, `mount_setattr`, `pivot_root`, `chroot` | VERIFIED (`umount /mnt/user-data` → rc 32, mask still present; forbidden-syscall probe) |
| Test creates/enters namespaces (incl. unprivileged user namespaces, which this kernel allows) | seccomp denies `setns`, `unshare`, `clone` with any `CLONE_NEW*` bit, and returns `ENOSYS` for `clone3` so libc falls back to `clone` | VERIFIED; 23/31 denials are attributable to the filter by a negative-control run without the filter (the other 8 are already `EPERM` from missing capabilities) |
| Filter bypass through another ABI | libseccomp bad-arch action = KILL (i386 via `int 0x80`); rules mirrored for x32 | VERIFIED for configuration (PFC dump, bad-arch `0x0`); kernel has `CONFIG_X86_X32_ABI` unset, so x32 is not reachable here |
| Escalation via ptrace/bpf/modules/kexec/reboot/swap | Denied by seccomp and by missing capabilities | VERIFIED |
| Process escapes the run | Fresh PID namespace; the bootstrap is PID 1, so every descendant is killed when it exits; `unshare --kill-child`; host `/proc` scanned afterwards for any process in the child PID namespace or carrying the run ID | VERIFIED |
| Credential leakage | Child environment built from constants only; parent values never read; only names of removed secret-like variables are recorded; evidence writer refuses content matching secret patterns and redacts the run's own DB passwords | VERIFIED (`inherited-secret` run exits 97; evidence scans clean) |
| Network egress | Fresh network namespace, loopback interface only and left down, empty IPv4 route table, IPv6 classified per run (here: disabled by boot parameter, `AF_INET6` → `EAFNOSUPPORT`); any external/default route or unknown IPv6 state fails the run; no external probe is made | VERIFIED for this boot; `ipv6-unknown` run exits 96 |
| Destructive DB operation on the wrong server | Fresh cluster per run under the run's own directory; Unix socket only (`listen_addresses=''`); identity (system identifier, nonce, database, data directory, socket directory, port, session user) checked on the **same** connection before every mutation; runtime role is not superuser/owner/member; stop uses the exact PID + data directory | VERIFIED (PostgreSQL smoke receipt; stub tests prove a mismatch sends no mutation) |
| SysV IPC crossing into the host | `--ipc` namespace (PostgreSQL selected `sysv` dynamic shared memory) | VERIFIED (ipc namespace id differs from parent; inherited by descendants) |
| Host Unix-socket / shm endpoints reachable (R1) | `pivot_root` into a minimal private view (no `/run`, `/var`, `/tmp`, `/dev/shm`, `/home`, `/mnt`, `/sys`); full-view socket-inode scan fails closed (88); private net ns makes abstract sockets unreachable; probe seccomp profile denies `AF_UNIX`; parent-owned fixture with positive controls before/after | VERIFIED (fixture pathname socket/dir/marker → ENOENT, abstract → ECONNREFUSED; `visible-socket` run exits 88) |
| Resource exhaustion of the host (R2) | Per-run cgroup v1 children (memory 1 GiB incl. swap, pids 64, cpu 1 CPU, freezer) with kernel-enforcement calibration; bounded output capture with hard-cap kill; session-wide deadline kill; tmpfs byte/inode budgets; evidence total cap; RLIMITs as per-process ceilings only | VERIFIED (calibration: pids limit, OOM kill at 64 MiB, CPU throttling; flood probe killed at hard cap; deadline probe tree gone) |
| Run base on remote/shared/aliased storage (R3) | Provenance gate: allowlisted local fs, rdev↔mount match, not loop/nbd/rbd, mount root `/`, no symlinks/nested mounts, root-owned; run dir pinned by (dev, ino) and re-checked before writes/deletes | VERIFIED (fixture tests for nfs/cifs/9p/virtiofs/fuse/overlay/loop/bind alias; live check ok) |
| Wrong DB server at the bootstrap boundary (R4) | Independent facts (pg_controldata, postmaster.pid, /proc exe/cwd, socket) read first; read-only identity check incl. backend parent = postmaster before mutation group 1; explicit re-verified reconnect before group 2; full identity incl. nonce afterwards; close rc checked | VERIFIED (stub tests: any mismatch → zero mutations; DB receipts) |
| Incomplete or forged receipts accepted (R5) | Schema v2: per-mode required checks, exact inventory, proof sections, duplicate-key/symlink/special-file rejection, full SHA256SUMS coverage; v1 historical (exit 41); standalone independent verifier | VERIFIED (unit tests; tamper runs rejected by both verifiers) |
| Kernel interfaces outside the reviewed set (R6) | Added denials: io_uring*, userfaultfd, perf_event_open, keyring calls, process_vm_*, pidfd_getfd, open_by_handle_at; inherited FDs closed with `close_range` before exec | VERIFIED (forbidden-syscall probe; synthetic FDs 3–6 and 900 absent in probe) |

## 4. Residual risks (accepted for this stage, to be reviewed)

0. **Read confidentiality is not certified.** `/usr` (including `/usr/local`) and a minimal
   synthesized `/etc` stay readable in the private view.
1. **Kernel attack surface.** Namespaces + seccomp deny-list are not a VM boundary; a kernel bug
   reachable through allowed syscalls could break isolation. A strict allow-list or a micro-VM is a
   later option.
2. **Trusted bootstrap runs as root in the child.** It is small, fixed and audited, but a bug in it
   runs with full capabilities inside the child namespaces.
3. **`/dev/null`-style device writes remain possible** on the read-only `/dev` (device nodes are
   not subject to the mount's read-only flag); no device beyond the defaults is created.
4. **IPv6 policy is boot-dependent.** The harness re-verifies each run; if the platform enables
   IPv6 with external routes, runs fail closed rather than adapt.
5. **Deny-list seccomp.** New namespace/mount syscalls added by future kernels would be allowed
   until added to the policy (policy hash and PFC dump make the reviewed set explicit).
6. **PostgreSQL durability is not tested.** No crash-recovery, WAL-replay or storage claim.
7. **Single-VM evidence.** Evidence is produced by the same machine it describes; independent
   review of the receipts is required before acceptance.
8. **Cgroups are not explicitly delegated.** No cgroup v2 subtree is delegated on this runner; per-run
   cgroup v1 children are created beneath the launcher's own cgroups and enforcement is calibrated per run.
   A delegated subtree is an open Architect decision.
9. **Pathname sockets vs. seccomp.** seccomp cannot inspect `sockaddr`; pathname-socket confidentiality
   relies on the private view and the socket scan. Processes in the `ipc` profile may use AF_UNIX inside the view.
10. **Not a hostile-agent sandbox.** This is a trusted development/test harness for fixed, reviewed probes.

## 5. Stage 01B-1-R2 amendments (see ADR-016)

| Threat | Control | Status |
|---|---|---|
| Workload runs under an unverified or ineffective resource envelope (G1) | `resources.qualify()` before `unshare`: authorization record + runner signature, ownership/inode, controller mapping, no outside writes, exact effective limits, swap bounded, ancestors not lower, contained calibration under all five controllers; failure -> `RESOURCE_CONTAINMENT_BLOCKED`, no workload, no DB | VERIFIED (gate unit tests: run_bounded/provision never called; real runs record the qualification) |
| Termination stalls or signals a foreign/reused PID (G2) | Absolute non-resettable deadlines, bounded waits, non-blocking bounded stdin, recorded hook errors; cgroup sweep only on a verified FROZEN, stable, consistent set, via pidfd + cgroup identity check; unknown membership = failure | VERIFIED (mocked clock/selector/process/cgroup tests; tiny real subprocesses) |
| Hash-consistent forged receipt accepted (G3) | Semantic recomputation from values and raw evidence in both verifiers; producer validates semantics before writing | VERIFIED (UID 0, 1 TiB, combined, and 20+ negative cases rejected by both) |

Residual risks added: (11) authorization of cgroup v1 rests on the recorded Chairman/Architect permission plus a runner signature check, not on a platform delegation; (12) a descendant that leaves its session and closes its pipes is invisible to `bounded_io` and is contained only by the PID namespace and cgroup sweep; (13) semantic verification cannot detect a total, self-consistent fabrication of all unsigned evidence.

## 6. Stage 01B-1-R3 amendments (see ADR-017)

| Threat | Control | Status |
|---|---|---|
| A qualification check silently omitted, renamed or mistyped in a hash-consistent receipt (G3-A) | Exact 8-key main/fault contracts in both verifiers; literal Booleans; unknown keys invalid for every status; `ok` recomputed | VERIFIED (16 single-key removals, value/mode tampers, all rejected by both) |
| Child mount view misreported while hashes match (G3-B) | Strict independent mountinfo parsers; inherited FUSE policy; mask proof; exact mode-specific final allowlist with fstype/flags/propagation; cross-checks with bootstrap copies | VERIFIED (final, masking and inherited tampers in both modes rejected by both) |
| IPv6 status label contradicts route evidence (G3-B) | Raw `/proc/net/ipv6_route` text recorded; strict parser; classification recomputed from boot token, proc map, socket, raw routes and probe | VERIFIED for logic (synthetic fixtures); live runner exercises only the DISABLED branch |
| Termination path exceeds its budget or repeats a sweep (G2) | One TerminationBudget through bounded_io, callback, sweep, destroy, rmdir; at most one sweep per set; unknown membership/failed freeze/unverifiable PID/expired budget -> no signal, no removal, operator intervention | VERIFIED (virtual-time tests with sweep counts; live forced termination on the authorized runner) |

| Hash-consistent receipt misreports budget, timeline or sweep counts (audit F01) | Both verifiers recompute expiry, check literal types, exact key sets, ordered timeline vs absolute deadline (0.002 s documented precision) | VERIFIED (synthetic and real-receipt tampers, all hashes recomputed, rejected by both) |
| Destroy record claims cleanup it did not do (audit F02) | Exact controller key set with literal true, creation/membership/operator flags and destroy.ok recomputed, destroy budget cross-checked with the shared budget | VERIFIED (same method) |
| Destructive cleanup continues after the deadline (audit F03) | Expiry checked before removal begins and before every rmdir attempt and retry; remaining cgroups preserved; operator intervention reported; thaw kept as the only post-deadline action (non-destructive) | VERIFIED (virtual-time tests with an rmdir spy) |
| Mask result type confusion (audit F04) | Only int 0 or "absent", checked in the producer and independently | VERIFIED |

Residual risks added: (14) a blocking kernel syscall cannot be preempted, so the budget bounds userspace waits, not single syscalls; (15) the readable-IPv6-route branch has no live evidence on this IPv6-disabled runner.

## 7. R3 formal contract closure (receipt v5, harness 0.4.1; see ADR-017 and docs/specs/receipt-v5-contract.md)

| Threat | Control | Status |
|---|---|---|
| Hash-consistent receipt with a contradictory termination/cleanup history (destroy_end vs record, remaining_dirs vs success, thaw without freeze, missing mandatory fields) | v5 contract: causal grammar, exact event payloads, mandatory destroy fields, derived success, type-aware raw cross-checks; two separately written verifiers | VERIFIED (5 reproduced findings; mutation matrix of 5,706 adversarial cases per interpreter rejected by both; 15 runtime-generated legitimate histories accepted as expected) |
| Version confusion (bool/float version, v4 promoted to v5, historical bypassing integrity) | literal-int schema, harness 0.4.1 binding, historical integrity-only path | VERIFIED |
| Destructive action recorded within tolerance after the deadline | initiation times rounded down, strictly < seconds; no tolerance on order | VERIFIED |
| Fabricated cleanup for a path that never ran | explicit "not attempted" record (ok null) | VERIFIED (blocked path) |
| Malformed evidence crashes a verifier | both catch every exception; controlled failure | VERIFIED |

Residual risks added: (16) knowledge-degrading edits of a FAILED history (claiming unknown where known) form another coherent failed history and are not detectable; never acceptance-eligible. (17) Within 1 ms rounding at exactly t = seconds the expired flag is ambiguous; recorded redundantly so single-field flips are detected.

## 8. R3 ownership-binding and deadline-enforcement closure (harness 0.4.2)

| Threat | Control | Status |
|---|---|---|
| Receipt claims another run's (or arbitrary) cgroups as its own, consistently with raw resources.json | Both verifiers reconstruct the owned map from run_id, raw tag records, the kernel-reported parent mount table, the twice-recorded launcher cgroup, qualification writes and the probe's kernel view; exact type-aware equality | VERIFIED (real receipts: 27/39 forgeries accepted before, 0/39 after, genuine copies accepted; synthetic O02–O09 on three classes) |
| A slow pidfd/identity step lets a signal be submitted after the deadline | Four deadline checks in `_signal_verified` with the one shared budget; single-read `authorize()` at the boundary; per-member outcomes; denial never succeeds | VERIFIED (D01–D13, virtual time, counting submission spy) |
| Deadline-denied sweep reported as successful because membership later empties | `ok` recomputed: any deadline-denied member forbids success | VERIFIED (D12, L1, semantic consistency) |

Residual risks added: (18) no atomic enforcement between the final userspace clock read and the kernel's submission; a blocking submission cannot be interrupted. (19) Coherent relabelling of sweep outcomes forms another consistent failure history; never acceptance-eligible. (20) Complete fabrication of all binding evidence remains undetectable without signatures.

## 9. Kernel-foundation mode delta (harness 0.5.0, Stage 01B-2A)

The full delta table is in `docs/specs/kernel-foundation-mode.md` §4. In summary: one new fixed probe runs reviewed Kernel code and pytest as `nobody` under the existing `ipc` seccomp profile; the Kernel source enters through an exact 28-file allowlist with hashes verified twice; a root-owned trusted descriptor sits inside the PostgreSQL tmpfs (residual risk: the parent directory is owned by the PostgreSQL OS user; mitigated by uid-0 file and directory ownership checks and `O_NOFOLLOW`); third-party packages enter only after a separate approval with per-file hashes in the receipt. No isolation invariant is relaxed.

Residual risks added: (21) the descriptor directory's parent is writable by the PostgreSQL OS user; (22) approved third-party packages are trusted code inside the probe process; (23) the mode is unexecuted, so every behavioural claim about it is unverified.

## 10. Stage 01B-2A-R1 remediation (harness 0.5.1)

| Threat | Control | Status |
|---|---|---|
| Symlinked intermediate directory, directory swap or concurrent modification redirects snapshot input (F01) | Pinned descriptor-relative traversal (`O_DIRECTORY\|O_NOFOLLOW`), `fstat` validation, pre/post metadata and inode-binding checks, exclusive descriptor-relative writes, test manifest from verified snapshot bytes | SOURCE ONLY — tests written, NOT EXECUTED |
| `.pth` / `sitecustomize` code or shadowing packages run before or inside the probe (F02) | `-I -S -B` for every process of the mode, stdlib-only bootstrap loaded by path, sanitized dependency view of RECORD-verified files, import gate, post-hoc module locations | SOURCE ONLY — tests written, NOT EXECUTED |
| PostgreSQL OS user renames or replaces the descriptor directory through its writable parent (F03) | Dedicated root-owned `nosuid,nodev,noexec` trust tmpfs, sealed read-only; Kernel checks mount identity, ownership, modes and inode bindings; negative-control probes | SOURCE ONLY — tests written, NOT EXECUTED |

Residual risk (21) from §9 is closed by F03 at the source level. Added: (24) the interpreter binary and its standard library are trusted inputs from the read-only `/usr` bind (hash recorded and checked); (25) the `IMPORT_NAMES` sets of the four unapproved distributions are part of their future approval.

## 11. Stage 01B-2A-R2 dependency trust binding (harness 0.5.2; ADR-020)

- **Threat closed:** a writer of `site-packages` modifies a dependency file and recomputes its `RECORD` row. The view now accepts only bytes equal to the Architect lock (SHA-256 and size); `RECORD`, `INSTALLER` and `REQUESTED` are classified, never trusted.
- **Threat closed:** a receipt states its own approved versions (`approved_version`). Both verifiers judge the dependency manifest against their own embedded contract and trusted local lock; unknown keys, substituted versions or wheel hashes and fully rehashed manifests are rejected.
- **Threat closed:** a `.data` payload (headers, scripts, purelib) slipping past the view rules. Only the exact greenlet header is excepted, never copied, and its installer location is never followed.
- **Control:** installed `RECORD` paths outside the site directory are never opened; only reviewed console scripts and the header pattern are accepted there.
- **Control:** execution gate `KERNEL_RUNTIME_AUTHORIZED = False` is independent of the pinned candidate versions.
- **Residual:** the lock and both constant sets live in the harness source; a source-level attacker changes all of them (covered by source review, not by this control). Provenance (PEP 740) is unverified for all 12 wheels. Out-of-site header and console-script bytes are unverified (never importable, never in the view). The `.so` payloads (SQLAlchemy, MarkupSafe, greenlet) are trusted as reviewed binaries. Nothing here was executed.

## 12. Stage 01B-2A-R3 direct-wheel dependency view and identity SQL (harness 0.5.3; ADR-021)

**Threats closed**
- **Installer and installed tree removed from the trust chain.** The view is built from the reviewed archive bytes, read once from a pinned, root-owned location. Ambient site-packages, previously installed distributions, pip and pip `RECORD` files are not sources, and there is no fallback.
- **Verification-to-extraction substitution.** The same in-memory bytes are validated and written. The archive path is never reopened.
- **Archive attacks are rejected.** Path traversal, absolute or noncanonical names, duplicates (including after case-folding), symlinks and special entries, encryption, oversized members and decompression bombs (per-member and cumulative bounds) are all rejected before any byte reaches the view.
- **Header evidence.** Missing, duplicate, contradictory or fabricated greenlet header evidence is rejected in the builder and in both verifiers: exactly one exclusion and exactly one RECORD row.
- **Duplicate JSON keys** in the dependency manifest are rejected by both verifiers.
- **F01 identity SQL.** `CURRENT_USER` / `SESSION_USER` are used as SQL special identity expressions. The guard's former `pg_catalog.current_user` was parsed as a column reference and would have failed every live identity check. Session identity (inside the SECURITY DEFINER `whoami()`) and effective role (in the caller) remain distinct.

**Residual risks**
- Nothing here was executed.
- Native-extension loading from the `ro,nosuid,nodev` snapshot mount is untested.
- The `zipfile`/`zlib` parsers are trusted (parsing only, bounded).
- Provenance is unverified.
- The fixed input location depends on correct provisioning, and fails closed when it is wrong.
- `postgres_smoke.py` (a non-Kernel mode) still uses `pg_catalog.session_user()`. That form executed successfully on PostgreSQL 16.15 in earlier live runs. It was left unchanged so the qualified non-Kernel contract is not altered, and is reported for an Architect decision.

## 13. Stage 01B-2B-R2 exact evidence binding and Kernel qualification controls (harness 0.5.5; ADR-023)

**Threats closed**
- **Same-count ID substitution in the in-sandbox test report.**
  - 0.5.4 checked only the count, the values and the two mandatory IDs.
  - In 0.5.5, the producer (launcher success predicate and child decision) and both verifiers compare the outcome keys with the EXACT trusted per-context ID set from the pinned inventory file.
  - All counts are derived from that file.
- **A receipt-supplied Kernel manifest treated as the expected set.**
  - The expected 68 IDs, the manifest bytes and the approved snapshot contents now come from a pinned kernel trust reference.
  - That reference is checked in launcher preflight, by the in-sandbox probe and by both verifiers, independently of anything the receipt reports.
- **A missing or duplicated pytest phase, or a collection discrepancy.** Each node must have exactly one passed setup, call and teardown. A collection that differs from the trusted IDs is emptied before any test runs.
- **Duplicate JSON keys.** For 0.5.5, duplicate keys at any depth in acceptance-critical JSON (bootstrap result, Kernel files, probe final lines, receipt) are fabricated evidence.
- **Claims inferred from a process exit code.** Q08, Q09, Q10, Q11 and Q13 each need explicit raw observations. These are judged against the lock and the pinned runner reference:
  - actual native extension loader, path, hash and mapping;
  - actual libpq mapping (`/proc/self/maps`, dev/inode, bytes);
  - metadata origins;
  - Alembic resource bytes;
  - live identity before and after `SET LOCAL ROLE`;
  - a real transactional-DDL rollback with an injected failure.
- **Post-pivot import defect.** The child repoints the package to the verified read-only snapshot after `pivot_root`. Previously, every later submodule import failed, including `kernel_foundation_child`.

**Residual risks**
- Trust references live in the harness source. A source-level attacker changes the references and the pins together; this is covered by source review only.
- The runner reference is specific to this runner (libpq path, dev, inode and hash). A different runner needs a reviewed new reference.
- Receipt hashes are integrity evidence, not signatures.

## 14. Stage 01B-2B-R3 runtime repair (harness 0.5.6; ADR-024)

**Threats addressed**
- **Untrusted platform data at a privileged import point (DEF-R2-01).** CPython lazily imports its generated `_sysconfigdata_*` module, which is not in `sys.stdlib_module_names`. The 0.5.5 gate therefore denied it, and the first live database connection failed.
  - Widening the gate to a prefix, to any private module, or to anything found on `sys.path` would let a planted file run inside the Kernel probe.
  - 0.5.6 admits only the one name in `platform_data_reference.py`. That name is computed without consulting any environment override, and any override aborts trust.
  - The module is loaded through `PinnedPlatformDataLoader`, which works from the pinned absolute path. Every component must be a real directory (no symlink); the file is opened `O_NOFOLLOW`, checked by `fstat` on the same descriptor (uid, gid, mode, size), then hashed (SHA-256) and compiled from those exact bytes.
  - A cached `.pyc` is never consulted. CPython reads existing bytecode even under `-B`, and a forged `.pyc` with a matching header would otherwise run.
- **Failed run misread as fabricated (DEF-R2-02).** A failed phase is no longer treated as a skip. Both verifiers derive well-formedness, no-skip, completeness and all-passed separately, using code written independently in each. A probe claim that its own evidence refutes is a contradiction in BOTH verifiers.
- **Approved-test substitution (DEF-K-01).** One test-SQL edit is authorized. The Kernel reference pins the new bytes. The R2 reference stays byte-identical as a historical file, valid for 0.5.5 receipts only, so old or unauthorized snapshots cannot qualify a fresh 0.5.6 receipt.

**Residual risks**
- The platform-data reference records the identity of this runner, not publisher authenticity. A different interpreter build needs a reviewed new reference.
- A source-level attacker can change the references and the pins together. This is covered by source review only.
- Receipt hashes are integrity evidence, not signatures.
