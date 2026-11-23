# Demo video: script

The demo video for the Devpost submission (docs/08): under 3:00, public on YouTube, showing the project running on QNX. This is docs/08's shot list turned into a script: what is on screen, what to click, the narration and the captions. Target length 2:40.

- **Voice:** British female narration, generated with ElevenLabs (`eleven_multilingual_v2`), one clip per row below, so each can be retimed or regenerated on its own. The narration is written for the voice: "Q-N-X" spelled out, units in words.
- **Captions:** short on-screen text per beat, plus closed captions for YouTube made from the narration.
- **Recording:** 1920×1080, Chart skin, dashboard tab in full screen (hides the address and bookmarks bars), against the QNX nodes. Record each scene as its own take; speed up waits in the edit.
- **Rules (docs/01):** no music unless you hold the rights; no third-party logos or trademarks on screen (full screen keeps the browser's own bar out of frame).
- **Numbers:** the narration uses rounded figures that hold across all QNX runs (docs/04, "Limits used"; docs/07, M2). The exact values of the take are on screen; captions can quote them.

## 0:00–0:15 · No failover: the drone falls

**On screen:** Console. Pick "What happens without failover (demo only)", click Run. The standby freezes, then the primary; the altitude line drops; the headline turns to "The drone has crashed". Afterwards: Reset both nodes (not in the video).

**Narration (≈ 30 words):**
> This drone is flown by a computer running Q-N-X. Watch what happens when that computer stops, and nothing takes over. … It falls, and hits the ground in about a second and a half.

**Captions:** "No failover: both computers frozen" · "Ground hit 1.6 s after the primary froze"

## 0:15–0:35 · The idea

**On screen:** a title card ("hover · a failover kit for QNX 8.0"), then the Console's system row (two node cards, the link, the drone) and the "Inject a fault" panel's recovery ladder. The architecture diagram from the "Architecture overview" session can replace the ladder.

**Narration (≈ 55 words):**
> Hover is a failover kit for Q-N-X control applications. Two Q-N-X computers run the same software: one flies the drone, the other shadows it, ready to take over. When something goes wrong, a recovery ladder decides how far to go: log it, restart the task, hand over on purpose, or, if a computer goes silent, let the standby take command.

**Captions:** "Two QNX computers · one in command, one on standby" · "Recovery ladder: log → restart → hand over → take over"

## 0:35–0:45 · It really runs on QNX

**On screen:** a terminal on Node A: `uname -a` (QNX node-a 8.0.0 … x86_64), then `pidin -F "%N %p %J"` (health 50f, control 45f, redundancy 40f, iogw 40f). Show the priorities only once the process-priorities PR is merged and on the nodes.

**Narration (≈ 25 words):**
> Both nodes run Q-N-X eight, in virtual machines. Health, control, redundancy and the I-O gateway are separate Q-N-X processes, with real-time priorities.

**Caption:** "QNX 8.0.0 in QEMU · separate processes, real-time priorities"

## 0:45–1:55 · The gauntlet, live on QNX

**On screen:** Scenarios → Gauntlet → Run the gauntlet. Record the whole run (about 30 s with the reset). In the edit, hold on each step below and speed up the rest. For step 7, cut to the Handover close-up: the misses tick 1, 2, 3 and the takeover column lights up.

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
