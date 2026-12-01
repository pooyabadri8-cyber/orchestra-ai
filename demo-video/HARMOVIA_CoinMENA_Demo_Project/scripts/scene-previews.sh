#!/usr/bin/env bash
# Cuts one small preview clip (960x540) and one poster still per scene out of the rendered film.
set -euo pipefail
cd "$(dirname "$0")/.."
IN=../HARMOVIA_CoinMENA_Demo.mp4
OUT=../scene-preview
mkdir -p "$OUT"
# id start end poster-second (from src/config.ts)
while read -r id start end poster; do
  ffmpeg -nostdin -loglevel error -y -ss "$start" -to "$end" -i "$IN" -vf scale=960:540 -c:v libx264 -crf 24 -preset slow -c:a aac -b:a 128k "$OUT/$id.mp4"
  ffmpeg -nostdin -loglevel error -y -ss "$poster" -i "$IN" -frames:v 1 "$OUT/$id.jpg"
  echo "$id"
done <<'LIST'
01-hook 0 7.2 4.0
02-monitoring 7.2 17.6 15.0
03-agents 17.6 30.6 29.0
04-deliverables 30.6 45.2 34.0
05-publication 45.2 62.4 55.8
06-close 62.4 75 74.0
LIST
