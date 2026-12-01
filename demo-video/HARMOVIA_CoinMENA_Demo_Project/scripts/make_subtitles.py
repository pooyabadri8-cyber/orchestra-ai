"""subtitles.srt and voiceover_script.txt from the measured narration (src/generated/voTiming.json).

Each line is split at punctuation into cues of at most ~84 characters (two lines of ~42); a cue's time is its
share of the line's real audio duration, weighted by characters, which follows Kokoro's even pacing closely.
"""
import json
import re
import textwrap
from pathlib import Path

PROJ = Path(__file__).resolve().parents[1]
OUT = PROJ.parent
timing = json.loads((PROJ / "src/generated/voTiming.json").read_text(encoding="utf-8"))
script = json.loads((PROJ / "narration/script.json").read_text(encoding="utf-8"))


def ts(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def chunks(text, limit=84):
    parts = re.split(r"(?<=[.,:?!])\s+", text)
    out, cur = [], ""
    for p in parts:
        if cur and len(cur) + 1 + len(p) > limit:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur} {p}".strip()
    if cur:
        out.append(cur)
    return out


cues = []
for line in timing:
    cs = chunks(line["text"])
    total = sum(len(c) for c in cs)
    t = line["start"]
    for c in cs:
        d = line["duration"] * len(c) / total
        cues.append((t, t + d, c))
        t += d
srt = []
for i, (a, b, c) in enumerate(cues, 1):
    srt.append(f"{i}\n{ts(a)} --> {ts(b - 0.04)}\n" + "\n".join(textwrap.wrap(c, 44, break_on_hyphens=False)) + "\n")
(OUT / "subtitles.srt").write_text("\n".join(srt), encoding="utf-8")

scenes = {"s1": "00:00-00:07", "s2": "00:07-00:17", "s3": "00:17-00:30", "s4": "00:30-00:45", "s5": "00:45-01:02", "s6": "01:02-01:15"}
txt = [
    "HARMOVIA AI — CoinMENA product demo",
    "English narration · 75 seconds · 1920x1080 · 30 fps",
    f"Voice: Kokoro-82M (open-weight, Apache-2.0), voice '{script['voice']}', speed {script['speed']}, generated locally.",
    "Timestamps are the measured start and end of each line in the final mix.",
    "",
]
for line in timing:
    end = line["start"] + line["duration"]
    txt.append(f"[{ts(line['start'])[3:8]} – {ts(end)[3:8]}]  SCENE {line['scene'].upper()}  (scene {scenes[line['id']]})")
    txt.append(line["text"])
    txt.append("")
words = sum(len(l["text"].split()) for l in timing)
txt.append(f"{words} words · {sum(l['duration'] for l in timing):.1f} s of speech")
(OUT / "voiceover_script.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
print(len(cues), "cues;", words, "words")
