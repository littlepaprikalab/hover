# dashboard/

Static HTML, CSS and JavaScript served by the rig at `http://<host>:8080/`. No build step, no framework, no dependencies. Spec: `docs/05-dashboard.md`; messages: `docs/03-interfaces.md` ("JSON: dashboard WebSocket"); reference designs: `docs/mockups/`.

```
cd rig
python3 -m rig local --serve      # local nodes; open http://localhost:8080/
python3 -m rig serve              # QEMU nodes already running
```

The dashboard only displays and sends commands. Every pass/fail, measurement and generated sentence comes from the rig (`rig/rig/server.py`, `story.py`, `explain.py`).

| File | What it does |
|---|---|
| `index.html` | Header, navigation, one `<section>` per screen |
| `css/skins.css` | Chart, Logbook and Placard as custom properties on `:root[data-skin]` (docs/05, "Skins"); the choice is remembered per browser |
| `css/app.css` | Layout and components, using only the tokens; motion off under `prefers-reduced-motion` |
| `js/store.js` | The WebSocket (retries every 2 s) and everything the rig has sent |
| `js/console.js` | Console screen: status line, system row, how did it go, cycle grid, event log, inject panel |
| `js/scenarios.js` | Scenarios screen (`#scenarios/gauntlet`, `#scenarios/suite`): flight timeline, totals, handover close-up, steps with live checks, pause, stop |
| `js/grid.js` | The cycle grid, from a `cycle_record` |
| `js/format.js` | Units, relative times, and how each event reads in the log |
| `js/dom.js` | DOM helpers; text always goes in as text, never as HTML |
| `js/app.js` | Routing (`#console`, `#scenarios`, `#timeline`, `#settings`), skin picker, banners |

Fonts (Archivo, JetBrains Mono, Courier Prime; SIL OFL) load from Google Fonts. Offline, the page falls back to system fonts and still works.
