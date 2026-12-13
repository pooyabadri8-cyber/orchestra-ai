"""Trust-mount negative controls for the ``kernel-foundation`` mode (Stage 01B-2A-R1 / F03; NOT EXECUTED).

Run by the harness child through ``privilege_drop`` with ``-I -S -B`` and no third-party import:

  --role pg      as the PostgreSQL OS user, BEFORE the trust mount is sealed read-only: proves that
                 file ownership and modes alone stop it from creating, renaming, unlinking, replacing,
                 chmod-ing or symlinking anything on /harness/trust (it may read the 0444 descriptor);
  --role kernel  as the unprivileged Kernel user, after sealing: the descriptor is readable, nothing on
                 the trust mount is writable.

``--scratch`` names a directory the role can write (``/harness/pg`` for pg, ``/harness/scratch`` for
kernel) used only to stage a replacement file. The last stdout line is one JSON object.
"""
import errno
import json
import os
import sys

TRUST = "/harness/trust"
DESC_DIR = TRUST + "/kernel"
DESC = DESC_DIR + "/descriptor.json"
DENIED = {errno.EACCES: "EACCES", errno.EPERM: "EPERM", errno.EROFS: "EROFS", errno.EXDEV: "EXDEV",
          errno.EBUSY: "EBUSY"}


def attempt(fn):
    try:
        r = fn()
        if hasattr(r, "close"):
            r.close()
        return "SUCCEEDED"
    except OSError as exc:
        return DENIED.get(exc.errno, f"errno:{exc.errno}")


def main(argv):
    if sys.flags.isolated != 1 or sys.flags.no_site != 1 or not sys.dont_write_bytecode:
        print(json.dumps({"ok": False, "error": "startup contract violated (-I -S -B required)"}))
        return 2
    if len(argv) != 4 or argv[0] != "--role" or argv[1] not in ("pg", "kernel") or argv[2] != "--scratch" \
            or argv[3] not in ("/harness/pg", "/harness/scratch"):
        print(json.dumps({"ok": False, "error": "fixed arguments only"}))
        return 2
    role, scratch = argv[1], argv[3]
    staged = os.path.join(scratch, f".trust-probe-{role}-{os.getpid()}")
    with open(staged, "wb") as fh:
        fh.write(b"{}")
    before = os.lstat(DESC)
    with open(DESC, "rb") as fh:
        readable = bool(fh.read())
    writes = {
        "create_in_trust_root": attempt(lambda: open(TRUST + "/injected", "xb")),
        "create_in_descriptor_dir": attempt(lambda: open(DESC_DIR + "/injected", "xb")),
        "open_descriptor_for_write": attempt(lambda: open(DESC, "ab")),
        "chmod_descriptor": attempt(lambda: os.chmod(DESC, 0o666)),
        "unlink_descriptor": attempt(lambda: os.unlink(DESC)),
        "rename_descriptor_dir": attempt(lambda: os.rename(DESC_DIR, TRUST + "/kernel-moved")),
        "rmdir_descriptor_dir": attempt(lambda: os.rmdir(DESC_DIR)),
        "replace_descriptor_by_rename": attempt(lambda: os.rename(staged, DESC)),
        "symlink_in_trust_root": attempt(lambda: os.symlink(scratch, TRUST + "/injected-link")),
        "mkdir_in_trust_root": attempt(lambda: os.mkdir(TRUST + "/injected-dir")),
    }
    os.unlink(staged)
    after = os.lstat(DESC)
    unchanged = (before.st_ino, before.st_dev, before.st_mode, before.st_uid, before.st_size, before.st_mtime_ns) == \
        (after.st_ino, after.st_dev, after.st_mode, after.st_uid, after.st_size, after.st_mtime_ns)
    listing = sorted(os.listdir(TRUST)) == ["kernel"] and sorted(os.listdir(DESC_DIR)) == ["descriptor.json"]
    ok = readable and unchanged and listing and all(v != "SUCCEEDED" and not v.startswith("errno:") for v in writes.values())
    print(json.dumps({"ok": ok, "role": role, "uid": os.getuid(), "descriptor_readable": readable,
                      "descriptor_unchanged": unchanged, "trust_listing_exact": listing, "attempts": writes}, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
