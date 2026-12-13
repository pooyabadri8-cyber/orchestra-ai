"""Fixed-inventory test runner (Stage 01B-2B-R1, F04). Not a test module (never discovered).

Runs the harness unit tests of ONE fixed execution context against the reviewed inventory in
``inventory_contract.py``. There is no test selector: the only inputs are the context (``host`` or
``sandbox``) and the top-level directory of the snapshot that contains ``empire_harness``.

Fail closed: the run fails when discovery cannot import a module, when the discovered test IDs differ
from the inventory in either direction (no silent deselection, no unreviewed test), when a selected test
is skipped, fails, errors, is an expected failure or an unexpected success, or when the executed IDs
differ from the selected ones. stderr carries the ordinary verbose unittest output; the LAST stdout
line is one JSON object (the bound evidence of collected, selected and executed IDs and every outcome).

Usage (fixed):  python3 -I -B fixed_runner.py --context {host|sandbox} --top <dir containing empire_harness>
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import unittest

RUNNER = "fixed-inventory/1"
CONTEXTS = ("host", "sandbox")


def _flatten(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from _flatten(t)
        else:
            yield t


class _Recorder(unittest.TextTestResult):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.outcomes: dict = {}

    def _set(self, test, outcome):
        tid = test.id()
        # a test reports exactly once; a second report (e.g. a subTest failure after success) wins only if worse
        rank = {"pass": 0, "skip": 1, "expected_failure": 2, "unexpected_success": 2, "fail": 3, "error": 4}
        if tid not in self.outcomes or rank[outcome] > rank[self.outcomes[tid]]:
            self.outcomes[tid] = outcome

    def addSuccess(self, test):
        super().addSuccess(test)
        self._set(test, "pass")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._set(test, "fail")

    def addError(self, test, err):
        super().addError(test, err)
        self._set(test, "error")

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._set(test, "skip")

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self._set(test, "expected_failure")

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self._set(test, "unexpected_success")

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self._set(test, "fail" if issubclass(err[0], test.failureException) else "error")


def inventory_sha256(inventory: dict) -> str:
    return hashlib.sha256(json.dumps(inventory, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def run(context: str, top: str) -> dict:
    from empire_harness.tests.inventory_contract import INVENTORY   # the reviewed, fixed inventory

    report = {"runner": RUNNER, "context": context, "inventory_sha256": inventory_sha256(INVENTORY), "ok": False}
    suite = unittest.TestLoader().discover(os.path.join(top, "empire_harness", "tests"), top_level_dir=top)
    tests = list(_flatten(suite))
    ids = [t.id() for t in tests]
    import_failures = sorted(i for i in ids if i.startswith("unittest.loader."))
    dups = sorted({i for i in ids if ids.count(i) > 1})
    discovered = set(ids) - set(import_failures)
    missing, unknown = sorted(set(INVENTORY) - discovered), sorted(discovered - set(INVENTORY))
    bad_ctx = sorted(i for i, c in INVENTORY.items() if c not in ("host", "sandbox", "both"))
    report.update(discovered=len(discovered), import_failures=import_failures, duplicates=dups,
                  missing_from_discovery=missing, not_in_inventory=unknown, invalid_context=bad_ctx)
    if import_failures or dups or missing or unknown or bad_ctx:
        report["reason"] = "discovery does not match the fixed inventory"
        return report
    selected = [t for t in tests if INVENTORY[t.id()] in (context, "both")]
    sel_ids = sorted(t.id() for t in selected)
    report["selected_ids_sha256"] = hashlib.sha256("\n".join(sel_ids).encode()).hexdigest()   # R2: exact-ID binding
    runner = unittest.TextTestRunner(stream=sys.stderr, verbosity=2, resultclass=_Recorder)
    report.update(evaluate(sel_ids, runner.run(unittest.TestSuite(selected))))
    return report


def evaluate(sel_ids: list, result) -> dict:
    """Pure decision over a finished run: ok only if exactly the selected tests ran and every one passed."""
    outcomes = dict(sorted(result.outcomes.items()))
    counts = {k: sum(1 for v in outcomes.values() if v == k)
              for k in ("pass", "fail", "error", "skip", "expected_failure", "unexpected_success")}
    executed = sorted(outcomes)
    out = {"selected": len(sel_ids), "executed": len(executed), "counts": counts, "outcomes": outcomes,
           "executed_equals_selected": executed == sorted(sel_ids), "tests_run": result.testsRun}
    out["ok"] = (executed == sorted(sel_ids) and result.testsRun == len(sel_ids)
                 and counts["pass"] == len(sel_ids) and len(sel_ids) > 0)
    if not out["ok"]:
        out["reason"] = "a selected test did not pass, or executed differs from selected"
    return out


def main(argv) -> int:
    if len(argv) != 4 or argv[0] != "--context" or argv[1] not in CONTEXTS or argv[2] != "--top":
        print(json.dumps({"runner": RUNNER, "ok": False, "reason": "usage: --context {host|sandbox} --top <dir>"}))
        return 2
    top = os.path.realpath(argv[3])
    if not os.path.isdir(os.path.join(top, "empire_harness", "tests")):
        print(json.dumps({"runner": RUNNER, "ok": False, "reason": "top does not contain empire_harness/tests"}))
        return 2
    sys.path.insert(0, top)
    try:
        report = run(argv[1], top)
    except Exception as exc:  # noqa: BLE001 - controlled failure with evidence, never a silent pass
        report = {"runner": RUNNER, "context": argv[1], "ok": False, "reason": f"{type(exc).__name__}: {exc}"[:500]}
    sys.stdout.write(json.dumps(report, sort_keys=True) + "\n")
    sys.stdout.flush()
    return 0 if report.get("ok") is True else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
