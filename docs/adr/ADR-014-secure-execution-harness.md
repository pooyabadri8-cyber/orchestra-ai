# ADR-014 — Secure execution harness for Empire development and testing

- Status: **Proposed** (Stage 01B-1 implementation; awaiting Chief System Architect review and Chairman approval)
- Date: 2026-12-05
- Deciders: Chairman (approval), Chief System Architect (review), Lead Software Engineer (implementation)
- Related: Stage 00 recon (ADR-001…012 drafts), Stage 01A-R report and addendum (ADR-013 draft),
  Stage 01A-R-B isolation qualification, Stage 01B-1 directive.
  ADR-001…013 exist only as drafts inside those reports; this is the first ADR file in `docs/adr/`.

## Context

Stage 01A-R ran the legacy suite in a dedicated network namespace but **inherited the session mount
namespace**: writable platform output mounts were reachable and the test processes ran as root. The
addendum (01A-R-A) recorded this as an unproven safety boundary, and Stage 01A-R-B showed on this
platform that a private mount namespace can unmount and mask those mounts without touching the
session (parent mountinfo byte-identical), and that an unprivileged process cannot remove the masks.
IPv6 is disabled by a boot parameter that the platform controls, so it must be re-verified per run.
The legacy test harness contains destructive defaults against `localhost:5432` (ADR-013 draft).

Before any Empire Kernel code exists, every future test needs a reusable, fail-closed execution
envelope with machine-verifiable evidence.

## Decision

Add an isolated, standard-library-only harness under `tools/empire_harness/` (outside `orchestra/`,
no new Python dependency, no `pyproject.toml` change) with this lifecycle:

1. **Parent launcher (root, session namespaces):** read-only preflight; per-run directory under
   `/tmp/orchestra-empire-harness/` (verified local, non-platform); sanitized read-only snapshot of the
   harness `*.py` files only; record parent `mnt/net/pid` IDs, mountinfo SHA-256 and platform output
   listings; start `unshare --mount --propagation private --net --pid --fork --mount-proc --ipc
   --kill-child`; capture child output through pipes; re-check parent state; write evidence only
   after the child tree has exited; remove only this run's temporary paths.
2. **Child bootstrap (PID 1, root inside the new namespaces):** namespace-ID guard before any mount
   (exit 90); `mount --make-rprivate /` + peer check; refuse FUSE outside protected roots; unmount
   everything under `/mnt/attach`, `/mnt/user-data`, `/mnt/project` deepest-first; cover each root
   with an empty read-only tmpfs; bind the scratch area (and the PostgreSQL area for DB runs), mask
   the evidence directory, bind the snapshot; re-mount **every other reachable mount read-only**;
   verify network (loopback only, no IPv4/IPv6 route, IPv6 classified) and environment allowlist.
3. **Test processes:** started only through `privilege_drop.py`: bounding/ambient/inheritable
   capabilities cleared, groups cleared, `setresgid/setresuid` to `nobody` (or `postgres` for the DB
   server), `no_new_privs`, umask 077, core dumps off, resource limits, seccomp loaded from the
   reviewed policy, `/proc/self/status` verified, then `execve` of a fixed command.
4. **Seccomp (libseccomp via `ctypes`):** default allow; `EPERM` for `setns`, `unshare`, `mount`,
   `umount2`, `pivot_root`, `chroot`, the new mount API (`open_tree`, `move_mount`, `fsopen`,
   `fsconfig`, `fsmount`, `fspick`, `mount_setattr`), `bpf`, `ptrace`, `kexec_*`, module syscalls,
   `reboot`, `swapon/off`; `EPERM` for `clone` with any `CLONE_NEW*` bit; `ENOSYS` for `clone3`
   (uninspectable flags; glibc falls back to `clone`); bad-arch → KILL; rules mirrored for x32.
5. **Evidence:** JSON receipt (schema v1) with all directive §12 fields, evidence files hashed with
   SHA-256, `SHA256SUMS`, `receipt.json.sha256`, secret-pattern scanning, and `verify-receipt`.
6. **PostgreSQL smoke:** fresh cluster per run in the run's PostgreSQL area, Unix socket only, temporary
   owner/migrator/runtime roles, `SECURITY DEFINER` identity function with fixed `search_path`
   (`PUBLIC` revoked); identity verified on the same connection before every mutation; exact
   PID/data-directory teardown. Default durability settings, but **no durability claim**.

## Alternatives considered

| Alternative | Why not now |
|---|---|
| Keep the 01A-R approach (`nsenter --net` only) | Inherits the session mount namespace and runs tests as root — the gap this stage exists to close. |
| Docker/Podman/bubblewrap/nsjail/firejail | Not installed; installing system packages is out of scope; adds an unreviewed trust base. |
| Unprivileged user namespaces instead of root bootstrap | Possible on this kernel, but the platform mount masking and propagation handling were qualified as root-in-private-mount-ns in 01A-R-B; user namespaces also widen kernel attack surface for the test process (which the policy now forbids). Revisit later. |
| `setpriv` for the drop | No seccomp support in util-linux 2.39 `setpriv`; a single Python wrapper keeps drop + filter + verification in one audited place. |
| Seccomp allow-list | Stronger, but high risk of breaking Python/PostgreSQL in this first stage; deny-list scoped to namespace/mount/kernel-control is auditable and tested. Recorded as residual risk. |
| Shell bootstrap (`namespace_bootstrap.sh`, proposed in the directive) | Replaced by `child_bootstrap.py` so the trusted path reuses the unit-tested parsers and produces structured evidence. |
| TCP loopback for PostgreSQL | A private Unix socket avoids bringing `lo` up at all; `listen_addresses=''`. |

## Consequences

- Every future Empire test can run with a proven envelope and a verifiable receipt; failures are
  explicit exit codes, never silent fallbacks.
- Requires root on the host to start (namespace + mount setup); the code under test never has it.
- Any change in the platform (new FUSE mount outside the protected roots, IPv6 enabled with routes,
  missing libseccomp) blocks runs until reviewed — intended fail-closed behaviour.
- The harness does not repair the legacy test harness (ADR-013 remains open) and is not wired into
  CI (no CI exists; adding it needs separate approval).

## Threat model and limitations

See `tools/empire_harness/threat_model.md`. Key limitations: not a VM boundary; trusted bootstrap is
root inside the child; seccomp is a deny-list; IPv6 verified per boot only; 8 of 31 forbidden-call
denials are indistinguishable from the kernel's own `EPERM` (no capabilities) and are attributed to
the policy only through `Seccomp: 2` + the loaded-filter hash; PostgreSQL durability untested.
