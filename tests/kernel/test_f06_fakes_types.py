"""F06: deterministic fakes, explicit unsupported operations, no real provider or client
construction, inert imports, typed UUID / aware-UTC / integer cost contracts."""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
import uuid

import pytest
from kernel_testlib import synthetic_config

from orchestra.kernel import errors
from orchestra.kernel.bootstrap.container import build_container
from orchestra.kernel.domain.ids import COST_UNITS_MAX, CostUnits, KernelId, UtcTimestamp
from orchestra.kernel.runtime.fakes import FakeModel, FakeTool, ModelRequest, ToolCall

KERNEL_MODULES = ("orchestra.kernel", "orchestra.kernel.errors", "orchestra.kernel.domain.ids", "orchestra.kernel.runtime.fakes",
                  "orchestra.kernel.bootstrap.config", "orchestra.kernel.bootstrap.container",
                  "orchestra.kernel.infrastructure.guards", "orchestra.kernel.infrastructure.inventory",
                  "orchestra.kernel.infrastructure.db", "orchestra.kernel.__main__")


def test_fake_model_is_deterministic_and_bounded():
    a, b = FakeModel("seed"), FakeModel("seed")
    r1, r2 = a.complete(ModelRequest("hello", 100)), b.complete(ModelRequest("hello", 100))
    assert r1 == r2 and len(r1.text) == 100 and r1.provider == "fake"
    assert FakeModel("other").complete(ModelRequest("hello", 100)).text != r1.text
    assert type(r1.cost) is CostUnits and r1.cost.value == 2
    for bad in (("", 10), ("x" * 16_385, 10), ("x", 0), ("x", 4_097), ("x", True)):
        with pytest.raises(errors.InvalidValue):
            ModelRequest(*bad)


def test_unsupported_operations_are_explicit():
    with pytest.raises(errors.UnsupportedOperation):
        FakeModel("s").stream()
    with pytest.raises(errors.UnsupportedOperation):
        FakeModel("s").embed()
    with pytest.raises(errors.UnsupportedOperation):
        FakeTool().invoke(ToolCall("http_get", "https://example.invalid"))
    with pytest.raises(errors.UnsupportedOperation):
        FakeTool().invoke(ToolCall("shell", "id"))
    assert FakeTool().invoke(ToolCall("echo", "x")).output == "x"
    assert len(FakeTool().invoke(ToolCall("checksum", "x")).output) == 64


def test_container_builds_fakes_and_denies_real_adapters_before_construction(monkeypatch):
    cfg = synthetic_config()
    before = set(sys.modules)
    c = build_container(cfg)
    assert type(c.model) is FakeModel and type(c.tool) is FakeTool
    for kw in ({"model_adapter": "anthropic"}, {"model_adapter": "openai"}, {"tool_adapter": "http"}, {"tool_adapter": "shell"}):
        with pytest.raises(errors.RealAdapterDenied):
            build_container(cfg, **kw)
    new = set(sys.modules) - before
    assert not [m for m in new if m.split(".")[0] in ("sqlalchemy", "psycopg", "alembic", "httpx", "requests", "anthropic", "openai")]


def test_fakes_do_not_read_clock_network_or_secrets(monkeypatch):
    import socket
    import time
    monkeypatch.setattr(time, "time", lambda: (_ for _ in ()).throw(AssertionError("clock read")))
    monkeypatch.setattr(socket, "socket", lambda *a, **k: (_ for _ in ()).throw(AssertionError("socket")))
    monkeypatch.setattr(os, "environ", {})
    FakeModel("s").complete(ModelRequest("p"))
    FakeTool().invoke(ToolCall("checksum", "p"))


def test_imports_are_inert():
    """Import every kernel module in a fresh interpreter under an audit hook: no file open (beyond
    module loading), socket, subprocess, environment write or network event at import time."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    code = (
        "import sys, json\n"
        f"sys.path.insert(0, {root!r})\n"
        "events = []\n"
        "def hook(ev, args):\n"
        "    if ev in ('socket.connect', 'socket.bind', 'socket.__new__', 'subprocess.Popen', 'os.system', 'os.exec',\n"
        "              'os.putenv', 'os.unsetenv', 'os.fork', 'os.posix_spawn', 'urllib.Request', 'shutil.rmtree', 'os.remove'):\n"
        "        events.append(ev)\n"
        "    elif ev == 'open' and isinstance(args[0], str) and not args[0].endswith(('.py', '.pyc')) and '__pycache__' not in args[0] \\\n"
        "            and not args[0].startswith(sys.prefix) and not args[0].startswith(sys.base_prefix):\n"
        "        if args[1] not in ('r', 'rb') or 'kernel' in args[0]:\n"
        "            events.append('open:' + str(args[1]))\n"
        "sys.addaudithook(hook)\n"
        f"for m in {KERNEL_MODULES!r}:\n"
        "    __import__(m)\n"
        "print(json.dumps({'events': events, 'third_party': sorted(k for k in sys.modules if k.split('.')[0] in\n"
        "      ('sqlalchemy', 'psycopg', 'alembic'))}))\n"
    )
    out = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, timeout=60,
                         env={"PATH": "/usr/bin:/bin"})
    assert out.returncode == 0, out.stderr[-2000:]
    res = json.loads(out.stdout.strip().splitlines()[-1])
    assert res == {"events": [], "third_party": []}


def test_kernel_id_contract():
    good = "0f8fad5b-d9cb-469f-a165-70867728950e"
    assert str(KernelId.parse(good)) == good
    for bad in ("0F8FAD5B-D9CB-469F-A165-70867728950E", "{0f8fad5b-d9cb-469f-a165-70867728950e}", "0f8fad5bd9cb469fa16570867728950e",
                "00000000-0000-0000-0000-000000000000", "ffffffff-ffff-ffff-ffff-ffffffffffff", "", 1, None, uuid.UUID(good)):
        with pytest.raises(errors.InvalidValue):
            KernelId.parse(bad)
    with pytest.raises(errors.InvalidValue):
        KernelId("not-a-uuid")


def test_utc_timestamp_contract():
    ok = UtcTimestamp(dt.datetime(2026, 12, 7, 12, 0, tzinfo=dt.timezone.utc))
    assert ok.isoformat() == "2026-12-07T12:00:00Z"
    assert UtcTimestamp.parse("2026-12-07T12:00:00Z") == ok
    for bad in (dt.datetime(2026, 12, 7), dt.datetime(2026, 12, 7, tzinfo=dt.timezone(dt.timedelta(hours=3, minutes=30))),
                dt.datetime(1999, 1, 1, tzinfo=dt.timezone.utc), dt.date(2026, 1, 1), "2026-12-07T12:00:00Z", 0):
        with pytest.raises(errors.InvalidValue):
            UtcTimestamp(bad)
    for bad in ("2026-12-07T12:00:00", "2026-12-07T12:00:00+00:00", "yesterday", 5):
        with pytest.raises(errors.InvalidValue):
            UtcTimestamp.parse(bad)


def test_cost_units_contract():
    assert (CostUnits(2) + CostUnits(3)).value == 5
    for bad in (True, False, 1.0, "1", -1, COST_UNITS_MAX + 1, None):
        with pytest.raises(errors.InvalidValue):
            CostUnits(bad)
    with pytest.raises(errors.InvalidValue):
        CostUnits(COST_UNITS_MAX) + CostUnits(1)
    with pytest.raises(errors.InvalidValue):
        CostUnits(1) + 1


def test_errors_are_stable_and_redacted():
    e = errors.IdentityMismatch("nonce differs from the trusted target")
    assert json.loads(json.dumps(e.as_dict())) == {"code": "IDENTITY_MISMATCH", "message": "nonce differs from the trusted target"}
    assert errors.InventoryUnexpected.exit_code == errors.EXIT_INVENTORY
    cfg = synthetic_config()
    red = json.dumps(cfg.redacted())
    assert cfg.descriptor.nonce not in red and "password" not in red
