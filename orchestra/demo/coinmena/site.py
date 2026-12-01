"""The demo's front page (index.html): the five outputs, the agents' workflow from data to publication, and the
control and approval stage. Built from state/run.json, so it always shows what the last run actually did."""
from __future__ import annotations

import json
from pathlib import Path

from .data import load_profile
from .render import e, font_css

AGENT_ICONS = {"Data agent": "⇣", "Verification agent": "✓", "Market analyst": "∑", "Technical analyst": "∿", "Writer": "✎",
               "Editor": "#", "Compliance officer": "⚖", "Designer": "▣", "Packager": "⧉", "Approval gate": "✋", "Publisher": "➤"}


def write_site(out: Path) -> Path:
    out = Path(out)
    st = json.loads((out / "state" / "run.json").read_text(encoding="utf-8"))
    profile = load_profile()
    c = profile["colors"]
    F = st["files"]
    decisions = st.get("decisions", [])
    approved = {(d["package_id"], d["destination"]): d for d in decisions if d["decision"] == "approved"}  # latest wins
    mode = st.get("approval_mode", "gate")
    rejected = {(d["package_id"], d["destination"]): d for d in decisions if d["decision"] == "rejected"}
    published = {(ev["subject"]) for ev in st.get("audit", {}).get("events", []) if ev["action"] == "publish.dry_run"}

    steps = list(st["steps"])
    gate = next(s for s in steps if s["agent"] == "Approval gate")
    pk_total = sum(len(p["destinations"]) for p in next(s for s in steps if s["agent"] == "Packager")["details"])
    if decisions:
        gate["status"] = "done" if len(approved) == pk_total else ("blocked" if rejected and not approved else "waiting")
        by_policy = sum(1 for d in approved.values() if d["approver"].startswith("policy:"))
        gate["outputs"] = gate["outputs"] + [f"{len(approved)} of {pk_total} approved ({len(approved) - by_policy} by a person, "
                                             f"{by_policy} by Autopilot policy), {len(rejected)} rejected"]
    pub_outputs = ([f"{len(published)} package(s) written to outbox/ (dry run, nothing sent)"] if published
                   else ["Waiting for approval. Run: python -m orchestra.demo.coinmena approve --by \"Your name\""])
    steps.append({"agent": "Publisher", "title": "Send approved posts (dry run: outbox/)", "status": "done" if published else "waiting",
                  "ms": 0, "outputs": pub_outputs, "details": [], "started": ""})

    def status_chip(s):
        lab = {"done": "Done", "waiting": "Waiting for a person", "blocked": "Stopped", "skipped": "Skipped"}[s]
        return f'<span class="chip {s}">{lab}</span>'

    flow = ""
    for i, s in enumerate(steps, 1):
        det = ""
        if s["agent"] == "Verification agent":
            det = "<table class='t'>" + "".join(
                f"<tr><td><span class='dot {d['status']}'></span>{e(d['name'])}</td><td>{e(d['detail'])}</td></tr>" for d in s["details"]) + "</table>"
        elif s["agent"] == "Data agent":
            det = "<table class='t'>" + "".join(f"<tr><td>{e(d['source'])}</td><td class='mono'><a href=\"{e(d['url'])}\">{e(d['url'])}</a></td></tr>" for d in s["details"]) + "</table>"
        elif s["agent"] == "Designer":
            det = "<table class='t'>" + "".join(f"<tr><td>{e(d['file'])}</td><td>{e(d['size'])}</td><td class='mono'>{d['sha256'][:16]}…</td></tr>" for d in s["details"]) + "</table>"
        elif s["agent"] == "Packager":
            det = "<table class='t'>" + "".join(f"<tr><td>{e(d['package'])}</td><td class='mono'>{d['hash'][:24]}…</td><td>{', '.join(d['destinations'])}</td><td>{d['claims']} sourced numbers</td></tr>" for d in s["details"]) + "</table>"
        dur = (f"{s['ms'] / 1000:.2f}s" if s["ms"] >= 10 else "<0.01s") if s.get("started") else ""
        flow += (f'<div class="step {s["status"]}"><div class="ic">{AGENT_ICONS.get(s["agent"], "•")}</div><div class="sb">'
                 f'<div class="sh"><b>{i}. {e(s["agent"])}</b><span class="muted">{e(s["title"])}</span><span class="sp"></span>{status_chip(s["status"])}<span class="muted">{dur}</span></div>'
                 f'<ul>{"".join(f"<li>{e(o)}</li>" for o in s["outputs"])}</ul>{"<details><summary>Details</summary>" + det + "</details>" if det else ""}</div></div>')

    comp = next(s for s in steps if s["agent"] == "Compliance officer")
    inj = comp["details"][0]
    findings = "".join(f"<li><b>{e(f['agent'])}</b> · {e(f['rule'])}: {e(f['detail'])}</li>" for f in inj["findings"])
    tamper = gate["details"][0]

    # approval queue
    pk = next(s for s in steps if s["agent"] == "Packager")["details"]
    img = {"weekly-report": F["report_cover"], "btc-analysis": F["btc_png"], "visual-pulse": F["slide_pulse"],
           "visual-movers": F["slide_movers"], "visual-levels": F["slide_levels"]}
    titles = {"weekly-report": "Weekly report post", "btc-analysis": "Bitcoin analysis post", "visual-pulse": "Visual 1 · Weekly Market Pulse",
              "visual-movers": "Visual 2 · Winners & laggards", "visual-levels": "Visual 3 · Bitcoin levels"}
    caps = st["texts"]["captions"]
    queue = ""
    for d in pk:
        name = d["package"]
        rows = ""
        for dest in d["destinations"]:
            key = (d["package_id"], dest)
            if key in approved:
                who = "Approved by Autopilot" if approved[key]["approver"].startswith("policy:") else "Approved by " + approved[key]["approver"].split(":", 1)[-1]
                state = f'<span class="chip done">{e(who)}</span>' + (' <span class="chip done">In outbox</span>' if d["package_id"] in published else "")
            elif key in rejected:
                state = f'<span class="chip blocked">Rejected: {e(rejected[key]["reason"] or "")}</span>'
            else:
                state = '<span class="chip waiting">Awaiting approval</span>'
            rows += f"<tr><td>{e(dest)}</td><td>{state}</td></tr>"
        cap = ""
        if name.startswith("visual-"):
            k = name.split("-", 1)[1]
            cap = (f'<div class="cap"><div class="lang">EN</div><pre>{e(caps[k]["en"])}</pre></div>'
                   f'<div class="cap" dir="rtl"><div class="lang">AR</div><pre>{e(caps[k]["ar"])}</pre></div>')
        queue += (f'<div class="q"><a href="{e(img[name])}"><img src="{e(img[name])}" alt=""></a><div class="qb"><h4>{e(titles[name])}</h4>'
                  f'<div class="mono small">package {e(d["package_id"])}<br>sha256 {e(d["hash"])}</div>'
                  f'<table class="t">{rows}</table>{cap}</div></div>')

    audit = st.get("audit", {})
    aud = "".join(f"<tr><td>{ev['id']}</td><td>{e(ev['ts'])}</td><td>{e(ev['actor'])}</td><td>{e(ev['action'])}</td><td class='mono'>{e(ev['subject'])}</td><td class='mono'>{ev['hash'][:16]}…</td></tr>"
                  for ev in audit.get("events", []))

    outputs = [
        ("1", "Weekly crypto market report", "3-page PDF: key takeaways, performance of nine large caps, dominance, sentiment, Bitcoin levels, sources.",
         F["report_cover"], [("PDF", F["report_pdf"])]),
        ("2", "Exclusive Bitcoin analysis with chart", "Daily candles with SMA 20/50/200, Bollinger Bands, RSI and MACD; levels and signals computed in code.",
         F["btc_png"], [("PDF", F["btc_pdf"]), ("Image", F["btc_png"])]),
        ("3", "Three ready-to-publish visuals", "1080×1350 images with English and Arabic captions, checked for overflow and size.",
         F["slide_pulse"], [("Pulse", F["slide_pulse"]), ("Movers", F["slide_movers"]), ("Levels", F["slide_levels"])]),
        ("4", "Agent workflow, data to publication", "Every step with its inputs, checks, outputs, timings and file hashes.", None, [("See below", "#workflow")]),
        ("5", "Control and approval before publication", "Number tracing, compliance in EN/AR, approval bound to the content hash, audit chain.", None, [("See below", "#control")]),
    ]
    cards = ""
    for n, t, d, im, links in outputs:
        pic = (f'<a href="{e(im)}"><img src="{e(im)}" alt=""></a>' if im else f'<div class="ph">{"⧉" if n == "4" else "✋"}</div>')
        cards += (f'<div class="card">{pic}<div class="cb"><div class="num">{n}</div><h3>{e(t)}</h3><p>{e(d)}</p>'
                  f'<div class="links">{"".join(f"<a href={chr(34)}{e(h)}{chr(34)}>{e(lab)}</a>" for lab, h in links)}</div></div></div>')

    week = f'{st["week"][0]} → {st["week"][1]}'
    src = "live data" if st.get("live") else "saved capture of real public data"
    css = f"""{font_css()}
:root{{--bg:{c['background']};--s:{c['surface']};--s2:{c['surface2']};--line:{c['line']};--p:{c['primary']};--a:{c['accent']};--t:{c['text']};--m:{c['muted']};--pos:{c['positive']};--neg:{c['negative']}}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--bg);color:var(--t);font-family:Vazirmatn,system-ui,sans-serif;line-height:1.55}}
a{{color:var(--p)}} .wrap{{max-width:1180px;margin:0 auto;padding:28px 16px 60px}}
.hero{{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap;border-bottom:1px solid var(--line);padding-bottom:18px}}
.aff{{display:inline-block;margin-top:8px;border:1.5px solid var(--neg);color:var(--neg);font-weight:800;font-size:12.5px;padding:2px 10px;border-radius:6px}}
.box.on{{border-color:var(--p)}}
.badge{{display:inline-block;background:var(--a);color:#111;font-weight:800;font-size:12px;padding:3px 10px;border-radius:6px;letter-spacing:.6px}}
h1{{margin:8px 0 2px;font-size:clamp(26px,4vw,40px);line-height:1.15}} h1 span{{color:var(--p)}}
.muted{{color:var(--m)}} .small{{font-size:12px}} .mono{{font-family:ui-monospace,monospace;font-size:11.5px;word-break:break-all}}
h2{{margin:36px 0 12px;font-size:22px}} h2 small{{font-weight:400;color:var(--m);font-size:14px;margin-left:8px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px;margin-top:20px}}
.card{{background:var(--s);border:1px solid var(--line);border-radius:14px;overflow:hidden;display:flex;flex-direction:column}}
.card img{{width:100%;height:200px;object-fit:cover;object-position:top;display:block;background:#fff}}
.ph{{height:200px;display:flex;align-items:center;justify-content:center;font-size:64px;color:var(--p);background:var(--s2)}}
.cb{{padding:12px 14px 14px;display:flex;flex-direction:column;gap:6px;flex:1}} .cb h3{{margin:0;font-size:16px}} .cb p{{margin:0;font-size:13px;color:var(--m);flex:1}}
.num{{width:26px;height:26px;border-radius:50%;background:var(--p);color:#06231d;font-weight:800;display:flex;align-items:center;justify-content:center;font-size:13px}}
.links{{display:flex;gap:8px;flex-wrap:wrap}} .links a{{font-size:12.5px;border:1px solid var(--line);border-radius:999px;padding:3px 10px;text-decoration:none}}
.step{{display:flex;gap:12px;background:var(--s);border:1px solid var(--line);border-left:4px solid var(--p);border-radius:12px;padding:12px 14px;margin-bottom:10px}}
.step.waiting{{border-left-color:var(--a)}} .step.blocked{{border-left-color:var(--neg)}}
.ic{{width:36px;height:36px;flex:none;border-radius:10px;background:var(--s2);display:flex;align-items:center;justify-content:center;font-size:18px;color:var(--p)}}
.sb{{flex:1;min-width:0}} .sh{{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap}} .sp{{flex:1}}
.sb ul{{margin:6px 0 0;padding-left:18px;font-size:13.5px}}
.chip{{font-size:11.5px;font-weight:700;padding:2px 9px;border-radius:999px;background:var(--s2);white-space:nowrap}}
.chip.done{{color:var(--pos)}} .chip.waiting{{color:var(--a)}} .chip.blocked{{color:var(--neg)}}
details{{margin-top:8px}} summary{{cursor:pointer;color:var(--m);font-size:13px}}
.tw{{overflow-x:auto}} table.t{{width:100%;border-collapse:collapse;font-size:12.5px;margin-top:6px}} .t td,.t th{{padding:5px 6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
.dot{{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;background:var(--m)}} .dot.pass{{background:var(--pos)}} .dot.fail{{background:var(--neg)}} .dot.warn{{background:var(--a)}}
.grid2{{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:14px}}
.box{{background:var(--s);border:1px solid var(--line);border-radius:14px;padding:14px 16px}} .box h3{{margin:0 0 8px;font-size:16px}}
.bad{{background:#2a1320;border:1px solid #5a2236;border-radius:10px;padding:10px 12px;font-size:13.5px}}
.box ul{{padding-left:18px;font-size:13px;margin:8px 0 0}}
.q{{display:grid;grid-template-columns:200px 1fr;gap:14px;background:var(--s);border:1px solid var(--line);border-radius:14px;padding:12px;margin-bottom:12px}}
.q img{{width:200px;border-radius:8px;display:block;background:#fff}} .q h4{{margin:0 0 4px}} .qb{{min-width:0}}
.cap{{background:var(--s2);border-radius:8px;padding:8px 10px;margin-top:8px}} .cap pre{{margin:0;white-space:pre-wrap;font-family:inherit;font-size:12.5px}}
.lang{{font-size:11px;font-weight:800;color:var(--a)}}
.cmd{{background:#05080f;border:1px solid var(--line);border-radius:8px;padding:8px 10px;font-family:ui-monospace,monospace;font-size:12.5px;overflow-x:auto;white-space:pre}}
@media (max-width:640px){{.q{{grid-template-columns:1fr}} .q img{{width:100%}}}}
"""
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CoinMENA Demo</title><style>{css}</style></head><body><div class="wrap">
<div class="hero"><div><span class="badge">DEMO PROPOSAL</span><h1>{e(profile['presenter'])} × <span>{e(profile['name'])}</span></h1>
<div class="muted">{e(profile['tagline'])}</div><span class="aff">{e(profile['affiliation'])}</span></div>
<div class="muted small" style="text-align:right">Run <b>{e(st['run_id'])}</b> · built {e(st['created'])}<br>Data retrieved {e(st.get('retrieved', ''))} · {e(src)}<br>Week {e(week)}</div></div>
<h2>Outputs <small>what the team produced in this run</small></h2><div class="cards">{cards}</div>
<h2 id="workflow">Agent workflow <small>from receiving data to publication</small></h2>{flow}
<h2 id="control">Control and approval <small>nothing reaches a channel without passing these</small></h2>
<div class="grid2">
<div class="box"><h3>Stopped before the approver: an unconstrained first draft</h3><div class="bad">{e(inj['draft'])}</div><ul>{findings}</ul>
<p class="small muted">{e(inj['note'])}</p></div>
<div class="box"><h3>Approval is bound to the exact content</h3><p class="small">Each package is hashed (SHA-256) over its text, every caption, image bytes, sources and versions. A decision names that hash.</p>
<ul><li>Edit: {e(tamper['edit'])}</li><li>Original <span class="mono">{e(tamper['original_hash'][:24])}…</span></li><li>Edited <span class="mono">{e(tamper['edited_hash'][:24])}…</span></li>
<li>Old approval presented for the edited post: <b>{e(tamper['result'])}</b></li></ul></div>
<div class="box"><h3>Every number has a source</h3><p class="small">The writer cites data by token; code inserts the value. The editor rejects any number not inserted this way. Each package lists its data points with source and raw-data hash.</p>
<ul><li>{sum(len(v) for v in st['claims'].values())} numbers inserted from data in this run</li><li>Compliance phrases: {sum(len(v) for v in profile['guard_phrases'].values())} (EN + AR): advice, promises, predictions, unverified Shariah claims</li><li>Risk disclaimer required on every post, in its language</li></ul></div>
</div>
<h2>Approval mode <small>Autopilot, with an optional Approval Gate</small></h2>
<div class="grid2">
<div class="box{' on' if mode == 'autopilot' else ''}"><h3>Autopilot {'<span class="chip done">active in this run</span>' if mode == 'autopilot' else ''}</h3>
<p class="small">The team runs end to end. A package that passed every automatic check (data verification, number tracing, compliance in EN/AR, design QC) is approved by policy and queued; anything that failed a check stops and waits for a person. Each policy approval is recorded with its rule and the content hash in the audit log.</p>
<div class="cmd">python -m orchestra.demo.coinmena build --approval autopilot</div></div>
<div class="box{' on' if mode == 'gate' else ''}"><h3>Approval Gate (optional) {'<span class="chip waiting">active in this run</span>' if mode == 'gate' else ''}</h3>
<p class="small">Same team and checks, plus a person: each package is approved or rejected per destination, next to the exact images and captions. The gate can be switched on for all content or only for some types (for example the weekly report), in <span class="mono">orgs/coinmena/demo.yaml</span>.</p>
<div class="cmd">python -m orchestra.demo.coinmena build --approval gate
python -m orchestra.demo.coinmena approve --by "Compliance officer"</div></div>
</div>
<h2>Approval queue <small>one decision per package and destination</small></h2>{queue}
<div class="box"><h3>Decide from the command line</h3><div class="cmd">python -m orchestra.demo.coinmena approve --by "Compliance officer"
python -m orchestra.demo.coinmena reject --package visual-movers --reason "Hold until Monday" --by "Editor"</div>
<p class="small muted">In production the same decision is a button in the control bot, next to the exact images and captions.</p></div>
<h2>Audit log <small>hash-chained; chain {"intact" if audit.get("intact", True) else "BROKEN"}</small></h2>
<div class="tw"><table class="t"><tr><th>#</th><th>Time (UTC)</th><th>Actor</th><th>Action</th><th>Subject</th><th>Hash</th></tr>{aud}</table></div>
<p class="small muted" style="margin-top:28px">{e(profile['affiliation'])}. Prepared by {e(profile['presenter'])} as a proposal for {e(profile['name'])}; not an official {e(profile['name'])} publication.
Market data: Binance public market data, CoinGecko, alternative.me. {e(profile['disclaimer']['en'])}</p>
</div></body></html>"""
    path = out / "index.html"
    path.write_text(page, encoding="utf-8")
    return path
