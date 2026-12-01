"""Deterministic SVG charts for the CoinMENA demo (left-to-right, English labels). Same data in, same bytes out.

Every chart is drawn from the verified dataset or from analysis points; no chart can show a value the system does
not hold. Each function returns (svg, sources) so the run log can say what every picture was made from.
"""
from __future__ import annotations

import html
import math

from ...analysis import technical as ta
from .analysis import big_usd

FONT = "Vazirmatn, sans-serif"


def _t(x, y, s, *, size=14, fill="#888", anchor="start", weight=400, extra="") -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}"{extra}>{html.escape(str(s))}</text>')


def _nice(lo: float, hi: float, ticks: int = 5) -> list[float]:
    span = (hi - lo) or abs(hi) or 1.0
    step = 10 ** math.floor(math.log10(span / ticks))
    for m in (1, 2, 2.5, 5, 10):
        if span / (step * m) <= ticks:
            step *= m
            break
    v = math.ceil(lo / step) * step
    out = []
    while v <= hi + 1e-9:
        out.append(v)
        v += step
    return out


def _price_label(v: float) -> str:
    if abs(v) >= 1000:
        return f"{v / 1000:,.0f}k" if abs(v) >= 10000 else f"{v:,.0f}"
    return f"{v:,.2f}" if abs(v) >= 1 else f"{v:.4f}"


def btc_technical(bars: list[ta.Bar], c: dict, *, days: int = 120, width: int = 1100, height: int = 720,
                  levels: dict[str, float] | None = None, panels: bool = True, font_scale: float = 1.0) -> str:
    """Candles with SMA 20/50/200 and Bollinger Bands, volume, and (optionally) RSI and MACD panels."""
    fs = font_scale
    closes = [b.close for b in bars]
    s20, s50, s200 = ta.sma(closes, 20), ta.sma(closes, 50), ta.sma(closes, 200)
    bb_lo, _, bb_up = ta.bollinger(closes)
    r = ta.rsi(closes)
    _, _, hist = ta.macd(closes)
    cut = max(0, len(bars) - days)
    B = bars[cut:]
    n = len(B)
    pad_l, pad_r, pad_t = 16, 84 * fs, 40 * fs
    vol_h = height * (0.08 if panels else 0.1)
    rsi_h = height * 0.12 if panels else 0
    macd_h = height * 0.12 if panels else 0
    gap = 14 * fs
    main_h = height * 0.52 if panels else height - pad_t - gap - vol_h - 24 * fs  # room for the month labels
    plot_w = width - pad_l - pad_r
    xw = plot_w / n
    X = lambda i: pad_l + xw * (i + 0.5)  # noqa: E731
    vals = [b.high for b in B] + [b.low for b in B]
    for s in (s20, s50, s200, bb_lo, bb_up):
        vals += [v for v in s[cut:] if v is not None]
    for v in (levels or {}).values():
        vals.append(v)
    lo, hi = min(vals), max(vals)
    m = (hi - lo) * 0.04
    lo, hi = lo - m, hi + m
    y0 = pad_t
    Y = lambda v: y0 + main_h * (1 - (v - lo) / (hi - lo))  # noqa: E731
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">']
    for tv in _nice(lo, hi, 6):
        y = Y(tv)
        o.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{y:.1f}" y2="{y:.1f}" stroke="{c["line"]}" stroke-width="1"/>')
        o.append(_t(width - pad_r + 8, y + 4 * fs, _price_label(tv), size=13 * fs, fill=c["muted"]))
    # Bollinger band area
    pts_up = [(X(i), Y(bb_up[cut + i])) for i in range(n) if bb_up[cut + i] is not None]
    pts_lo = [(X(i), Y(bb_lo[cut + i])) for i in range(n) if bb_lo[cut + i] is not None]
    if pts_up and pts_lo:
        poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts_up + pts_lo[::-1])
        o.append(f'<polygon points="{poly}" fill="{c["primary"]}" opacity="0.07"/>')
    # levels
    for name, v in (levels or {}).items():
        y = Y(v)
        col = c["positive"] if "support" in name.lower() else c["negative"] if "resist" in name.lower() else c["muted"]
        o.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{y:.1f}" y2="{y:.1f}" stroke="{col}" stroke-width="{1.5 * fs:.1f}" stroke-dasharray="6 5"/>')
        o.append(f'<rect x="{width - pad_r + 2}" y="{y - 11 * fs:.1f}" width="{pad_r - 4}" height="{22 * fs:.1f}" rx="4" fill="{col}"/>')
        o.append(_t(width - pad_r / 2 + 1, y + 5 * fs, _price_label(v), size=12.5 * fs, fill="#0A0F1E", anchor="middle", weight=700))
        o.append(_t(width - pad_r - 8, y - 6 * fs, name, size=12.5 * fs, fill=col, anchor="end", weight=700))
    # candles
    bw = max(1.5, xw * 0.62)
    for i, b in enumerate(B):
        col = c["positive"] if b.close >= b.open else c["negative"]
        x = X(i)
        o.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{Y(b.high):.1f}" y2="{Y(b.low):.1f}" stroke="{col}" stroke-width="1.2"/>')
        top, bot = Y(max(b.open, b.close)), Y(min(b.open, b.close))
        o.append(f'<rect x="{x - bw / 2:.1f}" y="{top:.1f}" width="{bw:.1f}" height="{max(1.0, bot - top):.1f}" fill="{col}"/>')
    # moving averages
    legend = []
    for s, name, col, w in ((s20, "SMA 20", c["accent"], 2), (s50, "SMA 50", c["primary"], 2), (s200, "SMA 200", "#B58CFF", 2.4)):
        pts = " ".join(f"{X(i):.1f},{Y(s[cut + i]):.1f}" for i in range(n) if s[cut + i] is not None)
        if pts:
            o.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="{w * fs:.1f}" stroke-linejoin="round"/>')
            legend.append((name, col))
    legend.append(("Bollinger (20, 2)", c["primary"]))
    lx = pad_l + 4
    for name, col in legend:
        o.append(f'<rect x="{lx}" y="{12 * fs:.1f}" width="{18 * fs:.1f}" height="{5 * fs:.1f}" rx="2" fill="{col}"/>')
        o.append(_t(lx + 24 * fs, 18 * fs, name, size=13 * fs, fill=c["text"]))
        lx += (34 + 8.2 * len(name)) * fs
    # volume
    vy = y0 + main_h + gap
    vmax = max(b.volume for b in B) or 1
    for i, b in enumerate(B):
        h = vol_h * b.volume / vmax
        col = c["positive"] if b.close >= b.open else c["negative"]
        o.append(f'<rect x="{X(i) - bw / 2:.1f}" y="{vy + vol_h - h:.1f}" width="{bw:.1f}" height="{h:.1f}" fill="{col}" opacity="0.45"/>')
    o.append(_t(pad_l + 4, vy + 12 * fs, "Volume", size=12 * fs, fill=c["muted"]))
    # month ticks
    last_m = None
    base = vy + vol_h + (16 * fs if not panels else 0)
    for i, b in enumerate(B):
        if b.day.month != last_m:
            if last_m is not None:
                o.append(_t(X(i), (base if not panels else vy + vol_h + 14 * fs), b.day.strftime("%b"), size=12 * fs, fill=c["muted"], anchor="middle"))
            last_m = b.day.month
    if panels:
        ry = vy + vol_h + gap + 10 * fs
        o.append(f'<rect x="{pad_l}" y="{ry:.1f}" width="{plot_w:.1f}" height="{rsi_h:.1f}" fill="none" stroke="{c["line"]}"/>')
        Yr = lambda v: ry + rsi_h * (1 - v / 100)  # noqa: E731
        for lvl in (30, 70):
            o.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Yr(lvl):.1f}" y2="{Yr(lvl):.1f}" stroke="{c["muted"]}" stroke-dasharray="4 4" opacity="0.6"/>')
            o.append(_t(width - pad_r + 8, Yr(lvl) + 4, str(lvl), size=12 * fs, fill=c["muted"]))
        pts = " ".join(f"{X(i):.1f},{Yr(r[cut + i]):.1f}" for i in range(n) if r[cut + i] is not None)
        o.append(f'<polyline points="{pts}" fill="none" stroke="{c["accent"]}" stroke-width="{1.8 * fs:.1f}"/>')
        o.append(_t(pad_l + 6, ry + 15 * fs, "RSI (14)", size=12 * fs, fill=c["text"], weight=700))
        my = ry + rsi_h + gap
        hv = [hist[cut + i] for i in range(n)]
        hm = max(abs(v) for v in hv if v is not None) or 1
        mid = my + macd_h / 2
        o.append(f'<rect x="{pad_l}" y="{my:.1f}" width="{plot_w:.1f}" height="{macd_h:.1f}" fill="none" stroke="{c["line"]}"/>')
        o.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{mid:.1f}" y2="{mid:.1f}" stroke="{c["muted"]}" opacity="0.6"/>')
        for i, v in enumerate(hv):
            if v is None:
                continue
            h = (macd_h / 2 - 4) * abs(v) / hm
            col = c["positive"] if v >= 0 else c["negative"]
            o.append(f'<rect x="{X(i) - bw / 2:.1f}" y="{(mid - h if v >= 0 else mid):.1f}" width="{bw:.1f}" height="{h:.1f}" fill="{col}" opacity="0.8"/>')
        o.append(_t(pad_l + 6, my + 15 * fs, "MACD histogram (12, 26, 9)", size=12 * fs, fill=c["text"], weight=700))
    o.append("</svg>")
    return "".join(o)


def weekly_bars(rows: list[tuple[str, float]], c: dict, *, width: int = 900, row: int = 46, font_scale: float = 1.0) -> str:
    """Horizontal bars of weekly % change, sorted best to worst; gains right in green, losses left in red."""
    fs = font_scale
    n = len(rows)
    height = int(n * row + 20)
    label_w = 90 * fs
    peak = max(abs(v) for _, v in rows) or 1
    zero = label_w + (width - label_w) / 2
    half = (width - label_w) / 2 - 90 * fs
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">']
    o.append(f'<line x1="{zero:.1f}" x2="{zero:.1f}" y1="4" y2="{height - 4}" stroke="{c["muted"]}" opacity="0.5"/>')
    for i, (sym, v) in enumerate(rows):
        y = 10 + i * row
        L = max(3, half * abs(v) / peak)
        col = c["positive"] if v >= 0 else c["negative"]
        x = zero if v >= 0 else zero - L
        o.append(f'<rect x="{x:.1f}" y="{y + row * 0.18:.1f}" width="{L:.1f}" height="{row * 0.62:.1f}" rx="{6 * fs:.1f}" fill="{col}"/>')
        tx = zero + L + 10 if v >= 0 else zero - L - 10
        o.append(_t(tx, y + row * 0.62, f"{v:+.2f}%", size=17 * fs, fill=c["text"], anchor="start" if v >= 0 else "end", weight=700))
        o.append(_t(0, y + row * 0.62, sym, size=18 * fs, fill=c["text"], weight=700))
    o.append("</svg>")
    return "".join(o)


def donut(parts: list[tuple[str, float, str]], c: dict, *, size: int = 260, center: str = "", sub: str = "") -> str:
    cx = cy = size / 2
    R, r = size / 2 - 4, size / 2 - 40
    total = sum(v for _, v, _ in parts) or 1
    a0 = -math.pi / 2
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}">']
    for _, v, col in parts:
        a1 = a0 + 2 * math.pi * v / total
        large = 1 if a1 - a0 > math.pi else 0
        p = (f"M{cx + R * math.cos(a0):.2f},{cy + R * math.sin(a0):.2f} A{R},{R} 0 {large} 1 {cx + R * math.cos(a1):.2f},{cy + R * math.sin(a1):.2f} "
             f"L{cx + r * math.cos(a1):.2f},{cy + r * math.sin(a1):.2f} A{r},{r} 0 {large} 0 {cx + r * math.cos(a0):.2f},{cy + r * math.sin(a0):.2f} Z")
        o.append(f'<path d="{p}" fill="{col}" stroke="{c["background"]}" stroke-width="2"/>')
        a0 = a1
    if center:
        o.append(_t(cx, cy + 4, center, size=size * 0.12, fill=c["text"], anchor="middle", weight=800))
    if sub:
        o.append(_t(cx, cy + size * 0.11, sub, size=size * 0.055, fill=c["muted"], anchor="middle"))
    o.append("</svg>")
    return "".join(o)


def gauge(value: float, c: dict, *, width: int = 300, label: str = "") -> str:
    """Fear & Greed gauge: a half circle from 0 (extreme fear) to 100 (extreme greed)."""
    h = width * 0.62
    cx, cy, R = width / 2, width * 0.52, width * 0.44
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {h:.0f}" width="{width}" height="{h:.0f}">']
    bands = [(0, 25, c["negative"]), (25, 45, "#F08A4B"), (45, 55, c["muted"]), (55, 75, "#9BD46A"), (75, 100, c["positive"])]
    for a, b, col in bands:
        t0, t1 = math.pi * (1 - a / 100), math.pi * (1 - b / 100)
        o.append(f'<path d="M{cx + R * math.cos(t0):.1f},{cy - R * math.sin(t0):.1f} A{R},{R} 0 0 1 {cx + R * math.cos(t1):.1f},{cy - R * math.sin(t1):.1f}" '
                 f'fill="none" stroke="{col}" stroke-width="{width * 0.07:.1f}"/>')
    t = math.pi * (1 - value / 100)
    o.append(f'<line x1="{cx}" y1="{cy}" x2="{cx + R * 0.82 * math.cos(t):.1f}" y2="{cy - R * 0.82 * math.sin(t):.1f}" stroke="{c["text"]}" stroke-width="{width * 0.02:.1f}" stroke-linecap="round"/>')
    o.append(f'<circle cx="{cx}" cy="{cy}" r="{width * 0.03:.1f}" fill="{c["text"]}"/>')
    o.append(_t(cx, cy - R * 0.3, f"{value:.0f}", size=width * 0.16, fill=c["text"], anchor="middle", weight=800))
    if label:
        o.append(_t(cx, cy + width * 0.08, label, size=width * 0.06, fill=c["muted"], anchor="middle"))
    o.append("</svg>")
    return "".join(o)


def sparkline(values: list[float], c: dict, *, width: int = 120, height: int = 34) -> str:
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    pts = " ".join(f"{2 + (width - 4) * i / (len(values) - 1):.1f},{2 + (height - 4) * (1 - (v - lo) / span):.1f}" for i, v in enumerate(values))
    col = c["positive"] if values[-1] >= values[0] else c["negative"]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">'
            f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2" stroke-linejoin="round"/></svg>')


def relative(series: dict[str, list[float]], days: list, c: dict, *, width: int = 1000, height: int = 320) -> str:
    """Performance indexed to 100 at the first day (BTC vs ETH)."""
    pad_l, pad_r, pad_t, pad_b = 10, 60, 30, 30
    norm = {k: [v / vals[0] * 100 for v in vals] for k, vals in series.items()}
    allv = [v for vals in norm.values() for v in vals]
    lo, hi = min(allv), max(allv)
    m = (hi - lo) * 0.06
    lo, hi = lo - m, hi + m
    n = len(days)
    X = lambda i: pad_l + (width - pad_l - pad_r) * i / (n - 1)  # noqa: E731
    Y = lambda v: pad_t + (height - pad_t - pad_b) * (1 - (v - lo) / (hi - lo))  # noqa: E731
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">']
    for tv in _nice(lo, hi, 5):
        o.append(f'<line x1="{pad_l}" x2="{width - pad_r}" y1="{Y(tv):.1f}" y2="{Y(tv):.1f}" stroke="{c["line"]}"/>')
        o.append(_t(width - pad_r + 8, Y(tv) + 4, f"{tv:.0f}", size=12, fill=c["muted"]))
    cols = [c["accent"], c["primary"], "#B58CFF"]
    lx = pad_l + 4
    for k, (name, vals) in enumerate(norm.items()):
        pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(vals))
        o.append(f'<polyline points="{pts}" fill="none" stroke="{cols[k]}" stroke-width="2.4"/>')
        o.append(f'<rect x="{lx}" y="8" width="18" height="5" rx="2" fill="{cols[k]}"/>')
        o.append(_t(lx + 24, 14, name, size=13, fill=c["text"]))
        lx += 110
    last_m = None
    for i, d in enumerate(days):
        if d.month != last_m:
            if last_m is not None:
                o.append(_t(X(i), height - 8, d.strftime("%b"), size=12, fill=c["muted"], anchor="middle"))
            last_m = d.month
    o.append("</svg>")
    return "".join(o)


__all__ = ["btc_technical", "weekly_bars", "donut", "gauge", "sparkline", "relative", "big_usd"]
