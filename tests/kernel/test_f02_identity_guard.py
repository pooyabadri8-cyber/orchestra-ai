"""F02: a wrong or unknown identity results in ZERO mutation calls (synthetic + live controls)."""
from __future__ import annotations

import dataclasses

import pytest
from kernel_testlib import FakeConnector, FakeSession, head_state, live_session, synthetic_config

from orchestra.kernel import errors
from orchestra.kernel.bootstrap.config import KernelConfig
from orchestra.kernel.infrastructure import db, guards

WRONG = {
    "system_identifier": "7400000000000000002", "nonce": "f" * 32, "database": "kernel_ffffffffffff",
    "data_directory": "/harness/pg/other", "socket_directory": "/tmp", "port": 5432, "postmaster_start_epoch": 1,
    "server_addr": "127.0.0.1", "in_recovery": True, "session_user_name": "postgres", "port_as_bool": None,
}


def run_migrate(cfg, session, alembic_calls):
    return db.migrate(cfg, "upgrade", connector=FakeConnector(lambda role: session),
                      run_alembic=lambda s, g, op: alembic_calls.append(op))


@pytest.mark.usefixtures("parent_of_postmaster")
def test_each_wrong_identity_field_means_zero_mutations():
    cfg = synthetic_config()
    for field, value in WRONG.items():
        over = {"port": True} if field == "port_as_bool" else {field: value}
        s = FakeSession(cfg.descriptor, role="kernel_migrator", identity_over=over)
        calls = []
        with pytest.raises(errors.IdentityMismatch):
            run_migrate(cfg, s, calls)
        assert s.mutations == 0 and calls == [], field
        assert s.commits == 0 and s.rollbacks >= 1 and s.closed


@pytest.mark.usefixtures("parent_of_postmaster")
def test_wrong_current_user_and_backend_mismatch_mean_zero_mutations():
    cfg = synthetic_config()
    for kw in ({"current_user": "postgres"}, {"identity_over": {"backend_pid": 1}}):
        s = FakeSession(cfg.descriptor, role="kernel_migrator", **kw)
        with pytest.raises(errors.IdentityMismatch):
            run_migrate(cfg, s, [])
        assert s.mutations == 0


def test_backend_not_child_of_expected_postmaster(monkeypatch):
    cfg = synthetic_config()
    for parent in (1, None):
        monkeypatch.setattr(guards, "proc_ppid", lambda pid, p=parent: p)
        s = FakeSession(cfg.descriptor, role="kernel_migrator")
        with pytest.raises(errors.IdentityMismatch):
            run_migrate(cfg, s, [])
        assert s.mutations == 0


@pytest.mark.usefixtures("parent_of_postmaster")
def test_unknown_or_malformed_identity_means_zero_mutations():
    cfg = synthetic_config()

    class Malformed(FakeSession):
        def __init__(self, *a, shape, **k):
            super().__init__(*a, **k)
            self.shape = shape

        def fetch_row(self, sql):
            if sql == guards.IDENTITY_SQL:
                return self.shape
            return super().fetch_row(sql)
    for shape in ((None, "kernel_migrator"), ("not json", "kernel_migrator"), ('{"nonce": "x"}', "kernel_migrator"), ("{}",)):
        s = Malformed(cfg.descriptor, role="kernel_migrator", shape=shape)
        with pytest.raises(errors.IdentityUnknown):
            run_migrate(cfg, s, [])
        assert s.mutations == 0


@pytest.mark.usefixtures("parent_of_postmaster")
def test_same_connection_swap_between_verify_and_mutate_is_denied():
    """Negative control: the backend PID changes after verification (reconnect/swap)."""
    cfg = synthetic_config()
    s = FakeSession(cfg.descriptor, role="kernel_migrator", backend_pids=(4242, 9999))
    g = guards.MutationGuard(s, cfg.descriptor, "upgrade")
    g.verify(current_user="kernel_migrator")
    with pytest.raises(errors.MutationDenied):
        g.mutate("SET LOCAL ROLE kernel_owner")
    assert s.executed == [] and g.mutations == 0


@pytest.mark.usefixtures("parent_of_postmaster")
def test_mutation_without_verification_or_in_autocommit_is_denied():
    cfg = synthetic_config()
    s = FakeSession(cfg.descriptor, role="kernel_migrator")
    with pytest.raises(errors.MutationDenied):
        guards.MutationGuard(s, cfg.descriptor, "upgrade").mutate("SELECT 1")
    s2 = FakeSession(cfg.descriptor, role="kernel_migrator", autocommit=True)
    with pytest.raises(errors.MutationDenied):
        guards.MutationGuard(s2, cfg.descriptor, "upgrade").verify(current_user="kernel_migrator")
    assert s.executed == [] and s2.executed == []


@pytest.mark.usefixtures("parent_of_postmaster")
def test_alembic_receives_only_the_verified_connection():
    cfg = synthetic_config()
    s = FakeSession(cfg.descriptor, role="kernel_migrator")
    g = guards.MutationGuard(s, cfg.descriptor, "upgrade")
    g.verify(current_user="kernel_migrator")
    g.assert_bound(s.connection)
    with pytest.raises(errors.MutationDenied):
        g.assert_bound(object())


@pytest.mark.usefixtures("parent_of_postmaster")
def test_identity_rechecked_after_role_switch_and_after_ddl():
    cfg = synthetic_config()
    st = head_state()
    s = FakeSession(cfg.descriptor, role="kernel_migrator", revision=st["revision"], inv=st["inv"], info=st["info"])
    rep = db.migrate(cfg, "upgrade", connector=FakeConnector(lambda role: s), run_alembic=lambda *a: None)
    assert [v["current_user"] for v in rep["verifications"]] == ["kernel_migrator", "kernel_owner", "kernel_owner"]
    assert rep["noop"] is True and s.executed == ["SET LOCAL ROLE kernel_owner"] and s.commits == 1


def test_identity_sql_uses_sql_special_identity_expressions():
    """01B-2A-R3 F01: CURRENT_USER / SESSION_USER are special identity expressions, never schema-qualified
    and never called with parentheses (``pg_catalog.current_user`` parses as a column reference)."""
    sql = guards.IDENTITY_SQL
    assert "CURRENT_USER::text AS current_user_name" in sql
    assert "AS identity" in sql and "FROM kernel_identity.whoami() AS i" in sql
    low = sql.lower()
    assert "pg_catalog.current_user" not in low and "current_user()" not in low
    assert "pg_catalog.session_user" not in low and "session_user()" not in low


@pytest.mark.usefixtures("parent_of_postmaster")
def test_session_identity_and_effective_role_stay_distinct_after_set_role():
    cfg = synthetic_config()
    s = FakeSession(cfg.descriptor, role="kernel_migrator")
    g = guards.MutationGuard(s, cfg.descriptor, "upgrade")
    first = g.verify(current_user="kernel_migrator")
    g.mutate("SET LOCAL ROLE kernel_owner")
    second = g.verify(current_user="kernel_owner")
    assert first["session_user_name"] == second["session_user_name"] == "kernel_migrator"
    assert (first["current_user_name"], second["current_user_name"]) == ("kernel_migrator", "kernel_owner")


@pytest.mark.usefixtures("parent_of_postmaster")
def test_wrong_effective_role_or_session_identity_is_rejected_without_mutation():
    cfg = synthetic_config()
    for kw, expect in (({"current_user": "kernel_owner"}, "kernel_migrator"),      # effective role wrong
                       ({"current_user": "kernel_migrator"}, "kernel_owner"),      # role switch did not happen
                       ({"identity_over": {"session_user_name": "kernel_owner"}}, "kernel_migrator")):  # session wrong
        s = FakeSession(cfg.descriptor, role="kernel_migrator", **kw)
        g = guards.MutationGuard(s, cfg.descriptor, "upgrade")
        with pytest.raises(errors.IdentityMismatch):
            g.verify(current_user=expect)
        with pytest.raises(errors.MutationDenied):
            g.mutate("CREATE SCHEMA must_not_happen")
        assert s.mutations == 0, kw


@pytest.mark.usefixtures("parent_of_postmaster")
def test_failed_identity_validation_prevents_mutation_on_the_same_connection():
    cfg = synthetic_config()
    s = FakeSession(cfg.descriptor, role="kernel_migrator")
    g = guards.MutationGuard(s, cfg.descriptor, "upgrade")
    g.verify(current_user="kernel_migrator")
    s.current_user = "postgres"                    # the effective role changes on the same connection
    with pytest.raises(errors.IdentityMismatch):
        g.verify(current_user="kernel_migrator")
    with pytest.raises(errors.MutationDenied):
        g.mutate("CREATE SCHEMA must_not_happen")
    assert s.mutations == 0


@pytest.mark.live
def test_live_identity_expressions_report_session_and_effective_role(live_config):
    """01B-2A-R3 F01 live control (deferred to Stage 01B-2B): the corrected SQL executes on PostgreSQL and
    reports the session user and the effective role separately, before and after SET LOCAL ROLE."""
    s = live_session(live_config, "upgrade")
    try:
        g = guards.MutationGuard(s, live_config.descriptor, "upgrade")
        s.rollback()
        first = g.verify(current_user="kernel_migrator")
        g.mutate("SET LOCAL ROLE kernel_owner")
        second = g.verify(current_user="kernel_owner")
        assert first["session_user_name"] == second["session_user_name"] == "kernel_migrator"
        assert (first["current_user_name"], second["current_user_name"]) == ("kernel_migrator", "kernel_owner")
    finally:
        s.rollback()
        s.close()


@pytest.mark.live
def test_live_wrong_nonce_or_system_identifier_mutates_nothing(live_config):
    before = db.health(live_config)
    for field, value in (("nonce", "0" * 32), ("system_identifier", "1"), ("postmaster_pid", 2)):
        bad = KernelConfig(env=live_config.env, side_effects=live_config.side_effects,
                           descriptor=dataclasses.replace(live_config.descriptor, **{field: value}))
        counted = []

        class Counting(db.SqlAlchemyConnector):
            def open(self, role):
                s = super().open(role)
                real = s.execute
                s.execute = lambda sql: (counted.append(sql), real(sql))[1]
                return s
        with pytest.raises(errors.IdentityMismatch):
            db.migrate(bad, "upgrade", connector=Counting(bad.descriptor))
        assert counted == [], field
    after = db.health(live_config)
    assert (before["revision"], before["schema_ready"]) == (after["revision"], after["schema_ready"])


@pytest.mark.live
def test_live_second_physical_connection_is_refused(live_config):
    s = live_session(live_config, "health")
    try:
        s.connection.invalidate()
        with pytest.raises(Exception) as info:
            s._engine.connect()
        chain, e = [], info.value
        while e is not None:
            chain.append(type(e).__name__)
            e = e.__cause__ or e.__context__
        assert "ReconnectDenied" in chain
    finally:
        s._engine.dispose()
