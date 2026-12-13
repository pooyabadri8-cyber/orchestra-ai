"""Strict /proc/self/mountinfo parsing and the reviewed private-root mount policy (Stage 01B-1-R3, G3-B).

Used by the producer-side semantic verifier (receipt_semantics.py) to verify the RAW child mount
tables of a run, instead of trusting hashes or copied labels. The independent verifier carries its
own, separately written parser and policy; a unit test keeps the two policies equal.

Policy (taken from the reviewed R2 implementation and its evidence):

* inherited table: well-formed; FUSE only at or beneath a protected root;
* after masking: every protected root that the bootstrap masked (``mask_results == 0``) — and every
  protected root that had any inherited mount at or beneath it — carries exactly one tiny read-only
  tmpfs mask (source ``empire-harness-mask``; ``ro,nosuid,nodev,noexec``; superblock ``size=4k`` and
  ``mode=555``); no other mount remains at or beneath a protected root; the inherited mounts at or
  beneath protected roots are gone and every other inherited mount is still present; no FUSE at all;
* final private root: the exact mode-specific mountpoint set, per-mountpoint filesystem type, source,
  mount root and required/forbidden flags, no propagation peers, no FUSE, nothing under a protected
  or forbidden path.

Stacked mounts on one path (e.g. two /proc) are legitimate Linux state; duplicate mount IDs are not.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

PROTECTED_ROOTS = ("/mnt/attach", "/mnt/user-data", "/mnt/project")
FORBIDDEN_FINAL = ("/mnt", "/run", "/var", "/root", "/home", "/opt", "/sys", "/dev/shm", "/.oldroot")
MASK_SOURCE = "empire-harness-mask"
MASK_MOUNT_FLAGS = ("ro", "nosuid", "nodev", "noexec")
MASK_SUPER = ("size=4k", "mode=555")
DEV_NODES = ("null", "zero", "full", "random", "urandom")

# mountpoint -> (fstype, source or None, mount-root or None, required flags, forbidden flags)
_RO_NN = ("ro", "nosuid", "nodev")
_DEV = ("ro", "nosuid", "noexec")
FINAL_POLICY_SELF_TEST = {
    "/": ("tmpfs", "empire-harness-root", "/", _RO_NN, ("rw",)),
    "/usr": ("ext4", None, "/usr", _RO_NN, ("rw",)),
    "/dev": ("tmpfs", "empire-harness-dev", "/", _DEV, ("rw",)),
    "/proc": ("proc", "proc", "/", ("ro", "nosuid", "nodev", "noexec"), ("rw",)),
    "/harness/snapshot": ("ext4", None, None, _RO_NN, ("rw",)),
    "/harness/scratch": ("tmpfs", "empire-harness-scratch", "/", ("rw", "nosuid", "nodev"), ("ro",)),
    "/harness/quota": ("tmpfs", "empire-harness-quota", "/", ("rw", "nosuid", "nodev", "noexec"), ("ro",)),
    **{f"/dev/{n}": ("devtmpfs", "devtmpfs", f"/{n}", _DEV, ("rw",)) for n in DEV_NODES},
}
FINAL_POLICY_PG = {**FINAL_POLICY_SELF_TEST,
                   "/harness/pg": ("tmpfs", "empire-harness-pg", "/", ("rw", "nosuid", "nodev"), ("ro",))}


# kernel-foundation (01B-2A-R1 / F03): the PG policy plus the independent, non-executable trust tmpfs
FINAL_POLICY_KF = {**FINAL_POLICY_PG,
                   "/harness/trust": ("tmpfs", "empire-harness-trust", "/", ("rw", "nosuid", "nodev", "noexec"), ("ro",))}


def final_policy(mode: str) -> dict:
    if mode == "kernel-foundation":
        return FINAL_POLICY_KF
    return FINAL_POLICY_PG if mode == "postgres-smoke" else FINAL_POLICY_SELF_TEST


class MountinfoSyntaxError(ValueError):
    pass


@dataclass(frozen=True)
class Entry:
    mount_id: int
    parent_id: int
    dev: str
    root: str
    mountpoint: str
    opts: tuple
    optional: tuple
    fstype: str
    source: str
    super_opts: tuple

    @property
    def fuse(self) -> bool:
        return self.fstype in ("fuse", "fuseblk") or self.fstype.startswith("fuse.")


_ESC = re.compile(r"\\(.{0,3})")
_ALLOWED_ESC = {"040": " ", "011": "\t", "012": "\n", "134": "\\"}
_DEV_RE = re.compile(r"\d+:\d+")
_OPTIONAL_RE = re.compile(r"(shared|master|propagate_from):\d+|unbindable")


def _unescape(field: str, lineno: int) -> str:
    def rep(m):
        code = m.group(1)
        if code not in _ALLOWED_ESC:
            raise MountinfoSyntaxError(f"line {lineno}: malformed escape \\{code!r}")
        return _ALLOWED_ESC[code]
    return _ESC.sub(rep, field)


def parse(text: str) -> list[Entry]:
    """Strict parser. Raises MountinfoSyntaxError on any malformed line, invalid id/device, missing
    separator, bad optional field, malformed escape, duplicate mount id or empty table."""
    if not isinstance(text, str):
        raise MountinfoSyntaxError("mountinfo is not text")
    out, ids = [], set()
    for n, line in enumerate(text.split("\n"), 1):
        if line == "":
            continue
        f = line.split(" ")
        if "" in f:
            raise MountinfoSyntaxError(f"line {n}: empty field")
        try:
            sep = f.index("-", 6)
        except ValueError:
            raise MountinfoSyntaxError(f"line {n}: missing '-' separator") from None
        if len(f) != sep + 4:
            raise MountinfoSyntaxError(f"line {n}: expected fstype, source and super options after '-'")
        if not (f[0].isdigit() and f[1].isdigit()) or not _DEV_RE.fullmatch(f[2]):
            raise MountinfoSyntaxError(f"line {n}: invalid mount id, parent id or device")
        optional = tuple(f[6:sep])
        if any(not _OPTIONAL_RE.fullmatch(o) for o in optional):
            raise MountinfoSyntaxError(f"line {n}: malformed optional field")
        root, mp = _unescape(f[3], n), _unescape(f[4], n)
        if not root.startswith("/") or not mp.startswith("/"):
            raise MountinfoSyntaxError(f"line {n}: root/mountpoint not absolute")
        e = Entry(int(f[0]), int(f[1]), f[2], root, mp, tuple(f[5].split(",")), optional, f[sep + 1],
                  _unescape(f[sep + 2], n), tuple(f[sep + 3].split(",")))
        if e.mount_id in ids:
            raise MountinfoSyntaxError(f"line {n}: duplicate mount id {e.mount_id}")
        ids.add(e.mount_id)
        out.append(e)
    if not out:
        raise MountinfoSyntaxError("empty mountinfo")
    return out


def at_or_under(path: str, root: str) -> bool:
    """Exact path-component comparison: /mnt/attachment is NOT under /mnt/attach."""
    return path == root or path.startswith(root.rstrip("/") + "/")


def _protected(path: str) -> bool:
    return any(at_or_under(path, r) for r in PROTECTED_ROOTS)


def check_inherited(entries) -> list[str]:
    return [f"inherited FUSE mount outside protected roots: {e.mountpoint}" for e in entries if e.fuse and not _protected(e.mountpoint)]


def _mask_ok(v) -> bool:
    return type(v) is int and v == 0


def _mask_absent(v) -> bool:
    return type(v) is str and v == "absent"


def check_after_masking(inherited, masked, mask_results: dict) -> list[str]:
    errs = []
    if not isinstance(mask_results, dict) or set(mask_results) != set(PROTECTED_ROOTS):
        return ["mask_results missing or not keyed by exactly the protected roots"]
    represented = {r for r in PROTECTED_ROOTS if any(at_or_under(e.mountpoint, r) for e in inherited)}
    for r in PROTECTED_ROOTS:
        mr = mask_results[r]
        # R3 audit F04: only the literal integer 0 (not False, not 0.0) or the literal string
        # "absent" is a valid mask result. Python's False == 0 must never pass as success.
        if not (_mask_ok(mr) or _mask_absent(mr)):
            errs.append(f"mask result for {r} is {mr!r} ({type(mr).__name__}); only int 0 or 'absent' are valid")
        if r in represented and not _mask_ok(mr):
            errs.append(f"{r} had inherited mounts but was not masked")
    required = {r for r in PROTECTED_ROOTS if _mask_ok(mask_results.get(r))} | represented
    for r in PROTECTED_ROOTS:
        here = [e for e in masked if at_or_under(e.mountpoint, r)]
        if r not in required:
            if here:
                errs.append(f"mount present under unmasked/absent protected root {r}")
            continue
        masks = [e for e in here if e.mountpoint == r]
        if len(masks) != 1 or len(here) != 1:
            errs.append(f"{r}: expected exactly one mask and nothing beneath it, found {[e.mountpoint for e in here]}")
            continue
        m = masks[0]
        if m.fstype != "tmpfs" or m.source != MASK_SOURCE:
            errs.append(f"{r}: mask is {m.fstype}/{m.source}, not tmpfs/{MASK_SOURCE}")
        if not all(x in m.opts for x in MASK_MOUNT_FLAGS) or "rw" in m.opts:
            errs.append(f"{r}: mask mount flags {m.opts} lack {MASK_MOUNT_FLAGS} or are writable")
        if not all(x in m.super_opts for x in MASK_SUPER):
            errs.append(f"{r}: mask superblock options {m.super_opts} lack {MASK_SUPER}")
    if any(e.fuse for e in masked):
        errs.append(f"FUSE mount remains after masking: {[e.mountpoint for e in masked if e.fuse]}")
    # Mount ids are recycled by the kernel (a mask may receive the id of an unmounted platform mount),
    # so records are compared by identity (id, mountpoint, device, fstype, source).
    key = lambda e: (e.mount_id, e.mountpoint, e.dev, e.fstype, e.source)  # noqa: E731
    kept = {key(e) for e in inherited if not _protected(e.mountpoint)}
    gone = {key(e) for e in inherited if _protected(e.mountpoint)}
    now = {key(e) for e in masked}
    masks = {key(e) for e in masked if e.mountpoint in PROTECTED_ROOTS}
    if gone & now:
        errs.append("inherited mounts under protected roots were not removed")
    if kept - now:
        errs.append(f"inherited mounts outside protected roots disappeared during masking: {sorted(k[1] for k in kept - now)}")
    if now - kept - masks:
        errs.append(f"mounts other than the masks were added during masking: {sorted(k[1] for k in now - kept - masks)}")
    return errs


def check_final(entries, mode: str) -> tuple[list[str], list[str]]:
    """Returns (errors, sorted mountpoints)."""
    errs = []
    pol = final_policy(mode)
    mps = [e.mountpoint for e in entries]
    if len(mps) != len(set(mps)):
        errs.append(f"duplicate/stacked mountpoints in the final view: {sorted({m for m in mps if mps.count(m) > 1})}")
    if set(mps) != set(pol):
        errs.append(f"final mountpoint set differs: missing {sorted(set(pol) - set(mps))} extra {sorted(set(mps) - set(pol))}")
    for e in entries:
        if e.fuse:
            errs.append(f"FUSE in final view: {e.mountpoint}")
        if any(o.startswith(("shared:", "master:")) for o in e.optional):
            errs.append(f"propagation peer on final mount {e.mountpoint}: {e.optional}")
        if _protected(e.mountpoint) or any(at_or_under(e.mountpoint, f) for f in FORBIDDEN_FINAL):
            errs.append(f"forbidden or protected path mounted in final view: {e.mountpoint}")
        spec = pol.get(e.mountpoint)
        if spec is None:
            continue
        fstype, source, root, need, forbid = spec
        if e.fstype != fstype:
            errs.append(f"{e.mountpoint}: filesystem {e.fstype}, expected {fstype}")
        if source is not None and e.source != source:
            errs.append(f"{e.mountpoint}: source {e.source}, expected {source}")
        if root is not None and e.root != root:
            errs.append(f"{e.mountpoint}: mount root {e.root}, expected {root}")
        if e.mountpoint == "/harness/snapshot" and not e.root.endswith("/snapshot"):
            errs.append("/harness/snapshot is not a bind of the run snapshot")
        missing = [x for x in need if x not in e.opts]
        bad = [x for x in forbid if x in e.opts]
        if missing or bad:
            errs.append(f"{e.mountpoint}: mount flags {e.opts} missing {missing} / forbidden {bad}")
    return errs, sorted(set(mps))
