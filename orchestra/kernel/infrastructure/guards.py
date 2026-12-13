"""Same-connection identity verification before every mutation group.

A ``MutationGuard`` is bound to ONE session (one physical database connection). ``verify`` reads the
live identity through the harness-owned ``kernel_identity.whoami()`` function and the SQL special
identity expression ``CURRENT_USER`` (the effective role, evaluated in the caller's query, outside the
SECURITY DEFINER function) on that same connection, inside the same transaction that will carry the
mutations, and compares it field by field (type-exact) with the trusted descriptor. The session user comes
from ``SESSION_USER`` inside ``whoami()`` (unaffected by SECURITY DEFINER and by ``SET ROLE``); the two are
kept distinct:

  system_identifier, nonce (server-side, stored by the harness), database, data_directory,
  socket_directory, port, postmaster start time, session user (= the role bound to the operation),
  current user (the role expected at that point: the session role, or ``kernel_owner`` after the
  migrator's ``SET LOCAL ROLE``), Unix-socket transport (server address NULL), not in recovery,
  backend PID equal to the driver's PID for this connection, and that backend's parent process equal
  to the descriptor's postmaster PID.

``mutate`` refuses unless a verification succeeded on this connection and the backend PID is still
the verified one; there is no reconnect, no pooled second connection and no autocommit. Any mismatch,
unreadable or malformed identity yields ZERO mutation calls.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable, Protocol

from orchestra.kernel.bootstrap.config import TargetDescriptor
from orchestra.kernel.errors import IdentityMismatch, IdentityUnknown, MutationDenied

# Stage 01B-2A-R3 (F01): CURRENT_USER is an SQL special identity expression (no schema qualification, no
# parentheses); the former ``pg_catalog.current_user`` was parsed as a column reference and failed.
IDENTITY_SQL = ("SELECT pg_catalog.row_to_json(i)::text AS identity, CURRENT_USER::text AS current_user_name "
                "FROM kernel_identity.whoami() AS i")
IDENTITY_KEYS = frozenset({"system_identifier", "nonce", "database", "data_directory", "socket_directory", "port",
                           "server_version", "session_user_name", "backend_pid", "postmaster_start_epoch",
                           "server_addr", "in_recovery"})


class Session(Protocol):
    """One physical connection inside one explicit transaction."""
    connection: object

    def fetch_row(self, sql: str) -> tuple: ...
    def execute(self, sql: str) -> None: ...
    def backend_pid(self) -> int: ...
    def autocommit(self) -> bool: ...


def proc_ppid(pid: int) -> int | None:
    try:
        with open(f"/proc/{int(pid)}/stat") as fh:
            text = fh.read()
    except OSError:
        return None
    try:
        return int(text[text.rindex(")") + 2:].split()[1])
    except (ValueError, IndexError):
        return None


def observe_identity(session: Session) -> dict:
    row = session.fetch_row(IDENTITY_SQL)
    if not (isinstance(row, tuple) and len(row) == 2 and type(row[0]) is str and type(row[1]) is str):
        raise IdentityUnknown("identity query returned an unexpected shape")
    try:
        ident = json.loads(row[0])
    except ValueError:
        raise IdentityUnknown("identity is not JSON") from None
    if type(ident) is not dict or set(ident) != IDENTITY_KEYS:
        raise IdentityUnknown("identity fields differ from the contract")
    return {**ident, "current_user_name": row[1]}


def compare_identity(expected: TargetDescriptor, observed: dict, *, session_user: str, current_user: str,
                     driver_backend_pid: int, backend_parent: int | None) -> list[str]:
    checks = (
        ("system_identifier", expected.system_identifier),
        ("nonce", expected.nonce),
        ("database", expected.database),
        ("data_directory", expected.data_directory),
        ("socket_directory", expected.socket_dir),
        ("port", expected.port),
        ("postmaster_start_epoch", expected.postmaster_start_epoch),
        ("session_user_name", session_user),
        ("current_user_name", current_user),
        ("server_addr", None),
        ("in_recovery", False),
        ("backend_pid", driver_backend_pid),
    )
    out = []
    for key, want in checks:
        got = observed.get(key)
        if type(got) is not type(want) or got != want:
            out.append(f"{key} differs from the trusted target")
    if backend_parent is None:
        out.append("backend parent process unknown")
    elif backend_parent != expected.postmaster_pid:
        out.append("backend is not a child of the expected postmaster")
    return out


@dataclass
class MutationGuard:
    session: Session
    descriptor: TargetDescriptor
    operation: str
    ppid_fn: Callable[[int], int | None] | None = None  # None: guards.proc_ppid, looked up at call time
    mutations: int = 0
    verifications: list = field(default_factory=list)
    _verified_backend: int | None = None

    def verify(self, *, current_user: str) -> dict:
        self._verified_backend = None
        if self.session.autocommit():
            raise MutationDenied("connection is in autocommit mode; mutations must share the verified transaction")
        session_user = self.descriptor.role_for(self.operation)
        driver_pid = self.session.backend_pid()
        if type(driver_pid) is not int:
            raise IdentityUnknown("driver backend PID unavailable")
        observed = observe_identity(self.session)
        mism = compare_identity(self.descriptor, observed, session_user=session_user, current_user=current_user,
                                driver_backend_pid=driver_pid, backend_parent=(self.ppid_fn or proc_ppid)(driver_pid))
        self.verifications.append({"current_user": current_user, "ok": not mism, "mismatches": mism})
        if mism:
            raise IdentityMismatch("; ".join(mism))
        self._verified_backend = driver_pid
        return observed

    def _require_bound(self) -> None:
        if self._verified_backend is None:
            raise MutationDenied("no verified identity on this connection")
        if self.session.autocommit():
            self._verified_backend = None
            raise MutationDenied("connection switched to autocommit after verification")
        if self.session.backend_pid() != self._verified_backend:
            self._verified_backend = None
            raise MutationDenied("connection changed since verification (swap or reconnect)")

    def mutate(self, sql: str) -> None:
        self._require_bound()
        self.mutations += 1
        self.session.execute(sql)

    def assert_bound(self, connection) -> None:
        """For Alembic env.py: the connection it received must be this guard's verified connection."""
        self._require_bound()
        if connection is not self.session.connection:
            raise MutationDenied("migration received a connection other than the verified one")
