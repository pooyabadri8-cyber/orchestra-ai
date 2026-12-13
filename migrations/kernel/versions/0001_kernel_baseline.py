"""0001_kernel_baseline: the Kernel foundation schema and its singleton metadata row.

Creates exactly (all owned by ``kernel_owner``; executed as ``kernel_owner`` via the migrator's
``SET LOCAL ROLE`` on the verified connection):
  schema  kernel                       ACL: kernel_owner=UC, kernel_runtime=U (PUBLIC revoked)
  table   kernel.kernel_info           ACL: kernel_owner=arwdDxt, kernel_runtime=r (PUBLIC revoked)
          columns singleton smallint NOT NULL DEFAULT 1, contract text NOT NULL,
                  schema_revision text NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
          constraints kernel_info_pkey (PRIMARY KEY singleton), kernel_info_singleton_check,
                      kernel_info_contract_check, kernel_info_revision_check
  index   kernel.kernel_info_pkey
  row     (1, 'kernel-foundation/1', '0001_kernel_baseline')
  grant   SELECT on kernel_migrations.alembic_version to kernel_runtime (health reads the revision).
          The version table belongs to the migration metadata (Alembic creates it and never drops it);
          this grant is idempotent and is intentionally kept on downgrade, so that health can report
          the base revision ([]) after a downgrade instead of failing on a permission error.
No sequences, functions, types, views or triggers. No organization/agent/policy/workflow tables.

Downgrade drops ONLY these objects, in dependency order, each fully qualified, with RESTRICT (never
CASCADE), after an exact inventory check: any unexpected object, ACL or dependency aborts before the
first DROP and the transaction is rolled back (the objects are preserved for operator review).
"""
from __future__ import annotations

from alembic import op

from orchestra.kernel.errors import InventoryUnexpected
from orchestra.kernel.infrastructure import inventory

revision = "0001_kernel_baseline"
down_revision = None
branch_labels = None
depends_on = None

UPGRADE = (
    "CREATE SCHEMA kernel AUTHORIZATION kernel_owner",
    "REVOKE ALL ON SCHEMA kernel FROM PUBLIC",
    "GRANT USAGE ON SCHEMA kernel TO kernel_runtime",
    """CREATE TABLE kernel.kernel_info (
        singleton smallint NOT NULL DEFAULT 1,
        contract text NOT NULL,
        schema_revision text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT pg_catalog.now(),
        CONSTRAINT kernel_info_pkey PRIMARY KEY (singleton),
        CONSTRAINT kernel_info_singleton_check CHECK (singleton = 1),
        CONSTRAINT kernel_info_contract_check CHECK (contract = 'kernel-foundation/1'),
        CONSTRAINT kernel_info_revision_check CHECK (schema_revision = '0001_kernel_baseline'))""",
    "REVOKE ALL ON TABLE kernel.kernel_info FROM PUBLIC",
    "GRANT SELECT ON TABLE kernel.kernel_info TO kernel_runtime",
    "INSERT INTO kernel.kernel_info (singleton, contract, schema_revision) VALUES (1, 'kernel-foundation/1', '0001_kernel_baseline')",
    "GRANT SELECT ON TABLE kernel_migrations.alembic_version TO kernel_runtime",
)
DOWNGRADE = (
    "DROP TABLE kernel.kernel_info RESTRICT",
    "DROP SCHEMA kernel RESTRICT",
)


class _BindSession:
    def __init__(self, bind):
        self.connection = bind

    def fetch_row(self, sql):
        return tuple(self.connection.exec_driver_sql(sql).one())


def _guarded_bind():
    guard = op.get_context().config.attributes["kernel_guard"]
    bind = op.get_bind()
    guard.assert_bound(bind)
    return guard, bind


def upgrade() -> None:
    guard, bind = _guarded_bind()
    for sql in UPGRADE:
        guard.assert_bound(bind)
        op.execute(sql)


def downgrade() -> None:
    guard, bind = _guarded_bind()
    found = inventory.read_inventory(_BindSession(bind))
    problems = inventory.diff(found, inventory.expected_inventory())
    if problems:
        raise InventoryUnexpected("refusing to drop: kernel schema differs from revision 0001: " + "; ".join(problems)[:2000])
    for sql in DOWNGRADE:
        guard.assert_bound(bind)
        op.execute(sql)
