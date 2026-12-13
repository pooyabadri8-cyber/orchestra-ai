"""Fixed ``kernel-foundation`` mode contract (Stage 01B-2A source, remediated in 01B-2A-R1, dependency
trust binding in 01B-2A-R2; NOT EXECUTED, NOT QUALIFIED).

Data plus launcher-side helpers. Every filesystem access goes through ``kernel_bootstrap`` (stdlib-only,
descriptor-relative, F01):

* ``check_inputs`` / ``copy_kernel_snapshot``: read EXACTLY the allowlisted Kernel files
  (``SNAPSHOT_ALLOWLIST``) below a pinned repository-root descriptor and write them through a
  descriptor-relative ``DestTree`` into ``<run>/snapshot/kernel_src``; the manifest records SHA-256,
  size, snapshot mode and source mode. ``orchestra/__init__.py`` is deliberately NOT copied (inside the
  sandbox ``orchestra`` is a PEP 420 namespace package rooted only in the snapshot).
* ``verify_kernel_snapshot``: re-reads the written snapshot descriptor-relatively, checks the exact file
  set, every hash and the tree digest, and returns the test manifest parsed from THOSE verified bytes
  (the repository is never re-read for test selection).
* ``load_verified_wheelhouse`` / ``build_dependency_view`` (R3, ADR-021; replaces the R2 installed-site
  binding): the fixed Wheelhouse R2 archive is read ONCE from a pinned, root-controlled location, its
  SHA-256 checked, its outer and inner ZIP structure validated with explicit bounds, and every one of the
  twelve wheels validated against the Architect candidate lock (wheel and RECORD identity, strict RECORD,
  METADATA, WHEEL tags, every payload file, the exact greenlet header). The SAME in-memory payload bytes are
  then written into the fresh read-only view ``<run>/snapshot/kernel_deps`` and re-verified. Ambient
  site-packages, installed distributions and pip RECORD files are no longer dependency sources; pip is
  never invoked. The execution gate ``KERNEL_RUNTIME_AUTHORIZED`` stays False.

The probe argv is hardcoded (``probe_argv``): the approved interpreter with ``-I -S -B`` (F02), the
fixed runner script, no user/model-supplied arguments.
"""
from __future__ import annotations

import csv
import hashlib
import io
import os
import re
import stat
import unicodedata
import zipfile
import zlib

from empire_harness import kernel_bootstrap as kb
from empire_harness.common import TRUST_BYTES, TRUST_INODES, TRUST_SOURCE, VIEW_TRUST  # noqa: F401 (re-exported)

MODE = "kernel-foundation"
CONTRACT_VERSION = "kernel-foundation-mode/1"
MODE_HARNESS_VERSION = "0.5.6"          # kernel-foundation receipts are valid only from this harness version (01B-2B-R2)
# R2/R3 execution gate (§5/§8): the candidate identity (kb.KERNEL_WHEELS) does NOT authorize installation or
# execution. Only a separately reviewed source change, under an explicit Architect/Chairman authorization
# for Stage 01B-2B, may set this to True.
KERNEL_RUNTIME_AUTHORIZED = False
APPROVED_INTERPRETER = kb.APPROVED_INTERPRETER   # the only interpreter with pytest on this runner (inventory)
INTERPRETER_FLAGS = kb.INTERPRETER_FLAGS          # -I -S -B for every Python subprocess of this mode (F02)
EXIT_KERNEL_BLOCKED = 5                 # launcher exit: dependencies/interpreter not approved or not present

PROBES = ("sandbox_probe", "resource_probe", "kf_provision", "kf_trust_pg", "kf_inventory_before", "kf_trust_kernel",
          "kernel_foundation", "kf_inventory_after", "pg_teardown")
CHILD_CHECKS = (
    "kf_provisioned_with_bootstrap_identity", "kf_descriptor_trusted", "kf_roles_effective",
    "kf_snapshot_manifest_verified", "kf_tests_collected_match_manifest", "kf_no_skipped_or_deselected_tests",
    "kf_tests_all_passed", "kf_legacy_init_not_imported", "kf_public_sentinel_unchanged",
    "kf_non_kernel_objects_unchanged", "pg_processes_in_run_cgroup", "pg_teardown_exact_identity",
    "pg_no_process_or_listener_after_teardown",
    # 01B-2A-R1: F02 startup/dependency/import trust, F03 trust mount
    "kf_startup_trusted", "kf_dependencies_verified", "kf_import_locations_trusted",
    "kf_trust_mount_owned_root", "kf_trust_mount_sealed_ro", "kf_trust_negative_controls",
    "kf_trust_mount_absent_after_teardown",
    # 01B-2B-R2: trusted manifest/snapshot reference, gate order, per-phase results, qualification controls
    "kf_trusted_reference_verified", "kf_import_gate_effective_before_open", "kf_test_phases_complete",
    "kf_q08_live_identity", "kf_q09_native_extensions", "kf_q10_system_libpq", "kf_q11_resources_metadata",
    "kf_q13_migration_rollback",
    # 01B-2B-R3 (DEF-R2-01): the trusted CPython platform-data module, exact identity
    "kf_platform_data_trusted",
)
# The checks the fixed probe reports (relayed one by one by kernel_foundation_child, never inferred from exit 0)
PROBE_CHECKS = ("kf_startup_trusted", "kf_snapshot_manifest_verified", "kf_dependencies_verified",
                "kf_tests_collected_match_manifest", "kf_no_skipped_or_deselected_tests", "kf_tests_all_passed",
                "kf_legacy_init_not_imported", "kf_import_locations_trusted",
                "kf_trusted_reference_verified", "kf_import_gate_effective_before_open", "kf_test_phases_complete",
                "kf_q08_live_identity", "kf_q09_native_extensions", "kf_q10_system_libpq", "kf_q11_resources_metadata",
                "kf_q13_migration_rollback",
                # 01B-2B-R3 (DEF-R2-01)
                "kf_platform_data_trusted")
# Probe output keys relayed verbatim into the bootstrap evidence (both verifiers compare them with the raw stdout)
PROBE_RELAY_KEYS = ("checks", "collected", "outcomes", "summary", "manifest_sha256", "snapshot_tree_sha256",
                    "dependency_tree_sha256", "dependency_lock_sha256", "dependency_wheelhouse_sha256",
                    "test_manifest_sha256", "startup", "import_gate", "pytest_exit", "interpreter", "error",
                    # 01B-2B-R2
                    "phases", "test_manifest_count", "pytest_argv", "pytest_settings", "trust_references",
                    "import_gate_before_open", "controls",
                    # 01B-2B-R3
                    "platform_data")
EVIDENCE_FILES = ("files/kernel_snapshot_manifest.json", "files/kernel_dependency_manifest.json",
                  "files/kernel_test_manifest.json")

# Exact files copied into the sanitized snapshot (repository-relative). Order is irrelevant; the set is
# exact: a missing file, an extra file in the snapshot or a symlink fails the run before launch.
SNAPSHOT_ALLOWLIST = (
    "orchestra/kernel/__init__.py",
    "orchestra/kernel/__main__.py",
    "orchestra/kernel/errors.py",
    "orchestra/kernel/bootstrap/__init__.py",
    "orchestra/kernel/bootstrap/config.py",
    "orchestra/kernel/bootstrap/container.py",
    "orchestra/kernel/domain/__init__.py",
    "orchestra/kernel/domain/ids.py",
    "orchestra/kernel/infrastructure/__init__.py",
    "orchestra/kernel/infrastructure/db.py",
    "orchestra/kernel/infrastructure/guards.py",
    "orchestra/kernel/infrastructure/inventory.py",
    "orchestra/kernel/runtime/__init__.py",
    "orchestra/kernel/runtime/fakes.py",
    "migrations/kernel/env.py",
    "migrations/kernel/versions/0001_kernel_baseline.py",
    "tests/kernel/pytest.ini",
    "tests/kernel/conftest.py",
    "tests/kernel/kernel_testlib.py",
    "tests/kernel/MANIFEST.json",
    "tests/kernel/test_f01_config.py",
    "tests/kernel/test_f02_identity_guard.py",
    "tests/kernel/test_f03_roles.py",
    "tests/kernel/test_f04_migrations.py",
    "tests/kernel/test_f05_health.py",
    "tests/kernel/test_f06_fakes_types.py",
    "tests/kernel/test_f07_isolation.py",
    "tests/kernel/test_f08_failures.py",
)
TEST_MANIFEST_REL = kb.TEST_MANIFEST_REL
FORBIDDEN_IN_SNAPSHOT = ("orchestra/__init__.py", "tests/conftest.py", ".git", ".env", "pyproject.toml", "CLAUDE.md")

# Contract data lives in kernel_bootstrap (the probe loads that file by path); re-exported here.
DEPENDENCY_PLAN = kb.DEPENDENCY_PLAN
IMPORT_NAMES = kb.IMPORT_NAMES
_HERE = os.path.dirname(os.path.realpath(__file__))
VIEW_LOCK = kb.VIEW_LOCK

VIEW_KERNEL_SRC = kb.VIEW_KERNEL_SRC
VIEW_KERNEL_MANIFEST = kb.VIEW_KERNEL_MANIFEST
VIEW_DEPS = kb.VIEW_DEPS
VIEW_DEPS_MANIFEST = kb.VIEW_DEPS_MANIFEST
# F03: the trusted descriptor lives on its own root-owned tmpfs, independent of the PostgreSQL tmpfs.
DESCRIPTOR_DIR = VIEW_TRUST + "/kernel"
DESCRIPTOR_PATH = DESCRIPTOR_DIR + "/descriptor.json"
PROBE_ENV = {"ORCHESTRA_KERNEL_ENV": "test", "ORCHESTRA_KERNEL_SIDE_EFFECTS": "disabled",
             "ORCHESTRA_KERNEL_TARGET_DESCRIPTOR": DESCRIPTOR_PATH}


class KernelBlocked(RuntimeError):
    """The mode cannot run on this runner (dependencies, interpreter or snapshot inputs)."""


def python_argv(python: str, script: str, *args: str) -> list[str]:
    """Every Python subprocess of this mode: ``<python> -I -S -B <script> ...`` (F02)."""
    return [python, *INTERPRETER_FLAGS, script, *args]


def probe_argv(pkg_view: str) -> list[str]:
    return python_argv(APPROVED_INTERPRETER, os.path.join(pkg_view, "probes", "kernel_foundation_probe.py"))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _allowlist_parts() -> list[str]:
    for rel in SNAPSHOT_ALLOWLIST:
        kb.split_rel(rel)  # rejects absolute, empty, '.', '..' components
    return sorted(SNAPSHOT_ALLOWLIST)


def _read_allowlist(repo_root: str, *, hook=kb._noop) -> dict:
    """{rel: (bytes, stat)} read below the pinned repository root (F01)."""
    try:
        root_fd = kb.open_dir_path(repo_root)
    except kb.TrustError as exc:
        raise KernelBlocked(f"repository root cannot be pinned: {exc}") from None
    try:
        out = {}
        for rel in _allowlist_parts():
            try:
                out[rel] = kb.read_file_at(root_fd, rel, hook=hook)
            except (kb.TrustError, OSError) as exc:
                raise KernelBlocked(f"allowlisted kernel input rejected: {exc}") from None
    finally:
        os.close(root_fd)
    # R2 (A2): the approved Kernel inputs are pinned by content, not only by path: every allowlisted file must
    # equal the trusted reference (SHA-256, size, source mode), independently of anything a receipt reports.
    try:
        ref = kb.kernel_trust_reference()
    except kb.TrustError as exc:
        raise KernelBlocked(f"kernel trust reference rejected: {exc}") from None
    facts = {rel: {"sha256": _sha(data), "size": len(data), "source_mode": oct(stat.S_IMODE(st.st_mode))}
             for rel, (data, st) in out.items()}
    problems = kb.snapshot_reference_problems(facts, ref) + kb.test_manifest_problems(out[TEST_MANIFEST_REL][0], ref)
    if problems:
        raise KernelBlocked("kernel inputs differ from the trusted reference: " + "; ".join(problems[:3]))
    # R3 (DEF-R2-01): the runner's CPython platform-data module must equal its pinned identity before launch
    try:
        kb.read_platform_data_source(kb.platform_data_reference())
    except kb.TrustError as exc:
        raise KernelBlocked(f"platform data identity rejected: {exc}") from None
    return out


def check_inputs(repo_root: str) -> None:
    """Read-only pre-check (before any run directory exists): every allowlisted input is readable as a
    regular file through a symlink-free, descriptor-relative path below the pinned repository root."""
    _read_allowlist(repo_root)


def copy_kernel_snapshot(repo_root: str, dest: str, *, owner=(0, 0), hook=kb._noop) -> dict:
    """Copy the allowlist into ``dest`` (an empty, owner-owned directory) descriptor-relatively; return
    the manifest. Destination components are created with mkdirat and re-opened O_NOFOLLOW; injected
    symlinks or foreign directories are rejected."""
    content = _read_allowlist(repo_root, hook=hook)
    try:
        tree = kb.DestTree(dest, owner=owner)
    except kb.TrustError as exc:
        raise KernelBlocked(f"kernel snapshot destination rejected: {exc}") from None
    files = {}
    try:
        for rel, (data, st) in sorted(content.items()):
            tree.write(rel, data, 0o444)
            files[rel] = {"sha256": _sha(data), "size": len(data), "mode": "0444",
                          "source_mode": oct(stat.S_IMODE(st.st_mode))}
    except kb.TrustError as exc:
        raise KernelBlocked(f"kernel snapshot write rejected: {exc}") from None
    finally:
        tree.close()
    if TEST_MANIFEST_REL not in files:
        raise KernelBlocked("test manifest missing from the snapshot allowlist")
    return {"contract": CONTRACT_VERSION, "files": files, "count": len(files), "tree_sha256": kb.tree_digest(files)}


def verify_kernel_snapshot(dest: str, manifest: dict) -> dict:
    """Re-read the written snapshot (descriptor-relative), check exact set + hashes + tree digest, and
    return the test manifest parsed from the VERIFIED snapshot bytes (F01 manifest correction)."""
    try:
        fd = kb.open_dir_path(dest)
    except kb.TrustError as exc:
        raise KernelBlocked(f"kernel snapshot cannot be pinned: {exc}") from None
    try:
        content = kb.verify_tree(fd, manifest["files"])
    except (kb.TrustError, KeyError) as exc:
        raise KernelBlocked(f"kernel snapshot verification failed: {exc}") from None
    finally:
        os.close(fd)
    if kb.tree_digest(manifest["files"]) != manifest.get("tree_sha256"):
        raise KernelBlocked("kernel snapshot tree digest differs from its manifest")
    for bad in FORBIDDEN_IN_SNAPSHOT:
        if bad in content or any(r.startswith(bad + "/") for r in content):
            raise KernelBlocked(f"forbidden path present in the kernel snapshot: {bad}")
    raw = content[TEST_MANIFEST_REL]
    try:
        tests = kb.load_json_verified(raw, manifest["files"][TEST_MANIFEST_REL]["sha256"])
        ref = kb.kernel_trust_reference()
    except (kb.TrustError, ValueError) as exc:
        raise KernelBlocked(f"test manifest in the snapshot is invalid: {exc}") from None
    problems = kb.snapshot_reference_problems(manifest["files"], ref) + kb.test_manifest_problems(raw, ref)
    if problems or manifest.get("tree_sha256") != ref["KERNEL_SNAPSHOT_TREE_SHA256"]:
        raise KernelBlocked("kernel snapshot differs from the trusted reference: " + "; ".join(problems[:3]))
    return {"tree_sha256": manifest["tree_sha256"], "test_manifest": tests,
            "test_manifest_sha256": _sha(raw), "test_manifest_text": raw.decode("utf-8"),
            "test_manifest_source": "snapshot:" + TEST_MANIFEST_REL}


def dependency_plan_problems(plan=DEPENDENCY_PLAN) -> list[str]:
    """Reasons the mode may not run. Since R2 the 12 candidate versions are all pinned, so the plan alone
    never blocks; the separate execution gate (``KERNEL_RUNTIME_AUTHORIZED``) stays closed until the
    Architect authorizes Stage 01B-2B in a reviewed source change."""
    out = [f"{n}: no approved version (installation not authorized)" for n, v in sorted(plan.items()) if v is None]
    if set(plan) != set(kb.KERNEL_WHEELS) or any(plan[n] != kb.KERNEL_WHEELS[n][0] for n in plan):
        out.append("dependency plan differs from the fixed 12-distribution contract")
    if KERNEL_RUNTIME_AUTHORIZED is not True:
        out.append("kernel-foundation execution is not authorized (candidate identity only; Stage 01B-2B locked)")
    if not os.path.isfile(APPROVED_INTERPRETER):
        out.append(f"approved interpreter {APPROVED_INTERPRETER} missing")
    return out


def read_kernel_lock(harness_dir: str = _HERE, *, contract=kb.KERNEL_CONTRACT) -> tuple[dict, bytes]:
    """The trusted lock shipped with the harness (``kb.KERNEL_LOCK_REL``), read descriptor-relatively and
    accepted only with the fixed SHA-256. Missing or different bytes fail closed (KernelBlocked)."""
    try:
        fd = kb.open_dir_path(harness_dir)
    except kb.TrustError as exc:
        raise KernelBlocked(f"trusted dependency lock unavailable: {exc}") from None
    try:
        data, _st = kb.read_file_at(fd, kb.KERNEL_LOCK_REL, max_bytes=1 << 20)
    except (kb.TrustError, OSError) as exc:
        raise KernelBlocked(f"trusted dependency lock unavailable: {exc}") from None
    finally:
        os.close(fd)
    try:
        return kb.load_kernel_lock(data, contract=contract), data
    except kb.TrustError as exc:
        raise KernelBlocked(f"trusted dependency lock rejected: {exc}") from None


# ------------------------------------------------------- R3: direct-wheel dependency view (ADR-021)
# Fixed, root-controlled input location of the reviewed Wheelhouse R2 archive (kb.KERNEL_WHEELHOUSE_NAME).
# The directory must be root-owned and not group/other-writable; it is pinned descriptor-relatively.
KERNEL_WHEELHOUSE_DIR = "/var/lib/orchestra-empire/kernel-wheelhouse"
ARCHIVE_LIMITS = {
    "archive_bytes": 16 << 20,         # outer archive read bound (the fixed archive has 7,946,629 bytes)
    "outer_members": 64,               # outer central-directory entries (Wheelhouse R2: 50)
    "outer_member_bytes": 8 << 20,     # declared uncompressed size of any outer member
    "outer_declared_total": 64 << 20,  # declared uncompressed total of the outer archive
    "wheel_bytes": 8 << 20,            # one wheel, decompressed from the outer archive (largest: 3,437,003)
    "wheel_members": 4096,             # entries of one wheel
    "member_bytes": 16 << 20,          # one wheel entry, decompressed (largest payload file: 2,151,392)
    "decompressed_total": 96 << 20,    # cumulative decompressed bytes: twelve wheels plus all their entries
    "name_bytes": 1024, "component_bytes": 255,
}
ALLOWED_COMPRESSION = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
_DRIVE = re.compile(r"^[A-Za-z]:")
_RECORD_HASH = re.compile(r"^sha256=[A-Za-z0-9_-]{43}$")
_RECORD_SIZE = re.compile(r"^(?:0|[1-9][0-9]*)$")


def _reject(msg: str) -> KernelBlocked:
    return KernelBlocked(f"dependency wheelhouse rejected: {msg}")


def safe_member_name(name, *, directory: bool = False) -> str:
    """Canonical relative archive path: no absolute path, drive, backslash, NUL, empty/``.``/``..``
    component, non-NFC text or over-long name. Directory entries (``directory=True``) end with ``/``."""
    if type(name) is not str or not name:
        raise _reject("member with an empty or non-text name")
    body = name[:-1] if directory and name.endswith("/") else name
    if (not body or "\x00" in name or "\\" in name or name.startswith("/") or _DRIVE.match(name)
            or len(name.encode("utf-8", "surrogatepass")) > ARCHIVE_LIMITS["name_bytes"]
            or unicodedata.normalize("NFC", name) != name):
        raise _reject(f"unsafe or noncanonical member name {name!r}")
    parts = body.split("/")
    if any(p in ("", ".", "..") or len(p.encode("utf-8", "surrogatepass")) > ARCHIVE_LIMITS["component_bytes"] for p in parts):
        raise _reject(f"unsafe or noncanonical member name {name!r}")
    return name


def _local_flag_bits(data: bytes, offset) -> int | None:
    """General-purpose flag bits of the local file header at ``offset`` (None if absent or truncated)."""
    if type(offset) is not int or offset < 0 or offset + 30 > len(data) or data[offset:offset + 4] != b"PK\x03\x04":
        return None
    return int.from_bytes(data[offset + 6:offset + 8], "little")


def zip_index(data: bytes, *, max_members: int, max_member_bytes: int, max_total: int, label: str):
    """Open an archive from in-memory bytes and validate its central directory BEFORE any member is read:
    member count, canonical unique names (also after NFC case-folding), regular files only (directory
    entries only as parents of files), no symlink/special entry, no encryption, stored/deflate only,
    declared per-member and total sizes. Returns ``(ZipFile, {name: ZipInfo})`` of the FILE members."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
        infos = z.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError, EOFError) as exc:
        raise _reject(f"{label}: not a valid ZIP archive ({type(exc).__name__})") from None
    if len(infos) > max_members:
        raise _reject(f"{label}: {len(infos)} entries exceed {max_members}")
    files, dirs, folded, total = {}, set(), set(), 0
    for i in infos:
        is_dir = i.filename.endswith("/")
        safe_member_name(i.filename, directory=is_dir)
        key = unicodedata.normalize("NFC", i.filename).casefold()
        if i.filename in files or i.filename in dirs or key in folded:
            raise _reject(f"{label}: duplicate or ambiguous member {i.filename!r}")
        folded.add(key)
        if i.flag_bits & 0x41:
            raise _reject(f"{label}: encrypted member {i.filename!r}")
        # 01B-2B-R1 (F02): zipfile decides encryption from the CENTRAL record only; a local header that
        # declares encryption (or any other flag) the central record does not is an ambiguous archive
        local = _local_flag_bits(data, i.header_offset)
        if local is None:
            raise _reject(f"{label}: missing or malformed local header for {i.filename!r}")
        if local & 0x41:
            raise _reject(f"{label}: encrypted member {i.filename!r} (local header)")
        if local != i.flag_bits:
            raise _reject(f"{label}: local and central header flags differ for {i.filename!r}")
        if i.compress_type not in ALLOWED_COMPRESSION:
            raise _reject(f"{label}: unsupported compression for {i.filename!r}")
        ftype = stat.S_IFMT(i.external_attr >> 16) if i.create_system == 3 else 0
        if is_dir:
            if ftype not in (0, stat.S_IFDIR) or i.file_size != 0:
                raise _reject(f"{label}: malformed directory entry {i.filename!r}")
            dirs.add(i.filename)
            continue
        if ftype not in (0, stat.S_IFREG):
            raise _reject(f"{label}: non-regular member {i.filename!r} (symlink or special file)")
        if i.file_size > max_member_bytes:
            raise _reject(f"{label}: member {i.filename!r} declares {i.file_size} bytes (limit {max_member_bytes})")
        total += i.file_size
        files[i.filename] = i
    if total > max_total:
        raise _reject(f"{label}: declared uncompressed total {total} exceeds {max_total}")
    for d in dirs:
        if not any(f.startswith(d) for f in files):
            raise _reject(f"{label}: directory entry {d!r} contains no member")
    return z, files


def read_member(z, info, *, limit: int, budget: list) -> bytes:
    """Bounded decompression of ONE member (at most ``limit`` + 1 bytes are produced); the actual size
    must equal the declared size, the CRC is checked by zipfile at EOF, and ``budget[0]`` accumulates the
    cumulative decompressed bytes against ``ARCHIVE_LIMITS['decompressed_total']``."""
    try:
        with z.open(info) as fh:
            data = fh.read(limit + 1)
    except (zipfile.BadZipFile, RuntimeError, ValueError, OSError, EOFError, zlib.error) as exc:
        raise _reject(f"{info.filename!r} cannot be read ({type(exc).__name__})") from None
    if len(data) > limit or len(data) != info.file_size:
        raise _reject(f"{info.filename!r} decompresses to {len(data)} bytes (declared {info.file_size}, limit {limit})")
    budget[0] += len(data)
    if budget[0] > ARCHIVE_LIMITS["decompressed_total"]:
        raise _reject("cumulative decompression limit exceeded")
    return data


def read_wheelhouse(input_dir: str = KERNEL_WHEELHOUSE_DIR, *, contract=kb.KERNEL_CONTRACT, owner_uid: int = 0,
                    hook=kb._noop) -> bytes:
    """The fixed wheelhouse archive, read ONCE: pinned descriptor-relative walk to ``input_dir`` (symlinks in
    any component rejected), root-owned and not group/other-writable directory and file, regular file,
    bounded read, metadata unchanged during the read, not replaced afterwards, then exact size and SHA-256.
    Every later step consumes THESE bytes; the path is never reopened."""
    try:
        dfd = kb.open_dir_path(input_dir)
    except kb.TrustError as exc:
        raise _reject(f"input directory: {exc}") from None
    try:
        dst = os.fstat(dfd)
        if dst.st_uid != owner_uid or dst.st_mode & 0o022:
            raise _reject("input directory must be owned by root and not group/other-writable")
        try:
            data, fst = kb.read_file_at(dfd, contract["wheelhouse_name"], max_bytes=ARCHIVE_LIMITS["archive_bytes"], hook=hook)
        except kb.TrustError as exc:
            raise _reject(f"archive: {exc}") from None
        if fst.st_uid != owner_uid or fst.st_mode & 0o022:
            raise _reject("archive must be owned by root and not group/other-writable")
    finally:
        os.close(dfd)
    if len(data) != contract["wheelhouse_size"] or _sha(data) != contract["wheelhouse_sha256"]:
        raise _reject("archive size or SHA-256 differs from the fixed Wheelhouse R2 identity")
    return data


def parse_record(raw: bytes, members: dict, record_path: str) -> dict:
    """Strict wheel RECORD parsing: UTF-8 CSV, exactly three fields per row, canonical unique paths, every
    file member covered exactly once and nothing else, canonical ``sha256=`` digest and decimal size equal to
    the member's actual bytes, the RECORD row itself with empty digest and size. Returns {path: (hash, size)}."""
    try:
        text = raw.decode("utf-8")
        rows_in = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise _reject(f"{record_path}: not strict UTF-8 CSV ({type(exc).__name__})") from None
    rows: dict = {}
    for row in rows_in:
        if len(row) != 3:
            raise _reject(f"{record_path}: row with {len(row)} fields")
        path, digest, size = row
        safe_member_name(path)
        if path in rows:
            raise _reject(f"{record_path}: duplicate row for {path!r}")
        rows[path] = (digest, size)
    if set(rows) != set(members):
        raise _reject(f"{record_path}: coverage differs (unlisted={sorted(set(members) - set(rows))[:3]} "
                      f"unknown={sorted(set(rows) - set(members))[:3]})")
    for path, (digest, size) in rows.items():
        if path == record_path:
            if (digest, size) != ("", ""):
                raise _reject(f"{record_path}: its own row must have an empty digest and size")
            continue
        data = members[path]
        if (not _RECORD_HASH.match(digest) or not _RECORD_SIZE.match(size) or digest != kb.record_b64(_sha(data))
                or int(size) != len(data)):
            raise _reject(f"{record_path}: digest or size of {path!r} differs from its bytes")
    return rows


def wheel_filename_tags(filename: str) -> tuple[str, str, set]:
    """(distribution, version, expanded tag set) of a PEP 427 filename without build tag."""
    if not filename.endswith(".whl") or "/" in filename:
        raise _reject(f"{filename!r} is not a wheel filename")
    parts = filename[:-4].split("-")
    if len(parts) != 5:
        raise _reject(f"{filename!r}: unexpected wheel filename structure")
    dist, ver, py, abi, plat = parts
    return dist, ver, {f"{a}-{b}-{c}" for a in py.split(".") for b in abi.split(".") for c in plat.split(".")}


def parse_wheel_file(raw: bytes) -> tuple[str, list]:
    """(Root-Is-Purelib, [Tag, ...]) of a WHEEL file with ``Wheel-Version: 1.x``; anything else is rejected."""
    try:
        lines = [ln for ln in raw.decode("utf-8").splitlines() if ln.strip()]
    except UnicodeDecodeError:
        raise _reject("WHEEL is not UTF-8") from None
    fields: dict = {}
    for ln in lines:
        key, sep, value = ln.partition(": ")
        if not sep:
            raise _reject(f"WHEEL line {ln!r} malformed")
        fields.setdefault(key, []).append(value.strip())
    if [v.split(".")[0] for v in fields.get("Wheel-Version", [])] != ["1"]:
        raise _reject("WHEEL Wheel-Version is not 1.x")
    purelib = fields.get("Root-Is-Purelib", [])
    if len(purelib) != 1 or purelib[0] not in ("true", "false"):
        raise _reject("WHEEL Root-Is-Purelib malformed")
    return purelib[0], fields.get("Tag", [])


def validate_wheel(name: str, le: dict, wheel: bytes, *, contract=kb.KERNEL_CONTRACT, budget: list) -> tuple[dict, dict]:
    """Validate ONE reviewed wheel completely (§5.5) from its in-memory bytes; returns
    ``({payload rel: bytes}, manifest entry)``. Nothing from the wheel is imported or executed."""
    ver, fname, wsha = contract["wheels"][name]
    if (le["version"], le["wheel_filename"], le["wheel_sha256"]) != (ver, fname, wsha):
        raise _reject(f"{name}: lock entry differs from the fixed contract")
    if len(wheel) != le["wheel_size"] or _sha(wheel) != wsha:
        raise _reject(f"{name}: wheel size or SHA-256 differs from the lock")
    fdist, fver, ftags = wheel_filename_tags(fname)
    if kb.norm_dist(fdist) != kb.norm_dist(name) or fver != ver or not ftags or not ftags <= kb.ALLOWED_WHEEL_TAGS:
        raise _reject(f"{name}: wheel filename identity or platform tags not allowed")
    z, infos = zip_index(wheel, max_members=ARCHIVE_LIMITS["wheel_members"], max_member_bytes=ARCHIVE_LIMITS["member_bytes"],
                         max_total=ARCHIVE_LIMITS["decompressed_total"], label=fname)
    record_path, di, header = le["wheel_record_path"], kb.lock_dist_info(le), contract["header"]
    expected = set(le["payload_files"]) | set(le["excluded_data_files"]) | {record_path}
    if set(infos) != expected:
        raise _reject(f"{name}: wheel members differ from the lock (missing={sorted(expected - set(infos))[:3]} "
                      f"unexpected={sorted(set(infos) - expected)[:3]})")
    for path in infos:
        first = path.split("/")[0]
        if first.endswith(".data") and not kb.data_path_authorized(name, ver, path, header=header):
            raise _reject(f"{name}: unauthorized .data member {path!r} (no general .data exemption)")
        if kb.is_startup_hook(path):
            raise _reject(f"{name}: startup hook member {path!r}")
    content = {path: read_member(z, infos[path], limit=ARCHIVE_LIMITS["member_bytes"], budget=budget) for path in sorted(infos)}
    if _sha(content[record_path]) != le["wheel_record_sha256"]:
        raise _reject(f"{name}: original wheel RECORD differs from the lock")
    rows = parse_record(content[record_path], content, record_path)
    payload = {}
    for rel, e in le["payload_files"].items():
        if _sha(content[rel]) != e["sha256"] or len(content[rel]) != e["size"]:
            raise _reject(f"{name}: payload {rel!r} differs from the lock")
        payload[rel] = content[rel]
    excluded = []
    is_header_dist = (name, ver) == (header["distribution"], header["version"])
    for rel, e in le["excluded_data_files"].items():
        if not is_header_dist or not kb.data_path_authorized(name, ver, rel, header=header):
            raise _reject(f"{name}: excluded file {rel!r} is not the fixed greenlet header")
        data = content[rel]
        matching = [ln for ln in content[record_path].decode("utf-8").splitlines() if ln.split(",", 1)[0] == rel]
        if (_sha(data) != header["sha256"] or len(data) != header["size"] or e != {"sha256": header["sha256"], "size": header["size"]}
                or len(matching) != 1 or matching[0] != header["record_row"] or ",".join((rel,) + rows[rel]) != header["record_row"]):
            raise _reject(f"{name}: greenlet header bytes or its exactly-one RECORD row differ from the fixed contract")
        excluded.append({"category": "excluded_data", "path": rel, "scheme": header["scheme"], "sha256": header["sha256"],
                         "size": header["size"], "record_row": header["record_row"], "record_row_count": len(matching),
                         "in_view": False})
    if len(excluded) != (1 if is_header_dist else 0):
        raise _reject(f"{name}: header exclusion cardinality {len(excluded)}")
    try:
        meta = payload[f"{di}/METADATA"].decode("utf-8")
    except (KeyError, UnicodeDecodeError):
        raise _reject(f"{name}: METADATA missing or not UTF-8") from None
    mname, mver = kb.metadata_name_version(meta)
    if not meta.startswith("Metadata-Version: ") or kb.norm_dist(mname or "") != kb.norm_dist(name) or mver != ver:
        raise _reject(f"{name}: METADATA says {mname} {mver}")
    if f"{di}/WHEEL" not in payload:
        raise _reject(f"{name}: WHEEL missing")
    _purelib, tags = parse_wheel_file(payload[f"{di}/WHEEL"])
    if not tags or set(tags) != ftags or len(set(tags)) != len(tags):
        raise _reject(f"{name}: WHEEL tags differ from the filename tags")
    entry = {"version": ver, "wheel_filename": fname, "wheel_member": contract["wheel_dir"] + fname, "wheel_sha256": wsha,
             "wheel_size": len(wheel), "wheel_record_sha256": le["wheel_record_sha256"], "record_rows": len(rows),
             "dist_info": di, "import_names": sorted(contract["import_names"][name]),
             "payload": {rel: dict(le["payload_files"][rel]) for rel in sorted(payload)}, "excluded": excluded}
    return payload, entry


def load_verified_wheelhouse(lock: dict | None = None, *, input_dir: str = KERNEL_WHEELHOUSE_DIR, contract=kb.KERNEL_CONTRACT,
                             owner_uid: int = 0, hook=kb._noop) -> dict:
    """Read-only preflight AND the only source of the dependency view (§5.3-§5.5): read the fixed archive
    once, validate the outer archive, then all twelve wheels, entirely in memory. The returned object holds
    the verified payload bytes that ``build_dependency_view`` writes; there is no second read of any path,
    so no verification-to-extraction substitution window. Any failure rejects the whole dependency set."""
    if lock is None:
        lock, _raw = read_kernel_lock(contract=contract)
    if lock.get("wheelhouse_sha256") != contract["wheelhouse_sha256"]:
        raise _reject("the lock names another wheelhouse")
    data = read_wheelhouse(input_dir, contract=contract, owner_uid=owner_uid, hook=hook)
    z, names = zip_index(data, max_members=ARCHIVE_LIMITS["outer_members"], max_member_bytes=ARCHIVE_LIMITS["outer_member_bytes"],
                         max_total=ARCHIVE_LIMITS["outer_declared_total"], label=contract["wheelhouse_name"])
    expected = {contract["wheel_dir"] + le["wheel_filename"]: name for name, le in lock["distributions"].items()}
    wheels = {n for n in names if n.lower().endswith(".whl")}
    if wheels != set(expected):
        raise _reject(f"wheel members differ from the twelve approved wheels (missing={sorted(set(expected) - wheels)[:3]} "
                      f"additional={sorted(wheels - set(expected))[:3]})")
    budget = [0]
    payload: dict = {}
    dists: dict = {}
    for member, name in sorted(expected.items()):          # auxiliary members are never read
        wheel = read_member(z, names[member], limit=ARCHIVE_LIMITS["wheel_bytes"], budget=budget)
        p, entry = validate_wheel(name, lock["distributions"][name], wheel, contract=contract, budget=budget)
        for rel in p:
            if rel in payload:
                raise _reject(f"{rel!r} provided by two wheels")
        payload.update(p)
        dists[name] = entry
    if set(payload) != set(kb.lock_payload(lock)):
        raise _reject("validated payload differs from the lock payload")
    top: dict = {}
    for name, entry in dists.items():
        for rel in entry["payload"]:
            if top.setdefault(rel.split("/")[0], name) != name:
                raise _reject(f"{rel.split('/')[0]}: top-level shared by two distributions")
    bad = kb.top_level_violations(top, plan=contract["wheels"], import_names=contract["import_names"])
    if bad:
        raise _reject("; ".join(bad[:5]))
    tree = kb.tree_digest({rel: {"sha256": _sha(b)} for rel, b in payload.items()})
    if tree != contract["payload_tree_sha256"] or len(payload) != contract["payload_count"]:
        raise _reject("payload count or tree digest differs from the fixed contract")
    return {"lock": lock, "contract": contract, "payload": payload, "distributions": dists, "top_level": dict(sorted(top.items())),
            "tree_sha256": tree,
            "source": {"type": kb.DEPS_SOURCE_TYPE, "wheelhouse_name": contract["wheelhouse_name"],
                       "wheelhouse_sha256": _sha(data), "wheelhouse_size": len(data), "wheel_dir": contract["wheel_dir"],
                       "input_dir": input_dir}}


def build_dependency_view(verified: dict, dest: str, *, owner=(0, 0), interpreter=APPROVED_INTERPRETER,
                          hook=kb._noop) -> dict:
    """Write EXACTLY the verified payload (from ``load_verified_wheelhouse``, same in-memory bytes) into the
    fresh, empty, run-owned ``dest`` through the exclusive descriptor-relative ``DestTree`` (files ``0444``,
    directories ``0755``; no header, no RECORD, no script, no bytecode, no ``.pth``), then independently
    re-read the completed destination against the lock payload and the destination modes. The manifest
    (``kernel-deps-view/3``) is returned only after every check passed. Raises KernelBlocked."""
    lock, contract = verified["lock"], verified["contract"]
    try:
        ifd = kb.open_dir_path(os.path.dirname(os.path.realpath(interpreter)))
        try:
            idata, _ = kb.read_file_at(ifd, os.path.basename(os.path.realpath(interpreter)), max_bytes=256 << 20)
        finally:
            os.close(ifd)
    except (kb.TrustError, OSError) as exc:
        raise KernelBlocked(f"approved interpreter unreadable: {exc}") from None
    manifest = {"contract": kb.DEPS_VIEW_CONTRACT, "ok": True, "problems": [], "source": dict(verified["source"]),
                "lock": {"contract": kb.KERNEL_LOCK_CONTRACT, "sha256": contract["lock_sha256"], "status": kb.KERNEL_LOCK_STATUS,
                         "wheelhouse_sha256": lock["wheelhouse_sha256"], "path": kb.KERNEL_LOCK_REL},
                "interpreter": {"path": interpreter, "realpath": os.path.realpath(interpreter), "sha256": _sha(idata),
                                "flags": list(INTERPRETER_FLAGS)},
                "view": {"root": VIEW_DEPS, "file_mode": format(kb.VIEW_FILE_MODE, "04o"),
                         "dir_mode": format(kb.VIEW_DIR_MODE, "04o"), "owner": list(owner), "verified_after_write": True},
                "distributions": verified["distributions"], "top_level": verified["top_level"],
                "count": len(verified["payload"]), "tree_sha256": verified["tree_sha256"],
                "expected_tree_sha256": contract["payload_tree_sha256"]}
    bad = kb.dependency_manifest_problems(manifest, lock, contract=contract)     # fail closed before writing
    if bad:
        raise KernelBlocked("; ".join(bad[:5]))
    try:
        tree_w = kb.DestTree(dest, owner=owner)
    except kb.TrustError as exc:
        raise KernelBlocked(f"dependency view destination rejected: {exc}") from None
    try:
        for rel, data in sorted(verified["payload"].items()):
            tree_w.write(rel, data, kb.VIEW_FILE_MODE)
    except kb.TrustError as exc:
        raise KernelBlocked(f"dependency view write rejected: {exc}") from None
    finally:
        tree_w.close()
    try:
        vfd = kb.open_dir_path(dest)
        try:
            kb.verify_tree(vfd, kb.lock_payload(lock), hook=hook)
            modes = kb.view_mode_problems(vfd, kb.lock_payload(lock))
        finally:
            os.close(vfd)
    except (kb.TrustError, OSError) as exc:
        raise KernelBlocked(f"written dependency view failed re-verification: {exc}") from None
    if modes:
        raise KernelBlocked("; ".join(modes[:5]))
    return manifest
