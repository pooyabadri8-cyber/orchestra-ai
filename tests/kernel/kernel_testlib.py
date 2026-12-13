"""Shared helpers for the Kernel foundation tests (imported by test modules and conftest)."""
from __future__ import annotations

import json

from orchestra.kernel import HEAD_REVISION, KERNEL_CONTRACT
from orchestra.kernel.bootstrap.config import (DESCRIPTOR_KIND, IDENTITY_FUNCTION, METADATA_SCHEMA, OPERATIONS, ROLES,
                                               TRUSTED_DESCRIPTOR_PATH, KernelConfig, load_config)
from orchestra.kernel.infrastructure import db, guards, inventory

def descriptor_dict(**over) -> dict:
    d = {"kind": DESCRIPTOR_KIND, "env": "test", "run_id": "20261207T000000Z-kernel-foundation-main-0123abcd",
         "socket_dir": "/harness/pg/sock", "port": 54321, "database": "kernel_0123456789ab",
         "system_identifier": "7400000000000000001", "data_directory": "/harness/pg/data", "postmaster_pid": 41,
         "postmaster_start_epoch": 1765000000, "nonce": "0123456789abcdef0123456789abcdef", "roles": dict(ROLES),
         "operations": dict(OPERATIONS), "metadata_schema": METADATA_SCHEMA, "identity_function": IDENTITY_FUNCTION}
    d.update(over)
    return d


def synthetic_env(**over) -> dict:
    env = {"ORCHESTRA_KERNEL_ENV": "test", "ORCHESTRA_KERNEL_SIDE_EFFECTS": "disabled",
           "ORCHESTRA_KERNEL_TARGET_DESCRIPTOR": TRUSTED_DESCRIPTOR_PATH}
    env.update(over)
    return {k: v for k, v in env.items() if v is not None}


def synthetic_config(**over) -> KernelConfig:
    text = json.dumps(descriptor_dict(**over))
    return load_config(synthetic_env(), read_descriptor=lambda _p: text)


class FakeSession:
    """Scriptable guards.Session. Records every executed statement; ``mutations`` counts them."""

    def __init__(self, descriptor, *, role, identity_over=None, current_user=None, backend_pids=(4242,),
                 revision=None, inv=None, info=None, autocommit=False):
        self.connection = object()
        self.d = descriptor
        self.role = role
        self.identity_over = dict(identity_over or {})
        self.current_user = current_user
        self.backend_pids = list(backend_pids)
        self._server_pid = self.backend_pids[0]  # what the server reports for this backend
        self.revision = revision
        self.inv = inv if inv is not None else dict(inventory.ABSENT)
        self.info = info if info is not None else []
        self._autocommit = autocommit
        self.executed: list[str] = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = False
        self.reads: list[str] = []

    # identity seen by the server
    def _identity(self) -> dict:
        i = {"system_identifier": self.d.system_identifier, "nonce": self.d.nonce, "database": self.d.database,
             "data_directory": self.d.data_directory, "socket_directory": self.d.socket_dir, "port": self.d.port,
             "server_version": "16.15", "session_user_name": self.role, "backend_pid": self._server_pid,
             "postmaster_start_epoch": self.d.postmaster_start_epoch, "server_addr": None, "in_recovery": False}
        i.update(self.identity_over)
        return i

    def fetch_row(self, sql: str) -> tuple:
        self.reads.append(sql)
        if sql == guards.IDENTITY_SQL:
            cu = self.current_user or ("kernel_owner" if "SET LOCAL ROLE kernel_owner" in self.executed else self.role)
            return (json.dumps(self._identity()), cu)
        if sql == db.VERSION_TABLE_SQL:
            return (json.dumps({"present": self.revision is not None}),)
        if sql == db.REVISION_SQL:
            return (json.dumps(self.revision),)
        if sql == db.INFO_SQL:
            return (json.dumps(self.info),)
        for key, q in inventory._Q.items():
            if sql == q:
                return (json.dumps(self.inv[key]),)
        raise AssertionError(f"unexpected query: {sql[:60]}")

    def execute(self, sql: str) -> None:
        self.executed.append(sql)

    @property
    def mutations(self) -> int:
        return len([s for s in self.executed if s != "SET TRANSACTION READ ONLY"])

    def backend_pid(self) -> int:
        """Driver-side PID: successive values model a swap/reconnect after verification."""
        return self.backend_pids[0] if len(self.backend_pids) == 1 else self.backend_pids.pop(0)

    def autocommit(self) -> bool:
        return self._autocommit

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closed = True


class FakeConnector:
    def __init__(self, session_factory):
        self.factory = session_factory
        self.opened: list = []

    def open(self, role):
        s = self.factory(role)
        self.opened.append(s)
        return s


def head_state() -> dict:
    return {"revision": [HEAD_REVISION], "inv": inventory.expected_inventory(),
            "info": [{"singleton": 1, "contract": KERNEL_CONTRACT, "schema_revision": HEAD_REVISION}]}


def live_session(cfg: KernelConfig, operation: str):
    return db.SqlAlchemyConnector(cfg.descriptor).open(cfg.descriptor.role_for(operation))


def ensure_revision(cfg: KernelConfig, want_head: bool) -> None:
    if want_head:
        db.migrate(cfg, "upgrade")
    else:
        db.migrate(cfg, "downgrade")


def owner_session(cfg: KernelConfig):
    """A verified migrator session switched to kernel_owner (test-only object setup/cleanup)."""
    s = live_session(cfg, "upgrade")
    g = guards.MutationGuard(s, cfg.descriptor, "upgrade")
    s.rollback()
    g.verify(current_user=ROLES["migrator"])
    g.mutate("SET LOCAL ROLE kernel_owner")
    g.verify(current_user=ROLES["owner"])
    return s, g
