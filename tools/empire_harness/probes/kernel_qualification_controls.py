"""Fixed Kernel qualification controls (Stage 01B-2B-R2, harness 0.5.5): Q08 live identity, Q09 native
extensions, Q10 system libpq, Q11 resources and distribution metadata, Q13 genuine migration rollback.

Loaded BY FILE PATH from the verified harness snapshot by ``kernel_foundation_probe.py`` and called only
AFTER the startup, snapshot and dependency-view verification, after the import gate was opened for the approved
names and after the fixed pytest run, in the same unprivileged process (ipc seccomp profile). There is no
selector, no argument from the environment and no command execution. Every control returns a compact JSON
record whose ``ok`` is True only when each fixed expectation was observed; a failure never raises out of here.

Expectations come from the FIXED kernel lock (wheel payload paths and hashes, versions) and the pinned runner
trust reference (libpq identity) that the probe already verified; never from the receipt.
"""
import hashlib
import json
import os
import re
import sys
import traceback

LIBPQ_BASENAME = re.compile(r"^libpq\.so(\.\d+)*$")
FORBIDDEN_PQ_MODULES = ("psycopg_c", "psycopg_binary")
ALEMBIC_TEMPLATE_DIR = "alembic/templates/generic/"


def _sha_file(path: str) -> tuple[str, int]:
    h, n = hashlib.sha256(), 0
    with open(path, "rb") as fh:
        while True:
            b = fh.read(1 << 20)
            if not b:
                break
            h.update(b)
            n += len(b)
    return h.hexdigest(), n


def _err(exc: BaseException) -> str:
    tb = traceback.extract_tb(exc.__traceback__)
    where = f"{os.path.basename(tb[-1].filename)}:{tb[-1].lineno}" if tb else "?"
    return f"{type(exc).__name__} at {where}: {str(exc)[:200]}"


def maps_entries(predicate) -> list:
    """Parsed /proc/self/maps lines whose path satisfies ``predicate``: path, dev, inode, deleted."""
    out = []
    with open("/proc/self/maps") as fh:
        for line in fh:
            parts = line.split(None, 5)
            if len(parts) < 6:
                continue
            path = parts[5].rstrip("\n")
            deleted = path.endswith(" (deleted)")
            if deleted:
                path = path[: -len(" (deleted)")]
            if path.startswith("/") and predicate(path):
                out.append({"path": path, "dev": parts[3], "inode": int(parts[4]), "deleted": deleted})
    uniq = {(e["path"], e["dev"], e["inode"], e["deleted"]) for e in out}
    return [dict(path=p, dev=d, inode=i, deleted=x) for p, d, i, x in sorted(uniq)]


def process_context() -> dict:
    st = {}
    with open("/proc/self/status") as fh:
        for line in fh:
            k, _, v = line.partition(":")
            if k in ("Uid", "Gid", "CapEff", "CapPrm", "CapBnd", "NoNewPrivs", "Seccomp"):
                st[k] = v.strip()
    return st


def native_extension_plan(lock: dict) -> list:
    """Every native extension the locked wheels place in the view, except greenlet's test-only binaries."""
    plan = []
    for dist, d in sorted(lock["distributions"].items()):
        for rel, meta in sorted(d["payload_files"].items()):
            if rel.endswith(".so") and "/tests/" not in rel:
                mod = rel.split(".cpython-")[0].replace("/", ".")
                plan.append({"distribution": dist, "version": d["version"], "module": mod, "relpath": rel,
                             "sha256": meta["sha256"], "size": meta["size"]})
    return plan


def _functional(mod: str):
    """One deterministic native operation per module, using the REAL library API (checked in the wheel source)."""
    import importlib
    m = importlib.import_module(mod)
    if mod == "greenlet._greenlet":
        import greenlet

        def child(x):
            y = greenlet.getcurrent().parent.switch(x + 1)
            return y * 2
        g = greenlet.greenlet(child)
        a = g.switch(1)
        b = g.switch(5)
        return {"switch_results": [a, b], "dead": bool(g.dead), "greenlet_type_from_native": greenlet.greenlet is m.greenlet}, \
            [a, b, bool(g.dead), greenlet.greenlet is m.greenlet] == [2, 10, True, True]
    if mod == "markupsafe._speedups":
        import markupsafe
        got = m._escape_inner('<a href="x">&\'')
        want = "&lt;a href=&#34;x&#34;&gt;&amp;&#39;"
        bound = getattr(markupsafe, "_escape_inner", None) is m._escape_inner
        return {"escaped": got, "markupsafe_uses_speedups": bound}, got == want and bound
    if mod == "sqlalchemy.cyextension.processors":
        import datetime
        r = [m.int_to_boolean(0), m.int_to_boolean(7), m.to_str(42), m.str_to_date("2026-12-12") == datetime.date(2026, 12, 12)]
        return {"results": [repr(x) for x in r]}, r == [False, True, "42", True]
    if mod == "sqlalchemy.cyextension.collections":
        r = m.unique_list([3, 1, 3, 2, 1])
        return {"unique_list": r}, r == [3, 1, 2]
    if mod == "sqlalchemy.cyextension.immutabledict":
        d = m.immutabledict({"a": 1})
        try:
            d["b"] = 2
            refused = False
        except TypeError:
            refused = True
        return {"value": d["a"], "mutation_refused": refused}, d["a"] == 1 and refused
    if mod == "sqlalchemy.cyextension.resultproxy":
        r = m.tuplegetter(0, 2)((10, 20, 30))
        return {"tuplegetter": list(r)}, tuple(r) == (10, 30)
    if mod == "sqlalchemy.cyextension.util":
        r = m._distill_params_20({"a": 1})
        return {"distill": r}, r == [{"a": 1}]
    return {"error": "no functional check defined"}, False


def q09_native_extensions(lock: dict, view: str) -> dict:
    import importlib.machinery
    rec = {"ok": False, "modules": [], "context": process_context()}
    try:
        plan = native_extension_plan(lock)
        rec["expected_modules"] = [p["module"] for p in plan]
        sv = os.statvfs(view)
        rec["view_read_only"] = bool(sv.f_flag & os.ST_RDONLY)
        ok = bool(plan) and rec["view_read_only"]
        from sqlalchemy.util import _has_cy
        rec["sqlalchemy_has_cyextension"] = _has_cy.HAS_CYEXTENSION is True
        ok = ok and rec["sqlalchemy_has_cyextension"]
        for p in plan:
            one = {k: p[k] for k in ("distribution", "version", "module", "relpath")}
            try:
                fun, fun_ok = _functional(p["module"])
                m = sys.modules[p["module"]]
                spec = m.__spec__
                f = os.path.realpath(m.__file__)
                sha, size = _sha_file(f)
                st = os.stat(f)
                mapped = maps_entries(lambda path, f=f: path == f)
                one.update(path=f, loader=type(spec.loader).__name__,
                           extension_loader=isinstance(spec.loader, importlib.machinery.ExtensionFileLoader),
                           sha256=sha, size=size, functional=fun, functional_ok=fun_ok, mapped=mapped,
                           inode=st.st_ino)
                one["ok"] = (one["extension_loader"] and f == os.path.join(view, p["relpath"]) and sha == p["sha256"]
                             and size == p["size"] and fun_ok and len(mapped) == 1 and mapped[0]["inode"] == st.st_ino
                             and not mapped[0]["deleted"])
            except Exception as exc:  # noqa: BLE001 - recorded as a failed control
                one.update(ok=False, error=_err(exc))
            rec["modules"].append(one)
            ok = ok and one["ok"] is True
        ctx = rec["context"]
        rec["privilege_context_ok"] = (ctx.get("Seccomp") == "2" and ctx.get("NoNewPrivs") == "1"
                                       and ctx.get("CapEff") == "0000000000000000")
        rec["ok"] = ok and rec["privilege_context_ok"] and [m["module"] for m in rec["modules"]] == rec["expected_modules"]
    except Exception as exc:  # noqa: BLE001
        rec["error"] = _err(exc)
    return rec


def q10_system_libpq(runner: dict) -> dict:
    rec = {"ok": False}
    try:
        import psycopg
        from psycopg import pq
        rec.update(psycopg_version=psycopg.__version__, pq_impl=pq.__impl__, libpq_version=pq.version(),
                   psycopg_file=os.path.realpath(psycopg.__file__))
        rec["alternative_modules_loaded"] = sorted(m for m in sys.modules if m.split(".")[0] in FORBIDDEN_PQ_MODULES)
        mapped = maps_entries(lambda path: LIBPQ_BASENAME.match(os.path.basename(path)) is not None)
        rec["mapped"] = mapped
        if len(mapped) == 1 and not mapped[0]["deleted"]:
            path = mapped[0]["path"]
            st = os.stat(path)
            sha, size = _sha_file(path)
            rec["mapped_file"] = {"path": path, "dev": f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}",
                                  "inode": st.st_ino, "sha256": sha, "size": size}
        mf = rec.get("mapped_file") or {}
        rec["ok"] = (rec["psycopg_version"] == runner["PSYCOPG_VERSION"] and rec["pq_impl"] == runner["PSYCOPG_PQ_IMPL"]
                     and type(rec["libpq_version"]) is int and rec["libpq_version"] == runner["LIBPQ_VERSION_NUM"]
                     and rec["alternative_modules_loaded"] == [] and len(mapped) == 1 and not mapped[0]["deleted"]
                     and mapped[0]["path"] == runner["LIBPQ_PATH"] and mapped[0]["dev"] == runner["LIBPQ_DEV_MAJOR_MINOR"]
                     and mapped[0]["inode"] == runner["LIBPQ_INODE"] and mf.get("dev") == runner["LIBPQ_DEV_MAJOR_MINOR"]
                     and mf.get("inode") == runner["LIBPQ_INODE"] and mf.get("sha256") == runner["LIBPQ_SHA256"]
                     and mf.get("size") == runner["LIBPQ_SIZE"])
    except Exception as exc:  # noqa: BLE001
        rec["error"] = _err(exc)
    return rec


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def q11_resources_metadata(lock: dict, view: str, pytest_settings: dict) -> dict:
    rec = {"ok": False}
    try:
        import importlib.metadata as md
        want = {_norm(n): (n, d["version"]) for n, d in lock["distributions"].items()}
        dists = []
        for d in md.distributions(path=[view]):
            p = os.path.realpath(str(getattr(d, "_path", "")))
            dists.append({"name": d.metadata["Name"], "version": d.version, "metadata_path": p,
                          "files_is_none": d.files is None})
        ambient = []
        for d in md.distributions():
            p = os.path.realpath(str(getattr(d, "_path", "")))
            ambient.append(p)
        rec["distributions"] = sorted(dists, key=lambda x: _norm(x["name"]))
        names = [_norm(x["name"]) for x in dists]
        rec["all_search_paths_under_view"] = sorted(set(ambient)) == sorted({x["metadata_path"] for x in dists}) \
            and all(p.startswith(view + "/") for p in ambient) and len(ambient) == len(dists)
        dist_ok = (sorted(names) == sorted(want) and len(set(names)) == len(names)
                   and all(x["version"] == want[_norm(x["name"])][1] and x["metadata_path"].startswith(view + "/")
                           and x["metadata_path"].endswith(".dist-info") for x in dists))
        rec["distributions_ok"] = dist_ok
        # Alembic resources: exact locked bytes of the generic template set, read through the installed package
        import alembic
        base = os.path.dirname(os.path.realpath(alembic.__file__))
        payload = lock["distributions"]["alembic"]["payload_files"]
        res = {}
        for rel in sorted(r for r in payload if r.startswith(ALEMBIC_TEMPLATE_DIR)):
            path = os.path.join(base, rel[len("alembic/"):])
            sha, size = _sha_file(path)
            res[rel] = {"sha256": sha, "size": size, "match": sha == payload[rel]["sha256"] and size == payload[rel]["size"]}
        listing = sorted(os.listdir(os.path.join(base, "templates", "generic")))
        rec["alembic_resources"] = res
        rec["alembic_template_listing"] = listing
        res_ok = ("alembic/templates/generic/script.py.mako" in res and all(v["match"] for v in res.values())
                  and sorted(r[len(ALEMBIC_TEMPLATE_DIR):] for r in res) == listing and base == os.path.join(view, "alembic"))
        rec["alembic_resources_ok"] = res_ok
        from mako.template import Template
        rendered = Template("${a} + ${b} = ${a + b}|${name | h}").render(a=40, b=2, name="<k&q>")
        rec["mako_render"] = rendered
        rec["mako_ok"] = rendered == "40 + 2 = 42|&lt;k&amp;q&gt;"
        import pluggy
        import pytest
        rec["pytest_version"], rec["pluggy_version"] = pytest.__version__, pluggy.__version__
        rec["pytest_settings"] = pytest_settings
        ps = pytest_settings or {}
        rec["pytest_ok"] = (pytest.__version__ == lock["distributions"]["pytest"]["version"]
                            and pluggy.__version__ == lock["distributions"]["pluggy"]["version"]
                            and ps.get("assertmode") == "plain" and ps.get("cacheprovider_registered") is False
                            and ps.get("plugin_autoload_disabled") is True and ps.get("inifile_ok") is True)
        rec["ok"] = dist_ok and rec["all_search_paths_under_view"] and res_ok and rec["mako_ok"] and rec["pytest_ok"]
    except Exception as exc:  # noqa: BLE001
        rec["error"] = _err(exc)
    return rec


def q08_live_identity() -> dict:
    """Live SESSION_USER / CURRENT_USER before and after SET LOCAL ROLE on one verified connection, and a
    wrong-identity guard on the same connection that performs ZERO mutations. Always rolled back."""
    rec = {"ok": False}
    try:
        from orchestra.kernel.bootstrap.config import load_config
        from orchestra.kernel.errors import IdentityMismatch, MutationDenied
        from orchestra.kernel.infrastructure import db, guards
        cfg = load_config(dict(os.environ))
        d = cfg.descriptor
        s = db.SqlAlchemyConnector(d).open(d.role_for("upgrade"))
        try:
            s.rollback()
            before = guards.observe_identity(s)
            g = guards.MutationGuard(s, d, "upgrade")
            g.verify(current_user="kernel_migrator")
            g.mutate("SET LOCAL ROLE kernel_owner")
            after = guards.observe_identity(s)
            g.verify(current_user="kernel_owner")
            wrong = guards.MutationGuard(s, d, "upgrade")
            try:
                wrong.verify(current_user="kernel_runtime")
                mismatch = None
            except IdentityMismatch as exc:
                mismatch = type(exc).__name__
            try:
                wrong.mutate("SET LOCAL ROLE kernel_runtime")
                denied = None
            except MutationDenied as exc:
                denied = type(exc).__name__
            rec.update(before={"session_user": before["session_user_name"], "current_user": before["current_user_name"]},
                       after={"session_user": after["session_user_name"], "current_user": after["current_user_name"]},
                       backend_pid_stable=before["backend_pid"] == after["backend_pid"],
                       guard_mutations=g.mutations, wrong_identity={"verify": mismatch, "mutate": denied,
                                                                    "mutations": wrong.mutations})
        finally:
            s.rollback()
            s.close()
        rec["ok"] = (rec["before"] == {"session_user": "kernel_migrator", "current_user": "kernel_migrator"}
                     and rec["after"] == {"session_user": "kernel_migrator", "current_user": "kernel_owner"}
                     and rec["backend_pid_stable"] is True and rec["guard_mutations"] == 1
                     and rec["wrong_identity"] == {"verify": "IdentityMismatch", "mutate": "MutationDenied", "mutations": 0})
    except Exception as exc:  # noqa: BLE001
        rec["error"] = _err(exc)
    return rec


class QualificationInjectedFailure(Exception):
    """Deliberate failure raised AFTER the in-transaction mutation was observed and BEFORE commit."""


def _observe(cfg) -> dict:
    """Fresh guarded READ ONLY connection (migrator login, verified, then SET LOCAL ROLE kernel_owner and verified
    again -- the same identity path migrate() reads state with): revision, inventory digest/class, kernel_info rows.
    The transaction is READ ONLY and always rolled back."""
    from orchestra.kernel import HEAD_REVISION
    from orchestra.kernel.infrastructure import db, guards, inventory
    d = cfg.descriptor
    s = db.SqlAlchemyConnector(d).open(d.role_for("upgrade"))
    try:
        s.rollback()
        s.execute("SET TRANSACTION READ ONLY")
        g = guards.MutationGuard(s, d, "upgrade")
        g.verify(current_user="kernel_migrator")
        g.mutate("SET LOCAL ROLE kernel_owner")
        g.verify(current_user="kernel_owner")
        rev, inv = db._state(s)
        info = db._json_row(s, db.INFO_SQL) if inv["schema"]["exists"] else []
    finally:
        s.rollback()
        s.close()
    at_head = rev == [HEAD_REVISION] and not inventory.diff(inv, inventory.expected_inventory())
    at_base = rev in (None, []) and not inventory.diff(inv, inventory.ABSENT)
    return {"revision": rev, "inventory_sha256": hashlib.sha256(json.dumps(inv, sort_keys=True).encode()).hexdigest(),
            "kernel_info": info, "state": "head" if at_head else "base" if at_base else "unexpected"}


def q13_migration_rollback() -> dict:
    """Real reviewed Alembic upgrade on the migrate() connection/guard, deliberate failure after the in-transaction
    DDL and before commit; a fresh connection must show the exact pre-state. Then successful upgrade/downgrade
    controls and restoration of the state found at the start. No schema/revision change, no CASCADE, no SQL input."""
    rec = {"ok": False, "steps": []}
    try:
        from orchestra.kernel import HEAD_REVISION
        from orchestra.kernel.bootstrap.config import load_config
        from orchestra.kernel.errors import MigrationFailed
        from orchestra.kernel.infrastructure import db, inventory
        cfg = load_config(dict(os.environ))
        pre = _observe(cfg)
        rec["pre"] = pre
        if pre["state"] == "head":
            rec["steps"].append({"step": "downgrade_to_base", "result": db.migrate(cfg, "downgrade").get("ok")})
        base = _observe(cfg)
        rec["base"] = base
        seen = {}

        def injected(session, guard, operation):
            db._run_alembic(session, guard, operation)            # the reviewed Alembic upgrade, same connection
            rev, inv = db._state(session)                          # observed INSIDE the open transaction
            seen.update(revision=rev, inventory_is_head=not inventory.diff(inv, inventory.expected_inventory()),
                        inventory_sha256=hashlib.sha256(json.dumps(inv, sort_keys=True).encode()).hexdigest(),
                        guard_mutations=guard.mutations)
            raise QualificationInjectedFailure("deliberate failure after the in-transaction mutation, before commit")
        try:
            db.migrate(cfg, "upgrade", run_alembic=injected)
            failure = {"raised": None}
        except MigrationFailed as exc:
            failure = {"raised": type(exc).__name__, "message": str(exc)[:200]}
        except Exception as exc:  # noqa: BLE001
            failure = {"raised": type(exc).__name__, "message": str(exc)[:200]}
        rec["in_transaction"] = seen
        rec["failure"] = failure
        after_fail = _observe(cfg)
        rec["after_failure"] = after_fail
        up = db.migrate(cfg, "upgrade")
        rec["after_upgrade"] = _observe(cfg)
        down = db.migrate(cfg, "downgrade")
        rec["after_downgrade"] = _observe(cfg)
        rec["steps"].append({"step": "upgrade_control", "result": up.get("ok"), "noop": up.get("noop")})
        rec["steps"].append({"step": "downgrade_control", "result": down.get("ok"), "noop": down.get("noop")})
        if pre["state"] == "head":
            rec["steps"].append({"step": "restore_head", "result": db.migrate(cfg, "upgrade").get("ok")})
        final = _observe(cfg)
        rec["final"] = final
        rec["ok"] = (pre["state"] in ("head", "base") and base["state"] == "base"
                     and seen.get("revision") == [HEAD_REVISION] and seen.get("inventory_is_head") is True
                     and failure.get("raised") == "MigrationFailed"
                     and "QualificationInjectedFailure" in failure.get("message", "")
                     and after_fail == base
                     and rec["after_upgrade"]["state"] == "head" and up.get("ok") is True and up.get("noop") is False
                     and rec["after_downgrade"] == base and down.get("ok") is True and down.get("noop") is False
                     and final == pre and all(s["result"] is True for s in rec["steps"]))
    except Exception as exc:  # noqa: BLE001
        rec["error"] = _err(exc)
    return rec


def run_all(lock: dict, runner: dict, view: str, pytest_settings: dict) -> dict:
    """Fixed order; each control is independent and recorded even if another fails."""
    return {"q08_live_identity": q08_live_identity(),
            "q09_native_extensions": q09_native_extensions(lock, view),
            "q10_system_libpq": q10_system_libpq(runner),
            "q11_resources_metadata": q11_resources_metadata(lock, view, pytest_settings),
            "q13_migration_rollback": q13_migration_rollback()}
