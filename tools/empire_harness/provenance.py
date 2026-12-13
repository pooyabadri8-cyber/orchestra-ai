"""Local-storage provenance gate (R3) for the run base, evidence directory and staging paths.

A path is accepted only if ALL of the following hold (the filesystem type alone is never enough):
* canonical absolute path; no component in its ancestry is a symlink;
* the kernel resolves it (``/proc/self/fdinfo`` mnt_id) to a mount whose type is in a conservative
  local allowlist (ext4, xfs), mounted read-write, that is NOT a bind of a sub-tree (mountinfo
  root field is "/") and not located at/under a platform-protected root;
* the mount source is a real block device node whose rdev equals the mount's major:minor, which is
  not a loop/nbd/rbd/network block device, and whose sysfs entry exists;
* the path's st_dev equals that device;
* no mount exists strictly beneath the path (no nested mounts);
* (for the run base) owned by root, a directory, not group/world-writable.
Explicitly rejected types include nfs/nfs4, cifs/smb3, 9p, virtiofs, fuse*, overlay, ceph,
glusterfs, afs, sshfs and anything unknown.
"""
from __future__ import annotations

import os
import stat

from empire_harness import mount_isolation
from empire_harness.common import PROTECTED_ROOTS, is_under

LOCAL_FS_ALLOWLIST = ("ext4", "xfs")
REMOTE_OR_SHARED = ("nfs", "nfs4", "cifs", "smb3", "smbfs", "9p", "virtiofs", "fuse", "fuseblk", "overlay",
                    "ceph", "glusterfs", "afs", "sshfs", "lustre", "gpfs", "beegfs", "davfs", "aufs")
REJECTED_BLOCK_PREFIXES = ("loop", "nbd", "rbd", "drbd", "md")  # md is local but not expected; reject unknown


def _dev_tuple(dev: str) -> tuple[int, int]:
    a, b = dev.split(":")
    return int(a), int(b)


def evaluate(path: str, mounts, *, resolved_mount_id: int | None, ancestry: list[dict], path_stat: dict | None,
             source_stat: dict | None, sysfs_block_name: str | None, require_root_owned: bool) -> dict:
    """Pure decision over collected facts (unit-testable with fixtures)."""
    fails: list[str] = []
    ev: dict = {"path": path}
    if not os.path.isabs(path) or os.path.normpath(path) != path:
        fails.append("path is not canonical/absolute")
    for a in ancestry:
        if a.get("is_symlink"):
            fails.append(f"symlink in ancestry: {a['path']}")
        if a.get("missing"):
            fails.append(f"missing ancestry component: {a['path']}")
    by_id = {m.mount_id: m for m in mounts}
    m = by_id.get(resolved_mount_id) if resolved_mount_id is not None else None
    if m is None:
        fails.append("cannot resolve the backing mount (unknown provenance)")
    else:
        ev["mount"] = m.as_dict()
        ev["mount_root_field"] = m.root
        base_type = m.fstype.split(".")[0]
        if m.fstype in REMOTE_OR_SHARED or base_type in REMOTE_OR_SHARED:
            fails.append(f"remote/shared/overlay filesystem type {m.fstype}")
        elif m.fstype not in LOCAL_FS_ALLOWLIST:
            fails.append(f"filesystem type {m.fstype} not in local allowlist {LOCAL_FS_ALLOWLIST}")
        if m.read_only:
            fails.append("backing mount is read-only")
        if m.root != "/":
            fails.append(f"backing mount is a bind of sub-tree {m.root!r} (alias)")
        if any(is_under(m.mountpoint, r) or is_under(r, m.mountpoint) and m.mountpoint != "/" for r in PROTECTED_ROOTS):
            fails.append(f"backing mount {m.mountpoint} aliases a protected root")
        if any(is_under(path, r) for r in PROTECTED_ROOTS):
            fails.append("path is under a protected root")
        nested = [x.mountpoint for x in mounts if x.mountpoint != path and is_under(x.mountpoint, path)]
        if nested:
            fails.append(f"nested mounts beneath path: {nested}")
        if path_stat is None:
            fails.append("path not stat-able")
        else:
            if (os.major(path_stat["st_dev"]), os.minor(path_stat["st_dev"])) != _dev_tuple(m.dev):
                fails.append("path st_dev differs from backing mount device (mount changed?)")
        if not m.source.startswith("/dev/"):
            fails.append(f"mount source {m.source!r} is not a device node")
        elif source_stat is None:
            fails.append("mount source device not stat-able")
        else:
            if not source_stat.get("is_block"):
                fails.append("mount source is not a block device")
            elif (os.major(source_stat["st_rdev"]), os.minor(source_stat["st_rdev"])) != _dev_tuple(m.dev):
                fails.append("block device rdev does not match mount major:minor")
        if sysfs_block_name is None:
            fails.append("no sysfs block entry for the device")
        elif sysfs_block_name.startswith(REJECTED_BLOCK_PREFIXES):
            fails.append(f"block device type {sysfs_block_name} rejected (loop/network/virtual)")
        ev["block_device"] = sysfs_block_name
    if require_root_owned and path_stat is not None:
        if not path_stat.get("is_dir"):
            fails.append("path is not a directory")
        if path_stat.get("st_uid") != 0:
            fails.append("path not owned by root")
        if path_stat.get("st_mode", 0) & 0o022:
            fails.append("path is group/world-writable")
    ev["failures"] = fails
    ev["ok"] = not fails
    return ev


def check(path: str, *, require_root_owned: bool = True, mountinfo_text: str | None = None) -> dict:
    """Live provenance check (read-only)."""
    try:
        mounts = mount_isolation.parse_mountinfo(mountinfo_text if mountinfo_text is not None else mount_isolation.read_mountinfo_text())
    except mount_isolation.MountinfoError as exc:
        return {"path": path, "ok": False, "failures": [f"malformed mountinfo: {exc}"]}
    ancestry = []
    cur = "/"
    for part in [p for p in path.split("/") if p]:
        cur = os.path.join(cur, part)
        try:
            st = os.lstat(cur)
            ancestry.append({"path": cur, "is_symlink": stat.S_ISLNK(st.st_mode)})
        except OSError:
            ancestry.append({"path": cur, "missing": True})
    try:
        st = os.lstat(path)
        pst = {"st_dev": st.st_dev, "st_uid": st.st_uid, "st_mode": st.st_mode, "is_dir": stat.S_ISDIR(st.st_mode), "st_ino": st.st_ino}
    except OSError:
        pst = None
    mid = mount_isolation.mount_id_at(path)
    m = next((x for x in mounts if x.mount_id == mid), None)
    sst = None
    sysname = None
    if m is not None and m.source.startswith("/dev/"):
        try:
            s = os.stat(m.source)
            sst = {"is_block": stat.S_ISBLK(s.st_mode), "st_rdev": s.st_rdev}
        except OSError:
            sst = None
        link = f"/sys/dev/block/{m.dev}"
        if os.path.exists(link):
            sysname = os.path.basename(os.path.realpath(link))
    rep = evaluate(path, mounts, resolved_mount_id=mid, ancestry=ancestry, path_stat=pst, source_stat=sst,
                   sysfs_block_name=sysname, require_root_owned=require_root_owned)
    rep["identity"] = {"st_dev": pst["st_dev"], "st_ino": pst["st_ino"]} if pst else None
    return rep
