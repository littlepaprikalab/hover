#!/usr/bin/env python3
"""Generate the narration clips from docs/video/script.md with ElevenLabs.

    ELEVENLABS_API_KEY=... python3 scripts/video/voice.py [clip numbers...]
    python3 scripts/video/voice.py --tighten [clip numbers...]

One MP3 per narration block or table row, in script order, into docs/video/narration/
(NN-<scene>[-<beat>].mp3). Without numbers it regenerates every clip; with them, only those
(1-based). Each clip's pauses are then tightened: any pause longer than PAUSE_MAX is cut down
to it, except the "…" pause, which keeps up to ELLIPSIS_MAX. --tighten does only that, on the
existing clips. Then run narration.py --whisper to time the words again. The key comes from
the environment only; it is never written anywhere.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from narration import NARRATION, SCRIPT, clips_from_script, silences  # noqa: E402

VOICE_ID = "pFZP5JQG7iQjIQuC4Bku"  # Lily (British, female)
MODEL = "eleven_multilingual_v2"
SETTINGS = {"stability": 0.5, "similarity_boost": 0.75}
PAUSE_MAX = 0.45  # seconds: a longer pause inside a clip is cut down to this
ELLIPSIS_MAX = 0.85  # the "…" pause, a beat for the picture, keeps up to this


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def tighten(path: Path, text: str) -> None:
    """Cut long pauses down, keeping each pause's start and end (breaths sound natural)."""
    quiet = [(a, b) for a, b in silences(path) if a > 0.05]
    longest = max(quiet, key=lambda q: q[1] - q[0], default=None)
    cuts = []
    for a, b in quiet:
        keep = ELLIPSIS_MAX if "…" in text and (a, b) == longest else PAUSE_MAX
        if b - a > keep:
            cuts.append((a + keep / 2, b - keep / 2))
    if not cuts:
        return
    edges = [0.0] + [x for c in cuts for x in c] + [None]
    parts = list(zip(edges[::2], edges[1::2], strict=True))
    graph = ";".join(
        f"[0:a]atrim=start={a:.3f}"
        + (f":end={b:.3f}" if b is not None else "")
        + f",asetpts=PTS-STARTPTS[p{i}]"
        for i, (a, b) in enumerate(parts)
    )
    graph += (
        ";" + "".join(f"[p{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[out]"
    )
    tmp = path.with_suffix(".tmp.mp3")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(path),
            "-filter_complex",
            graph,
            "-map",
            "[out]",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(tmp),
        ],
        check=True,
    )
    tmp.replace(path)


def main() -> None:
    args = sys.argv[1:]
    only_tighten = "--tighten" in args
    only = {int(a) for a in args if a.isdigit()}
    clips = clips_from_script(SCRIPT.read_text())
    if only_tighten:
        for n, clip in enumerate(clips, 1):
            if not only or n in only:
                (path,) = NARRATION.glob(f"{n:02d}-*.mp3")
                tighten(path, clip["text"])
                print(path.name)
        return
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        sys.exit("Set ELEVENLABS_API_KEY.")
    for n, clip in enumerate(clips, 1):
        if only and n not in only:
            continue
        name = f"{n:02d}-{slug(clip['scene'])}" + (f"-{slug(clip['beat'])}" if clip["beat"] else "")
        for old in NARRATION.glob(f"{n:02d}-*.mp3"):
            old.unlink()
        req = urllib.request.Request(
            f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}?output_format=mp3_44100_128",
            data=json.dumps(
                {"text": clip["text"], "model_id": MODEL, "voice_settings": SETTINGS}
            ).encode(),
            headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
        )
        with urllib.request.urlopen(req, timeout=120) as r:
            (NARRATION / f"{name}.mp3").write_bytes(r.read())
        tighten(NARRATION / f"{name}.mp3", clip["text"])
        print(f"{name}.mp3")


if __name__ == "__main__":
    main()
