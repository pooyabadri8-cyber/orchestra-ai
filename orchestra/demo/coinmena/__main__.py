"""CoinMENA demo.

    python -m orchestra.demo.coinmena build [--live] [--approval gate|autopilot] [--out demo/coinmena]
    python -m orchestra.demo.coinmena approve --by "Name" [--package visual-pulse]
    python -m orchestra.demo.coinmena reject --by "Name" --reason "..." [--package visual-movers]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .data import ROOT
from .pipeline import decide_all, run

DEFAULT_OUT = ROOT / "demo" / "coinmena"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m orchestra.demo.coinmena")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="run the whole team and stop at the approval gate")
    b.add_argument("--live", action="store_true", help="fetch fresh data instead of the saved capture")
    b.add_argument("--snapshot", type=Path)
    b.add_argument("--approval", choices=("gate", "autopilot"),
                   help="gate: a person approves (default in demo.yaml); autopilot: approve what passed every check")
    for name in ("approve", "reject"):
        p = sub.add_parser(name)
        p.add_argument("--by", required=True, help="who decides (recorded in the audit log)")
        p.add_argument("--package", help="one package (default: all)")
        if name == "reject":
            p.add_argument("--reason", required=True)
    for p in sub.choices.values():
        p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    if a.cmd == "build":
        st = run(a.out, live=a.live, snapshot=a.snapshot, approval=a.approval)
        for s in st["steps"]:
            print(f"[{s['status']:>7}] {s['agent']}: {'; '.join(s['outputs'])}")
        print(f"\nOpen {a.out / 'index.html'}")
        return 0
    done = decide_all(a.out, "approved" if a.cmd == "approve" else "rejected", a.by, package=a.package,
                      reason=getattr(a, "reason", None))
    print("\n".join(done) or "nothing to decide")
    print(f"\nOpen {a.out / 'index.html'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
