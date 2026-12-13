"""Bounded execution: capture caps, truncation marking, hard-cap kill, deadline and whole-session
termination (01B-1-R R2). Finite, tiny subprocesses only."""
import os
import sys
import time
import unittest

from empire_harness import bounded_io


def _alive(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as fh:
            data = fh.read()
        return data[data.rindex(")") + 2] not in ("Z", "X")
    except (OSError, ValueError):
        return False


class TestBoundedIO(unittest.TestCase):
    def test_small_output_captured_exactly(self):
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", "import sys;print('hi');print('err',file=sys.stderr)"],
                                   timeout=30, cap=1024, hard_cap=4096)
        self.assertEqual(r.exit_code, 0)
        self.assertEqual(r.stdout, b"hi\n")
        self.assertEqual(r.stderr, b"err\n")
        self.assertFalse(r.stdout_truncated or r.timed_out)
        self.assertIsNone(r.killed_reason)

    def test_stdin_delivered(self):
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", "import sys;sys.stdout.write(sys.stdin.read().upper())"],
                                   timeout=30, cap=1024, hard_cap=4096, stdin_data=b"abc")
        self.assertEqual(r.stdout, b"ABC")

    def test_truncation_marked_without_kill(self):
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", "import os;os.write(1,b'x'*5000)"], timeout=30, cap=1000, hard_cap=100000)
        self.assertEqual(len(r.stdout), 1000)
        self.assertEqual(r.stdout_total, 5000)
        self.assertTrue(r.stdout_truncated)
        self.assertIsNone(r.killed_reason)

    def test_hard_cap_kills_producer(self):
        code = "import os\nwhile True: os.write(1, b'y'*65536)"
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", code], timeout=30, cap=1024, hard_cap=200_000)
        self.assertEqual(r.killed_reason, "output hard cap exceeded")
        self.assertTrue(r.stdout_truncated)
        self.assertLessEqual(len(r.stdout), 1024)
        self.assertLess(r.seconds, 20)

    def test_deadline_kills_whole_session(self):
        code = ("import subprocess,sys,time\n"
                "p=subprocess.Popen(['/usr/bin/sleep','60'])\n"
                "print(p.pid,flush=True)\n"
                "time.sleep(60)")
        t = time.monotonic()
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", code], timeout=1.5, cap=1024, hard_cap=4096, new_session=True)
        self.assertTrue(r.timed_out)
        self.assertEqual(r.killed_reason, "deadline")
        self.assertLess(time.monotonic() - t, 15)
        grandchild = int(r.stdout.split()[0])
        deadline = time.monotonic() + 5
        while _alive(grandchild) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertFalse(_alive(grandchild), "the grandchild in the same session must be gone")

    def test_on_kill_hook_called_once(self):
        calls = []
        r = bounded_io.run_bounded([sys.executable, "-I", "-c", "import time;time.sleep(30)"], timeout=0.5, cap=10, hard_cap=10,
                                   on_kill=lambda p, budget: calls.append((p.pid, budget.seconds)))
        self.assertTrue(r.timed_out)
        self.assertEqual(len(calls), 1)

    def test_invalid_caps(self):
        with self.assertRaises(ValueError):
            bounded_io.run_bounded(["/usr/bin/true"], timeout=1, cap=10, hard_cap=5)

    def test_only_stdio_inherited(self):
        tmp = os.open("/dev/null", os.O_RDONLY)
        fd = 777
        os.dup2(tmp, fd, inheritable=True)
        os.close(tmp)
        try:
            r = bounded_io.run_bounded([sys.executable, "-I", "-c", "import os;print(sorted(int(x) for x in os.listdir('/proc/self/fd')))"],
                                       timeout=30, cap=4096, hard_cap=8192)
        finally:
            os.close(fd)
        listed = eval(r.stdout.decode())  # noqa: S307 - our own child's printed list of ints
        self.assertNotIn(fd, listed)


if __name__ == "__main__":
    unittest.main()
