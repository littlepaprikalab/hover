"""The dashboard's files hang together: everything index.html and the modules load exists.

No JavaScript toolchain is needed (CLAUDE.md keeps the rig's dependencies few), so this only
checks references; the dashboard is exercised against the server in a browser by hand.
"""

from __future__ import annotations

import re
from pathlib import Path

DASHBOARD = Path(__file__).resolve().parents[2] / "dashboard"


def test_index_references_exist() -> None:
    html = (DASHBOARD / "index.html").read_text()
    refs = re.findall(r'(?:src|href)="([^"#:]+)"', html)
    local = [r for r in refs if not r.startswith("//")]
    assert "js/app.js" in local and "css/app.css" in local
    for ref in local:
        assert (DASHBOARD / ref).is_file(), ref


def test_module_imports_exist() -> None:
    for js in (DASHBOARD / "js").glob("*.js"):
        for target in re.findall(r'from "(\./[^"]+)"', js.read_text()):
            assert (js.parent / target).resolve().is_file(), f"{js.name} imports {target}"


def test_every_screen_in_the_nav_has_a_section() -> None:
    html = (DASHBOARD / "index.html").read_text()
    nav = set(re.findall(r'class="nav-btn" href="#(\w+)"', html))
    screens = set(re.findall(r'class="screen" id="screen-(\w+)"', html))
    assert nav == screens == {"console", "scenarios", "timeline", "settings"}
