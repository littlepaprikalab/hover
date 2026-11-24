"""The demo video's edit plan (scripts/video/plan.py) against the committed narration."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts" / "video"))

import narration  # noqa: E402
import plan  # noqa: E402


@pytest.fixture(scope="module")
def p() -> plan.Plan:
    return plan.Plan()


def test_the_video_stays_under_three_minutes(p):
    assert 150 < p.total < 180  # docs/08: under 3:00
    assert p.beats[0].start == 0
    for a, b in zip(p.beats, p.beats[1:], strict=False):
        assert b.start == pytest.approx(a.start + a.dur, abs=0.002)


def test_no_screen_flashes_by(p):
    # Every beat, and the title card inside the idea beat, is up long enough to read.
    assert min(b.dur for b in p.beats) >= 3.0
    title = plan.idea_parts(p)[0]
    assert title[2] - title[1] >= 3.0


def test_the_results_card_says_what_the_narration_says(p):
    said = " ".join(w["w"] for w in p.clips[p.beat("results").clip]["words"])
    assert "ground in under two seconds" in said and "under a tenth of a second" in said
    assert [big for _, _, big in plan.RESULTS] == ["< 2 s", "< 100 ms"]
    # The tiles light in the order they are said.
    focus = [e["tile"] for e in plan.results_schedule(p) if e["op"] == "focus"]
    assert focus == [k for k, _, _ in plan.RESULTS] + ["repo"]


def test_every_beat_holds_its_narration(p):
    for b in p.beats:
        if b.clip:
            assert b.dur >= b.lead + p.clips[b.clip]["duration"]


def test_the_narration_matches_the_script(p):
    clips = narration.clips_from_script(narration.SCRIPT.read_text())
    assert [c["text"] for c in clips] == [p.clips[n]["text"] for n in sorted(p.clips)]
    for n, c in p.clips.items():
        assert [w["w"] for w in c["words"]] == [w for w in c["text"].split() if w != "…"], n


def test_every_cue_word_is_in_the_narration(p):
    # Raises KeyError if the script lost a word the edit cues on.
    caps = plan.captions(p, {})
    assert len(caps) >= 10
    for beat, a, b, text in caps:
        assert 0 <= a < b <= p.beat(beat).dur, text
    ex = plan.explainer_schedule(p)
    assert [e["op"] for e in ex][-7:] == ["L0", "L1", "L2", "handover", "L3", "silent", "takeover"]
    assert [e["t"] for e in ex] == sorted(e["t"] for e in ex)
    node = plan.node_schedule(p)
    assert [e["t"] for e in node] == sorted(e["t"] for e in node)
    parts = plan.idea_parts(p)
    assert parts[0][1] == 0 and parts[-1][2] == p.beat("idea").dur
    for sched, beat in ((plan.code_schedule(p), "why"), (plan.results_schedule(p), "results")):
        times = [e["t"] for e in sched]
        assert times == sorted(times) and times[-1] < p.beat(beat).dur


def test_captions_quote_the_take(p):
    caps = {t for _, _, _, t in plan.captions(p, {"takeover_ms": 81.4, "ground_s": 1.6})}
    assert "Step 7 · main computer B freezes → A takes over in 81 ms" in caps
    assert "Ground hit 1.6 s after the main computer froze" in caps


def test_gauntlet_holds_cover_their_beats(p):
    holds = plan.gauntlet_holds(p)
    assert set(holds) == set(plan.NARRATED_STEPS)
    for step, beat in plan.NARRATED_STEPS.items():
        assert holds[step] > p.beat(beat).dur


def test_word_timing_matches_pauses_to_punctuation():
    # Two sentences, one pause between them at 2.0-2.5 s; a 4.5 s clip.
    words = narration.time_words("One two three. Four five six.", 4.5, [(2.0, 2.5)])
    assert [w["w"] for w in words] == ["One", "two", "three.", "Four", "five", "six."]
    assert words[2]["end"] == pytest.approx(2.0, abs=0.01)
    assert words[3]["start"] == pytest.approx(2.5, abs=0.01)
    assert words[-1]["end"] == pytest.approx(4.5, abs=0.01)


def test_every_caption_line_fits_the_frame(p):
    for ph in plan.phrases(p):
        text = " ".join(w["text"] for w in ph["words"])
        assert len(text) <= plan.PHRASE_MAX, text


def test_caption_text_writes_qnx():
    assert narration.caption_form("Both run Q-N-X eight, Q-N-X.") == "Both run QNX 8, QNX."


def test_highlights_land_inside_their_beats(p):
    for beat in plan.RINGS:
        rings = plan.rings(p, beat)
        assert rings, beat
        for t, _, dur in rings:
            assert 0 <= t and t + dur <= p.beat(beat).dur + 1.0, (beat, t)
    seven = [t for t, target, _ in plan.rings(p, "g_step7") if target.startswith("miss:")]
    assert seven == sorted(seven)  # one, two, three, in order


def test_every_skin_has_a_page_colour_and_ring():
    # The frame around the dashboard and the scene dips use the recorded skin's --page.
    for skin in ("chart", "logbook", "placard"):
        colour = plan.page_colour(skin)
        assert colour.startswith("#") and len(colour) == 7, skin
        assert skin in plan.RING_COLOURS
    assert plan.page_colour("chart") == plan.BACKGROUND
