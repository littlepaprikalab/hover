# Demo video: script

The demo video for the Devpost submission (docs/08): under 3:00, public on YouTube, showing the project running on QNX. This is docs/08's shot list turned into a script: what is on screen, the narration and the on-screen labels. `scripts/video/` records and cuts it from the running rig (its README has the commands).

- **Words:** plain language in the voice and the labels, precise detail on screen. The narration says "main computer" and "backup", "'I'm alive' signals", "the recovery ladder", never node, primary, epoch, heartbeat or split brain. The terminal, the code, the process names and the dashboard's own labels carry the technical terms for the QNX judges.
- **The pitch:** machines that can't just stop carry two computers, a main one and a backup. The hard part is knowing when to switch: too late and the drone falls, too soon and both computers fight for control. Hover is that switch, built on what QNX does well: restart one broken part in milliseconds, so switching computers is the last resort.
- **A kit, not a drone app:** the drone is the test machine. The opening names surgical robots and walking robots first (machines that cannot just stop: a walking robot falls over; a factory arm's safe state is to stop) and calls the drone "our test machine"; the dashboard is branded "hover · failover console"; the drone strip says "Demo app · simulated drone"; "Why QNX" tags control "your app" and the other parts "hover" as the narration says "Only the control program knows it's a drone; hover is everything around it"; the close says "Plug in your own control program".
- **Voice:** British female narration from ElevenLabs (`eleven_multilingual_v2`, voice Lily), one clip per block or row below, so each can be regenerated on its own. Written for the voice: "Q-N-X" spelled out, numbers in words. Word timings come from Whisper (`scripts/video/narration.py --whisper`).
- **Subtitles:** karaoke subtitles burned in (the word being said is lit), plus `hover-demo.srt` for YouTube's closed captions. Above them, a red label says what just happened, with the take's measured values.
- **Recording:** 1920×1080, the Logbook skin for the submitted video (Chart and Placard cuts are made the same way), headless Chromium, so no browser bar is ever in frame. The dashboard takes up the left 80% of the frame at full height, the simulated drone (drawn from the rig's live altitude) the strip on the right; the subtitles float over the bottom on their own backgrounds, and the camera keeps what it frames above them. A camera zooms the dashboard to what the narration is about. The gauntlet pauses after each narrated step for as long as its narration, so the footage stays live; speed-ups are labelled on screen.
- **Highlights:** a gold ring eases in around what the narration names, as it names it: the main and backup computers and the drone in the opening, the restart time at step 2, the headline at step 3, the three missed signals one by one and the takeover column at step 7, "stood down" at step 8, the cut link at step 9 (`plan.RINGS`).
- **No flash cards:** every screen stays up long enough to read. There are no chapter cards between sections; the narration opens each one ("Now, ten failures in one flight", "Why Q-N-X?").
- **Finish:** a short dip to the page colour between scenes, a fade in and out, the narration levelled to YouTube's loudness (−16 LUFS). The title and closing cards carry the byline: "Samantha Chan · QNX Global Hackathon 2026 · December 2026".
- **Rules (docs/01):** no music; no third-party logos or trademarks on screen.
- **Numbers:** the narration uses rounded figures that hold across all QNX runs (docs/04, "Limits used"; docs/07, M2). The labels quote the recorded run.

## No failover: the drone falls

**On screen:** the Console, zoomed on the two computer cards (main "in command", backup "standby") and the drone. The demo freezes the backup, then the main computer, as the narration says "It falls"; the camera moves to the headline and the drone card ("The drone has crashed"). The drone strip shows it fall to the ground.

**Narration:**
> A surgical robot, a walking robot, a drone: they can't just stop when their computer fails. So they carry two, a main computer and a backup. The hard part is knowing when to switch. Too late, and the machine falls. Too soon, and both fight for control. Our test machine is a drone on Q-N-X. Watch what happens when its computer stops, and nothing takes over. … It falls.

**Labels:** "No failover: both computers frozen" · "Ground hit 1.6 s after the main computer froze"

## The idea

**On screen:** the title card ("hover · a failover kit for QNX 8.0 · for robots, medical devices and drones that can't just stop", and the byline), up for about 6 s: from 1 s before the narration until "Here", while the voice says what hover is (a kit for any machine that runs on QNX). Then the explainer: Node A (blue) and Node B (amber), the drone, "I'm alive" signals each way, and the recovery ladder, each rung acted out as it is named and shown with its cause ("when a check-in is late", "when a part hangs or crashes", "when a part keeps crashing", "when the main computer goes silent") and its outcome: "main keeps flying" for L0 and L1, "backup flies" for L2 and L3, which end the same way for different causes. At L2 the main computer, still alive, hands command to B on purpose (A "Stepped down"). On "and if", a fresh start: the stage dips, A flies again, then goes silent; B counts three missed signals and takes over by itself.

**Narration:**
> Hover is a kit that makes that switch, for any machine that runs on Q-N-X. Here, the main computer flies the drone; the backup follows along, ready, and the two send each other an "I'm alive" signal fifty times a second. When something breaks, hover climbs its recovery ladder, smallest fix first: write a warning; restart the broken part; if it keeps breaking, hand over to the backup on purpose; and if the main computer goes silent, the backup takes over by itself.

## It really runs on QNX

**On screen:** a terminal on the VM: `ssh node-a uname -a` (QNX node-a 8.0.0 … x86_64), then `pidin -F "%N %p %J"` (control 45f, redundancy 40f, iogw 40f, faultd 10f). A comment line under it explains health: it runs at 50, but while idle `pidin` shows the priority of the last message it handled (usually 40).

**Narration:**
> These two computers really run Q-N-X, version eight. Each part is its own program, and the urgent ones go first.

**Label:** "Two QNX 8.0.0 computers, in QEMU · separate programs, real-time priorities"

## The gauntlet, live on QNX

**On screen:** Scenarios → Gauntlet ("10 failures, one flight") → Run the gauntlet, with the drone strip beside it ("Demo app · simulated drone"). The camera frames the Now card for steps 2 and 8 ("Just finished · step 2 of 10", with its checks and the result chip), the headline for steps 3 and 9, and the Handover close-up for step 7 (the misses 1, 2, 3, then the takeover column). Steps 4–6 and 10 play faster, labelled.

| Beat | Narration | Label |
|---|---|---|
| Start | Now, ten failures in one flight. For each one, the dashboard says what should happen, then checks it. | |
| Step 2 | First, the control program freezes. The watchdog restarts just that one. It's back in milliseconds, and A stays the main computer. | "Step 2 · control program freezes → restarted, back in 24 ms" |
| Step 3 | Now it crashes every time it restarts. So A stops trying, and hands control to the backup, B, on purpose. | "Step 3 · keeps crashing → A hands over to B" |
| Step 7 | Now B, the new main computer, freezes. A misses three "I'm alive" signals, one, two, three, and takes over in under a tenth of a second. The drone barely dips. | "Step 7 · main computer B freezes → A takes over in 81 ms" |
| Step 8 | When B wakes up, it still thinks it's in charge. But every switch raises a number the drone checks, so it ignores B's old commands, and B steps back. | "Step 8 · old computer wakes up → ignored, steps back" |
| Step 9 | Now we cut the cable between them. B can't hear A, but the drone says A is still flying, so B stays the backup. | "Step 9 · cable cut → no false takeover" |
| End | Ten out of ten, in one flight. | "10 / 10 passed" |

## Why QNX

**On screen:** inside one computer: health (the watchdog) above control, redundancy and the I/O gateway. Control crashes and health restarts just that part (`posix_spawn()`), the rest keep running, and the computer stays in command; then the recovery ladder with "backup takes over" as the last step. At "Only the control program…", control is tagged "your app" (amber) and health, redundancy and the I/O gateway "hover" (blue), the colours of docs/diagrams. Then the code for the reports: control's `fo_conn_pulse()` and `MsgSendPulse()` in `node/qnx/glue.c`.

**Narration:**
> Why Q-N-X? Usually, a failure means switching computers. On Q-N-X, each part is its own walled-off program, so hover restarts just the broken part, in milliseconds, without a reboot. Switching computers is the last resort. Only the control program knows it's a drone; hover is everything around it. And parts report to the watchdog with tiny one-way messages, so control never waits.

**Label:** "QNX pulses: tiny one-way messages"

## Results and close

**On screen:** the results card: "On QNX 8.0", then the payoff side by side, each half lit as it is said: "Without hover: on the ground in 1.6 s" (in red, the baseline take's time) and "With hover: the backup takes over in < 100 ms"; and the repository address. Then the closing card with the repository address and the byline. No third-party names are on screen (docs/01); the README credits Claude Code and ElevenLabs. `record.py` warns if a QNX run record has a takeover at 100 ms or more ("every time"). Pass streaks are left out on purpose: they are our evidence, not the viewer's point, and the gauntlet's "10 / 10" is already on screen.

**Narration:**
> Without hover, the drone hit the ground in under two seconds. With it, when the main computer froze, the backup took over in under a tenth of a second, every time. Plug in your own control program. Hover: keep machines running when a computer fails.
