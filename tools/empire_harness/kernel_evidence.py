"""Producer-side kernel-foundation evidence contract for harness 0.5.5 (Stage 01B-2B-R2). Stdlib only.

Every expectation comes from a TRUSTED reference outside the receipt:
  * the pinned kernel trust reference (68 node IDs, test-manifest bytes digest, approved snapshot contents),
  * the pinned runner trust reference (actual system libpq identity on the qualified runner),
  * the fixed kernel lock (native extension paths/hashes, distribution versions, Alembic resource bytes).
The receipt's own manifest, counts and digests are only compared against those references, never trusted.

``findings(...)`` returns ([(kind, message)], {check_name: derived_fact}); kind 'c' is a contradiction that
invalidates any receipt, 'd' blocks acceptance (PASS). The standalone independent verifier restates the same
contract without importing this module.
"""
from __future__ import annotations

import hashlib
import re

from empire_harness import kernel_bootstrap as kb
from empire_harness import kernel_foundation as kf

PHASES = ("setup", "call", "teardown")
NODEID_RE = re.compile(r"^tests/kernel/test_f\d\d_[a-z0-9_]+\.py::test_[A-Za-z0-9_]+$")
HEAD_REVISION = "0001_kernel_baseline"
FIXED_PYTEST_ARGV = ["-c", kb.VIEW_KERNEL_SRC + "/tests/kernel/pytest.ini", "--rootdir", kb.VIEW_KERNEL_SRC,
                     "--confcutdir", kb.VIEW_KERNEL_SRC + "/tests/kernel", "-p", "no:cacheprovider", "--assert=plain", "-q",
                     kb.VIEW_KERNEL_SRC + "/tests/kernel"]
FUNCTIONAL = {   # module -> expected bounded functional record (from the real library API in the locked wheel)
    "greenlet._greenlet": {"switch_results": [2, 10], "dead": True, "greenlet_type_from_native": True},
    "markupsafe._speedups": {"escaped": "&lt;a href=&#34;x&#34;&gt;&amp;&#39;", "markupsafe_uses_speedups": True},
    "sqlalchemy.cyextension.processors": {"results": ["False", "True", "'42'", "True"]},
    "sqlalchemy.cyextension.collections": {"unique_list": [3, 1, 2]},
    "sqlalchemy.cyextension.immutabledict": {"value": 1, "mutation_refused": True},
    "sqlalchemy.cyextension.resultproxy": {"tuplegetter": [10, 30]},
    "sqlalchemy.cyextension.util": {"distill": [{"a": 1}]},
}
ZERO_CAPS = "0000000000000000"


SKIP_LIKE = ("skipped", "xfailed", "xpassed")
PHASE_VALUES = ("passed", "failed") + SKIP_LIKE


def derived_outcome(ph: dict) -> str:
    """The probe Collector's per-node summary, recomputed from the phase record (exact string)."""
    if set(ph) == set(PHASES) and all(ph[w] == "passed" for w in PHASES):
        return "passed"
    bad = [f"{w}:{ph.get(w, 'missing')}" for w in PHASES if ph.get(w) != "passed"]
    return ",".join(bad) or "incomplete"


def phase_evidence_shape(phases, outcomes, summ, pytest_exit, ids=None) -> tuple:
    """(ok, problems): structural validity of the per-phase evidence, independent of whether the tests passed.
    A genuine failure is well formed; a malformed, duplicated, inconsistently summarised record is not."""
    p = []
    if not isinstance(phases, dict) or not isinstance(outcomes, dict) or not isinstance(summ, dict):
        return False, ["phases/outcomes/summary missing or not objects"]
    for nid, ph in phases.items():
        if not (isinstance(nid, str) and NODEID_RE.match(nid)):
            p.append("phase record keyed by a malformed node ID")
            break
        if not isinstance(ph, dict) or not ph or not set(ph) <= set(PHASES) \
                or not all(type(v) is str and v in PHASE_VALUES for v in ph.values()):
            p.append(f"malformed phase record for {nid}")
            break
    if not p:
        if set(outcomes) != set(phases) or any(type(v) is not str or v != derived_outcome(phases[k]) for k, v in outcomes.items()):
            p.append("per-node outcomes are not the summary of the phase records")
        counts = {}
        for v in outcomes.values():
            counts[v] = counts.get(v, 0) + 1
        if not _eq(summ.get("outcomes"), counts):
            p.append("summary outcome counts differ from the per-node outcomes")
    if ids is not None and not p and set(phases) - set(ids):
        # the Collector records every node outside the trusted IDs in unexpected_nodes (checked just below)
        p.append("phase records for node IDs outside the trusted reference")
    if type(summ.get("deselected")) is not int or summ.get("deselected") < 0:
        p.append("deselected count is not a non-negative integer")
    if summ.get("duplicate_phase_reports") != [] or summ.get("unexpected_nodes") != []:
        p.append("duplicate phase reports or unexpected nodes recorded")
    if type(pytest_exit) is not int:
        p.append("pytest exit is not an integer")
    elif not p and pytest_exit == 0 and any(v != "passed" for v in outcomes.values()):
        p.append("pytest exit 0 with a non-passed test")
    # (a NONZERO exit with every reported test passed is not a contradiction: pytest may also fail on interruption,
    # internal or usage errors; it only makes the run non-passing, which kf_tests_all_passed already requires)
    return not p, p


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def native_plan(lock: dict) -> list:
    return [{"distribution": n, "version": d["version"], "module": rel.split(".cpython-")[0].replace("/", "."),
             "relpath": rel, "sha256": m["sha256"], "size": m["size"]}
            for n, d in sorted(lock["distributions"].items()) for rel, m in sorted(d["payload_files"].items())
            if rel.endswith(".so") and "/tests/" not in rel]


def _eq(a, b) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_eq(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_eq(a[k], b[k]) for k in a)
    return a == b


def _q09(rec, lock) -> list:
    out = []
    plan = native_plan(lock)
    if not isinstance(rec, dict) or rec.get("ok") is not True:
        return ["Q09 control not ok"]
    mods = rec.get("modules") if isinstance(rec.get("modules"), list) else []
    if [m.get("module") if isinstance(m, dict) else None for m in mods] != [p["module"] for p in plan] or \
            rec.get("expected_modules") != [p["module"] for p in plan]:
        return ["Q09 native module set differs from the lock"]
    for m, p in zip(mods, plan):
        want_fun = FUNCTIONAL.get(p["module"])
        mp = m.get("mapped") if isinstance(m.get("mapped"), list) else []
        if not (m.get("ok") is True and m.get("path") == kb.VIEW_DEPS + "/" + p["relpath"] and m.get("relpath") == p["relpath"]
                and m.get("distribution") == p["distribution"] and m.get("version") == p["version"]
                and m.get("sha256") == p["sha256"] and _eq(m.get("size"), p["size"])
                and m.get("extension_loader") is True and m.get("loader") == "ExtensionFileLoader"
                and m.get("functional_ok") is True and want_fun is not None and _eq(m.get("functional"), want_fun)
                and len(mp) == 1 and isinstance(mp[0], dict) and mp[0].get("path") == m.get("path")
                and mp[0].get("deleted") is False and _eq(mp[0].get("inode"), m.get("inode"))):
            out.append(f"Q09 {p['module']}: path/hash/loader/functional/mapping evidence differs")
    ctx = rec.get("context") if isinstance(rec.get("context"), dict) else {}
    if not (rec.get("view_read_only") is True and rec.get("sqlalchemy_has_cyextension") is True
            and rec.get("privilege_context_ok") is True and ctx.get("Seccomp") == "2" and ctx.get("NoNewPrivs") == "1"
            and ctx.get("CapEff") == ZERO_CAPS):
        out.append("Q09 read-only view / cyextension / privilege context not proven")
    return out


def _q10(rec, runner) -> list:
    if not isinstance(rec, dict) or rec.get("ok") is not True:
        return ["Q10 control not ok"]
    mp = rec.get("mapped") if isinstance(rec.get("mapped"), list) else []
    mf = rec.get("mapped_file") if isinstance(rec.get("mapped_file"), dict) else {}
    ok = (rec.get("psycopg_version") == runner["PSYCOPG_VERSION"] and rec.get("pq_impl") == runner["PSYCOPG_PQ_IMPL"]
          and _eq(rec.get("libpq_version"), runner["LIBPQ_VERSION_NUM"]) and rec.get("alternative_modules_loaded") == []
          and len(mp) == 1 and isinstance(mp[0], dict) and mp[0].get("path") == runner["LIBPQ_PATH"]
          and mp[0].get("dev") == runner["LIBPQ_DEV_MAJOR_MINOR"] and _eq(mp[0].get("inode"), runner["LIBPQ_INODE"])
          and mp[0].get("deleted") is False and mf.get("path") == runner["LIBPQ_PATH"]
          and mf.get("dev") == runner["LIBPQ_DEV_MAJOR_MINOR"] and _eq(mf.get("inode"), runner["LIBPQ_INODE"])
          and mf.get("sha256") == runner["LIBPQ_SHA256"] and _eq(mf.get("size"), runner["LIBPQ_SIZE"]))
    return [] if ok else ["Q10 libpq mapping/version/impl differs from the trusted runner reference"]


def _q11(rec, lock) -> list:
    if not isinstance(rec, dict) or rec.get("ok") is not True:
        return ["Q11 control not ok"]
    out = []
    want = {_norm(n): d["version"] for n, d in lock["distributions"].items()}
    dists = rec.get("distributions") if isinstance(rec.get("distributions"), list) else []
    names = [_norm(str(d.get("name"))) for d in dists if isinstance(d, dict)]
    if not (len(names) == len(dists) == len(set(names)) and set(names) == set(want)
            and all(d.get("version") == want[_norm(str(d.get("name")))] and isinstance(d.get("metadata_path"), str)
                    and d["metadata_path"].startswith(kb.VIEW_DEPS + "/") and d["metadata_path"].endswith(".dist-info")
                    and isinstance(d.get("files_is_none"), bool) for d in dists)
            and rec.get("all_search_paths_under_view") is True and rec.get("distributions_ok") is True):
        out.append("Q11 distribution metadata differs from the lock or is ambient")
    payload = lock["distributions"]["alembic"]["payload_files"]
    tmpl = {r: m for r, m in payload.items() if r.startswith("alembic/templates/generic/")}
    res = rec.get("alembic_resources") if isinstance(rec.get("alembic_resources"), dict) else {}
    if not (set(res) == set(tmpl) and "alembic/templates/generic/script.py.mako" in res
            and all(isinstance(res[r], dict) and res[r].get("sha256") == tmpl[r]["sha256"] and _eq(res[r].get("size"), tmpl[r]["size"])
                    and res[r].get("match") is True for r in tmpl)
            and rec.get("alembic_template_listing") == sorted(r[len("alembic/templates/generic/"):] for r in tmpl)
            and rec.get("alembic_resources_ok") is True):
        out.append("Q11 Alembic resource bytes differ from the lock")
    if not (rec.get("mako_render") == "40 + 2 = 42|&lt;k&amp;q&gt;" and rec.get("mako_ok") is True):
        out.append("Q11 Mako render differs")
    ps = rec.get("pytest_settings") if isinstance(rec.get("pytest_settings"), dict) else {}
    if not (rec.get("pytest_version") == lock["distributions"]["pytest"]["version"]
            and rec.get("pluggy_version") == lock["distributions"]["pluggy"]["version"] and ps.get("assertmode") == "plain"
            and ps.get("cacheprovider_registered") is False and ps.get("plugin_autoload_disabled") is True
            and ps.get("inifile_ok") is True and rec.get("pytest_ok") is True):
        out.append("Q11 pytest/pluggy version or fixed settings differ")
    return out


def _q08(rec) -> list:
    ok = (isinstance(rec, dict) and rec.get("ok") is True
          and _eq(rec.get("before"), {"session_user": "kernel_migrator", "current_user": "kernel_migrator"})
          and _eq(rec.get("after"), {"session_user": "kernel_migrator", "current_user": "kernel_owner"})
          and rec.get("backend_pid_stable") is True and _eq(rec.get("guard_mutations"), 1)
          and _eq(rec.get("wrong_identity"), {"verify": "IdentityMismatch", "mutate": "MutationDenied", "mutations": 0}))
    return [] if ok else ["Q08 live identity evidence differs"]


def _obs_ok(o, state) -> bool:
    return (isinstance(o, dict) and o.get("state") == state and isinstance(o.get("inventory_sha256"), str)
            and len(o["inventory_sha256"]) == 64 and isinstance(o.get("kernel_info"), list)
            and _eq(o.get("revision"), [HEAD_REVISION] if state == "head" else o.get("revision"))
            and (state == "head" or o.get("revision") in (None, [])))


def _q13(rec) -> list:
    if not isinstance(rec, dict) or rec.get("ok") is not True:
        return ["Q13 control not ok"]
    pre, base = rec.get("pre"), rec.get("base")
    seen, fail = rec.get("in_transaction") or {}, rec.get("failure") or {}
    steps = rec.get("steps") if isinstance(rec.get("steps"), list) else []
    pre_state = pre.get("state") if isinstance(pre, dict) else None
    want_steps = (["downgrade_to_base"] if pre_state == "head" else []) + ["upgrade_control", "downgrade_control"] + \
        (["restore_head"] if pre_state == "head" else [])
    ok = (pre_state in ("head", "base") and _obs_ok(pre, pre_state) and _obs_ok(base, "base")
          and _eq(seen.get("revision"), [HEAD_REVISION]) and seen.get("inventory_is_head") is True
          and fail.get("raised") == "MigrationFailed" and "QualificationInjectedFailure" in str(fail.get("message"))
          and _eq(rec.get("after_failure"), base) and _obs_ok(rec.get("after_upgrade"), "head")
          and _eq(rec.get("after_downgrade"), base) and _eq(rec.get("final"), pre)
          and [s.get("step") for s in steps if isinstance(s, dict)] == want_steps
          and all(s.get("result") is True for s in steps)
          and all(s.get("noop") is False for s in steps if s.get("step") in ("upgrade_control", "downgrade_control")))
    return [] if ok else ["Q13 rollback evidence incomplete or contradictory"]


def findings(sec: dict, kp: dict, probe_out, probe_raw_ok: bool, man_raw, snap: dict, lock, checks: dict,
             version: str = None) -> tuple:
    """``probe_out``: the strictly parsed final stdout JSON of the kernel_foundation probe (None if malformed);
    ``kp``: the child's relay in bootstrap_result.json; ``man_raw``: bytes of files/kernel_test_manifest.json;
    ``version``: the producing harness version (REQUIRED). 0.5.5 is judged against the historical R2 Kernel
    reference; 0.5.6 against the current reference plus the trusted platform-data identity."""
    out, facts = [], {}
    if version not in ("0.5.5", "0.5.6"):
        return [("c", f"no kernel evidence rule for producer {version!r}")], {}
    r3 = version == "0.5.6"
    try:
        ref, runner = kb.kernel_trust_reference(historical_r2=not r3), kb.runner_trust_reference()
        pref = kb.platform_data_reference() if r3 else None
    except kb.TrustError as exc:
        return [("c", f"trusted kernel/runner/platform reference unavailable: {exc}")], {}
    po = probe_out if isinstance(probe_out, dict) else {}
    if not isinstance(probe_out, dict):
        out.append(("c", "kernel probe output is not one strict JSON object (duplicate keys or malformed)"))
    # trusted manifest bytes and snapshot contents (A2)
    man_problems = kb.test_manifest_problems(man_raw or b"", ref)
    snap_problems = kb.snapshot_reference_problems((snap or {}).get("files"), ref)
    for p in man_problems + snap_problems:
        out.append(("c", f"kernel reference: {p}"))
    tm = sec.get("test_manifest") if isinstance(sec.get("test_manifest"), dict) else {}
    if not (tm.get("sha256") == ref["KERNEL_TEST_MANIFEST_SHA256"] and _eq(tm.get("count"), ref["KERNEL_TEST_COUNT"])
            and tm.get("source") == "snapshot:" + ref["KERNEL_TEST_MANIFEST_REL"]):
        out.append(("c", "kernel_foundation.test_manifest section differs from the trusted reference"))
    if (snap or {}).get("tree_sha256") != ref["KERNEL_SNAPSHOT_TREE_SHA256"]:
        out.append(("c", "kernel snapshot tree digest differs from the trusted reference"))
    tr = sec.get("trust_references") if isinstance(sec.get("trust_references"), dict) else {}
    pins = ({"kernel_reference_sha256": kb.KERNEL_TRUST_REFERENCE_SHA256, "runner_reference_sha256": kb.RUNNER_TRUST_REFERENCE_SHA256,
             "platform_data_reference_sha256": kb.PLATFORM_DATA_REFERENCE_SHA256} if r3 else
            {"kernel_reference_sha256": kb.KERNEL_TRUST_REFERENCE_R2_SHA256, "runner_reference_sha256": kb.RUNNER_TRUST_REFERENCE_SHA256})
    if not (_eq(tr, pins) and _eq(po.get("trust_references"), pins)):
        out.append(("c", "trust reference identities differ from the pinned references"))
    # relay (child) == raw probe stdout, for every relayed key
    for k in (kf.PROBE_RELAY_KEYS if r3 else tuple(x for x in kf.PROBE_RELAY_KEYS if x != "platform_data")):
        if not _eq(po.get(k), kp.get(k) if isinstance(kp, dict) else None):
            out.append(("c", f"kernel probe {k} differs between the raw probe output and the bootstrap relay"))
    ids = ref["KERNEL_TEST_NODEIDS"]
    idset = set(ids)
    collected = po.get("collected") if isinstance(po.get("collected"), list) else []
    phases = po.get("phases") if isinstance(po.get("phases"), dict) else {}
    summ = po.get("summary") if isinstance(po.get("summary"), dict) else {}
    pc = po.get("checks") if isinstance(po.get("checks"), dict) else {}
    ids_syntax = all(isinstance(i, str) and NODEID_RE.match(i) for i in collected) and all(isinstance(i, str) and NODEID_RE.match(i) for i in phases)
    coll = (len(collected) == len(ids) == len(set(collected)) and set(collected) == idset and ids_syntax
            and summ.get("collection_errors") == [] and summ.get("collection_rejected") is False
            and _eq(summ.get("collected"), len(ids)) and _eq(summ.get("expected"), len(ids))
            and _eq(po.get("test_manifest_count"), len(ids)))
    outcomes = po.get("outcomes") if isinstance(po.get("outcomes"), dict) else {}
    # R3 (DEF-R2-02): separate facts. A FAILED phase is not a skipped one.
    #   shape    : every reported phase record is well formed (known phase names and outcome words, no duplicate)
    #   noskip   : well-formed evidence with zero deselected and no skipped/xfailed/xpassed phase (the probe's rule)
    #   phases_ok: (unchanged) exactly the trusted IDs, each with setup/call/teardown ALL passed
    #   passed   : (unchanged) acceptance-grade: collection, noskip, phases_ok, exit 0, every outcome "passed"
    shape, shape_problems = phase_evidence_shape(phases, outcomes, summ, po.get("pytest_exit"), ids)
    for p in shape_problems:
        out.append(("c", f"kernel test evidence: {p}"))
    phases_ok = (shape and set(phases) == idset and len(phases) == len(ids)
                 and all(isinstance(ph, dict) and set(ph) == set(PHASES) and all(ph[w] == "passed" for w in PHASES)
                         for ph in phases.values())
                 and summ.get("duplicate_phase_reports") == [] and summ.get("unexpected_nodes") == [])
    noskip = (shape and _eq(summ.get("deselected"), 0)
              and not [v for ph in phases.values() for v in ph.values() if v in SKIP_LIKE])
    passed = (coll and noskip and phases_ok and _eq(po.get("pytest_exit"), 0)
              and _eq(outcomes, {i: "passed" for i in ids}) and _eq(summ.get("outcomes"), {"passed": len(ids)}))
    argv_ok = _eq(po.get("pytest_argv"), FIXED_PYTEST_ARGV)
    if not argv_ok:
        out.append(("c", "pytest argv differs from the fixed argv"))
    tsec = sec.get("tests") if isinstance(sec.get("tests"), dict) else {}
    if not (_eq(tsec.get("collected"), len(collected)) and _eq(tsec.get("outcomes"), summ.get("outcomes"))):
        out.append(("c", "kernel_foundation.tests summary differs from the probe output"))
    igb = po.get("import_gate_before_open") if isinstance(po.get("import_gate_before_open"), dict) else {}
    gate_ok = igb.get("refused") is True and igb.get("third_party_loaded") == [] and pc.get("kf_import_gate_effective_before_open") is True
    ref_ok = (not man_problems and not snap_problems and pc.get("kf_trusted_reference_verified") is True
              and po.get("test_manifest_sha256") == ref["KERNEL_TEST_MANIFEST_SHA256"]
              and po.get("snapshot_tree_sha256") == ref["KERNEL_SNAPSHOT_TREE_SHA256"])
    ctr = po.get("controls") if isinstance(po.get("controls"), dict) else {}
    lock_ok = isinstance(lock, dict)
    q = {"kf_q08_live_identity": _q08(ctr.get("q08_live_identity")),
         "kf_q09_native_extensions": _q09(ctr.get("q09_native_extensions"), lock) if lock_ok else ["no trusted lock"],
         "kf_q10_system_libpq": _q10(ctr.get("q10_system_libpq"), runner),
         "kf_q11_resources_metadata": _q11(ctr.get("q11_resources_metadata"), lock) if lock_ok else ["no trusted lock"],
         "kf_q13_migration_rollback": _q13(ctr.get("q13_migration_rollback"))}
    if r3:
        pd_problems = kb.platform_data_record_problems(po.get("platform_data"), pref,
                                                       (po.get("import_gate") or {}).get("denied")
                                                       if isinstance(po.get("import_gate"), dict) else None)
        facts["kf_platform_data_trusted"] = not pd_problems and pc.get("kf_platform_data_trusted") is True
        for e in pd_problems[:3]:
            out.append(("d", e))
    facts.update({"kf_trusted_reference_verified": ref_ok, "kf_import_gate_effective_before_open": gate_ok,
                  "kf_test_phases_complete": phases_ok and coll,
                  "kf_tests_collected_match_manifest": coll, "kf_no_skipped_or_deselected_tests": noskip,
                  "kf_tests_all_passed": passed and argv_ok})
    for name, errs in q.items():
        facts[name] = not errs and pc.get(name) is True
        for e in errs[:3]:
            out.append(("d", e))
    for name, fact in facts.items():
        if checks.get(name) is True and not fact:
            out.append(("c", f"{name} labelled True, recomputed False"))
        if pc.get(name) is True and not fact and probe_raw_ok:
            out.append(("c", f"probe check {name}=True contradicts its own evidence"))
    if not all(facts.values()):
        out.append(("d", "kernel-foundation R2 proof incomplete: " + ", ".join(sorted(k for k, v in facts.items() if not v))[:300]))
    return out, facts
