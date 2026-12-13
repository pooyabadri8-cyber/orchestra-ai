"""Empire Kernel foundation (Stage 01B-2A).

Isolated from the legacy application: nothing in ``orchestra.kernel`` imports legacy modules, and
this package performs no work at import time (no environment discovery, no client construction, no
filesystem access, no network). Third-party libraries (SQLAlchemy, psycopg, Alembic) are imported
only inside the functions that need them.

Layout:
  errors.py                  stable typed errors and CLI exit codes
  domain/ids.py              UUID, aware-UTC and integer cost-unit value types (no SQL/SDK/transport)
  runtime/fakes.py           deterministic fake model/tool ports (no LLM, HTTP, subprocess, live tool)
  bootstrap/config.py        explicit configuration and the trusted per-run target descriptor
  bootstrap/container.py     composition of fakes and the (lazy) database connector
  infrastructure/guards.py   same-connection identity verification before every mutation group
  infrastructure/db.py       single verified connection, read-only health, guarded migrations
  infrastructure/inventory.py exact object inventory of the kernel schema (read-only catalog queries)
  __main__.py                fixed CLI: health | upgrade | downgrade
"""

KERNEL_CONTRACT = "kernel-foundation/1"
HEAD_REVISION = "0001_kernel_baseline"
