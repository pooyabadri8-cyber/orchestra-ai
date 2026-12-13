"""Network-namespace verification. Parsers and classification are pure; ``collect_state`` reads
/proc of the *current* network namespace and opens at most one socket per address family.

No route, interface, address or sysctl is ever changed. Loopback is never brought up: the
PostgreSQL smoke test uses a private Unix socket and listens on no TCP address.
"""
from __future__ import annotations

import errno
import os
import re
import socket

IPV6_DISABLED = "DISABLED"
IPV6_LOOPBACK_ONLY = "LOOPBACK_ONLY"
IPV6_EXTERNAL = "EXTERNALLY_ROUTED"
IPV6_UNKNOWN = "UNKNOWN"
IPV6_PASSING = (IPV6_DISABLED, IPV6_LOOPBACK_ONLY)

IPV6_PROC_FILES = ("/proc/net/ipv6_route", "/proc/net/if_inet6", "/proc/net/tcp6", "/proc/sys/net/ipv6")
DOC_ADDRESS = "2001:db8::1"  # RFC 3849 documentation prefix; never a real destination


# ------------------------------------------------------------------------------------- parsers

def _hex_ipv4(h: str) -> str:
    b = bytes.fromhex(h)[::-1]
    return ".".join(str(x) for x in b)


def parse_ipv4_routes(text: str) -> list[dict]:
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        # The kernel prints nothing at all (not even the header) when no IPv4 FIB table exists,
        # which is the case in a fresh network namespace with loopback down.
        return []
    if not lines[0].startswith("Iface"):
        raise ValueError("unexpected /proc/net/route header")
    out = []
    for l in lines[1:]:
        f = l.split()
        out.append({"iface": f[0], "destination": _hex_ipv4(f[1]), "gateway": _hex_ipv4(f[2]),
                    "flags": int(f[3], 16), "mask": _hex_ipv4(f[7])})
    return out


def ipv4_violations(routes: list[dict]) -> list[dict]:
    """Any route through a non-loopback interface, and any default route, is a violation."""
    return [r for r in routes if r["iface"] != "lo" or r["destination"] == "0.0.0.0"]


_HEX32 = re.compile(r"[0-9a-f]{32}")
_HEX8 = re.compile(r"[0-9a-f]{8}")
_HEX2 = re.compile(r"[0-9a-f]{2}")
_IFACE = re.compile(r"[A-Za-z0-9_.:@-]{1,15}")


def parse_ipv6_routes(text: str) -> list[dict]:
    """Strict parser for /proc/net/ipv6_route (R3 G3-B). Each non-empty line has exactly ten fields:
    dst(32 hex) dst_len(2 hex, 0..128) src(32 hex) src_len(2 hex, 0..128) next_hop(32 hex)
    metric refcnt use flags (8 hex each) iface. Anything else raises ValueError: malformed route
    evidence is never treated as an empty table."""
    out = []
    for n, l in enumerate(text.splitlines(), 1):
        f = l.split()
        if not f:
            continue
        if len(f) != 10:
            raise ValueError(f"ipv6_route line {n}: {len(f)} fields")
        dst, dlen, src, slen, nh, metric, ref, use, flags, iface = f
        if not (_HEX32.fullmatch(dst) and _HEX32.fullmatch(src) and _HEX32.fullmatch(nh)):
            raise ValueError(f"ipv6_route line {n}: malformed address field")
        if not (_HEX2.fullmatch(dlen) and _HEX2.fullmatch(slen)) or int(dlen, 16) > 128 or int(slen, 16) > 128:
            raise ValueError(f"ipv6_route line {n}: malformed prefix length")
        if not all(_HEX8.fullmatch(x) for x in (metric, ref, use, flags)):
            raise ValueError(f"ipv6_route line {n}: malformed numeric field")
        if not _IFACE.fullmatch(iface):
            raise ValueError(f"ipv6_route line {n}: malformed interface name")
        out.append({"destination": dst, "prefix_len": int(dlen, 16), "next_hop": nh, "iface": iface})
    return out


def ipv6_violations(routes: list[dict]) -> list[dict]:
    return [r for r in routes if r["iface"] != "lo" or (r["prefix_len"] == 0 and set(r["destination"]) == {"0"})]


def parse_proc_net_dev(text: str) -> list[str]:
    names = []
    for l in text.splitlines()[2:]:
        if ":" in l:
            names.append(l.split(":", 1)[0].strip())
    return names


def tcp_listeners(text: str) -> list[str]:
    """Local addresses of sockets in LISTEN state (st == 0A) from /proc/net/tcp."""
    out = []
    for l in text.splitlines()[1:]:
        f = l.split()
        if len(f) > 3 and f[3] == "0A":
            out.append(f[1])
    return out


# ------------------------------------------------------------------------------ classification

DOC_PROBE_NO_ROUTE = ("ENETUNREACH", "EHOSTUNREACH", "EADDRNOTAVAIL")
REASON_DISABLED = "kernel boot parameter ipv6.disable=1"
REASON_LOOPBACK = "AF_INET6 available; only loopback routes (or none); documentation address unreachable"
REASON_EXTERNAL = "non-loopback or default IPv6 route present"


def classify_ipv6(state: dict, cmdline: str | None = None, doc_probe: str | None = None) -> tuple[str, str]:
    """R3 G3-B classification over the RAW evidence. state keys: cmdline_disable, proc (path->bool),
    socket ('created' or errno name), routes_raw (exact text or None), routes (derived list or None).
    ``cmdline`` is the exact boot command line; ``doc_probe`` the documentation-address probe result
    (None while the probe has not been decided yet). Anything missing, malformed or contradictory is
    UNKNOWN; only DISABLED and LOOPBACK_ONLY pass."""
    proc, sock = state.get("proc"), state.get("socket")
    if not isinstance(proc, dict) or set(proc) != set(IPV6_PROC_FILES) or any(type(v) is not bool for v in proc.values()) \
            or not isinstance(sock, str) or type(state.get("cmdline_disable")) is not bool or "routes_raw" not in state:
        return IPV6_UNKNOWN, "incomplete IPv6 evidence"
    token = cmdline is not None and "ipv6.disable=1" in cmdline.split()
    if cmdline is not None and state["cmdline_disable"] is not token:
        return IPV6_UNKNOWN, "cmdline_disable contradicts the boot command line"
    raw, routes = state.get("routes_raw"), state.get("routes")
    if raw is not None and not isinstance(raw, str):
        return IPV6_UNKNOWN, "raw route evidence malformed"
    if token or state["cmdline_disable"]:
        if sock != "EAFNOSUPPORT":
            return IPV6_UNKNOWN, f"ipv6.disable=1 but AF_INET6 socket result {sock}"
        if any(proc.values()) or raw is not None or routes is not None:
            return IPV6_UNKNOWN, "ipv6.disable=1 but IPv6 proc/route evidence present"
        if doc_probe not in (None, "NOT ATTEMPTED"):
            return IPV6_UNKNOWN, f"documentation probe {doc_probe!r} while IPv6 disabled"
        return IPV6_DISABLED, REASON_DISABLED
    if sock != "created":
        return IPV6_UNKNOWN, f"AF_INET6 socket result {sock} without ipv6.disable=1"
    if not proc.get("/proc/net/ipv6_route") or raw is None:
        return IPV6_UNKNOWN, "AF_INET6 available but route table unavailable"
    try:
        parsed = parse_ipv6_routes(raw)
    except ValueError as exc:
        return IPV6_UNKNOWN, f"route table malformed: {exc}"
    if routes != parsed:
        return IPV6_UNKNOWN, "structured routes differ from the raw route table"
    if ipv6_violations(parsed):
        return IPV6_EXTERNAL, REASON_EXTERNAL
    if doc_probe is not None and doc_probe not in DOC_PROBE_NO_ROUTE:
        return IPV6_UNKNOWN, f"documentation-address probe result {doc_probe!r}"
    return IPV6_LOOPBACK_ONLY, REASON_LOOPBACK


def evaluate(state: dict) -> tuple[bool, list[str]]:
    """Fail-closed verdict over a collected network state."""
    fails = []
    if state.get("netns_private") is not True:
        fails.append("network namespace not proven private")
    ifaces = state.get("interfaces")
    if not isinstance(ifaces, list) or any(i != "lo" for i in ifaces):
        fails.append(f"non-loopback interface present: {ifaces}")
    v4 = state.get("ipv4_routes")
    if not isinstance(v4, list):
        fails.append("IPv4 route table unknown")
    elif ipv4_violations(v4):
        fails.append(f"external/default IPv4 route: {ipv4_violations(v4)}")
    if state.get("ipv6_status") not in IPV6_PASSING:
        fails.append(f"IPv6 status {state.get('ipv6_status')}: {state.get('ipv6_reason')}")
    if state.get("ipv6_status") == IPV6_LOOPBACK_ONLY and state.get("ipv6_doc_probe") not in DOC_PROBE_NO_ROUTE:
        fails.append(f"IPv6 documentation-address probe result {state.get('ipv6_doc_probe')!r}")
    return (not fails), fails


# ----------------------------------------------------------------------------- live collection

def _read(path: str) -> str | None:
    try:
        with open(path) as fh:
            return fh.read()
    except OSError:
        return None


def _read_exact(path: str) -> str | None:
    """Read text without newline translation, so the evidence is byte-exact."""
    try:
        with open(path, newline="") as fh:
            return fh.read()
    except OSError:
        return None


def _probe_doc_address() -> str:
    s = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
    s.setblocking(False)
    try:
        rc = s.connect_ex((DOC_ADDRESS, 9))
        return errno.errorcode.get(rc, str(rc)) if rc else "CONNECTED"
    finally:
        s.close()


def collect_state(parent_net_ns: str, *, ipv6_override: dict | None = None) -> dict:
    me = os.readlink("/proc/self/ns/net")
    cmdline = _read("/proc/cmdline") or ""
    state: dict = {
        "parent_net_ns": parent_net_ns,
        "child_net_ns": me,
        "netns_private": me != parent_net_ns,
        "interfaces": sorted({n for _, n in socket.if_nameindex()} | set(parse_proc_net_dev(_read("/proc/net/dev") or ""))),
        "cmdline": cmdline.strip(),
    }
    raw4 = _read("/proc/net/route")
    state["ipv4_routes"] = parse_ipv4_routes(raw4) if raw4 is not None else None
    state["tcp_listeners"] = tcp_listeners(_read("/proc/net/tcp") or "")

    v6 = {"cmdline_disable": "ipv6.disable=1" in cmdline.split(),
          "proc": {p: os.path.exists(p) for p in IPV6_PROC_FILES}}
    try:
        socket.socket(socket.AF_INET6, socket.SOCK_STREAM).close()
        v6["socket"] = "created"
    except OSError as exc:
        v6["socket"] = errno.errorcode.get(exc.errno, str(exc.errno))
    raw6 = _read_exact("/proc/net/ipv6_route")
    v6["routes_raw"] = raw6  # exact text (line endings preserved); None only when unreadable
    try:
        v6["routes"] = parse_ipv6_routes(raw6) if raw6 is not None else None
    except ValueError as exc:
        v6["routes"] = None
        v6["routes_parse_error"] = str(exc)
    if ipv6_override:  # fault injection: can only make the state worse
        v6.update(ipv6_override)
    status, reason = classify_ipv6(v6, cmdline.strip())
    # A single documentation-address probe, only when IPv6 exists and is loopback-only; the final
    # classification includes its result.
    state["ipv6_doc_probe"] = _probe_doc_address() if status == IPV6_LOOPBACK_ONLY else "NOT ATTEMPTED"
    status, reason = classify_ipv6(v6, cmdline.strip(), state["ipv6_doc_probe"])
    state.update({"ipv6": v6, "ipv6_status": status, "ipv6_reason": reason})
    return state
