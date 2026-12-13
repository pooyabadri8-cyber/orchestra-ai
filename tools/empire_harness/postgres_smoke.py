"""Disposable PostgreSQL smoke test (provisioning / identity / teardown) — NOT the Kernel schema.

Roles, each started by the child bootstrap through privilege_drop.py (no caps, no_new_privs, seccomp
profile "ipc" because PostgreSQL needs AF_UNIX; the private filesystem view exposes only this run's
own socket directory):

  provision  (OS user postgres)
     1. initdb a NEW data directory inside the run's private tmpfs (refuses an existing one).
     2. Capture independent facts BEFORE any SQL: system identifier via pg_controldata on the owned
        data directory; after start: postmaster.pid (PID, data dir, start epoch, port, socket dir),
        /proc/<pid>/exe and cwd of the postmaster, and the socket inode.
     3. BOOTSTRAP BOUNDARY: open an explicit provisioner session and, on that session, run a read-only
        identity query; compare with the independent facts (system identifier, canonical data dir,
        database, socket dir, port, session user, postmaster start time, Unix-socket transport,
        backend PID whose parent is the verified postmaster). A run nonce cannot exist yet, so it is
        explicitly "not applicable" at this step. Only then send mutation group 1 (roles, database).
     4. Reconnect explicitly (no \\connect inside a batch) to the new database, re-verify the bootstrap
        identity on the new session, send mutation group 2 (schemas, provenance + nonce, identity
        function, grants), then verify the FULL identity including the nonce on the same session.
  client     (OS user nobody)    every session verifies the full identity (incl. nonce, backend
                                 parent) before each mutation group; negative privilege tests.
  teardown   (OS user postgres)  stop exactly the verified postmaster (PID + data dir + start epoch +
                                 exe/cwd) and verify it is gone.

Durability boundary: default fsync/synchronous_commit/full_page_writes are left on and recorded, but
nothing here tests crash recovery, WAL replay or storage durability.
"""
from __future__ import annotations

import json
import os
import selectors
import subprocess
import sys
import time

_HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))

from empire_harness.common import PG_BIN_DIR  # noqa: E402

IDENTITY_FIELDS = ("system_identifier", "nonce", "database", "data_directory", "socket_directory", "port", "session_user_name")
BOOTSTRAP_FIELDS = ("system_identifier", "database", "data_directory", "socket_directory", "port", "session_user_name")
OWNER, MIGRATOR, RUNTIME = "harness_owner", "harness_migrator", "harness_runtime"
SESSION_TIMEOUT_S = 60.0

BOOTSTRAP_IDENTITY_SQL = (
    "SELECT json_build_object("
    "'system_identifier', (SELECT system_identifier::text FROM pg_catalog.pg_control_system()),"
    "'data_directory', pg_catalog.current_setting('data_directory'),"
    "'database', pg_catalog.current_database()::text,"
    "'socket_directory', pg_catalog.current_setting('unix_socket_directories'),"
    "'port', pg_catalog.current_setting('port')::int,"
    "'session_user_name', pg_catalog.session_user()::text,"
    "'backend_pid', pg_catalog.pg_backend_pid(),"
    "'postmaster_start_epoch', floor(extract(epoch FROM pg_catalog.pg_postmaster_start_time()))::bigint,"
    "'server_addr', pg_catalog.inet_server_addr()::text,"
    "'in_recovery', pg_catalog.pg_is_in_recovery()"
    ")::text;"
)
FULL_IDENTITY_SQL = "SELECT row_to_json(i)::text FROM harness_identity.whoami() AS i;"


class IdentityMismatch(RuntimeError):
    pass


class SessionError(RuntimeError):
    pass


def pg(tool: str) -> str:
    return os.path.join(PG_BIN_DIR, tool)


# ----------------------------------------------------------------------------- pure identity gates

def verify_identity(expected: dict, observed: dict, fields=IDENTITY_FIELDS) -> list[str]:
    """Every mismatch between trusted expected values and what the server reports. Missing values
    are mismatches; nothing is treated as 'probably fine'."""
    out = []
    for k in fields:
        if k not in expected or expected[k] in (None, ""):
            out.append(f"expected value missing: {k}")
        elif k not in observed or observed[k] is None:
            out.append(f"server did not report {k}")
        elif str(observed[k]) != str(expected[k]):
            out.append(f"{k}: expected {expected[k]!r}, server reports {observed[k]!r}")
    return out


def verify_bootstrap(facts: dict, observed: dict, backend_ppid) -> list[str]:
    """Pre-mutation (bootstrap boundary) check against independently captured cluster facts."""
    out = verify_identity(facts, observed, BOOTSTRAP_FIELDS)
    if facts.get("postmaster_start_epoch") is None or observed.get("postmaster_start_epoch") is None:
        out.append("postmaster start time unavailable")
    elif abs(int(observed["postmaster_start_epoch"]) - int(facts["postmaster_start_epoch"])) > 1:
        out.append("postmaster start time differs from postmaster.pid (different server instance)")
    if observed.get("server_addr") is not None:
        out.append(f"connection is not over the private Unix socket (server_addr={observed.get('server_addr')})")
    if observed.get("in_recovery") is not False:
        out.append("server is in recovery / unexpected state")
    if facts.get("postmaster_pid") is None or backend_ppid != facts.get("postmaster_pid"):
        out.append(f"backend parent {backend_ppid} is not the verified postmaster {facts.get('postmaster_pid')}")
    return out


def proc_ppid(pid) -> int | None:
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            data = fh.read()
        return int(data[data.rindex(")") + 2:].split()[1])
    except (OSError, ValueError, TypeError):
        return None


class PsqlSession:
    """One psql process == one server connection. Statements are delimited with a unique \\echo
    sentinel so results are read back on the same connection. Every read has a deadline."""

    def __init__(self, argv: list[str], env: dict, on_error_stop: bool = True, timeout: float = SESSION_TIMEOUT_S):
        self.argv = argv + ["-v", f"ON_ERROR_STOP={1 if on_error_stop else 0}"]
        self.timeout = timeout
        self.proc = subprocess.Popen(self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, env=env, bufsize=0, close_fds=True)
        self._buf = b""
        self._n = 0
        self.sent: list[str] = []
        self.closed_rc: int | None = None

    def _readline(self, deadline: float) -> str | None:
        sel = selectors.DefaultSelector()
        sel.register(self.proc.stdout, selectors.EVENT_READ)
        try:
            while b"\n" not in self._buf:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise SessionError("session read deadline exceeded")
                if not sel.select(timeout=min(left, 1.0)):
                    continue
                chunk = os.read(self.proc.stdout.fileno(), 65536)
                if not chunk:
                    return None
                self._buf += chunk
                if len(self._buf) > (4 << 20):
                    raise SessionError("session output exceeded 4 MiB")
        finally:
            sel.close()
        line, self._buf = self._buf.split(b"\n", 1)
        return line.decode("utf-8", "replace")

    def run(self, sql: str) -> list[str]:
        self._n += 1
        sentinel = f"__EMPIRE_HARNESS_END_{self._n}__"
        self.sent.append(sql)
        try:
            self.proc.stdin.write((sql.rstrip() + f"\n\\echo {sentinel}\n").encode())
        except (BrokenPipeError, ValueError) as exc:
            raise SessionError(f"session closed before statement {self._n}") from exc
        deadline = time.monotonic() + self.timeout
        lines = []
        while True:
            line = self._readline(deadline)
            if line is None:
                raise SessionError(f"session ended before sentinel; output: {lines[-5:]}")
            if line == sentinel:
                return lines
            lines.append(line)

    def close(self) -> int:
        for action in (lambda: self.proc.stdin.write(b"\\q\n"), lambda: self.proc.stdin.close()):
            try:
                action()
            except (BrokenPipeError, ValueError, OSError):
                pass
        try:
            self.closed_rc = self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.closed_rc = self.proc.wait()
            self.closed_rc = self.closed_rc if self.closed_rc else -9
        try:
            self.proc.stdout.close()
        except OSError:
            pass
        return self.closed_rc


def _one_json_row(lines: list[str], what: str) -> dict:
    rows = [l for l in lines if l.strip()]
    if len(rows) != 1:
        raise IdentityMismatch(f"{what} returned {len(rows)} rows: {rows[-3:]}")
    try:
        obj = json.loads(rows[0])
    except ValueError as exc:
        raise IdentityMismatch(f"{what} row not JSON: {rows[0][:200]!r}") from exc
    if not isinstance(obj, dict):
        raise IdentityMismatch(f"{what} row is not an object")
    return obj


def read_identity(session) -> dict:
    return _one_json_row(session.run(FULL_IDENTITY_SQL), "identity query")


def read_bootstrap_identity(session) -> dict:
    return _one_json_row(session.run(BOOTSTRAP_IDENTITY_SQL), "bootstrap identity query")


def _check_backend_unchanged(session, backend_pid) -> None:
    pid_lines = [l for l in session.run("SELECT pg_catalog.pg_backend_pid();") if l.strip()]
    if pid_lines != [str(backend_pid)]:
        raise IdentityMismatch(f"backend changed during guarded block: {backend_pid} -> {pid_lines}")


def guarded(session, expected: dict, statements: list[str], *, postmaster_pid=None, ppid_fn=proc_ppid) -> dict:
    """Full identity (incl. nonce) on ``session``; when ``postmaster_pid`` is given the backend must be
    its child. Only then are ``statements`` sent on the same session; the backend PID is re-read."""
    observed = read_identity(session)
    mismatches = verify_identity(expected, observed)
    if postmaster_pid is not None:
        pp = ppid_fn(observed.get("backend_pid"))
        if pp != postmaster_pid:
            mismatches.append(f"backend parent {pp} is not the verified postmaster {postmaster_pid}")
    if mismatches:
        raise IdentityMismatch("; ".join(mismatches))
    outputs = [session.run(s) for s in statements]
    _check_backend_unchanged(session, observed.get("backend_pid"))
    return {"identity": {k: observed.get(k) for k in (*IDENTITY_FIELDS, "server_version", "backend_pid")},
            "statements": len(statements), "outputs": outputs}


def bootstrap_guarded(session, facts: dict, statements: list[str], *, ppid_fn=proc_ppid) -> dict:
    """Bootstrap-boundary guard (no nonce yet): verify against independent facts, then mutate."""
    observed = read_bootstrap_identity(session)
    mismatches = verify_bootstrap(facts, observed, ppid_fn(observed.get("backend_pid")))
    if mismatches:
        raise IdentityMismatch("; ".join(mismatches))
    outputs = [session.run(s) for s in statements]
    _check_backend_unchanged(session, observed.get("backend_pid"))
    return {"identity": observed, "statements": len(statements), "outputs": outputs,
            "fields_verified": list(BOOTSTRAP_FIELDS) + ["postmaster_start_epoch", "transport=unix-socket", "backend_parent"],
            "nonce": "not applicable at bootstrap boundary (created only after this verification)"}


# ---------------------------------------------------------------------------------------- helpers

def _run(argv, env, stdin=None, timeout=180) -> dict:
    t = time.monotonic()
    try:
        r = subprocess.run(argv, input=stdin, capture_output=True, text=True, env=env, timeout=timeout)
        rc, so, se = r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired as exc:
        rc, so, se = -9, str(exc.stdout or "")[-4000:], f"TIMEOUT after {timeout}s"
    return {"argv": argv, "rc": rc, "stdout": so[-4000:], "stderr": se[-4000:], "seconds": round(time.monotonic() - t, 3)}


def _controldata(data: str, env: dict) -> dict:
    r = _run([pg("pg_controldata"), "-D", data], env, timeout=60)
    out = {}
    for line in r["stdout"].splitlines():
        k, _, v = line.partition(":")
        out[k.strip()] = v.strip()
    return {"rc": r["rc"], "fields": out}


def read_pidfile(data: str) -> dict:
    with open(os.path.join(data, "postmaster.pid")) as fh:
        lines = fh.read().splitlines()
    return {"pid": int(lines[0]), "data_dir": lines[1], "start_epoch": int(lines[2]), "port": int(lines[3]),
            "socket_dir": lines[4], "listen_addr": lines[5] if len(lines) > 5 else None,
            "status": lines[7].strip() if len(lines) > 7 else None}


def postmaster_process_facts(pid: int) -> dict:
    def rl(p):
        try:
            return os.readlink(p)
        except OSError:
            return None
    return {"exe": rl(f"/proc/{pid}/exe"), "cwd": rl(f"/proc/{pid}/cwd"),
            "uid": os.stat(f"/proc/{pid}").st_uid if os.path.exists(f"/proc/{pid}") else None}


def _session(sock, port, user, db, env, on_error_stop=True, timeout=SESSION_TIMEOUT_S, factory=PsqlSession):
    argv = [pg("psql"), "-X", "-q", "-A", "-t", "-h", sock, "-p", str(port), "-U", user, "-d", db]
    return factory(argv, env, on_error_stop=on_error_stop, timeout=timeout)


def _clean_env() -> dict:
    """No inherited PG* defaults may influence a connection."""
    return {k: v for k, v in os.environ.items() if not k.startswith("PG") or k in ("PGPASSFILE", "PGCONNECT_TIMEOUT")}


# ---------------------------------------------------------------------------------------- roles

def provision_sql_phases(facts: dict, p: dict, secrets_in: dict, *, factory=PsqlSession, ppid_fn=proc_ppid, env=None) -> dict:
    """Mutation phases of provisioning; each session is verified before any statement it carries.
    Separated from provision() so that stub sessions can prove the gate (unit tests)."""
    env = _clean_env() if env is None else env
    sock, port, db, nonce = p["socket_dir"], p["port"], p["database"], p["nonce"]
    rec: dict = {"sessions": []}
    # -- session 1: bootstrap boundary on the maintenance database ------------------------------------
    s1 = _session(sock, port, "postgres", "postgres", env, factory=factory)
    try:
        g1 = bootstrap_guarded(s1, {**facts, "database": "postgres"}, [
            "SET log_min_error_statement = 'panic';",
            "SET log_statement = 'none';",
            f"CREATE ROLE {OWNER} NOLOGIN;",
            f"CREATE ROLE {MIGRATOR} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE IN ROLE {OWNER} PASSWORD '{secrets_in['migrator_password']}';",
            f"CREATE ROLE {RUNTIME} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD '{secrets_in['runtime_password']}';",
            f"CREATE DATABASE {db} OWNER {OWNER};",
            f"REVOKE ALL ON DATABASE {db} FROM PUBLIC;",
            f"GRANT CONNECT ON DATABASE {db} TO {MIGRATOR}, {RUNTIME};",
        ], ppid_fn=ppid_fn)
        rec["sessions"].append({"session": 1, "database": "postgres", "bootstrap_identity": g1["identity"],
                                "fields_verified": g1["fields_verified"], "nonce": g1["nonce"], "statements": g1["statements"]})
    finally:
        rc1 = s1.close()
    rec["sessions"][-1]["close_rc"] = rc1
    if rc1 != 0:
        raise SessionError(f"provisioner session 1 closed with rc={rc1} (mutations may have been applied)")
    # -- session 2: explicit reconnect to the new database; re-verify before mutation group 2 -------
    s2 = _session(sock, port, "postgres", db, env, factory=factory)
    try:
        g2 = bootstrap_guarded(s2, {**facts, "database": db}, [
            "SET log_min_error_statement = 'panic';",
            "REVOKE ALL ON SCHEMA public FROM PUBLIC;",
            f"CREATE SCHEMA harness_smoke AUTHORIZATION {OWNER};",
            "CREATE SCHEMA harness_identity AUTHORIZATION postgres;",
            "REVOKE ALL ON SCHEMA harness_identity FROM PUBLIC;",
            f"GRANT USAGE ON SCHEMA harness_identity TO {MIGRATOR}, {RUNTIME};",
            "CREATE TABLE harness_identity.provenance (nonce text PRIMARY KEY, created_at timestamptz NOT NULL DEFAULT now());",
            "REVOKE ALL ON harness_identity.provenance FROM PUBLIC;",
            f"INSERT INTO harness_identity.provenance (nonce) VALUES ('{nonce}');",
            """CREATE FUNCTION harness_identity.whoami()
 RETURNS TABLE (system_identifier text, nonce text, database text, data_directory text,
                socket_directory text, port int, server_version text, session_user_name text, backend_pid int)
 LANGUAGE sql STABLE SECURITY DEFINER
 SET search_path = pg_catalog, pg_temp
AS $f$
 SELECT (SELECT s.system_identifier::text FROM pg_catalog.pg_control_system() AS s),
        (SELECT p.nonce FROM harness_identity.provenance AS p),
        pg_catalog.current_database()::text,
        pg_catalog.current_setting('data_directory'),
        pg_catalog.current_setting('unix_socket_directories'),
        pg_catalog.current_setting('port')::int,
        pg_catalog.current_setting('server_version'),
        pg_catalog.session_user()::text,
        pg_catalog.pg_backend_pid()
$f$;""",
            "REVOKE ALL ON FUNCTION harness_identity.whoami() FROM PUBLIC;",
            f"GRANT EXECUTE ON FUNCTION harness_identity.whoami() TO {MIGRATOR}, {RUNTIME};",
        ], ppid_fn=ppid_fn)
        # provenance now exists: the full identity INCLUDING the nonce must hold on this same session
        full = read_identity(s2)
        expected_full = {k: facts.get(k) for k in BOOTSTRAP_FIELDS}
        expected_full.update({"database": db, "nonce": nonce, "session_user_name": "postgres"})
        mism = verify_identity(expected_full, full)
        if str(full.get("backend_pid")) != str(g2["identity"].get("backend_pid")):
            mism.append("backend changed between bootstrap and full identity check")
        if mism:
            raise IdentityMismatch("post-provenance identity: " + "; ".join(mism))
        settings = s2.run("SELECT name || '=' || setting FROM pg_settings WHERE name IN ('fsync','synchronous_commit',"
                          "'full_page_writes','listen_addresses','unix_socket_directories','port','dynamic_shared_memory_type',"
                          "'server_version','data_directory','password_encryption','shared_memory_type') ORDER BY name;")
        roles = s2.run("SELECT rolname || '|' || rolsuper || '|' || rolinherit || '|' || rolcanlogin || '|' || rolcreatedb || '|' || "
                       "rolcreaterole FROM pg_roles WHERE rolname LIKE 'harness_%' ORDER BY rolname;")
        rec["sessions"].append({"session": 2, "database": db, "bootstrap_identity": g2["identity"],
                                "fields_verified": g2["fields_verified"], "statements": g2["statements"],
                                "full_identity_after_provenance": {k: full.get(k) for k in IDENTITY_FIELDS}})
        rec["settings"] = dict(l.split("=", 1) for l in settings if "=" in l)
        rec["roles"] = [l for l in roles if l.strip()]
    finally:
        rc2 = s2.close()
    rec["sessions"][-1].update({"close_rc": rc2})
    if rc2 != 0:
        raise SessionError(f"provisioner session 2 closed with rc={rc2} (mutations may have been applied)")
    return rec


def provision(p: dict, secrets_in: dict) -> dict:
    env = _clean_env()
    data, sock, port = p["data_dir"], p["socket_dir"], str(p["port"])
    rec: dict = {"role": "provision", "steps": []}
    if os.path.lexists(data):
        raise RuntimeError("data directory already exists; refusing to reuse")
    if os.path.realpath(os.path.dirname(data)) != os.path.dirname(data):
        raise RuntimeError("data directory parent is not canonical")
    rec["steps"].append(_run([pg("initdb"), "-D", data, "-U", "postgres", "--auth-local=peer", "--auth-host=reject",
                              "-E", "UTF8", "--locale=C", "--no-instructions"], env, timeout=300))
    if rec["steps"][-1]["rc"] != 0:
        raise RuntimeError("initdb failed")
    # independent identity, read from the owned data directory before the server even starts
    cd = _controldata(data, env)
    sysid = cd["fields"].get("Database system identifier")
    rec["controldata"] = {"rc": cd["rc"], "system_identifier": sysid, "state": cd["fields"].get("Database cluster state")}
    if cd["rc"] != 0 or not sysid:
        raise RuntimeError("cannot read independent system identifier")
    hba = (f"local all postgres peer\n"
           f"local {p['database']} {MIGRATOR} scram-sha-256\n"
           f"local {p['database']} {RUNTIME} scram-sha-256\n"
           "local all all reject\n"
           "host all all 0.0.0.0/0 reject\n")
    with open(os.path.join(data, "pg_hba.conf"), "w") as fh:
        fh.write(hba)
    opts = (f"-c listen_addresses='' -c unix_socket_directories='{sock}' -c port={port} "
            "-c unix_socket_permissions=0777 -c logging_collector=off -c log_connections=on "
            "-c log_disconnections=on -c password_encryption=scram-sha-256 -c log_min_error_statement=panic")
    rec["steps"].append(_run([pg("pg_ctl"), "-D", data, "-l", p["server_log"], "-o", opts, "-w", "-t", "60", "start"], env))
    if rec["steps"][-1]["rc"] != 0:
        raise RuntimeError("pg_ctl start failed")
    pidf = read_pidfile(data)
    procf = postmaster_process_facts(pidf["pid"])
    sockpath = os.path.join(sock, f".s.PGSQL.{port}")
    facts = {
        "system_identifier": sysid,
        "data_directory": data,
        "socket_directory": sock,
        "port": int(port),
        "session_user_name": "postgres",
        "postmaster_pid": pidf["pid"],
        "postmaster_start_epoch": pidf["start_epoch"],
    }
    pre = []
    if pidf["data_dir"] != data or os.path.realpath(data) != data:
        pre.append("postmaster.pid data dir is not the owned canonical data directory")
    if pidf["port"] != int(port) or pidf["socket_dir"] != sock:
        pre.append("postmaster.pid endpoint differs from the configured private endpoint")
    if pidf["listen_addr"] not in ("", None):
        pre.append(f"postmaster listens on TCP address {pidf['listen_addr']!r}")
    if procf["exe"] is None or os.path.realpath(procf["exe"]) != os.path.realpath(pg("postgres")):
        pre.append(f"postmaster exe {procf['exe']!r} is not {pg('postgres')}")
    if procf["cwd"] != data:
        pre.append(f"postmaster cwd {procf['cwd']!r} is not the data directory")
    if procf["uid"] != os.getuid():
        pre.append("postmaster not owned by the provisioning identity")
    try:
        import stat as _st
        if not _st.S_ISSOCK(os.lstat(sockpath).st_mode):
            pre.append("socket path is not a socket")
    except OSError:
        pre.append("private socket missing")
    rec["independent_facts"] = {**facts, "pidfile": pidf, "process": procf, "socket": sockpath}
    rec["postmaster_pid"] = pidf["pid"]
    rec["postmaster_start_epoch"] = pidf["start_epoch"]
    if pre:
        rec["pre_session_failures"] = pre
        raise RuntimeError("pre-session cluster facts invalid: " + "; ".join(pre))
    rec.update(provision_sql_phases(facts, p, secrets_in, env=env))
    rec["expected_identity"] = {"system_identifier": sysid, "nonce": p["nonce"], "database": p["database"],
                                "data_directory": data, "socket_directory": sock, "port": int(port)}
    rec["server_version"] = rec.get("settings", {}).get("server_version")
    rec["ok"] = True
    return rec


def client(p: dict) -> dict:
    env = _clean_env()
    exp = dict(p["expected_identity"])
    pm = p["postmaster_pid"]
    sock, port, db = p["socket_dir"], p["port"], p["database"]
    rec: dict = {"role": "client", "checks": {}, "close_rc": {}}
    c = rec["checks"]

    mig = _session(sock, port, MIGRATOR, db, env)
    try:
        create = guarded(mig, {**exp, "session_user_name": MIGRATOR}, [
            f"SET ROLE {OWNER};",
            "CREATE TABLE harness_smoke.probe_t (id int PRIMARY KEY, note text NOT NULL);",
            f"GRANT USAGE ON SCHEMA harness_smoke TO {RUNTIME};",
            f"GRANT SELECT, INSERT ON harness_smoke.probe_t TO {RUNTIME};",
            "RESET ROLE;",
        ], postmaster_pid=pm)
        rec["migrator_create"] = {"identity": create["identity"], "statements": create["statements"]}
        c["migrator_identity_verified_before_mutation"] = True

        rt = _session(sock, port, RUNTIME, db, env, on_error_stop=False)
        try:
            facts = guarded(rt, {**exp, "session_user_name": RUNTIME}, [
                "SELECT json_build_object("
                "'is_superuser', (SELECT rolsuper FROM pg_roles WHERE rolname = current_user),"
                "'owns_database', (SELECT datdba = (SELECT oid FROM pg_roles WHERE rolname = current_user) FROM pg_database WHERE datname = current_database()),"
                "'owns_schema', (SELECT nspowner = (SELECT oid FROM pg_roles WHERE rolname = current_user) FROM pg_namespace WHERE nspname = 'harness_smoke'),"
                "'member_of_owner', pg_has_role(current_user, 'harness_owner', 'MEMBER'),"
                "'can_create_in_db', has_database_privilege(current_user, current_database(), 'CREATE'),"
                "'can_create_in_schema', has_schema_privilege(current_user, 'harness_smoke', 'CREATE'),"
                "'can_create_in_identity_schema', has_schema_privilege(current_user, 'harness_identity', 'CREATE'),"
                "'can_update_provenance', has_table_privilege(current_user, 'harness_identity.provenance', 'UPDATE'),"
                "'can_execute_identity_as_public', has_function_privilege('public', 'harness_identity.whoami()', 'EXECUTE')"
                ")::text;",
            ], postmaster_pid=pm)
            rec["runtime_identity"] = facts["identity"]
            c["runtime_identity_verified"] = True
            f = json.loads([l for l in facts["outputs"][0] if l.strip()][0])
            rec["runtime_role_facts"] = f
            c["runtime_not_superuser"] = f["is_superuser"] is False
            c["runtime_not_db_or_schema_owner"] = f["owns_database"] is False and f["owns_schema"] is False
            c["runtime_not_member_of_owner"] = f["member_of_owner"] is False
            c["runtime_cannot_create"] = f["can_create_in_db"] is False and f["can_create_in_schema"] is False
            c["identity_objects_protected_from_runtime"] = f["can_create_in_identity_schema"] is False and f["can_update_provenance"] is False
            c["identity_function_not_public"] = f["can_execute_identity_as_public"] is False
            dml = guarded(rt, {**exp, "session_user_name": RUNTIME}, [
                f"INSERT INTO harness_smoke.probe_t VALUES (1, '{p['nonce']}');",
                "SELECT count(*) FROM harness_smoke.probe_t;",
            ], postmaster_pid=pm)
            c["runtime_dml_guarded_insert_select"] = [l for l in dml["outputs"][1] if l.strip()] == ["1"]
            neg = guarded(rt, {**exp, "session_user_name": RUNTIME}, [
                "DROP TABLE harness_smoke.probe_t;",
                "UPDATE harness_identity.provenance SET nonce = 'tampered';",
                "CREATE OR REPLACE FUNCTION harness_identity.whoami() RETURNS int LANGUAGE sql AS $$ SELECT 1 $$;",
            ], postmaster_pid=pm)
            rec["runtime_negative_attempts"] = neg["outputs"]
            c["runtime_drop_denied"] = any("must be owner" in l for l in neg["outputs"][0])
            c["runtime_provenance_update_denied"] = any("permission denied" in l for l in neg["outputs"][1])
            c["runtime_identity_function_replace_denied"] = any("permission denied" in l for l in neg["outputs"][2])
            # the identity is unchanged after the attempted edits (nonce still the trusted one)
            after = read_identity(rt)
            c["identity_unchanged_after_runtime_attempts"] = not verify_identity({**exp, "session_user_name": RUNTIME}, after)
        finally:
            rec["close_rc"]["runtime"] = rt.close()

        dropped = guarded(mig, {**exp, "session_user_name": MIGRATOR}, [
            f"SET ROLE {OWNER};", "DROP TABLE harness_smoke.probe_t;",
            "SELECT to_regclass('harness_smoke.probe_t') IS NULL;", "RESET ROLE;",
        ], postmaster_pid=pm)
        c["migrator_identity_reverified_before_drop"] = True
        c["same_backend_for_create_and_drop"] = create["identity"]["backend_pid"] == dropped["identity"]["backend_pid"]
        c["probe_table_removed"] = [l for l in dropped["outputs"][2] if l.strip()] == ["t"]
    finally:
        rec["close_rc"]["migrator"] = mig.close()
    c["all_sessions_closed_rc0"] = all(v == 0 for v in rec["close_rc"].values()) and len(rec["close_rc"]) == 2
    rec["ok"] = all(v is True for v in c.values()) and len(c) >= 16
    return rec


def teardown(p: dict) -> dict:
    env = _clean_env()
    data = p["data_dir"]
    rec: dict = {"role": "teardown"}
    pidf = read_pidfile(data)
    procf = postmaster_process_facts(pidf["pid"])
    rec["pidfile"], rec["process"] = pidf, procf
    mism = []
    if pidf["pid"] != p["postmaster_pid"] or pidf["data_dir"] != data or pidf["start_epoch"] != p["postmaster_start_epoch"]:
        mism.append("postmaster.pid does not match this run's PID/data directory/start time")
    if procf["cwd"] != data or procf["exe"] is None or os.path.realpath(procf["exe"]) != os.path.realpath(pg("postgres")):
        mism.append("process behind the PID is not this run's postmaster")
    if mism:
        rec["ok"] = False
        rec["error"] = "; ".join(mism) + "; refusing to stop"
        return rec
    rec["stop"] = _run([pg("pg_ctl"), "-D", data, "-m", "fast", "-w", "-t", "60", "stop"], env)
    rec["stop"].pop("argv", None)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and os.path.exists(f"/proc/{pidf['pid']}") and not _is_zombie(pidf["pid"]):
        time.sleep(0.2)
    rec["postmaster_gone_or_zombie"] = not os.path.exists(f"/proc/{pidf['pid']}") or _is_zombie(pidf["pid"])
    rec["pidfile_removed"] = not os.path.exists(os.path.join(data, "postmaster.pid"))
    rec["socket_removed"] = not os.path.exists(os.path.join(p["socket_dir"], f".s.PGSQL.{p['port']}"))
    try:
        with open(p["server_log"], errors="replace") as fh:
            rec["server_log_tail"] = fh.read()[-20000:]
    except OSError as exc:
        rec["server_log_tail"] = f"unreadable: {exc}"
    rec["ok"] = rec["stop"]["rc"] == 0 and rec["postmaster_gone_or_zombie"] and rec["pidfile_removed"] and rec["socket_removed"]
    return rec


def _is_zombie(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as fh:
            data = fh.read()
        return data[data.rindex(")") + 2] == "Z"
    except (OSError, ValueError):
        return True


def main(argv: list[str]) -> int:
    role = argv[0] if argv else ""
    try:
        params = json.loads(argv[argv.index("--params") + 1])
    except (ValueError, IndexError):
        print(json.dumps({"ok": False, "error": "missing/invalid --params"}))
        return 2
    try:
        if role == "provision":
            secrets_in = json.loads(sys.stdin.read())
            rec = provision(params, secrets_in)
        elif role == "client":
            rec = client(params)
        elif role == "teardown":
            rec = teardown(params)
        else:
            print(json.dumps({"ok": False, "error": f"unknown role {role!r}"}))
            return 2
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError, IdentityMismatch, SessionError) as exc:
        print(json.dumps({"role": role, "ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps(rec, sort_keys=True, default=str))
    return 0 if rec.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
