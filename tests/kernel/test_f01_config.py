"""F01: configuration is rejected before any socket or database work."""
from __future__ import annotations

import json
import os
import stat

import pytest
from kernel_testlib import descriptor_dict, synthetic_env

from orchestra.kernel import __main__ as cli
from orchestra.kernel import errors
from orchestra.kernel.bootstrap import config as C
from orchestra.kernel.infrastructure import db


def load(env, d=None, raw=None):
    text = raw if raw is not None else json.dumps(d if d is not None else descriptor_dict())
    return C.load_config(env, read_descriptor=lambda _p: text)


def test_valid_synthetic_configuration_is_accepted():
    cfg = load(synthetic_env())
    assert cfg.env == "test" and cfg.side_effects == "disabled"
    assert cfg.descriptor.role_for("health") == "kernel_runtime"
    assert cfg.descriptor.role_for("upgrade") == "kernel_migrator"


def test_missing_environment_rejected():
    with pytest.raises(errors.ConfigMissing):
        load(synthetic_env(ORCHESTRA_KERNEL_ENV=None))


def test_nonlocal_environment_rejected():
    for value in ("production", "prod", "staging", "TEST", ""):
        with pytest.raises(errors.ProductionLikeTarget):
            load(synthetic_env(ORCHESTRA_KERNEL_ENV=value))


def test_side_effects_must_be_literal_disabled():
    with pytest.raises(errors.ConfigMissing):
        load(synthetic_env(ORCHESTRA_KERNEL_SIDE_EFFECTS=None))
    for value in ("enabled", "Disabled", "0", "false", "disabled "):
        with pytest.raises(errors.SideEffectsEnabled):
            load(synthetic_env(ORCHESTRA_KERNEL_SIDE_EFFECTS=value))


def test_provider_and_ambient_database_environment_rejected():
    for key in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "DATABASE_URL", "PGHOST", "PGPASSWORD", "PGSERVICE", "AWS_ACCESS_KEY_ID"):
        with pytest.raises(errors.AmbientEnvironmentRejected):
            load(synthetic_env(**{key: "x"}))


def test_unknown_kernel_key_and_foreign_passfile_rejected():
    with pytest.raises(errors.ConfigError):
        load(synthetic_env(ORCHESTRA_KERNEL_EXTRA="1"))
    with pytest.raises(errors.AmbientEnvironmentRejected):
        load(synthetic_env(PGPASSFILE="/root/.pgpass"))


def test_descriptor_path_must_be_the_trusted_fixed_path():
    with pytest.raises(errors.DescriptorUntrusted):
        load(synthetic_env(ORCHESTRA_KERNEL_TARGET_DESCRIPTOR="/tmp/descriptor.json"))
    with pytest.raises(errors.DescriptorUntrusted):
        C.read_trusted_descriptor("/tmp/descriptor.json")


def test_database_url_without_descriptor_or_contradicting_it_rejected():
    with pytest.raises(errors.ConfigContradictory):
        load(synthetic_env(ORCHESTRA_KERNEL_TARGET_DESCRIPTOR=None,
                           ORCHESTRA_KERNEL_DATABASE_URL="postgresql+psycopg:///kernel_0123456789ab?host=/harness/pg/sock&port=54321"))
    for url in ("postgresql+psycopg://u:p@localhost/kernel_0123456789ab", "postgresql+psycopg:///other?host=/harness/pg/sock&port=54321"):
        with pytest.raises(errors.ConfigContradictory):
            load(synthetic_env(ORCHESTRA_KERNEL_DATABASE_URL=url))
    ok = descriptor_dict()
    cfg = load(synthetic_env(ORCHESTRA_KERNEL_DATABASE_URL=f"postgresql+psycopg:///{ok['database']}?host={ok['socket_dir']}&port={ok['port']}"))
    assert cfg.descriptor.database == ok["database"]


def test_malformed_descriptor_rejected():
    for raw in ("{", "[]", "null", '{"kind": "orchestra-kernel-target/1", "kind": "x"}'):
        with pytest.raises(errors.ConfigError):
            load(synthetic_env(), raw=raw)
    d = descriptor_dict()
    d.pop("nonce")
    with pytest.raises(errors.ConfigError):
        load(synthetic_env(), d=d)
    with pytest.raises(errors.ConfigError):
        load(synthetic_env(), d={**descriptor_dict(), "extra": 1})


def test_invalid_types_rejected():
    for key, value in (("port", "54321"), ("port", True), ("port", 54321.0), ("postmaster_pid", "41"), ("nonce", 123),
                       ("system_identifier", 7400000000000000001), ("roles", {"owner": "kernel_owner"})):
        with pytest.raises(errors.ConfigError):
            load(synthetic_env(), d=descriptor_dict(**{key: value}))


def test_production_like_or_ambiguous_target_rejected():
    for key, value in (("database", "orchestra_test"), ("database", "postgres"), ("socket_dir", "/var/run/postgresql"),
                       ("socket_dir", "/harness/pg/../../tmp"), ("data_directory", "/var/lib/postgresql/16/main")):
        with pytest.raises(errors.ProductionLikeTarget):
            load(synthetic_env(), d=descriptor_dict(**{key: value}))
    with pytest.raises(errors.ConfigContradictory):
        load(synthetic_env(), d=descriptor_dict(env="local"))
    for key, value in (("nonce", "short"), ("system_identifier", "0"), ("port", 80), ("run_id", "anything")):
        with pytest.raises(errors.ConfigError):
            load(synthetic_env(), d=descriptor_dict(**{key: value}))


def _st(mode, uid=0, size=100):
    return os.stat_result((mode, 1, 1, 1, uid, 0, size, 0, 0, 0))


def test_descriptor_trust_rules():
    good_f, good_d = _st(stat.S_IFREG | 0o444), _st(stat.S_IFDIR | 0o755)
    C.check_descriptor_trust(good_f, good_d)
    for f, d in ((_st(stat.S_IFREG | 0o444, uid=65534), good_d), (_st(stat.S_IFREG | 0o666), good_d),
                 (_st(stat.S_IFLNK | 0o777), good_d), (good_f, _st(stat.S_IFDIR | 0o777)),
                 (good_f, _st(stat.S_IFDIR | 0o755, uid=65534)), (_st(stat.S_IFREG | 0o444, size=10 ** 6), good_d)):
        with pytest.raises(errors.DescriptorUntrusted):
            C.check_descriptor_trust(f, d)


def test_cli_rejects_invalid_configuration_before_connecting(monkeypatch, capsys):
    opened = []
    monkeypatch.setattr(db.SqlAlchemyConnector, "open", lambda self, role: opened.append(role))
    for env in ({}, synthetic_env(ORCHESTRA_KERNEL_ENV="production"), synthetic_env(OPENAI_API_KEY="x")):
        for cmd in ("health", "upgrade", "downgrade"):
            assert cli.main([cmd], environ=env) == errors.EXIT_CONFIG
    assert opened == []
    out = capsys.readouterr().out
    assert "password" not in out.lower() and "postgresql+psycopg" not in out


def test_cli_accepts_only_fixed_commands(capsys):
    for argv in ([], ["migrate"], ["health", "--revision", "x"], ["upgrade", "head"], ["sql", "DROP SCHEMA public"]):
        assert cli.main(argv, environ=synthetic_env()) == errors.EXIT_USAGE
    assert json.loads(capsys.readouterr().out.splitlines()[-1])["status"] == "usage"


# --- Stage 01B-2A-R1 / F03: dedicated trust mount for the descriptor (synthetic, unprivileged fixtures) ---

def _mountinfo(mp, st, *, fstype="tmpfs", source=C.TRUST_SOURCE, opts="ro,nosuid,nodev,noexec,relatime"):
    return (f"80 70 {os.major(st.st_dev)}:{os.minor(st.st_dev)} / {mp} {opts} - {fstype} {source} rw,size=64k,mode=755\n")


def _st_dev(mode, dev, uid=0):
    return os.stat_result((mode, 1, dev, 1, uid, uid, 100, 0, 0, 0))


def test_descriptor_path_is_on_the_trust_mount_and_pg_paths_unchanged():
    assert C.TRUSTED_DESCRIPTOR_PATH == "/harness/trust/kernel/descriptor.json"
    assert not C.TRUSTED_DESCRIPTOR_PATH.startswith(C.TRUSTED_SOCKET_PREFIX)
    assert C.TRUSTED_SOCKET_PREFIX == "/harness/pg/"
    d = descriptor_dict()
    assert d["socket_dir"].startswith("/harness/pg/") and d["data_directory"].startswith("/harness/pg/")


def test_trust_mount_identity_rules():
    root, parent = _st_dev(stat.S_IFDIR | 0o755, dev=os.makedev(0, 91)), _st_dev(stat.S_IFDIR | 0o755, dev=os.makedev(0, 90))
    good = _mountinfo("/harness/trust", root)
    C.check_trust_mount(root, parent, good)
    bad = [
        (root, root, good),                                                           # not a separate mount
        (root, parent, ""),                                                           # absent from the table
        (root, parent, _mountinfo("/harness/trust", root, source="impostor")),        # wrong source
        (root, parent, _mountinfo("/harness/trust", root, fstype="ext4")),            # wrong type
        (root, parent, _mountinfo("/harness/trust", parent)),                         # wrong device
        (root, parent, _mountinfo("/harness/trust", root, opts="rw,nosuid,nodev")),   # executable
        (root, parent, _mountinfo("/harness/pg", root)),                              # other mount point
        (_st_dev(stat.S_IFDIR | 0o777, dev=root.st_dev), parent, good),               # writable root
        (_st_dev(stat.S_IFDIR | 0o755, dev=root.st_dev, uid=26), parent, good),       # PostgreSQL-owned root
    ]
    for r, p, mi in bad:
        with pytest.raises(errors.DescriptorUntrusted):
            C.check_trust_mount(r, p, mi)


def test_descriptor_outside_the_trust_mount_is_rejected():
    root = _st_dev(stat.S_IFDIR | 0o755, dev=os.makedev(0, 91))
    f_other = _st_dev(stat.S_IFREG | 0o444, dev=os.makedev(0, 92))
    d_other = _st_dev(stat.S_IFDIR | 0o755, dev=os.makedev(0, 92))
    with pytest.raises(errors.DescriptorUntrusted):
        C.check_descriptor_trust(f_other, d_other, root_stat=root)
    for path in ("/harness/pg/kernel/descriptor.json", "/harness/trust/../pg/kernel/descriptor.json",
                 "/harness/trust/kernel/../descriptor.json"):
        with pytest.raises(errors.DescriptorUntrusted):
            load(synthetic_env(ORCHESTRA_KERNEL_TARGET_DESCRIPTOR=path))


def _trust_tree(tmp_path):
    base = tmp_path / "h"
    (base / "trust" / "kernel").mkdir(parents=True)
    for p in (base / "trust", base / "trust" / "kernel"):
        os.chmod(p, 0o755)
    f = base / "trust" / "kernel" / "descriptor.json"
    f.write_text(json.dumps(descriptor_dict()))
    os.chmod(f, 0o444)
    return base, f


def test_descriptor_symlink_substitution_is_rejected(tmp_path):
    base, f = _trust_tree(tmp_path)
    uid = os.getuid()
    st_root = os.stat(base / "trust")
    mi = _mountinfo(str(base / "trust"), st_root)
    # same device as its parent here, so the mount rule alone already refuses; substitute the checks
    # one at a time to prove each symlink position is refused by O_NOFOLLOW itself
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "kernel").mkdir(parents=True)
    (elsewhere / "kernel" / "descriptor.json").write_text(json.dumps(descriptor_dict(nonce="f" * 32)))
    os.chmod(f, 0o644)
    f.unlink()
    os.symlink(elsewhere / "kernel" / "descriptor.json", f)
    with pytest.raises(errors.DescriptorUntrusted):
        C.read_descriptor_at(str(base), ("trust",), mountinfo_text=mi, mountpoint=str(base / "trust"), owner_uid=uid,
                             owner_gid=os.getgid())
    f.unlink()
    os.rename(base / "trust" / "kernel", base / "trust" / "kernel.orig")
    os.symlink(elsewhere / "kernel", base / "trust" / "kernel")
    with pytest.raises(errors.DescriptorUntrusted):
        C.read_descriptor_at(str(base), ("trust",), mountinfo_text=mi, mountpoint=str(base / "trust"), owner_uid=uid,
                             owner_gid=os.getgid())


def test_wrong_mount_identity_is_rejected_even_with_correct_ownership(tmp_path):
    base, _f = _trust_tree(tmp_path)
    uid = os.getuid()
    st_root = os.stat(base / "trust")
    for mi in (_mountinfo(str(base / "trust"), st_root),                       # not a separate device
               _mountinfo(str(base / "trust"), st_root, source="impostor"),
               ""):
        with pytest.raises(errors.DescriptorUntrusted):
            C.read_descriptor_at(str(base), ("trust",), mountinfo_text=mi, mountpoint=str(base / "trust"), owner_uid=uid,
                             owner_gid=os.getgid())
