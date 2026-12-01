"""Designer agent for the CoinMENA demo: HTML templates rendered by a headless browser into a PDF report, a PDF
analysis, a chart image and three 1080x1350 social visuals.

Automatic QC, as in the main designer: the font must load, no element may overflow the page, and each image must
have the exact expected size. A visual that fails QC stops the run instead of reaching the approver.
"""
from __future__ import annotations

import base64
import hashlib
import html
from dataclasses import dataclass
from pathlib import Path

from ...visual.render import FONT_DIR
from . import charts
from .analysis import Analysis, fmt
from .content import Text

SLIDE_W, SLIDE_H = 1080, 1350
TEMPLATE_VERSION = "coinmena-demo@1"


class QCError(Exception):
    pass


@dataclass
class Rendered:
    name: str
    path: Path
    mime: str
    sha256: str
    bytes: int
    width: int = 0
    height: int = 0
    pages: int = 0


def e(s) -> str:
    return html.escape(str(s))


def font_css() -> str:
    out = []
    for weight, name in ((400, "Regular"), (700, "Bold"), (800, "ExtraBold")):
        data = base64.b64encode((FONT_DIR / f"Vazirmatn-{name}.woff2").read_bytes()).decode()
        out.append(f"@font-face{{font-family:Vazirmatn;font-weight:{weight};src:url(data:font/woff2;base64,{data}) format('woff2');}}")
    return "".join(out)


def rich(t: Text) -> str:
    """Escaped text with every data-bound value marked, so a reader (and the approver) can see what came from data."""
    out = e(t.rendered)
    for c in sorted({c.rendered: c for c in t.claims}.values(), key=lambda c: -len(c.rendered)):
        out = out.replace(e(c.rendered), f'<b class="n" title="{e(c.label)} · {e(c.source_id)}">{e(c.rendered)}</b>')
    return out


def P(an: Analysis, pid: str, style: str | None = None) -> str:
    return e(fmt(an.points[pid], style))


# ------------------------------------------------------------------ weekly report (A4, light, print)


def report_html(an: Analysis, T: dict, profile: dict, sources: list, run: dict) -> str:
    """run: {"run_id", "retrieved"} — printed on every page so a reader can tie the report to its run log."""
    c = profile["colors"]
    lc = dict(c, background="#FFFFFF", text="#0E1630", muted="#5D6B8A", line="#E3E8F2", surface="#F4F6FB")
    btc = next(a for a in an.weekly if a.symbol == "BTC")
    eth = next((a for a in an.weekly if a.symbol == "ETH"), None)
    kpis = [("Bitcoin weekly close", P(an, "btc.close"), P(an, "btc.wk"), an.points["btc.wk"].value)]
    if eth:
        kpis.append(("Ethereum weekly close", P(an, "eth.close"), P(an, "eth.wk"), an.points["eth.wk"].value))
    if "mkt.cap" in an.points:
        kpis.append(("Total market cap", P(an, "mkt.cap"), "24h " + P(an, "mkt.cap24"), an.points["mkt.cap24"].value))
        kpis.append(("Bitcoin dominance", P(an, "dom.btc"), "ETH " + P(an, "dom.eth"), 0))
    if "fng.now" in an.points:
        kpis.append(("Fear &amp; Greed", P(an, "fng.now"), e(an.labels["fng_class"]), -1))
    kp = "".join(f'<div class="kpi"><div class="kl">{lab}</div><div class="kv">{v}</div>'
                 f'<div class="kd {"up" if s > 0 else "dn" if s < 0 else ""}">{d}</div></div>' for lab, v, d, s in kpis)
    take = "".join(f"<li>{rich(t)}</li>" for t in T["takeaways"])
    bars = charts.weekly_bars([(a.symbol, a.change_pct) for a in an.weekly], lc, width=520, row=40, font_scale=1.15)
    rows = ""
    for a in an.weekly:
        k = a.symbol.lower()
        mc = P(an, f"{k}.mcap") if f"{k}.mcap" in an.points else "–"
        cls = "up" if a.change_pct >= 0 else "dn"
        rows += (f"<tr><td><b>{e(a.symbol)}</b> <span class='mut'>{e(a.name)}</span></td><td>{P(an, k + '.close')}</td>"
                 f"<td class='{cls}'>{P(an, k + '.wk')}</td><td>{P(an, k + '.low')} – {P(an, k + '.high')}</td>"
                 f"<td>{P(an, k + '.vol')}</td><td>{mc}</td><td>{charts.sparkline(a.closes, lc, width=110, height=28)}</td></tr>")
    side = ""
    if "dom.btc" in an.points:
        parts = [("BTC", an.points["dom.btc"].value, c["accent"]), ("ETH", an.points["dom.eth"].value, "#6C7CF0"),
                 ("Stablecoins", an.points["dom.stables"].value, c["primary"]), ("Other", an.points["dom.other"].value, "#C5CCDB")]
        legend = "".join(f'<div class="lg"><i style="background:{col}"></i>{e(n)} <b>{v:.1f}%</b></div>' for n, v, col in parts)
        side += (f'<div class="card"><h4>Market share (dominance)</h4><div class="row">{charts.donut(parts, lc, size=170, center=P(an, "dom.btc"), sub="BTC")}'
                 f'<div>{legend}</div></div></div>')
    fg_card = ""
    if "fng.now" in an.points:
        fg_card = (f'<div class="card"><h4>Crypto Fear &amp; Greed Index</h4>{charts.gauge(an.points["fng.now"].value, lc, width=190, label=an.labels["fng_class"])}'
                 f'<p class="small">{rich(T["sentiment"]) if "sentiment" in T else ""}</p></div>')
    rel = ""
    if eth and an.eth_bars:
        eb = {b.day: b.close for b in an.eth_bars}
        days = [b.day for b in an.btc_bars if b.day in eb][-90:]
        if len(days) > 20:
            bc = {b.day: b.close for b in an.btc_bars}
            rel = charts.relative({"Bitcoin": [bc[d] for d in days], "Ethereum": [eb[d] for d in days]}, days, lc, width=1000, height=215)
    watch = "".join(f"<li>{rich(t)}</li>" for t in T["watch"])
    def short(u: str) -> str:
        u = u.split("://", 1)[-1]
        return u.split("&interval")[0] if "klines" in u else u.split("?")[0]
    src_rows = "".join(f"<tr><td>{e(s.name)}</td><td>{s.as_of:%Y-%m-%d %H:%M}</td>"
                       f"<td class='mono'><a href=\"{e(s.url)}\">{e(short(s.url))}</a></td>"
                       f"<td class='mono'>{s.sha256[:10]}</td></tr>" for s in sources)
    css = f"""{font_css()}
@page{{size:A4;margin:0}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:Vazirmatn,sans-serif;color:{lc['text']};background:#fff;font-size:10.5pt;line-height:1.55}}
.page{{width:210mm;height:297mm;padding:16mm 15mm 18mm;position:relative;overflow:hidden;page-break-after:always}}
.page:last-child{{page-break-after:auto}}
.top{{display:flex;justify-content:space-between;align-items:flex-end;border-bottom:3px solid {lc['text']};padding-bottom:8px;margin-bottom:14px}}
.brand{{font-weight:800;font-size:15pt;letter-spacing:.3px}} .brand span{{color:{c['primary']}}}
.meta{{text-align:right;font-size:8.5pt;color:{lc['muted']}}}
.kicker{{display:inline-block;background:{c['accent']};color:#111;font-weight:800;font-size:8pt;padding:2px 8px;border-radius:3px;letter-spacing:.6px}}
h1{{font-size:23pt;line-height:1.2;margin:8px 0 6px;font-weight:800}}
.dek{{color:{lc['muted']};font-size:9.5pt;margin-bottom:12px}}
h2{{font-size:13pt;margin:14px 0 6px;font-weight:800;border-left:4px solid {c['primary']};padding-left:8px}}
h4{{font-size:9.5pt;margin-bottom:6px;color:{lc['muted']};text-transform:uppercase;letter-spacing:.6px}}
.kpis{{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin:10px 0 12px}}
.kpi{{background:{lc['surface']};border-radius:8px;padding:9px 10px;border-top:3px solid {c['primary']}}}
.kl{{font-size:7.5pt;color:{lc['muted']};text-transform:uppercase;letter-spacing:.4px}}
.kv{{font-size:14pt;font-weight:800;margin-top:2px}} .kd{{font-size:8.5pt;font-weight:700;color:{lc['muted']}}}
.up{{color:#0E9F5C}} .dn{{color:#D63A4F}}
ul{{padding-left:16px}} li{{margin:4px 0}}
p{{margin:4px 0 8px;text-align:justify}}
.n{{font-weight:800}}
.cols{{display:grid;grid-template-columns:1.35fr 1fr;gap:14px}}
.card{{background:{lc['surface']};border-radius:10px;padding:10px 12px;margin-bottom:10px}}
.row{{display:flex;gap:12px;align-items:center}} .lg{{font-size:9pt;margin:4px 0;display:flex;align-items:center;gap:6px}}
.lg i{{width:10px;height:10px;border-radius:2px;display:inline-block}}
table{{width:100%;border-collapse:collapse;font-size:8.8pt}} th{{text-align:left;color:{lc['muted']};font-weight:700;font-size:7.5pt;text-transform:uppercase;border-bottom:2px solid {lc['text']};padding:5px 4px}}
td{{padding:5px 4px;border-bottom:1px solid {lc['line']};vertical-align:middle}} .mut{{color:{lc['muted']};font-size:8pt}}
.small{{font-size:8.5pt;color:{lc['muted']}}} .mono{{font-family:monospace;font-size:7pt;word-break:break-all}}
.src td{{padding:2px 4px;font-size:7.2pt;white-space:nowrap}} .src td.mono{{word-break:normal}} .src a{{color:{c['primary']};text-decoration:none}}
.aff{{display:inline-block;background:#D63A4F;color:#fff;font-weight:800;font-size:10pt;padding:3px 12px;border-radius:4px;margin-left:8px;letter-spacing:.4px;vertical-align:top}}
.chart svg{{width:100%;height:auto;display:block}}
.foot{{position:absolute;left:15mm;right:15mm;bottom:8mm;display:flex;justify-content:space-between;font-size:7.5pt;color:{lc['muted']};border-top:1px solid {lc['line']};padding-top:4px}}
.disc{{font-size:8pt;color:{lc['muted']};border:1px solid {lc['line']};border-radius:6px;padding:8px 10px;margin-top:10px}}
"""
    period = f"{P(an, 'week.start', 'date_short')} – {P(an, 'week.end')}"
    top = (f'<div class="top"><div class="brand">{e(profile["name"])} <span>Research</span></div>'
           f'<div class="meta">Weekly Market Pulse · {period}<br>Prepared by {e(profile["presenter"])} · {e(profile["affiliation"])}</div></div>')
    foot = lambda n: (f'<div class="foot"><span>{e(profile["disclaimer"]["en"])}</span>'  # noqa: E731
                      f'<span>{e(profile["presenter"])} · Run {e(run["run_id"])} · {n} / 3</span></div>')
    p1 = (f'<div class="page">{top}<span class="kicker">WEEKLY MARKET PULSE</span><span class="aff">{e(profile["affiliation"].upper())}</span><h1>{rich(T["headline"])}</h1>'
          f'<div class="dek">{rich(T["dek"])}</div><div class="kpis">{kp}</div>'
          f'<div class="cols"><div><h2>Key takeaways</h2><ul>{take}</ul><h2>Market overview</h2><p>{rich(T["overview"])}</p></div>'
          f'<div><h2>Weekly performance</h2><div class="card chart">{bars}</div><p class="small">Change from Monday open to Sunday close (UTC), Binance spot USDT pairs.</p></div></div>'
          + (f'<h2>Bitcoin vs Ethereum, 90 days</h2><div class="card chart">{rel}</div><p class="small">Indexed to 100 at the start of the window; daily closes.</p>' if rel else "")
          + f'{foot(1)}</div>')
    p2 = (f'<div class="page">{top}<h2>Large caps this week</h2><table><tr><th>Asset</th><th>Close</th><th>Week</th><th>Weekly range</th>'
          f'<th>Binance volume</th><th>Market cap</th><th>7 days</th></tr>{rows}</table>'
          f'<div class="cols" style="margin-top:12px"><div><h2>Ethereum and altcoins</h2><p>{rich(T["alts"])}</p>{fg_card}</div>'
          f'<div>{side}</div></div>{foot(2)}</div>')
    btc_chart = charts.btc_technical(an.btc_bars, lc, days=120, width=1000, height=370, panels=False,
                                     levels={"Support": an.points["btc.support"].value, "Resistance": an.points["btc.resistance"].value}
                                     if "btc.support" in an.points and "btc.resistance" in an.points else None)
    p3 = (f'<div class="page">{top}<h2>Bitcoin: what to watch</h2><div class="card chart">{btc_chart}</div>'
          f'<div class="cols"><div><ul>{watch}</ul><p class="small">The full technical view is in the separate “Bitcoin Technical Analysis” note.</p></div>'
          f'<div class="card"><h4>How this report was made</h4><p class="small">Data agent → verification agent (freshness, completeness, two-source price check) → analysts → writer → '
          f'editor (every number traced to data) → compliance (no advice, no predictions, disclaimer) → designer QC → human approval bound to the content hash.</p></div></div>'
          f'<h2>Sources and verification</h2><p class="small">Run <b>{e(run["run_id"])}</b> · data retrieved {e(run["retrieved"])} from public endpoints (no keys). '
          f'Closed daily candles do not change, so every Binance figure can be checked against the linked series; CoinGecko and '
          f'alternative.me links show today’s values, and the hash identifies the exact copy used (kept with the run).</p>'
          f'<table class="src"><tr><th>Source</th><th>Data as of (UTC)</th><th>Link</th><th>Data hash</th></tr>{src_rows}</table>'
          f'<div class="disc"><b>Important:</b> {e(profile["disclaimer"]["en"])} Figures are computed in code from the sources above; '
          f'weekly figures use Binance spot prices and may differ from other venues. {e(profile["affiliation"])}: prepared by '
          f'{e(profile["presenter"])} as a proposal; not an official {e(profile["name"])} publication.</div>{foot(3)}</div>')
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><style>{css}</style></head><body>{p1}{p2}{p3}</body></html>'


# ------------------------------------------------------------------ Bitcoin analysis (A4, dark)


def btc_html(an: Analysis, T: dict, profile: dict, run: dict) -> str:
    c = profile["colors"]
    chart = charts.btc_technical(an.btc_bars, c, days=150, width=1000, height=560, panels=True,
                                 levels={"Support": an.points["btc.support"].value, "Resistance": an.points["btc.resistance"].value})
    tiles = [("Close", "btc.ta.close"), ("Trend", None), ("RSI (14)", "btc.rsi"), ("ATR (14)", "btc.atr")]
    tl = ""
    for lab, pid in tiles:
        v = e(an.btc_trend_en) if pid is None else P(an, pid)
        tl += f'<div class="kpi"><div class="kl">{lab}</div><div class="kv">{v}</div></div>'
    lv = [("Resistance (swing high)", "btc.resistance"), ("Upper Bollinger Band", "btc.bb_up"), ("200-day average", "btc.sma200"),
          ("50-day average", "btc.sma50"), ("20-day average", "btc.sma20"), ("Daily pivot", "btc.pivot"),
          ("Support (swing low)", "btc.support"), ("Lower Bollinger Band", "btc.bb_low")]
    lv = sorted([(lab, pid) for lab, pid in lv if pid in an.points], key=lambda x: -an.points[x[1]].value)
    close = an.points["btc.ta.close"].value
    lrows = "".join(f'<tr><td>{e(lab)}</td><td class="r">{P(an, pid)}</td><td class="r {"up" if an.points[pid].value > close else "dn"}">'
                    f'{(an.points[pid].value / close - 1) * 100:+.1f}%</td></tr>' for lab, pid in lv)
    sig = "".join(f'<li class="{b}">{e(t)}</li>' for b, t in an.btc_signals_en) or "<li>No new signal in the last sessions.</li>"
    css = f"""{font_css()}
@page{{size:A4;margin:0}} *{{box-sizing:border-box;margin:0;padding:0}}
body{{font-family:Vazirmatn,sans-serif;background:{c['background']};color:{c['text']};font-size:10.5pt;line-height:1.55}}
.page{{width:210mm;height:297mm;padding:14mm 14mm 16mm;position:relative;overflow:hidden;background:radial-gradient(900px 500px at 100% 0%,{c['surface2']},{c['background']} 70%)}}
.top{{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}}
.brand{{font-weight:800;font-size:14pt}} .brand span{{color:{c['primary']}}} .meta{{font-size:8.5pt;color:{c['muted']};text-align:right}}
.kicker{{display:inline-block;background:{c['accent']};color:#111;font-weight:800;font-size:8pt;padding:2px 8px;border-radius:3px;letter-spacing:.6px}}
h1{{font-size:17pt;line-height:1.2;margin:6px 0 6px}}
h2{{font-size:10.5pt;margin:7px 0 2px;color:{c['primary']}}}
.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:8px 0}}
.kpi{{background:{c['surface']};border:1px solid {c['line']};border-radius:10px;padding:8px 10px}}
.kl{{font-size:7.5pt;color:{c['muted']};text-transform:uppercase;letter-spacing:.4px}} .kv{{font-size:13pt;font-weight:800}}
.chart{{background:{c['surface']};border:1px solid {c['line']};border-radius:12px;padding:10px}} .chart svg{{width:100%;height:auto;display:block}}
.cols{{display:grid;grid-template-columns:1.2fr 1fr;gap:12px}}
p{{margin:1px 0 4px;font-size:9.2pt;line-height:1.45}} .n{{color:{c['accent']};font-weight:800}}
table{{width:100%;border-collapse:collapse;font-size:9pt}} td{{padding:4px 6px;border-bottom:1px solid {c['line']}}} .r{{text-align:right}}
.up{{color:{c['positive']}}} .dn{{color:{c['negative']}}}
ul{{padding-left:16px;font-size:9.4pt}} li.bullish::marker{{color:{c['positive']}}} li.bearish::marker{{color:{c['negative']}}}
.small{{font-size:7.8pt;color:{c['muted']}}}
.aff{{display:inline-block;border:1.5px solid {c['negative']};color:{c['negative']};font-weight:800;font-size:8pt;padding:1px 8px;border-radius:3px;margin-left:6px;letter-spacing:.3px}}
.foot{{position:absolute;left:14mm;right:14mm;bottom:7mm;font-size:7.5pt;color:{c['muted']};border-top:1px solid {c['line']};padding-top:4px}}
"""
    body = (f'<div class="page"><div class="top"><div class="brand">{e(profile["name"])} <span>Research</span></div>'
            f'<div class="meta">Bitcoin Technical Analysis · close of {P(an, "btc.ta.asof")}<br>Prepared by {e(profile["presenter"])} · Run {e(run["run_id"])}</div></div>'
            f'<span class="kicker">EXCLUSIVE · BTC/USDT DAILY</span><span class="aff">{e(profile["affiliation"].upper())}</span><h1>{rich(T["headline"])}</h1><div class="kpis">{tl}</div>'
            f'<div class="chart">{chart}</div>'
            f'<div class="cols"><div><h2>Where price stands</h2><p>{rich(T["summary"])}</p><h2>Momentum</h2><p>{rich(T["momentum"])}</p>'
            f'<h2>Volatility</h2><p>{rich(T["volatility"])}</p><h2>Levels</h2><p>{rich(T["levels"])}</p></div>'
            f'<div><h2>Reference levels</h2><table>{lrows}</table><h2>Signals</h2><ul>{sig}</ul>'
            f'<h2>Method</h2><p class="small">{rich(T["method"])}</p></div></div>'
            f'<div class="foot">{e(profile["disclaimer"]["en"])} {e(profile["affiliation"])}: prepared by {e(profile["presenter"])}; not an official {e(profile["name"])} publication. Data: Binance BTC/USDT, retrieved {e(run["retrieved"])}.</div></div>')
    return f'<!doctype html><html lang="en"><head><meta charset="utf-8"><style>{css}</style></head><body>{body}</body></html>'


# ------------------------------------------------------------------ social visuals (1080 x 1350)


def _slide_css(c: dict) -> str:
    return f"""{font_css()}
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{width:{SLIDE_W}px;height:{SLIDE_H}px;overflow:hidden;background:{c['background']}}}
body{{font-family:Vazirmatn,sans-serif;color:{c['text']}}}
.s{{position:relative;width:{SLIDE_W}px;height:{SLIDE_H}px;padding:76px 72px 156px;display:flex;flex-direction:column;gap:30px;
  background:radial-gradient(1100px 700px at 110% -10%,{c['surface2']} 0%,{c['background']} 62%)}}
.grid{{position:absolute;inset:0;background-image:linear-gradient({c['line']}55 1px,transparent 1px),linear-gradient(90deg,{c['line']}55 1px,transparent 1px);background-size:60px 60px;opacity:.35;pointer-events:none}}
.head{{display:flex;justify-content:space-between;align-items:center;position:relative}}
.brand{{font-weight:800;font-size:34px;letter-spacing:.5px}} .brand span{{color:{c['primary']}}}
.tag{{background:{c['accent']};color:#111;font-weight:800;font-size:24px;padding:8px 18px;border-radius:8px;letter-spacing:1px}}
h1{{font-size:96px;line-height:1.02;font-weight:800;position:relative}} h1 em{{font-style:normal;color:{c['primary']}}}
.sub{{font-size:32px;color:{c['muted']};position:relative}}
.kpis{{display:grid;grid-template-columns:1fr 1fr;gap:22px;position:relative}}
.k{{background:{c['surface']}ee;border:1px solid {c['line']};border-radius:24px;padding:26px 30px}}
.k .l{{font-size:24px;color:{c['muted']};text-transform:uppercase;letter-spacing:1px}} .k .v{{font-size:58px;font-weight:800;line-height:1.15}}
.k .d{{font-size:28px;font-weight:700}} .up{{color:{c['positive']}}} .dn{{color:{c['negative']}}}
.card{{background:{c['surface']}ee;border:1px solid {c['line']};border-radius:28px;padding:30px;position:relative}} .card svg{{width:100%;height:auto;display:block}}
.note{{font-size:26px;color:{c['muted']};position:relative}}
.foot{{position:absolute;left:72px;right:72px;bottom:48px;display:flex;justify-content:space-between;align-items:flex-end;gap:30px;font-size:20px;color:{c['muted']}}}
.foot .disc{{max-width:560px;line-height:1.35}} .foot .right{{white-space:nowrap;text-align:right;line-height:1.4}} .foot .right b{{color:{c['accent']}}}
.body{{flex:1;display:flex;flex-direction:column;justify-content:center;gap:28px;min-height:0}}
"""


def _slide(c: dict, profile: dict, tag: str, inner: str, period: str) -> str:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><style>{_slide_css(c)}</style></head><body>'
            f'<div class="s"><div class="grid"></div><div class="head"><div class="brand">{e(profile["name"])}<span> Research</span></div>'
            f'<div class="tag">{e(tag)}</div></div>{inner}'
            f'<div class="foot"><div class="disc">{e(profile["disclaimer"]["en"])}</div><div class="right"><b>{e(profile["affiliation"])}</b><br>'
            f'{e(profile["presenter"])} · {period}</div></div></div></body></html>')


def slides_html(an: Analysis, profile: dict) -> dict[str, str]:
    c = profile["colors"]
    period = f"{P(an, 'week.start', 'date_short')} – {P(an, 'week.end')}"
    wk = an.points["btc.wk"].value

    def k(label, pid, dpid=None, dtxt=None):
        d = ""
        if dpid:
            v = an.points[dpid].value
            d = f'<div class="d {"up" if v >= 0 else "dn"}">{P(an, dpid)}</div>'
        elif dtxt:
            d = f'<div class="d">{e(dtxt)}</div>'
        return f'<div class="k"><div class="l">{e(label)}</div><div class="v">{P(an, pid)}</div>{d}</div>'

    pulse_k = k("Bitcoin", "btc.close", "btc.wk") + k("Ethereum", "eth.close", "eth.wk")
    if "mkt.cap" in an.points:
        pulse_k += k("Total market cap", "mkt.cap", dtxt="BTC dominance " + fmt(an.points["dom.btc"]))
    if "fng.now" in an.points:
        pulse_k += k("Fear & Greed", "fng.now", dtxt=an.labels["fng_class"])
    pulse = _slide(c, profile, "WEEKLY", f'<div class="body"><div class="sub">{period}</div><h1>Weekly<br><em>Market Pulse</em></h1>'
                   f'<div class="sub">Bitcoin {"rose" if wk >= 0 else "fell"} {P(an, "btc.wk", "abs")} on the week. {P(an, "breadth.up")} of {P(an, "breadth.total")} large caps closed higher.</div>'
                   f'<div class="kpis">{pulse_k}</div></div>', period)
    rows = [(a.symbol, a.change_pct) for a in an.weekly]
    movers = _slide(c, profile, "TOP MOVERS", f'<div class="body"><h1 style="font-size:84px">Winners &amp;<br><em>laggards</em></h1>'
                    f'<div class="sub">Weekly change, Monday open to Sunday close (UTC)</div>'
                    f'<div class="card">{charts.weekly_bars(rows, c, width=880, row=66, font_scale=1.55)}</div>'
                    f'<div class="note">Binance spot USDT pairs · {e(an.labels["leader_name"])} led, {e(an.labels["laggard_name"])} lagged</div></div>', period)
    chart = charts.btc_technical(an.btc_bars, c, days=90, width=940, height=470, panels=False, font_scale=1.5,
                                 levels={"Support": an.points["btc.support"].value, "Resistance": an.points["btc.resistance"].value})
    lv_k = k("Close", "btc.ta.close", "btc.ta.d1") + k("RSI (14)", "btc.rsi", dtxt=an.labels["rsi_zone"].capitalize() + " (indicator label)")
    levels = _slide(c, profile, "BTC LEVELS", f'<div class="body"><h1 style="font-size:84px">Bitcoin:<br><em>the levels</em></h1>'
                    f'<div class="card" style="padding:22px">{chart}</div><div class="kpis">{lv_k}</div>'
                    f'<div class="note">Daily candles to {P(an, "btc.ta.asof")} · SMA 20/50/200 · reference levels, not forecasts or signals</div></div>', period)
    return {"pulse": pulse, "movers": movers, "levels": levels}


# ------------------------------------------------------------------ browser


_QC = """async (sel) => {
  await document.fonts.ready;
  const fontOk = document.fonts.check('700 40px Vazirmatn');
  const over = [];
  for (const root of document.querySelectorAll(sel)) {
    const R = root.getBoundingClientRect();
    const body = root.querySelector('.body'), foot = root.querySelector(':scope > .foot');
    if (body && body.scrollHeight > body.clientHeight + 1) over.push('body:too-tall');
    if (foot) {
      const ft = foot.getBoundingClientRect().top;
      for (const el of root.children) {
        if (el === foot || el.classList.contains('grid')) continue;
        if (el.getBoundingClientRect().bottom > ft - 8) over.push('into-footer:' + el.className);
      }
    }
    for (const el of root.querySelectorAll('*')) {
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if (r.right > R.right + 1 || r.bottom > R.bottom + 1 || r.left < R.left - 1) over.push((el.className || el.tagName) + '');
    }
  }
  return {fontOk, over: over.slice(0, 5)};
}"""


class Browser:
    def __enter__(self):
        import os

        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        attempts = ([{"executable_path": os.environ["ORCHESTRA_BROWSER_PATH"]}] if os.environ.get("ORCHESTRA_BROWSER_PATH") else []) \
            + [{}, {"channel": "msedge"}, {"channel": "chrome"}]
        last = None
        for kw in attempts:
            try:
                self.b = self._pw.chromium.launch(**kw)
                return self
            except Exception as ex:  # not installed here; try the next
                last = ex
        self._pw.stop()
        raise QCError(f"no browser found ({last})")

    def __exit__(self, *a):
        self.b.close()
        self._pw.stop()

    def _qc(self, page, sel: str, name: str) -> None:
        qc = page.evaluate(_QC, sel)
        if not qc["fontOk"]:
            raise QCError(f"{name}: font did not load")
        if qc["over"]:
            raise QCError(f"{name}: content overflows its page ({', '.join(qc['over'])})")

    def pdf(self, doc: str, path: Path, name: str) -> Rendered:
        page = self.b.new_page()
        page.set_content(doc, wait_until="load")
        self._qc(page, ".page", name)
        pages = page.evaluate("document.querySelectorAll('.page').length")
        data = page.pdf(format="A4", print_background=True, prefer_css_page_size=True)
        page.close()
        path.write_bytes(data)
        return Rendered(name, path, "application/pdf", hashlib.sha256(data).hexdigest(), len(data), pages=pages)

    def png(self, doc: str, path: Path, name: str, width: int, height: int, *, selector: str = "body", scale: int = 1) -> Rendered:
        page = self.b.new_page(viewport={"width": width, "height": height}, device_scale_factor=scale)
        page.set_content(doc, wait_until="load")
        if selector != "body":
            self._qc(page, selector, name)
        data = page.screenshot(type="png", full_page=False)
        page.close()
        from ...visual.render import png_size
        w, h = png_size(data)
        if (w, h) != (width * scale, height * scale):
            raise QCError(f"{name}: image is {w}x{h}, expected {width * scale}x{height * scale}")
        path.write_bytes(data)
        return Rendered(name, path, "image/png", hashlib.sha256(data).hexdigest(), len(data), w, h)
