"""Mount-table parsing (pure) and child-namespace-only mount operations (live).

The pure functions are unit-tested with fixtures. The live operations are only ever called by
``child_bootstrap`` after it has proven that its mount namespace differs from the parent's; every
operation re-runs that guard immediately before touching the mount table.
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
from dataclasses import dataclass, field

from empire_harness.common import (
    MASK_OPTIONS,
    MASK_SOURCE,
    MOUNT,
    PIVOT_ROOT,
    UMOUNT,
    is_under,
    path_depth,
)

_OCTAL = re.compile(r"\\([0-7]{3})")


class MountinfoError(ValueError):
    pass


def unescape(field_text: str) -> str:
    """Decode the octal escapes the kernel uses in mountinfo (space, tab, newline, backslash)."""
    return _OCTAL.sub(lambda m: chr(int(m.group(1), 8)), field_text)


@dataclass(frozen=True)
class Mount:
    mount_id: int
    parent_id: int
    dev: str
    root: str
    mountpoint: str
    mount_opts: tuple
    optional: tuple
    fstype: str
    source: str
    super_opts: tuple = field(default=())

    @property
    def read_only(self) -> bool:
        return "ro" in self.mount_opts

    @property
    def is_fuse(self) -> bool:
        return self.fstype == "fuse" or self.fstype.startswith("fuse.") or self.fstype == "fuseblk"

    @property
    def propagation_peers(self) -> tuple:
        return tuple(o for o in self.optional if o.startswith(("shared:", "master:")))

    def as_dict(self) -> dict:
        return {
            "mount_id": self.mount_id,
            "parent_id": self.parent_id,
            "dev": self.dev,
            "mountpoint": self.mountpoint,
            "mount_opts": ",".join(self.mount_opts),
            "optional": list(self.optional),
            "fstype": self.fstype,
            "source": self.source,
        }


def parse_mountinfo(text: str) -> list[Mount]:
    mounts = []
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        f = line.split(" ")
        try:
            sep = f.index("-", 6)
            mounts.append(
                Mount(
                    mount_id=int(f[0]),
                    parent_id=int(f[1]),
                    dev=f[2],
                    root=unescape(f[3]),
                    mountpoint=unescape(f[4]),
                    mount_opts=tuple(f[5].split(",")),
                    optional=tuple(x for x in f[6:sep] if x),
                    fstype=f[sep + 1],
                    source=unescape(f[sep + 2]),
                    super_opts=tuple(f[sep + 3].split(",")) if len(f) > sep + 3 else (),
                )
            )
        except (ValueError, IndexError) as exc:
            raise MountinfoError(f"malformed mountinfo line {lineno}: {line!r}") from exc
    if not mounts:
        raise MountinfoError("empty mountinfo")
    return mounts


def under_any(path: str, roots) -> bool:
    return any(is_under(path, r) for r in roots)


def protected_mounts(mounts, roots) -> list[Mount]:
    return [m for m in mounts if under_any(m.mountpoint, roots)]


def unmount_order(mounts) -> list[Mount]:
    """Deepest mountpoint first; for stacked mounts on one path, the newest (highest id) first."""
    return sorted(mounts, key=lambda m: (-path_depth(m.mountpoint), -m.mount_id))


def unexpected_fuse(mounts, roots) -> list[Mount]:
    return [m for m in mounts if m.is_fuse and not under_any(m.mountpoint, roots)]


def visible_fuse(mounts) -> list[Mount]:
    return [m for m in mounts if m.is_fuse]


def peers(mounts) -> list[dict]:
    return [{"mountpoint": m.mountpoint, "peers": list(m.propagation_peers)} for m in mounts if m.propagation_peers]


def shadowed_ids(mounts) -> set[int]:
    """Mounts covered by another mount on the same mountpoint (pure approximation; the live code
    uses the kernel's own answer through /proc/self/fdinfo)."""
    by_id = {m.mount_id: m for m in mounts}
    out = set()
    for m in mounts:
        p = by_id.get(m.parent_id)
        if p is not None and p.mountpoint == m.mountpoint:
            out.add(p.mount_id)
    return out


# --------------------------------------------------------------------------------------------
# Live helpers (read-only)
# --------------------------------------------------------------------------------------------

def read_mountinfo_text() -> str:
    with open("/proc/self/mountinfo") as fh:
        return fh.read()


def mount_id_at(path: str) -> int | None:
    """Ask the kernel which mount a path resolves to (mnt_id from /proc/self/fdinfo)."""
    try:
        fd = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        with open(f"/proc/self/fdinfo/{fd}") as fh:
            for line in fh:
                if line.startswith("mnt_id:"):
                    return int(line.split()[1])
    finally:
        os.close(fd)
    return None


def reachable_mounts(mounts) -> list[Mount]:
    """Mounts that path resolution actually lands on (not covered by another mount)."""
    return [m for m in mounts if mount_id_at(m.mountpoint) == m.mount_id]


def writable_inventory(mounts) -> list[dict]:
    return [m.as_dict() for m in reachable_mounts(mounts) if not m.read_only]


def path_state(path: str) -> dict:
    entry = {"path": path, "exists": os.path.lexists(path)}
    if not entry["exists"]:
        return entry
    entry["access_W_OK"] = os.access(path, os.W_OK)
    try:
        entry["listdir"] = sorted(os.listdir(path))
    except OSError as exc:
        entry["listdir_error"] = exc.errno
    st = os.statvfs(path)
    entry["statvfs_readonly"] = bool(st.f_flag & os.ST_RDONLY)
    entry["mount_id"] = mount_id_at(path)
    return entry


# --------------------------------------------------------------------------------------------
# Live mount operations (child namespace only)
# --------------------------------------------------------------------------------------------

class MountOps:
    """Fixed, reviewed mount operations. ``guard`` must raise if the current mount namespace is
    the parent's; it runs before every single operation."""

    def __init__(self, guard, log):
        self._guard = guard
        self._log = log
        self.history: list[dict] = []

    def _run(self, argv: list[str]) -> int:
        self._guard()
        proc = subprocess.run(argv, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"})
        rec = {"argv": argv, "rc": proc.returncode, "stderr": proc.stderr.strip()[-400:]}
        self.history.append(rec)
        self._log(f"{' '.join(argv)} -> rc={proc.returncode}")
        return proc.returncode

    def make_rprivate(self) -> int:
        return self._run([MOUNT, "--make-rprivate", "/"])

    def unmount(self, mountpoint: str) -> int:
        if not mountpoint.startswith("/"):
            raise ValueError("relative mountpoint")
        return self._run([UMOUNT, mountpoint])

    def mask(self, directory: str) -> int:
        return self._run([MOUNT, "-t", "tmpfs", "-o", MASK_OPTIONS, MASK_SOURCE, directory])

    def bind_self(self, directory: str) -> int:
        return self._run([MOUNT, "--bind", directory, directory])

    def seal_readonly(self, m: Mount) -> int:
        keep = [o for o in m.mount_opts if o in ("nosuid", "nodev", "noexec", "noatime", "nodiratime", "relatime", "strictatime")]
        if "nosuid" not in keep:
            keep.append("nosuid")
        opts = ",".join(["remount", "bind", "ro", *keep])
        return self._run([MOUNT, "-o", opts, m.mountpoint])

    # -- private root construction (R1) ---------------------------------------------------------
    def tmpfs(self, target: str, opts: str, source: str = "empire-harness") -> int:
        return self._run([MOUNT, "-t", "tmpfs", "-o", opts, source, target])

    def bind(self, src: str, dst: str) -> int:
        return self._run([MOUNT, "--bind", src, dst])

    def remount_bind(self, target: str, flags: str) -> int:
        return self._run([MOUNT, "-o", f"remount,bind,{flags}", target])

    def proc(self, target: str) -> int:
        return self._run([MOUNT, "-t", "proc", "-o", "nosuid,nodev,noexec,hidepid=0", "proc", target])

    def pivot(self, new_root: str, put_old: str) -> int:
        return self._run([PIVOT_ROOT, new_root, put_old])

    def umount_lazy(self, target: str) -> int:
        return self._run([UMOUNT, "-l", target])


def scan_for_sockets(root: str = "/", skip=("/proc",), limit: int = 1_000_000) -> dict:
    """Walk the (private) view without following symlinks and report every socket inode found.
    Bounded: an incomplete scan is reported as such and must be treated as a failure."""
    found, entries, complete, unreadable = [], 0, True, []
    stack = [root]
    while stack:
        d = stack.pop()
        if any(is_under(d, s) for s in skip):
            continue
        try:
            with os.scandir(d) as it:
                for e in it:
                    entries += 1
                    if entries > limit:
                        complete = False
                        stack.clear()
                        break
                    try:
                        st = e.stat(follow_symlinks=False)
                    except OSError:
                        unreadable.append(e.path)
                        continue
                    if stat.S_ISSOCK(st.st_mode):
                        found.append(e.path)
                    elif stat.S_ISDIR(st.st_mode):
                        stack.append(e.path)
        except OSError:
            unreadable.append(d)
    return {"sockets": sorted(found), "entries": entries, "complete": complete, "unreadable_count": len(unreadable),
            "unreadable_sample": sorted(unreadable)[:20]}
