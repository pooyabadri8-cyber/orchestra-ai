"""Route parsing and IPv6 classification (directive 13.1, 13.3)."""
import unittest

from empire_harness import network_isolation as ni

ROUTE_HDR = "Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\t\tMTU\tWindow\tIRTT\n"
PROC = {p: False for p in ni.IPV6_PROC_FILES}
PROC_ALL = {p: True for p in ni.IPV6_PROC_FILES}
V6_LO = "00000000000000000000000000000001 80 00000000000000000000000000000000 00 00000000000000000000000000000000 00000000 00000002 00000000 80200001       lo\n"
V6_DEFAULT_ETH = "00000000000000000000000000000000 00 00000000000000000000000000000000 00 fe800000000000000000000000000001 00000400 00000001 00000000 00000003     eth0\n"


class TestIPv4(unittest.TestCase):
    def test_empty_file_means_no_routes(self):
        self.assertEqual(ni.parse_ipv4_routes(""), [])

    def test_header_only(self):
        self.assertEqual(ni.parse_ipv4_routes(ROUTE_HDR), [])

    def test_bad_header_rejected(self):
        with self.assertRaises(ValueError):
            ni.parse_ipv4_routes("nonsense\nline\n")

    def test_default_and_non_loopback_detected(self):
        text = ROUTE_HDR + "eth0\t00000000\t0102A8C0\t0003\t0\t0\t0\t00000000\t0\t0\t0\n" \
                           "lo\t0000007F\t00000000\t0001\t0\t0\t0\t000000FF\t0\t0\t0\n"
        routes = ni.parse_ipv4_routes(text)
        self.assertEqual(routes[0]["destination"], "0.0.0.0")
        self.assertEqual(routes[0]["gateway"], "192.168.2.1")
        bad = ni.ipv4_violations(routes)
        self.assertEqual([r["iface"] for r in bad], ["eth0"])
        lo_default = ni.parse_ipv4_routes(ROUTE_HDR + "lo\t00000000\t00000000\t0001\t0\t0\t0\t00000000\t0\t0\t0\n")
        self.assertEqual(len(ni.ipv4_violations(lo_default)), 1, "a default route is a violation even via lo")


CMD_OFF = "quiet ipv6.disable=1"
CMD_ON = "quiet"


def v6(disabled=False, raw=None, proc=None, sock=None):
    if disabled:
        return {"cmdline_disable": True, "proc": dict(PROC), "socket": "EAFNOSUPPORT", "routes_raw": None, "routes": None}
    return {"cmdline_disable": False, "proc": dict(proc or PROC_ALL), "socket": sock or "created", "routes_raw": raw,
            "routes": ni.parse_ipv6_routes(raw) if raw is not None else None}


class TestIPv6(unittest.TestCase):
    def test_disabled_boot_param(self):
        s, why = ni.classify_ipv6(v6(disabled=True), CMD_OFF, "NOT ATTEMPTED")
        self.assertEqual(s, ni.IPV6_DISABLED)
        self.assertIn("ipv6.disable=1", why)

    def test_loopback_only(self):
        self.assertEqual(ni.classify_ipv6(v6(raw=V6_LO), CMD_ON, "ENETUNREACH")[0], ni.IPV6_LOOPBACK_ONLY)
        self.assertEqual(ni.classify_ipv6(v6(raw=V6_LO), CMD_ON)[0], ni.IPV6_LOOPBACK_ONLY, "probe not yet decided")

    def test_externally_routed(self):
        self.assertEqual(ni.classify_ipv6(v6(raw=V6_LO + V6_DEFAULT_ETH), CMD_ON, "NOT ATTEMPTED")[0], ni.IPV6_EXTERNAL)

    def test_unknown_cases(self):
        lo = v6(raw=V6_LO)
        cases = [
            ({}, CMD_ON, None),
            (v6(raw=None), CMD_ON, None),                                              # route table unreadable
            ({**v6(disabled=True), "socket": "created"}, CMD_OFF, None),               # token but socket works
            ({**v6(disabled=True)}, CMD_ON, None),                                     # flag contradicts cmdline
            (v6(raw=None, sock="EAFNOSUPPORT"), CMD_ON, None),                          # no token, socket unsupported
            ({**v6(disabled=True), "proc": {}}, CMD_OFF, None),                         # incomplete proc evidence
            ({**lo, "routes": []}, CMD_ON, "ENETUNREACH"),                              # structured != raw
            ({**lo, "routes_raw": "garbage\n", "routes": None}, CMD_ON, None),          # malformed raw
            (lo, CMD_ON, "CONNECTED"),                                                  # probe reached something
            ({k: v for k, v in lo.items() if k != "routes_raw"}, CMD_ON, None),        # raw evidence field absent
        ]
        for st, cmd, probe in cases:
            self.assertEqual(ni.classify_ipv6(st, cmd, probe)[0], ni.IPV6_UNKNOWN, st)

    def test_ipv6_route_parser_rejects_garbage(self):
        bad = V6_LO.split()
        for line in ("too few fields\n", " ".join(["0" * 31] + bad[1:]) + "\n", " ".join([bad[0], "81"] + bad[2:]) + "\n",
                     " ".join(bad[:5] + ["zzzzzzzz"] + bad[6:]) + "\n", " ".join(bad[:9] + ["e" * 20]) + "\n"):
            with self.assertRaises(ValueError):
                ni.parse_ipv6_routes(line)


class TestRawRouteRecording(unittest.TestCase):
    def test_read_exact_preserves_text_and_line_endings(self):
        import tempfile, os
        raw = V6_LO.replace("\n", "\r\n") + V6_LO
        with tempfile.NamedTemporaryFile("w", newline="", delete=False) as fh:
            fh.write(raw)
        try:
            self.assertEqual(ni._read_exact(fh.name), raw)
        finally:
            os.unlink(fh.name)
        self.assertIsNone(ni._read_exact("/nonexistent/ipv6_route"))

    def test_malformed_raw_is_unknown_not_empty(self):
        st = {"cmdline_disable": False, "proc": dict(PROC_ALL), "socket": "created", "routes_raw": "garbage", "routes": []}
        self.assertEqual(ni.classify_ipv6(st, CMD_ON, "ENETUNREACH")[0], ni.IPV6_UNKNOWN)


class TestEvaluate(unittest.TestCase):
    GOOD = {"netns_private": True, "interfaces": ["lo"], "ipv4_routes": [], "ipv6_status": ni.IPV6_DISABLED,
            "ipv6_reason": "x", "ipv6_doc_probe": "NOT ATTEMPTED"}

    def test_good(self):
        self.assertEqual(ni.evaluate(self.GOOD), (True, []))

    def test_fail_closed(self):
        for patch in ({"netns_private": False}, {"netns_private": None}, {"interfaces": ["lo", "eth0"]},
                      {"interfaces": None}, {"ipv4_routes": None}, {"ipv6_status": ni.IPV6_UNKNOWN},
                      {"ipv6_status": ni.IPV6_EXTERNAL},
                      {"ipv6_status": ni.IPV6_LOOPBACK_ONLY, "ipv6_doc_probe": "CONNECTED"}):
            ok, fails = ni.evaluate({**self.GOOD, **patch})
            self.assertFalse(ok, patch)
            self.assertTrue(fails)
        ok, _ = ni.evaluate({k: v for k, v in self.GOOD.items() if k != "ipv6_status"})
        self.assertFalse(ok, "missing IPv6 evidence must fail")


if __name__ == "__main__":
    unittest.main()
