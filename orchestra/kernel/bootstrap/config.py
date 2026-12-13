"""Explicit Kernel configuration and the trusted per-run target descriptor.

Trust boundary (Stage 01B-2A, descriptor location remediated in 01B-2A-R1 / F03):
  * Configuration comes ONLY from the mapping passed to ``load_config`` (the CLI passes
    ``os.environ``). There is no config-file discovery, no localhost fallback, no ambient DSN.
  * ``ORCHESTRA_KERNEL_ENV`` must be ``local`` or ``test``; ``ORCHESTRA_KERNEL_SIDE_EFFECTS`` must be
    the literal ``disabled``.
  * Any database operation requires the harness-issued target descriptor at the FIXED path
    ``TRUSTED_DESCRIPTOR_PATH`` (``/harness/trust/kernel/descriptor.json``). The environment may name
    only that path; a caller cannot point the Kernel at a descriptor of its own. The path is resolved
    descriptor-relatively from ``/`` with ``O_NOFOLLOW`` on every component. ``/harness/trust`` must be
    its own mount (different device from ``/harness``) whose ``/proc/self/mountinfo`` entry is a
    ``tmpfs`` with source ``empire-harness-trust`` and options ``nosuid,nodev,noexec``, root:root 0755;
    ``kernel/`` must be root:root 0755 on that same device; the descriptor must be a regular file,
    root:root 0444, on that same device. It is read from its opened descriptor; metadata before and
    after the read and the name-to-inode binding of every component must be unchanged. The PostgreSQL
    tmpfs (``/harness/pg``, owned by the PostgreSQL OS user) never holds the descriptor.
  * The descriptor binds run id, owned socket directory and port, expected instance identity
    (system identifier, data directory, postmaster pid and start time), database, the role used for
    each operation, and the run nonce. It is NOT proof by itself: every connection re-reads the live
    identity through the harness-owned identity function and compares it on the same connection
    before any mutation (infrastructure/guards.py). The nonce is compared with the value stored
    server-side by the harness during provisioning; a client-supplied nonce alone is never trusted.
  * ``ORCHESTRA_KERNEL_DATABASE_URL`` is optional; if present it must be exactly the canonical URL
    derived from the descriptor (no user, password or host name). A caller-supplied DSN can never
    widen or replace the descriptor.
  * Ambient libpq/DSN variables and model-provider credentials in the environment are rejected.
  * Errors and ``redacted()`` never contain passwords or full connection strings.
"""
from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from typing import Callable, Mapping

from orchestra.kernel.errors import (AmbientEnvironmentRejected, ConfigContradictory, ConfigError, ConfigMissing,
                                     DescriptorUntrusted, ProductionLikeTarget, SideEffectsEnabled)

ENV_KEY = "ORCHESTRA_KERNEL_ENV"
SIDE_EFFECTS_KEY = "ORCHESTRA_KERNEL_SIDE_EFFECTS"
DESCRIPTOR_KEY = "ORCHESTRA_KERNEL_TARGET_DESCRIPTOR"
DATABASE_URL_KEY = "ORCHESTRA_KERNEL_DATABASE_URL"
KNOWN_KERNEL_KEYS = frozenset({ENV_KEY, SIDE_EFFECTS_KEY, DESCRIPTOR_KEY, DATABASE_URL_KEY})
ALLOWED_ENVS = ("local", "test")

TRUST_MOUNT = "/harness/trust"
TRUST_SOURCE = "empire-harness-trust"
TRUSTED_DESCRIPTOR_PATH = TRUST_MOUNT + "/kernel/descriptor.json"
TRUSTED_SOCKET_PREFIX = "/harness/pg/"
DESCRIPTOR_KIND = "orchestra-kernel-target/1"
DESCRIPTOR_MAX_BYTES = 16 * 1024
ROLES = {"owner": "kernel_owner", "migrator": "kernel_migrator", "runtime": "kernel_runtime"}
OPERATIONS = {"health": "runtime", "upgrade": "migrator", "downgrade": "migrator"}
METADATA_SCHEMA = "kernel_migrations"
IDENTITY_FUNCTION = "kernel_identity.whoami"
DESCRIPTOR_KEYS = frozenset({"kind", "env", "run_id", "socket_dir", "port", "database", "system_identifier",
                             "data_directory", "postmaster_pid", "postmaster_start_epoch", "nonce", "roles",
                             "operations", "metadata_schema", "identity_function"})

AMBIENT_DSN_KEYS = frozenset({"DATABASE_URL", "PGHOST", "PGHOSTADDR", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD",
                              "PGSERVICE", "PGSERVICEFILE", "PGOPTIONS", "PGSSLMODE", "PGTARGETSESSIONATTRS",
                              "PGREQUIRESSL", "PGLOCALEDIR", "PGSYSCONFDIR"})
PROVIDER_PREFIXES = ("OPENAI_", "ANTHROPIC_", "AZURE_", "GOOGLE_", "GEMINI_", "AWS_", "MISTRAL_", "COHERE_",
                     "HUGGINGFACE", "HF_", "GROQ_", "TOGETHER_", "REPLICATE_", "OPENROUTER_", "DEEPSEEK_")
PASSFILE_PREFIX = "/harness/scratch/"

_RUN_ID_RE = re.compile(r"^[0-9]{8}T[0-9]{6}Z-kernel-foundation-[a-z0-9-]{1,32}-[0-9a-f]{8}$")
_DB_RE = re.compile(r"^kernel_[0-9a-f]{12}$")
_NONCE_RE = re.compile(r"^[0-9a-f]{32}$")
_SYSID_RE = re.compile(r"^[1-9][0-9]{0,19}$")


@dataclass(frozen=True)
class TargetDescriptor:
    run_id: str
    socket_dir: str
    port: int
    database: str
    system_identifier: str
    data_directory: str
    postmaster_pid: int
    postmaster_start_epoch: int
    nonce: str

    def role_for(self, operation: str) -> str:
        if operation not in OPERATIONS:
            raise ConfigError("unknown operation")
        return ROLES[OPERATIONS[operation]]

    def canonical_url(self) -> str:
        return f"postgresql+psycopg:///{self.database}?host={self.socket_dir}&port={self.port}"

    def redacted(self) -> dict:
        return {"run_id": self.run_id, "database": self.database, "socket_dir": self.socket_dir, "port": self.port,
                "system_identifier": self.system_identifier, "nonce": self.nonce[:4] + "…"}


@dataclass(frozen=True)
class KernelConfig:
    env: str
    side_effects: str
    descriptor: TargetDescriptor | None

    def require_descriptor(self) -> TargetDescriptor:
        if self.descriptor is None:
            raise ConfigMissing(f"{DESCRIPTOR_KEY} is required for database operations")
        return self.descriptor

    def redacted(self) -> dict:
        return {"env": self.env, "side_effects": self.side_effects,
                "target": self.descriptor.redacted() if self.descriptor else None}


def _abs_canonical(p) -> bool:
    return type(p) is str and p.startswith("/") and os.path.normpath(p) == p and "\0" not in p


def check_descriptor_trust(file_stat: os.stat_result, dir_stat: os.stat_result, *,
                           root_stat: os.stat_result | None = None, owner_uid: int = 0, owner_gid: int | None = None) -> None:
    """Ownership/mode rules for the trusted descriptor and its directory (pure: takes stat results).
    With ``root_stat`` (the trust mount root) both must also live on that same device."""
    gid = owner_uid if owner_gid is None else owner_gid
    if not stat.S_ISREG(file_stat.st_mode):
        raise DescriptorUntrusted("target descriptor is not a regular file")
    if file_stat.st_uid != owner_uid or file_stat.st_gid != gid or stat.S_IMODE(file_stat.st_mode) != 0o444:
        raise DescriptorUntrusted("target descriptor is not root:root 0444")
    if not stat.S_ISDIR(dir_stat.st_mode) or dir_stat.st_uid != owner_uid or dir_stat.st_gid != gid \
            or stat.S_IMODE(dir_stat.st_mode) != 0o755:
        raise DescriptorUntrusted("target descriptor directory is not root:root 0755")
    if file_stat.st_size > DESCRIPTOR_MAX_BYTES:
        raise DescriptorUntrusted("target descriptor too large")
    if root_stat is not None and not (file_stat.st_dev == dir_stat.st_dev == root_stat.st_dev):
        raise DescriptorUntrusted("target descriptor is not on the dedicated trust mount")


def _unescape_mountinfo(field: str) -> str:
    return (field.replace("\\040", " ").replace("\\011", "\t").replace("\\012", "\n").replace("\\134", "\\"))


def trust_mount_entry(mountinfo_text: str, mountpoint: str = TRUST_MOUNT) -> dict | None:
    """The top-most mountinfo entry for ``mountpoint`` (pure)."""
    found = None
    for line in mountinfo_text.splitlines():
        parts = line.split()
        if "-" not in parts or len(parts) < 10:
            continue
        sep = parts.index("-")
        if sep < 6 or len(parts) < sep + 4:
            continue
        if _unescape_mountinfo(parts[4]) != mountpoint:
            continue
        found = {"devno": parts[2], "root": _unescape_mountinfo(parts[3]), "options": parts[5].split(","),
                 "fstype": parts[sep + 1], "source": _unescape_mountinfo(parts[sep + 2]), "super": parts[sep + 3].split(",")}
    return found


def check_trust_mount(root_stat: os.stat_result, parent_stat: os.stat_result, mountinfo_text: str, *,
                      owner_uid: int = 0, owner_gid: int | None = None, mountpoint: str = TRUST_MOUNT,
                      source: str = TRUST_SOURCE) -> None:
    """``/harness/trust`` must be its own, root-owned, nosuid/nodev/noexec tmpfs with the harness source."""
    gid = owner_uid if owner_gid is None else owner_gid
    if not stat.S_ISDIR(root_stat.st_mode) or root_stat.st_uid != owner_uid or root_stat.st_gid != gid \
            or stat.S_IMODE(root_stat.st_mode) != 0o755:
        raise DescriptorUntrusted("trust mount root is not root:root 0755")
    if root_stat.st_dev == parent_stat.st_dev:
        raise DescriptorUntrusted("trust directory is not a separate mount")
    e = trust_mount_entry(mountinfo_text, mountpoint)
    if e is None:
        raise DescriptorUntrusted("trust mount not present in the mount table")
    want_dev = f"{os.major(root_stat.st_dev)}:{os.minor(root_stat.st_dev)}"
    if e["devno"] != want_dev or e["fstype"] != "tmpfs" or e["source"] != source or e["root"] != "/":
        raise DescriptorUntrusted("trust mount identity differs (device, type, source or root)")
    if not {"nosuid", "nodev", "noexec"} <= set(e["options"]):
        raise DescriptorUntrusted("trust mount is not nosuid,nodev,noexec")


_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _ident(st) -> tuple:
    return (st.st_dev, st.st_ino)


def _meta(st) -> tuple:
    return (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_uid, st.st_gid)


def read_descriptor_at(base: str, mountpoint_rel: tuple, *, mountinfo_text: str, mountpoint: str = TRUST_MOUNT,
                       owner_uid: int = 0, owner_gid: int | None = None) -> str:
    """Descriptor-relative read of ``<base>/<mountpoint_rel...>/kernel/descriptor.json``. Every component
    is opened ``O_NOFOLLOW`` from its parent's descriptor; the trust mount, directory and file rules are
    checked on the OPENED objects (``fstat``); the bytes come from the opened file descriptor."""
    comps = [p for p in base.split("/") if p] + list(mountpoint_rel) + ["kernel", "descriptor.json"]
    opened, bindings = [], []
    try:
        cur = os.open("/", _DIR_FLAGS)
        opened.append(cur)
        stats = [os.fstat(cur)]
        for comp in comps[:-1]:
            nxt = os.open(comp, _DIR_FLAGS, dir_fd=cur)
            opened.append(nxt)
            st = os.fstat(nxt)
            bindings.append((cur, comp, _ident(st)))
            stats.append(st)
            cur = nxt
        ffd = os.open(comps[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=cur)
        opened.append(ffd)
        fst = os.fstat(ffd)
        bindings.append((cur, comps[-1], _ident(fst)))
        root_st, parent_st, dir_st = stats[-2], stats[-3], stats[-1]
        check_trust_mount(root_st, parent_st, mountinfo_text, owner_uid=owner_uid, owner_gid=owner_gid, mountpoint=mountpoint)
        check_descriptor_trust(fst, dir_st, root_stat=root_st, owner_uid=owner_uid, owner_gid=owner_gid)
        data = os.read(ffd, DESCRIPTOR_MAX_BYTES + 1)
        if _meta(os.fstat(ffd)) != _meta(fst) or len(data) != fst.st_size:
            raise DescriptorUntrusted("target descriptor changed while being read")
        for parent, name, ident in bindings:
            if _ident(os.stat(name, dir_fd=parent, follow_symlinks=False)) != ident:
                raise DescriptorUntrusted("target descriptor path was replaced while being read")
    except OSError:
        raise DescriptorUntrusted("target descriptor unreadable or a path component is a symlink") from None
    finally:
        for fd in reversed(opened):
            os.close(fd)
    if len(data) > DESCRIPTOR_MAX_BYTES:
        raise DescriptorUntrusted("target descriptor too large")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise DescriptorUntrusted("target descriptor is not UTF-8") from None


def read_trusted_descriptor(path: str) -> str:
    """Read the descriptor from the fixed trusted path on the dedicated trust mount (F03)."""
    if path != TRUSTED_DESCRIPTOR_PATH:
        raise DescriptorUntrusted("target descriptor must be the harness-issued fixed path")
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as fh:
            mountinfo = fh.read()
    except OSError:
        raise DescriptorUntrusted("mount table unreadable") from None
    return read_descriptor_at("/harness", ("trust",), mountinfo_text=mountinfo)


def parse_descriptor(text: str, env: str) -> TargetDescriptor:
    """Strict, type-exact validation of the descriptor JSON."""
    try:
        d = json.loads(text, object_pairs_hook=_no_duplicates)
    except (ValueError, TypeError):
        raise ConfigError("target descriptor is not valid JSON") from None
    if type(d) is not dict or set(d) != DESCRIPTOR_KEYS:
        raise ConfigError("target descriptor fields differ from the contract")
    if d["kind"] != DESCRIPTOR_KIND:
        raise ConfigError("target descriptor kind is not supported")
    if d["env"] != env:
        raise ConfigContradictory("target descriptor environment differs from ORCHESTRA_KERNEL_ENV")
    if d["roles"] != ROLES or d["operations"] != OPERATIONS:
        raise ConfigError("target descriptor role/operation binding differs from the contract")
    if d["metadata_schema"] != METADATA_SCHEMA or d["identity_function"] != IDENTITY_FUNCTION:
        raise ConfigError("target descriptor metadata schema or identity function differs from the contract")
    for k in ("run_id", "socket_dir", "database", "system_identifier", "data_directory", "nonce"):
        if type(d[k]) is not str:
            raise ConfigError(f"target descriptor field {k} must be a string")
    for k in ("port", "postmaster_pid", "postmaster_start_epoch"):
        if type(d[k]) is not int:
            raise ConfigError(f"target descriptor field {k} must be an integer")
    if not _RUN_ID_RE.fullmatch(d["run_id"]):
        raise ConfigError("target descriptor run_id malformed")
    if not (_abs_canonical(d["socket_dir"]) and d["socket_dir"].startswith(TRUSTED_SOCKET_PREFIX)):
        raise ProductionLikeTarget("socket directory is not inside the harness private database area")
    if not (_abs_canonical(d["data_directory"]) and d["data_directory"].startswith(TRUSTED_SOCKET_PREFIX)):
        raise ProductionLikeTarget("data directory is not inside the harness private database area")
    if not _DB_RE.fullmatch(d["database"]):
        raise ProductionLikeTarget("database name is not a disposable per-run kernel database")
    if not 1024 <= d["port"] <= 65535:
        raise ConfigError("port outside 1024..65535")
    if not _SYSID_RE.fullmatch(d["system_identifier"]):
        raise ConfigError("system identifier malformed")
    if not _NONCE_RE.fullmatch(d["nonce"]):
        raise ConfigError("nonce malformed")
    if d["postmaster_pid"] < 2 or d["postmaster_start_epoch"] < 1:
        raise ConfigError("postmaster identity malformed")
    return TargetDescriptor(run_id=d["run_id"], socket_dir=d["socket_dir"], port=d["port"], database=d["database"],
                            system_identifier=d["system_identifier"], data_directory=d["data_directory"],
                            postmaster_pid=d["postmaster_pid"], postmaster_start_epoch=d["postmaster_start_epoch"],
                            nonce=d["nonce"])


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate key")
        out[k] = v
    return out


def _reject_ambient(environ: Mapping[str, str]) -> None:
    bad = sorted(k for k in environ if k in AMBIENT_DSN_KEYS or k.startswith(PROVIDER_PREFIXES))
    if bad:
        raise AmbientEnvironmentRejected(f"ambient database/provider variables present: {', '.join(bad)}")
    unknown = sorted(k for k in environ if k.startswith("ORCHESTRA_KERNEL_") and k not in KNOWN_KERNEL_KEYS)
    if unknown:
        raise ConfigError(f"unknown kernel configuration keys: {', '.join(unknown)}")
    pf = environ.get("PGPASSFILE")
    if pf is not None and not (_abs_canonical(pf) and pf.startswith(PASSFILE_PREFIX)):
        raise AmbientEnvironmentRejected("PGPASSFILE is not the harness-issued scratch passfile")


def load_config(environ: Mapping[str, str], *, read_descriptor: Callable[[str], str] = read_trusted_descriptor) -> KernelConfig:
    """Validate configuration BEFORE any socket or database work. ``read_descriptor`` is injectable for
    tests; the default enforces the trusted fixed path and ownership rules."""
    if not isinstance(environ, Mapping):
        raise ConfigError("configuration source must be a mapping")
    for k, v in environ.items():
        if type(k) is not str or type(v) is not str:
            raise ConfigError("configuration keys and values must be strings")
    _reject_ambient(environ)
    env = environ.get(ENV_KEY)
    if env is None:
        raise ConfigMissing(f"{ENV_KEY} is required")
    if env not in ALLOWED_ENVS:
        raise ProductionLikeTarget(f"{ENV_KEY} must be one of {', '.join(ALLOWED_ENVS)}")
    side = environ.get(SIDE_EFFECTS_KEY)
    if side is None:
        raise ConfigMissing(f"{SIDE_EFFECTS_KEY} is required")
    if side != "disabled":
        raise SideEffectsEnabled(f"{SIDE_EFFECTS_KEY} must be the literal 'disabled'")
    dpath = environ.get(DESCRIPTOR_KEY)
    url = environ.get(DATABASE_URL_KEY)
    if dpath is None:
        if url is not None:
            raise ConfigContradictory("a database URL without the harness-issued target descriptor is not accepted")
        return KernelConfig(env=env, side_effects=side, descriptor=None)
    if dpath != TRUSTED_DESCRIPTOR_PATH:
        raise DescriptorUntrusted("target descriptor must be the harness-issued fixed path")
    descriptor = parse_descriptor(read_descriptor(dpath), env)
    if url is not None and url != descriptor.canonical_url():
        raise ConfigContradictory("database URL differs from the target descriptor")
    return KernelConfig(env=env, side_effects=side, descriptor=descriptor)
