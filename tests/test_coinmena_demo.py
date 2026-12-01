"""CoinMENA demo: verification, number tracing, compliance, hash-bound approval, live fetch shape, full run."""
from __future__ import annotations

import copy
import json

import httpx
import pytest
import respx

from orchestra.demo.coinmena import content as W
from orchestra.demo.coinmena import data as D
from orchestra.demo.coinmena.analysis import analyse, fmt


@pytest.fixture(scope="module")
def profile():
    return D.load_profile()


@pytest.fixture(scope="module")
def snapshot():
    return D.load_snapshot(D.latest_snapshot())


@pytest.fixture(scope="module")
def an(snapshot, profile):
    return analyse(D.verify(snapshot, profile))


def _check(ds, name):
    return next(c for c in ds.checks if c.name == name)


def test_week_is_last_complete_monday_to_sunday_and_todays_candle_is_not_used(snapshot, profile):
    ds = D.verify(snapshot, profile)
    assert ds.week_start.weekday() == 0 and ds.week_end.weekday() == 6
    assert ds.week_end < ds.run_at.date()
    assert all(b.day < ds.run_at.date() for b in ds.bars["BTC"])
    assert "open candle" in _check(ds, "BTC candles").detail


def test_stale_cached_market_data_is_rejected_and_fresh_copy_used(snapshot, profile):
    ds = D.verify(snapshot, profile)
    assert _check(ds, "Coin market data (first, cached response) freshness").status == "fail"
    assert _check(ds, "Coin market data freshness").status == "pass"
    assert ds.markets["BTC"]["last_updated"].startswith(snapshot["captured_at"][:10])


def test_two_sources_that_disagree_drop_the_second_source(snapshot, profile):
    s = copy.deepcopy(snapshot)
    for m in s["markets"]:
        if m["symbol"] == "eth":
            m["current_price"] *= 1.05
    ds = D.verify(s, profile)
    assert _check(ds, "ETH price, two sources").status == "fail"
    assert "ETH" not in ds.markets and "ETH" in ds.bars


def test_incomplete_week_leaves_the_asset_out(snapshot, profile):
    s = copy.deepcopy(snapshot)
    s["klines"]["SOLUSDT"] = s["klines"]["SOLUSDT"][3:]
    ds = D.verify(s, profile)
    assert "SOL" in ds.excluded and "SOL" not in ds.bars


def test_weekly_change_is_monday_open_to_sunday_close(snapshot, profile, an):
    ds = D.verify(snapshot, profile)
    wk = [b for b in ds.bars["BTC"] if ds.week_start <= b.day <= ds.week_end]
    assert an.points["btc.wk"].value == pytest.approx((wk[-1].close / wk[0].open - 1) * 100)
    assert fmt(an.points["btc.close"]) == D.usd(wk[-1].close)


def test_every_demo_text_passes_editor_and_compliance(an, profile):
    wr = W.Writer(an)
    texts = []
    for k, v in W.weekly_texts(an, profile).items():
        texts += [wr.render(k, x) for x in (v if isinstance(v, list) else [v])]
    texts += [wr.render(k, v) for k, v in W.btc_texts(an, profile).items()]
    for post, langs in W.social_texts(an, profile).items():
        for lang, tpl in langs.items():
            t = wr.render(f"caption.{post}.{lang}", tpl, lang)
            assert W.review(t, profile, needs_disclaimer=True) == [], t.rendered
    for t in texts:
        assert W.review(t, profile) == [], t.rendered


def test_typed_number_and_advice_are_blocked(an, profile):
    t = W.Writer(an).render("x", W.INJECTED_DRAFT)
    rules = [(f.agent, f.rule) for f in W.review(t, profile, needs_disclaimer=True)]
    assert ("editor", "untraced_number") in rules
    assert rules.count(("compliance", "blocked_phrase")) >= 3
    assert ("compliance", "missing_disclaimer") in rules


def test_arabic_blocked_phrase_and_disclaimer(an, profile):
    wr = W.Writer(an)
    bad = wr.render("ar", "البيتكوين عند {btc.close}. ربح مضمون.", "ar")
    rules = [f.rule for f in W.review(bad, profile, needs_disclaimer=True)]
    assert "blocked_phrase" in rules and "missing_disclaimer" in rules
    # values are isolated left-to-right inside Arabic text and still count as traced
    assert "⁦" in bad.rendered and not W.scan_numbers(bad)


def test_direction_language_is_blocked_and_signals_only_describe(an, profile):
    t = W.Writer(an).render("x", "RSI is {btc.rsi}; a rebound is more likely.")
    assert {f.rule for f in W.check_compliance(t, profile)} == {"blocked_phrase"}
    for _, text in an.btc_signals_en:
        assert not W.check_compliance(W.Text("s", "en", text, text), profile), text


def test_unknown_token_is_an_error(an):
    with pytest.raises(KeyError):
        W.Writer(an).render("x", "Price {btc.target}")


def test_old_approval_does_not_approve_an_edited_package():
    from orchestra.demo.coinmena.pipeline import _tamper_test
    from orchestra.package import (AssetRef, DeliveryStep, DestinationPlan, PackageContent, PublicationPackage, TextPart)
    a = AssetRef(asset_id="img", order=1, role="slide", sha256="0" * 64, mime="image/png", bytes=10, width=1080, height=1350)
    body = "Total crypto market cap: $2.09T."
    pkg = PublicationPackage.build(PackageContent(
        org_id="coinmena_demo", run_id="t", version=1, content_class="x", language="en", text=TextPart(canonical_html=body, template="t"),
        assets=(a,), destinations=(DestinationPlan(destination_id="cm_instagram", platform="instagram",
                                                   delivery_plan=(DeliveryStep(mode="photo", body=body, parse_mode="none", asset_ids=("img",)),)),)))
    r = _tamper_test(pkg)
    assert r["original_hash"] != r["edited_hash"]
    assert r["result"].startswith("refused")


@respx.mock
def test_live_fetch_has_the_snapshot_shape(snapshot, profile):
    for a in profile["assets"]:
        respx.get(url__startswith=f"https://data-api.binance.vision/api/v3/klines?symbol={a['pair']}&").mock(
            return_value=httpx.Response(200, json=[r[:6] + [r[0] + 86399999, r[6], 1, "0", "0", "0"] for r in snapshot["klines"][a["pair"]]]))
    g = snapshot["global"]
    respx.get(D.CG_GLOBAL).mock(return_value=httpx.Response(200, json={"data": {
        "total_market_cap": {"usd": g["total_market_cap_usd"]}, "total_volume": {"usd": g["total_volume_usd"]},
        "market_cap_percentage": g["market_cap_percentage"], "market_cap_change_percentage_24h_usd": g["market_cap_change_percentage_24h_usd"],
        "updated_at": g["updated_at"], "active_cryptocurrencies": g["active_cryptocurrencies"]}}))
    respx.get(D.CG_MARKETS).mock(return_value=httpx.Response(200, json=snapshot["markets"]))
    respx.get(D.FNG).mock(return_value=httpx.Response(200, json={"data": [
        {"value": str(x["value"]), "value_classification": x["classification"], "timestamp": str(x["timestamp"])} for x in snapshot["fear_greed"]]}))
    live = D.fetch_live(profile)
    assert live["klines"]["BTCUSDT"] == snapshot["klines"]["BTCUSDT"]
    from datetime import datetime, timezone
    ds = D.verify(live, profile, now=datetime.fromisoformat(snapshot["captured_at"].replace("Z", "+00:00")))
    assert not [c for c in ds.checks if c.status == "fail"]
    assert analyse(ds).points["btc.wk"].value == pytest.approx(analyse(D.verify(snapshot, profile)).points["btc.wk"].value)


def test_full_run_stops_at_approval_then_publishes_to_outbox(tmp_path):
    from orchestra.demo.coinmena import render as R
    from orchestra.demo.coinmena.pipeline import decide_all, run
    try:
        with R.Browser():
            pass
    except R.QCError as ex:
        pytest.skip(f"no browser: {ex}")
    st = run(tmp_path)
    assert [s["agent"] for s in st["steps"]][-1] == "Approval gate"
    assert st["steps"][-1]["status"] == "waiting"
    assert not list((tmp_path / "outbox").rglob("*.json"))
    for f in ("report/weekly-market-pulse.pdf", "report/bitcoin-technical-analysis.pdf", "visuals/1-pulse.png",
              "visuals/2-movers.png", "visuals/3-levels.png", "index.html"):
        assert (tmp_path / f).stat().st_size > 1000, f
    assert (tmp_path / "report" / "weekly-market-pulse.pdf").read_bytes()[:4] == b"%PDF"

    done = decide_all(tmp_path, "rejected", "editor", package="visual-movers", reason="hold")
    assert len(done) == 3 and not list((tmp_path / "outbox").rglob("*.json"))
    decide_all(tmp_path, "approved", "officer")
    posts = list((tmp_path / "outbox").rglob("*.json"))
    assert len(posts) == 11  # the rejection is superseded by the later approval of the same content
    ar = json.loads(next((tmp_path / "outbox" / "cm_telegram_ar").glob("*.json")).read_text(encoding="utf-8"))
    assert "ليست نصيحة استثمارية" in ar["caption"]
    state = json.loads((tmp_path / "state" / "run.json").read_text(encoding="utf-8"))
    assert state["audit"]["intact"] is True
    assert sum(1 for ev in state["audit"]["events"] if ev["action"] == "publish.dry_run") == 11
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert "ORCHESTRA" not in page and "HARMOVIA AI" in page and "Not affiliated with CoinMENA" in page
    assert state["run_id"] in (tmp_path / "state" / "report.html").read_text(encoding="utf-8")


def test_autopilot_approves_by_policy_and_publishes(tmp_path):
    from orchestra.demo.coinmena import render as R
    from orchestra.demo.coinmena.pipeline import run
    try:
        with R.Browser():
            pass
    except R.QCError as ex:
        pytest.skip(f"no browser: {ex}")
    st = run(tmp_path, approval="autopilot")
    assert st["steps"][-1]["status"] == "done"
    assert len(list((tmp_path / "outbox").rglob("*.json"))) == 11
    assert {d["approver"] for d in st["decisions"]} == {"policy:autopilot"}
    assert "Approved by Autopilot" in (tmp_path / "index.html").read_text(encoding="utf-8")
