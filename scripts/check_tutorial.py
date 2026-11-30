#!/usr/bin/env python3
"""Check that the tutorial page matches its code and its recorded runs.

docs/tutorial/README.md quotes code and output. This keeps both honest:

- Every ```c block must be a slice of one of the files in docs/tutorial/code/,
  line for line (indentation may be shifted as a whole). A line that is only
  `/* ... */` stands for lines left out; the parts around it must appear in
  the same file, in order.
- Every ```text block must be output that was really recorded: its lines must
  appear, in order, in docs/tutorial/run.log (written by
  scripts/tutorial_check.sh on a QNX node) or docs/tutorial/setup.log (the
  target set-up of step 0).
- Every relative link on the page must point at a file that exists.

Other blocks (```sh commands, the plain ``` diagram) are not checked.
Run by `make docs-check`, part of `make test`.

usage: scripts/check_tutorial.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TUTORIAL = ROOT / "docs" / "tutorial"
PAGE = TUTORIAL / "README.md"
CODE = sorted((TUTORIAL / "code").glob("*.[ch]"))
LOGS = [TUTORIAL / "run.log", TUTORIAL / "setup.log"]
ELISION = "/* ... */"

Line = tuple[int, str]  # (indentation relative to the block, text without it)


def blocks(page: str) -> list[tuple[str, int, list[str]]]:
    """The fenced blocks of the page: (info string, first line number, lines)."""
    found = []
    lines = page.splitlines()
    i = 0
    while i < len(lines):
        m = re.match(r"^```(\S*)\s*$", lines[i])
        if m:
            start = i + 1
            j = start
            while j < len(lines) and lines[j].rstrip() != "```":
                j += 1
            found.append((m.group(1), start + 1, lines[start:j]))
            i = j
        i += 1
    return found


def shape(lines: list[str]) -> list[Line]:
    """Lines as (relative indentation, stripped text); blank lines kept as (0, "")."""
    widths = [len(s) - len(s.lstrip()) for s in lines if s.strip()]
    base = min(widths, default=0)
    return [(len(s) - len(s.lstrip()) - base, s.strip()) if s.strip() else (0, "") for s in lines]


def find(chunk: list[Line], text: list[str], start: int) -> int:
    """Where `chunk` appears in `text` at or after `start`, with any uniform shift; -1 if not."""
    n = len(chunk)
    for i in range(start, len(text) - n + 1):
        if shape(text[i : i + n]) == chunk:
            return i + n
    return -1


def check_code(lineno: int, body: list[str], sources: dict[Path, list[str]]) -> str | None:
    parts, part = [], []
    for s in body:
        if s.strip() == ELISION:
            parts.append(part)
            part = []
        else:
            part.append(s)
    parts.append(part)
    chunks = [shape(p) for p in parts]
    for text in sources.values():
        pos = 0
        for chunk in chunks:
            # Trim blank lines at the edges of each part: an elision may sit between paragraphs.
            while chunk and chunk[0] == (0, ""):
                chunk = chunk[1:]
            while chunk and chunk[-1] == (0, ""):
                chunk = chunk[:-1]
            if not chunk:
                continue
            pos = find(shape_rebase(chunk), text, pos)
            if pos < 0:
                break
        else:
            return None
    return f"line {lineno}: C block is not a slice of any file in docs/tutorial/code/"


def shape_rebase(chunk: list[Line]) -> list[Line]:
    """Re-base indentation after edge blank lines were trimmed."""
    base = min((w for w, s in chunk if s), default=0)
    return [(w - base, s) if s else (0, "") for w, s in chunk]


def check_text(lineno: int, body: list[str], logs: dict[Path, list[str]]) -> str | None:
    want = [s.rstrip() for s in body if s.strip()]
    for text in logs.values():
        have = [s.rstrip() for s in text]
        pos = 0
        for w in want:
            try:
                pos = have.index(w, pos) + 1
            except ValueError:
                break
        else:
            return None
    return f"line {lineno}: output block is not in docs/tutorial/run.log or setup.log, in order"


def check_links(page: str) -> list[str]:
    errors = []
    for m in re.finditer(r"\]\(([^)#\s]+)(#[^)]*)?\)", page):
        target = m.group(1)
        if re.match(r"^[a-z]+:", target):
            continue
        if not (TUTORIAL / target).resolve().exists():
            lineno = page.count("\n", 0, m.start()) + 1
            errors.append(f"line {lineno}: link to {target}, which does not exist")
    return errors


def main() -> int:
    page = PAGE.read_text()
    sources = {p: p.read_text().splitlines() for p in CODE}
    logs = {p: p.read_text().splitlines() for p in LOGS if p.exists()}
    errors = check_links(page)
    counts = {"c": 0, "text": 0}
    for info, lineno, body in blocks(page):
        if info == "c":
            counts["c"] += 1
            error = check_code(lineno, body, sources)
        elif info == "text":
            counts["text"] += 1
            error = check_text(lineno, body, logs)
        else:
            continue
        if error:
            errors.append(error)
    for e in errors:
        print(f"docs/tutorial/README.md {e}", file=sys.stderr)
    if errors:
        return 1
    print(f"tutorial: {counts['c']} code and {counts['text']} output blocks match")
    return 0


if __name__ == "__main__":
    sys.exit(main())
