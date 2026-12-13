"""Finite containment fixtures used by the bootstrap to prove bounded output and deadline cleanup.

--mode=deadline : start one child (`sleep 120`) in the same session, then sleep 120 s. The bootstrap
                  runs this with a short deadline and must kill the whole session and leave nothing.
--mode=flood    : write a fixed, finite amount of output (default 6 MiB) to stdout; the bootstrap
                  runs this with small caps and must truncate/kill accordingly.
Nothing here consumes memory, CPU or disk beyond trivial amounts.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time


def main() -> int:
    if "--mode=deadline" in sys.argv:
        subprocess.Popen(["/usr/bin/sleep", "120"])
        print("child started", flush=True)
        time.sleep(120)
        return 0
    if "--mode=flood" in sys.argv:
        total = 6 << 20
        block = b"x" * 65535 + b"\n"
        sent = 0
        try:
            while sent < total:
                sent += os.write(1, block)
        except BrokenPipeError:
            pass
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
