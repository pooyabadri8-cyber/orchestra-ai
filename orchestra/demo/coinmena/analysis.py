"""Analyst agents for the CoinMENA demo: weekly market figures and the Bitcoin technical analysis.

Everything here is computed in code from the verified dataset. The output is a set of `Point`s (each with its
source) plus a few code-made labels (which coin led, which way the trend points). The writer only refers to points
by id; it never sees a number it could retype wrongly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone

from ...analysis import technical as ta
from .data import Dataset, Point, usd

# ------------------------------------------------------------------ formatting (the only place numbers become text)


def big_usd(x: float) -> str:
    for div, s in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if abs(x) >= div:
            return f"${x / div:,.2f}{s}"
    return usd(x)


def fmt(p: Point, style: str | None = None) -> str:
    style = style or {"usd": "usd", "usd_big": "big", "pct": "signed", "share": "pct", "index": "int", "count": "int",
                      "ratio": "ratio", "date": "date"}[p.unit]
    v = p.value
    if style == "usd":
        return usd(v)
    if style == "big":
        return big_usd(v)
    if style == "signed":
        return f"{v:+.2f}%"
    if style == "abs":
        return f"{abs(v):.2f}%"
    if style == "pct":
        return f"{v:.1f}%"
    if style == "int":
        return f"{v:,.0f}"
    if style == "ratio":
        return f"{v:.2f}x"
    if style == "ratio4":
        return f"{v:.5f}"
    if style == "date":
        return date.fromordinal(int(v)).strftime("%b %-d, %Y")
    if style == "date_short":
        return date.fromordinal(int(v)).strftime("%b %-d")
    raise ValueError(style)


@dataclass
class AssetWeek:
    symbol: str
    name: str
    open: float
    close: float
    change_pct: float
    high: float
    low: float
    volume_usd: float
    closes: list[float]
    market_cap: float | None = None


@dataclass
class Analysis:
    points: dict[str, Point] = field(default_factory=dict)
    weekly: list[AssetWeek] = field(default_factory=list)
    btc: ta.TechnicalSnapshot | None = None
    btc_bars: list[ta.Bar] = field(default_factory=list)
    eth_bars: list[ta.Bar] = field(default_factory=list)
    btc_signals_en: list[tuple[str, str]] = field(default_factory=list)  # (bias, text)
    btc_trend_en: str = ""
    labels: dict[str, str] = field(default_factory=dict)  # code-made words: leader, laggard, mood, ...

    def add(self, pid: str, label: str, value: float, unit: str, source_id: str, as_of: datetime) -> Point:
        p = Point(pid, label, float(value), unit, source_id, as_of)
        self.points[pid] = p
        return p


_SIGNALS_EN = {
    "rsi_overbought": "RSI (14) is above 70, the level conventionally labelled overbought. This describes recent momentum only; it is not a trading signal.",
    "rsi_oversold": "RSI (14) is below 30, the level conventionally labelled oversold. This describes recent momentum only; it is not a trading signal.",
    "macd_cross_up": "The MACD line crossed above its signal line in the last few sessions.",
    "macd_cross_down": "The MACD line crossed below its signal line in the last few sessions.",
    "golden_cross": "The 50-day average moved above the 200-day average (golden cross).",
    "death_cross": "The 50-day average moved below the 200-day average (death cross).",
    "above_upper_band": "Price closed above the upper Bollinger Band (20, 2).",
    "below_lower_band": "Price closed below the lower Bollinger Band (20, 2).",
    "volume_spike": "Volume was more than twice its 20-day average.",
}
_TREND_EN = {"صعودی": "Uptrend", "نزولی": "Downtrend", "خنثی": "Range-bound", "صعودی کوتاه‌مدت": "Short-term uptrend",
             "نزولی کوتاه‌مدت": "Short-term downtrend", "نامشخص": "Undetermined"}


def _end_of(d: date) -> datetime:
    return datetime.combine(d + timedelta(days=1), time.min, timezone.utc)


def analyse(ds: Dataset) -> Analysis:
    an = Analysis()
    ws, we = ds.week_start, ds.week_end
    week_as_of = _end_of(we)
    an.add("week.start", "Week start", ws.toordinal(), "date", "run", week_as_of)
    an.add("week.end", "Week end", we.toordinal(), "date", "run", week_as_of)

    # ---- weekly per asset
    for sym, bars in ds.bars.items():
        wk = [b for b in bars if ws <= b.day <= we]
        src = f"binance:{sym}USDT"
        a = AssetWeek(sym, sym, wk[0].open, wk[-1].close, (wk[-1].close / wk[0].open - 1) * 100,
                      max(b.high for b in wk), min(b.low for b in wk), sum(ds.quote_volume[sym][b.day] for b in wk),
                      [wk[0].open] + [b.close for b in wk])
        m = ds.markets.get(sym)
        if m and m.get("market_cap"):
            a.market_cap = float(m["market_cap"])
        an.weekly.append(a)
        k = sym.lower()
        an.add(f"{k}.close", f"{sym} weekly close", a.close, "usd", src, week_as_of)
        an.add(f"{k}.wk", f"{sym} weekly change", a.change_pct, "pct", src, week_as_of)
        an.add(f"{k}.high", f"{sym} weekly high", a.high, "usd", src, week_as_of)
        an.add(f"{k}.low", f"{sym} weekly low", a.low, "usd", src, week_as_of)
        an.add(f"{k}.vol", f"{sym} weekly spot volume on Binance", a.volume_usd, "usd_big", src, week_as_of)
        if m:
            mas = ds.sources["coingecko:markets"].as_of
            if m.get("market_cap"):
                an.add(f"{k}.mcap", f"{sym} market cap", m["market_cap"], "usd_big", "coingecko:markets", mas)
            if m.get("price_change_percentage_30d_in_currency") is not None:
                an.add(f"{k}.30d", f"{sym} 30-day change", m["price_change_percentage_30d_in_currency"], "pct", "coingecko:markets", mas)
    names = {"BTC": "Bitcoin", "ETH": "Ethereum", "BNB": "BNB", "XRP": "XRP", "SOL": "Solana", "DOGE": "Dogecoin",
             "ADA": "Cardano", "LINK": "Chainlink", "AVAX": "Avalanche"}
    for a in an.weekly:
        a.name = names.get(a.symbol, a.symbol)
    an.weekly.sort(key=lambda a: -a.change_pct)
    lead, lag = an.weekly[0], an.weekly[-1]
    an.labels.update(leader=lead.symbol, leader_name=lead.name, laggard=lag.symbol, laggard_name=lag.name)
    up = sum(1 for a in an.weekly if a.change_pct > 0)
    an.add("breadth.up", "Assets up on the week", up, "count", "derived", week_as_of)
    an.add("breadth.total", "Assets covered", len(an.weekly), "count", "derived", week_as_of)
    btc_w = next(a for a in an.weekly if a.symbol == "BTC")
    if "ETH" in ds.bars:
        eth_w = next(a for a in an.weekly if a.symbol == "ETH")
        rel = (eth_w.close / btc_w.close) / (eth_w.open / btc_w.open) * 100 - 100
        an.add("ethbtc.wk", "ETH/BTC weekly change", rel, "pct", "derived", week_as_of)
    an.labels["direction"] = "higher" if btc_w.change_pct > 0 else "lower"
    alts = [a for a in an.weekly if a.symbol != "BTC"]
    beat = sum(1 for a in alts if a.change_pct > btc_w.change_pct)
    an.add("alts.beat_btc", "Altcoins that beat BTC", beat, "count", "derived", week_as_of)
    an.add("alts.total", "Altcoins covered", len(alts), "count", "derived", week_as_of)

    # ---- global
    g = ds.global_
    if g:
        s = ds.sources["coingecko:global"].as_of
        an.add("mkt.cap", "Total crypto market cap", g["total_market_cap_usd"], "usd_big", "coingecko:global", s)
        an.add("mkt.vol24", "24h trading volume (all markets)", g["total_volume_usd"], "usd_big", "coingecko:global", s)
        an.add("mkt.cap24", "Market cap, 24h change", g["market_cap_change_percentage_24h_usd"], "pct", "coingecko:global", s)
        pct = g["market_cap_percentage"]
        an.add("dom.btc", "Bitcoin dominance", pct["btc"], "share", "coingecko:global", s)
        if "eth" in pct:
            an.add("dom.eth", "Ethereum dominance", pct["eth"], "share", "coingecko:global", s)
        stables = sum(pct.get(k, 0) for k in ("usdt", "usdc"))
        if stables:
            an.add("dom.stables", "USDT + USDC share", stables, "share", "coingecko:global", s)
            an.add("dom.other", "All other assets", 100 - pct["btc"] - pct.get("eth", 0) - stables, "share", "coingecko:global", s)

    # ---- sentiment
    if ds.fear_greed:
        s = ds.sources["alternative:fng"].as_of
        fg = ds.fear_greed
        an.add("fng.now", "Fear & Greed Index", fg[0]["value"], "index", "alternative:fng", s)
        last7 = [x["value"] for x in fg[:7]]
        an.add("fng.avg7", "Fear & Greed, 7-day average", sum(last7) / len(last7), "index", "alternative:fng", s)
        an.labels["fng_class"] = fg[0]["classification"]

    # ---- Bitcoin technical analysis on all complete candles
    bars = ds.bars["BTC"]
    an.btc_bars = bars
    an.eth_bars = ds.bars.get("ETH", [])
    snap = ta.snapshot(bars)
    an.btc = snap
    src, as_of = "binance:BTCUSDT", _end_of(snap.as_of)
    an.add("btc.ta.asof", "Analysis date", snap.as_of.toordinal(), "date", src, as_of)
    labels = {"price.close": ("btc.ta.close", "BTC daily close", "usd"), "price.change_pct": ("btc.ta.d1", "BTC 1-day change", "pct"),
              "sma.20": ("btc.sma20", "20-day average", "usd"), "sma.50": ("btc.sma50", "50-day average", "usd"),
              "sma.200": ("btc.sma200", "200-day average", "usd"), "rsi.14": ("btc.rsi", "RSI (14)", "index"),
              "macd.hist": ("btc.macd_hist", "MACD histogram", "usd"), "bollinger.lower": ("btc.bb_low", "Lower Bollinger Band", "usd"),
              "bollinger.upper": ("btc.bb_up", "Upper Bollinger Band", "usd"), "atr.14": ("btc.atr", "ATR (14)", "usd"),
              "atr.14_pct": ("btc.atr_pct", "ATR as % of price", "share"), "level.support": ("btc.support", "Nearest support", "usd"),
              "level.resistance": ("btc.resistance", "Nearest resistance", "usd"), "pivot.p": ("btc.pivot", "Daily pivot", "usd"),
              "range.high_250": ("btc.hi250", "High of the period", "usd"), "range.low_250": ("btc.lo250", "Low of the period", "usd"),
              "range.from_high_pct": ("btc.from_hi", "Distance from the period high", "pct"), "stoch.k": ("btc.stoch", "Stochastic %K", "index"),
              "volume.ratio_20": ("btc.volratio", "Volume vs 20-day average", "ratio")}
    for k, (pid, label, unit) in labels.items():
        if k in snap.values:
            an.add(pid, label, snap.values[k], unit, src, as_of)
    an.add("btc.bars", "Daily candles analysed", snap.bars, "count", src, as_of)
    an.btc_trend_en = _TREND_EN.get(snap.trend, snap.trend)
    an.btc_signals_en = [(s.bias, _SIGNALS_EN.get(s.code, s.code)) for s in snap.signals]
    v = snap.values
    an.labels["btc_vs_200"] = "below" if v["price.close"] < v.get("sma.200", float("inf")) else "above"
    an.labels["btc_vs_50"] = "below" if v["price.close"] < v.get("sma.50", float("inf")) else "above"
    rsi = v.get("rsi.14")
    # names of RSI ranges (conventional labels of the indicator, not a view on price)
    an.labels["rsi_zone"] = ("oversold zone" if rsi <= 30 else "lower range" if rsi < 45 else "mid range" if rsi <= 55 else "upper range" if rsi < 70
                             else "overbought zone") if rsi is not None else "unknown"
    an.labels["macd_side"] = "positive" if v.get("macd.hist", 0) > 0 else "negative"
    return an
