# Dashboard mockups

Reference designs for the dashboard, from the owner's design canvas. **`docs/05-dashboard.md` is the spec; where these mockups disagree with it, follow the spec.**

| File | Screen | Mockup in the canvas |
|---|---|---|
| `console-chart.dc.html` | Console, Chart skin | H · Light skin: Chart |
| `gauntlet.dc.html` | Gauntlet run | I · Gauntlet run |

PNG exports of the same screens will be added here as `console-chart.png` and `gauntlet.png`.

## How to read the `.dc.html` files

They are design-canvas components and need the canvas runtime to display, so they will not render if opened directly in a browser. Read them as source:

- Layout and text are plain HTML with inline styles.
- `{{t.…}}` values are skin tokens; their values are in the `skins()` function in each file's script, and in `docs/05-dashboard.md` → "Skins".
- Repeated rows (processes, events, grid cells, steps) are built in `renderVals()` from small arrays: those arrays show the intended data shape.
- The skin switcher and the scenario and handover buttons work in the canvas; that interaction is what the real dashboard should do.

## Known differences from the spec

- **Sample data.** Every number is illustrative. Real altitude dips will be centimetres, not 0.2 m.
- **Gauntlet length.** The mockup shows nine steps. The spec has ten: step 8 resumes the frozen node before the link cut.
- **Link cut outcome.** The console mockup expects a takeover when the link is cut. The spec expects **no** takeover (the standby sees through the plant that the primary is still commanding).
- **Navigation, Timeline and Settings** are placeholders in the mockups.
