"""F05: health is healthy only with a verified target, head revision and exact objects; it never
mutates (only ``SET TRANSACTION READ ONLY`` is sent, and the transaction is always rolled back)."""
from __future__ import annotations

import dataclasses

import pytest
from kernel_testlib import FakeConnector, FakeSession, head_state, synthetic_config

from orchestra.kernel import __main__ as cli
from orchestra.kernel import errors
from orchestra.kernel.bootstrap.config import KernelConfig
from orchestra.kernel.infrastructure import db, inventory


def _health(cfg, session):
    return db.health(cfg, connector=FakeConnector(lambda role: session))


@pytest.mark.usefixtures("parent_of_postmaster")
def test_healthy_only_with_verified_head_and_exact_inventory():
    cfg = synthetic_config()
    st = head_state()
    s = FakeSession(cfg.descriptor, role="kernel_runtime", revision=st["revision"], inv=st["inv"], info=st["info"])
    rep = _health(cfg, s)
    assert rep["status"] == "healthy" and rep["schema_ready"] and rep["database"]["identity_verified"]
    assert rep["side_effects_disabled"] is True
    assert s.executed == ["SET TRANSACTION READ ONLY"] and s.commits == 0 and s.rollbacks >= 1 and s.closed


@pytest.mark.usefixtures("parent_of_postmaster")
def test_degraded_on_wrong_revision_missing_objects_or_row():
    cfg = synthetic_config()
    st = head_state()
    bad_inv = dict(st["inv"], relations=st["inv"]["relations"] + [{"name": "x", "kind": "r", "owner": "kernel_owner", "acl": None}])
    for kw in ({"revision": None, "inv": dict(inventory.ABSENT)}, {"revision": [], "inv": dict(inventory.ABSENT)},
               {"revision": ["9999_other"], "inv": st["inv"], "info": st["info"]},
               {"revision": st["revision"], "inv": bad_inv, "info": st["info"]},
               {"revision": st["revision"], "inv": st["inv"], "info": []}):
        s = FakeSession(cfg.descriptor, role="kernel_runtime", **kw)
        rep = _health(cfg, s)
        assert rep["status"] == "degraded" and rep["problems"], kw
        assert s.executed == ["SET TRANSACTION READ ONLY"] and s.commits == 0


@pytest.mark.usefixtures("parent_of_postmaster")
def test_degraded_on_wrong_identity_or_unreachable_database():
    cfg = synthetic_config()
    st = head_state()
    s = FakeSession(cfg.descriptor, role="kernel_runtime", identity_over={"nonce": "e" * 32}, **st)
    rep = _health(cfg, s)
    assert rep["status"] == "degraded" and rep["database"]["identity_verified"] is False
    assert s.executed == ["SET TRANSACTION READ ONLY"]

    class Down:
        def open(self, role):
            raise errors.DatabaseUnavailable("down")
    rep = db.health(cfg, connector=Down())
    assert rep["status"] == "degraded" and rep["database"]["reachable"] is False


def test_health_without_descriptor_does_not_connect():
    cfg = synthetic_config()
    no_target = KernelConfig(env=cfg.env, side_effects=cfg.side_effects, descriptor=None)

    class Forbidden:
        def open(self, role):
            raise AssertionError("must not connect")
    rep = db.health(no_target, connector=Forbidden())
    assert rep["status"] == "degraded" and rep["database"]["reachable"] is False


@pytest.mark.live
def test_live_health_states_and_cli_exit_codes(live_config, capsys):
    import os
    env = dict(os.environ)
    db.migrate(live_config, "upgrade")
    assert db.health(live_config)["status"] == "healthy"
    assert cli.main(["health"], environ=env) == errors.EXIT_OK
    db.migrate(live_config, "downgrade")
    rep = db.health(live_config)
    assert rep["status"] == "degraded" and rep["revision"] == []
    assert cli.main(["health"], environ=env) == errors.EXIT_DEGRADED
    assert db.health(live_config)["revision"] == [], "health must not migrate"
    wrong = KernelConfig(env=live_config.env, side_effects=live_config.side_effects,
                         descriptor=dataclasses.replace(live_config.descriptor, nonce="0" * 32))
    assert db.health(wrong)["status"] == "degraded"
    db.migrate(live_config, "upgrade")
    out = capsys.readouterr().out
    assert "password" not in out.lower()
