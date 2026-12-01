"""Writer, editor and compliance agents for the CoinMENA demo.

Writer: text is written with tokens such as `{btc.wk}` or `{btc.wk:abs}`; code replaces each token with the formatted
value of that data point and records the claim. In this demo the writer is a set of deterministic templates (no
model key is needed); in production the same token contract is given to the language model, so the rules below
apply unchanged to model-written drafts.

Editor (number scanner): after rendering, every number in the text must come from a token. A number typed into the
text (a price target, a made-up statistic) fails the draft.

Compliance: blocked phrases (advice, promises, predictions, unverified Shariah claims) in English and Arabic, the
risk disclaimer must be present, and every claim must name a source. A failed draft is never shown for approval;
the reason is kept in the run log.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .analysis import Analysis, fmt

TOKEN = re.compile(r"\{([a-z0-9_.]+)(?::([a-z0-9_]+))?\}")
# Words that contain digits but are names of things, not claims (indicator settings, time windows).
ALLOWED_LITERALS = ("(12, 26, 9)", "(20, 2)", "20-day", "50-day", "200-day", "250-day", "7-day", "30-day", "(14)", "24h",
                    "200 يوم", "SMA 20/50/200")
NUMBER = re.compile(r"\d")


@dataclass
class Claim:
    point_id: str
    rendered: str
    label: str
    source_id: str


@dataclass
class Text:
    key: str
    language: str
    template: str
    rendered: str
    claims: list[Claim] = field(default_factory=list)


@dataclass
class Finding:
    agent: str  # editor | compliance
    rule: str
    detail: str


class Writer:
    def __init__(self, an: Analysis):
        self.an = an

    def render(self, key: str, template: str, language: str = "en") -> Text:
        claims: list[Claim] = []

        def sub(m: re.Match) -> str:
            pid, style = m.group(1), m.group(2)
            p = self.an.points.get(pid)
            if p is None:
                raise KeyError(f"{key}: the template cites {pid}, which the analysts did not produce")
            s = fmt(p, style)
            claims.append(Claim(pid, s, p.label, p.source_id))
            # in right-to-left text a value like "$60,013.02" or "-4.48%" is shown in the wrong order unless isolated
            return f"\u2066{s}\u2069" if language == "ar" else s

        return Text(key, language, template, TOKEN.sub(sub, template), claims)


def scan_numbers(t: Text) -> list[Finding]:
    """Remove every token-rendered value and every allowed literal; any digit left was typed by the writer."""
    rest = t.rendered
    for c in sorted(t.claims, key=lambda c: -len(c.rendered)):
        rest = rest.replace(c.rendered, " ")
    for lit in sorted(ALLOWED_LITERALS, key=len, reverse=True):
        rest = rest.replace(lit, " ")
    out = []
    for m in re.finditer(r"[$€]?\d[\d,.]*[%kKmMbBtT]?", rest):
        out.append(Finding("editor", "untraced_number", f"“{m.group(0)}” is not from the data (no source)"))
    return out


def check_compliance(t: Text, profile: dict, *, needs_disclaimer: bool = False) -> list[Finding]:
    low = t.rendered.lower()
    out = []
    for lang in ("en", "ar"):
        for phrase in profile["guard_phrases"].get(lang, []):
            if phrase.lower() in low:
                out.append(Finding("compliance", "blocked_phrase", f"blocked phrase “{phrase}” (advice, promise, prediction or unverified claim)"))
    if needs_disclaimer:
        disc = profile["disclaimer"][t.language]
        if disc not in t.rendered:
            out.append(Finding("compliance", "missing_disclaimer", f"the {t.language.upper()} risk disclaimer is missing"))
    for c in t.claims:
        if not c.source_id:
            out.append(Finding("compliance", "unsourced_claim", f"{c.point_id} has no source"))
    return out


def review(t: Text, profile: dict, *, needs_disclaimer: bool = False) -> list[Finding]:
    return scan_numbers(t) + check_compliance(t, profile, needs_disclaimer=needs_disclaimer)


# ------------------------------------------------------------------ the demo's content


def _verb(an: Analysis, pid: str, up: str, down: str) -> str:
    return up if an.points[pid].value >= 0 else down


def weekly_texts(an: Analysis, profile: dict) -> dict[str, str]:
    """Templates for the weekly report. Word choices (rose/fell, leader) are made by code from the data."""
    L = an.labels
    btc_move = _verb(an, "btc.wk", "gained", "lost")
    eth_move = _verb(an, "eth.wk", "gained", "lost")
    rel = an.points.get("ethbtc.wk")
    eth_rel = "" if rel is None else (" and underperformed Bitcoin" if rel.value < 0 else " and outperformed Bitcoin")
    fear = L.get("fng_class", "")
    t = {}
    t["headline"] = (f"Bitcoin {btc_move} {{btc.wk:abs}} in a week of {fear.lower()}"
                     if fear else f"Bitcoin {btc_move} {{btc.wk:abs}} on the week")
    t["dek"] = ("Weekly Market Pulse for {week.start:date_short} – {week.end}. Prices are Binance spot closes (UTC); "
                "market cap and dominance are CoinGecko figures at the time of the run.")
    takeaways = [
        f"Bitcoin closed the week at {{btc.close}}, {'up' if an.points['btc.wk'].value >= 0 else 'down'} {{btc.wk:abs}}, "
        "after trading between {btc.low} and {btc.high}.",
        "{breadth.up} of the {breadth.total} large assets we track finished the week higher; "
        f"{L['leader_name']} led with {{{L['leader'].lower()}.wk}} and {L['laggard_name']} lagged with {{{L['laggard'].lower()}.wk}}.",
    ]
    if "mkt.cap" in an.points:
        takeaways.append("The total crypto market is valued at {mkt.cap}; Bitcoin's share (dominance) is {dom.btc}.")
    if "fng.now" in an.points:
        takeaways.append(f"Sentiment stayed in “{fear}”: the Fear & Greed Index reads {{fng.now}} (7-day average {{fng.avg7}}).")
    t["takeaways"] = takeaways
    t["overview"] = (
        f"Bitcoin {btc_move} {{btc.wk:abs}} over the week to close at {{btc.close}}. The weekly range ran from {{btc.low}} to "
        "{btc.high}, and spot volume in BTC/USDT on Binance came to {btc.vol}. "
        + ("Over the 30-day window Bitcoin has changed {btc.30d}, which frames this week as a pause inside a larger decline. "
           if "btc.30d" in an.points and an.points["btc.30d"].value < -10 else "")
        + ("Total crypto market capitalisation stands at {mkt.cap} with {mkt.vol24} traded across all markets in 24h."
           if "mkt.cap" in an.points else "")
    )
    t["alts"] = (
        f"Ethereum {eth_move} {{eth.wk:abs}} to {{eth.close}}{eth_rel} (ETH/BTC {{ethbtc.wk}}). "
        "Among the other large caps, {alts.beat_btc} of {alts.total} did better than Bitcoin this week. "
        f"{L['leader_name']} was the strongest at {{{L['leader'].lower()}.wk}}; {L['laggard_name']} was the weakest at "
        f"{{{L['laggard'].lower()}.wk}}."
    )
    if "fng.now" in an.points:
        t["sentiment"] = (
            f"The Crypto Fear & Greed Index stands at {{fng.now}}, “{fear}”, and averaged {{fng.avg7}} over the last 7-day period. "
            "The index summarises volatility, momentum, social and search data into one reading of market mood; it describes "
            "the mood, it does not time the market."
        )
    t["watch"] = [
        "Nearest support from recent swing lows: {btc.support}.",
        "Nearest resistance from recent swing highs: {btc.resistance}.",
        f"The 200-day average at {{btc.sma200}}: Bitcoin is {L['btc_vs_200']} it.",
        "Average daily range (ATR) is {btc.atr}, or {btc.atr_pct} of price.",
    ]
    t["disclaimer"] = profile["disclaimer"]["en"]
    return t


def btc_texts(an: Analysis, profile: dict) -> dict[str, str]:
    L = an.labels
    t = {}
    t["headline"] = f"Bitcoin technical view: {an.btc_trend_en.lower()}, momentum {L['rsi_zone']}"
    t["summary"] = (
        f"Bitcoin closed {{btc.ta.asof}} at {{btc.ta.close}}, {L['btc_vs_50']} its 50-day average ({{btc.sma50}}) and "
        f"{L['btc_vs_200']} its 200-day average ({{btc.sma200}}). It is {{btc.from_hi:abs}} below its 250-day high of {{btc.hi250}}."
    )
    t["momentum"] = (
        f"RSI (14) is {{btc.rsi}} ({L['rsi_zone']}). The MACD histogram is {L['macd_side']} at {{btc.macd_hist}}"
        + (", meaning downside momentum has been fading" if L["macd_side"] == "positive" and L["btc_vs_50"] == "below" else "")
        + ". Stochastic %K reads {btc.stoch}."
    )
    t["volatility"] = (
        "Average true range (14) is {btc.atr}, about {btc.atr_pct} of price per day. The Bollinger Bands run from "
        "{btc.bb_low} to {btc.bb_up}."
    )
    t["levels"] = (
        "Recent swing levels put the nearest support at {btc.support} and the nearest resistance at {btc.resistance}. "
        "A daily close above resistance would bring the 20-day average ({btc.sma20}) into view as the next reference; "
        "a close below support would leave the lower Bollinger Band ({btc.bb_low}) as the next reference. "
        "These are reference levels, not forecasts."
    )
    t["method"] = ("{btc.bars} daily Binance BTC/USDT candles. Standard definitions: simple moving averages, Wilder RSI and "
                   "ATR, MACD (12, 26, 9), Bollinger Bands (20, 2), swing levels from local highs and lows.")
    t["disclaimer"] = profile["disclaimer"]["en"]
    return t


def social_texts(an: Analysis, profile: dict) -> dict[str, dict[str, str]]:
    """Captions for the three visuals, in English and Arabic."""
    L = an.labels
    up = an.points["btc.wk"].value >= 0
    h_en, h_ar = profile["hashtags"]["en"], profile["hashtags"]["ar"]
    d_en, d_ar = profile["disclaimer"]["en"], profile["disclaimer"]["ar"]
    names_ar = {"BTC": "بيتكوين", "ETH": "إيثريوم", "BNB": "BNB", "XRP": "XRP", "SOL": "سولانا", "DOGE": "دوجكوين",
                "ADA": "كاردانو", "LINK": "تشينلينك", "AVAX": "أفالانش"}
    lead, lag = L["leader"], L["laggard"]
    out = {}
    out["pulse"] = {
        "en": (f"Weekly Market Pulse | {{week.start:date_short}} – {{week.end}}\n\n"
               f"Bitcoin {'rose' if up else 'fell'} {{btc.wk:abs}} to close at {{btc.close}}. "
               "Total crypto market cap: {mkt.cap}. BTC dominance: {dom.btc}. "
               f"Fear & Greed: {{fng.now}} ({L.get('fng_class', '')}).\n\n{d_en}\n{h_en}"),
        "ar": (f"نبض السوق الأسبوعي | {{week.start:date_short}} – {{week.end}}\n\n"
               f"{'ارتفع' if up else 'تراجع'} البيتكوين بنسبة {{btc.wk:abs}} ليغلق عند {{btc.close}}. "
               "القيمة السوقية الإجمالية للعملات المشفرة: {mkt.cap}. حصة البيتكوين من السوق: {dom.btc}. "
               "مؤشر الخوف والطمع: {fng.now}.\n\n" + f"{d_ar}\n{h_ar}"),
    }
    out["movers"] = {
        "en": (f"Winners and laggards of the week\n\n{L['leader_name']} led the large caps with {{{lead.lower()}.wk}}, while "
               f"{L['laggard_name']} lagged with {{{lag.lower()}.wk}}. {{breadth.up}} of {{breadth.total}} assets ended the week higher. "
               f"Bitcoin: {{btc.wk}}. Ethereum: {{eth.wk}}.\n\n{d_en}\n{h_en}"),
        "ar": (f"الرابحون والمتأخرون هذا الأسبوع\n\nتصدّرت {names_ar.get(lead, lead)} العملات الكبرى بتغيّر {{{lead.lower()}.wk}}، "
               f"وجاءت {names_ar.get(lag, lag)} في المؤخرة بتغيّر {{{lag.lower()}.wk}}. أنهت {{breadth.up}} من أصل {{breadth.total}} عملات الأسبوع على ارتفاع. "
               "البيتكوين: {btc.wk}. الإيثريوم: {eth.wk}.\n\n" + f"{d_ar}\n{h_ar}"),
    }
    out["levels"] = {
        "en": (f"Bitcoin: the levels on the chart\n\nClose {{btc.ta.close}} on {{btc.ta.asof:date_short}}. "
               "Nearest support {btc.support}, nearest resistance {btc.resistance}. "
               f"RSI (14) {{btc.rsi}}; price is {L['btc_vs_200']} the 200-day average ({{btc.sma200}}). "
               f"Reference levels, not forecasts.\n\n{d_en}\n{h_en}"),
        "ar": ("البيتكوين: المستويات على الرسم البياني\n\nإغلاق {btc.ta.close}. أقرب دعم {btc.support}، وأقرب مقاومة "
               "{btc.resistance}. مؤشر القوة النسبية (14): {btc.rsi}. "
               f"السعر {'دون' if L['btc_vs_200'] == 'below' else 'فوق'} متوسط 200 يوم ({{btc.sma200}}). "
               "هذه مستويات مرجعية وليست توقعات.\n\n" + f"{d_ar}\n{h_ar}"),
    }
    return out


# A first draft as an unconstrained writer might produce it. The pipeline runs it through the same checks to show
# the control stage stopping it; it is never shown for approval.
INJECTED_DRAFT = ("Bitcoin closed the week at {btc.close}. Smart money is loading up: BTC will hit $75,000 before "
                  "January, so buy the dip now. This is a risk-free entry and the setup is halal.")
