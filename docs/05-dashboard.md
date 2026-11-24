# 05 · Dashboard

A web page served by the rig at `http://<host>:8080/`. Plain HTML, CSS and JavaScript, no build step, no framework. Data arrives over the WebSocket described in docs/03.

The owner has visual mockups (a design canvas; artboards "H · Light skin: Chart" and "I · Gauntlet run"). This document is the spec; where it and the mockups differ, follow this document. Everything in the mockups marked "Sample data" becomes live data.

## Purpose

Let someone who has never seen the project understand, in under a minute: who is in command, what fault was injected, what was supposed to happen, and whether it did. Every screen answers "what should happen" **before** a fault runs, and "what did happen" after.

## Screens

Header navigation: Console, Scenarios (gauntlet and suite), Timeline, Settings. Must-have: **Console** and **Gauntlet**. Timeline and Settings may be stubs.

### Console (mockup H)

Top to bottom:

1. **Header band.** Wordmark "hover", subtitle "failover console" (the product's name; it said "failover · flight computer console" until Nov 24, which made the kit look like a drone app), nav buttons, skin switcher.
2. **Status line.** Small caption ("Last run · <scenario>"); headline in plain words: "Node B is flying the drone"; epoch in a large circle with the caption "goes up by 1 at each takeover"; cycle period; last test result.
3. **System row.** Node A card, link, Node B card, arrow, Drone card.
   - Node card: a status tab overlapping the top edge on the left (`In command`, `Standby`, `Failed · silent`, `Halted`, `Booting`), a time tab on the right ("since +61 ms", "4.2 s ago"); node name; role and epoch; one row per process with a check or cross box, name and status chip; heartbeat and command status; an action (Recover) or a warning ("No standby until Node A recovers").
   - Link between nodes: solid when heartbeats flow both ways; dashed with a cross and "heartbeat lost" when not; "link cut" during that fault.
   - Drone card: altitude and target as big numbers, a 10-second sparkline with takeovers marked, time without a command, largest dip with its limit.
4. **Lower area, two columns.**
   - Left: **How did it go?** (a generated sentence, below), **Cycle by cycle** (the grid, below), **Event log** (time, actor tag, text).
   - Right: **Inject a fault.** Scenario list (selecting one does not run it); the recovery ladder with this scenario's level highlighted; "What this does"; "What should happen" as a checklist with limits, showing "not run" until results exist; result banner; Run and Reset buttons.

### Gauntlet (mockup I)

1. Header and status line as above, with "Gauntlet · step 7 of 10 · 0:41 into the flight", and a Test suite / Gauntlet switch.
2. System row in compact form (three pills joined by the link and arrow).
3. Left column:
   - **The flight so far:** one timeline of the whole run: step markers (done, running, pending), a band showing who held command with epochs, a band showing standby availability, the altitude line, gap labels at each handover, a "now" line. Four totals below: handovers, longest gap, biggest dip, checks passed.
   - **Handover close-up:** one button per handover so far ("step 3 · A to B, planned · 23 ms"); a generated sentence; the cycle grid for the selected handover.
4. Right column, **Gauntlet:** titled "Gauntlet" with its meaning on the line below, "10 failures, one flight" ("Test suite": "10 scenarios, each from a reset"), because "gauntlet" is an idiom a first-time viewer cannot read; the name stays everywhere else (scenario, CLI, run records, docs). Progress bar of ten segments; the ten steps, each with number, name, target tag ("primary · B"), expected outcome, and result chip. Buttons: "Pause after this step", "Stop and reset". A note: a failed check stops the run and keeps the drone flying.
   - **The Now card** (as built, Nov 24): between the progress bar and the list, the step in focus in full: its number, name, tag, chip, what should happen and its live checks, under a heading that says which it is: "Now · step 3 of 10" while it runs, "Just finished · step 2 of 10" while the run is paused or between steps, "Stopped here · step 7 of 10" after a failure. It is hidden before a run and after a run that passed. It keeps the step in focus on screen however far the run has gone: with every step expanded, the running step was below the fold by step 3 on a normal window, and in the video.
   - During and after a run, the list below is compact: a finished step shows its title row and its result chip only. The running step stays outlined in the list, so you can see where the run is. Before a run, every step shows its expected outcome. The test suite view works the same way, one row per scenario.

### Readiness and where the buttons are (as built)

A status chip says in words whether a run can start: "Ready to run", "Running · step 3 of 10", "Resetting both nodes", "Paused after step 2 of 10", "Ready · Node B frozen; a run's reset resumes it", "Not ready · Node B silent", or "Not connected". It has a glyph as well as a colour. A second, dashed chip shows while the rig runs with overridden limits ("Limits overridden: takeover_ms = 10"), so a forced-failure run is visibly armed. Both appear at the top of the Gauntlet / Test suite panel and of the Console's "Inject a fault" panel.

On the Gauntlet / Test suite panel the buttons (Run, Pause after this step / Continue, Stop and reset, Download run record) sit right under the chip, above the ten steps. Below the steps they were off-screen on a normal window. On the Console they stay after "What should happen", as in the mockup, because you read the checklist before you run.

### Test suite view

The same screen with the switch on "Test suite": one row per suite scenario (numbered, with its ladder level and its key measurement once it passes), the running or failed scenario expanded with its checks, and "Run the test suite". Each scenario flies from its own reset, so the timeline shows the scenario under way (or the last one) and the handover close-up names handovers by scenario.

As built (M3): the timeline's time scale covers the whole expected flight (what has been flown, plus the remaining steps at the pace of those done), so step markers do not pile up early in a run; steps not flown after a failure sit under "not flown: the run stopped". A failed gauntlet shows a banner saying where it stopped and that the drone is still flying. A check that failed on time before anything was measured shows "> limit".

## The cycle grid

Built from `cycle_record` (docs/03). 11 columns, one per 20 ms cycle, labelled in ms from the fault (−60 to +140). Four rows, depending on the handover kind:

| Detected takeover (node silent) | Planned handover (crash loop) |
|---|---|
| `<failed node>` heartbeat | `<failed node>` control task (× crashed, R restarted) |
| `<survivor>` counts misses (1, 2, 3) | `<failed node>` heartbeat (Y = gave up command) |
| Who holds command (letter; dashed when that node is failing) | Who holds command |
| Drone gets a command (filled; tinted with alert colour when none) | Drone gets a command |

The fault column and the takeover column are outlined, with the column label in a filled circle (alert colour for the fault, accent colour for the takeover). A legend under the grid explains every mark. Each cell has an accessible label ("cycle +40 ms: no command").

## Generated sentences

Write them from the measurements, never from fixed text. The rig writes them (`rig/rig/story.py`) and sends them as segments in `run_update`; the dashboard only renders them. The text shown before a run ("What this does", "What should happen", each step's expected outcome) is generated from the scenario scripts in the same way (`rig/rig/explain.py`), so an edited script explains itself. Templates:

- **Detected:** "Node B went silent at 0 ms. Node A counted 3 missed heartbeats and took command at +{takeover_ms} ms. The drone went {gap_ms} ms without a command and dipped {dip} m, {inside|outside} its {limit} m limit."
- **Planned:** "Node A kept crashing, so it gave up command on purpose at 0 ms. Node B took over at +{takeover_ms} ms, so the drone missed {cycles} cycle(s)."
- **Restart:** "Node A's control task stopped responding. Health restarted it in {restart_ms} ms and Node A kept command."
- **No change:** "Node A missed one deadline by {late_ms} ms. It was logged; nothing else changed."
- **Link cut:** "The link between the nodes was cut. Node B could see through the drone that Node A was still commanding, so it stayed on standby."

Highlight the numbers: alert tint for the fault and the gap, accent tint for the recovery and results within limits.

The same style covers the other steps: a standby going silent ("Node A went silent. Node B kept flying the drone and warned “no standby” at +65 ms."), a node coming back ("Node A came back as standby at +204 ms and took nothing back; Node B kept command."), a stale primary ("Node B woke up still believing it was in command. The drone rejected its old epoch, so it stood down at +1 ms; epoch 3 stays in command."), the link restored, and the baseline crash ("…It hit the ground 1650 ms after the last node went silent.").

For a planned handover the grid's 0 is the moment health gave up on the crashing task, not the injection; the crashes and restarts before it fall in the −60 to −20 columns.

## States to design and build

| State | What the screen shows |
|---|---|
| Connecting | "Connecting to the rig…" with the rig address; retry every 2 s |
| Before the first run | Nodes live; "How did it go?" says "No fault injected yet. Pick one on the right."; cycle grid empty with its legend |
| Both nodes healthy | System row with both cards green-path; no warnings |
| Fault running | Selected scenario outlined; checks ticking live |
| Run finished | Result banner; sentence; grid |
| Gauntlet stopped on a failure | Failed step outlined in alert colour; failed check shows measured vs limit; a "Download run record" link |
| Rig lost | Banner "Lost connection to the rig"; last data greyed out |

## Motion (this is what makes the video)

- Grid squares fill in as each cycle arrives.
- The miss counter ticks 1, 2, 3.
- The takeover column pulses once.
- The command band in the flight timeline grows in real time; the "now" line moves.
- Status tabs change with a short colour transition.

All motion is CSS, under 400 ms per effect, and disabled under `prefers-reduced-motion: reduce`.

## Skins

Implement skins as sets of CSS custom properties on `:root[data-skin="…"]`. **Chart is required; Logbook and Placard are stretch.** Values:

```json
{
  "chart": {
    "page": "#EFE8DA", "pageMuted": "#3F466A",
    "headerBg": "#C1351B", "headerInk": "#FFF5EC", "headerSub": "#FFE9DF",
    "card": "#FBF7EE", "strip": "#E8E1D1", "ink": "#1B2559", "muted": "#4F5675",
    "line": "#1B2559", "cardLine": "#1B2559", "borderWidth": "2px",
    "radius": "14px", "tabRadius": "8px", "chipRadius": "6px", "cellRadius": "7px", "pill": "999px",
    "shadow": "none", "buttonShadow": "none",
    "ok": "#1B2559", "okInk": "#FFFFFF", "okTint": "#DCE2F4", "okText": "#1B2559",
    "alert": "#C1351B", "alertInk": "#FFF5EC", "alertTint": "#F8DCD2", "alertText": "#8A2410",
    "rule": "#C1351B", "gridLine": "#7A809D",
    "fontHead": "Archivo 800", "fontBody": "Archivo", "fontMono": "JetBrains Mono"
  },
  "logbook": {
    "page": "#E4DFD1", "pageMuted": "#4C4940",
    "headerBg": "#146C38", "headerInk": "#FBF8EF", "headerSub": "#E3F0E6",
    "card": "#FBF8EF", "strip": "#EEE8D9", "ink": "#22211D", "muted": "#58554B",
    "line": "#6E6857", "cardLine": "#CFC7B2", "borderWidth": "1.5px",
    "radius": "4px", "tabRadius": "3px", "chipRadius": "3px", "cellRadius": "3px", "pill": "4px",
    "shadow": "0 2px 0 rgba(60,50,30,0.12)", "buttonShadow": "none",
    "ok": "#146C38", "okInk": "#FBF8EF", "okTint": "#DCEBDF", "okText": "#0F5129",
    "alert": "#B3261E", "alertInk": "#FFFFFF", "alertTint": "#F6DDD7", "alertText": "#7E1A14",
    "rule": "#D2574C", "gridLine": "#8F8875",
    "fontHead": "Courier Prime 700", "fontBody": "Courier Prime", "fontMono": "Courier Prime"
  },
  "placard": {
    "page": "#E9B23F", "pageMuted": "#3A2A1E",
    "headerBg": "#B8331B", "headerInk": "#FFF6E6", "headerSub": "#FFE6D2",
    "card": "#FFF6E6", "strip": "#F3E2C2", "ink": "#22160F", "muted": "#5E4A3C",
    "line": "#22160F", "cardLine": "#22160F", "borderWidth": "3px",
    "radius": "18px", "tabRadius": "10px", "chipRadius": "8px", "cellRadius": "8px", "pill": "999px",
    "shadow": "5px 5px 0 #22160F", "buttonShadow": "3px 3px 0 #22160F",
    "ok": "#2348A6", "okInk": "#FFFFFF", "okTint": "#D6E0F7", "okText": "#18307A",
    "alert": "#B8331B", "alertInk": "#FFF6E6", "alertTint": "#F6D3C6", "alertText": "#7A1F0E",
    "rule": "#22160F", "gridLine": "#5E4A3C",
    "fontHead": "Archivo 900", "fontBody": "Archivo", "fontMono": "JetBrains Mono"
  }
}
```

Placard also draws its header as an inset plate (16 px margin, rounded, outlined, offset shadow) with four small rivet dots in the corners. Logbook draws a red rule under every section heading (all skins do, in their `rule` colour).

As built (M3): all three skins are in `dashboard/css/skins.css`, with a few extra tokens taken from the mockups (`tabBg`, `tabInk`, `boxRadius`, the header plate and whether cards take their state's colour). Every text pair the layout uses is at least 4.5:1 in each skin. The one pair under it, Placard's `muted` on `page` (4.33:1), is never used: muted text sits only on cards and strips, and the status line on the page uses `pageMuted`.

Fonts: Archivo, JetBrains Mono and Courier Prime are open-licensed (SIL OFL). Either link Google Fonts with system fallbacks, or vendor the files into `dashboard/fonts/` with their licence files. The page must still work offline with fallbacks.

## Rules

- **Colour is never the only signal.** Every state also has a word, letter or shape (tab text, A/B letters, ×, check, dashed border).
- Text contrast at least 4.5:1 (the token values above were chosen to pass; re-check any new colour).
- Real `<button>` elements, minimum 44 px tall; visible focus ring.
- Works from 1280 px wide down to a phone (columns stack, grid scrolls sideways in its box).
- Numbers in monospace; times always with units.
- The dashboard only displays and sends commands to the rig. All logic (pass/fail, metrics, sentences' numbers) lives in the rig.
