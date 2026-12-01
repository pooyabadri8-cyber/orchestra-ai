#!/usr/bin/env bash
# Mastering pass after `remotion render`: broadcast-range yuv420p (plays correctly everywhere) and loudness
# normalised to -16 LUFS / -1.5 dBTP (two-pass loudnorm).
set -euo pipefail
cd "$(dirname "$0")/.."
IN=out/raw.mp4
OUT=../HARMOVIA_CoinMENA_Demo.mp4
M=$(ffmpeg -hide_banner -i "$IN" -af loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json -f null - 2>&1 | sed -n '/^{/,/^}/p')
g() { echo "$M" | python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }
ffmpeg -hide_banner -loglevel error -y -i "$IN" \
  -vf "scale=in_range=full:out_range=tv,format=yuv420p" -c:v libx264 -preset slow -crf 17 -profile:v high -tune film \
  -color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 -movflags +faststart \
  -af "loudnorm=I=-16:TP=-1.5:LRA=11:measured_I=$(g input_i):measured_TP=$(g input_tp):measured_LRA=$(g input_lra):measured_thresh=$(g input_thresh):offset=$(g target_offset):linear=true,aresample=48000" \
  -c:a aac -b:a 192k "$OUT"
echo "wrote $OUT"
