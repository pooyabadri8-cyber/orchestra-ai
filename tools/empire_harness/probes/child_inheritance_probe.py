"""Child/grandchild inheritance probe.

Level 0 (started by the harness) spawns level 1, which spawns level 2, using ordinary
subprocess creation (this also proves that the seccomp policy does not block normal process
creation). Every level reports uid, capabilities, NoNewPrivs, Seccomp, namespace IDs and the
result of two harmless forbidden calls (setns(-1,0) and unshare(0)) that the policy must deny.
"""
from __future__ import annotations

import ctypes
import errno
import json
import os
import subprocess
import sys


def _fds() -> list:
    out = []
    for n in os.listdir("/proc/self/fd"):
        try:
            os.fstat(int(n))
            out.append(int(n))
        except OSError:
            pass
    return sorted(out)


def snapshot(level: int) -> dict:
    with open("/proc/self/status") as fh:
        st = {l.split(":")[0]: l.split(":", 1)[1].strip() for l in fh if ":" in l}
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    calls = {}
    for label, nr, args in (("setns(-1,0)", 308, (-1, 0)), ("unshare(0)", 272, (0,))):
        ctypes.set_errno(0)
        r = libc.syscall(ctypes.c_long(nr), *[ctypes.c_long(a) for a in args])
        calls[label] = "OK(0)" if r == 0 else errno.errorcode.get(ctypes.get_errno(), "?")
    return {
        "level": level, "pid": os.getpid(), "uid": os.getuid(), "euid": os.geteuid(),
        "CapEff": st.get("CapEff"), "CapPrm": st.get("CapPrm"), "CapBnd": st.get("CapBnd"),
        "NoNewPrivs": st.get("NoNewPrivs"), "Seccomp": st.get("Seccomp"),
        "ns": {k: os.readlink(f"/proc/self/ns/{k}") for k in ("mnt", "net", "pid", "ipc")},
        "forbidden_calls": calls,
        "fds": _fds(),
        "cgroup": open("/proc/self/cgroup").read().split(),
    }


def main() -> int:
    level = int(sys.argv[sys.argv.index("--level") + 1]) if "--level" in sys.argv else 0
    me = snapshot(level)
    chain = [me]
    if level < 2:
        r = subprocess.run([sys.executable, "-I", "-B", os.path.realpath(__file__), "--level", str(level + 1)],
                           capture_output=True, text=True, timeout=60)
        if r.returncode != 0 and not r.stdout.strip():
            chain.append({"level": level + 1, "error": f"rc={r.returncode} {r.stderr[-300:]}"})
        else:
            chain.extend(json.loads(r.stdout)["chain"])
    if level > 0:
        print(json.dumps({"chain": chain}))
        return 0
    zero = "0000000000000000"
    ok = len(chain) == 3 and all(
        "error" not in x and x["uid"] != 0 and x["euid"] != 0 and x["CapEff"] == zero and x["CapPrm"] == zero
        and x["CapBnd"] == zero and x["NoNewPrivs"] == "1" and x["Seccomp"] == "2" and x["ns"] == me["ns"]
        and x["forbidden_calls"] == {"setns(-1,0)": "EPERM", "unshare(0)": "EPERM"}
        and x["cgroup"] == me["cgroup"]
        for x in chain)
    # descendants created by subprocess get stdio pipes only (close_fds); the level-0 payload itself
    # must start with stdio only (privilege_drop closes everything else before exec)
    ok = ok and me["fds"] == [0, 1, 2] and all(x.get("fds", [0, 1, 2])[:3] == [0, 1, 2] and len(x.get("fds", [])) <= 3 for x in chain[1:])
    print(json.dumps({"probe": "child_inheritance_probe", "chain": chain, "ok": ok}, sort_keys=True))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
