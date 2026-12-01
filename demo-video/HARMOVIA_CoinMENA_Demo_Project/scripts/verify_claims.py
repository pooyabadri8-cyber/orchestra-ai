"""QC: every figure written as fixed text in the scenes must match the captured run (assets/data/market.json).
Figures the scenes compute from the data at render time need no check. Run: python3 scripts/verify_claims.py"""
import json
import re
from pathlib import Path

PROJ = Path(__file__).resolve().parents[1]
d = json.loads((PROJ.parent / "assets/data/market.json").read_text(encoding="utf-8"))
out = {s["agent"]: " ".join(s["outputs"]) for s in d["steps"]}
pkgs = d["package_steps"]
checks = {
    "9 candle series (S2, S3)": "9 candle series" in out["Data agent"],
    "Binance: BTC, ETH + 7 large caps": len([s for s in d["sources"] if s.startswith("klines:")]) == 9,
    "7 files from the Designer (S3, S5)": len(d["designer_files"]) == 7 and "7 files" in out["Designer"],
    "2 PDFs among them (S5)": sum(f["file"].endswith(".pdf") for f in d["designer_files"]) == 2,
    "3 visuals 1080x1350 (S4, S5)": sum(f["size"] == "1080x1350" for f in d["designer_files"]) == 3,
    "0 untraced numbers (S5)": "0 with an untraced number" in out["Editor"],
    "0 compliance failures (S5)": "; 0 failed" in out["Compliance officer"],
    "5 packages (S3, S5)": len(pkgs) == 5,
    "11 channel deliveries planned (S5)": sum(len(p["destinations"]) for p in pkgs) == 11,
    "11 of 11 approved (S5)": d["decisions"] == 11,
    "11 of 11 written to outbox (S5)": len(d["deliveries"]) == 11,
    "destinations Instagram, Telegram EN, Telegram AR (S4)": {x for p in pkgs for x in p["destinations"]} == {"cm_instagram", "cm_telegram_en", "cm_telegram_ar"},
    "1 stale input rejected (S2)": sum(c["status"] == "fail" for c in d["verification"]) == 1 and "rejected" in [c for c in d["verification"] if c["status"] == "fail"][0]["detail"],
    "audit chain intact": d["audit_intact"],
    "every delivery in the CLI output is a dry run (S5)": (lambda t: t.count("written to outbox (dry run)") == 11)(
        (PROJ.parent / "assets/data/cli-approve.txt").read_text(encoding="utf-8")),
    # Autopilot run (Scene 5)
    "Autopilot run used --approval autopilot": d["autopilot"]["mode"] == "autopilot",
    "11 of 11 approved by policy, none by a person": d["autopilot"]["policy_approvals"] == 11 and d["autopilot"]["decisions"] == 11,
    "11 of 11 written to outbox in the Autopilot run": len(d["autopilot"]["deliveries"]) == 11,
    "Autopilot run audit chain intact": d["autopilot"]["audit_intact"],
    "Autopilot publishing is a dry run (audit: publish.dry_run only)": "publish.dry_run" in d["autopilot"]["audit_actions"]
        and not [x for x in d["autopilot"]["audit_actions"] if x.startswith("publish.") and x != "publish.dry_run"],
}
bad = [k for k, v in checks.items() if not v]
for k, v in checks.items():
    print(("PASS " if v else "FAIL ") + k)
raise SystemExit(1 if bad else 0)
