"""Pull the real numbers the video shows out of the demo run (no invented figures).

Sources: orgs/coinmena/snapshots/2026-12-01.json (real public data captured 2026-12-01 ~10:36 UTC from Binance,
CoinGecko and alternative.me) and <run>/state/run.json (what the agents actually did in that run).
Writes ../assets/data/market.json, which every scene reads.
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
snap = json.loads((REPO / "orgs/coinmena/snapshots/2026-12-01.json").read_text(encoding="utf-8"))
RUN = Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "demo/coinmena"  # scripts/capture_run.sh passes its run
run = json.loads((RUN / "state/run.json").read_text(encoding="utf-8"))

def closes(pair, n=None):
    k = snap["klines"][pair][:-1]  # drop today's open candle, like the verification agent
    k = k[-n:] if n else k
    return [round(float(c[4]), 4) for c in k]

steps = {s["agent"]: s for s in run["steps"]}
outbox = RUN / "outbox"
deliveries = sorted(f"{d.name}/{f.name}" for d in outbox.iterdir() for f in d.glob("*.json"))
data = {
    "captured_at": snap["captured_at"],
    "week": run["week"],
    "run_id": run["run_id"],
    "btc_closes": closes("BTCUSDT"),
    "eth_closes": closes("ETHUSDT"),
    "tickers": [{"sym": m["symbol"].upper(), "name": m["name"], "price": m["current_price"],
                 "chg24": round(m["price_change_percentage_24h_in_currency"], 2)} for m in snap["markets"][:15]
                if m.get("price_change_percentage_24h_in_currency") is not None][:12],
    "global": {"mcap": snap["global"]["total_market_cap_usd"], "vol24": snap["global"]["total_volume_usd"],
               "btc_dom": round(snap["global"]["market_cap_percentage"]["btc"], 1)},
    "fear_greed": snap["fear_greed"][0],
    "sources": list(snap["sources"].keys()),
    "texts": run["texts"]["report"],
    "btc_text": run["texts"]["btc"],
    "steps": [{"agent": s["agent"], "title": s["title"], "status": s["status"], "ms": s["ms"], "outputs": s["outputs"]}
              for s in run["steps"]],
    "verification": [{"name": c["name"], "status": c["status"], "detail": c["detail"]} for c in steps["Verification agent"]["details"]],
    "packages": run["packages"],
    "package_steps": next(s for s in run["steps"] if s["agent"] == "Packager")["details"],
    "designer_files": next(s for s in run["steps"] if s["agent"] == "Designer")["details"],
    "injected": next(s for s in run["steps"] if s["agent"] == "Compliance officer")["details"][0],
    "tamper": next(s for s in run["steps"] if s["agent"] == "Approval gate")["details"][0],
    "decisions": len(run["decisions"]),
    "deliveries": deliveries,
    "audit_intact": run["audit"]["intact"],
    "audit_events": len(run["audit"]["events"]),
    "total_ms": sum(s["ms"] for s in run["steps"]),
}
if len(sys.argv) > 2:  # the Autopilot run
    AUTO = Path(sys.argv[2])
    ar = json.loads((AUTO / "state/run.json").read_text(encoding="utf-8"))
    data["autopilot"] = {
        "run_id": ar["run_id"],
        "mode": ar.get("approval_mode"),
        "gate_outputs": next(s for s in ar["steps"] if s["agent"] == "Approval gate")["outputs"],
        "policy_approvals": sum(1 for d in ar["decisions"] if d["approver"].startswith("policy:") and d["decision"] == "approved"),
        "decisions": len(ar["decisions"]),
        "deliveries": sorted(f"{d.name}/{f.name}" for d in (AUTO / "outbox").iterdir() for f in d.glob("*.json")),
        "audit_intact": ar["audit"]["intact"],
        "audit_actions": sorted({e["action"] for e in ar["audit"]["events"]}),
    }
out = HERE.parent.parent / "assets/data/market.json"
out.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
print("wrote", out, "deliveries", len(deliveries), "total_ms", data["total_ms"], "audit", data["audit_events"])
