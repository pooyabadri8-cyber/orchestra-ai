"""Narration with Kokoro-82M (open-weight, Apache-2.0), run locally: no paid API, no credentials.

Model files (not committed, ~350 MB): set KOKORO_DIR to a folder with kokoro-v1.0.onnx and voices-v1.0.bin from
https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0
Writes ../assets/audio/vo/<id>.wav and src/generated/voTiming.json (durations the composition and subtitles use).
"""
import json, os
from pathlib import Path
import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

HERE = Path(__file__).resolve().parent
PROJ = HERE.parent
script = json.loads((PROJ / "narration/script.json").read_text(encoding="utf-8"))
kdir = Path(os.environ.get("KOKORO_DIR", PROJ / ".kokoro"))
k = Kokoro(str(kdir / "kokoro-v1.0.onnx"), str(kdir / "voices-v1.0.bin"))
out = PROJ.parent / "assets/audio/vo"
out.mkdir(parents=True, exist_ok=True)
timing = []
for line in script["lines"]:
    samples, sr = k.create(line["text"].replace("HARMOVIA", "Harmovia"), voice=script["voice"], speed=script["speed"], lang="en-us")
    # trim silence at both ends, then a short fade
    idx = np.where(np.abs(samples) > 0.01)[0]
    samples = samples[max(idx[0] - int(0.03 * sr), 0): idx[-1] + int(0.12 * sr)]
    fade = int(0.02 * sr)
    samples[:fade] *= np.linspace(0, 1, fade); samples[-fade:] *= np.linspace(1, 0, fade)
    samples = samples / max(np.abs(samples).max(), 1e-6) * 0.89
    sf.write(out / f"{line['id']}.wav", samples, sr, subtype="PCM_16")
    dur = len(samples) / sr
    timing.append({**{k2: line[k2] for k2 in ("id", "scene", "start", "text")}, "duration": round(dur, 3)})
    print(f"{line['id']}: {dur:.2f}s  ends {line['start'] + dur:.2f}s")
gen = PROJ / "src/generated"; gen.mkdir(parents=True, exist_ok=True)
(gen / "voTiming.json").write_text(json.dumps(timing, indent=1), encoding="utf-8")
