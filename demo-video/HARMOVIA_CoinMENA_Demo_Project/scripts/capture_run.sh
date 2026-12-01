#!/usr/bin/env bash
# Re-runs the real CoinMENA demo pipeline into a scratch folder (the committed demo/coinmena is not touched),
# captures the dashboard before approval, approves through the real CLI, captures it again after the dry-run
# publisher wrote the outbox, and copies the real outputs into ../assets.
#
# Needs: the project installed in a Python env (pip install -e .), and a Chromium for its renderer:
#   PY=/path/to/python  ORCHESTRA_BROWSER_PATH=/path/to/chrome  bash scripts/capture_run.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PROJ=$(pwd); REPO=$(cd ../.. && pwd); ASSETS=$(cd ../assets && pwd)
PY=${PY:-python}
RUN=$PROJ/.capture/run
rm -rf "$RUN"; mkdir -p "$RUN" "$ASSETS"/{screens,reports,visuals,data}
rm -f "$ASSETS"/screens/*.png
cd "$REPO"
"$PY" -m orchestra.demo.coinmena build --out "$RUN" | tee "$ASSETS/data/cli-build.txt"
cd "$PROJ"; node scripts/capture-dashboard.mjs "$RUN" before-
cd "$REPO"
"$PY" -m orchestra.demo.coinmena approve --by "Compliance officer (demo)" --out "$RUN" | tee "$ASSETS/data/cli-approve.txt"
cd "$PROJ"; node scripts/capture-dashboard.mjs "$RUN" after-
# real outputs of this run
rm -f "$ASSETS"/reports/*.png
pdftoppm -r 200 -png "$RUN/report/weekly-market-pulse.pdf" "$ASSETS/reports/weekly-market-pulse"
pdftoppm -r 200 -png "$RUN/report/bitcoin-technical-analysis.pdf" "$ASSETS/reports/bitcoin-technical-analysis"
cp "$RUN"/visuals/*.png "$ASSETS/visuals/"
"$PY" scripts/extract_data.py "$RUN"
# the full paths of this machine are not needed in the video
sed -i "s#$RUN#<run>#g; s#$REPO/##g" "$ASSETS/data/cli-build.txt" "$ASSETS/data/cli-approve.txt"
echo "capture done"
