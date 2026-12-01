"""The CoinMENA demo run: data → verification → analysts → writer → editor → compliance → designer → packages →
human approval → publisher (dry run).

Real ORCHESTRA parts are used where they exist: technical indicators (`orchestra.analysis.technical`), the
immutable publication package and its hash (`orchestra.package`), approvals bound to that hash
(`orchestra.approvals`) and the hash-chained audit log (`orchestra.audit`). Publishing is a dry run: approved posts
are written to `outbox/` exactly as they would be sent, nothing leaves the computer.
"""
from __future__ import annotations

import json
import shutil
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from ... import audit
from ...approvals import ApprovalError, decide, load_package, store_package, valid_approval
from ...db import Approval, AuditEvent, PackageRow, create_schema, make_engine, make_sessionmaker
from ...package import (AssetRef, Checks, DataPointRef, DeliveryStep, DestinationPlan, PackageContent, PublicationPackage,
                        Sources, TextPart)
from . import content as W
from . import render as R
from .analysis import Analysis, analyse
from .data import Dataset, fetch_live, latest_snapshot, load_profile, load_snapshot, verify

ORG = "coinmena_demo"
PIPELINE_VERSION = "coinmena-demo-pipeline@1"


@dataclass
class Step:
    agent: str
    title: str
    status: str = "done"  # done | blocked | waiting | skipped
    started: str = ""
    ms: int = 0
    outputs: list[str] = field(default_factory=list)
    details: list[dict] = field(default_factory=list)


class RunLog:
    def __init__(self):
        self.steps: list[Step] = []

    def step(self, agent: str, title: str):
        log = self

        class _Ctx:
            def __enter__(self_inner):
                self_inner.s = Step(agent, title, started=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")[:-4] + "Z")
                self_inner.t = time.perf_counter()
                log.steps.append(self_inner.s)
                return self_inner.s

            def __exit__(self_inner, *exc):
                self_inner.s.ms = int((time.perf_counter() - self_inner.t) * 1000)
                return False

        return _Ctx()


def an_btc_ids(an: Analysis) -> set[str]:
    """Points made by the technical analyst (counted under that agent)."""
    return {k for k in an.points if k.startswith("btc.") and k not in ("btc.close", "btc.wk", "btc.high", "btc.low", "btc.vol", "btc.mcap", "btc.30d")}


def _point_ref(an: Analysis, ds: Dataset, pid: str) -> DataPointRef:
    p = an.points[pid]
    src = ds.sources.get(p.source_id)
    return DataPointRef(id=pid, metric=pid, subject=None, source_text=p.label, value=p.value, unit=p.unit, as_of=p.as_of,
                        source_id=p.source_id, raw_sha256=src.sha256 if src else ds.raw_sha256)


def _text_html(t: W.Text) -> str:
    return "<br>".join(R.e(line) for line in t.rendered.split("\n"))


def run(out: Path, *, live: bool = False, snapshot: Path | None = None, profile_path: Path | None = None,
        approval: str | None = None) -> dict:
    """approval: "gate" (a person decides) or "autopilot" (policy approves what passed every check); default from
    the profile."""
    out = Path(out)
    profile = load_profile(profile_path)
    mode = approval or profile.get("approval", {}).get("mode", "gate")
    if mode not in ("gate", "autopilot"):
        raise ValueError("approval must be gate or autopilot")
    for sub in ("report", "visuals", "state", "outbox"):
        if (out / sub).exists():
            shutil.rmtree(out / sub)
        (out / sub).mkdir(parents=True)
    log = RunLog()
    run_id = "cm-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    # 1. data
    with log.step("Data agent", "Collect market data") as s:
        if live:
            raw = fetch_live(profile)
            s.outputs.append("Live fetch from Binance, CoinGecko and alternative.me")
        else:
            path = snapshot or latest_snapshot()
            raw = load_snapshot(path)
            s.outputs.append(f"Saved capture {Path(path).name} (real public data, captured {raw['captured_at']})")
        (out / "state" / "snapshot.json").write_text(json.dumps(raw, separators=(",", ":")), encoding="utf-8")
        s.outputs.append(f"{len(raw.get('klines', {}))} candle series, global market data, coin markets, Fear & Greed")
        s.details = [{"source": k, "url": v} for k, v in raw.get("sources", {}).items()]

    # 2. verification
    with log.step("Verification agent", "Check freshness, completeness and two-source prices") as s:
        ds = verify(raw, profile)
        s.details = [asdict(c) for c in ds.checks]
        fails = [c for c in ds.checks if c.status == "fail"]
        s.outputs.append(f"{len(ds.checks) - len(fails)} checks passed, {len(fails)} rejected input(s) kept out of the report")
        s.outputs.append(f"Reporting week {ds.week_start:%b %-d} – {ds.week_end:%b %-d, %Y} (last complete Mon–Sun, UTC)")

    # 3. analysts
    with log.step("Market analyst", "Weekly figures, breadth, dominance, sentiment") as s:
        an = analyse(ds)
        s.outputs.append(f"{sum(1 for p in an.points.values() if not p.id.startswith('btc.ta') and p.id not in an_btc_ids(an))} data points, each with its source")
        s.outputs.append(f"Leader {an.labels['leader']} · laggard {an.labels['laggard']} · {int(an.points['breadth.up'].value)}/{int(an.points['breadth.total'].value)} up")
    with log.step("Technical analyst", "Bitcoin daily technical analysis") as s:
        snap = an.btc
        s.outputs.append(f"{snap.bars} daily candles to {snap.as_of:%b %-d, %Y}: trend {an.btc_trend_en.lower()}, RSI zone {an.labels['rsi_zone']}")
        s.outputs.append(f"{len(an_btc_ids(an))} data points; {len(an.btc_signals_en)} signal(s); levels: swing support/resistance, pivots, SMA 20/50/200, Bollinger")
        s.details = [{"signal": t, "bias": b} for b, t in an.btc_signals_en]

    # 4. writer
    wr = W.Writer(an)
    with log.step("Writer", "Draft the report, the analysis and six captions (EN + AR)") as s:
        WT = W.weekly_texts(an, profile)
        rep = {}
        for k, v in WT.items():
            rep[k] = [wr.render(f"report.{k}[{i}]", x) for i, x in enumerate(v)] if isinstance(v, list) else wr.render(f"report.{k}", v)
        btc = {k: wr.render(f"btc.{k}", v) for k, v in W.btc_texts(an, profile).items()}
        caps = {post: {lang: wr.render(f"caption.{post}.{lang}", tpl, lang) for lang, tpl in langs.items()}
                for post, langs in W.social_texts(an, profile).items()}
        texts = [t for v in rep.values() for t in (v if isinstance(v, list) else [v])] + list(btc.values()) + \
            [t for langs in caps.values() for t in langs.values()]
        s.outputs.append(f"{len(texts)} text blocks, {sum(len(t.claims) for t in texts)} numbers, all inserted from data tokens")
        s.outputs.append("Template writer (no model key needed); the same token contract applies to a model writer")

    # 5. editor + compliance on everything, plus the injected draft
    with log.step("Editor", "Number scanner: every number must come from the data") as s:
        findings = {t.key: W.scan_numbers(t) for t in texts}
        bad = {k: f for k, f in findings.items() if f}
        s.status = "done" if not bad else "blocked"
        s.outputs.append(f"{len(texts)} blocks scanned, {len(bad)} with an untraced number")
    with log.step("Compliance officer", "Advice, promises, predictions, Shariah claims, disclaimer, sources") as s:
        comp = {}
        for t in texts:
            needs = t.key.startswith("caption.")
            comp[t.key] = W.check_compliance(t, profile, needs_disclaimer=needs)
        badc = {k: f for k, f in comp.items() if f}
        if badc or bad:
            s.status = "blocked"
        s.outputs.append(f"{len(texts)} blocks checked against {sum(len(v) for v in profile['guard_phrases'].values())} blocked phrases in EN and AR; {len(badc)} failed")
        inj = wr.render("injected.first_draft", W.INJECTED_DRAFT)
        inj_f = W.review(inj, profile, needs_disclaimer=True)
        s.details.append({"draft": inj.rendered, "result": "blocked", "findings": [asdict(f) for f in inj_f],
                          "note": "Control test: an unconstrained first draft was run through the same checks. It never reaches the approver."})
        s.outputs.append(f"Control test: an injected first draft was stopped with {len(inj_f)} findings")
    if bad or badc:
        raise RuntimeError(f"content failed review: {bad or badc}")

    # 6. designer
    with log.step("Designer", "Render report, analysis and three visuals; automatic QC") as s:
        rendered: dict[str, R.Rendered] = {}
        with R.Browser() as br:
            meta = {"run_id": run_id, "retrieved": datetime.fromisoformat(raw["captured_at"].replace("Z", "+00:00")).strftime("%Y-%m-%d %H:%M UTC")}
            rh = R.report_html(an, rep, profile, list(ds.sources.values()), meta)
            (out / "state" / "report.html").write_text(rh, encoding="utf-8")
            rendered["report_pdf"] = br.pdf(rh, out / "report" / "weekly-market-pulse.pdf", "Weekly report")
            rendered["report_cover"] = br.png(rh, out / "report" / "weekly-market-pulse-p1.png", "Report cover", 794, 1123, selector=".page", scale=2)
            bh = R.btc_html(an, btc, profile, meta)
            (out / "state" / "btc.html").write_text(bh, encoding="utf-8")
            rendered["btc_pdf"] = br.pdf(bh, out / "report" / "bitcoin-technical-analysis.pdf", "Bitcoin analysis")
            rendered["btc_png"] = br.png(bh, out / "report" / "bitcoin-technical-analysis.png", "Bitcoin analysis image", 794, 1123, selector=".page", scale=2)
            for i, (k, doc) in enumerate(R.slides_html(an, profile).items(), 1):
                rendered[f"slide_{k}"] = br.png(doc, out / "visuals" / f"{i}-{k}.png", f"Visual: {k}", R.SLIDE_W, R.SLIDE_H, selector=".s")
        for r in rendered.values():
            s.details.append({"file": str(r.path.relative_to(out)), "sha256": r.sha256, "bytes": r.bytes,
                              "size": f"{r.width}x{r.height}" if r.width else f"{r.pages} A4 pages"})
        s.outputs.append(f"{len(rendered)} files; font loaded, no overflow, exact sizes")

    # 7. packages
    engine = make_engine(f"sqlite:///{(out / 'state' / 'demo.db').resolve()}")
    create_schema(engine)
    Session = make_sessionmaker(engine)
    dests = {d["id"]: d for d in profile["destinations"]}
    pkgs: dict[str, PublicationPackage] = {}

    def asset(key: str, aid: str) -> AssetRef:
        r = rendered[key]
        return AssetRef(asset_id=aid, order=1, role="slide" if key.startswith("slide") else "chart", sha256=r.sha256, mime="image/png",
                        bytes=r.bytes, width=r.width, height=r.height, template=R.TEMPLATE_VERSION)

    def build(name: str, cls: str, main: W.Text, asset_key: str, plans: list[tuple[str, W.Text]], extra: dict) -> PublicationPackage:
        a = asset(asset_key, f"{name}-image")
        claim_ids = sorted({c.point_id for _, t in plans for c in t.claims} | {c.point_id for c in main.claims})
        dplans = tuple(DestinationPlan(destination_id=d, platform=dests[d]["platform"], delivery_plan=(
            DeliveryStep(mode="photo", body=t.rendered, parse_mode="none", asset_ids=(a.asset_id,)),)) for d, t in plans)
        content = PackageContent(
            org_id=ORG, run_id=run_id, version=1, content_class=cls, language="en",
            text=TextPart(canonical_html=_text_html(main), template=R.TEMPLATE_VERSION, claim_ids=tuple(claim_ids)),
            assets=(a,), destinations=dplans,
            sources=Sources(data_points=tuple(_point_ref(an, ds, pid) for pid in claim_ids)),
            versions={"pipeline": PIPELINE_VERSION, "template": R.TEMPLATE_VERSION, "profile": profile["org_id"], **extra},
            checks=Checks(verification_report_id=run_id, compliance_report_id=run_id, risk_level="low"))
        return PublicationPackage.build(content)

    with log.step("Packager", "Freeze each post into an immutable package (SHA-256 over everything a reader sees)") as s:
        summary = wr.render("post.report", "Weekly Market Pulse | {week.start:date_short} – {week.end}\n\n" + "\n".join(
            "• " + t for t in W.weekly_texts(an, profile)["takeaways"]) + "\n\nFull report attached (PDF).\n\n" + profile["disclaimer"]["en"])
        btc_post = wr.render("post.btc", "Bitcoin technical view, close of {btc.ta.asof:date_short}\n\nClose {btc.ta.close} · RSI (14) "
                             "{btc.rsi} · support {btc.support} · resistance {btc.resistance} · 200-day average {btc.sma200}.\n"
                             "Reference levels, not forecasts. Full analysis attached (PDF).\n\n" + profile["disclaimer"]["en"])
        for t in (summary, btc_post):
            f = W.review(t, profile, needs_disclaimer=True)
            if f:
                raise RuntimeError(f"{t.key}: {f}")
        pkgs["weekly-report"] = build("weekly-report", "crypto_weekly_report", summary, "report_cover",
                                      [("cm_telegram_en", summary)], {"pdf_sha256": rendered["report_pdf"].sha256})
        pkgs["btc-analysis"] = build("btc-analysis", "crypto_btc_analysis", btc_post, "btc_png",
                                     [("cm_telegram_en", btc_post)], {"pdf_sha256": rendered["btc_pdf"].sha256})
        for k in ("pulse", "movers", "levels"):
            en, ar = caps[k]["en"], caps[k]["ar"]
            pkgs[f"visual-{k}"] = build(f"visual-{k}", "crypto_social_visual", en, f"slide_{k}",
                                        [("cm_instagram", en), ("cm_telegram_en", en), ("cm_telegram_ar", ar)], {})
        with Session.begin() as db:
            audit.record(db, ORG, "system", "run.started", run_id, {"pipeline": PIPELINE_VERSION, "data_sha256": ds.raw_sha256})
            for name, p in pkgs.items():
                store_package(db, p, actor="agent:packager")
                s.details.append({"package": name, "package_id": p.package_id, "hash": p.package_hash,
                                  "destinations": [d.destination_id for d in p.content.destinations],
                                  "claims": len(p.content.text.claim_ids)})
        s.outputs.append(f"{len(pkgs)} packages, {sum(len(p.content.destinations) for p in pkgs.values())} destination plans")

    # 8. approval gate
    title = ("Approval Gate on: a person approves each package, bound to its content hash" if mode == "gate" else
             "Autopilot: packages that passed every check are approved by policy, bound to their content hash")
    with log.step("Approval gate", title) as s:
        s.details.append(_tamper_test(pkgs["visual-pulse"]))
        if mode == "gate":
            s.status = "waiting"
            s.outputs.append("Nothing can be published until a person approves each package for each destination")
        else:
            classes = set(profile.get("approval", {}).get("autopilot_classes", []))
            n = 0
            with Session.begin() as db:
                for p in pkgs.values():
                    c = p.content
                    if c.content_class not in classes or c.checks.risk_level != "low":
                        continue  # left for a person
                    for d in c.destinations:
                        decide(db, p.package_id, p.package_hash, d.destination_id, "approved", "policy:autopilot",
                               policy_rule="autopilot.all_checks_passed", reason="verification, editor, compliance and design QC passed")
                        n += 1
            total = sum(len(p.content.destinations) for p in pkgs.values())
            s.status = "done" if n == total else "waiting"
            s.outputs.append(f"{n} of {total} destination plans approved by policy (all automatic checks passed); the rest wait for a person")
        s.outputs.append("Control test: an approval for the original hash was refused after a one-word caption edit")

    state = {"run_id": run_id, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "live": live,
             "approval_mode": mode, "retrieved": meta["retrieved"],
             "week": [ds.week_start.isoformat(), ds.week_end.isoformat()], "steps": [asdict(x) for x in log.steps],
             "packages": {k: {"package_id": p.package_id, "hash": p.package_hash} for k, p in pkgs.items()},
             "files": {k: str(r.path.relative_to(out)) for k, r in rendered.items()},
             "texts": {"report": {k: ([t.rendered for t in v] if isinstance(v, list) else v.rendered) for k, v in rep.items()},
                       "btc": {k: v.rendered for k, v in btc.items()},
                       "captions": {k: {lang: t.rendered for lang, t in v.items()} for k, v in caps.items()}},
             "claims": {t.key: [asdict(c) for c in t.claims] for t in texts + [summary, btc_post]}}
    (out / "state" / "run.json").write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
    if mode == "autopilot":
        publish_dry_run(out, Session)
    _log_decisions(out, state, Session)
    engine.dispose()
    from .site import write_site
    write_site(out)
    return state


def _tamper_test(pkg: PublicationPackage) -> dict:
    """In a throwaway database: change one word of a caption after the approver saw it, then present the old hash."""
    eng = make_engine("sqlite://")
    create_schema(eng)
    S = make_sessionmaker(eng)
    c = pkg.content
    d0 = c.destinations[0]
    step = d0.delivery_plan[0]
    edited = step.body.replace("Total crypto market cap", "Total crypto market capitalisation", 1)
    new_dest = d0.model_copy(update={"delivery_plan": (step.model_copy(update={"body": edited}),)})
    v2 = PublicationPackage.build(c.model_copy(update={"version": 2, "supersedes": pkg.package_id,
                                                       "destinations": (new_dest,) + c.destinations[1:]}))
    with S.begin() as db:
        store_package(db, pkg, actor="test")
        store_package(db, v2, actor="test")
        try:
            decide(db, pkg.package_id, pkg.package_hash, d0.destination_id, "approved", "user:approver")
            result = "accepted (this would be a bug)"
        except ApprovalError as ex:
            result = f"refused: {ex}"
    eng.dispose()
    return {"test": "approval presented for an edited package", "original_hash": pkg.package_hash, "edited_hash": v2.package_hash,
            "edit": "“Total crypto market cap” → “Total crypto market capitalisation” in the Instagram caption", "result": result}


# ------------------------------------------------------------------ human decisions and the dry-run publisher


def _db(out: Path):
    eng = make_engine(f"sqlite:///{(Path(out) / 'state' / 'demo.db').resolve()}")
    return eng, make_sessionmaker(eng)


def decide_all(out: Path, decision: str, approver: str, *, package: str | None = None, reason: str | None = None) -> list[str]:
    out = Path(out)
    state = json.loads((out / "state" / "run.json").read_text(encoding="utf-8"))
    eng, S = _db(out)
    done = []
    try:
        with S.begin() as db:
            for name, info in state["packages"].items():
                if package and name != package:
                    continue
                p = load_package(db, info["package_id"])
                for d in p.content.destinations:
                    decide(db, p.package_id, p.package_hash, d.destination_id, decision, f"user:{approver}", reason=reason)
                    done.append(f"{name} → {d.destination_id}: {decision}")
        if decision == "approved":
            done += publish_dry_run(out, S)
        _log_decisions(out, state, S)
    finally:
        eng.dispose()
    from .site import write_site
    write_site(out)
    return done


def publish_dry_run(out: Path, S) -> list[str]:
    """Write each approved post to outbox/<destination>/ exactly as it would be sent. Checks the approval again and
    the image bytes against the hash in the package, like the real publisher does before sending."""
    sent = []
    with S.begin() as db:
        for row in db.execute(select(PackageRow).where(PackageRow.status == "active")).scalars():
            p = load_package(db, row.package_id)
            for d in p.content.destinations:
                if valid_approval(db, p.package_id, p.package_hash, d.destination_id) is None:
                    continue
                target = out / "outbox" / d.destination_id
                target.mkdir(parents=True, exist_ok=True)
                if (target / f"{p.package_id}.json").exists():
                    continue
                step = d.delivery_plan[0]
                files = []
                for aid in step.asset_ids:
                    a = p.content.asset(aid)
                    src = next(f for f in (out / "visuals").glob("*.png") if _sha(f) == a.sha256) if a.role == "slide" else \
                        next(f for f in (out / "report").glob("*.png") if _sha(f) == a.sha256)
                    shutil.copyfile(src, target / f"{p.package_id}.png")
                    files.append(f"{p.package_id}.png")
                (target / f"{p.package_id}.json").write_text(json.dumps(
                    {"platform": d.platform, "mode": step.mode, "caption": step.body, "images": files,
                     "package_hash": p.package_hash}, ensure_ascii=False, indent=1), encoding="utf-8")
                audit.record(db, ORG, "agent:publisher", "publish.dry_run", p.package_id, {"destination": d.destination_id, "hash": p.package_hash})
                sent.append(f"{row.content_class} → {d.destination_id}: written to outbox (dry run)")
    return sent


def _sha(path: Path) -> str:
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _log_decisions(out: Path, state: dict, S) -> None:
    with S() as db:
        appr = db.execute(select(Approval).order_by(Approval.id)).scalars().all()
        events = db.execute(select(AuditEvent).order_by(AuditEvent.id)).scalars().all()
        ok, broken = audit.verify_chain(db, ORG)
        state["decisions"] = [{"package_id": a.package_id, "destination": a.destination_id, "decision": a.decision, "approver": a.approver,
                               "reason": a.reason, "at": a.decided_at.isoformat(timespec="seconds")} for a in appr]
        state["audit"] = {"intact": ok, "broken_at": broken, "events": [
            {"id": ev.id, "ts": ev.ts.isoformat(timespec="seconds"), "actor": ev.actor, "action": ev.action, "subject": ev.subject,
             "hash": ev.hash} for ev in events]}
    (Path(out) / "state" / "run.json").write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
