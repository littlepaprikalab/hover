# Demo video: script

The demo video for the Devpost submission (docs/08): under 3:00, public on YouTube, showing the project running on QNX. This is docs/08's shot list turned into a script: what is on screen, what to click, the narration and the captions. Target length 2:40.

- **Voice:** British female narration, generated with ElevenLabs (`eleven_multilingual_v2`), one clip per row below, so each can be retimed or regenerated on its own. The narration is written for the voice: "Q-N-X" spelled out, units in words.
- **Captions:** short on-screen text per beat, plus closed captions for YouTube made from the narration.
- **Recording:** `scripts/video/` records and cuts it from the running rig on `qnx-dev` (its README has the commands): 1920×1080, Chart skin, headless Chromium, so no browser bar is ever in frame. Each scene is its own take. The recorder clicks and pauses on the narration's cues, and the edit labels any speed-up on screen.
- **Rules (docs/01):** no music unless you hold the rights; no third-party logos or trademarks on screen (full screen keeps the browser's own bar out of frame).
- **Narration as generated (ElevenLabs, voice Lily):** `docs/video/narration/`, with estimated word timings in `narration.json`. 12 clips, 2:38 with 1.2 s pauses. Clip lengths: 12.1, 22.3, 7.2, then the gauntlet's seven beats (8.8, 10.4, 8.1, 12.9, 6.2, 11.1, 1.9), 24.1 and 19.3 s. docs/08's slots for "The idea" and "It really runs on QNX" moved by three seconds to fit them.
- **Numbers:** the narration uses rounded figures that hold across all QNX runs (docs/04, "Limits used"; docs/07, M2). The exact values of the take are on screen; captions can quote them.

## 0:00–0:15 · No failover: the drone falls

**On screen:** Console. Pick "What happens without failover (demo only)", click Run. The standby freezes, then the primary; the altitude line drops; the headline turns to "The drone has crashed". Afterwards: Reset both nodes (not in the video).

**Narration (≈ 30 words):**
> This drone is flown by a computer running Q-N-X. Watch what happens when that computer stops, and nothing takes over. … It falls, and hits the ground in about a second and a half.

**Captions:** "No failover: both computers frozen" · "Ground hit 1.6 s after the primary froze"

## 0:15–0:38 · The idea

**On screen:** a title card ("hover · a failover kit for QNX 8.0"), then the Console's system row (two node cards, the link, the drone) and the "Inject a fault" panel's recovery ladder. The architecture diagram from the "Architecture overview" session can replace the ladder.

**Narration (≈ 45 words):**
> Hover is a failover kit for Q-N-X control applications. Two Q-N-X computers run the same software: one flies, the other shadows it, ready. A recovery ladder decides how far to go: log it, restart the task, hand over on purpose, or let the standby take command.

**Captions:** "Two QNX computers · one in command, one on standby" · "Recovery ladder: log → restart → hand over → take over"

## 0:38–0:46 · It really runs on QNX

**On screen:** a terminal on Node A: `uname -a` (QNX node-a 8.0.0 … x86_64), then `pidin -F "%N %p %J"` (health 50f, control 45f, redundancy 40f, iogw 40f). Show the priorities only once the process-priorities PR is merged and on the nodes.

**Narration (≈ 15 words):**
> Both nodes run Q-N-X eight in virtual machines, as separate processes with real-time priorities.

**Caption:** "QNX 8.0.0 in QEMU · separate processes, real-time priorities"

## 0:46–1:55 · The gauntlet, live on QNX

**On screen:** Scenarios → Gauntlet → Run the gauntlet. The recorder pauses the run after each step below for as long as its narration (the dashboard's "pause after step"), so the footage stays live. Steps 4–6 and 10 play at ×2 or more, labelled. The page scrolls with the run: the top (headline, flight, progress) for steps 1–4, 9 and 10, and the step's own row beside the Handover close-up for steps 5–8. Under step 7 the close-up shows the misses 1, 2, 3 and the takeover column.

| Beat | Narration | Caption |
|---|---|---|
| Start | This is the gauntlet: ten faults in one continuous flight, run from the dashboard. Each step says what should happen before it runs. | "The gauntlet: 10 faults, one flight, no resets" |
| Step 2 | A control task hangs. Health notices within three cycles and restarts just that task. It's back in about twenty-five milliseconds, and node A keeps command. | "Step 2 · task hangs → restarted, back in ~25 ms" |
| Step 3 | Now the task crashes every time it starts. Node A stops trying, gives up command on purpose, and node B takes over. | "Step 3 · crash loop → planned handover A → B" |
| Step 7 | Node B freezes completely. Node A counts three missed heartbeats, one, two, three, and takes command in under a hundred milliseconds. The drone dips just a few centimetres. | "Step 7 · B frozen → A takes over in < 100 ms" |
| Step 8 | Node B wakes up, still believing it's in command. The drone rejects its old epoch, and it stands down. | "Step 8 · stale primary → rejected, stands down" |
| Step 9 | Cut the link between the computers. Node B can't hear node A, but it can see through the drone that A is still flying, so it stays on standby. No split brain. | "Step 9 · link cut → no takeover, no split brain" |
| End | Ten out of ten, in one flight. | "10 / 10 passed" |

## 1:55–2:20 · Why QNX

**On screen:** `node/qnx/glue.c` (its header comment lists `name_attach`, `MsgSend`, `MsgReceive`, `MsgReply`, `MsgSendPulse`, `timer_create`, `ionotify`), then the health process restarting a task (`node/qnx/spawn.c` once the priorities PR is merged).

**Narration (≈ 60 words):**
> Why Q-N-X? Because every part is its own process. When a task fails, Q-N-X lets us restart just that task, in milliseconds, without rebooting the computer. So switching computers becomes the last step, not the first. Check-ins are Q-N-X pulses, so the control loop never waits on the process that watches it.

**Captions:** "Restart a task, not the computer" · "Native QNX message passing and pulses"

## 2:20–2:45 · Results and close

**On screen:** the results table of the committed QNX run (`docs/evidence/`, rendered on GitHub) or the dashboard's totals, then a closing card with the repository address.

**Narration (≈ 50 words):**
> On Q-N-X, the test suite passes three runs in a row, and the gauntlet ten in a row. Every detected takeover lands in under a hundred milliseconds. The code, the run records and the build instructions are on GitHub. Hover: keep flying when a computer fails.

**Captions:** "Suite 3 in a row · gauntlet 10 in a row, on QNX" · "Detected takeover 74–92 ms (limit 100 ms)" · "github.com/littlepaprikalab/hover"
