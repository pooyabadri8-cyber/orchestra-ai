# HARMOVIA AI: CoinMENA product demo video

A 75-second product demo (1920 × 1080, 30 fps, H.264 + AAC) for CoinMENA's Business Development, Marketing,
Operations and Research leadership. Everything on screen comes from a real run of the CoinMENA demo pipeline in
this repository (`orchestra/demo/coinmena`) on real public market data captured on 1 Dec 2026.

| Deliverable | Path |
| --- | --- |
| Final video | `HARMOVIA_CoinMENA_Demo.mp4` |
| Editable source (Remotion) | `HARMOVIA_CoinMENA_Demo_Project/` |
| Narration with timestamps | `voiceover_script.txt` |
| Subtitles (English) | `subtitles.srt` |
| Images, screenshots, report pages, data, audio | `assets/` |
| Per-scene clips and poster frames | `scene-preview/` |

## What the video shows, and where it comes from

| Scene | Time | Source |
| --- | --- | --- |
| 01 The hook | 0:00–0:07 | Real tickers, BTC/ETH daily closes, market cap, dominance and Fear & Greed from `orgs/coinmena/snapshots/2026-12-01.json` |
| 02 Monitoring | 0:07–0:17 | The three real providers (Binance, CoinGecko, alternative.me); the Verification agent's real dashboard card: 18 checks passed, 1 stale input rejected |
| 03 Agents | 0:17–0:31 | The 11 stages of `pipeline.py` in their real order, each card's figure taken from the run's `state/run.json` |
| 04 Deliverables | 0:31–0:45 | The generated PDFs rasterised (Weekly Market Pulse, 3 pages; Bitcoin Technical Analysis) and the three 1080 × 1350 visuals |
| 05 Publication | 0:45–1:02 | The Autopilot run's dashboard (checks, packages, "11 by Autopilot policy", publisher) and the 11 files it wrote; the Approval Gate run's queue before and after the real `approve` command |
| 06 Close | 1:02–1:15 | Benefits, proposal card, logo |

`scripts/verify_claims.py` checks every figure that is written as fixed text in a scene against the run data;
all other figures are computed from the data at render time.

### Operating modes and publishing: what is shown, exactly

Both modes in Scene 5 are real and were run for this video (`scripts/capture_run.sh`):

- **Full Autopilot** (`build --approval autopilot`): the team runs end to end; every package that passed all
  automatic checks is approved by policy (`policy:autopilot`, bound to its content hash, recorded in the audit
  chain) and the publisher runs with no human step. In the captured run: 11 of 11 approved by policy, 11 of 11
  written to the outbox. Anything that fails a check stops and waits for a person.
- **Optional human approval** (`build --approval gate`, the default in `orgs/coinmena/demo.yaml`): the same run
  stops at the Approval Gate; Scene 5 shows that run's queue before ("Awaiting approval") and after the real
  `approve` command ("Approved by Compliance officer (demo) · In outbox").

**Publishing is a dry run.** Nothing was posted to a live channel: the publisher writes each post to `outbox/`
exactly as it would be sent, and the audit log of the Autopilot run has `publish.dry_run` events only. Scene 5 says
so on screen. The platform's Telegram and Bale adapters exist but have not yet been tested on a real channel;
Instagram needs a Business account and a token.

Other notes:
- The analysts, writer, editor, compliance officer and designer in this demo run are code agents (the writer is a
  template writer that needs no model key). The narration therefore says "specialized agents", not "AI agents".
- The outputs carry "CoinMENA Research" because they were made as a proposal demo for CoinMENA; every page and the
  video say "Demo – Not affiliated with CoinMENA". No CoinMENA logo is used.
- The HARMOVIA mark in the video is drawn in code (`src/components/Logo.tsx`) because the repository has no
  HARMOVIA logo. Put an official one in `assets/brand/` and swap the `Mark` component if there is one.

## Install

Node 20+ and Python 3.11+.

```bash
cd demo-video/HARMOVIA_CoinMENA_Demo_Project
npm install
```

Remotion downloads its own headless Chromium on first use. To use one that is already installed instead, set
`REMOTION_BROWSER` to its path.

## Preview

```bash
npm run preview
```

Remotion Studio opens with the full film (`HarmoviaDemo`) and each scene as its own composition (`Scene01Hook` …
`Scene06Close`), each with its slice of the soundtrack. `npm run stills -- 12 34.5` writes stills of the full film at
those seconds to `out/stills/`.

## Render

```bash
npm run render
```

Writes `../HARMOVIA_CoinMENA_Demo.mp4` (about 5 minutes on 4 cores). One scene: `npm run render:scene -- Scene04Deliverables out/scene4.mp4`.
Then `npm run previews` cuts `../scene-preview/` from the film.

## Edit

| To change | Edit |
| --- | --- |
| Colours, fonts, type sizes, easing | `src/config.ts` (`COLORS`, `FONTS`, `TYPE`, `EASE`) |
| Scene timing | `SCENES` in `src/config.ts` (keep it in line with the narration starts) |
| Sound effect cues, music ducking | `SFX`, `MUSIC` in `src/config.ts` |
| Closing card (offer, name, e-mail) | `CLOSING` in `src/config.ts` |
| Narration | `narration/script.json`, then `npm run audio` (voice, music, subtitles, script) |
| A scene | `src/scenes/SceneNN*.tsx`; reusable parts in `src/components/` |
| Screenshots, report pages, visuals | replace the file in `assets/` under the same name |

Reusable components: `Headline` / `Kicker` / `Body` / `Note` (typography), `Window` (frame around real screenshots),
`FocusImage` (virtual camera that zooms between rectangles of an image), `SceneShell` (cross-dissolve), `Hud`,
`LineChart`, `Mark` / `Wordmark`.

## Regenerate everything from a new run

```bash
PY=/path/to/python ORCHESTRA_BROWSER_PATH=/path/to/chrome npm run capture
```

`scripts/capture_run.sh` runs the real pipeline twice into `.capture/` (the committed `demo/coinmena` is not
touched): an Approval Gate run, screenshotted before and after the real `approve` command, and an Autopilot run
(`--approval autopilot`), screenshotted after it published (dry run). It then rasterises the PDFs, copies the visuals, writes `assets/data/market.json` and deletes captures no scene
uses (`KEEP_ALL=1` keeps them, to choose new ones). The Python
environment needs the project installed (`pip install -e .` in the repository root). For fresh market data, add
`--live` to the build line in the script (needs internet access to Binance, CoinGecko and alternative.me).

## Audio

- **Voice**: Kokoro-82M (open-weight, Apache-2.0), run locally with `kokoro-onnx`; no paid API and no credentials.
  The model files (~350 MB) are not committed: download `kokoro-v1.0.onnx` and `voices-v1.0.bin` from the
  [kokoro-onnx releases](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0) and set
  `KOKORO_DIR` (default: `.kokoro/` in the project). Voice and speed are in `narration/script.json`. A recorded human voice can replace the files in
  `assets/audio/vo/` (same names; then re-run `make_voice.py`'s timing step or edit `src/generated/voTiming.json`).
- **Music and effects**: original, synthesised from scratch by `scripts/make_music.py` (numpy; no samples, no
  licensed music). The bed builds to its peak in Scene 5 and resolves on the logo.
- `pip install kokoro-onnx soundfile numpy` for the audio scripts.

## Quality control done for this render

- Full render inspected frame by frame at key points of every scene (text readability, overlaps, crops, timing).
- `ffprobe`: 1920 × 1080, 30 fps, 2250 frames, 75.0 s, H.264 High / yuv420p, AAC 48 kHz stereo.
- Every fixed figure checked against the run (`npm run verify`); no credentials, tokens, internal hosts or
  personal data in any frame. The dashboard captures show run ids, package ids and SHA-256 hashes of the demo
  run only.
