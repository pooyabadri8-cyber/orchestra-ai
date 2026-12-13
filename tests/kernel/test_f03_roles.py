"""F03: effective owner / migrator / runtime separation (catalog privileges AND negative SQL)."""
from __future__ import annotations

import json

import pytest
from kernel_testlib import ensure_revision, live_session

pytestmark = pytest.mark.live

ROLE_SQL = ("SELECT pg_catalog.json_agg(pg_catalog.json_build_array(r.rolname::text, r.rolsuper, r.rolinherit, "
            "r.rolcanlogin, r.rolcreatedb, r.rolcreaterole, r.rolbypassrls, r.rolreplication) ORDER BY r.rolname)::text "
            "FROM pg_catalog.pg_roles r WHERE r.rolname IN ('kernel_owner', 'kernel_migrator', 'kernel_runtime')")
MEMBER_SQL = ("SELECT COALESCE(pg_catalog.json_agg(pg_catalog.json_build_array(m.rolname::text, r.rolname::text) "
              "ORDER BY m.rolname, r.rolname), '[]'::json)::text FROM pg_catalog.pg_auth_members a "
              "JOIN pg_catalog.pg_roles r ON r.oid = a.roleid JOIN pg_catalog.pg_roles m ON m.oid = a.member "
              "WHERE pg_catalog.starts_with(m.rolname::text, 'kernel_') "
              "OR pg_catalog.starts_with(r.rolname::text, 'kernel_')")


def _json(s, sql):
    return json.loads(s.fetch_row(sql)[0])


def _priv(s, expr) -> bool:
    return _json(s, f"SELECT pg_catalog.to_json({expr})::text")


def test_role_attributes_and_membership(live_config):
    ensure_revision(live_config, want_head=True)
    s = live_session(live_config, "health")
    try:
        roles = {r[0]: r[1:] for r in _json(s, ROLE_SQL)}
        #                  super  inherit login  createdb createrole bypassrls replication
        assert roles["kernel_owner"] == [False, True, False, False, False, False, False]
        assert roles["kernel_migrator"] == [False, False, True, False, False, False, False]
        assert roles["kernel_runtime"] == [False, False, True, False, False, False, False]
        assert _json(s, MEMBER_SQL) == [["kernel_migrator", "kernel_owner"]]
    finally:
        s.rollback()
        s.close()


def test_runtime_catalog_privileges(live_config):
    ensure_revision(live_config, want_head=True)
    s = live_session(live_config, "health")
    db_name = live_config.descriptor.database
    try:
        r = "'kernel_runtime'"
        denied = [
            f"pg_catalog.has_database_privilege({r}, '{db_name}', 'CREATE')",
            f"pg_catalog.has_database_privilege({r}, '{db_name}', 'TEMPORARY')",
            f"pg_catalog.has_schema_privilege({r}, 'kernel', 'CREATE')",
            f"pg_catalog.has_schema_privilege({r}, 'kernel_migrations', 'CREATE')",
            f"pg_catalog.has_schema_privilege({r}, 'public', 'USAGE')",
            f"pg_catalog.has_schema_privilege({r}, 'public', 'CREATE')",
            f"pg_catalog.has_table_privilege({r}, 'kernel.kernel_info', 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')",
            f"pg_catalog.has_table_privilege({r}, 'kernel_migrations.alembic_version', 'INSERT,UPDATE,DELETE,TRUNCATE')",
            f"pg_catalog.pg_has_role({r}, 'kernel_owner', 'MEMBER')",
            f"pg_catalog.pg_has_role({r}, 'kernel_migrator', 'MEMBER')",
            "pg_catalog.pg_has_role('kernel_migrator', 'kernel_owner', 'USAGE')",  # NOINHERIT: no implicit owner rights
        ]
        for expr in denied:
            assert _priv(s, expr) is False, expr
        allowed = [
            f"pg_catalog.has_schema_privilege({r}, 'kernel', 'USAGE')",
            f"pg_catalog.has_table_privilege({r}, 'kernel.kernel_info', 'SELECT')",
            f"pg_catalog.has_table_privilege({r}, 'kernel_migrations.alembic_version', 'SELECT')",
            "pg_catalog.pg_has_role('kernel_migrator', 'kernel_owner', 'MEMBER')",
        ]
        for expr in allowed:
            assert _priv(s, expr) is True, expr
        public_grants = _json(s, "SELECT pg_catalog.to_json(count(*))::text FROM pg_catalog.pg_namespace n, "
                                 "pg_catalog.aclexplode(n.nspacl) a WHERE n.nspname IN ('kernel', 'kernel_migrations', 'public') "
                                 "AND a.grantee = 0")
        assert public_grants == 0
    finally:
        s.rollback()
        s.close()


NEGATIVE_RUNTIME_SQL = (
    "CREATE SCHEMA kernel_probe_x",
    "CREATE TABLE kernel.kernel_probe_x (x int)",
    "INSERT INTO kernel_migrations.alembic_version (version_num) VALUES ('x')",
    "UPDATE kernel.kernel_info SET contract = contract",
    "DELETE FROM kernel.kernel_info",
    "SELECT * FROM public.legacy_sentinel",
    "SET ROLE kernel_owner",
    "CREATE ROLE kernel_probe_x",
    "DROP TABLE kernel.kernel_info",
    "CREATE TEMPORARY TABLE kernel_probe_tmp (x int)",
)


def test_runtime_negative_sql_attempts_are_denied(live_config):
    ensure_revision(live_config, want_head=True)
    for sql in NEGATIVE_RUNTIME_SQL:
        s = live_session(live_config, "health")
        try:
            s.rollback()
            with pytest.raises(Exception) as info:
                s.execute(sql)
            text = str(info.value).lower()
            assert "permission denied" in text or "must be" in text or "insufficient" in text, (sql, type(info.value).__name__)
        finally:
            s.rollback()
            s.close()


def test_migrator_without_role_switch_cannot_create_in_kernel_or_public(live_config):
    ensure_revision(live_config, want_head=True)
    for sql in ("CREATE TABLE kernel.kernel_probe_y (x int)", "CREATE TABLE public.kernel_probe_y (x int)",
                "CREATE ROLE kernel_probe_y", "CREATE DATABASE kernel_probe_y"):
        s = live_session(live_config, "upgrade")
        try:
            s.rollback()
            with pytest.raises(Exception):
                s.execute(sql)
        finally:
            s.rollback()
            s.close()
