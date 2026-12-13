"""Synthetic IPC fixtures owned by the trusted parent (R1).

Created only inside this run's own directory (never at a real host path):
* a listening AF_UNIX *pathname* socket   <run_root>/fixture/listener.sock
* a listening AF_UNIX *abstract* socket   "\\0empire-harness-fixture-<run_id>" (parent network namespace)
* a file-backed shared-memory marker      <run_root>/fixture/shm-marker (MAP_SHARED, random token)

The parent proves each one works (positive control) before the child starts and again after it
exits; the child must be unable to resolve/open/connect to any of them. No real host service,
socket or daemon is contacted at any point.
"""
from __future__ import annotations

import mmap
import os
import secrets
import socket


class Fixture:
    def __init__(self, run_root: str, run_id: str):
        self.dir = os.path.join(run_root, "fixture")
        self.sock_path = os.path.join(self.dir, "listener.sock")
        self.marker_path = os.path.join(self.dir, "shm-marker")
        self.abstract_name = f"empire-harness-fixture-{run_id}"
        self._token = secrets.token_hex(16)
        self._srv = self._abs = None
        self._map = None
        self._marker_fd = None

    def create(self) -> None:
        os.mkdir(self.dir, 0o700)
        self._srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._srv.bind(self.sock_path)
        self._srv.listen(8)
        self._abs = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._abs.bind("\0" + self.abstract_name)
        self._abs.listen(8)
        fd = os.open(self.marker_path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        os.ftruncate(fd, mmap.PAGESIZE)
        self._map = mmap.mmap(fd, mmap.PAGESIZE, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
        self._map[:32] = self._token.encode()
        self._marker_fd = fd

    def positive_control(self) -> dict:
        out = {}
        for name, addr in (("pathname_socket", self.sock_path), ("abstract_socket", "\0" + self.abstract_name)):
            c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            c.settimeout(2)
            try:
                c.connect(addr)
                out[name] = "CONNECTED"
            except OSError as exc:
                out[name] = f"FAILED({exc.errno})"
            finally:
                c.close()
        try:
            fd = os.open(self.marker_path, os.O_RDONLY | os.O_NOFOLLOW)
            try:
                m = mmap.mmap(fd, mmap.PAGESIZE, mmap.MAP_SHARED, mmap.PROT_READ)
                out["shm_marker"] = "TOKEN_MATCH" if m[:32] == self._token.encode() else "TOKEN_MISMATCH"
                m.close()
            finally:
                os.close(fd)
        except OSError as exc:
            out["shm_marker"] = f"FAILED({exc.errno})"
        out["ok"] = (out.get("pathname_socket") == "CONNECTED" and out.get("abstract_socket") == "CONNECTED"
                     and out.get("shm_marker") == "TOKEN_MATCH")
        return out

    def describe(self) -> dict:
        """What the child is told to look for (never the token)."""
        return {"dir": self.dir, "socket": self.sock_path, "marker": self.marker_path,
                "abstract_hex": ("\0" + self.abstract_name).encode().hex()}

    def close(self) -> dict:
        rep = {}
        for s in (self._srv, self._abs):
            if s is not None:
                s.close()
        if self._map is not None:
            self._map.close()
        if self._marker_fd is not None:
            os.close(self._marker_fd)
        for p in (self.sock_path, self.marker_path):
            try:
                os.unlink(p)
            except FileNotFoundError:
                pass
        try:
            os.rmdir(self.dir)
        except FileNotFoundError:
            pass
        rep["removed"] = not os.path.exists(self.dir)
        return rep
