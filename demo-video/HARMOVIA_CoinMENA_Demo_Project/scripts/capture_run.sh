#!/usr/bin/env bash
# Re-runs the real CoinMENA demo pipeline into scratch folders (the committed demo/coinmena is not touched):
#  1. Approval Gate run: dashboard before approval, the real `approve` command, dashboard after the dry-run
#     publisher wrote the outbox;
#  2. Autopilot run (--approval autopilot): policy approves what passed every check, the publisher runs.
# Then copies the real outputs into ../assets and extracts the figures the scenes show.
#
# Needs: the project installed in a Python env (pip install -e .), and a Chromium for its renderer:
#   PY=/path/to/python  ORCHESTRA_BROWSER_PATH=/path/to/chrome  bash scripts/capture_run.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PROJ=$(pwd); REPO=$(cd ../.. && pwd); ASSETS=$(cd ../assets && pwd)
PY=${PY:-python}
RUN=$PROJ/.capture/run
AUTO=$PROJ/.capture/autopilot
rm -rf "$RUN" "$AUTO"; mkdir -p "$RUN" "$AUTO" "$ASSETS"/{screens,reports,visuals,data}
rm -f "$ASSETS"/screens/*.png
cd "$REPO"
"$PY" -m orchestra.demo.coinmena build --approval gate --out "$RUN" | tee "$ASSETS/data/cli-build.txt"
cd "$PROJ"; node scripts/capture-dashboard.mjs "$RUN" before-
cd "$REPO"
"$PY" -m orchestra.demo.coinmena approve --by "Compliance officer (demo)" --out "$RUN" | tee "$ASSETS/data/cli-approve.txt"
cd "$PROJ"; node scripts/capture-dashboard.mjs "$RUN" after-
cd "$REPO"
"$PY" -m orchestra.demo.coinmena build --approval autopilot --out "$AUTO" | tee "$ASSETS/data/cli-autopilot.txt"
cd "$PROJ"; node scripts/capture-dashboard.mjs "$AUTO" autopilot-
# real outputs of this run
rm -f "$ASSETS"/reports/*.png
pdftoppm -r 200 -png "$RUN/report/weekly-market-pulse.pdf" "$ASSETS/reports/weekly-market-pulse"
pdftoppm -r 200 -png "$RUN/report/bitcoin-technical-analysis.pdf" "$ASSETS/reports/bitcoin-technical-analysis"
cp "$RUN"/visuals/*.png "$ASSETS/visuals/"
"$PY" scripts/extract_data.py "$RUN" "$AUTO"
# the full paths of this machine are not needed in the video
sed -i "s#$RUN#<run>#g; s#$AUTO#<run>#g; s#$REPO/##g" "$ASSETS"/data/cli-*.txt
# keep only the captures the scenes use (KEEP_ALL=1 keeps every capture, to pick new ones)
used=$(grep -rhoE "screens/[a-z0-9-]+\.png" src | sort -u)
[ -n "${KEEP_ALL:-}" ] || for f in "$ASSETS"/screens/*.png; do echo "$used" | grep -qx "screens/$(basename "$f")" || rm "$f"; done
echo "capture done"
