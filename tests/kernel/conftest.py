"""Standalone fixtures for the Kernel foundation tests (no legacy imports, synthetic data only).

Collection gate: the legacy pytest configuration collects ``tests/``; these tests are collected ONLY
when the fixed harness probe sets ``EMPIRE_KERNEL_FOUNDATION_PROBE=1`` (a collection switch, not a
security control). Live tests never skip: without the harness-issued target they FAIL.
"""
from __future__ import annotations

import os

import pytest

PROBE_FLAG = "EMPIRE_KERNEL_FOUNDATION_PROBE"


def pytest_ignore_collect(collection_path, config):
    if os.environ.get(PROBE_FLAG) != "1":
        return True
    return None


@pytest.fixture
def parent_of_postmaster(monkeypatch):
    """Synthetic tests: the backend's parent is the descriptor's postmaster (pid 41)."""
    from orchestra.kernel.infrastructure import guards
    monkeypatch.setattr(guards, "proc_ppid", lambda pid: 41)


@pytest.fixture
def live_config():
    from orchestra.kernel.bootstrap.config import load_config
    try:
        cfg = load_config(dict(os.environ))
    except Exception as exc:  # noqa: BLE001
        pytest.fail(f"live target unavailable (this test must not be skipped): {type(exc).__name__}")
    if cfg.descriptor is None:
        pytest.fail("live target descriptor missing (this test must not be skipped)")
    return cfg
