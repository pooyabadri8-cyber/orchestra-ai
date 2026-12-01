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
| 05 Publication | 0:45–1:02 | Dashboard captures of the same run before approval ("Awaiting approval") and after the real `approve` command ("Approved · In outbox"); the 11 files the publisher wrote |
| 06 Close | 1:02–1:15 | Benefits, proposal card, logo |

`scripts/verify_claims.py` checks every figure that is written as fixed text in a scene against the run data;
all other figures are computed from the data at render time.

### Where the video departs from the brief, and why

The brief asked to show **two operating modes: "Full autopilot" (no routine human intervention) and "Optional human
approval"**. The code does not have a mode that publishes without a person: the publisher refuses any post without
an approval bound to its exact content hash (`orchestra/publishing/publisher.py`, guarantee 1), and scheduled and
calendar runs "still wait for approval" (`orchestra/control/service.py`). So the video shows what exists:

- **Autopilot**: a daily schedule and the approved content calendar start the team by themselves; data → analysis
  → writing → checks → design → packaging run end to end; the publisher sends, retries and never posts twice.
- **Human in control**: one approval per post and channel releases it, bound to the exact content; an edit voids
  it; decided from a phone (Telegram or Bale control bot) or the command line.

The narration and the Scene 5 headline were adjusted to match ("One human approval … releases it, and the
publisher delivers it automatically"; "From creation to publication." instead of "Fully automated."). If an
approval-free mode is added to the product, change the `ModeCard` text in `Scene05Publication.tsx` and line `s5` in
`narration/script.json`.

**Publishing is a dry run.** In the CoinMENA demo nothing is sent to a live channel: approved posts are written to
`outbox/` exactly as they would be sent. Scene 5 says so on screen. The Telegram and Bale adapters exist but have not
yet been tested on a real channel; Instagram needs a Business account and a token.

Other notes:
- The analysts, writer, editor, compliance officer and designer in this demo run are code agents (the writer is a
  template writer that needs no model key). The narration therefore says "specialized agents", not "AI agents".
- The outputs carry "CoinMENA Research" because they were made as a proposal demo for CoinMENA; the video says on
  screen that they are not an official CoinMENA publication. No CoinMENA logo is used.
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

`scripts/capture_run.sh` runs the real pipeline into `.capture/run` (the committed `demo/coinmena` is not touched),
screenshots the dashboard (`scripts/capture-dashboard.mjs`, Playwright), approves through the real CLI,
screenshots again, rasterises the PDFs, copies the visuals and writes `assets/data/market.json`. The Python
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
