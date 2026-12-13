"""Resource-containment probe (R2), unprivileged, seccomp profile "probe".

* cgroup membership: every controller line of /proc/self/cgroup must end in this run's cgroup tag.
* storage budgets: statvfs of the scratch tmpfs must report exactly the configured bytes/inodes.
* kernel enforcement on a tiny dedicated quota tmpfs (1 MiB / 16 inodes, never the real disk):
  write until ENOSPC (bytes) and create empty files until ENOSPC (inodes), then remove everything.
Prints one JSON document.
"""
from __future__ import annotations

import errno
import json
import os
import resource
import sys

CONTROLLERS = ("memory", "pids", "cpu", "cpuacct", "freezer")


def main() -> int:
    cfg = json.loads(sys.argv[sys.argv.index("--config") + 1])
    out: dict = {"probe": "resource_probe", "checks": {}}
    c = out["checks"]
    with open("/proc/self/cgroup") as fh:
        lines = fh.read().splitlines()
    member = {}
    for ctrl in CONTROLLERS:
        path = next((l.split(":", 2)[2] for l in lines if ctrl in l.split(":", 2)[1].split(",")), None)
        member[ctrl] = path
    out["cgroup"] = member
    c["res_cgroup_membership_all_controllers"] = all(p is not None and p.rstrip("/").endswith("/" + cfg["cgroup_tag"]) for p in member.values())

    st = os.statvfs(cfg["scratch"])
    out["scratch_statvfs"] = {"bytes": st.f_blocks * st.f_frsize, "inodes": st.f_files}
    c["res_scratch_budget_effective"] = (st.f_blocks * st.f_frsize == cfg["scratch_bytes"] and st.f_files == cfg["scratch_inodes"])

    q = cfg["quota"]
    qs = os.statvfs(q)
    out["quota_statvfs"] = {"bytes": qs.f_blocks * qs.f_frsize, "inodes": qs.f_files}
    written, err_b = 0, None
    path = os.path.join(q, "fill.bin")
    chunk = b"\0" * 65536
    with open(path, "wb", buffering=0) as fh:
        while written < 8 * cfg["quota_bytes"]:
            try:
                written += fh.write(chunk)
            except OSError as exc:
                err_b = errno.errorcode.get(exc.errno)
                break
    os.unlink(path)
    created, err_i = 0, None
    names = []
    while created < 8 * cfg["quota_inodes"]:
        n = os.path.join(q, f"i{created}")
        try:
            os.close(os.open(n, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            names.append(n)
            created += 1
        except OSError as exc:
            err_i = errno.errorcode.get(exc.errno)
            break
    for n in names:
        os.unlink(n)
    out["quota_bytes_test"] = {"written": written, "error": err_b, "limit": cfg["quota_bytes"]}
    out["quota_inode_test"] = {"created": created, "error": err_i, "limit": cfg["quota_inodes"]}
    c["res_quota_bytes_enforced"] = err_b == "ENOSPC" and written <= cfg["quota_bytes"]
    c["res_quota_inodes_enforced"] = err_i == "ENOSPC" and created < cfg["quota_inodes"]
    c["res_quota_fixture_cleaned"] = os.listdir(q) == []

    lim = {n: resource.getrlimit(getattr(resource, n)) for n in ("RLIMIT_AS", "RLIMIT_NOFILE", "RLIMIT_NPROC", "RLIMIT_FSIZE", "RLIMIT_CORE", "RLIMIT_CPU")}
    out["rlimits"] = lim
    c["res_per_process_ceilings_set"] = all(v[0] != resource.RLIM_INFINITY for v in lim.values())
    out["ok"] = all(c.values())
    print(json.dumps(out, sort_keys=True))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
