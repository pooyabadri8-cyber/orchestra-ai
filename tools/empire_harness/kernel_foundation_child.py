"""Child-side sequence of the ``kernel-foundation`` mode (Stage 01B-2A source; NOT EXECUTED, NOT QUALIFIED).

Runs inside the already-verified private namespaces/root (child_bootstrap steps 0-6 are unchanged and
the common probes ``sandbox_probe`` and ``resource_probe`` have already run). Sequence:

  1. ``kf_provision`` (OS user postgres): fresh cluster + Kernel roles/database/identity (kernel_pg).
  2. the child writes the trusted descriptor ``/harness/trust/kernel/descriptor.json`` (root:root 0444 in
     a root:root 0755 directory on the dedicated root-owned trust tmpfs, F03) from facts the provisioner
     verified; ``kf_trust_pg`` (OS user postgres) proves it cannot create, rename, unlink or replace
     anything there; the trust mount is then remounted read-only. A scratch passfile (0600, owned by the
     test user) is written; neither the passwords nor the passfile content reach evidence.
  3. ``kf_inventory_before`` (OS user postgres, read-only digest of non-Kernel state) and
     ``kf_trust_kernel`` (OS user nobody: descriptor readable, nothing writable).
  4. ``kernel_foundation`` (OS user nobody, ipc seccomp profile, approved interpreter, ``-I -S -B``): the
     fixed probe verifies startup, snapshot and dependency view, then runs exactly the manifest's tests.
  5. ``kf_inventory_after``; digests must be identical.
Every Python subprocess of this sequence starts with ``-I -S -B`` (F02).
  6. cgroup membership, ``pg_teardown`` (exact identity), no process/socket left.

Nothing here is reachable from any mode other than ``kernel-foundation``.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import time

from empire_harness import environment, kernel_bootstrap as kb, kernel_foundation as kf
from empire_harness.common import VIEW_PG, VIEW_SCRATCH


def _write_descriptor(facts: dict, run_id: str) -> dict:
    """F03: written descriptor-relatively onto the dedicated trust tmpfs (root:root 0755 dir, 0444 file,
    O_EXCL|O_NOFOLLOW); ownership and modes are verified on the opened objects."""
    d = {"kind": "orchestra-kernel-target/1", "env": "test", "run_id": run_id,
         "socket_dir": facts["socket_dir"], "port": facts["port"], "database": facts["database"],
         "system_identifier": facts["system_identifier"], "data_directory": facts["data_directory"],
         "postmaster_pid": facts["postmaster_pid"], "postmaster_start_epoch": facts["postmaster_start_epoch"],
         "nonce": facts["nonce"],
         "roles": {"owner": "kernel_owner", "migrator": "kernel_migrator", "runtime": "kernel_runtime"},
         "operations": {"health": "runtime", "upgrade": "migrator", "downgrade": "migrator"},
         "metadata_schema": "kernel_migrations", "identity_function": "kernel_identity.whoami"}
    root_fd = kb.open_dir_path(kf.VIEW_TRUST)
    try:
        rst = os.fstat(root_fd)
        os.mkdir("kernel", 0o700, dir_fd=root_fd)
        dfd = os.open("kernel", kb.DIR_FLAGS, dir_fd=root_fd)
        try:
            os.fchown(dfd, 0, 0)
            os.fchmod(dfd, 0o755)
            ffd = os.open("descriptor.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dfd)
            try:
                data = json.dumps(d, sort_keys=True).encode()
                os.write(ffd, data)
                os.fchown(ffd, 0, 0)
                os.fchmod(ffd, 0o444)
                fst = os.fstat(ffd)
            finally:
                os.close(ffd)
            dst = os.fstat(dfd)
        finally:
            os.close(dfd)
    finally:
        os.close(root_fd)
    trusted = ((fst.st_uid, fst.st_gid, fst.st_mode & 0o7777) == (0, 0, 0o444)
               and (dst.st_uid, dst.st_gid, dst.st_mode & 0o7777) == (0, 0, 0o755)
               and (rst.st_uid, rst.st_gid, rst.st_mode & 0o7777) == (0, 0, 0o755)
               and fst.st_dev == dst.st_dev == rst.st_dev and fst.st_size == len(data))
    redacted = dict(d, nonce=d["nonce"][:4] + "…")
    return {"descriptor_redacted": redacted, "trusted_mode_owner": trusted, "path": kf.DESCRIPTOR_PATH,
            "sha256": hashlib.sha256(data).hexdigest()}


def run(cfg, run_probe, probe_ok, pkg, py, RESULT, SECRETS, *, pg_cgroup_membership, pids, seal_trust) -> dict:
    _pg_cgroup_membership, _pids = pg_cgroup_membership, pids
    checks = RESULT["checks"]
    nonce = secrets.token_hex(16)
    pgu, pgg, tu, tg = cfg["pg_uid"], cfg["pg_gid"], cfg["test_uid"], cfg["test_gid"]
    sock = os.path.join(VIEW_PG, "sock")
    os.mkdir(sock, 0o711)
    os.chown(sock, pgu, pgg)
    params = {"nonce": nonce, "database": f"kernel_{nonce[:12]}", "port": 20000 + secrets.randbelow(40000),
              "data_dir": os.path.join(VIEW_PG, "data"), "socket_dir": sock, "server_log": os.path.join(VIEW_PG, "server.log")}
    pw = {"migrator_password": secrets.token_urlsafe(24), "runtime_password": secrets.token_urlsafe(24)}
    SECRETS.extend(pw.values())
    # the nonce is a provenance marker, not a secret (as in postgres-smoke); passwords are scrubbed
    kpg = os.path.join(pkg, "kernel_pg.py")
    out: dict = {"params": {k: v for k, v in params.items() if k != "nonce"}}

    tprobe = os.path.join(pkg, "probes", "trust_probe.py")
    prov = run_probe("kf_provision", pgu, pgg, kf.python_argv(py, kpg, "provision", "--params", json.dumps(params)),
                     profile="ipc", stdin=json.dumps(pw))
    pr = prov["result"] or {}
    checks["kf_provisioned_with_bootstrap_identity"] = probe_ok(prov)
    out["provision"] = {k: pr.get(k) for k in ("controldata", "sessions", "server_version", "postmaster_pid",
                                               "postmaster_start_epoch", "error", "pre_session_failures")}
    inv_params = dict(params, system_identifier=(pr.get("descriptor_facts") or {}).get("system_identifier"),
                      postmaster_pid=pr.get("postmaster_pid"))
    kp = {"result": None}
    if probe_ok(prov):
        desc = _write_descriptor(pr["descriptor_facts"], cfg["run_id"])
        out["descriptor"] = desc
        checks["kf_descriptor_trusted"] = desc["trusted_mode_owner"]
        # F03 negative controls BEFORE sealing: file permissions alone must stop the PostgreSQL uid
        tpg = run_probe("kf_trust_pg", pgu, pgg, kf.python_argv(py, tprobe, "--role", "pg", "--scratch", VIEW_PG),
                        profile="ipc")  # PostgreSQL-identity probes use the ipc profile (as kf_provision)
        rc = seal_trust()
        with open("/proc/self/mountinfo") as fh:
            sealed = [l for l in fh.read().splitlines() if f" {kf.VIEW_TRUST} " in l]
        out["trust_seal"] = {"remount_rc": rc, "mountinfo": sealed}
        checks["kf_trust_mount_sealed_ro"] = rc == 0 and len(sealed) == 1 and "ro" in sealed[0].split()[5].split(",") \
            and {"nosuid", "nodev", "noexec"} <= set(sealed[0].split()[5].split(","))
        home = os.path.join(VIEW_SCRATCH, "home")
        passfile = os.path.join(home, "pgpass")
        fd = os.open(passfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(f"*:{params['port']}:{params['database']}:kernel_migrator:{pw['migrator_password']}\n")
            fh.write(f"*:{params['port']}:{params['database']}:kernel_runtime:{pw['runtime_password']}\n")
        os.chown(passfile, tu, tg)
        before = run_probe("kf_inventory_before", pgu, pgg, kf.python_argv(py, kpg, "inventory", "--params",
                                                                         json.dumps(dict(inv_params, phase="before"))), profile="ipc")
        tk = run_probe("kf_trust_kernel", tu, tg, kf.python_argv(py, tprobe, "--role", "kernel", "--scratch", VIEW_SCRATCH))
        trust_ok = all(probe_ok(r) for r in (tpg, tk))
        checks["kf_trust_negative_controls"] = trust_ok
        out["trust_probes"] = {"pg": tpg["result"], "kernel": tk["result"]}
        probe_env = dict(kf.PROBE_ENV, PGPASSFILE=passfile)
        env_violations = environment.kernel_probe_env_violations(probe_env)
        out["probe_env_keys"] = sorted(probe_env)
        if env_violations or not probe_ok(before) or not desc["trusted_mode_owner"] or not trust_ok \
                or not checks["kf_trust_mount_sealed_ro"]:
            out["not_started_reason"] = {"env": env_violations, "inventory_before_ok": probe_ok(before),
                                         "descriptor_trusted": desc["trusted_mode_owner"], "trust_controls": trust_ok,
                                         "trust_sealed": checks["kf_trust_mount_sealed_ro"]}
        else:
            kp = run_probe("kernel_foundation", tu, tg, kf.probe_argv(pkg), profile="ipc", extra_env=probe_env)
        os.unlink(passfile)
        kr = kp["result"] or {}
        kchecks = kr.get("checks") or {}
        ok = probe_ok(kp) if kp.get("exit_code") is not None else False
        for name in kf.PROBE_CHECKS:   # every probe check is relayed; each needs an explicit True from the probe
            checks[name] = ok and kchecks.get(name) is True
        out["kernel_probe"] = {k: kr.get(k) for k in kf.PROBE_RELAY_KEYS}
        after = run_probe("kf_inventory_after", pgu, pgg, kf.python_argv(py, kpg, "inventory", "--params",
                                                                       json.dumps(dict(inv_params, phase="after"))), profile="ipc")
        b, a = before["result"] or {}, after["result"] or {}
        same_sentinel = probe_ok(before) and probe_ok(after) and b.get("sections", {}).get("sentinel") == a.get("sections", {}).get("sentinel")
        checks["kf_public_sentinel_unchanged"] = bool(same_sentinel) and b["sections"]["sentinel"] != []
        checks["kf_non_kernel_objects_unchanged"] = probe_ok(before) and probe_ok(after) and b.get("digest") == a.get("digest")
        checks["kf_roles_effective"] = (probe_ok(before) and [r[0] for r in b["sections"]["roles"]
                                                            if str(r[0]).startswith("kernel_")] == ["kernel_migrator", "kernel_owner", "kernel_runtime"])
        out["inventory"] = {"before_digest": b.get("digest"), "after_digest": a.get("digest"),
                            "differing_sections": sorted(k for k in set(b.get("sections", {})) | set(a.get("sections", {}))
                                                         if b.get("sections", {}).get(k) != a.get("sections", {}).get(k))}
    else:
        for name in ("kf_descriptor_trusted", "kf_trust_mount_sealed_ro", "kf_trust_negative_controls",
                     "kf_public_sentinel_unchanged", "kf_non_kernel_objects_unchanged", "kf_roles_effective",
                     *kf.PROBE_CHECKS):
            checks[name] = False

    out["pg_cgroup_membership"] = _pg_cgroup_membership(pgu, cfg["cgroup_tag"])
    checks["pg_processes_in_run_cgroup"] = out["pg_cgroup_membership"]["ok"]
    if os.path.exists(os.path.join(params["data_dir"], "postmaster.pid")) or pr.get("postmaster_pid"):
        tparams = dict(params, postmaster_pid=pr.get("postmaster_pid"), postmaster_start_epoch=pr.get("postmaster_start_epoch"))
        td = run_probe("pg_teardown", pgu, pgg, kf.python_argv(py, kpg, "teardown", "--params", json.dumps(tparams)),
                       profile="ipc")
        checks["pg_teardown_exact_identity"] = probe_ok(td)
        out["teardown"] = td["result"]
    else:
        checks["pg_teardown_exact_identity"] = False
        out["teardown"] = {"error": "no server to stop (provisioning did not start one)"}
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if pid == 0:
            if not [p for p in _pids() if p != 1]:
                break
            time.sleep(0.2)
    pg_procs = [p for p in _pids() if p != 1 and os.path.exists(f"/proc/{p}") and os.stat(f"/proc/{p}").st_uid == pgu]
    out["postgres_processes_after_teardown"] = pg_procs
    with open("/proc/net/unix") as fh:
        out["socket_listed_after_teardown"] = sock in fh.read()
    checks["pg_no_process_or_listener_after_teardown"] = not pg_procs and not out["socket_listed_after_teardown"]
    return out
