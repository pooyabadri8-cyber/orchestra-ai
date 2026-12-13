"""Database access for the Kernel foundation: one physical connection per operation.

* ``SqlAlchemyConnector.open(role)`` imports psycopg/SQLAlchemy lazily, connects ONLY through the
  descriptor's Unix socket directory (never TCP, never ambient settings) with ``autocommit=False``,
  wraps that single DBAPI connection in an engine with ``StaticPool`` and a creator that refuses a
  second physical connection (``ReconnectDenied``): no pool, no reconnect, no unverified fallback.
* ``health`` is read-only: it starts a ``READ ONLY`` transaction, verifies the identity on that
  connection, reads the Alembic revision, the exact object inventory and the singleton row, and
  always rolls back. It never creates, migrates or writes anything.
* ``migrate`` (upgrade | downgrade) verifies the identity on the migrator connection, switches to
  ``kernel_owner`` with ``SET LOCAL ROLE`` and re-verifies, checks the exact pre-state, runs Alembic
  on that SAME verified connection (Alembic receives it via ``Config.attributes``; env.py refuses any
  other), re-verifies, checks the exact post-state and only then commits. Any failure rolls back the
  whole transaction (transactional DDL); unknown state is never "cleaned up".
"""
from __future__ import annotations

import json
import os

from orchestra.kernel import HEAD_REVISION, KERNEL_CONTRACT
from orchestra.kernel.bootstrap.config import ROLES, KernelConfig, TargetDescriptor
from orchestra.kernel.errors import (DatabaseUnavailable, DependencyUnavailable, IdentityMismatch, InventoryUnexpected,
                                     KernelError, MigrationFailed, ReconnectDenied)
from orchestra.kernel.infrastructure import inventory
from orchestra.kernel.infrastructure.guards import MutationGuard

CONNECT_TIMEOUT_S = 10
VERSION_TABLE_SQL = ("SELECT pg_catalog.json_build_object('present', "
                     "pg_catalog.to_regclass('kernel_migrations.alembic_version') IS NOT NULL)::text")
REVISION_SQL = ("SELECT COALESCE(pg_catalog.json_agg(v.version_num::text ORDER BY v.version_num), '[]'::json)::text "
                "FROM kernel_migrations.alembic_version AS v")
INFO_SQL = ("SELECT COALESCE(pg_catalog.json_agg(pg_catalog.json_build_object('singleton', k.singleton, "
            "'contract', k.contract, 'schema_revision', k.schema_revision)), '[]'::json)::text FROM kernel.kernel_info AS k")


def migrations_dir() -> str:
    """<root>/migrations/kernel, where <root> contains orchestra/kernel (repository or sanitized snapshot)."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(here, "..", "..", "..", "migrations", "kernel"))


class SqlAlchemySession:
    """One physical connection inside one explicit transaction (guards.Session)."""

    def __init__(self, engine, connection):
        self._engine = engine
        self.connection = connection

    def _dbapi(self):
        return self.connection.connection.dbapi_connection

    def fetch_row(self, sql: str) -> tuple:
        return tuple(self.connection.exec_driver_sql(sql).one())

    def execute(self, sql: str) -> None:
        self.connection.exec_driver_sql(sql)

    def backend_pid(self) -> int:
        return self._dbapi().info.backend_pid

    def autocommit(self) -> bool:
        return bool(self._dbapi().autocommit)

    def commit(self) -> None:
        self.connection.commit()

    def rollback(self) -> None:
        self.connection.rollback()

    def close(self) -> None:
        try:
            self.connection.close()
        finally:
            self._engine.dispose()


class SqlAlchemyConnector:
    def __init__(self, descriptor: TargetDescriptor):
        self.descriptor = descriptor

    def open(self, role: str) -> SqlAlchemySession:
        if role not in ROLES.values() or role == ROLES["owner"]:
            raise KernelError("connections are opened only as the migrator or runtime login role")
        try:
            import psycopg
            import sqlalchemy
            from sqlalchemy.pool import StaticPool
        except ImportError as exc:
            raise DependencyUnavailable(f"database dependency unavailable: {exc.name}") from None
        d = self.descriptor
        made: list = []

        def creator():
            if made:
                raise ReconnectDenied("a second physical connection was requested; refused")
            made.append(1)
            return psycopg.connect(host=d.socket_dir, port=d.port, dbname=d.database, user=role,
                                   connect_timeout=CONNECT_TIMEOUT_S, autocommit=False,
                                   application_name="orchestra-kernel", sslmode="disable")
        engine = sqlalchemy.create_engine("postgresql+psycopg://", creator=creator, poolclass=StaticPool)
        try:
            conn = engine.connect()
        except ReconnectDenied:
            engine.dispose()
            raise
        except Exception:  # noqa: BLE001 - never echo driver messages (may contain paths/DSNs)
            engine.dispose()
            raise DatabaseUnavailable("database unreachable through the trusted socket") from None
        return SqlAlchemySession(engine, conn)


def _json_row(session, sql: str):
    row = session.fetch_row(sql)
    if not (isinstance(row, tuple) and len(row) == 1 and type(row[0]) is str):
        raise KernelError("unexpected result shape")
    return json.loads(row[0])


def read_revision(session):
    """None if the version table does not exist, else the list of version numbers."""
    if _json_row(session, VERSION_TABLE_SQL).get("present") is not True:
        return None
    return _json_row(session, REVISION_SQL)


def _state(session) -> tuple:
    rev = read_revision(session)
    inv = inventory.read_inventory(session)
    return rev, inv


def health(config: KernelConfig, *, connector=None) -> dict:
    """Read-only health report. Healthy only with verified identity, head revision, exact inventory
    and the singleton row. Never mutates."""
    rep = {"status": "degraded", "env": config.env, "side_effects": config.side_effects,
           "side_effects_disabled": config.side_effects == "disabled",
           "target": config.descriptor.redacted() if config.descriptor else None,
           "database": {"reachable": False, "identity_verified": False},
           "revision": None, "expected_revision": HEAD_REVISION, "schema_ready": False, "problems": []}
    d = config.descriptor
    if d is None:
        rep["problems"].append("no trusted target descriptor; database not contacted")
        return rep
    role = d.role_for("health")
    try:
        session = (connector or SqlAlchemyConnector(d)).open(role)
    except KernelError as exc:
        rep["problems"].append(exc.code)
        return rep
    rep["database"]["reachable"] = True
    try:
        session.rollback()
        session.execute("SET TRANSACTION READ ONLY")
        MutationGuard(session, d, "health").verify(current_user=role)
        rep["database"]["identity_verified"] = True
        rev, inv = _state(session)
        rep["revision"] = rev
        info = _json_row(session, INFO_SQL) if inv["schema"]["exists"] else []
        problems = inventory.diff(inv, inventory.expected_inventory())
        if rev != [HEAD_REVISION]:
            problems.append(f"revision {rev!r} is not [{HEAD_REVISION!r}]")
        if info != [{"singleton": 1, "contract": KERNEL_CONTRACT, "schema_revision": HEAD_REVISION}]:
            problems.append("kernel_info singleton row missing or different")
        rep["schema_ready"] = not problems
        rep["problems"].extend(problems)
        rep["status"] = "healthy" if not problems else "degraded"
    except IdentityMismatch as exc:
        rep["problems"].append(f"{exc.code}: {exc.message}")
    except KernelError as exc:
        rep["problems"].append(exc.code)
    except Exception as exc:  # noqa: BLE001 - degraded, never crash or leak driver text
        rep["problems"].append(f"health query failed ({type(exc).__name__})")
    finally:
        try:
            session.rollback()
        finally:
            session.close()
    return rep


def _run_alembic(session, guard: MutationGuard, operation: str) -> None:
    try:
        from alembic import command
        from alembic.config import Config
    except ImportError as exc:
        raise DependencyUnavailable(f"migration dependency unavailable: {exc.name}") from None
    cfg = Config()  # no ini file: nothing is discovered from disk or the environment
    cfg.set_main_option("script_location", migrations_dir())
    cfg.attributes["connection"] = session.connection
    cfg.attributes["kernel_guard"] = guard
    if operation == "upgrade":
        command.upgrade(cfg, HEAD_REVISION)
    else:
        command.downgrade(cfg, "base")


def migrate(config: KernelConfig, operation: str, *, connector=None, run_alembic=_run_alembic) -> dict:
    if operation not in ("upgrade", "downgrade"):
        raise KernelError("unknown migration operation")
    d = config.require_descriptor()
    role, owner = d.role_for(operation), ROLES["owner"]
    session = (connector or SqlAlchemyConnector(d)).open(role)
    guard = MutationGuard(session, d, operation)
    rep: dict = {"operation": operation, "target": d.redacted()}
    try:
        session.rollback()
        guard.verify(current_user=role)                       # group 0: the session role itself
        guard.mutate(f"SET LOCAL ROLE {owner}")
        guard.verify(current_user=owner)                      # group 1: as the schema owner
        rev, inv = _state(session)
        rep["before_revision"] = rev
        expected = inventory.expected_inventory()
        at_head = rev == [HEAD_REVISION] and not inventory.diff(inv, expected)
        at_base = rev in (None, []) and not inventory.diff(inv, inventory.ABSENT)
        if not (at_head or at_base):
            raise InventoryUnexpected("pre-state is neither the exact base nor the exact head inventory: "
                                      + "; ".join(inventory.diff(inv, expected if rev else inventory.ABSENT))[:2000])
        noop = (operation == "upgrade" and at_head) or (operation == "downgrade" and at_base)
        if not noop:
            run_alembic(session, guard, operation)
        guard.verify(current_user=owner)                      # same backend, same identity after DDL
        rev2, inv2 = _state(session)
        rep["after_revision"] = rev2
        want = (expected, [HEAD_REVISION]) if operation == "upgrade" else (inventory.ABSENT, [])
        problems = inventory.diff(inv2, want[0])
        if rev2 != want[1] and not (operation == "downgrade" and noop and rev2 is None):
            problems.append(f"revision after {operation} is {rev2!r}")
        if problems:
            raise InventoryUnexpected("post-state differs from the contract: " + "; ".join(problems)[:2000])
        session.commit()
        rep.update(ok=True, noop=noop, mutation_calls=guard.mutations, verifications=guard.verifications)
        return rep
    except KernelError:
        session.rollback()
        raise
    except Exception as exc:  # noqa: BLE001 - roll back, report a typed failure without driver text
        session.rollback()
        raise MigrationFailed(f"{operation} failed ({type(exc).__name__}); transaction rolled back") from None
    finally:
        session.close()
