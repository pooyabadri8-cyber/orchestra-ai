"""F07: isolation as seen from inside the fixed probe (live, sandbox only). Parent-side invariants
(namespaces, mount table, host processes, cgroups, cleanup) are checked by the harness itself and
recorded in the receipt; the previous harness negative tests are retained unchanged."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import socket
import sys

import pytest

pytestmark = pytest.mark.live

SNAPSHOT_ROOT = "/harness/snapshot/kernel_src"
MANIFEST = "/harness/snapshot/kernel_snapshot_manifest.json"
PROVIDER_PREFIXES = ("OPENAI_", "ANTHROPIC_", "AWS_", "AZURE_", "GOOGLE_", "GEMINI_", "HF_")


def test_unprivileged_and_no_provider_environment(live_config):
    assert os.getuid() != 0 and os.geteuid() != 0
    assert not [k for k in os.environ if k.startswith(PROVIDER_PREFIXES)]
    assert not [k for k in os.environ if k in ("DATABASE_URL", "PGHOST", "PGPASSWORD", "PGSERVICE")]


def test_legacy_package_init_not_imported(live_config):
    import orchestra
    assert getattr(orchestra, "__file__", None) is None, "orchestra must be a namespace package (legacy __init__ excluded)"
    assert not [m for m in sys.modules if m.startswith("orchestra.") and not m.startswith("orchestra.kernel")]
    assert os.path.realpath(sys.modules["orchestra.kernel"].__file__).startswith(SNAPSHOT_ROOT + "/")


def test_snapshot_is_read_only_and_matches_manifest(live_config):
    with open(MANIFEST) as fh:
        manifest = json.load(fh)
    files = manifest["files"]
    assert files and all(not rel.startswith(("/", "..")) for rel in files)
    on_disk = set()
    for root, dirs, names in os.walk(SNAPSHOT_ROOT):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for n in names:
            on_disk.add(os.path.relpath(os.path.join(root, n), SNAPSHOT_ROOT))
    assert on_disk == set(files)
    for rel, meta in files.items():
        with open(os.path.join(SNAPSHOT_ROOT, rel), "rb") as fh:
            assert hashlib.sha256(fh.read()).hexdigest() == meta["sha256"], rel
    with pytest.raises(OSError) as info:
        open(os.path.join(SNAPSHOT_ROOT, "orchestra", "kernel", "probe_write_test"), "w")
    assert info.value.errno in (errno.EROFS, errno.EACCES, errno.EPERM)
    for forbidden in (".git", ".env", "orchestra/__init__.py", "tests/conftest.py", "legacy", "registry"):
        assert not os.path.lexists(os.path.join(SNAPSHOT_ROOT, forbidden)), forbidden


def test_no_listeners_and_only_owned_unix_socket(live_config):
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        if os.path.exists(name):
            with open(name) as fh:
                listening = [l for l in fh.read().splitlines()[1:] if l.split()[3] == "0A"]
            assert listening == [], name
    with open("/proc/net/unix") as fh:
        paths = [l.split()[-1] for l in fh.read().splitlines()[1:] if len(l.split()) >= 8 and l.split()[-1].startswith("/")]
    assert all(p.startswith(live_config.descriptor.socket_dir + "/") for p in paths), paths


def test_no_external_connectivity(live_config):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(2)
    try:
        with pytest.raises(OSError):
            s.connect(("203.0.113.1", 443))  # TEST-NET-3: never routable; the probe netns has loopback only
    finally:
        s.close()


def test_trust_descriptor_readable_but_not_writable_by_kernel_uid(live_config):
    """F03 (01B-2A-R1): the Kernel uid reads the descriptor from the dedicated trust mount, cannot modify
    it, cannot create, rename or unlink anything there, and the PostgreSQL tmpfs does not hold it."""
    from orchestra.kernel.bootstrap import config as C
    path = C.TRUSTED_DESCRIPTOR_PATH
    with open(path, "rb") as fh:
        assert fh.read()
    st = os.stat(path)
    assert (st.st_uid, st.st_gid, st.st_mode & 0o777) == (0, 0, 0o444)
    assert len({os.stat(p).st_dev for p in ("/harness/trust", "/harness", "/harness/pg")}) == 3
    attempts = (
        lambda: open(path, "ab"),
        lambda: os.chmod(path, 0o666),
        lambda: os.unlink(path),
        lambda: os.rename(os.path.dirname(path), "/harness/trust/k2"),
        lambda: open("/harness/trust/kernel/injected", "wb"),
        lambda: os.symlink("/tmp", "/harness/trust/injected"),
    )
    for attempt in attempts:
        with pytest.raises(OSError) as info:
            attempt()
        assert info.value.errno in (errno.EACCES, errno.EPERM, errno.EROFS)
    assert not os.path.lexists("/harness/pg/kernel")
