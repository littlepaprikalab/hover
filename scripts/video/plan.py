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
# Dashboard scenes: the dashboard at 80% (top left), the drone view in the strip to its right,
# and the subtitles in the band below, so nothing on the dashboard is ever covered.
# Dashboard scenes: the dashboard fills the left 80% at full height and the drone strip the
# rest; the subtitles float over the bottom, and the camera keeps its subject above them
# (record.py, CAPTION_ZONE). The dashboard is recorded at DASH_VIEW and scaled by 0.8.
DASH_W, HEIGHT_DASH = 1536, 1080
DASH_VIEW = (WIDTH, round(HEIGHT_DASH * WIDTH / DASH_W))  # 1920 x 1350
DRONE_W = WIDTH - DASH_W
BACKGROUND = "#EFE8DA"  # the Chart skin's page colour; page_colour() gives each skin's
SKINS_CSS = ROOT / "dashboard/css/skins.css"
# Highlight rings, per skin: (border, outline rgb, glow rgb). Gold reads on Chart's and
# Logbook's pale pages; on Placard's yellow page a blue ring does.
RING_COLOURS = {
    "chart": ("#F2B705", "27,37,89", "242,183,5"),
    "logbook": ("#F2B705", "34,33,29", "242,183,5"),
    "placard": ("#1F4FD8", "255,246,230", "31,79,216"),
}


def page_colour(skin: str) -> str:
    """A skin's page colour (--page in dashboard/css/skins.css): the frame's background around
    the dashboard and the colour scenes dip to."""
    css = SKINS_CSS.read_text()
    sel = r':root\[data-skin="' + re.escape(skin) + r'"\]'
    pat = sel + r"\s*\{[^}]*?--page:\s*(#[0-9A-Fa-f]{6})"
    m = re.search(pat, css)
    return m.group(1) if m else BACKGROUND


LEAD = 0.4  # the narration starts this long into its beat
TAIL = 0.5  # and the beat runs on this long after it ends

# Gauntlet steps the narration stops on: the recorder pauses the run after each of them
# (the dashboard's "pause after step") for as long as its beat lasts, so the footage under
# the narration is live, not a freeze frame.
NARRATED_STEPS = {2: "g_step2", 3: "g_step3", 7: "g_step7", 8: "g_step8", 9: "g_step9"}

# The camera (record.py zooms the page with a CSS transform): what it frames while each
# gauntlet step runs, so the viewer looks where the narration points. None: the whole page.
# Selectors match the dashboard; "panel:<title>" is the card with that title.
Shot = tuple[list[str], float] | None  # (elements to frame, the most it may zoom)
STEP_SHOTS: dict[int, Shot] = {
    1: None,
    2: ([".col-side .progress-text", ".focus-step"], 1.9),  # the Now card: restarted
    3: (["h1.headline", "section.system.compact"], 1.7),  # Node B is flying the drone
    4: None,
    5: None,
    6: None,
    7: (["panel:Handover close-up"], 1.7),  # misses 1, 2, 3, then the takeover column
    8: ([".col-side .progress-text", ".focus-step"], 1.8),  # the Now card: stood down
    9: (["h1.headline", "section.system.compact"], 1.7),  # link cut, A still flying
    10: None,
}
BASELINE_SHOTS: dict[str, Shot] = {
    # The opening shots sit at the page's left edge: they include the logo, so the camera
    # never slices its first letter off (it centred the cards and cut 12 px into "hover").
    "calm": ([".wordmark-name", ".system"], 1.3),  # the logo, both computers and the drone
    "fall": (
        [".wordmark-name", "h1.headline", '[aria-label="Drone simulator"]'],
        1.6,
    ),  # altitude, then crash
}
# Highlights: a ring drawn around what the narration names, as it names it. (word, which
# occurrence, target, seconds). Targets are selectors, or "panel:<title>", or for the
# Handover close-up "miss:<n>" (the survivor's nth counted miss) and "takeover" (the column
# where it took over). record.py draws them into the page, so they move with the camera.
Ring = tuple[str, int, str, float]
RINGS: dict[str, list[Ring]] = {
    "baseline": [
        ("main", 1, '[aria-label="Node A"]', 2.0),
        ("backup.", 1, '[aria-label="Node B"]', 2.0),
        ("falls.", 1, '[aria-label="Drone simulator"]', 2.2),
    ],
    "g_step2": [("back", 1, ".focus-step .step-title .chip", 2.6)],
    "g_step3": [("hands", 1, "h1.headline", 2.6)],
    "g_step7": [
        ("one,", 1, "miss:1", 0.9),
        ("two,", 1, "miss:2", 0.9),
        ("three,", 2, "miss:3", 1.0),  # the first "three" is "misses three"
        ("takes", 1, "takeover", 2.4),
    ],
    "g_step8": [("steps", 1, ".focus-step .step-title .chip", 2.4)],
    "g_step9": [
        ("cut", 1, "section.system.compact .wire.inline", 2.4),
        ("still", 1, "h1.headline", 2.2),
    ],
}
STEP_LEAD_IN = 0.4  # a narrated step's beat starts this long before the step (assemble.py)
RING_EARLY = 0.15  # a ring starts this much before its word, so it is there as the word lands


def rings(p: Plan, beat: str) -> list[tuple[float, str, float]]:
    """(beat time, target, seconds) for each highlight of a beat."""
    return [
        (round(p.at(beat, w, n) - RING_EARLY, 3), target, dur)
        for w, n, target, dur in RINGS.get(beat, [])
    ]


AUTHOR = "Samantha Chan"  # on the title and closing cards
TITLE_LEAD = 0.7  # the title card is up this long before the narration, and stays to "Here"
# The results card is the payoff, side by side, as the narration says it (docs/video/script.md):
# without hover the drone hits the ground (record.py puts in the take's time, else "< 2 s");
# with it the backup takes over under the 100 ms limit, every time (record.py checks the QNX
# run records for that).
RESULTS = [
    ("crash", "Without hover: on the ground in", "< 2 s"),
    ("takeover", "With hover: the backup takes over in", "< 100 ms"),
]


@dataclass
class Beat:
    id: str
    clip: int | None  # narration clip number, or None for a short bridge without narration
    min_s: float = 0.0
    lead: float = LEAD
    tail: float = TAIL
    start: float = 0.0  # in the video, filled in by Plan
    dur: float = 0.0


def _beats() -> list[Beat]:
    return [
        Beat("baseline", 1, tail=2.1),  # "It falls." then the crash, 1.6 s after the freeze
        Beat("idea", 2, lead=TITLE_LEAD),
        Beat("terminal", 3),
        Beat("g_start", 4),
        Beat("g_step2", 5),
        Beat("g_step3", 6),
        Beat("g_steps4to6", None, min_s=3.0),
        Beat("g_step7", 7),
        Beat("g_step8", 8),
        Beat("g_step9", 9),
        Beat("g_end", 10, min_s=4.3, lead=1.9),
        Beat("why", 11),
        Beat("results", 12, tail=3.0),  # the closing card holds 3 s after the last word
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
            b.dur = round(max(b.min_s, b.lead + spoken + b.tail if b.clip else 0.0), 3)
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
    """The idea beat: the title card ("a failover kit for QNX 8.0") while the narration says
    what hover is, then the explainer diagram from "Here"."""
    t1 = p.at("idea", "Here") - 0.3
    return [("title", 0.0, t1), ("explainer", t1, p.beat("idea").dur)]


# The ladder as the narration climbs it: each rung lights with its cause ("when ..."). L2 and
# L3 end the same way, the backup flies, for different causes: at L2 the main computer, still
# alive, hands over on purpose; at L3 it has gone silent, so the backup takes over by itself.
# The explainer acts out both: the handover at "hand", then from "and if" a fresh start in
# which the main computer goes silent and the backup counts the missed signals and takes over.
# (word, which occurrence, op)
LADDER_CUES = [
    ("write", 1, "L0"),
    ("restart", 1, "L1"),
    ("keeps", 1, "L2"),
    ("hand", 1, "handover"),
    ("if", 2, "L3"),
    ("silent,", 1, "silent"),
    ("takes", 1, "takeover"),
]


def explainer_schedule(p: Plan) -> list[dict]:
    """The explainer acts out the narration: two computers, one flies, the other shadows it,
    then each rung of the recovery ladder as it is named. Times from the explainer's start."""
    t1 = idea_parts(p)[1][1]
    cues = [("main", 1, "nodes"), ("flies", 1, "fly"), ("backup", 1, "standby")]
    cues += [("signal", 1, "hb"), ("recovery", 1, "ladder")]
    cues += LADDER_CUES
    return [{"t": round(max(0.0, p.at("idea", w, n) - t1 - 0.1), 3), "op": op} for w, n, op in cues]


def why_parts(p: Plan) -> list[tuple[str, float, float]]:
    """The "Why QNX" beat: inside one node, then the check-in code."""
    t1 = p.at("why", "And") - 0.3
    return [("node", 0.0, t1), ("code", t1, p.beat("why").dur)]


def node_schedule(p: Plan) -> list[dict]:
    cues = [("Why", "procs"), ("so", "fail"), ("restarts", "restart"), ("without", "steady")]
    cues += [("Switching", "ladder"), ("last", "last"), ("Only", "app")]
    return [{"t": 0.0, "op": "frame"}] + [
        {"t": round(p.at("why", w) - 0.1, 3), "op": op} for w, op in cues
    ]


def terminal_schedule(p: Plan, commands: list[dict]) -> list[dict]:
    """Type each command and print its output, the second as the narration reaches it."""
    t2 = max(2.0, p.at("terminal", "Each") - 2.0)
    return [
        {"t": 0.35, "op": "type", "text": commands[0]["cmd"], "cps": 22},
        {"t": 1.35, "op": "print", "lines": commands[0]["out"]},
        {"t": t2, "op": "type", "text": commands[1]["cmd"], "cps": 34},
        {"t": p.at("terminal", "Each") + 0.1, "op": "print", "lines": commands[1]["out"]},
    ]


def code_schedule(p: Plan) -> list[dict]:
    """The check-in, in the code: control's pulse and the QNX call under it. Times from the
    code part's start (why_parts)."""
    t0 = why_parts(p)[1][1]
    return [
        {"t": 0.0, "op": "show", "set": 0, "instant": True},
        {
            "t": round(p.at("why", "tiny") - t0, 3),
            "op": "line",
            "pane": 0,
            "match": "fo_conn_pulse(health",
        },
        {
            "t": round(p.at("why", "tiny") - t0 + 0.7, 3),
            "op": "line",
            "pane": 1,
            "match": "MsgSendPulse(",
        },
    ]


def results_schedule(p: Plan) -> list[dict]:
    """Each figure lights as it is said (a little early, as the rings do), then the closing."""
    cues = [("Without", "crash"), ("With", "takeover"), ("Plug", "repo")]
    return [
        {"t": 0.0, "op": "show", "card": "results"},
        *(
            {"t": round(p.at("results", w) - RING_EARLY, 3), "op": "focus", "tile": tile}
            for w, tile in cues
        ),
        {"t": p.at("results", "Hover:") - 0.4, "op": "show", "card": "closing"},
    ]


def gauntlet_holds(p: Plan) -> dict[int, float]:
    """How long after a narrated step starts the run stays paused: its beat, plus a margin."""
    return {step: p.beat(beat).dur + 1.5 for step, beat in NARRATED_STEPS.items()}


# ----- captions burned into the picture ----------------------------------------------------


def captions(p: Plan, facts: dict) -> list[tuple[str, float, float, str]]:
    """(beat, from, to, text): red labels saying what just happened, in plain words, with
    this take's numbers."""

    def num(key: str, fmt: str, fallback: str) -> str:
        v = facts.get(key)
        return fmt.format(v) if v is not None else fallback

    def end(b: str) -> float:
        return p.beat(b).dur - 0.15

    fall = p.at("baseline", "It")
    return [
        (
            "baseline",
            p.at("baseline", "Watch") - 0.2,
            fall + 1.3,
            "No failover: both computers frozen",
        ),
        (
            "baseline",
            fall + 1.4,
            end("baseline"),
            num(
                "ground_s",
                "Ground hit {:.1f} s after the main computer froze",
                "The drone hits the ground",
            ),
        ),
        (
            "terminal",
            0.6,
            end("terminal"),
            num(
                "qnx_version",
                "Two QNX {} computers, in QEMU · separate programs, real-time priorities",
                "Two QNX computers, in QEMU · separate programs, real-time priorities",
            ),
        ),
        (
            "g_step2",
            p.at("g_step2", "watchdog") - 0.2,
            end("g_step2"),
            num(
                "restart_ms",
                "Step 2 · control program freezes → restarted, back in {:.0f} ms",
                "Step 2 · control program freezes → restarted",
            ),
        ),
        (
            "g_step3",
            p.at("g_step3", "So") - 0.2,
            end("g_step3"),
            "Step 3 · keeps crashing → A hands over to B",
        ),
        (
            "g_steps4to6",
            0.1,
            end("g_steps4to6"),
            "Steps 4–6 · bring A back, freeze the backup, bring it back",
        ),
        (
            "g_step7",
            p.at("g_step7", "misses") - 0.2,
            end("g_step7"),
            num(
                "takeover_ms",
                "Step 7 · main computer B freezes → A takes over in {:.0f} ms",
                "Step 7 · main computer B freezes → A takes over",
            ),
        ),
        (
            "g_step8",
            p.at("g_step8", "But") - 0.2,
            end("g_step8"),
            "Step 8 · old computer wakes up → ignored, steps back",
        ),
        (
            "g_step9",
            p.at("g_step9", "can't") - 0.2,
            end("g_step9"),
            "Step 9 · cable cut → no false takeover",
        ),
        ("g_end", 0.3, end("g_end"), num("gauntlet_passed", "{} / 10 passed", "Gauntlet finished")),
        ("why", p.at("why", "And") - 0.1, end("why"), "QNX pulses: tiny one-way messages"),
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
    # Up to three lines, or as many as a long sentence needs: with too few, no split fits
    # and the whole sentence would go on one line, wider than the frame.
    most = max(3, -(-length(0, n) // PHRASE_MAX) + 1)
    for k in range(1, most + 1):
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
