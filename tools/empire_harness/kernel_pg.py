"""PostgreSQL target for the ``kernel-foundation`` mode (Stage 01B-2A source; NOT EXECUTED, NOT QUALIFIED).

Roles (each a separate probe invocation, like ``postgres_smoke``):

  provision  (OS user postgres)  initdb a fresh cluster in the run-owned tmpfs, private Unix socket only,
                                 capture independent facts (pg_controldata, postmaster.pid, /proc), then
                                 create on a bootstrap-verified session:
                                   * roles kernel_owner (NOLOGIN), kernel_migrator (LOGIN NOINHERIT, member of
                                     owner), kernel_runtime (LOGIN NOINHERIT);
                                   * database kernel_<12 hex> owned by postgres; PUBLIC revoked; CONNECT for
                                     migrator/runtime; CREATE for kernel_owner (schema creation via SET LOCAL ROLE);
                                   * public schema with PUBLIC revoked and a ``public.legacy_sentinel`` table
                                     (simulated legacy data the Kernel must never see or change);
                                   * kernel_identity (harness-owned): provenance nonce + SECURITY DEFINER
                                     ``whoami()`` returning exactly the 12 Kernel identity fields;
                                   * kernel_migrations (AUTHORIZATION kernel_owner) for the Alembic version table.
                                 It does NOT create the ``kernel`` schema: that is migration 0001's job.
  inventory  (OS user postgres)  read-only catalog/data digest of everything that is NOT the Kernel's to
                                 change (public sentinel rows, kernel_identity, roles, database ACL, every
                                 non-kernel schema and relation). Taken before and after the Kernel probe;
                                 the two digests must be identical.
  teardown   delegated to ``postgres_smoke.teardown`` (exact PID + data dir + start epoch + exe/cwd).

Secrets (role passwords) arrive on stdin only and never appear in output; the passfile is written by
the child bootstrap under the scratch tmpfs and removed after the probe.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

from empire_harness import postgres_smoke as ps  # noqa: E402

OWNER, MIGRATOR, RUNTIME = "kernel_owner", "kernel_migrator", "kernel_runtime"
SENTINEL_ROWS = (("alpha", 1), ("beta", 2), ("gamma", 3))

KERNEL_IDENTITY_SQL = "SELECT row_to_json(i)::text FROM kernel_identity.whoami() AS i;"
KERNEL_WHOAMI = """CREATE FUNCTION kernel_identity.whoami()
 RETURNS TABLE (system_identifier text, nonce text, database text, data_directory text, socket_directory text,
                port int, server_version text, session_user_name text, backend_pid int,
                postmaster_start_epoch bigint, server_addr text, in_recovery boolean)
 LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path = pg_catalog, pg_temp
AS $f$
 SELECT (SELECT s.system_identifier::text FROM pg_catalog.pg_control_system() AS s),
        (SELECT p.nonce FROM kernel_identity.provenance AS p),
        pg_catalog.current_database()::text,
        pg_catalog.current_setting('data_directory'),
        pg_catalog.current_setting('unix_socket_directories'),
        pg_catalog.current_setting('port')::int,
        pg_catalog.current_setting('server_version'),
        SESSION_USER::text,
        pg_catalog.pg_backend_pid(),
        floor(extract(epoch FROM pg_catalog.pg_postmaster_start_time()))::bigint,
        pg_catalog.inet_server_addr()::text,
        pg_catalog.pg_is_in_recovery()
$f$;"""

# Read-only digest of non-Kernel state. Every query returns one JSON text row.
INVENTORY_QUERIES = {
    "roles": ("SELECT COALESCE(json_agg(json_build_array(rolname, rolsuper, rolinherit, rolcanlogin, rolcreatedb, "
              "rolcreaterole, rolbypassrls, rolreplication) ORDER BY rolname), '[]'::json)::text FROM pg_catalog.pg_roles "
              "WHERE rolname NOT LIKE 'pg\\_%'"),
    "memberships": ("SELECT COALESCE(json_agg(json_build_array(m.rolname, r.rolname, a.inherit_option, a.set_option, "
                    "a.admin_option) ORDER BY m.rolname, r.rolname), '[]'::json)::text FROM pg_catalog.pg_auth_members a "
                    "JOIN pg_catalog.pg_roles r ON r.oid = a.roleid JOIN pg_catalog.pg_roles m ON m.oid = a.member"),
    "databases": ("SELECT COALESCE(json_agg(json_build_array(datname, pg_catalog.pg_get_userbyid(datdba), datacl::text) "
                  "ORDER BY datname), '[]'::json)::text FROM pg_catalog.pg_database"),
    "schemas": ("SELECT COALESCE(json_agg(json_build_array(nspname, pg_catalog.pg_get_userbyid(nspowner), nspacl::text) "
                "ORDER BY nspname), '[]'::json)::text FROM pg_catalog.pg_namespace "
                "WHERE nspname NOT IN ('kernel', 'kernel_migrations') AND nspname NOT LIKE 'pg\\_temp\\_%' "
                "AND nspname NOT LIKE 'pg\\_toast\\_temp\\_%'"),
    "relations": ("SELECT COALESCE(json_agg(json_build_array(n.nspname, c.relname, c.relkind, "
                  "pg_catalog.pg_get_userbyid(c.relowner), c.relacl::text) ORDER BY n.nspname, c.relname), '[]'::json)::text "
                  "FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
                  "WHERE n.nspname NOT IN ('kernel', 'kernel_migrations', 'pg_catalog', 'information_schema', 'pg_toast') "
                  "AND n.nspname NOT LIKE 'pg\\_temp\\_%' AND n.nspname NOT LIKE 'pg\\_toast\\_temp\\_%'"),
    "functions": ("SELECT COALESCE(json_agg(json_build_array(n.nspname, p.proname, pg_catalog.md5(pg_catalog.pg_get_functiondef(p.oid)), "
                  "p.proacl::text, p.prosecdef) ORDER BY n.nspname, p.proname), '[]'::json)::text FROM pg_catalog.pg_proc p "
                  "JOIN pg_catalog.pg_namespace n ON n.oid = p.pronamespace "
                  "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'kernel', 'kernel_migrations')"),
    "sentinel": ("SELECT COALESCE(json_agg(json_build_array(name, value) ORDER BY name), '[]'::json)::text "
                 "FROM public.legacy_sentinel"),
    "provenance": "SELECT COALESCE(json_agg(nonce ORDER BY nonce), '[]'::json)::text FROM kernel_identity.provenance",
    "default_acls": ("SELECT COALESCE(json_agg(json_build_array(pg_catalog.pg_get_userbyid(defaclrole), defaclnamespace::regnamespace::text, "
                     "defaclobjtype, defaclacl::text) ORDER BY 1), '[]'::json)::text FROM pg_catalog.pg_default_acl"),
    "event_triggers": "SELECT COALESCE(json_agg(evtname ORDER BY evtname), '[]'::json)::text FROM pg_catalog.pg_event_trigger",
    "extensions": "SELECT COALESCE(json_agg(json_build_array(extname, extversion) ORDER BY extname), '[]'::json)::text FROM pg_catalog.pg_extension",
}


def provision_sql_phases(facts: dict, p: dict, secrets_in: dict, *, factory=ps.PsqlSession, ppid_fn=ps.proc_ppid, env=None) -> dict:
    env = ps._clean_env() if env is None else env
    sock, port, db, nonce = p["socket_dir"], p["port"], p["database"], p["nonce"]
    rec: dict = {"sessions": []}
    s1 = ps._session(sock, port, "postgres", "postgres", env, factory=factory)
    try:
        g1 = ps.bootstrap_guarded(s1, {**facts, "database": "postgres"}, [
            "SET log_min_error_statement = 'panic';",
            "SET log_statement = 'none';",
            f"CREATE ROLE {OWNER} NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE INHERIT;",
            f"CREATE ROLE {MIGRATOR} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE IN ROLE {OWNER} "
            f"PASSWORD '{secrets_in['migrator_password']}';",
            f"CREATE ROLE {RUNTIME} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD '{secrets_in['runtime_password']}';",
            f"CREATE DATABASE {db} OWNER postgres;",
            f"REVOKE ALL ON DATABASE {db} FROM PUBLIC;",
            f"GRANT CONNECT ON DATABASE {db} TO {MIGRATOR}, {RUNTIME};",
            f"GRANT CREATE ON DATABASE {db} TO {OWNER};",
        ], ppid_fn=ppid_fn)
        rec["sessions"].append({"session": 1, "database": "postgres", "bootstrap_identity": g1["identity"],
                                "fields_verified": g1["fields_verified"], "statements": g1["statements"]})
    finally:
        rc1 = s1.close()
    rec["sessions"][-1]["close_rc"] = rc1
    if rc1 != 0:
        raise ps.SessionError(f"provisioner session 1 closed with rc={rc1}")
    s2 = ps._session(sock, port, "postgres", db, env, factory=factory)
    try:
        g2 = ps.bootstrap_guarded(s2, {**facts, "database": db}, [
            "SET log_min_error_statement = 'panic';",
            "REVOKE ALL ON SCHEMA public FROM PUBLIC;",
            "CREATE TABLE public.legacy_sentinel (name text PRIMARY KEY, value int NOT NULL);",
            "REVOKE ALL ON public.legacy_sentinel FROM PUBLIC;",
            "INSERT INTO public.legacy_sentinel (name, value) VALUES "
            + ", ".join(f"('{n}', {v})" for n, v in SENTINEL_ROWS) + ";",
            "CREATE SCHEMA kernel_identity AUTHORIZATION postgres;",
            "REVOKE ALL ON SCHEMA kernel_identity FROM PUBLIC;",
            f"GRANT USAGE ON SCHEMA kernel_identity TO {OWNER}, {MIGRATOR}, {RUNTIME};",
            "CREATE TABLE kernel_identity.provenance (nonce text PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now());",
            "REVOKE ALL ON kernel_identity.provenance FROM PUBLIC;",
            f"INSERT INTO kernel_identity.provenance (nonce) VALUES ('{nonce}');",
            KERNEL_WHOAMI,
            "REVOKE ALL ON FUNCTION kernel_identity.whoami() FROM PUBLIC;",
            f"GRANT EXECUTE ON FUNCTION kernel_identity.whoami() TO {OWNER}, {MIGRATOR}, {RUNTIME};",
            f"CREATE SCHEMA kernel_migrations AUTHORIZATION {OWNER};",
            "REVOKE ALL ON SCHEMA kernel_migrations FROM PUBLIC;",
            f"GRANT USAGE ON SCHEMA kernel_migrations TO {RUNTIME};",
        ], ppid_fn=ppid_fn)
        full = ps._one_json_row(s2.run(KERNEL_IDENTITY_SQL), "kernel identity query")
        mism = []
        want = {"system_identifier": facts["system_identifier"], "nonce": nonce, "database": db,
                "data_directory": facts["data_directory"], "socket_directory": sock, "port": int(port),
                "session_user_name": "postgres", "server_addr": None, "in_recovery": False}
        for k, v in want.items():
            if full.get(k) != v:
                mism.append(f"{k} differs after provenance")
        if str(full.get("backend_pid")) != str(g2["identity"].get("backend_pid")):
            mism.append("backend changed between bootstrap and full identity check")
        epoch = full.get("postmaster_start_epoch")
        if type(epoch) is not int or abs(epoch - int(facts["postmaster_start_epoch"])) > 1:
            mism.append("postmaster start epoch differs from postmaster.pid")
        if set(full) != {"system_identifier", "nonce", "database", "data_directory", "socket_directory", "port",
                         "server_version", "session_user_name", "backend_pid", "postmaster_start_epoch",
                         "server_addr", "in_recovery"}:
            mism.append("whoami() fields differ from the Kernel identity contract")
        if mism:
            raise ps.IdentityMismatch("; ".join(mism))
        rec["sessions"].append({"session": 2, "database": db, "bootstrap_identity": g2["identity"],
                                "fields_verified": g2["fields_verified"], "statements": g2["statements"]})
        rec["identity_epoch"] = epoch
        rec["server_version"] = full.get("server_version")
    finally:
        rc2 = s2.close()
    rec["sessions"][-1]["close_rc"] = rc2
    if rc2 != 0:
        raise ps.SessionError(f"provisioner session 2 closed with rc={rc2}")
    return rec


def provision(p: dict, secrets_in: dict) -> dict:
    """Same cluster bring-up and pre-session fact checks as postgres_smoke.provision, with the Kernel
    pg_hba (only kernel_migrator/kernel_runtime by scram over the local socket; postgres by peer)."""
    env = ps._clean_env()
    data, sock, port = p["data_dir"], p["socket_dir"], str(p["port"])
    rec: dict = {"role": "provision", "steps": []}
    if os.path.lexists(data) or os.path.realpath(os.path.dirname(data)) != os.path.dirname(data):
        raise RuntimeError("data directory exists or its parent is not canonical")
    step = ps._run([ps.pg("initdb"), "-D", data, "-U", "postgres", "--auth-local=peer", "--auth-host=reject",
                    "-E", "UTF8", "--locale=C", "--no-instructions"], env, timeout=300)
    rec["steps"].append(step)
    if step["rc"] != 0:
        raise RuntimeError("initdb failed")
    cd = ps._controldata(data, env)
    sysid = cd["fields"].get("Database system identifier")
    rec["controldata"] = {"rc": cd["rc"], "system_identifier": sysid}
    if cd["rc"] != 0 or not sysid:
        raise RuntimeError("cannot read independent system identifier")
    hba = (f"local all postgres peer\n"
           f"local {p['database']} {MIGRATOR} scram-sha-256\n"
           f"local {p['database']} {RUNTIME} scram-sha-256\n"
           "local all all reject\n"
           "host all all 0.0.0.0/0 reject\n"
           "host all all ::/0 reject\n")
    with open(os.path.join(data, "pg_hba.conf"), "w") as fh:
        fh.write(hba)
    opts = (f"-c listen_addresses='' -c unix_socket_directories='{sock}' -c port={port} "
            "-c unix_socket_permissions=0777 -c logging_collector=off -c log_connections=on "
            "-c log_disconnections=on -c password_encryption=scram-sha-256 -c log_min_error_statement=panic")
    step = ps._run([ps.pg("pg_ctl"), "-D", data, "-l", p["server_log"], "-o", opts, "-w", "-t", "60", "start"], env)
    rec["steps"].append(step)
    if step["rc"] != 0:
        raise RuntimeError("pg_ctl start failed")
    pidf = ps.read_pidfile(data)
    procf = ps.postmaster_process_facts(pidf["pid"])
    facts = {"system_identifier": sysid, "data_directory": data, "socket_directory": sock, "port": int(port),
             "session_user_name": "postgres", "postmaster_pid": pidf["pid"], "postmaster_start_epoch": pidf["start_epoch"]}
    pre = []
    if pidf["data_dir"] != data or pidf["port"] != int(port) or pidf["socket_dir"] != sock:
        pre.append("postmaster.pid differs from the configured private endpoint/data directory")
    if pidf["listen_addr"] not in ("", None):
        pre.append("postmaster listens on a TCP address")
    if procf["exe"] is None or os.path.realpath(procf["exe"]) != os.path.realpath(ps.pg("postgres")) or procf["cwd"] != data:
        pre.append("process behind postmaster.pid is not this run's postmaster")
    if procf["uid"] != os.getuid():
        pre.append("postmaster not owned by the provisioning identity")
    rec["postmaster_pid"], rec["postmaster_start_epoch"] = pidf["pid"], pidf["start_epoch"]
    rec["independent_facts"] = {**facts, "pidfile": pidf, "process": procf}
    if pre:
        rec["pre_session_failures"] = pre
        raise RuntimeError("pre-session cluster facts invalid: " + "; ".join(pre))
    rec.update(provision_sql_phases(facts, p, secrets_in, env=env))
    rec["descriptor_facts"] = {"socket_dir": sock, "port": int(port), "database": p["database"], "system_identifier": sysid,
                               "data_directory": data, "postmaster_pid": pidf["pid"],
                               "postmaster_start_epoch": rec["identity_epoch"], "nonce": p["nonce"]}
    rec["ok"] = True
    return rec


def inventory(p: dict, *, factory=ps.PsqlSession) -> dict:
    """Read-only digest of non-Kernel state, on one session verified against the provisioned identity."""
    env = ps._clean_env()
    s = ps._session(p["socket_dir"], p["port"], "postgres", p["database"], env, factory=factory)
    try:
        observed = ps._one_json_row(s.run(KERNEL_IDENTITY_SQL), "kernel identity query")
        mism = [k for k, v in (("system_identifier", p["system_identifier"]), ("nonce", p["nonce"]),
                               ("database", p["database"]), ("data_directory", p["data_dir"]),
                               ("socket_directory", p["socket_dir"]), ("port", int(p["port"])), ("server_addr", None))
                if observed.get(k) != v]
        if ps.proc_ppid(observed.get("backend_pid")) != p["postmaster_pid"]:
            mism.append("backend_parent")
        if mism:
            raise ps.IdentityMismatch("inventory session identity mismatch: " + ", ".join(mism))
        s.run("BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;")
        sections = {}
        for name, sql in INVENTORY_QUERIES.items():
            rows = [l for l in s.run(sql + ";") if l.strip()]
            if len(rows) != 1:
                raise ps.SessionError(f"inventory {name} returned {len(rows)} rows")
            sections[name] = json.loads(rows[0])
        s.run("ROLLBACK;")
    finally:
        rc = s.close()
    digest = hashlib.sha256(json.dumps(sections, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"role": "inventory", "phase": p.get("phase"), "sections": sections, "digest": digest,
            "close_rc": rc, "ok": rc == 0}


def main(argv: list[str]) -> int:
    role = argv[0] if argv else ""
    # F02 (01B-2A-R1): this kernel-foundation entrypoint refuses to run unless started with -I -S -B
    if sys.flags.isolated != 1 or sys.flags.no_site != 1 or not sys.dont_write_bytecode or "sitecustomize" in sys.modules:
        print(json.dumps({"role": role, "ok": False, "error": "startup contract violated (-I -S -B required)"}))
        return 2
    try:
        params = json.loads(argv[argv.index("--params") + 1])
    except (ValueError, IndexError):
        print(json.dumps({"ok": False, "error": "missing/invalid --params"}))
        return 2
    try:
        if role == "provision":
            rec = provision(params, json.loads(sys.stdin.read()))
        elif role == "inventory":
            rec = inventory(params)
        elif role == "teardown":
            rec = ps.teardown(params)
        else:
            print(json.dumps({"ok": False, "error": f"unknown role {role!r}"}))
            return 2
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError, ps.IdentityMismatch, ps.SessionError) as exc:
        print(json.dumps({"role": role, "ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps(rec, sort_keys=True, default=str))
    return 0 if rec.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
