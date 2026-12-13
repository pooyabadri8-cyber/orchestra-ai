"""Alembic environment for the Kernel foundation ONLY (independent of any legacy migration).

Online mode only, and only with the connection handed over by ``orchestra.kernel.infrastructure.db``
through ``Config.attributes``: there is no URL, no engine construction, no ini/logging file, no
environment lookup and no offline (SQL-script) mode. The connection must be the one the
``MutationGuard`` verified (same object, same backend PID, not autocommit) or nothing runs.
The version table lives OUTSIDE the migrated schema, in ``kernel_migrations`` (created and owned by
the harness provisioning step, owner ``kernel_owner``).
"""
from __future__ import annotations

from alembic import context

VERSION_TABLE = "alembic_version"
VERSION_SCHEMA = "kernel_migrations"


def run_migrations_online() -> None:
    attrs = context.config.attributes
    connection = attrs.get("connection")
    guard = attrs.get("kernel_guard")
    if connection is None or guard is None:
        raise RuntimeError("kernel migrations run only on the verified connection supplied by orchestra.kernel")
    guard.assert_bound(connection)
    context.configure(connection=connection, target_metadata=None, version_table=VERSION_TABLE,
                      version_table_schema=VERSION_SCHEMA, transactional_ddl=True, transaction_per_migration=False,
                      include_schemas=False)
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("offline (SQL script) mode is not supported for kernel migrations")
run_migrations_online()
