import json
from pathlib import Path

import pytest

from orchestra.data.sources.base import ParseError
from orchestra.data.sources.tse_live import TseFarabourseSource, TseIndicesSource, sector_name

FX = Path(__file__).parent / "fixtures"


def test_sector_names_are_cleaned():
    assert sector_name("27-فلزات اساسي") == "فلزات اساسی"
    assert sector_name("بيمه و بازنشسته66") == "بیمه و بازنشستگی"
    assert sector_name("26محصولات كامپيوتري الكترونيكي") == "محصولات کامپیوتری"
    assert sector_name("39-چند رشته اي ص") == "چندرشته‌ای صنعتی"
    assert sector_name("شاخص 30 شركت بزرگ") is None and sector_name("شاخص كل") is None


def test_real_index_list():
    res = TseIndicesSource().parse((FX / "tse_index_b1_sample.json").read_bytes())
    by = {(p.metric, p.subject): p for p in res.points}
    assert by[("index.equal.value", None)].value == 2425838.62
    assert by[("index.equal.change_pct", None)].value == pytest.approx(0.5403)
    sectors = [p for p in res.points if p.metric == "sector.change_pct"]
    assert len(sectors) > 30 and sectors[0].rank == 1
    assert sectors[0].value == max(p.value for p in sectors) and sectors[-1].value == min(p.value for p in sectors)
    assert all(p.value != 0 for p in sectors)  # untraded industries are left out
    assert by[("sector.change_pct", "ذغال سنگ")].value == pytest.approx(2.9766)
    assert not any("شاخص" in (p.subject or "") or any(c.isdigit() for c in (p.subject or "")) for p in sectors)


def test_real_farabourse_overview():
    res = TseFarabourseSource().parse((FX / "tse_overview_2_sample.json").read_bytes())
    by = {p.metric: p.value for p in res.points}
    assert by["index.fara.value"] == 71618.95 and by["market.trading_day"] == 20261117
    assert by["index.fara.change_pct"] == pytest.approx(286.62 / (71618.95 - 286.62) * 100)


@pytest.mark.parametrize("raw", [b"<html>", b'{"indexB1": []}', b'{"marketOverview": {"indexLastValue": 0}}'])
def test_changed_site_is_reported(raw):
    for src in (TseIndicesSource(), TseFarabourseSource()):
        with pytest.raises(ParseError):
            src.parse(raw)


def bourse_overview(value=7_976_412.3, change=186_480.0, day=20261111, state="بسته") -> bytes:
    """GetMarketOverview/1 in the captured shape of GetMarketOverview/2 (same endpoint, market 1)."""
    o = json.loads((FX / "tse_overview_2_sample.json").read_text(encoding="utf-8"))["marketOverview"]
    o.update(indexLastValue=value, indexChange=change, marketActivityDEven=day, marketStateTitle=state)
    return json.dumps({"marketOverview": o}, ensure_ascii=False).encode()


def test_bourse_overview():
    from orchestra.data.sources.tse_live import TseBourseSource
    res = TseBourseSource().parse(bourse_overview())
    by = {p.metric: p.value for p in res.points}
    assert by["index.total.value"] == 7_976_412.3 and by["index.total.change"] == 186_480.0
    assert by["index.total.change_pct"] == pytest.approx(186_480 / (7_976_412.3 - 186_480) * 100)
    assert by["market.trading_day"] == 20261111 and by["market.closed"] == 1.0
    assert {p.metric: p.value for p in TseBourseSource().parse(bourse_overview(state="باز")).points}["market.closed"] == 0.0
    assert TseBourseSource().url.endswith("/GetMarketOverview/1")


def test_bourse_overview_rejects_a_changed_site():
    from orchestra.data.sources.tse_live import TseBourseSource
    for raw in (b"<html>", b'{"marketOverview": {"indexLastValue": 0}}', bourse_overview(day=0)):
        with pytest.raises(ParseError):
            TseBourseSource().parse(raw)


def test_bourse_overview_real_answer():
    """TSE's real answer of 2026-11-25 (capture_sources): the index, its change, the trading day and the state."""
    from pathlib import Path

    from orchestra.data.sources.tse_live import TseBourseSource
    raw = (Path(__file__).parent / "fixtures" / "tse_overview_1_real.json").read_bytes()
    got = {p.metric: p.value for p in TseBourseSource().parse(raw).points}
    assert got["index.total.value"] == 8673676.85 and got["index.total.change"] == 82177.96
    assert round(got["index.total.change_pct"], 2) == 0.96 and got["market.trading_day"] == 20261125
    assert got["market.closed"] == 1


# ------------------------------------------------------------------ individual money flow (real capture, 2026-12-01 12:28)

def money_flow_raw(**replace) -> bytes:
    """The three answers as the source keeps them: one JSON record of name -> text."""
    import gzip
    files = {"client_type": "clienttype_all", "market_watch": "market_watch", "indices": "index_b1"}
    texts = {k: gzip.decompress((FX / f"tse_{f}_real.json.gz").read_bytes()).decode() for k, f in files.items()}
    texts.update(replace)
    return json.dumps(texts, ensure_ascii=False).encode()


def test_real_money_flow_matches_the_market_page_of_the_same_minute():
    from orchestra.data.sources.tse_live import TseMoneyFlowSource
    res = TseMoneyFlowSource().parse(money_flow_raw())
    by = {(p.metric, p.subject): p.value for p in res.points}
    assert by[("stocks.real_money_net", None)] / 1e9 == pytest.approx(-154.1, abs=0.1)  # toman: stocks and rights only
    assert by[("stocks.trade_value", None)] / 1e12 == pytest.approx(46.66, abs=0.01)
    # bourse-trader, read in the same run (captures/20261201-1228): خودرو 301.1، شیمیایی −570.9، فلزات −194.9 (میلیارد)
    assert by[("real_money_net.group.top_in", "خودرو")] / 1e9 == pytest.approx(301.1, rel=0.01)
    assert by[("real_money_net.group.top_out", "شیمیایی")] / 1e9 == pytest.approx(-570.9, rel=0.01)
    assert by[("real_money_net.group.top_out", "فلزات اساسی")] / 1e9 == pytest.approx(-194.9, rel=0.03)
    ins = [p for p in res.points if p.metric == "real_money_net.group.top_in"]
    assert [p.rank for p in ins] == list(range(1, 11)) and ins[0].subject == "خودرو"
    assert ("real_money_net.group.top_in", "بانک‌ها") in by and ("real_money_net.group.top_out", "فراورده‌های نفتی") in by
    assert not any("صندوق" in (p.subject or "") for p in res.points) and res.warnings == []


def test_one_answer_missing_or_changed_is_reported():
    from orchestra.data.sources.tse_live import TseMoneyFlowSource
    src = TseMoneyFlowSource()
    for raw in (b"{}", money_flow_raw(market_watch="<html>502</html>"), money_flow_raw(client_type='{"clientTypeAllDto": []}')):
        with pytest.raises(ParseError):
            src.parse(raw)
    assert set(src.urls) == {"client_type", "market_watch", "indices"} and "GetMarketWatch" in src.urls["market_watch"]
