# scripts/video/

Records and edits the demo video (`docs/video/script.md`) from a running rig: the footage is the dashboard itself, driven by a script, so the video can be made again after any change.

| File | What it does |
|---|---|
| `record.py` | Drives the dashboard in headless Chromium and captures it (Chrome's screencast, 1920×1080), with its own WebSocket to the rig for the run's events and the drone's altitude. Takes: `baseline` (no failover), `gauntlet` (paused after each narrated step for as long as its narration), each followed by its drone view; `drones` (redraws both drone views from the recorded takes, without flying again); `cards` (title, explainer, terminal, inside one node, code, results); `captions` (labels, karaoke subtitles). A camera zooms the page (a CSS transform) to what the narration is about. |
| `assemble.py` | Cuts the takes to the narration with ffmpeg: `hover-demo.mp4`, `hover-demo.srt` (YouTube closed captions), `edit.json` (every cut). |
| `plan.py` | The edit: beats, word timings, the recorder's clicks and pauses, the on-screen captions. Both scripts use it. |
| `voice.py` | Regenerates the narration clips from `docs/video/script.md` with ElevenLabs (voice Lily; `ELEVENLABS_API_KEY` from the environment) and tightens long pauses. |
| `narration.py` | Rebuilds `docs/video/narration/narration.json` (word timings) after a clip is regenerated: `--whisper` uses Whisper's word timestamps (`pip install faster-whisper`), otherwise an estimate from the pauses. Needs ffmpeg. |
| `cards/` | The cards and captions as one HTML page in the dashboard's skin tokens. |

## Record on QNX

On `qnx-dev`, with both QEMU nodes up and the rig serving the dashboard (`python3 -m rig serve`):

```bash
python3 -m venv ~/videovenv
~/videovenv/bin/pip install -r scripts/video/requirements.txt
~/videovenv/bin/playwright install chromium
sudo apt-get install -y ffmpeg
~/videovenv/bin/python scripts/video/record.py --out video --node-shell "ssh node-a" --runs runs
python3 scripts/video/assemble.py --out video
```

`record.py` takes about 4 minutes. It runs the baseline demo once and the gauntlet until one passes (`--takes`, default 3), so the video's numbers come from a passing run on the QNX nodes. It lowers its own and Chromium's priority (`--nice 10`) so the browser does not take CPU from the nodes or the rig. The terminal card shows the real output of `uname -a` and `pidin` on node A (through `--node-shell`), and the results card shows the figures the narration says (`plan.RESULTS`); the recorder counts the QNX run records in `--runs`, leaving out runs with tightened limits (`--limit`), and warns if they no longer back those figures.

`assemble.py` takes about 3 minutes. The output is in `video/`, which git ignores.

**Other skins.** `--skin logbook` or `--skin placard` records the same video in the dashboard's other skins (docs/05); give each its own `--out` (for example `video-logbook`), and `assemble.py --out video-logbook` cuts it. The frame around the dashboard and the scene dips take the recorded skin's page colour (`plan.page_colour`, read from `dashboard/css/skins.css`), and the highlight rings its ring colour (`plan.RING_COLOURS`: gold on Chart and Logbook, blue on Placard's yellow page). The submitted video is the Logbook cut (docs/08); `record.py` defaults to Chart.

## Local preview

The same commands work against Linux local mode (`python3 -m rig local --serve`). Leave out `--node-shell`: every frame then carries a "LOCAL PREVIEW · Linux nodes, not QNX" label, and the terminal card shows Linux. The preview is for checking the edit. Only footage from the QNX nodes goes in the submitted video (docs/08).

## How the edit works

- **Layout.** Dashboard scenes show the dashboard at full height on the left 80% (recorded at 1920×1350, `plan.DASH_VIEW`, and scaled by 0.8) and the simulated drone in the full-height strip to its right. The subtitles float over the bottom on their own backgrounds, with no band; the camera keeps what it frames above them (`CAPTION_ZONE`), and the opening shots include the logo so it is never cut at the left edge. Cards (title, explainer, terminal, inside one node, code, results) fill the frame. No screen is shorter than 3 s, so every card can be read: there are no chapter cards, and the title card ("a failover kit for QNX 8.0") stays up while the narration says what hover is.
- **The drone view is data, not animation.** The recorder logs the rig's altitude stream and, from each snapshot, which computer the drone obeys and whether it has crashed; the drone card replays exactly that in sync with the footage, coloured by the commanding computer (A blue, B amber, as in the explainer). On top of the data it looks alive: while commanded it hovers with a gentle sway, bob and tilt and its rotors spin (opposite ways); with no commands the plant idles the motors, so the rotors slow and the wobble stops as it falls; crashed, it lies tilted with the rotors stopped. The explainer's drone hovers the same way.
- **Timing comes from the narration.** `narration.json` holds when each word is spoken, from Whisper's word timestamps matched to the script (`narration.py --whisper`). The recorder's cues, the karaoke subtitles and the SRT all use it. Each beat is its clip plus 0.4 s before and 0.5 s after (2.4 s after the opening, so the crash is on screen).
- **The footage is live.** The recorder pauses the gauntlet after each narrated step for the length of that step's beat (the dashboard's own "pause after step"), so the dashboard keeps updating under the narration. The run is still one flight with no resets. The only held frame is the end of the baseline demo, where the rig puts the drone back on its stand about a second after the crash.
- **Highlights are drawn into the page.** At each cue in `plan.RINGS`, the recorder draws a ring around the element the narration names, in page coordinates, so it moves with the camera. In the gauntlet the cues count from each narrated step's start; in the opening, from the calm flight the edit starts on (`calm_from`).
- **Finish.** Scene changes dip briefly to the page colour; the narration is levelled to −16 LUFS.
- **Speed-ups are labelled.** Steps 4–6 and step 10 play faster, with a "×N speed" badge on screen.
- **Captions quote the take.** The script's on-screen captions use the measured values of the recorded run (restart, takeover, time to the ground). The narration keeps the rounded figures that hold across all QNX runs.
