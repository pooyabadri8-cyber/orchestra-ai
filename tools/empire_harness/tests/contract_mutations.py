"""Systematic mutation matrix over receipt-v5 termination/cleanup evidence (directive section 8).

Every mutation is applied to the receipt AND the corresponding raw resources.json, after which every
hash and sidecar is recomputed, so only semantic verification can reject it. Generation is
deterministic (fixed order; the seeded fuzz uses random.Random(SEED))."""
from __future__ import annotations

import copy
import json
import random

from empire_harness.tests import contract_scenarios as cs

SEED = 1405
EVENT_SHAPES = {
    "budget_created": {"reason": "teardown after normal exit", "seconds": 10.0}, "on_kill_start": {},
    "on_kill_end": {"error": None}, "sweep_start": {}, "freeze_initiated": {}, "freeze": {"state": "FROZEN"},
    "signals": {"killed": 0, "skipped": 0}, "thaw": {"ok": True}, "sweep_end": {"ok": True},
    "sweep_refused_already_attempted": {}, "drain_expired": {}, "reap": {"reaped": True, "drain_expired": False},
    "destroy_start": {}, "destroy_end": {"ok": True, "preserved": False, "expired": False},
}
# Element-level edits that cannot be contradicted by any other recorded evidence (documented residual):
# the free-text error lists, and dropping a removed sub-cgroup from subgroups_removed (rmdir_attempts may
# legitimately exceed removals because of retries).
NO_ELEMENT_OPS = ("errors", "subgroups_removed")


def _get(root, path):
    for k in path:
        root = root[k]
    return root


def _set(root, path, value):
    _get(root, path[:-1])[path[-1]] = value


def _delete(root, path):
    parent = _get(root, path[:-1])
    if isinstance(parent, dict):
        del parent[path[-1]]
    else:
        parent.pop(path[-1])


def _leaves(obj, path=()):
    """(path, value) for every node below the resources sections (dicts and lists included)."""
    yield path, obj
    if isinstance(obj, dict):
        for k in obj:
            yield from _leaves(obj[k], path + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _leaves(v, path + (i,))


def _free_text(path) -> bool:
    """Free-text strings: error messages and the reason text of an unverifiable PID."""
    return "errors" in path or path[-1] == "error" or (path[-1] == "reason" and "skipped_unverified" in path)


def _in_timeline(path) -> bool:
    return len(path) >= 3 and path[:3] == ("termination", "budget", "timeline")


def substitutions(path, v):
    """Category -> replacement value, chosen so that every replacement violates the contract."""
    out = {}
    if v is None:
        out.update({"bool": True, "int": 1, "string": "not-null", "list": [], "dict": {}})
        return out
    if isinstance(v, bool):
        out.update({"null": None, "int_for_bool": int(v), "float_for_bool": float(v), "string": str(v).lower(), "negated_bool": not v})
    elif isinstance(v, int):
        out.update({"null": None, "bool_for_int": bool(v) if v in (0, 1) else True, "float_for_int": float(v), "string": str(v), "negative": -1})
    elif isinstance(v, float):
        out.update({"null": None, "bool_for_number": True, "string": str(v), "negative": -1.0, "infinite": float("inf")})
    elif isinstance(v, str):
        out.update({"null": None, "bool_for_string": True, "int_for_string": 1})
        if not _free_text(path):
            out["invalid_enum_or_value"] = "not-a-contract-value"
    elif isinstance(v, list):
        out.update({"null": None, "dict_for_list": {}, "string": "list"})
        if v and path[-1] not in NO_ELEMENT_OPS and not _in_timeline(path):
            out["element_deleted"] = v[1:]
            if not isinstance(v[0], str) or path[-1] != "errors":
                out["element_duplicated"] = [v[0]] + v
        if path[-1] not in NO_ELEMENT_OPS and path[-1] != "timeline":
            out["unexpected_element"] = v + [{"unexpected": 1}]
    elif isinstance(v, dict):
        out.update({"null": None, "list_for_dict": [], "string": "dict", "unexpected_field": {**v, "unexpected_field": 1}})
    return out


# usage_at_end holds measurements (memory peaks), not termination/cleanup evidence; only the presence
# of its membership_error key is part of this contract and is mutated explicitly below.
OUT_OF_SCOPE_SECTIONS = ("usage_at_end",)


def field_mutations(sc):
    """(label, resources_mutator) for every node of the scenario's resources evidence."""
    res = sc.resources
    muts = [("usage_at_end membership_error toggled",
             lambda r: r["usage_at_end"].pop("membership_error") if "membership_error" in r["usage_at_end"]
             else r["usage_at_end"].update(membership_error="injected"))]
    for path, v in _leaves(res):
        if not path or path[0] in OUT_OF_SCOPE_SECTIONS:
            continue
        if isinstance(path[-1], int) and path[-2] in NO_ELEMENT_OPS:
            continue  # free text / documented residual
        if _in_timeline(path) and len(path) == 4:
            continue  # whole timeline entries: covered by the timeline operations below
        for cat, new in substitutions(path, v).items():
            if json.dumps(new, sort_keys=True) == json.dumps(v, sort_keys=True) and type(new) is type(v):
                continue
            muts.append((f"{'.'.join(map(str, path))} [{cat}]", (lambda p, n: lambda r: _set(r, p, copy.deepcopy(n)))(path, new)))
        parent = _get(res, path[:-1])
        if isinstance(parent, dict) and not (isinstance(path[-1], int)):
            muts.append((f"{'.'.join(map(str, path))} [field_deleted]", (lambda p: lambda r: _delete(r, p))(path)))
    return muts


def timeline_mutations(sc):
    """Insertion of every event at every position, deletion and duplication of every event, and every
    adjacent reordering. Inserted events copy their neighbour's time so the time rules still hold."""
    tl = sc.resources["termination"]["budget"]["timeline"]
    muts = []
    for pos in range(1, len(tl) + 1):
        ref = tl[pos - 1]
        for name, payload in EVENT_SHAPES.items():
            ev = {"t": ref["t"], "event": name, "remaining": ref["remaining"], **payload}
            muts.append((f"timeline insert {name}@{pos}",
                         (lambda p, e: lambda r: r["termination"]["budget"]["timeline"].insert(p, copy.deepcopy(e)))(pos, ev)))
    for i, e in enumerate(tl):
        muts.append((f"timeline delete {e['event']}@{i}", (lambda j: lambda r: r["termination"]["budget"]["timeline"].pop(j))(i)))
        muts.append((f"timeline duplicate {e['event']}@{i}",
                     (lambda j: lambda r: r["termination"]["budget"]["timeline"].insert(j, copy.deepcopy(r["termination"]["budget"]["timeline"][j])))(i)))
    for i in range(len(tl) - 1):
        if tl[i]["event"] == tl[i + 1]["event"]:
            continue

        def swap(r, j=i):
            t = r["termination"]["budget"]["timeline"]
            a, b = t[j], t[j + 1]
            t[j], t[j + 1] = {**b, "t": a["t"], "remaining": a["remaining"]}, {**a, "t": b["t"], "remaining": b["remaining"]}
        muts.append((f"timeline reorder {tl[i]['event']}<->{tl[i + 1]['event']}@{i}", swap))
    return muts


def boundary_mutations(sc):
    """Hand-chosen boundary values at the edges of the contract."""
    sec = 10.0
    tl_last = len(sc.resources["termination"]["budget"]["timeline"]) - 1
    m = [
        ("budget.seconds 9.999", lambda r: r["termination"]["budget"].update(seconds=9.999)),
        ("budget.seconds 10.001", lambda r: r["termination"]["budget"].update(seconds=10.001)),
        ("budget.elapsed == seconds + tolerance + 1ms, expired false",
         lambda r: r["termination"]["budget"].update(elapsed=sec + 0.003, expired=False)),
        ("timeline remaining off by tolerance + 1ms",
         lambda r: r["termination"]["budget"]["timeline"][tl_last].update(remaining=round(r["termination"]["budget"]["timeline"][tl_last]["remaining"] + 0.003, 3))),
        ("destroy.budget remaining off by tolerance + 1ms",
         lambda r: r["destroy"]["budget"].update(remaining_at_end=round(r["destroy"]["budget"]["remaining_at_end"] - 0.003, 3))),
        ("sweep_attempts 2", lambda r: r["termination"].update(sweep_attempts=2)),
        ("budget_created t 0.003", lambda r: r["termination"]["budget"]["timeline"][0].update(t=0.003, remaining=9.997)),
        ("budget_created seconds differs from record", lambda r: r["termination"]["budget"]["timeline"][0].update(seconds=9.0)),
        ("budget_created reason differs from record", lambda r: r["termination"]["budget"]["timeline"][0].update(
            reason="deadline" if r["termination"]["budget"]["reason"] != "deadline" else "teardown after normal exit")),
    ]
    d = sc.resources["destroy"]
    if d["last_rmdir_attempt_t"] is not None:
        m.append(("last_rmdir_attempt_t exactly at the deadline", lambda r: r["destroy"].update(last_rmdir_attempt_t=sec)))
        m.append(("rmdir_attempts one below the recorded removals", lambda r: r["destroy"].update(
            rmdir_attempts=sum(1 for v in r["destroy"]["removed"].values() if v is True) + len(r["destroy"]["subgroups_removed"]) - 1)))
    if sc.resources["sweep"].get("last_signal_attempt_t") is not None:
        m.append(("last_signal_attempt_t exactly at the deadline", lambda r: r["sweep"].update(last_signal_attempt_t=sec)))
    return m


def seeded_fuzz(sc, n=60):
    """Seeded random type corruptions of random nodes (deterministic)."""
    rng = random.Random(SEED + len(sc.name))
    nodes = [(p, v) for p, v in _leaves(sc.resources) if p and p[0] not in OUT_OF_SCOPE_SECTIONS
             and not (isinstance(p[-1], int) and len(p) > 1 and p[-2] in NO_ELEMENT_OPS)
             and not _free_text(p) and not (_in_timeline(p) and len(p) == 4)]
    out = []
    for i in range(n):
        p, v = nodes[rng.randrange(len(nodes))]
        subs = substitutions(p, v)
        cat = sorted(subs)[rng.randrange(len(subs))]
        new = subs[cat]
        if json.dumps(new, sort_keys=True) == json.dumps(v, sort_keys=True) and type(new) is type(v):
            continue
        out.append((f"fuzz#{i} {'.'.join(map(str, p))} [{cat}]", (lambda pp, nn: lambda r: _set(r, pp, copy.deepcopy(nn)))(p, new)))
    return out
