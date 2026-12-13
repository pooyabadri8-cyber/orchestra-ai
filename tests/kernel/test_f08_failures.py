"""F08: failures during migration roll back the single transaction, never commit, never "clean up"
unknown state, and report typed errors. Provisioning/teardown failures of the disposable cluster are
covered by the harness tests (tools/empire_harness/tests/test_kernel_foundation_contract.py)."""
from __future__ import annotations

import pytest
from kernel_testlib import FakeConnector, FakeSession, head_state, synthetic_config

from orchestra.kernel import HEAD_REVISION, errors
from orchestra.kernel.infrastructure import db, inventory


def _migrate(cfg, op, session, alembic):
    return db.migrate(cfg, op, connector=FakeConnector(lambda role: session), run_alembic=alembic)


@pytest.mark.usefixtures("parent_of_postmaster")
def test_alembic_failure_rolls_back_and_reports_typed_error():
    cfg = synthetic_config()
    s = FakeSession(cfg.descriptor, role="kernel_migrator")

    def boom(*_a):
        raise RuntimeError("ddl failed: /secret/path password=x")
    with pytest.raises(errors.MigrationFailed) as info:
        _migrate(cfg, "upgrade", s, boom)
    assert "password" not in info.value.message and "/secret" not in info.value.message
    assert s.commits == 0 and s.rollbacks >= 2 and s.closed


@pytest.mark.usefixtures("parent_of_postmaster")
def test_post_state_mismatch_rolls_back():
    cfg = synthetic_config()
    s = FakeSession(cfg.descriptor, role="kernel_migrator")

    def half(*_a):
        s.revision = [HEAD_REVISION]  # revision recorded but objects missing
    with pytest.raises(errors.InventoryUnexpected):
        _migrate(cfg, "upgrade", s, half)
    assert s.commits == 0


@pytest.mark.usefixtures("parent_of_postmaster")
def test_unknown_pre_state_is_preserved_not_cleaned():
    cfg = synthetic_config()
    weird = dict(inventory.ABSENT, schema={"exists": True, "owner": "someone_else", "acl": None})
    for op in ("upgrade", "downgrade"):
        s = FakeSession(cfg.descriptor, role="kernel_migrator", revision=None, inv=weird)
        called = []
        with pytest.raises(errors.InventoryUnexpected):
            _migrate(cfg, op, s, lambda *a: called.append(1))
        assert called == [] and s.executed == ["SET LOCAL ROLE kernel_owner"] and s.commits == 0


@pytest.mark.usefixtures("parent_of_postmaster")
def test_identity_change_during_migration_rolls_back():
    cfg = synthetic_config()
    s = FakeSession(cfg.descriptor, role="kernel_migrator")

    def swap(*_a):
        s.identity_over["nonce"] = "d" * 32
    with pytest.raises(errors.IdentityMismatch):
        _migrate(cfg, "upgrade", s, swap)
    assert s.commits == 0


@pytest.mark.usefixtures("parent_of_postmaster")
def test_downgrade_at_head_runs_alembic_and_commits_only_after_post_check():
    cfg = synthetic_config()
    st = head_state()
    s = FakeSession(cfg.descriptor, role="kernel_migrator", **st)

    def down(*_a):
        s.revision, s.inv, s.info = [], dict(inventory.ABSENT), []
    rep = _migrate(cfg, "downgrade", s, down)
    assert rep["after_revision"] == [] and s.commits == 1


def test_health_internal_errors_degrade_without_crashing(parent_of_postmaster):
    cfg = synthetic_config()

    class Broken(FakeSession):
        def fetch_row(self, sql):
            raise RuntimeError("connection reset")
    rep = db.health(cfg, connector=FakeConnector(lambda role: Broken(cfg.descriptor, role=role)))
    assert rep["status"] == "degraded" and rep["problems"]
