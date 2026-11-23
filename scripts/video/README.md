# scripts/video/

Records and edits the demo video (`docs/video/script.md`) from a running rig: the footage is the dashboard itself, driven by a script, so the video can be made again after any change.

| File | What it does |
|---|---|
| `record.py` | Drives the dashboard in headless Chromium and captures it (Chrome's screencast, 1920×1080), with its own WebSocket to the rig for the run's events. Takes: `console` (system row, recovery ladder), `baseline` (no failover), `gauntlet` (paused after each narrated step for as long as its narration), `cards` (title, terminal, code, results), `captions`. |
| `assemble.py` | Cuts the takes to the narration with ffmpeg: `hover-demo.mp4`, `hover-demo.srt` (YouTube closed captions), `edit.json` (every cut). |
| `plan.py` | The edit: beats, word timings, the recorder's clicks and pauses, the on-screen captions. Both scripts use it. |
| `narration.py` | Rebuilds `docs/video/narration/narration.json` (word timings) after a clip is regenerated. Needs ffmpeg. |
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

`record.py` takes about 4 minutes. It runs the baseline demo once and the gauntlet until one passes (`--takes`, default 3), so the video's numbers come from a passing run on the QNX nodes. It lowers its own and Chromium's priority (`--nice 10`) so the browser does not take CPU from the nodes or the rig. The terminal card shows the real output of `uname -a` and `pidin` on node A (through `--node-shell`), and the results card counts the QNX run records in `--runs`, leaving out runs with tightened limits (`--limit`).

`assemble.py` takes about 3 minutes. The output is in `video/`, which git ignores.

## Local preview

The same commands work against Linux local mode (`python3 -m rig local --serve`). Leave out `--node-shell`: every frame then carries a "LOCAL PREVIEW · Linux nodes, not QNX" label, and the terminal card shows Linux. The preview is for checking the edit. Only footage from the QNX nodes goes in the submitted video (docs/08).

## How the edit works

- **Timing comes from the narration.** `narration.json` estimates when each word is spoken: the clip's pauses are matched to its punctuation, and the words in between are spread by length. That is close enough for captions and cues, though it is not forced alignment. Each beat is its clip plus 0.5 s before and 0.7 s after.
- **The footage is live.** The recorder pauses the gauntlet after each narrated step for the length of that step's beat (the dashboard's own "pause after step"), so the dashboard keeps updating under the narration. The run is still one flight with no resets. The only held frame is the end of the baseline demo, where the rig puts the drone back on its stand about a second after the crash.
- **Speed-ups are labelled.** Steps 4–6 and step 10 play faster, with a "×N speed" badge on screen.
- **Captions quote the take.** The script's on-screen captions use the measured values of the recorded run (restart, takeover, time to the ground). The narration keeps the rounded figures that hold across all QNX runs.
