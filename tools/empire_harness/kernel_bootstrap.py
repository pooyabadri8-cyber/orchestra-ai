"""Standard-library-only trust primitives for the ``kernel-foundation`` mode (Stage 01B-2A-R1 source,
extended in Stage 01B-2A-R2; NOT EXECUTED, NOT QUALIFIED).

Used by BOTH sides of the mode:

* the launcher (``kernel_foundation.py``, as root on the host) to read allowlisted repository files and
  approved distribution files, and to write the sanitized snapshot and dependency view;
* the fixed probe (``probes/kernel_foundation_probe.py``, as ``nobody`` inside the sandbox, started with
  ``-I -S -B``), which loads THIS FILE BY PATH (never through ``sys.path``) before anything else.

Nothing in this module runs at import time apart from constant definitions; it imports only the
standard library.

F01 (snapshot traversal / TOCTOU): every lookup is directory-descriptor relative. A pinned root
descriptor is opened by walking a canonical absolute path from ``/`` with
``O_DIRECTORY|O_NOFOLLOW|O_CLOEXEC`` for every component; each relative component is opened from its
parent's descriptor (``openat`` semantics) with the same flags; the final file is opened
``O_RDONLY|O_NOFOLLOW|O_CLOEXEC|O_NONBLOCK``, validated with ``fstat`` and read from that descriptor.
Pre-read and post-read metadata of the open file must be identical, and every component must still
resolve (from its pinned parent, without following symlinks) to the same inode after the read.

F02 (interpreter startup): ``startup_violations`` (flags, ``sys.path``, ``site``/``sitecustomize``,
interpreter identity), ``verify_dependency_view`` (exact files, hashes, versions, import names, no
``.pth``, no collisions) and ``ImportGate`` (a ``sys.meta_path`` finder that denies every
non-standard-library top-level import until both the snapshot and the dependency view are verified,
and afterwards allows only the approved names).

R2 (wheel-to-runtime trust binding, ADR-020): the fixed reference for every third-party file is the
Architect candidate lock ``kernel_lock/kernel-wheel-candidate-lock.json`` (exact bytes, SHA-256
``KERNEL_LOCK_SHA256``). ``load_kernel_lock`` accepts only those bytes and re-checks them against the
constants embedded below (distribution set, versions, wheel filenames, wheel SHA-256, import names,
payload count, payload tree digest, the single greenlet header exception). Installed ``RECORD`` files
are NEVER a trust anchor: a payload file is accepted only when its bytes equal the lock's SHA-256 and
size. The candidate identity below does NOT authorize installation or execution; the execution gate
(``kernel_foundation.KERNEL_RUNTIME_AUTHORIZED``) is a separate, closed decision.

R3 (direct-wheel dependency view, ADR-021): the payload is taken directly from the reviewed Wheelhouse R2
archive (``KERNEL_WHEELHOUSE_SHA256``), never from an installed site directory. The dependency manifest is
``kernel-deps-view/3`` (``dependency_manifest_problems``); the greenlet header must appear EXACTLY once
(verified bytes and exactly one matching wheel RECORD row) and never in the view.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import stat
import sys

# ----------------------------------------------------------------------------------- fixed data
APPROVED_INTERPRETER = "/usr/local/bin/python3.13"
APPROVED_PYTHON = (3, 13)
INTERPRETER_FLAGS = ("-I", "-S", "-B")          # every Python subprocess of the kernel-foundation mode

VIEW_SNAPSHOT = "/harness/snapshot"
VIEW_KERNEL_SRC = VIEW_SNAPSHOT + "/kernel_src"
VIEW_KERNEL_MANIFEST = VIEW_SNAPSHOT + "/kernel_snapshot_manifest.json"
VIEW_DEPS = VIEW_SNAPSHOT + "/kernel_deps"
VIEW_DEPS_MANIFEST = VIEW_SNAPSHOT + "/kernel_deps_manifest.json"
VIEW_LOCK = VIEW_SNAPSHOT + "/kernel_dependency_lock.json"   # exact lock bytes; checked against KERNEL_LOCK_SHA256
TEST_MANIFEST_REL = "tests/kernel/MANIFEST.json"

# --------------------------------------------- R2: fixed 12-distribution contract (candidate identity)
# The Architect candidate lock, shipped verbatim with the harness (relative to the package directory).
KERNEL_LOCK_REL = "kernel_lock/kernel-wheel-candidate-lock.json"
KERNEL_LOCK_SHA256 = "d8a6bce054159f47e41359a1951d7796171fb8354909be52fe2026a733cda355"
KERNEL_LOCK_CONTRACT = "orchestra-kernel-wheel-candidate-lock/1"
KERNEL_LOCK_STATUS = "REVIEWED_CANDIDATE_NOT_INSTALL_AUTHORIZATION"
KERNEL_WHEELHOUSE_SHA256 = "ee077a32f607a4f942e27c8a81fd4d3dc16e668aab5d49b6fabcb79f2a734aae"
KERNEL_PAYLOAD_COUNT = 1101          # wheel payload files, excluding each wheel RECORD and the greenlet header
KERNEL_PAYLOAD_TREE_SHA256 = "c0c002edb01e5ead95f66bdbf1228dbc8407123c13f2bd7cc6ef48d09e41bd40"  # tree_digest(payload)
DEPS_VIEW_CONTRACT = "kernel-deps-view/3"   # R3: direct-wheel construction
# name -> (version, wheel filename, wheel SHA-256). Identity of the reviewed candidate ONLY: it authorizes
# neither installation nor execution (see kernel_foundation.KERNEL_RUNTIME_AUTHORIZED).
KERNEL_WHEELS = {
    "SQLAlchemy": ("2.0.59", "sqlalchemy-2.0.59-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl",
                   "2575064cf25c0860d9a49cb29bc732f465c696782014a892f5778c5cca2d9dc4"),
    "psycopg": ("3.3.9", "psycopg-3.3.9-py3-none-any.whl",
                "d2d7d04a1ce6dab4f5b27316bea3b52585cafa2f2d631e5b09dd69823f5c26f6"),
    "alembic": ("1.20.1", "alembic-1.20.1-py3-none-any.whl",
                "9970712cfb81ea26c8658d378aaa5b8f6ff9146e5bb111d70497c164016cf598"),
    "Mako": ("1.4.3", "mako-1.4.3-py3-none-any.whl",
             "723296007c870bfd6b3f0c3230dba7198096e5269297ebf5e4eff9e7ffa39d4f"),
    "MarkupSafe": ("3.0.4", "markupsafe-3.0.4-cp313-cp313-manylinux2014_x86_64.manylinux_2_17_x86_64.manylinux_2_28_x86_64.whl",
                   "434139499bb20b502ed3baa1f169e618f924a97e7a777fea1a49446d80106cf6"),
    "typing_extensions": ("4.16.0", "typing_extensions-4.16.0-py3-none-any.whl",
                          "481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8"),
    "greenlet": ("3.5.6", "greenlet-3.5.6-cp313-cp313-manylinux_2_24_x86_64.manylinux_2_28_x86_64.whl",
                 "f98e8215e172f567ce80eeaed9107fb4d32b6c44f26983d9b8334658136a205a"),
    "pytest": ("9.1.1", "pytest-9.1.1-py3-none-any.whl",
               "37a86b45efb9a47a61a36449063e8e18d0cab3161329fc099eb21783169c4f0c"),
    "pluggy": ("1.6.0", "pluggy-1.6.0-py3-none-any.whl",
               "e920276dd6813095e9377c0bc5566d94c932c33b27a3e3945d8389c374dd4746"),
    "iniconfig": ("2.3.0", "iniconfig-2.3.0-py3-none-any.whl",
                  "f631c04d2c48c52b84d0d0549c99ff3859c98df65b3101406327ecc7d53fbf12"),
    "packaging": ("26.3", "packaging-26.3-py3-none-any.whl",
                  "d7193f7c8e4e93f444fde0262bf90af30e16fa0ad0ad44cb553c87339b23cd1c"),
    "Pygments": ("2.21.0", "pygments-2.21.0-py3-none-any.whl",
                 "2363c69b61c4a97c838da3b130dcd6468f4848992b21a82f2a63ec34377137d9"),
}
# Pinned candidate versions (no None any more). Populating them does NOT open the execution gate.
DEPENDENCY_PLAN = {name: w[0] for name, w in KERNEL_WHEELS.items()}
# Top-level importable names each distribution may place in the dependency view (besides its own
# ``*.dist-info``); equal to the lock's ``import_names``.
IMPORT_NAMES = {
    "SQLAlchemy": ("sqlalchemy",),
    "psycopg": ("psycopg",),
    "alembic": ("alembic",),
    "Mako": ("mako",),
    "MarkupSafe": ("markupsafe",),
    "typing_extensions": ("typing_extensions",),
    "greenlet": ("greenlet",),
    "pytest": ("pytest", "_pytest", "py"),
    "pluggy": ("pluggy",),
    "iniconfig": ("iniconfig",),
    "packaging": ("packaging",),
    "Pygments": ("pygments",),
}
# The ONLY non-payload wheel file of the whole contract (§7): verified in the reviewed wheel (bytes AND its
# exactly-one wheel RECORD row), never placed in the view, never importable.
GREENLET_HEADER = {"distribution": "greenlet", "version": "3.5.6",
                   "wheel_filename": KERNEL_WHEELS["greenlet"][1], "wheel_sha256": KERNEL_WHEELS["greenlet"][2],
                   "archive_path": "greenlet-3.5.6.data/headers/greenlet.h", "scheme": "headers",
                   "sha256": "b33e69611490a9e7603add80320c4b65d4e33bea9caff24cbe0884251f48009f", "size": 4755,
                   "record_row": "greenlet-3.5.6.data/headers/greenlet.h,sha256=sz5pYRSQqedgOt2AMgxLZdTjO-qcr_JMvgiEJR9IAJ8,4755"}
# R3 (ADR-021): the dependency view is built DIRECTLY from the reviewed Wheelhouse R2 archive. Ambient
# site-packages, installed distributions and installer RECORD files are no longer dependency sources.
KERNEL_WHEELHOUSE_NAME = "Orchestra_Empire_Kernel_Wheelhouse_R2.zip"
KERNEL_WHEELHOUSE_SIZE = 7946629
KERNEL_WHEELHOUSE_WHEEL_DIR = "orchestra-kernel-wheelhouse-r2/wheels/"
DEPS_SOURCE_TYPE = "direct-wheel"
# CPython 3.13 / Linux x86_64 / glibc >= 2.28 (runner: 2.39): the only wheel tags the contract accepts.
ALLOWED_WHEEL_TAGS = frozenset(("py3-none-any", "cp313-cp313-manylinux2014_x86_64", "cp313-cp313-manylinux_2_17_x86_64",
                                "cp313-cp313-manylinux_2_24_x86_64", "cp313-cp313-manylinux_2_28_x86_64"))
VIEW_FILE_MODE, VIEW_DIR_MODE = 0o444, 0o755
KERNEL_CONTRACT = {"lock_sha256": KERNEL_LOCK_SHA256, "wheels": KERNEL_WHEELS, "import_names": IMPORT_NAMES,
                   "payload_count": KERNEL_PAYLOAD_COUNT, "payload_tree_sha256": KERNEL_PAYLOAD_TREE_SHA256,
                   "header": GREENLET_HEADER, "wheelhouse_sha256": KERNEL_WHEELHOUSE_SHA256,
                   "wheelhouse_size": KERNEL_WHEELHOUSE_SIZE, "wheel_dir": KERNEL_WHEELHOUSE_WHEEL_DIR,
                   "wheelhouse_name": KERNEL_WHEELHOUSE_NAME, "view_owner": (0, 0)}
KERNEL_TOP_LEVEL = ("orchestra", "migrations", "tests")
STARTUP_HOOK_MODULES = ("site", "sitecustomize", "usercustomize")
MAX_FILE_BYTES = 16 << 20

DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK


class TrustError(RuntimeError):
    """A trust-boundary check failed; the caller must fail closed."""


def _noop(_event, _detail=None):
    return None


# ----------------------------------------------------------------------- descriptor-relative I/O
def split_rel(rel) -> list[str]:
    if type(rel) is not str or not rel or rel.startswith("/") or "\x00" in rel or "\\" in rel:
        raise TrustError(f"unsafe relative path {rel!r}")
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise TrustError(f"unsafe relative path {rel!r}")
    return parts


def _ident(st) -> tuple:
    return (st.st_dev, st.st_ino)


def _meta(st) -> tuple:
    return (st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_nlink, st.st_uid, st.st_gid)


def open_dir_path(abs_path: str) -> int:
    """Pin a canonical absolute directory: every component from ``/`` is opened relative to its parent
    with ``O_DIRECTORY|O_NOFOLLOW``; a symlink anywhere in the path is rejected."""
    if type(abs_path) is not str or not abs_path.startswith("/") or os.path.normpath(abs_path) != abs_path:
        raise TrustError(f"not a canonical absolute path: {abs_path!r}")
    cur = os.open("/", DIR_FLAGS)
    try:
        for comp in [p for p in abs_path.split("/") if p]:
            try:
                nxt = os.open(comp, DIR_FLAGS, dir_fd=cur)
            except OSError as exc:
                raise TrustError(f"cannot pin directory component {comp!r} of {abs_path!r}: {exc.strerror}") from None
            os.close(cur)
            cur = nxt
            if not stat.S_ISDIR(os.fstat(cur).st_mode):
                raise TrustError(f"{comp!r} is not a directory")
        return cur
    except BaseException:
        os.close(cur)
        raise


def read_file_at(root_fd: int, rel: str, *, max_bytes: int = MAX_FILE_BYTES, hook=_noop) -> tuple[bytes, os.stat_result]:
    """Read ``rel`` below the pinned ``root_fd`` without any path-based re-resolution.

    Rejects: symlinks in any component (``ELOOP``/``ENOTDIR`` from ``O_NOFOLLOW``), non-directory
    parents, non-regular final objects, files above ``max_bytes``, metadata that changed during the
    read, and any component that no longer resolves to the inode that was read (replacement)."""
    parts = split_rel(rel)
    opened: list[int] = []
    bindings: list[tuple] = []          # (parent_fd, name, (dev, ino), is_dir)
    try:
        cur = root_fd
        for comp in parts[:-1]:
            try:
                fd = os.open(comp, DIR_FLAGS, dir_fd=cur)
            except OSError as exc:
                raise TrustError(f"{rel}: intermediate component {comp!r} rejected ({exc.strerror})") from None
            opened.append(fd)
            st = os.fstat(fd)
            if not stat.S_ISDIR(st.st_mode):
                raise TrustError(f"{rel}: {comp!r} is not a directory")
            bindings.append((cur, comp, _ident(st), True))
            cur = fd
            hook("dir_opened", comp)
        hook("before_file_open", parts[-1])
        try:
            ffd = os.open(parts[-1], FILE_FLAGS, dir_fd=cur)
        except OSError as exc:
            raise TrustError(f"{rel}: final component rejected ({exc.strerror})") from None
        opened.append(ffd)
        st0 = os.fstat(ffd)
        if not stat.S_ISREG(st0.st_mode):
            raise TrustError(f"{rel}: not a regular file")
        if st0.st_size > max_bytes:
            raise TrustError(f"{rel}: larger than {max_bytes} bytes")
        bindings.append((cur, parts[-1], _ident(st0), False))
        hook("file_opened", parts[-1])
        chunks, total = [], 0
        while True:
            b = os.read(ffd, 1 << 20)
            if not b:
                break
            total += len(b)
            if total > max_bytes:
                raise TrustError(f"{rel}: grew beyond {max_bytes} bytes while reading")
            chunks.append(b)
            hook("read_chunk", total)
        data = b"".join(chunks)
        st1 = os.fstat(ffd)
        if _meta(st0) != _meta(st1) or len(data) != st0.st_size:
            raise TrustError(f"{rel}: modified while being read")
        hook("after_read", parts[-1])
        for parent, name, ident, is_dir in bindings:
            try:
                st = os.stat(name, dir_fd=parent, follow_symlinks=False)
            except OSError:
                raise TrustError(f"{rel}: component {name!r} disappeared during the read") from None
            if _ident(st) != ident or (stat.S_ISDIR(st.st_mode) != is_dir):
                raise TrustError(f"{rel}: component {name!r} was replaced during the read")
        return data, st0
    finally:
        for fd in reversed(opened):
            os.close(fd)


def list_tree(root_fd: int, *, skip_dirs=()) -> list[str]:
    """Every regular file below the pinned root (descriptor-relative walk; symlinks, devices, FIFOs and
    sockets are rejected, never followed)."""
    out: list[str] = []

    def walk(dfd: int, prefix: str):
        with os.scandir(dfd) as it:
            entries = sorted(it, key=lambda e: e.name)
        for e in entries:
            rel = f"{prefix}{e.name}"
            st = os.stat(e.name, dir_fd=dfd, follow_symlinks=False)
            if stat.S_ISLNK(st.st_mode):
                raise TrustError(f"symlink in tree: {rel}")
            if stat.S_ISDIR(st.st_mode):
                if e.name in skip_dirs:
                    continue
                sub = os.open(e.name, DIR_FLAGS, dir_fd=dfd)
                try:
                    if _ident(os.fstat(sub)) != _ident(st):
                        raise TrustError(f"directory replaced during walk: {rel}")
                    walk(sub, rel + "/")
                finally:
                    os.close(sub)
            elif stat.S_ISREG(st.st_mode):
                out.append(rel)
            else:
                raise TrustError(f"non-regular object in tree: {rel}")

    walk(root_fd, "")
    return out


def tree_digest(files: dict) -> str:
    return hashlib.sha256("".join(f"{k}\0{v['sha256']}\n" for k, v in sorted(files.items())).encode()).hexdigest()


def verify_tree(root_fd: int, files: dict, *, hook=_noop) -> dict:
    """Exact file set and per-file SHA-256 of a pinned tree against a manifest ``{rel: {sha256,...}}``.
    Returns ``{rel: bytes}`` of the verified content (callers consume these bytes, never re-read)."""
    present = set(list_tree(root_fd))
    if present != set(files):
        raise TrustError(f"tree differs from manifest: extra={sorted(present - set(files))[:5]} "
                         f"missing={sorted(set(files) - present)[:5]}")
    content = {}
    for rel in sorted(files):
        data, _st = read_file_at(root_fd, rel, hook=hook)
        if hashlib.sha256(data).hexdigest() != files[rel].get("sha256"):
            raise TrustError(f"hash differs: {rel}")
        content[rel] = data
    return content


class DestTree:
    """Exclusive, descriptor-relative writer for a freshly created, empty, owned destination directory.
    Directories are created with ``mkdirat`` and re-opened ``O_NOFOLLOW``; a pre-existing entry that was
    not created by this writer (e.g. an injected symlink or directory) is rejected."""

    def __init__(self, dest_abs: str, *, owner=(0, 0)):
        self.owner = owner
        self.fd = open_dir_path(dest_abs)
        st = os.fstat(self.fd)
        if (st.st_uid, st.st_gid) != tuple(owner) or st.st_mode & 0o022:
            os.close(self.fd)
            raise TrustError("destination not owned by the expected identity or group/other-writable")
        if os.listdir(self.fd):
            os.close(self.fd)
            raise TrustError("destination is not empty")
        self.created = {_ident(st)}
        self._dirs: dict[tuple, int] = {(): self.fd}

    def _dir(self, parts: tuple) -> int:
        if parts in self._dirs:
            return self._dirs[parts]
        parent = self._dir(parts[:-1])
        made = False
        try:
            os.mkdir(parts[-1], 0o700, dir_fd=parent)
            made = True
        except FileExistsError:
            pass
        try:
            fd = os.open(parts[-1], DIR_FLAGS, dir_fd=parent)
        except OSError as exc:
            raise TrustError(f"destination component {'/'.join(parts)!r} rejected ({exc.strerror})") from None
        st = os.fstat(fd)
        if made:
            os.fchown(fd, *self.owner)
            os.fchmod(fd, 0o755)
            self.created.add(_ident(st))
        elif _ident(st) not in self.created:
            os.close(fd)
            raise TrustError(f"destination component {'/'.join(parts)!r} was not created by this writer")
        self._dirs[parts] = fd
        return fd

    def write(self, rel: str, data: bytes, mode: int = 0o444) -> None:
        parts = split_rel(rel)
        parent = self._dir(tuple(parts[:-1]))
        try:
            fd = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=parent)
        except OSError as exc:
            raise TrustError(f"destination file {rel!r} rejected ({exc.strerror})") from None
        try:
            view = memoryview(data)
            while view:
                n = os.write(fd, view)
                view = view[n:]
            os.fchown(fd, *self.owner)
            os.fchmod(fd, mode)
        finally:
            os.close(fd)

    def close(self) -> None:
        for fd in set(self._dirs.values()):
            os.close(fd)
        self._dirs = {}


# ------------------------------------------------------------------------- dependency view (F02)
def norm_dist(name: str) -> str:
    return name.lower().replace("-", "_").replace(".", "_")


def record_b64(sha_hex: str) -> str:
    """``sha256=<urlsafe-b64>`` form of a hex SHA-256 (the wheel RECORD encoding)."""
    return "sha256=" + base64.urlsafe_b64encode(bytes.fromhex(sha_hex)).rstrip(b"=").decode()


def metadata_name_version(text: str) -> tuple:
    name = ver = None
    for line in text.splitlines():
        if not line.strip():
            break                       # end of headers
        if line.startswith("Name: ") and name is None:
            name = line[6:].strip()
        elif line.startswith("Version: ") and ver is None:
            ver = line[9:].strip()
    return name, ver


def is_startup_hook(rel: str) -> bool:
    base = rel.rsplit("/", 1)[-1]
    return base.endswith(".pth") or base in ("sitecustomize.py", "usercustomize.py")


def _module_of(first: str) -> str:
    return first[:-3] if first.endswith(".py") else first.split(".")[0] if first.endswith(".so") else first


def top_level_violations(top_levels: dict, *, plan=DEPENDENCY_PLAN, import_names=IMPORT_NAMES,
                         stdlib=frozenset(sys.stdlib_module_names)) -> list[str]:
    """``top_levels``: {name_in_view: owning_distribution}. Each must be an approved import name of its
    distribution (or that distribution's dist-info), unique, and must not collide with the Kernel's own
    top-level names or the standard library. ``*.data`` directories are never allowed in the view (R2:
    no general ``.data`` exemption; the single greenlet header is excluded before the view is built)."""
    out = []
    for name, dist in sorted(top_levels.items()):
        mod = _module_of(name)
        if name.endswith(".data"):
            out.append(f"{name}: .data directories are never allowed in the view")
            continue
        if name.endswith(".dist-info"):
            if norm_dist(name.split("-")[0]) != norm_dist(dist):
                out.append(f"{name}: dist-info of another distribution")
            continue
        if name.endswith(".pth") or mod in STARTUP_HOOK_MODULES:
            out.append(f"{name}: startup hook files are never allowed in the view")
            continue
        if dist not in plan or mod not in import_names.get(dist, ()):
            out.append(f"{name}: not an approved import name of {dist}")
        if mod in KERNEL_TOP_LEVEL:
            out.append(f"{name}: collides with a Kernel top-level name")
        if mod in stdlib:
            out.append(f"{name}: shadows a standard-library module")
    return out


# ------------------------------------------------------------- R2: fixed lock (wheel-to-runtime binding)
HEX64 = re.compile(r"^[0-9a-f]{64}$")
LOCK_KEYS = frozenset(("contract", "distributions", "status", "target", "wheelhouse_sha256"))
LOCK_DIST_KEYS = frozenset(("excluded_data_files", "import_names", "payload_files", "provenance_available",
                            "provenance_cryptographically_verified", "version", "wheel_filename", "wheel_record_path",
                            "wheel_record_sha256", "wheel_sha256", "wheel_size"))
# kernel-deps-view/3 (R3, direct-wheel). Source archive identity, content identity and destination mode
# are separate fields: archive member permissions are never presented as installed file modes.
MANIFEST_KEYS = frozenset(("contract", "ok", "problems", "source", "lock", "interpreter", "view", "distributions",
                           "top_level", "count", "tree_sha256", "expected_tree_sha256"))
SOURCE_KEYS = frozenset(("type", "wheelhouse_name", "wheelhouse_sha256", "wheelhouse_size", "wheel_dir", "input_dir"))
VIEW_KEYS = frozenset(("root", "file_mode", "dir_mode", "owner", "verified_after_write"))
DIST_KEYS = frozenset(("version", "wheel_filename", "wheel_member", "wheel_sha256", "wheel_size", "wheel_record_sha256",
                       "record_rows", "dist_info", "import_names", "payload", "excluded"))
PAYLOAD_KEYS = frozenset(("sha256", "size"))
HEADER_KEYS = frozenset(("category", "path", "scheme", "sha256", "size", "record_row", "record_row_count", "in_view"))


def _pairs_no_dupes(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise ValueError(f"duplicate key {k!r}")
        d[k] = v
    return d


def _nonneg_int(v) -> bool:
    return type(v) is int and v >= 0


def lock_dist_info(entry: dict) -> str:
    return str(entry.get("wheel_record_path", "")).rsplit("/", 1)[0]


def lock_payload(lock: dict) -> dict:
    """{rel: {"sha256", "size"}} of every payload file of every distribution (the view, exactly)."""
    return {rel: e for d in lock["distributions"].values() for rel, e in d["payload_files"].items()}


def data_path_authorized(dist: str, version: str, rel: str, *, header=GREENLET_HEADER) -> bool:
    """The ONLY ``.data`` path of the contract: the reviewed greenlet header. Everything else is rejected."""
    return (dist, version, rel) == (header["distribution"], header["version"], header["archive_path"])


def lock_problems(lock, *, contract=KERNEL_CONTRACT) -> list[str]:
    """Structural and identity checks of a parsed lock against the constants embedded in this module."""
    if type(lock) is not dict:
        return ["lock is not a JSON object"]
    out = []
    if set(lock) != LOCK_KEYS:
        out.append("lock has unexpected or missing top-level keys")
    if lock.get("contract") != KERNEL_LOCK_CONTRACT:
        out.append("lock of another contract")
    if lock.get("status") != KERNEL_LOCK_STATUS:
        out.append("lock status is not the reviewed-candidate status")
    if lock.get("wheelhouse_sha256") != contract["wheelhouse_sha256"]:
        out.append("lock names another wheelhouse")
    target = lock.get("target") if type(lock.get("target")) is dict else {}
    if target.get("interpreter") != APPROVED_INTERPRETER or target.get("platform") != "Linux x86_64":
        out.append("lock targets another interpreter or platform")
    dists = lock.get("distributions")
    wheels, names, header = contract["wheels"], contract["import_names"], contract["header"]
    if type(dists) is not dict or set(dists) != set(wheels):
        return out + ["lock distribution set differs from the fixed contract"]
    payload_all: dict = {}
    for name, d in sorted(dists.items()):
        if type(d) is not dict or set(d) != LOCK_DIST_KEYS:
            out.append(f"{name}: lock entry malformed")
            continue
        ver, fname, wsha = wheels[name]
        if (d["version"], d["wheel_filename"], d["wheel_sha256"]) != (ver, fname, wsha):
            out.append(f"{name}: lock identity differs from the fixed contract (version/wheel/SHA-256)")
        if type(d["import_names"]) is not list or sorted(d["import_names"]) != sorted(names[name]):
            out.append(f"{name}: lock import names differ from the fixed contract")
        di = lock_dist_info(d)
        if d["wheel_record_path"] != f"{di}/RECORD" or di != f"{norm_dist(name)}-{ver}.dist-info":
            out.append(f"{name}: lock RECORD path is not the distribution's dist-info RECORD")
        if not HEX64.match(str(d["wheel_record_sha256"])) or not _nonneg_int(d["wheel_size"]):
            out.append(f"{name}: lock wheel RECORD hash or wheel size malformed")
        payload = d["payload_files"]
        if type(payload) is not dict or not payload:
            out.append(f"{name}: lock payload malformed")
            continue
        for rel, e in payload.items():
            try:
                parts = split_rel(rel)
            except TrustError:
                out.append(f"{name}: unsafe payload path {rel!r}")
                continue
            if type(e) is not dict or set(e) != {"sha256", "size"} or not HEX64.match(str(e.get("sha256"))) \
                    or not _nonneg_int(e.get("size")):
                out.append(f"{name}: payload entry {rel} malformed")
                continue
            first = parts[0]
            if first != di and (first.endswith((".data", ".dist-info")) or _module_of(first) not in names[name]):
                out.append(f"{name}: payload path {rel} outside the distribution's import names")
            if is_startup_hook(rel) or "__pycache__" in parts or rel.endswith(".pyc") or rel == d["wheel_record_path"]:
                out.append(f"{name}: payload path {rel} is a startup hook, bytecode or the wheel RECORD")
            if rel in payload_all:
                out.append(f"{rel}: listed by two distributions")
            payload_all[rel] = e
        want_excluded = ({header["archive_path"]: {"sha256": header["sha256"], "size": header["size"]}}
                         if (name, ver) == (header["distribution"], header["version"]) else {})
        if d["excluded_data_files"] != want_excluded:
            out.append(f"{name}: lock exclusions differ from the single fixed greenlet header exception")
    if len(payload_all) != contract["payload_count"]:
        out.append(f"lock lists {len(payload_all)} payload files, the contract fixes {contract['payload_count']}")
    if tree_digest(payload_all) != contract["payload_tree_sha256"]:
        out.append("lock payload tree digest differs from the fixed contract")
    return out


def load_kernel_lock(data: bytes, *, contract=KERNEL_CONTRACT) -> dict:
    """Accept ONLY the exact lock bytes fixed by ``contract['lock_sha256']``; parse (duplicate keys
    rejected) and re-check them against the embedded constants. Raises ``TrustError``."""
    if type(data) is not bytes or hashlib.sha256(data).hexdigest() != contract["lock_sha256"]:
        raise TrustError("dependency lock bytes differ from the fixed lock identity")
    try:
        lock = json.loads(data, object_pairs_hook=_pairs_no_dupes)
    except ValueError as exc:
        raise TrustError(f"dependency lock is not valid JSON: {exc}") from None
    bad = lock_problems(lock, contract=contract)
    if bad:
        raise TrustError("dependency lock contradicts the fixed contract: " + "; ".join(bad[:5]))
    return lock


def header_record_problems(name: str, lock_entry: dict, excluded, *, contract=KERNEL_CONTRACT) -> list[str]:
    """R3 (F02): EXACTLY one header exclusion for the fixed greenlet identity, zero for every other
    distribution; every field must equal the fixed contract (path, scheme, SHA-256, size, the exact wheel
    RECORD row, a RECORD row count of exactly 1, never in the view)."""
    h = contract["header"]
    is_header_dist = (name, lock_entry.get("version")) == (h["distribution"], h["version"])
    if type(excluded) is not list:
        return [f"{name}: excluded list malformed"]
    if len(excluded) != (1 if is_header_dist else 0):
        return [f"{name}: {len(excluded)} header exclusion(s); exactly {1 if is_header_dist else 0} required"]
    out = []
    for x in excluded:
        if type(x) is not dict or set(x) != HEADER_KEYS:
            out.append(f"{name}: header exclusion malformed (unexpected or missing keys)")
            continue
        want = {"category": "excluded_data", "path": h["archive_path"], "scheme": h["scheme"], "sha256": h["sha256"],
                "size": h["size"], "record_row": h["record_row"], "record_row_count": 1, "in_view": False}
        if any(type(x[k]) is not type(v) or x[k] != v for k, v in want.items()):
            out.append(f"{name}: header exclusion differs from the fixed greenlet header contract")
    return out


def _mode_str(mode: int) -> str:
    return format(mode, "04o")


def dependency_manifest_problems(manifest, lock: dict, *, contract=KERNEL_CONTRACT) -> list[str]:
    """Check a ``kernel-deps-view/3`` manifest against the FIXED lock and contract (never against itself):
    direct-wheel source with the fixed wheelhouse identity, exact distribution set, wheel identities and
    original RECORD identities from the lock, exact payload inventory (lock SHA-256 and size), exact header
    cardinality, payload count, tree digest, view location and destination modes, strict types and keys."""
    if type(manifest) is not dict:
        return ["dependency manifest is not an object"]
    out = []
    if set(manifest) != MANIFEST_KEYS:
        out.append("dependency manifest has unexpected or missing keys")
    if manifest.get("contract") != DEPS_VIEW_CONTRACT:
        out.append("dependency manifest of another contract")
    if manifest.get("ok") is not True or manifest.get("problems") != []:
        out.append("dependency manifest not ok")
    src = manifest.get("source")
    want_src = {"type": DEPS_SOURCE_TYPE, "wheelhouse_name": contract["wheelhouse_name"],
                "wheelhouse_sha256": contract["wheelhouse_sha256"], "wheelhouse_size": contract["wheelhouse_size"],
                "wheel_dir": contract["wheel_dir"]}
    if (type(src) is not dict or set(src) != SOURCE_KEYS or any(src.get(k) != v for k, v in want_src.items())
            or type(src.get("wheelhouse_size")) is not int or type(src.get("input_dir")) is not str
            or not str(src.get("input_dir")).startswith("/")):
        out.append("dependency source is not the fixed direct-wheel wheelhouse")
    want_lock = {"contract": KERNEL_LOCK_CONTRACT, "sha256": contract["lock_sha256"], "status": KERNEL_LOCK_STATUS,
                 "wheelhouse_sha256": contract["wheelhouse_sha256"], "path": KERNEL_LOCK_REL}
    if manifest.get("lock") != want_lock or lock.get("wheelhouse_sha256") != contract["wheelhouse_sha256"]:
        out.append("dependency manifest is not bound to the fixed lock identity")
    view = manifest.get("view")
    if (type(view) is not dict or set(view) != VIEW_KEYS or view.get("root") != VIEW_DEPS
            or view.get("file_mode") != _mode_str(VIEW_FILE_MODE) or view.get("dir_mode") != _mode_str(VIEW_DIR_MODE)
            or view.get("owner") != list(contract["view_owner"]) or view.get("verified_after_write") is not True):
        out.append("dependency view location, ownership or modes differ from the contract")
    interp = manifest.get("interpreter") if type(manifest.get("interpreter")) is dict else {}
    if (set(interp) != {"path", "realpath", "sha256", "flags"} or interp.get("flags") != list(INTERPRETER_FLAGS)
            or not HEX64.match(str(interp.get("sha256"))) or interp.get("path") != APPROVED_INTERPRETER):
        out.append("interpreter record malformed or without -I -S -B")
    dists = manifest.get("distributions")
    if type(dists) is not dict or set(dists) != set(lock["distributions"]):
        return out + ["dependency manifest does not list exactly the locked distributions"]
    files: dict = {}
    for name, le in sorted(lock["distributions"].items()):
        d = dists[name]
        if type(d) is not dict or set(d) != DIST_KEYS:
            out.append(f"{name}: manifest entry malformed (unexpected or missing keys)")
            continue
        want = {"version": le["version"], "wheel_filename": le["wheel_filename"],
                "wheel_member": contract["wheel_dir"] + le["wheel_filename"], "wheel_sha256": le["wheel_sha256"],
                "wheel_size": le["wheel_size"], "wheel_record_sha256": le["wheel_record_sha256"],
                "dist_info": lock_dist_info(le), "import_names": sorted(contract["import_names"][name]),
                "record_rows": len(le["payload_files"]) + len(le["excluded_data_files"]) + 1}
        if any(type(d[k]) is not type(v) or d[k] != v for k, v in want.items()):
            out.append(f"{name}: wheel identity, RECORD identity or import names differ from the lock")
        payload = d["payload"]
        if type(payload) is not dict or set(payload) != set(le["payload_files"]):
            have = set(payload) if type(payload) is dict else set()
            out.append(f"{name}: payload set differs from the lock (missing={sorted(set(le['payload_files']) - have)[:3]} "
                       f"extra={sorted(have - set(le['payload_files']))[:3]})")
            continue
        wrong = [rel for rel, e in sorted(payload.items())
                 if type(e) is not dict or set(e) != PAYLOAD_KEYS or type(e["sha256"]) is not str
                 or type(e["size"]) is not int or e != le["payload_files"][rel]]
        if wrong:
            out.append(f"{name}: {len(wrong)} payload file(s) differ from the lock (e.g. {wrong[:3]})")
        files.update(le["payload_files"])
        out.extend(header_record_problems(name, le, d["excluded"], contract=contract))
    if manifest.get("count") != contract["payload_count"] or len(files) != contract["payload_count"]:
        out.append("dependency view payload count differs from the fixed contract")
    if not (tree_digest(files) == manifest.get("tree_sha256") == manifest.get("expected_tree_sha256")
            == contract["payload_tree_sha256"]):
        out.append("dependency view tree digest differs from the fixed contract")
    top: dict = {}
    for name, le in lock["distributions"].items():
        for rel in le["payload_files"]:
            if top.setdefault(rel.split("/")[0], name) != name:
                out.append(f"{rel.split('/')[0]}: top-level shared by two distributions")
    if manifest.get("top_level") != dict(sorted(top.items())):
        out.append("dependency manifest top-level map differs from the lock payload")
    out.extend(top_level_violations(top, plan=contract["wheels"], import_names=contract["import_names"]))
    return out


def view_mode_problems(view_fd: int, files) -> list[str]:
    """Destination modes of the completed view: payload files regular ``0444``, directories ``0755``,
    nothing group/other-writable (checked descriptor-relatively, symlinks never followed)."""
    out, dirs = [], set()
    for rel in files:
        st = os.stat(rel, dir_fd=view_fd, follow_symlinks=False)
        if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) != VIEW_FILE_MODE:
            out.append(f"{rel}: destination mode {oct(stat.S_IMODE(st.st_mode))}, expected {oct(VIEW_FILE_MODE)}")
        parts = rel.split("/")
        dirs.update("/".join(parts[:i]) for i in range(1, len(parts)))
    for d in sorted(dirs):
        st = os.stat(d, dir_fd=view_fd, follow_symlinks=False)
        if not stat.S_ISDIR(st.st_mode) or stat.S_IMODE(st.st_mode) != VIEW_DIR_MODE:
            out.append(f"{d}/: destination mode {oct(stat.S_IMODE(st.st_mode))}, expected {oct(VIEW_DIR_MODE)}")
    return out


def view_mount_problems(view_fd: int, snapshot_fd: int) -> list[str]:
    """Probe-side: the dependency view lies on the read-only snapshot mount (same device, ``ST_RDONLY``).
    Mount flags are never changed here; a conflict is reported, never worked around."""
    out = []
    if not os.fstatvfs(view_fd).f_flag & os.ST_RDONLY:
        out.append("dependency view is not on a read-only mount")
    if os.fstat(view_fd).st_dev != os.fstat(snapshot_fd).st_dev:
        out.append("dependency view is not on the snapshot mount")
    return out


def verify_dependency_view(view_fd: int, manifest: dict, lock: dict, *, contract=KERNEL_CONTRACT, hook=_noop) -> dict:
    """Probe-side verification (R3): the manifest is checked against the FIXED lock, then the view on disk
    must hold exactly the lock payload paths with the lock's SHA-256 and size and the contract's destination
    modes (the manifest is never the reference; no greenlet header, no wheel RECORD). Returns
    ``{"tree_sha256", "import_names", "lock_sha256", "wheelhouse_sha256"}``; raises ``TrustError``."""
    bad = dependency_manifest_problems(manifest, lock, contract=contract)
    if bad:
        raise TrustError("; ".join(bad[:5]))
    expected = lock_payload(lock)
    content = verify_tree(view_fd, expected, hook=hook)
    for rel, e in expected.items():
        if len(content[rel]) != e["size"]:
            raise TrustError(f"size differs: {rel}")
    modes = view_mode_problems(view_fd, expected)
    if modes:
        raise TrustError("; ".join(modes[:5]))
    for name, le in lock["distributions"].items():
        mname, mver = metadata_name_version(content[f"{lock_dist_info(le)}/METADATA"].decode("utf-8", "replace"))
        if norm_dist(mname or "") != norm_dist(name) or mver != le["version"]:
            raise TrustError(f"{name}: METADATA says {mname} {mver}")
    tree = tree_digest(expected)
    if tree != contract["payload_tree_sha256"]:
        raise TrustError("dependency view tree digest differs from the fixed contract")
    return {"tree_sha256": tree, "lock_sha256": contract["lock_sha256"], "wheelhouse_sha256": contract["wheelhouse_sha256"],
            "import_names": sorted({n for d in lock["distributions"] for n in contract["import_names"][d]})}


# --------------------------------------------------------------------------- startup contract (F02)
def stdlib_dirs(base_prefix: str, version: tuple) -> set:
    v = f"{version[0]}.{version[1]}"
    return {f"{base_prefix}/lib/python{version[0]}{version[1]}.zip", f"{base_prefix}/lib/python{v}",
            f"{base_prefix}/lib/python{v}/lib-dynload"}


def startup_violations(*, flags, path, modules, dont_write_bytecode, executable, version, base_prefix,
                       expected_interpreter=APPROVED_INTERPRETER, argv=None) -> list[str]:
    """Checked as the FIRST action of the probe (pure function of the values passed in)."""
    out = []
    if getattr(flags, "isolated", 0) != 1:
        out.append("sys.flags.isolated != 1")
    if getattr(flags, "no_site", 0) != 1:
        out.append("sys.flags.no_site != 1")
    if dont_write_bytecode is not True:
        out.append("sys.dont_write_bytecode is not True")
    if tuple(version[:2]) != APPROVED_PYTHON:
        out.append(f"interpreter version {tuple(version[:2])} is not {APPROVED_PYTHON}")
    if os.path.realpath(executable or "") != os.path.realpath(expected_interpreter):
        out.append("interpreter is not the approved interpreter")
    for m in STARTUP_HOOK_MODULES:
        if m in modules:
            out.append(f"startup module {m!r} was imported")
    allowed = stdlib_dirs(base_prefix, version)
    for p in path:
        if p not in allowed:
            out.append(f"unexpected sys.path entry {p!r}")
        if "site-packages" in p or "dist-packages" in p:
            out.append(f"site directory on sys.path: {p!r}")
    if argv is not None and len(argv) != 1:
        out.append("the probe accepts no arguments")
    return out


def module_location_violations(modules: dict, allowed_roots: tuple) -> list[str]:
    """Post-hoc: every loaded module with a file (or namespace path) lives under an allowed root."""
    out = []
    roots = tuple(r.rstrip("/") + "/" for r in allowed_roots)
    for name, mod in sorted(modules.items()):
        if mod is None:
            continue
        f = getattr(mod, "__file__", None)
        locs = [f] if f else list(getattr(mod, "__path__", None) or [])
        for loc in locs:
            if isinstance(loc, str) and not loc.startswith(roots):
                out.append(f"{name}: loaded from {loc!r}")
    return out


class ImportGate:
    """``sys.meta_path[0]`` finder. Phase ``locked``: only standard-library / built-in top-level names.
    Phase ``ready`` (set only after the snapshot AND the dependency view verified): additionally the
    approved distribution import names and the Kernel/test names. Everything else raises
    ``ModuleNotFoundError`` before any finder can locate (and execute) it."""

    def __init__(self, stdlib=None):
        self.stdlib = frozenset(stdlib if stdlib is not None else
                                set(sys.stdlib_module_names) | set(sys.builtin_module_names) | {"__main__"})
        self.extra: frozenset = frozenset()
        self.phase = "locked"
        self.denied: list[str] = []
        # R3 (0.5.6): the single trusted CPython platform-data module (see trust_platform_data)
        self.platform_name = None
        self.platform_loader = None
        self.platform_record = None

    def trust_platform_data(self, ref: dict, **kw) -> dict:
        return _gate_trust_platform_data(self, ref, **kw)

    def open(self, names) -> None:
        self.extra = frozenset(names)
        self.phase = "ready"

    def allowed(self, fullname: str) -> bool:
        top = fullname.partition(".")[0]
        return top in self.stdlib or (self.phase == "ready" and top in self.extra)

    def find_spec(self, fullname, path=None, target=None):
        if self.platform_loader is not None and fullname == self.platform_name:
            return _platform_spec(self.platform_loader)
        if self.allowed(fullname):
            return None
        self.denied.append(fullname)
        raise ModuleNotFoundError(f"import of {fullname!r} denied by the kernel bootstrap gate (phase {self.phase})",
                                  name=fullname)

    def invalidate_caches(self):
        return None


def load_json_verified(data: bytes, expected_sha: str):
    if hashlib.sha256(data).hexdigest() != expected_sha:
        raise TrustError("JSON content differs from its recorded hash")
    return json.loads(data)


# ============================================================================ R2: pinned trust references
# Stage 01B-2B-R2 (harness 0.5.5). Pure-data reference files shipped next to this module. They are READ (never
# imported), size-bounded, opened O_NOFOLLOW, checked against the SHA-256 pinned below and parsed literal by
# literal (``ast.literal_eval``): a missing, altered, symlinked or ambiguous reference is a controlled TrustError.
KERNEL_TRUST_REFERENCE_FILE = "kernel_trust_reference.py"
KERNEL_TRUST_REFERENCE_SHA256 = "d36f49637a2e1674ab3141234381c2552cf4fbf0322d35bd238b18e34038c1cc"
# R3 (0.5.6): the R2 reference stays byte-identical under a historical name, for 0.5.5 receipts only.
KERNEL_TRUST_REFERENCE_R2_FILE = "kernel_trust_reference_r2.py"
KERNEL_TRUST_REFERENCE_R2_SHA256 = "555c2beb1c9613b569535e1db959c4a0ac9714b5b70c9e736a88c2466878c30d"
RUNNER_TRUST_REFERENCE_FILE = "runner_trust_reference.py"
RUNNER_TRUST_REFERENCE_SHA256 = "ce5bd910cb67317ceee6bb2c313faa578aab9deb5ab3f5de8e01c27e54c46f66"
TRUST_REFERENCE_MAX_BYTES = 1 << 20
_REF_DIR = os.path.dirname(os.path.abspath(__file__))


def strict_json(data):
    """JSON with duplicate keys rejected at every nesting level (acceptance-critical boundaries)."""
    if isinstance(data, (bytes, bytearray)):
        data = bytes(data).decode("utf-8")
    return json.loads(data, object_pairs_hook=_pairs_no_dupes)


def parse_pinned_data(data: bytes, expected_sha: str, names: tuple) -> dict:
    """``data`` must hash to ``expected_sha`` and be a module of one docstring plus ``NAME = <literal>`` statements
    defining exactly ``names`` (each once)."""
    import ast
    if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
        raise TrustError("trust reference digest is not pinned")
    if hashlib.sha256(data).hexdigest() != expected_sha:
        raise TrustError("trust reference bytes differ from the pinned SHA-256")
    try:
        tree = ast.parse(data.decode("utf-8"))
    except (SyntaxError, UnicodeDecodeError, ValueError):
        raise TrustError("trust reference is not parseable") from None
    out = {}
    for i, node in enumerate(tree.body):
        if i == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            continue
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)):
            raise TrustError("trust reference contains a statement other than a literal assignment")
        name = node.targets[0].id
        if name in out:
            raise TrustError(f"trust reference assigns {name} twice")
        try:
            out[name] = ast.literal_eval(node.value)
        except ValueError:
            raise TrustError(f"trust reference value {name} is not a literal") from None
    if set(out) != set(names):
        raise TrustError(f"trust reference names differ (missing {sorted(set(names) - set(out))}, "
                         f"unexpected {sorted(set(out) - set(names))})")
    return out


def read_pinned_file(path: str) -> bytes:
    """Controlled read: O_NOFOLLOW, regular file, bounded size."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise TrustError(f"trust reference unavailable ({type(exc).__name__})") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > TRUST_REFERENCE_MAX_BYTES:
            raise TrustError("trust reference is not a bounded regular file")
        chunks, left = [], TRUST_REFERENCE_MAX_BYTES + 1
        while left > 0:
            b = os.read(fd, min(65536, left))
            if not b:
                break
            chunks.append(b)
            left -= len(b)
        data = b"".join(chunks)
        if len(data) > TRUST_REFERENCE_MAX_BYTES:
            raise TrustError("trust reference exceeds its size bound")
        return data
    finally:
        os.close(fd)


KERNEL_REFERENCE_NAMES = ("KERNEL_REFERENCE_CONTRACT", "KERNEL_TEST_MANIFEST_REL", "KERNEL_TEST_MANIFEST_SHA256",
                          "KERNEL_TEST_MANIFEST_SIZE", "KERNEL_TEST_COUNT", "KERNEL_TEST_NODEIDS",
                          "KERNEL_LIVE_IDENTITY_TEST", "KERNEL_SNAPSHOT_TREE_SHA256", "KERNEL_SNAPSHOT_FILES")
RUNNER_REFERENCE_NAMES = ("RUNNER_REFERENCE_CONTRACT", "LIBPQ_PATH", "LIBPQ_SONAME_LINK", "LIBPQ_SHA256", "LIBPQ_SIZE",
                          "LIBPQ_DEV_MAJOR_MINOR", "LIBPQ_INODE", "LIBPQ_VERSION_NUM", "LIBPQ_PACKAGE",
                          "PSYCOPG_VERSION", "PSYCOPG_PQ_IMPL")


def kernel_trust_reference(ref_dir: str = _REF_DIR, *, historical_r2: bool = False) -> dict:
    """Current (0.5.6) reference by default; ``historical_r2`` selects the R2 (0.5.5) reference, which is kept only to
    re-verify historical 0.5.5 receipts and is never valid for fresh qualification."""
    fname, digest = ((KERNEL_TRUST_REFERENCE_R2_FILE, KERNEL_TRUST_REFERENCE_R2_SHA256) if historical_r2
                     else (KERNEL_TRUST_REFERENCE_FILE, KERNEL_TRUST_REFERENCE_SHA256))
    ref = parse_pinned_data(read_pinned_file(os.path.join(ref_dir, fname)), digest, KERNEL_REFERENCE_NAMES)
    ids, files = ref["KERNEL_TEST_NODEIDS"], ref["KERNEL_SNAPSHOT_FILES"]
    if (ref["KERNEL_REFERENCE_CONTRACT"] != "kernel-trust-reference/1" or type(ref["KERNEL_TEST_COUNT"]) is not int
            or not isinstance(ids, list) or len(ids) != ref["KERNEL_TEST_COUNT"] or len(set(ids)) != len(ids)
            or not all(isinstance(i, str) and i.startswith("tests/kernel/test_f") and "::test_" in i for i in ids)
            or ref["KERNEL_LIVE_IDENTITY_TEST"] not in ids or not isinstance(files, dict)
            or ref["KERNEL_TEST_MANIFEST_REL"] not in files
            or files[ref["KERNEL_TEST_MANIFEST_REL"]].get("sha256") != ref["KERNEL_TEST_MANIFEST_SHA256"]
            or tree_digest(files) != ref["KERNEL_SNAPSHOT_TREE_SHA256"]):
        raise TrustError("kernel trust reference is internally inconsistent")
    return ref


def runner_trust_reference(ref_dir: str = _REF_DIR) -> dict:
    ref = parse_pinned_data(read_pinned_file(os.path.join(ref_dir, RUNNER_TRUST_REFERENCE_FILE)),
                            RUNNER_TRUST_REFERENCE_SHA256, RUNNER_REFERENCE_NAMES)
    if ref["RUNNER_REFERENCE_CONTRACT"] != "runner-trust-reference/1" or type(ref["LIBPQ_VERSION_NUM"]) is not int:
        raise TrustError("runner trust reference is malformed")
    return ref


def test_manifest_problems(raw: bytes, ref: dict) -> list:
    """The Kernel test manifest bytes must be EXACTLY the trusted 68-ID manifest (digest AND parsed structure)."""
    out = []
    if hashlib.sha256(raw).hexdigest() != ref["KERNEL_TEST_MANIFEST_SHA256"] or len(raw) != ref["KERNEL_TEST_MANIFEST_SIZE"]:
        out.append("test manifest bytes differ from the trusted reference")
    try:
        man = strict_json(raw)
    except (ValueError, UnicodeDecodeError):
        return out + ["test manifest is not strict JSON"]
    tests = man.get("tests") if isinstance(man, dict) else None
    if not isinstance(tests, list) or [t.get("nodeid") if isinstance(t, dict) else None for t in tests] != ref["KERNEL_TEST_NODEIDS"]:
        out.append("test manifest node IDs differ from the trusted reference")
    elif type(man.get("count")) is not int or man["count"] != ref["KERNEL_TEST_COUNT"]:
        out.append("test manifest count differs from the trusted reference")
    elif not all(t.get("critical") is True and t.get("expected") == "passed" for t in tests):
        out.append("test manifest expectations differ")
    return out


def snapshot_reference_problems(files, ref: dict) -> list:
    """Snapshot manifest entries must equal the trusted reference (path set, SHA-256, size, source mode)."""
    if not isinstance(files, dict):
        return ["snapshot manifest files missing"]
    want = ref["KERNEL_SNAPSHOT_FILES"]
    out = []
    if set(files) != set(want):
        out.append(f"snapshot path set differs (missing {sorted(set(want) - set(files))[:3]}, "
                   f"unexpected {sorted(set(files) - set(want))[:3]})")
    for rel in sorted(set(files) & set(want)):
        f = files[rel]
        if not isinstance(f, dict) or f.get("sha256") != want[rel]["sha256"] or f.get("size") != want[rel]["size"] \
                or type(f.get("size")) is not int or f.get("source_mode") != want[rel]["source_mode"]:
            out.append(f"snapshot entry {rel} differs from the trusted reference")
    return out



# ============================================================================ R3: trusted CPython platform data
# Stage 01B-2B-R3 (harness 0.5.6, DEF-R2-01). CPython's generated ``_sysconfigdata_<abiflags>_<platform>_<multiarch>``
# module is part of the reviewed interpreter's standard library but is not listed in ``sys.stdlib_module_names``.
# The gate admits EXACTLY the one name recorded in the pinned platform-data reference, and only through
# ``PinnedPlatformDataLoader``: the source is read at its pinned absolute path (no symlink in any component,
# O_NOFOLLOW, regular, owner/mode/size/SHA-256 equal to the reference) and compiled from THOSE bytes. Any cached
# ``.pyc`` is never consulted, so the consumed code is bound to the approved source identity even though ``-B``
# does not stop CPython from reading existing bytecode. No other name, prefix, path or override is admitted.
PLATFORM_DATA_REFERENCE_FILE = "platform_data_reference.py"
PLATFORM_DATA_REFERENCE_SHA256 = "edd9e1aad573ce8cb52398c69de2a5bacf740e8f3e48009c38e536d95843937c"
PLATFORM_DATA_REFERENCE_NAMES = ("PLATFORM_DATA_REFERENCE_CONTRACT", "PLATFORM_DATA_MODULE", "PLATFORM_DATA_SOURCE",
                                 "PLATFORM_DATA_SHA256", "PLATFORM_DATA_SIZE", "PLATFORM_DATA_UID", "PLATFORM_DATA_GID",
                                 "PLATFORM_DATA_MODE", "PLATFORM_DATA_INTERPRETER", "PLATFORM_DATA_PYTHON_VERSION",
                                 "PLATFORM_DATA_ABIFLAGS", "PLATFORM_DATA_PLATFORM", "PLATFORM_DATA_MULTIARCH")
PLATFORM_DATA_ENV_OVERRIDES = ("_PYTHON_SYSCONFIGDATA_NAME", "_PYTHON_SYSCONFIGDATA_PATH", "_PYTHON_PROJECT_BASE",
                               "_PYTHON_HOST_PLATFORM")
PLATFORM_DATA_LOADER = "PinnedPlatformDataLoader"
PLATFORM_DATA_RECORD_KEYS = ("name", "source", "sha256", "size", "trusted", "loaded", "loader", "problems",
                             "load_problems", "pyc_consulted")


def platform_data_reference(ref_dir: str = _REF_DIR) -> dict:
    ref = parse_pinned_data(read_pinned_file(os.path.join(ref_dir, PLATFORM_DATA_REFERENCE_FILE)),
                            PLATFORM_DATA_REFERENCE_SHA256, PLATFORM_DATA_REFERENCE_NAMES)
    name, src = ref["PLATFORM_DATA_MODULE"], ref["PLATFORM_DATA_SOURCE"]
    if (ref["PLATFORM_DATA_REFERENCE_CONTRACT"] != "platform-data-reference/1" or not isinstance(name, str)
            or not re.fullmatch(r"_sysconfigdata_[a-z]*_[a-z0-9]+_[A-Za-z0-9_\-]+", name) or not isinstance(src, str)
            or not os.path.isabs(src) or os.path.normpath(src) != src or os.path.basename(src) != name + ".py"
            or not re.fullmatch(r"[0-9a-f]{64}", str(ref["PLATFORM_DATA_SHA256"]))
            or any(type(ref[k]) is not int for k in ("PLATFORM_DATA_SIZE", "PLATFORM_DATA_UID", "PLATFORM_DATA_GID",
                                                     "PLATFORM_DATA_MODE"))):
        raise TrustError("platform data reference is malformed")
    return ref


def expected_platform_data_name(abiflags=None, platform=None, multiarch=None) -> str:
    """CPython 3.13's default generated name, computed WITHOUT consulting any environment override."""
    return "_sysconfigdata_%s_%s_%s" % (sys.abiflags if abiflags is None else abiflags,
                                        sys.platform if platform is None else platform,
                                        getattr(sys.implementation, "_multiarch", "") if multiarch is None else multiarch)


def platform_data_problems(ref: dict, *, environ=None, executable=None, version_info=None, stdlib_dirs_=None,
                           name=None) -> list:
    """Reasons the reference must NOT be trusted in this interpreter (empty list = trusted)."""
    environ = os.environ if environ is None else environ
    out = []
    for k in PLATFORM_DATA_ENV_OVERRIDES:
        if k in environ:
            out.append(f"environment override {k} present")
    exe = sys.executable if executable is None else executable
    if exe != ref["PLATFORM_DATA_INTERPRETER"]:
        out.append("interpreter differs from the platform data reference")
    vi = sys.version_info if version_info is None else version_info
    if "%d.%d.%d" % tuple(vi[:3]) != ref["PLATFORM_DATA_PYTHON_VERSION"]:
        out.append("interpreter version differs from the platform data reference")
    computed = expected_platform_data_name() if name is None else name
    if computed != ref["PLATFORM_DATA_MODULE"]:
        out.append("computed platform data module name differs from the reference")
    if expected_platform_data_name(ref["PLATFORM_DATA_ABIFLAGS"], ref["PLATFORM_DATA_PLATFORM"],
                                   ref["PLATFORM_DATA_MULTIARCH"]) != ref["PLATFORM_DATA_MODULE"]:
        out.append("platform data reference name is not the one its own identity implies")
    dirs = [d.rstrip("/") for d in (stdlib_dirs_ if stdlib_dirs_ is not None else sys.path)]
    if os.path.dirname(ref["PLATFORM_DATA_SOURCE"]) not in dirs:
        out.append("platform data source is not in a trusted standard-library directory")
    return out


def read_platform_data_source(ref: dict) -> bytes:
    """Read the pinned source bytes; TrustError on any identity discrepancy. Every path component must be a real
    directory (no symlink), the file is opened O_NOFOLLOW and checked by fstat on the SAME descriptor."""
    src = ref["PLATFORM_DATA_SOURCE"]
    parts = src.strip("/").split("/")
    cur = "/"
    for comp in parts[:-1]:
        cur = os.path.join(cur, comp)
        try:
            st = os.lstat(cur)
        except OSError:
            raise TrustError("platform data directory unavailable") from None
        if not stat.S_ISDIR(st.st_mode):
            raise TrustError("platform data path contains a non-directory or symlink component")
    if os.path.realpath(src) != src:
        raise TrustError("platform data source does not resolve to itself")
    try:
        fd = os.open(src, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise TrustError(f"platform data source unavailable ({type(exc).__name__})") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise TrustError("platform data source is not a regular file")
        if (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode), st.st_size) != (
                ref["PLATFORM_DATA_UID"], ref["PLATFORM_DATA_GID"], ref["PLATFORM_DATA_MODE"], ref["PLATFORM_DATA_SIZE"]):
            raise TrustError("platform data source owner/mode/size differ from the reference")
        chunks, left = [], ref["PLATFORM_DATA_SIZE"] + 1
        while left > 0:
            b = os.read(fd, min(65536, left))
            if not b:
                break
            chunks.append(b)
            left -= len(b)
        data = b"".join(chunks)
    finally:
        os.close(fd)
    if len(data) != ref["PLATFORM_DATA_SIZE"] or hashlib.sha256(data).hexdigest() != ref["PLATFORM_DATA_SHA256"]:
        raise TrustError("platform data source bytes differ from the reference")
    return data


class PinnedPlatformDataLoader:
    """Loader for the single trusted platform-data module: compiles the verified source bytes (never a .pyc)."""

    def __init__(self, ref: dict, record: dict):
        self.ref = ref
        self.record = record

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        try:
            data = read_platform_data_source(self.ref)
        except TrustError as exc:
            self.record["load_problems"].append(str(exc))
            raise ImportError(f"trusted platform data refused: {exc}", name=self.ref["PLATFORM_DATA_MODULE"]) from None
        code = compile(data, self.ref["PLATFORM_DATA_SOURCE"], "exec", dont_inherit=True)
        module.__file__ = self.ref["PLATFORM_DATA_SOURCE"]     # set here: the spec has no location => no __cached__
        exec(code, module.__dict__)   # noqa: S102 - the approved, hash-verified standard-library data module
        self.record["loaded"] = True


def _new_platform_record(ref) -> dict:
    return {"name": ref.get("PLATFORM_DATA_MODULE") if isinstance(ref, dict) else None,
            "source": ref.get("PLATFORM_DATA_SOURCE") if isinstance(ref, dict) else None,
            "sha256": ref.get("PLATFORM_DATA_SHA256") if isinstance(ref, dict) else None,
            "size": ref.get("PLATFORM_DATA_SIZE") if isinstance(ref, dict) else None,
            "trusted": False, "loaded": False, "loader": PLATFORM_DATA_LOADER, "problems": [], "load_problems": [],
            "pyc_consulted": False}


def _gate_trust_platform_data(self, ref: dict, **kw) -> dict:
    """Install the exact trusted platform-data module (once, before any third-party code can run)."""
    record = _new_platform_record(ref)
    if self.platform_record is not None:
        record["problems"].append("platform data already configured")
        return record
    record["problems"] = platform_data_problems(ref, **kw)
    if not record["problems"]:
        record["trusted"] = True
        self.platform_name = ref["PLATFORM_DATA_MODULE"]
        self.platform_loader = PinnedPlatformDataLoader(ref, record)
    self.platform_record = record
    return record


def _platform_spec(loader):
    import importlib.machinery
    # has_location stays False: CPython then never derives a .pyc path (spec.cached stays None, no __cached__);
    # the loader sets __file__ to the verified source path itself
    return importlib.machinery.ModuleSpec(loader.ref["PLATFORM_DATA_MODULE"], loader,
                                          origin=loader.ref["PLATFORM_DATA_SOURCE"], is_package=False)


def platform_data_record_problems(rec, ref: dict, denied) -> list:
    """Producer-side check of the probe's platform-data record against the trusted reference."""
    if not isinstance(rec, dict) or set(rec) != set(PLATFORM_DATA_RECORD_KEYS):
        return ["platform data record missing or malformed"]
    out = []
    want = {"name": ref["PLATFORM_DATA_MODULE"], "source": ref["PLATFORM_DATA_SOURCE"], "sha256": ref["PLATFORM_DATA_SHA256"],
            "size": ref["PLATFORM_DATA_SIZE"], "trusted": True, "loaded": True, "loader": PLATFORM_DATA_LOADER,
            "problems": [], "load_problems": [], "pyc_consulted": False}
    for k, v in want.items():
        if type(rec.get(k)) is not type(v) or rec.get(k) != v:
            out.append(f"platform data record {k}={rec.get(k)!r}, required {v!r}")
    if not isinstance(denied, list) or ref["PLATFORM_DATA_MODULE"] in denied or any(
            isinstance(d, str) and d.startswith("_sysconfigdata") for d in denied):
        out.append("a platform data module was denied by the import gate")
    return out
