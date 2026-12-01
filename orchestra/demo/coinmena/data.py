"""Data agent and verification agent for the CoinMENA demo.

The data agent reads a market snapshot: either a saved capture (`orgs/coinmena/snapshots/*.json`, real public data)
or a live fetch from the same public endpoints. Both give the same shape, so the rest of the pipeline cannot tell
them apart. Every number later shown to a reader is a `Point` that names its source, its time and the hash of the
raw data it came from.

The verification agent decides what may be used:
- freshness: a feed whose own timestamp is older than `max_data_age_hours` is rejected;
- completeness: an asset without the candles a weekly figure needs is left out (and reported);
- cross-source: the same price from two independent sources must agree within `cross_source_tolerance_pct`;
- the reporting week is the last complete Monday-to-Sunday week (today's partial candle is never used).
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml

from ...analysis.technical import Bar

ROOT = Path(__file__).resolve().parents[3]
ORG_DIR = ROOT / "orgs" / "coinmena"

BINANCE = "https://data-api.binance.vision/api/v3/klines?symbol={pair}&interval=1d&limit={limit}"
CG_GLOBAL = "https://api.coingecko.com/api/v3/global"
CG_MARKETS = ("https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=15&page=1"
              "&price_change_percentage=24h,7d,30d&precision=4")
FNG = "https://api.alternative.me/fng/?limit=8"
MARKET_KEYS = ("id", "symbol", "name", "current_price", "market_cap", "market_cap_rank", "total_volume",
               "price_change_percentage_24h_in_currency", "price_change_percentage_7d_in_currency",
               "price_change_percentage_30d_in_currency", "last_updated")


def load_profile(path: Path | None = None) -> dict:
    return yaml.safe_load((path or ORG_DIR / "demo.yaml").read_text(encoding="utf-8"))


# ------------------------------------------------------------------ acquisition


def load_snapshot(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def latest_snapshot() -> Path:
    files = sorted((ORG_DIR / "snapshots").glob("*.json"))
    if not files:
        raise FileNotFoundError("no snapshot in orgs/coinmena/snapshots; run with --live")
    return files[-1]


def fetch_live(profile: dict, client=None) -> dict:
    """Fetch the same data the saved snapshot holds. Needs internet access to Binance's public data mirror,
    CoinGecko and alternative.me (no keys)."""
    import httpx

    own = client is None
    client = client or httpx.Client(timeout=20, headers={"User-Agent": "orchestra-demo"})
    try:
        out: dict = {"captured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "sources": {}, "klines": {}}
        for a in profile["assets"]:
            limit = 260 if a["symbol"] == "BTC" else (120 if a["symbol"] == "ETH" else 9)
            url = BINANCE.format(pair=a["pair"], limit=limit)
            rows = client.get(url).raise_for_status().json()
            out["klines"][a["pair"]] = [[k[0], k[1], k[2], k[3], k[4], k[5], k[7]] for k in rows]
            out["sources"][f"klines:{a['pair']}"] = url
        g = client.get(CG_GLOBAL).raise_for_status().json()["data"]
        out["global"] = {
            "total_market_cap_usd": g["total_market_cap"]["usd"], "total_volume_usd": g["total_volume"]["usd"],
            "market_cap_percentage": dict(g["market_cap_percentage"]),
            "market_cap_change_percentage_24h_usd": g["market_cap_change_percentage_24h_usd"],
            "updated_at": g["updated_at"], "active_cryptocurrencies": g["active_cryptocurrencies"],
        }
        out["sources"]["global"] = CG_GLOBAL
        out["markets"] = [{k: m.get(k) for k in MARKET_KEYS} for m in client.get(CG_MARKETS).raise_for_status().json()]
        out["sources"]["markets"] = CG_MARKETS
        fng = client.get(FNG).raise_for_status().json()["data"]
        out["fear_greed"] = [{"value": int(x["value"]), "classification": x["value_classification"],
                              "timestamp": int(x["timestamp"])} for x in fng]
        out["sources"]["fear_greed"] = FNG
        return out
    finally:
        if own:
            client.close()


# ------------------------------------------------------------------ points and sources


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    url: str
    as_of: datetime
    sha256: str  # of the raw section of the snapshot this source supplied


@dataclass(frozen=True)
class Point:
    id: str
    label: str
    value: float
    unit: str  # usd | pct | ratio | index | count
    source_id: str
    as_of: datetime


@dataclass
class Check:
    agent: str
    name: str
    status: str  # pass | warn | fail
    detail: str


@dataclass
class Dataset:
    run_at: datetime
    week_start: date
    week_end: date
    sources: dict[str, Source] = field(default_factory=dict)
    bars: dict[str, list[Bar]] = field(default_factory=dict)  # symbol -> complete daily bars
    quote_volume: dict[str, dict[date, float]] = field(default_factory=dict)
    markets: dict[str, dict] = field(default_factory=dict)  # symbol -> CoinGecko row (fresh only)
    global_: dict | None = None
    fear_greed: list[dict] = field(default_factory=list)
    checks: list[Check] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    raw_sha256: str = ""


def usd(x: float) -> str:
    """A price as shown everywhere in the demo: cents above one dollar, four decimals below."""
    return f"${x:,.2f}" if abs(x) >= 1 else f"${x:,.4f}"


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _ts(ms: int) -> datetime:
    return datetime.fromtimestamp(ms / 1000, timezone.utc)


def _iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def verify(snapshot: dict, profile: dict, *, now: datetime | None = None) -> Dataset:
    """Turn a raw snapshot into a verified dataset, recording every check."""
    run_at = now or _iso(snapshot["captured_at"])
    max_age = timedelta(hours=float(profile.get("max_data_age_hours", 6)))
    tol = float(profile.get("cross_source_tolerance_pct", 1.0))
    today = run_at.date()
    # the last complete Monday-to-Sunday week before today
    week_end = today - timedelta(days=(today.weekday() + 1))  # previous Sunday (today is excluded even if Sunday)
    week_start = week_end - timedelta(days=6)
    ds = Dataset(run_at=run_at, week_start=week_start, week_end=week_end, raw_sha256=_sha(snapshot))
    add = ds.checks.append

    # candles
    for a in profile["assets"]:
        sym, pair = a["symbol"], a["pair"]
        rows = snapshot.get("klines", {}).get(pair)
        if not rows:
            ds.excluded.append(sym)
            add(Check("verification", f"{sym} candles", "fail", "no candles in the snapshot; asset left out"))
            continue
        complete = [r for r in rows if _ts(r[0]).date() < today]  # today's candle is still open
        bars, qv = [], {}
        try:
            for r in complete:
                d = _ts(r[0]).date()
                bars.append(Bar(d, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])))
                qv[d] = float(r[6])
        except ValueError as e:
            ds.excluded.append(sym)
            add(Check("verification", f"{sym} candles", "fail", f"inconsistent candle ({e}); asset left out"))
            continue
        days = {b.day for b in bars}
        need = {week_start + timedelta(days=i) for i in range(7)}  # the week opens at Monday's open
        if not need <= days:
            ds.excluded.append(sym)
            add(Check("verification", f"{sym} candles", "fail", "the reporting week is incomplete; asset left out"))
            continue
        src_id = f"binance:{pair}"
        ds.sources[src_id] = Source(src_id, f"Binance {pair} daily candles", snapshot["sources"].get(f"klines:{pair}", ""),
                                    datetime.combine(bars[-1].day, datetime.min.time(), timezone.utc) + timedelta(days=1),
                                    _sha(rows))
        ds.bars[sym], ds.quote_volume[sym] = bars, qv
        dropped = len(rows) - len(complete)
        add(Check("verification", f"{sym} candles", "pass",
                  f"{len(bars)} complete daily candles to {bars[-1].day.isoformat()}"
                  + (f"; {dropped} open candle(s) of today not used" if dropped else "")))

    # CoinGecko global (market cap, dominance)
    g = snapshot.get("global")
    if g:
        as_of = datetime.fromtimestamp(g["updated_at"], timezone.utc)
        if run_at - as_of > max_age:
            add(Check("verification", "Global market data freshness", "fail", f"updated {as_of:%Y-%m-%d %H:%M} UTC; too old, not used"))
        else:
            ds.global_ = g
            ds.sources["coingecko:global"] = Source("coingecko:global", "CoinGecko global market data",
                                                    snapshot["sources"].get("global", CG_GLOBAL), as_of, _sha(g))
            add(Check("verification", "Global market data freshness", "pass", f"updated {as_of:%Y-%m-%d %H:%M} UTC"))

    # CoinGecko per-coin markets; a cached copy may be stale
    for key in ("markets_stale_cache", "markets"):
        rows = snapshot.get(key)
        if not rows:
            continue
        newest = max(_iso(r["last_updated"]) for r in rows if r.get("last_updated"))
        label = "Coin market data" + (" (first, cached response)" if key == "markets_stale_cache" else "")
        if run_at - newest > max_age:
            add(Check("verification", f"{label} freshness", "fail",
                      f"newest entry {newest:%Y-%m-%d %H:%M} UTC is older than {profile.get('max_data_age_hours', 6)} h; rejected"))
            continue
        ds.markets = {r["symbol"].upper(): r for r in rows}
        ds.sources["coingecko:markets"] = Source("coingecko:markets", "CoinGecko coin markets",
                                                 snapshot["sources"].get("markets", CG_MARKETS), newest, _sha(rows))
        add(Check("verification", f"{label} freshness", "pass", f"updated {newest:%Y-%m-%d %H:%M} UTC"))

    # cross-source: the live Binance price (today's open candle) against CoinGecko's current price
    for a in profile["assets"]:
        sym = a["symbol"]
        m = ds.markets.get(sym)
        rows = snapshot.get("klines", {}).get(a["pair"]) or []
        if not m or not rows or sym in ds.excluded or _ts(rows[-1][0]).date() != today:
            continue
        b_price, c_price = float(rows[-1][4]), float(m["current_price"])
        diff = abs(b_price / c_price - 1) * 100
        status = "pass" if diff <= tol else "fail"
        add(Check("verification", f"{sym} price, two sources", status,
                  f"Binance {usd(b_price)} vs CoinGecko {usd(c_price)}: {diff:.2f}% apart (limit {tol:g}%)"))
        if status == "fail":
            ds.markets.pop(sym, None)

    fg = snapshot.get("fear_greed") or []
    if fg:
        as_of = datetime.fromtimestamp(fg[0]["timestamp"], timezone.utc)
        if run_at - as_of <= timedelta(hours=36):  # a daily index
            ds.fear_greed = fg
            ds.sources["alternative:fng"] = Source("alternative:fng", "Crypto Fear & Greed Index (alternative.me)",
                                                   snapshot["sources"].get("fear_greed", FNG), as_of, _sha(fg))
            add(Check("verification", "Fear & Greed freshness", "pass", f"value for {as_of:%Y-%m-%d}"))
        else:
            add(Check("verification", "Fear & Greed freshness", "fail", f"value for {as_of:%Y-%m-%d}; too old, not used"))

    if "BTC" not in ds.bars:
        raise ValueError("Bitcoin candles are missing or incomplete; the weekly report cannot be built")
    return ds
