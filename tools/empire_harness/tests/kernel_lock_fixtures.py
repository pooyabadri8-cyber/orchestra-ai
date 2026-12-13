"""Fixtures for the 01B-2A-R3 direct-wheel dependency tests (NOT EXECUTED in Stage 01B-2A-R3).

Standard library only; everything lives in memory or in disposable directories:

* ``SyntheticWheelhouse``: builds small but structurally faithful wheels (dist-info METADATA, WHEEL, RECORD;
  one platform wheel ``greenlet 3.5.6`` with the ``.data/headers/greenlet.h`` member) and an outer archive with
  the Wheelhouse R2 layout (``orchestra-kernel-wheelhouse-r2/wheels/`` plus an auxiliary file). It derives the
  matching lock and a contract of the same shape as ``kernel_bootstrap.KERNEL_CONTRACT``. Mutations can be
  applied to a wheel or to the outer archive; ``pin="mutated"`` derives lock and contract from the mutated
  artifacts (the reviewed reference itself pins the bad artifact: exercises the structural checks),
  ``pin="pristine"`` keeps the reviewed reference and only swaps the artifact (exercises identity checks).
* ``real_lock`` / ``real_manifest``: the REAL Architect lock shipped with the harness and a
  ``kernel-deps-view/3`` manifest derived from it (hash-only), for receipt-level and drift tests.

Nothing here installs, imports or executes a third-party package, and no real wheel bytes are needed.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import os
import stat
import struct
import zipfile

from empire_harness import kernel_bootstrap as kb

HARNESS_DIR = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
HEADER_BYTES = b"/* synthetic greenlet.h for tests */\n#define GREENLET_SYNTHETIC 1\n"
HEADER_PATH = "greenlet-3.5.6.data/headers/greenlet.h"
WHEEL_DIR = kb.KERNEL_WHEELHOUSE_WHEEL_DIR
DATE = (2026, 12, 12, 0, 0, 0)


def sha(b) -> str:
    return hashlib.sha256(b.encode() if isinstance(b, str) else b).hexdigest()


def rec_hash(data: bytes) -> str:
    return "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()


def _meta(name: str, ver: str) -> bytes:
    return f"Metadata-Version: 2.1\nName: {name}\nVersion: {ver}\n\n".encode()


def _wheel_file(tags: list, purelib: str) -> bytes:
    return ("Wheel-Version: 1.0\nGenerator: synthetic\nRoot-Is-Purelib: " + purelib + "\n"
            + "".join(f"Tag: {t}\n" for t in tags)).encode()


# name -> (version, filename tag string, expanded tags, purelib, {payload rel: bytes})
SYNTHETIC = {
    "alpha": ("1.0", "py3-none-any", ["py3-none-any"], "true",
              {"alpha/__init__.py": b"VALUE = 1\n", "alpha/mod.py": b"X = 2\n", "alpha/data/table.txt": b"resource\n"}),
    "greenlet": ("3.5.6", "cp313-cp313-manylinux_2_24_x86_64.manylinux_2_28_x86_64",
                 ["cp313-cp313-manylinux_2_24_x86_64", "cp313-cp313-manylinux_2_28_x86_64"], "false",
                 {"greenlet/__init__.py": b"G = 1\n", "greenlet/_greenlet.cpython-313-x86_64-linux-gnu.so": b"\x7fELF-synthetic",
                  "greenlet/greenlet.h": b"/* in-package header (ordinary payload) */\n"}),
    "single": ("2.0", "py3-none-any", ["py3-none-any"], "true", {"single.py": b"S = 3\n"}),
}


class Member:
    """One archive entry: name, bytes and ZIP attributes (all freely mutable by tests)."""

    def __init__(self, name, data=b"", *, mode=stat.S_IFREG | 0o644, create_system=3, compress=zipfile.ZIP_DEFLATED,
                 flag_bits=0, local_flag_bits=0, central_flag_bits=0):
        self.name, self.data, self.mode = name, data, mode
        self.create_system, self.compress = create_system, compress
        # 01B-2B-R1 (F02): general-purpose flag bits to OR into the SERIALIZED headers after writing.
        # ``flag_bits`` applies to both the local and the central header; the other two to one header only
        # (contradictory-header fixtures). zipfile.writestr resets ZipInfo.flag_bits, so setting them on the
        # ZipInfo before writing never reached the archive (the 01B-2B Z06 defect).
        self.flag_bits, self.local_flag_bits, self.central_flag_bits = flag_bits, local_flag_bits, central_flag_bits

    def info(self) -> zipfile.ZipInfo:
        zi = zipfile.ZipInfo(self.name, date_time=DATE)
        zi.external_attr = (self.mode & 0xFFFF) << 16
        zi.create_system = self.create_system
        zi.compress_type = self.compress
        return zi


class FixtureError(AssertionError):
    """A ZIP fixture could not be constructed with the condition it claims to contain."""


LOCAL_SIG, CENTRAL_SIG = b"PK\x03\x04", b"PK\x01\x02"


def central_records(data: bytes) -> list:
    """[(name, offset_of_central_record, local_header_offset)] by walking the serialized central directory."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        pos, count = z.start_dir, len(z.infolist())
    out = []
    for _ in range(count):
        if data[pos:pos + 4] != CENTRAL_SIG:
            raise FixtureError(f"no central directory record at {pos}")
        n, e, c = struct.unpack_from("<HHH", data, pos + 28)
        (local,) = struct.unpack_from("<I", data, pos + 42)
        out.append((data[pos + 46:pos + 46 + n].decode("utf-8"), pos, local))
        pos += 46 + n + e + c
    return out


def serialized_flags(data: bytes) -> dict:
    """{member name: (local header flag bits, central header flag bits)} read from the BYTES (not zipfile)."""
    out = {}
    for name, cpos, lpos in central_records(data):
        if data[lpos:lpos + 4] != LOCAL_SIG:
            raise FixtureError(f"no local header for {name!r} at {lpos}")
        out[name] = (struct.unpack_from("<H", data, lpos + 6)[0], struct.unpack_from("<H", data, cpos + 8)[0])
    return out


def set_serialized_flags(data: bytes, want: dict) -> bytes:
    """OR ``want[name] = (local_bits, central_bits)`` into the serialized headers, then prove it took effect."""
    if not want:
        return data
    buf = bytearray(data)
    seen = set()
    for name, cpos, lpos in central_records(data):
        if name not in want:
            continue
        seen.add(name)
        lb, cb = want[name]
        if buf[lpos:lpos + 4] != LOCAL_SIG:
            raise FixtureError(f"no local header for {name!r}")
        struct.pack_into("<H", buf, lpos + 6, struct.unpack_from("<H", buf, lpos + 6)[0] | lb)
        struct.pack_into("<H", buf, cpos + 8, struct.unpack_from("<H", buf, cpos + 8)[0] | cb)
    if seen != set(want):
        raise FixtureError(f"members not found in the archive: {sorted(set(want) - seen)}")
    out = bytes(buf)
    got = serialized_flags(out)
    for name, (lb, cb) in want.items():
        if (got[name][0] & lb) != lb or (got[name][1] & cb) != cb:
            raise FixtureError(f"flag bits did not reach the serialized headers of {name!r}")
    return out


def zip_bytes(members: list) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for m in members:
            z.writestr(m.info(), m.data)
    want = {m.name: (m.flag_bits | m.local_flag_bits, m.flag_bits | m.central_flag_bits)
            for m in members if m.flag_bits or m.local_flag_bits or m.central_flag_bits}
    return set_serialized_flags(buf.getvalue(), want)


def record_text(members: list, record_path: str) -> bytes:
    rows = [f"{m.name},{rec_hash(m.data)},{len(m.data)}" for m in members if not m.name.endswith("/")]
    rows.append(f"{record_path},,")
    return ("\n".join(rows) + "\n").encode()


class SyntheticWheelhouse:
    def __init__(self, spec=None):
        self.spec = copy.deepcopy(spec if spec is not None else SYNTHETIC)

    def filename(self, name: str) -> str:
        ver, ftags = self.spec[name][0], self.spec[name][1]
        return f"{kb.norm_dist(name)}-{ver}-{ftags}.whl"

    def dist_info(self, name: str) -> str:
        return f"{kb.norm_dist(name)}-{self.spec[name][0]}.dist-info"

    def wheel_members(self, name: str) -> list:
        """Pristine members of one wheel (payload, header for greenlet, METADATA, WHEEL; RECORD added later)."""
        ver, _ft, tags, purelib, files = self.spec[name]
        di = self.dist_info(name)
        ms = [Member(rel, data) for rel, data in files.items()]
        ms += [Member(f"{di}/METADATA", _meta(name, ver)), Member(f"{di}/WHEEL", _wheel_file(tags, purelib))]
        if (name, ver) == ("greenlet", "3.5.6"):
            ms.append(Member(HEADER_PATH, HEADER_BYTES))
        return ms

    def wheel(self, name: str, mutate=None) -> tuple[bytes, list]:
        """Wheel bytes. ``mutate(members, record_path)`` may edit the member list (RECORD row included,
        as the last element) after the pristine RECORD was computed; it may also recompute RECORD."""
        di = self.dist_info(name)
        ms = self.wheel_members(name)
        record_path = f"{di}/RECORD"
        ms.append(Member(record_path, record_text(ms, record_path)))
        if mutate:
            mutate(ms, record_path)
        return zip_bytes(ms), ms

    def outer(self, wheels: dict, mutate=None) -> bytes:
        ms = [Member("orchestra-kernel-wheelhouse-r2/README.txt", b"auxiliary; never read\n")]
        ms += [Member(WHEEL_DIR + fn, data, compress=zipfile.ZIP_STORED) for fn, data in sorted(wheels.items())]
        if mutate:
            mutate(ms)
        return zip_bytes(ms)

    def _lock_contract(self, wheels: dict, members: dict, outer: bytes) -> tuple[bytes, dict, dict]:
        header = dict(kb.GREENLET_HEADER, sha256=sha(HEADER_BYTES), size=len(HEADER_BYTES),
                      record_row=f"{HEADER_PATH},{rec_hash(HEADER_BYTES)},{len(HEADER_BYTES)}")
        dists, wtable, names = {}, {}, {}
        for name in self.spec:
            ver = self.spec[name][0]
            fn = self.filename(name)
            di = self.dist_info(name)
            rp = f"{di}/RECORD"
            files = {m.name: m.data for m in members[name] if not m.name.endswith("/")}
            payload = {r: {"sha256": sha(b), "size": len(b)} for r, b in files.items()
                       if r != rp and not r.split("/")[0].endswith(".data")}
            excluded = {r: {"sha256": sha(b), "size": len(b)} for r, b in files.items() if r.split("/")[0].endswith(".data")}
            tops = sorted({(r.split("/")[0][:-3] if r.split("/")[0].endswith(".py") else r.split("/")[0])
                           for r in payload if not r.startswith(di + "/")})
            dists[name] = {"version": ver, "wheel_filename": fn, "wheel_sha256": sha(wheels[fn]), "wheel_size": len(wheels[fn]),
                           "wheel_record_path": rp, "wheel_record_sha256": sha(files.get(rp, b"")), "import_names": tops,
                           "provenance_available": False, "provenance_cryptographically_verified": False,
                           "payload_files": payload, "excluded_data_files": excluded}
            wtable[name] = (ver, fn, sha(wheels[fn]))
            names[name] = tuple(tops)
        lock = {"contract": kb.KERNEL_LOCK_CONTRACT, "status": kb.KERNEL_LOCK_STATUS, "wheelhouse_sha256": sha(outer),
                "target": {"interpreter": kb.APPROVED_INTERPRETER, "platform": "Linux x86_64", "python": "CPython 3.13.18",
                           "glibc": "2.39"},
                "distributions": dists}
        raw = (json.dumps(lock, indent=2, sort_keys=True) + "\n").encode()
        payload_all = {r: e for d in dists.values() for r, e in d["payload_files"].items()}
        contract = {"lock_sha256": sha(raw), "wheels": wtable, "import_names": names, "payload_count": len(payload_all),
                    "payload_tree_sha256": kb.tree_digest(payload_all), "header": header, "wheelhouse_sha256": sha(outer),
                    "wheelhouse_size": len(outer), "wheel_dir": WHEEL_DIR, "wheelhouse_name": kb.KERNEL_WHEELHOUSE_NAME,
                    "view_owner": (os.getuid(), os.getgid())}
        return raw, json.loads(raw), contract

    def build(self, wheel_mut: dict | None = None, outer_mut=None, pin: str = "mutated"):
        """(outer bytes, lock bytes, lock, contract). ``wheel_mut``: {name: mutate(members, record_path)}."""
        wheel_mut = wheel_mut or {}
        pristine_w, pristine_m, mutated_w, mutated_m = {}, {}, {}, {}
        for name in self.spec:
            fn = self.filename(name)
            pristine_w[fn], pristine_m[name] = self.wheel(name)
            mutated_w[fn], mutated_m[name] = self.wheel(name, wheel_mut.get(name))
        pristine_outer = self.outer(pristine_w)
        outer = self.outer(mutated_w, outer_mut)
        if pin == "pristine":
            raw, lock, contract = self._lock_contract(pristine_w, pristine_m, pristine_outer)
        else:
            raw, lock, contract = self._lock_contract(mutated_w, mutated_m, outer)
        return outer, raw, lock, contract


def install_input(base: str, outer: bytes, *, name: str = kb.KERNEL_WHEELHOUSE_NAME) -> str:
    """Place the archive in a fresh input directory (owner: the test user, ``0755``/``0644``)."""
    d = os.path.join(base, "wheelhouse-input")
    os.makedirs(d, mode=0o755)
    os.chmod(d, 0o755)
    p = os.path.join(d, name)
    with open(p, "wb") as fh:
        fh.write(outer)
    os.chmod(p, 0o644)
    return d


def real_lock() -> tuple[bytes, dict]:
    with open(os.path.join(HARNESS_DIR, *kb.KERNEL_LOCK_REL.split("/")), "rb") as fh:
        raw = fh.read()
    return raw, json.loads(raw)


def finish_manifest(m: dict) -> dict:
    """Recompute every DERIVED field (count, top-level map, tree digests) from the per-distribution payload
    records: a forger who rehashes the whole manifest produces exactly this."""
    files, top = {}, {}
    for name, d in m["distributions"].items():
        for rel, e in d["payload"].items():
            files[rel] = e
            top.setdefault(rel.split("/")[0], name)
    tree = kb.tree_digest(files)
    m.update(top_level=dict(sorted(top.items())), count=len(files), tree_sha256=tree, expected_tree_sha256=tree)
    return m


def real_manifest(lock: dict | None = None) -> dict:
    """A self-consistent ``kernel-deps-view/3`` (direct-wheel) manifest for the REAL lock."""
    lock = lock if lock is not None else real_lock()[1]
    h = kb.GREENLET_HEADER
    dists = {}
    for name, le in lock["distributions"].items():
        ex = []
        if (name, le["version"]) == (h["distribution"], h["version"]):
            ex.append({"category": "excluded_data", "path": h["archive_path"], "scheme": h["scheme"], "sha256": h["sha256"],
                       "size": h["size"], "record_row": h["record_row"], "record_row_count": 1, "in_view": False})
        dists[name] = {"version": le["version"], "wheel_filename": le["wheel_filename"],
                       "wheel_member": kb.KERNEL_WHEELHOUSE_WHEEL_DIR + le["wheel_filename"], "wheel_sha256": le["wheel_sha256"],
                       "wheel_size": le["wheel_size"], "wheel_record_sha256": le["wheel_record_sha256"],
                       "record_rows": len(le["payload_files"]) + len(le["excluded_data_files"]) + 1,
                       "dist_info": kb.lock_dist_info(le), "import_names": sorted(le["import_names"]),
                       "payload": {rel: dict(e) for rel, e in le["payload_files"].items()}, "excluded": ex}
    m = {"contract": kb.DEPS_VIEW_CONTRACT, "ok": True, "problems": [],
         "source": {"type": kb.DEPS_SOURCE_TYPE, "wheelhouse_name": kb.KERNEL_WHEELHOUSE_NAME,
                    "wheelhouse_sha256": kb.KERNEL_WHEELHOUSE_SHA256, "wheelhouse_size": kb.KERNEL_WHEELHOUSE_SIZE,
                    "wheel_dir": kb.KERNEL_WHEELHOUSE_WHEEL_DIR, "input_dir": "/var/lib/orchestra-empire/kernel-wheelhouse"},
         "lock": {"contract": kb.KERNEL_LOCK_CONTRACT, "sha256": kb.KERNEL_LOCK_SHA256, "status": kb.KERNEL_LOCK_STATUS,
                  "wheelhouse_sha256": lock["wheelhouse_sha256"], "path": kb.KERNEL_LOCK_REL},
         "interpreter": {"path": kb.APPROVED_INTERPRETER, "realpath": kb.APPROVED_INTERPRETER, "sha256": "c" * 64,
                         "flags": list(kb.INTERPRETER_FLAGS)},
         "view": {"root": kb.VIEW_DEPS, "file_mode": "0444", "dir_mode": "0755", "owner": [0, 0], "verified_after_write": True},
         "distributions": dists}
    return finish_manifest(m)
