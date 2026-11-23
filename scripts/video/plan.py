"""The demo video's edit (docs/video/script.md): beats, narration timing, captions.

Shared by record.py (which times its clicks and pauses to the narration) and assemble.py
(which cuts the footage to it). A beat is one narration clip plus the footage under it; times
inside a beat are seconds from the beat's start.
"""

from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NARRATION = ROOT / "docs/video/narration"
CARDS = Path(__file__).resolve().parent / "cards"
FPS = 30
WIDTH, HEIGHT = 1920, 1080
LEAD = 0.5  # the narration starts this long into its beat
TAIL = 0.7  # and the beat runs on this long after it ends

# Gauntlet steps the narration stops on: the recorder pauses the run after each of them
# (the dashboard's "pause after step") for as long as its beat lasts, so the footage under
# the narration is live, not a freeze frame.
NARRATED_STEPS = {2: "g_step2", 3: "g_step3", 7: "g_step7", 8: "g_step8", 9: "g_step9"}
# Where the gauntlet page is scrolled while each step runs: the top (headline, system,
# flight, progress) or the step's own row (with the handover close-up beside it).
STEP_VIEW = {
    1: "top",
    2: "top",
    3: "top",
    4: "top",
    5: "step",
    6: "step",
    7: "step",
    8: "step",
    9: "top",
    10: "top",
}


@dataclass
class Beat:
    id: str
    clip: int | None  # narration clip number, or None for a short bridge without narration
    min_s: float = 0.0
    lead: float = LEAD
    start: float = 0.0  # in the video, filled in by Plan
    dur: float = 0.0


def _beats() -> list[Beat]:
    return [
        Beat("baseline", 1),
        Beat("idea", 2),
        Beat("terminal", 3),
        Beat("g_start", 4),
        Beat("g_step2", 5),
        Beat("g_step3", 6),
        Beat("g_steps4to6", None, min_s=3.0),
        Beat("g_step7", 7),
        Beat("g_step8", 8),
        Beat("g_step9", 9),
        Beat("g_end", 10, min_s=4.6, lead=1.9),
        Beat("why", 11),
        Beat("results", 12, min_s=21.0),
    ]


def bare(word: str) -> str:
    return re.sub(r"[^\w'-]", "", word)  # case kept: "A" (node A) is not "a"


class Plan:
    def __init__(self, narration: dict | None = None) -> None:
        if narration is None:
            narration = json.loads((NARRATION / "narration.json").read_text())
        self.clips = {c["n"]: c for c in narration["clips"]}
        self.beats = _beats()
        t = 0.0
        for b in self.beats:
            spoken = self.clips[b.clip]["duration"] if b.clip else 0.0
            b.start = round(t, 3)
            b.dur = round(max(b.min_s, b.lead + spoken + TAIL if b.clip else 0.0), 3)
            t += b.dur
        self.total = round(t, 3)

    def beat(self, beat_id: str) -> Beat:
        return next(b for b in self.beats if b.id == beat_id)

    def at(self, beat_id: str, word: str, nth: int = 1, edge: str = "start") -> float:
        """When a word of a beat's narration is spoken, in seconds from the beat's start."""
        b = self.beat(beat_id)
        hits = [w for w in self.clips[b.clip]["words"] if bare(w["w"]) == bare(word)]
        if len(hits) < nth:
            raise KeyError(f"{word!r} (#{nth}) is not in the narration of {beat_id}")
        return round(b.lead + hits[nth - 1][edge], 3)


# ----- what the recorder does, in beat time -----------------------------------------------


def idea_parts(p: Plan) -> list[tuple[str, float, float]]:
    """The idea beat: the title card, then the system row, then the recovery ladder."""
    t1 = p.at("idea", "applications.", edge="end") + 0.35
    t2 = p.at("idea", "A") - 0.25
    return [("title", 0.0, t1), ("system", t1, t2), ("ladder", t2, p.beat("idea").dur)]


LADDER_WORDS = [("log", "L0"), ("restart", "L1"), ("hand", "L2"), ("let", "L3")]


def ladder_clicks(p: Plan) -> list[tuple[float, str]]:
    """Picks on the Console's scenario list, one per rung, as the narration names it."""
    return [(p.at("idea", w) - 0.15, tag) for w, tag in LADDER_WORDS]


def terminal_schedule(p: Plan, commands: list[dict]) -> list[dict]:
    """Type each command and print its output, the second as the narration reaches it."""
    t2 = max(2.2, p.at("terminal", "separate") - 2.2)
    return [
        {"t": 0.35, "op": "type", "text": commands[0]["cmd"], "cps": 22},
        {"t": 1.35, "op": "print", "lines": commands[0]["out"]},
        {"t": t2, "op": "type", "text": commands[1]["cmd"], "cps": 34},
        {"t": p.at("terminal", "separate") + 0.1, "op": "print", "lines": commands[1]["out"]},
    ]


def code_schedule(p: Plan) -> list[dict]:
    """Show the QNX calls behind each claim of the "Why QNX" narration."""
    return [
        {"t": 0.0, "op": "show", "set": 0},
        {
            "t": p.at("why", "every"),
            "op": "mark",
            "names": ["name_attach", "MsgReceive", "MsgSendPulse", "MsgSend"],
        },
        {"t": p.at("why", "When") - 0.3, "op": "show", "set": 1},
        {"t": p.at("why", "restart"), "op": "line", "pane": 0, "match": "pid_of[p] = spawn("},
        {
            "t": p.at("why", "milliseconds,"),
            "op": "line",
            "pane": 1,
            "match": "posix_spawn(&pid, path, NULL, &attr",
        },
        {"t": p.at("why", "Check-ins") - 0.3, "op": "show", "set": 2},
        {"t": p.at("why", "pulses,"), "op": "line", "pane": 0, "match": "fo_conn_pulse(health"},
        {"t": p.at("why", "pulses,") + 0.6, "op": "line", "pane": 1, "match": "MsgSendPulse("},
    ]


def results_schedule(p: Plan) -> list[dict]:
    return [
        {"t": 0.0, "op": "show", "card": "results"},
        {"t": p.at("results", "test"), "op": "focus", "tile": "suite"},
        {"t": p.at("results", "gauntlet"), "op": "focus", "tile": "gauntlet"},
        {"t": p.at("results", "Every"), "op": "focus", "tile": "takeover"},
        {"t": p.at("results", "code,"), "op": "focus", "tile": "repo"},
        {"t": p.at("results", "Hover:") - 0.4, "op": "show", "card": "closing"},
    ]


def gauntlet_holds(p: Plan) -> dict[int, float]:
    """How long after a narrated step starts the run stays paused: its beat, plus a margin."""
    return {step: p.beat(beat).dur + 1.5 for step, beat in NARRATED_STEPS.items()}


# ----- captions burned into the picture ----------------------------------------------------


def captions(p: Plan, facts: dict) -> list[tuple[str, float, float, str]]:
    """(beat, from, to, text): the script's on-screen captions, with this take's numbers."""

    def num(key: str, fmt: str, fallback: str) -> str:
        v = facts.get(key)
        return fmt.format(v) if v is not None else fallback

    end = lambda b: p.beat(b).dur - 0.15  # noqa: E731
    return [
        (
            "baseline",
            p.at("baseline", "Watch") - 0.2,
            p.at("baseline", "hits") - 0.3,
            "No failover: both computers frozen",
        ),
        (
            "baseline",
            p.at("baseline", "hits") - 0.2,
            end("baseline"),
            num(
                "ground_s",
                "Ground hit {:.1f} s after the primary froze",
                "The drone hits the ground",
            ),
        ),
        (
            "idea",
            p.at("idea", "Two") - 0.1,
            p.at("idea", "A") - 0.35,
            "Two QNX computers · one in command, one on standby",
        ),
        (
            "idea",
            p.at("idea", "A") - 0.1,
            end("idea"),
            "Recovery ladder: log → restart → hand over → take over",
        ),
        (
            "terminal",
            0.6,
            end("terminal"),
            num(
                "qnx_version",
                "QNX {} in QEMU · separate processes, real-time priorities",
                "QNX in QEMU · separate processes, real-time priorities",
            ),
        ),
        ("g_start", 0.6, end("g_start"), "The gauntlet: 10 faults, one flight, no resets"),
        (
            "g_step2",
            p.at("g_step2", "Health") - 0.2,
            end("g_step2"),
            num(
                "restart_ms",
                "Step 2 · task hangs → restarted, back in {:.0f} ms",
                "Step 2 · task hangs → restarted",
            ),
        ),
        (
            "g_step3",
            p.at("g_step3", "Node") - 0.2,
            end("g_step3"),
            "Step 3 · crash loop → planned handover A → B",
        ),
        (
            "g_steps4to6",
            0.1,
            end("g_steps4to6"),
            "Steps 4–6 · recover A, freeze the standby, recover A",
        ),
        (
            "g_step7",
            p.at("g_step7", "Node", 2) - 0.2,
            end("g_step7"),
            num(
                "takeover_ms",
                "Step 7 · B frozen → A takes over in {:.0f} ms",
                "Step 7 · B frozen → A takes over",
            ),
        ),
        (
            "g_step8",
            p.at("g_step8", "The") - 0.2,
            end("g_step8"),
            "Step 8 · stale primary → rejected, stands down",
        ),
        (
            "g_step9",
            p.at("g_step9", "Node") - 0.2,
            end("g_step9"),
            "Step 9 · link cut → no takeover, no split brain",
        ),
        ("g_end", 0.3, end("g_end"), num("gauntlet_passed", "{} / 10 passed", "Gauntlet finished")),
        (
            "why",
            p.at("why", "When") - 0.2,
            p.at("why", "Check-ins") - 0.35,
            "Restart a task, not the computer",
        ),
        (
            "why",
            p.at("why", "Check-ins") - 0.1,
            end("why"),
            "Native QNX message passing and pulses",
        ),
    ]


# ----- subtitles: the narration in phrases, word by word -----------------------------------

PHRASE_MAX = 60  # characters: one line at the subtitle size
SOFT_BREAKS = {"and", "but", "so", "or", "in", "without", "when", "that"}  # fine to start a line


def written(spoken: list[str]) -> list[str]:
    """Words as subtitles show them: the narration spells "Q-N-X eight" for the voice."""
    out = []
    for i, w in enumerate(spoken):
        t = w.replace("Q-N-X", "QNX")
        if bare(w) == "eight" and i > 0 and "Q-N-X" in spoken[i - 1]:
            t = w.replace("eight", "8")
        out.append(t)
    return out


def _lines(sentence: list[dict]) -> list[list[dict]]:
    """A sentence as one line if it fits, else as few lines as fit, broken where the lines
    come out even, preferring breaks after a comma or colon."""
    texts = [w["text"] for w in sentence]
    n = len(texts)

    def length(i: int, j: int) -> int:
        return len(" ".join(texts[i:j]))

    def brk(c: int) -> int:  # the cost of breaking before word c
        if texts[c - 1][-1] in ",;:":
            return 0
        return 250 if bare(texts[c]).lower() in SOFT_BREAKS else 1000

    best: tuple[float, list[int]] | None = None
    for k in range(1, 4):
        for cuts in itertools.combinations(range(1, n), k - 1):
            edges = [0, *cuts, n]
            lens = [length(a, b) for a, b in zip(edges, edges[1:], strict=False)]
            if max(lens) > PHRASE_MAX:
                continue
            mean = sum(lens) / k
            cost = sum((x - mean) ** 2 for x in lens) + sum(brk(c) for c in cuts) + 150 * (k - 1)
            if best is None or cost < best[0]:
                best = (cost, edges)
    edges = best[1] if best else [0, n]
    return [sentence[a:b] for a, b in zip(edges, edges[1:], strict=False)]


def phrases(p: Plan) -> list[dict]:
    """The narration in subtitle-sized phrases, in video time, for the karaoke subtitles and
    the SRT: {start, end, words: [{text, start, end}]}. Each sentence is one line if it fits,
    else split evenly (see _lines), so no line is a stray word."""
    out: list[dict] = []
    for b in p.beats:
        if not b.clip:
            continue
        words = p.clips[b.clip]["words"]
        t0 = b.start + b.lead
        timed = [
            {"text": t, "start": round(t0 + w["start"], 3), "end": round(t0 + w["end"], 3)}
            for w, t in zip(words, written([w["w"] for w in words]), strict=True)
        ]
        sentence: list[dict] = []
        for w in timed:
            sentence.append(w)
            if w["text"][-1] in ".?!…" or w is timed[-1]:
                out.extend({"words": ln} for ln in _lines(sentence))
                sentence = []
    for i, ph in enumerate(out):
        ph["start"] = ph["words"][0]["start"]
        end = ph["words"][-1]["end"] + 0.3
        if i + 1 < len(out):
            end = min(end, out[i + 1]["words"][0]["start"])
        ph["end"] = round(end, 3)
    return out


def karaoke_frames(p: Plan) -> list[dict]:
    """One subtitle state per spoken word: the phrase, which word is being said, and when."""
    frames = []
    for i, ph in enumerate(phrases(p)):
        ws = ph["words"]
        for k, w in enumerate(ws):
            until = ws[k + 1]["start"] if k + 1 < len(ws) else ph["end"]
            frames.append(
                {
                    "phrase": i,
                    "word": k,
                    "start": w["start"],
                    "end": round(max(until, w["start"] + 0.05), 3),
                }
            )
    return frames
