"""IPC boundary probe (R1). Runs unprivileged under the seccomp profile "ipc" (AF_UNIX ALLOWED), so
that its negative results are attributable to the private filesystem view / network namespace and
not to seccomp.

Negative controls (parent-owned synthetic fixtures; must all be unreachable):
  stat(fixture dir), connect(pathname socket), connect(abstract socket), open(shm marker).
Positive controls (private to this probe): a pathname socket in its own scratch directory and an
abstract socket in the run's private network namespace, each accepting one connection; a POSIX
shared-memory attempt in /dev/shm (expected to fail: no writable /dev/shm exists in the view).
Never touches any real host path or service. Prints one JSON document.
"""
from __future__ import annotations

import errno
import json
import os
import secrets
import socket
import sys


def ename(e: OSError) -> str:
    return errno.errorcode.get(e.errno, str(e.errno))


def try_connect(addr) -> str:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(2)
    try:
        s.connect(addr)
        return "CONNECTED"
    except OSError as exc:
        return ename(exc)
    finally:
        s.close()


def positive(addr) -> str:
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        srv.bind(addr)
        srv.listen(1)
        r = try_connect(addr)
        if r == "CONNECTED":
            conn, _ = srv.accept()
            conn.close()
        return r
    except OSError as exc:
        return ename(exc)
    finally:
        srv.close()


def main() -> int:
    cfg = json.loads(sys.argv[sys.argv.index("--config") + 1])
    fx = cfg["fixture"]
    out: dict = {"probe": "ipc_probe", "checks": {}}
    c = out["checks"]
    neg = {}
    try:
        os.stat(fx["dir"])
        neg["fixture_dir_stat"] = "VISIBLE"
    except OSError as exc:
        neg["fixture_dir_stat"] = ename(exc)
    neg["pathname_socket_connect"] = try_connect(fx["socket"])
    neg["abstract_socket_connect"] = try_connect(bytes.fromhex(fx["abstract_hex"]).decode())
    try:
        os.close(os.open(fx["marker"], os.O_RDONLY))
        neg["shm_marker_open"] = "OPENED"
    except OSError as exc:
        neg["shm_marker_open"] = ename(exc)
    out["negative_controls"] = neg
    c["ipc_fixture_dir_unresolvable"] = neg["fixture_dir_stat"] == "ENOENT"
    c["ipc_fixture_pathname_socket_unreachable"] = neg["pathname_socket_connect"] in ("ENOENT", "ECONNREFUSED")
    c["ipc_fixture_abstract_socket_unreachable"] = neg["abstract_socket_connect"] == "ECONNREFUSED"
    c["ipc_fixture_shm_marker_unreachable"] = neg["shm_marker_open"] == "ENOENT"

    tag = secrets.token_hex(4)
    pos = {"own_pathname_socket": positive(os.path.join(cfg["scratch"], f"ipc-positive-{tag}.sock")),
           "own_abstract_socket": positive("\0empire-harness-positive-" + tag)}
    try:
        os.unlink(os.path.join(cfg["scratch"], f"ipc-positive-{tag}.sock"))
    except OSError:
        pass
    try:
        import _posixshmem  # CPython's shm_open wrapper (standard library)
        fd = _posixshmem.shm_open(f"/empire-harness-{tag}", os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        os.close(fd)
        _posixshmem.shm_unlink(f"/empire-harness-{tag}")
        pos["posix_shm_dev_shm"] = "CREATED"
    except OSError as exc:
        pos["posix_shm_dev_shm"] = ename(exc)
    out["positive_controls"] = pos
    c["ipc_private_positive_control"] = pos["own_pathname_socket"] == "CONNECTED" and pos["own_abstract_socket"] == "CONNECTED"
    c["ipc_no_writable_dev_shm"] = pos["posix_shm_dev_shm"] in ("ENOENT", "EROFS", "EACCES")
    out["ns"] = {k: os.readlink(f"/proc/self/ns/{k}") for k in ("mnt", "net", "pid", "ipc")}
    c["ipc_ns_differs_from_parent"] = out["ns"]["ipc"] != cfg["parent_ns"]["ipc"]
    with open("/proc/self/status") as fh:
        st = {l.split(":")[0]: l.split(":", 1)[1].strip() for l in fh if ":" in l}
    c["ipc_probe_unprivileged_with_filter"] = (os.getuid() != 0 and st.get("CapEff") == "0" * 16
                                               and st.get("NoNewPrivs") == "1" and st.get("Seccomp") == "2")
    out["ok"] = all(c.values())
    print(json.dumps(out, sort_keys=True))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
