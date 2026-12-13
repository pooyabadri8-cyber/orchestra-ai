"""F04: actual revision, upgrade/downgrade twice, idempotent upgrade, exact inventory, fail-closed
downgrade on unexpected objects or dependencies (never CASCADE). Public/legacy sentinel data and ACLs
before/after are compared by the harness as superuser (check kf_public_sentinel_unchanged)."""
from __future__ import annotations

import pytest
from kernel_testlib import ensure_revision, live_session, owner_session

from orchestra.kernel import HEAD_REVISION, errors
from orchestra.kernel.infrastructure import db, inventory

pytestmark = pytest.mark.live


def state(cfg):
    s = live_session(cfg, "health")
    try:
        s.rollback()
        return db.read_revision(s), inventory.read_inventory(s)
    finally:
        s.rollback()
        s.close()


def test_upgrade_downgrade_twice_and_idempotent_upgrade(live_config):
    ensure_revision(live_config, want_head=False)
    rev, inv = state(live_config)
    assert rev in (None, []) and inventory.diff(inv, inventory.ABSENT) == []
    for cycle in (1, 2):
        up = db.migrate(live_config, "upgrade")
        assert up["after_revision"] == [HEAD_REVISION] and up["noop"] is False, cycle
        rev, inv = state(live_config)
        assert rev == [HEAD_REVISION] and inventory.diff(inv, inventory.expected_inventory()) == [], cycle
        again = db.migrate(live_config, "upgrade")
        assert again["noop"] is True and again["after_revision"] == [HEAD_REVISION]
        down = db.migrate(live_config, "downgrade")
        assert down["after_revision"] == [] and down["noop"] is False, cycle
        rev, inv = state(live_config)
        assert rev == [] and inventory.diff(inv, inventory.ABSENT) == [], cycle
    db.migrate(live_config, "upgrade")
    assert state(live_config)[0] == [HEAD_REVISION]


def _with_owner(cfg, statements):
    s, g = owner_session(cfg)
    try:
        for sql in statements:
            g.mutate(sql)
        s.commit()
    finally:
        s.close()


def test_unexpected_extra_object_blocks_downgrade_without_cascade(live_config):
    ensure_revision(live_config, want_head=True)
    _with_owner(live_config, ["CREATE TABLE kernel.kernel_probe_intruder (x integer)"])
    try:
        with pytest.raises(errors.InventoryUnexpected):
            db.migrate(live_config, "downgrade")
        rev, inv = state(live_config)
        assert rev == [HEAD_REVISION]
        assert [r["name"] for r in inv["relations"]] == ["kernel_info", "kernel_info_pkey", "kernel_probe_intruder"]
        health = db.health(live_config)
        assert health["status"] == "degraded"
    finally:
        _with_owner(live_config, ["DROP TABLE kernel.kernel_probe_intruder RESTRICT"])
    db.migrate(live_config, "downgrade")
    assert state(live_config)[0] == []


def test_external_dependency_blocks_downgrade_without_cascade(live_config):
    ensure_revision(live_config, want_head=True)
    _with_owner(live_config, ["CREATE SCHEMA kernel_probe_dep AUTHORIZATION kernel_owner",
                              "CREATE VIEW kernel_probe_dep.v AS SELECT singleton FROM kernel.kernel_info"])
    try:
        with pytest.raises(errors.InventoryUnexpected):
            db.migrate(live_config, "downgrade")
        rev, inv = state(live_config)
        assert rev == [HEAD_REVISION] and inv["external_dependents"][0] >= 1
    finally:
        _with_owner(live_config, ["DROP VIEW kernel_probe_dep.v RESTRICT", "DROP SCHEMA kernel_probe_dep RESTRICT"])
    db.migrate(live_config, "downgrade")
    assert state(live_config)[0] == []


def test_unexpected_acl_blocks_downgrade(live_config):
    ensure_revision(live_config, want_head=True)
    _with_owner(live_config, ["GRANT INSERT ON TABLE kernel.kernel_info TO kernel_runtime"])
    try:
        with pytest.raises(errors.InventoryUnexpected):
            db.migrate(live_config, "downgrade")
        assert state(live_config)[0] == [HEAD_REVISION]
    finally:
        _with_owner(live_config, ["REVOKE INSERT ON TABLE kernel.kernel_info FROM kernel_runtime"])
    db.migrate(live_config, "downgrade")
    db.migrate(live_config, "upgrade")
