#!/usr/bin/env python3
"""Cut the recorded footage to the narration: the demo video and its YouTube captions.

    python3 scripts/video/assemble.py --out video

Reads what record.py wrote to --out (takes, captions, facts) and the narration in
docs/video/narration, and writes:

    hover-demo.mp4   1920×1080, 30 fps, H.264 + AAC
    hover-demo.srt   closed captions from the narration (QNX written, not spelled)
    edit.json        every cut: which take, from where, how fast

Footage plays at its real speed except where a part says "×N speed" on screen. Holds are
live: the recorder paused the gauntlet after each narrated step for as long as its beat.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan as P  # noqa: E402

SPEEDS = (2, 3, 4, 5, 6, 8, 10, 12, 16)
DIP = 0.25  # seconds of fade to the page colour on each side of a scene change


def run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"ffmpeg failed: {' '.join(cmd[:8])} …\n{r.stderr[-3000:]}")


class Take:
    def __init__(self, folder: Path) -> None:
        self.dir = folder
        self.data = json.loads((folder / "take.json").read_text())
        self.frames: list[tuple[float, str]] = [(t, f) for t, f in self.data["frames"]]
        self.marks: dict[str, float] = self.data.get("marks", {})
        if not self.frames:
            sys.exit(f"{folder}: no frames")

    def mark(self, name: str) -> float:
        if name not in self.marks:
            sys.exit(f"{self.dir.name}: no mark {name!r} (marks: {', '.join(self.marks)})")
        return self.marks[name]

    @property
    def end(self) -> float:
        return self.frames[-1][0]


class Edit:
    def __init__(self, out: Path, crf: int) -> None:
        self.out, self.crf = out, crf
        self.plan = P.Plan()
        # The frame around the dashboard and the scene dips take the recorded skin's page colour.
        rec = out / "recording.json"
        skin = json.loads(rec.read_text()).get("skin", "chart") if rec.exists() else "chart"
        self.bg = P.page_colour(skin)
        self.takes: dict[str, Take] = {}
        self.parts: list[dict] = []  # in video order
        self.badges: list[tuple[float, float, int]] = []
        (out / "parts").mkdir(exist_ok=True)

    def take(self, name: str) -> Take:
        if name not in self.takes:
            folder = self.out / "takes" / name
            if not (folder / "take.json").exists():
                sys.exit(f"missing take {name!r}: run record.py first (it writes {folder})")
            self.takes[name] = Take(folder)
        return self.takes[name]

    def part(
        self,
        beat: P.Beat,
        at: float,
        dur: float,
        take: str,
        src: float,
        speed: float = 1.0,
        until: float | None = None,
    ) -> None:
        """Footage of `take` from `src`, at `speed`, for `dur` seconds from `at` in the beat;
        with `until`, the frame on screen at that moment holds for the rest."""
        start = round(beat.start + at, 3)
        part = {
            "beat": beat.id,
            "start": start,
            "dur": round(dur, 3),
            "take": take,
            "src": round(src, 3),
            "speed": speed,
        }
        if until is not None:
            part["until"] = round(until, 3)
        self.parts.append(part)
        if speed > 1:
            self.badges.append((start, start + dur, int(speed)))

    def fit(
        self, beat: P.Beat, at: float, dur: float, take: str, a: float, b: float, head: float = 0.0
    ) -> None:
        """Footage from a to b into dur seconds: real speed if it fits (starting earlier if
        there is room), else `head` seconds at real speed and the rest at a whole speed-up."""
        if b - a <= dur:
            self.part(beat, at, dur, take, max(0.0, b - dur))
            return
        if head:
            self.part(beat, at, head, take, a)
        rest = dur - head
        k = next((s for s in SPEEDS if (b - a - head) / s <= rest), SPEEDS[-1])
        self.part(beat, at + head, rest, take, max(0.0, b - k * rest), k)

    # ----- the edit, beat by beat ----------------------------------------------------------

    def build(self) -> None:
        p = self.plan
        # No failover: calm flight, then the demo from just after its reset; the primary
        # freezes as the narration says "It falls".
        b = p.beat("baseline")
        base = self.take("baseline")
        freeze = base.mark("freeze_primary")
        cue = p.at("baseline", "It") - 0.25
        run_from = max(base.marks.get("reset_done", freeze - 2.5) + 0.15, freeze - 2.5)
        cut = cue - (freeze - run_from)
        # Calm flight from where the recorder started the beat (its highlights are timed to it).
        calm = base.marks.get("calm_from", base.mark("run") - 0.4 - cut)
        if calm + cut > base.mark("run") - 0.2:
            sys.exit("baseline: the calm flight runs into the demo; record it again")
        if calm < 0:
            sys.exit("baseline: not enough calm flight before the run; record it again")
        self.part(b, 0.0, cut, "baseline", calm)
        # The demo resets the drone soon after the crash: hold the crash until the beat ends.
        self.part(
            b,
            cut,
            b.dur - cut,
            "baseline",
            run_from,
            until=base.marks.get("reset_after", base.end) - 0.05,
        )

        # The idea: the title card, then the explainer diagram (cued by the narration).
        b = p.beat("idea")
        for name, x, y in P.idea_parts(p):
            self.part(b, x, y - x, f"card_{name}", 0.0)

        b = p.beat("terminal")
        self.part(b, 0.0, b.dur, "card_terminal", 0.0)

        # The gauntlet: the click and the start, sped up if the reset is long.
        g = self.take("gauntlet")
        b = p.beat("g_start")
        self.fit(b, 0.0, b.dur, "gauntlet", 0.3, g.mark("s2") - 0.4, head=3.0)
        for step in (2, 3):
            b = p.beat(P.NARRATED_STEPS[step])
            self.step(b, g, step)
        b = p.beat("g_steps4to6")
        self.fit(b, 0.0, b.dur, "gauntlet", g.mark("r3"), g.mark("s7") - 0.4)
        for step in (7, 8, 9):
            b = p.beat(P.NARRATED_STEPS[step])
            self.step(b, g, step)
        b = p.beat("g_end")
        fast = b.lead - 0.3
        self.fit(b, 0.0, fast, "gauntlet", g.mark("r9") - 0.2, g.mark("end") + 0.3)
        self.part(b, fast, b.dur - fast, "gauntlet", g.mark("end") + 0.3)

        # Why QNX: inside one node, then the check-in code.
        b = p.beat("why")
        for name, x, y in P.why_parts(p):
            self.part(b, x, y - x, f"card_{name}", 0.0)
        b = p.beat("results")
        self.part(b, 0.0, b.dur, "card_results", 0.0)
        self.parts.sort(key=lambda part: part["start"])
        # A short dip to the page colour where one take gives way to another (a scene change),
        # and at the very start and end; continuous footage (the gauntlet's beats) runs on.
        for prev, part in zip([None, *self.parts], self.parts, strict=False):
            if prev is None or prev["take"] != part["take"]:
                part["fade_in"] = True
                if prev is not None:
                    prev["fade_out"] = True
        self.parts[-1]["fade_out"] = True

    def step(self, b: P.Beat, g: Take, step: int) -> None:
        src = g.mark(f"s{step}") - P.STEP_LEAD_IN
        resumed = g.marks.get(f"r{step}", g.end)
        if src + b.dur > resumed:
            print(
                f"warning: step {step} resumed {src + b.dur - resumed:.1f} s before its beat ended",
                file=sys.stderr,
            )
        self.part(b, 0.0, b.dur, "gauntlet", src)

    # ----- rendering -----------------------------------------------------------------------

    def concat_list(self, i: int, part: dict, take_name: str, tag: str) -> Path:
        """The frames of a part as an ffmpeg concat list: the frame on screen at its start,
        then every frame until its end (or `until`), each shown until the next; the last one
        holds."""
        take = self.take(take_name)
        a, speed, dur = part["src"], part["speed"], part["dur"]
        b = min(a + dur * speed, part.get("until", math.inf))
        frames = take.frames
        first = max([k for k, (t, _) in enumerate(frames) if t <= a] or [0])
        chosen = [(max(a, frames[first][0]), frames[first][1])] + [
            (t, f) for t, f in frames[first + 1 :] if t < b
        ]
        lines = []
        for k, (t, f) in enumerate(chosen):
            t_next = chosen[k + 1][0] if k + 1 < len(chosen) else a + dur * speed
            lines += [
                f"file '{(take.dir / f).as_posix()}'",
                f"duration {max(0.001, (t_next - t) / speed):.4f}",
            ]
        lines.append(f"file '{(take.dir / chosen[-1][1]).as_posix()}'")
        lst = self.out / "parts" / f"part{i:02d}{tag}.txt"
        lst.write_text("\n".join(lines) + "\n")
        return lst

    def dips(self, part: dict) -> str:
        """Fade filters for a scene change: from and to the page colour, DIP seconds each."""
        colour = "0x" + self.bg.lstrip("#")
        out = ""
        if part.get("fade_in"):
            out += f",fade=t=in:st=0:d={DIP}:color={colour}"
        if part.get("fade_out"):
            out += f",fade=t=out:st={max(0.0, part['dur'] - DIP):.3f}:d={DIP}:color={colour}"
        return out

    def render_part(self, i: int, part: dict) -> Path:
        """One part as video. Dashboard takes with a drone view (record.py) are laid out as
        the dashboard (top left, 80%) beside the drone (right strip), above the subtitle band;
        cards fill the frame."""
        dur = part["dur"]
        mp4 = self.out / "parts" / f"part{i:02d}.mp4"
        hold = "tpad=stop_mode=clone:stop_duration=2"
        inputs = [
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(self.concat_list(i, part, part["take"], "m")),
        ]
        drone = f"drone_{part['take']}"
        if (self.out / "takes" / drone / "take.json").exists():
            inputs += [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(self.concat_list(i, part, drone, "d")),
            ]
            graph = (
                f"[0:v]fps={P.FPS},scale={P.DASH_W}:{P.HEIGHT_DASH}:flags=lanczos,{hold}[m];"
                f"[1:v]fps={P.FPS},scale={P.DRONE_W}:{P.HEIGHT_DASH}:flags=lanczos,{hold}[d];"
                f"color=c={self.bg}:s={P.WIDTH}x{P.HEIGHT}:r={P.FPS}[bg];"
                f"[bg][m]overlay=0:0:shortest=1[x];[x][d]overlay={P.DASH_W}:0:shortest=1"
                f"{self.dips(part)},format=yuv420p[v]"
            )
        else:
            size = f"{P.WIDTH}:{P.HEIGHT}"
            graph = (
                f"[0:v]fps={P.FPS},scale={size}:flags=lanczos,{hold}"
                f"{self.dips(part)},format=yuv420p[v]"
            )
        run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                *inputs,
                "-filter_complex",
                graph,
                "-map",
                "[v]",
                "-t",
                f"{dur:.3f}",
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                str(self.crf),
                "-r",
                str(P.FPS),
                str(mp4),
            ]
        )
        return mp4

    def render(self) -> Path:
        files = [self.render_part(i, part) for i, part in enumerate(self.parts, 1)]
        lst = self.out / "parts" / "video.txt"
        lst.write_text("".join(f"file '{f.as_posix()}'\n" for f in files))
        raw = self.out / "parts" / "video.mp4"
        run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(lst),
                "-c",
                "copy",
                str(raw),
            ]
        )
        return raw

    def overlays(self) -> list[tuple[str, int, int, float, float]]:
        """(png, x, y, from, to) in video time: captions, speed badges, the preview label."""
        info = json.loads((self.out / "captions" / "captions.json").read_text())
        out = []
        for c in info["captions"]:
            beat = self.plan.beat(c["beat"])
            out.append((c["file"], c["x"], c["y"], beat.start + c["from"], beat.start + c["to"]))
        for a, b, k in self.badges:
            badge = info["speed"][str(k)]
            out.append((badge["file"], badge["x"], badge["y"], a, b))
        rec = json.loads((self.out / "recording.json").read_text())
        if rec.get("preview"):
            label = info["preview"]
            out.append((label["file"], label["x"], label["y"], 0.0, self.plan.total))
        return out

    def audio_inputs(self) -> list[tuple[Path, float]]:
        return [
            (P.NARRATION / self.plan.clips[b.clip]["file"], b.start + b.lead)
            for b in self.plan.beats
            if b.clip
        ]

    def karaoke(self) -> tuple[Path, int, int]:
        """The subtitles as one transparent video: each word's PNG for as long as it is said."""
        info = json.loads((self.out / "captions" / "captions.json").read_text())["karaoke"]
        blank = (self.out / info["blank"]).as_posix()
        lines, t = [], 0.0

        def show(path: str, d: float) -> None:
            lines.extend([f"file '{path}'", f"duration {max(0.001, d):.4f}"])

        for f in sorted(info["frames"], key=lambda f: f["start"]):
            if f["start"] > t + 0.001:
                show(blank, f["start"] - t)
            start = max(t, f["start"])
            show((self.out / f["file"]).as_posix(), f["end"] - start)
            t = max(t, f["end"])
        show(blank, self.plan.total - t + 1.0)
        lines.append(f"file '{blank}'")
        lst = self.out / "parts" / "karaoke.txt"
        lst.write_text("\n".join(lines) + "\n")
        mov = self.out / "parts" / "karaoke.mov"
        run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(lst),
                "-vf",
                f"fps={P.FPS},format=argb",
                "-t",
                f"{self.plan.total:.3f}",
                "-c:v",
                "qtrle",
                str(mov),
            ]
        )
        return mov, info["x"], info["y"]

    def finish(self, raw: Path) -> Path:
        overlays = self.overlays()
        clips = self.audio_inputs()
        kmov, kx, ky = self.karaoke()
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(raw)]
        for png, *_ in overlays:
            cmd += ["-loop", "1", "-framerate", str(P.FPS), "-i", str(self.out / png)]
        cmd += ["-i", str(kmov)]
        for mp3, _ in clips:
            cmd += ["-i", str(mp3)]
        graph, last = [], "[0:v]"
        for i, (_, x, y, a, b) in enumerate(overlays, 1):
            fade = 0.25
            graph.append(
                f"[{i}:v]format=rgba,trim=duration={b + fade:.3f},"
                f"fade=t=in:st={a:.3f}:d={fade}:alpha=1,"
                f"fade=t=out:st={b - fade:.3f}:d={fade}:alpha=1[o{i}]"
            )
            graph.append(
                f"{last}[o{i}]overlay=x={x}:y={y}:enable='between(t,{a:.3f},{b:.3f})':eof_action=pass[v{i}]"
            )
            last = f"[v{i}]"
        k = 1 + len(overlays)  # the karaoke subtitles, over everything else
        graph.append(f"[{k}:v]format=rgba[kar]")
        graph.append(f"{last}[kar]overlay=x={kx}:y={ky}:eof_action=pass[vk]")
        last = "[vk]"
        n0 = k + 1
        for j, (_, at) in enumerate(clips):
            ms = int(round(at * 1000))
            graph.append(f"[{n0 + j}:a]aresample=48000,adelay={ms}|{ms}[a{j}]")
        graph.append(
            "".join(f"[a{j}]" for j in range(len(clips)))
            # Levelled to the loudness YouTube plays at, so the voice is neither quiet nor loud.
            + f"amix=inputs={len(clips)}:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=11,"
            + "aresample=48000,apad[aud]"
        )
        final = self.out / "hover-demo.mp4"
        cmd += [
            "-filter_complex",
            ";".join(graph),
            "-map",
            last,
            "-map",
            "[aud]",
            "-t",
            f"{self.plan.total:.3f}",
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            str(self.crf + 2),
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(P.FPS),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            str(final),
        ]
        run(cmd)
        return final

    # ----- closed captions -----------------------------------------------------------------

    def srt(self) -> Path:
        cues = [
            (ph["start"], ph["end"], " ".join(w["text"] for w in ph["words"]))
            for ph in P.phrases(self.plan)
        ]
        path = self.out / "hover-demo.srt"
        path.write_text(
            "".join(
                f"{i}\n{ts(a)} --> {ts(z)}\n{text}\n\n" for i, (a, z, text) in enumerate(cues, 1)
            )
        )
        return path


def ts(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def main() -> None:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--out", default="video", help="record.py's output folder (default %(default)s)"
    )
    ap.add_argument(
        "--crf",
        type=int,
        default=16,
        help="x264 quality for the parts; the final pass uses crf+2 (default %(default)s)",
    )
    args = ap.parse_args()
    # Absolute: ffmpeg reads the paths in a concat list relative to the list's own folder.
    out = Path(args.out).resolve()
    edit = Edit(out, args.crf)
    edit.build()
    (out / "edit.json").write_text(
        json.dumps({"total": edit.plan.total, "parts": edit.parts}, indent=1) + "\n"
    )
    raw = edit.render()
    final = edit.finish(raw)
    srt = edit.srt()
    dur = float(
        subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "csv=p=0",
                str(final),
            ],
            capture_output=True,
            text=True,
        ).stdout
        or 0
    )
    print(f"{final} ({dur:.1f} s, {math.ceil(final.stat().st_size / 1e6)} MB)\n{srt}")


if __name__ == "__main__":
    main()
