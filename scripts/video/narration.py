#!/usr/bin/env python3
"""Time the narration: docs/video/narration/*.mp3 against the text in docs/video/script.md.

Writes docs/video/narration/narration.json: for each clip its text, length and an estimated
start and end for every word. The estimate matches the clip's pauses to the punctuation where
the speaking rate puts them, and spreads the words in between by length. That is close enough
for captions and for cueing the footage (a few tenths of a second); it is not forced
alignment. With --whisper (needs `pip install faster-whisper`, which downloads a small
Whisper model), the times come from Whisper's word timestamps instead, matched to the script;
that is what the committed file holds, and what the karaoke subtitles need. Run it again
after regenerating a clip:

    python3 scripts/video/narration.py --whisper
"""

from __future__ import annotations

import difflib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "docs/video/script.md"
NARRATION = ROOT / "docs/video/narration"

# Spoken form -> written form for captions: the narration spells QNX out for the voice.
WHISPER_MODEL = "base.en"
CAPTION_FORMS = [("Q-N-X eight", "QNX 8"), ("Q-N-X", "QNX")]


def clips_from_script(text: str) -> list[dict]:
    """One clip per narration block (`> ...`) or gauntlet table row, in script order."""
    clips, scene = [], ""
    for line in text.splitlines():
        if line.startswith("## "):
            scene = line[3:].split("·")[-1].strip()
        elif line.startswith("> "):
            clips.append({"scene": scene, "beat": None, "text": line[2:].strip()})
        elif line.startswith("| ") and not line.startswith(("| Beat", "|---")):
            cells = [c.strip() for c in line.strip("|").split("|")]
            clips.append({"scene": scene, "beat": cells[0], "text": cells[1]})
    return clips


def duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(out.stdout.strip())


def silences(path: Path) -> list[tuple[float, float]]:
    out = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(path),
            "-af",
            "silencedetect=noise=-38dB:d=0.18",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", out)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", out)]
    return list(zip(starts, ends + [duration(path)] * (len(starts) - len(ends)), strict=True))


def caption_form(text: str) -> str:
    for spoken, written in CAPTION_FORMS:
        text = text.replace(spoken, written)
    return text


def time_words(text: str, length: float, quiet: list[tuple[float, float]]) -> list[dict]:
    """Estimated [start, end] for each word, from the clip's pauses (see the module doc).

    Pauses are matched to punctuation (a comma, a full stop, "…") where the speaking rate
    says they should fall; between matched pauses, words share the speech time by length.
    """
    words = [w for w in text.split() if w != "…"]
    pause_after = set()  # word indexes followed by punctuation, so possibly a pause
    for i, w in enumerate(text.split()):
        k = len([x for x in text.split()[:i] if x != "…"]) - 1
        if w == "…" and k >= 0:
            pause_after.add(k)
        elif w != "…" and re.search(r"[,.;:?!…]$", w):
            pause_after.add(k + 1)
    weights = [len(w) + 1 for w in words]
    chars = [sum(weights[: i + 1]) for i in range(len(words))]  # chars up to and including word i
    total = chars[-1]
    first = quiet[0][1] if quiet and quiet[0][0] < 0.05 else 0.0
    last = quiet[-1][0] if quiet and quiet[-1][1] > length - 0.05 else length
    inner = [q for q in quiet if q[0] > first + 0.05 and q[1] < last - 0.05]
    speech = (last - first) - sum(b - a for a, b in inner)

    def speech_before(t: float) -> float:
        return (t - first) - sum(min(b, t) - a for a, b in inner if a < t)

    # Match pauses to punctuation, in order, where the expected position is close (DP).
    cands = sorted(i for i in pause_after if i < len(words) - 1)
    tol = 0.18 * total
    n, m = len(inner), len(cands)
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for qi in range(n - 1, -1, -1):
        x = speech_before(inner[qi][0]) / speech * total
        for ci in range(m - 1, -1, -1):
            d = abs(x - chars[cands[ci]])
            take = (
                (1.0 - d / tol + 0.5 * (inner[qi][1] - inner[qi][0])) + best[qi + 1][ci + 1]
                if d < tol
                else -1.0
            )
            best[qi][ci] = max(take, best[qi + 1][ci], best[qi][ci + 1])
    anchors = [(-1, first)]  # (last word index before the anchor, time)
    qi = ci = 0
    while qi < n and ci < m:
        x = speech_before(inner[qi][0]) / speech * total
        d = abs(x - chars[cands[ci]])
        take = (
            (1.0 - d / tol + 0.5 * (inner[qi][1] - inner[qi][0])) + best[qi + 1][ci + 1]
            if d < tol
            else -1.0
        )
        if d < tol and best[qi][ci] == take:
            anchors.append((cands[ci], inner[qi]))
            qi, ci = qi + 1, ci + 1
        elif best[qi][ci] == best[qi + 1][ci]:
            qi += 1
        else:
            ci += 1
    anchors.append((len(words) - 1, last))
    timed = []
    for (i0, a), (i1, b) in zip(anchors, anchors[1:], strict=False):
        t0 = a[1] if isinstance(a, tuple) else a  # speech resumes at the end of a pause
        t1 = b[0] if isinstance(b, tuple) else b  # and stops at the start of the next
        span = range(i0 + 1, i1 + 1)
        w_total = sum(weights[i] for i in span)
        t = t0
        for i in span:
            d = (t1 - t0) * weights[i] / w_total
            timed.append({"w": words[i], "start": round(t, 3), "end": round(t + d, 3)})
            t += d
    return timed


def norm(word: str) -> str:
    """A word as both the script and a transcript would spell it, for matching."""
    w = word.lower().replace("q-n-x", "qnx")
    return re.sub(r"[^a-z0-9]", "", w)


def whisper_words(path: Path, model: object) -> list[tuple[float, float, str]]:
    """Word timestamps from a local Whisper model (faster-whisper), decoded with ffmpeg."""
    import numpy as np  # only needed with --whisper

    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
        capture_output=True,
        check=True,
    ).stdout
    segments, _ = model.transcribe(
        np.frombuffer(raw, np.float32), word_timestamps=True, beam_size=5
    )
    return [(w.start, w.end, w.word.strip()) for s in segments for w in s.words]


def align(estimate: list[dict], heard: list[tuple[float, float, str]]) -> tuple[list[dict], int]:
    """The script's words with the transcript's times where the words match; words the
    transcript spelled differently ("25" for "twenty-five") keep the estimate, moved to fit
    between their matched neighbours."""
    a = [norm(w["w"]) for w in estimate]
    b = [norm(h[2]) for h in heard]
    out = [dict(w) for w in estimate]
    matched = [False] * len(out)
    for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            i, j = blk.a + k, blk.b + k
            out[i]["start"], out[i]["end"] = round(heard[j][0], 3), round(heard[j][1], 3)
            matched[i] = True
    # Unmatched runs: spread over the gap between the matched words around them.
    i = 0
    while i < len(out):
        if matched[i]:
            i += 1
            continue
        j = i
        while j < len(out) and not matched[j]:
            j += 1
        lo = out[i - 1]["end"] if i > 0 else estimate[i]["start"]
        hi = out[j]["start"] if j < len(out) else estimate[j - 1]["end"]
        weights = [len(out[k]["w"]) + 1 for k in range(i, j)]
        t = lo
        for k, wt in zip(range(i, j), weights, strict=True):
            d = (hi - lo) * wt / sum(weights)
            out[k]["start"], out[k]["end"] = round(t, 3), round(t + d, 3)
            t += d
        i = j
    return out, sum(matched)


def build(use_whisper: bool = False) -> dict:
    clips = clips_from_script(SCRIPT.read_text())
    files = sorted(NARRATION.glob("[0-9][0-9]-*.mp3"))
    if len(files) != len(clips):
        sys.exit(
            f"{len(clips)} narration blocks in {SCRIPT.name}, but {len(files)} clips in {NARRATION}"
        )
    model = None
    if use_whisper:
        from faster_whisper import WhisperModel  # optional: pip install faster-whisper

        model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    out = []
    for n, (clip, path) in enumerate(zip(clips, files, strict=True), 1):
        length = duration(path)
        words = time_words(clip["text"], length, silences(path))
        timing = "estimate"
        if model is not None:
            words, hits = align(words, whisper_words(path, model))
            timing = f"whisper ({hits} of {len(words)} words heard)"
        out.append(
            {
                "n": n,
                "file": path.name,
                **clip,
                "caption": caption_form(clip["text"]),
                "duration": round(length, 3),
                "timing": timing,
                "words": words,
            }
        )
    how = f"faster-whisper {WHISPER_MODEL} word timestamps" if model else "estimated from pauses"
    return {"voice": "ElevenLabs, eleven_multilingual_v2, voice Lily", "timing": how, "clips": out}


if __name__ == "__main__":
    data = build(use_whisper="--whisper" in sys.argv[1:])
    (NARRATION / "narration.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    for c in data["clips"]:
        print(f"{c['n']:2d} {c['duration']:5.1f} s  {c['timing']:28s}  {c['file']}")
