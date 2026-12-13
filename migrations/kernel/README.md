# Kernel migrations (Stage 01B-2A)

Dedicated Alembic environment for the Empire Kernel foundation. The legacy application has no
Alembic environment, and this one is independent of every legacy migration.

- **Configuration is explicit in code.** `orchestra.kernel.infrastructure.db._run_alembic` builds `alembic.config.Config()` with only `script_location` set to this directory, and passes the verified connection and its `MutationGuard` through `Config.attributes`. There is no `alembic.ini`, no URL and no logging file. Running the Alembic CLI against this directory is unsupported (`env.py` refuses without the verified connection).
- **Version table:** `kernel_migrations.alembic_version`, outside the migrated `kernel` schema.
  - `kernel_migrations` is created by the harness provisioning step, owned by `kernel_owner`, with `USAGE` for `kernel_runtime` and nothing for `PUBLIC`.
  - Its lifecycle is that of the disposable per-run database, which is destroyed with the cluster at teardown.
  - Revision 0001 grants (and its downgrade revokes) `SELECT` on the version table to `kernel_runtime`, so health can read the revision.
- **Revisions:** `0001_kernel_baseline` only. The exact object inventory is in the revision docstring and in `orchestra/kernel/infrastructure/inventory.py`.
- **Downgrade:** exact objects only, `RESTRICT`, after an inventory check. No `CASCADE`, no `drop_all`, no unqualified DDL.
- **Transactions:** one transaction per operation (transactional DDL). Nothing here claims durability.
- **Status: NOT EXECUTED in 01B-2A.** Alembic, SQLAlchemy and psycopg are not installed on the runner. See `docs/specs/kernel-foundation-dependencies.md`.
