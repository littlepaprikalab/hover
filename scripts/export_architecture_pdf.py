#!/usr/bin/env python3
"""Export docs/architecture.html to docs/architecture.pdf.

The page is the source of the architecture explainer and the PDF is its
printable copy, checked in beside it. Run this after every change to
docs/architecture.html or docs/diagrams/*.svg, and commit the PDF with the
change.

It also writes docs/architecture.sources.sha256: the checksums of the files
the PDF was exported from. `make docs-check` (part of `make test`) compares
them with the files as they are, so a page or diagram changed without a new
export fails the tests.

Needs Playwright for Python, the version scripts/video pins:
    pip install playwright==1.56.0 && playwright install chromium
Where Playwright's own browser is not installed, pass --chromium <path to a
Chromium or Chrome binary>.

usage: scripts/export_architecture_pdf.py [--chromium PATH]
"""

from __future__ import annotations

import argparse
import hashlib
import pathlib
import sys
import tempfile

from playwright.sync_api import sync_playwright

DOCS = pathlib.Path(__file__).resolve().parent.parent / "docs"
PAGE = DOCS / "architecture.html"
PDF = DOCS / "architecture.pdf"
SUMS = DOCS / "architecture.sources.sha256"

# The page is written as the inside of a document: the published copy is
# wrapped by its host. Give it a standards-mode skeleton for printing.
SKELETON = (
    '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
    '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
    "</head>\n<body>\n{}\n</body>\n</html>\n"
)

# Faces the page loads from Google Fonts. Without them the PDF still renders,
# in fallback fonts, so a missing one is a warning, not an error.
FONTS = ['800 16px "Archivo"', '400 16px "Archivo"', '700 12px "JetBrains Mono"']


def sources() -> list[pathlib.Path]:
    return [PAGE, *sorted((DOCS / "diagrams").glob("*.svg"))]


def write_sums() -> None:
    lines = []
    for path in sources():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.relative_to(DOCS).as_posix()}\n")
    SUMS.write_text("".join(lines), encoding="utf-8")


def export(chromium: str | None) -> None:
    # A file next to the page, so the diagrams' relative paths resolve.
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=DOCS, prefix=".architecture-print-", suffix=".html", delete=False
    ) as tmp:
        tmp.write(SKELETON.format(PAGE.read_text(encoding="utf-8")))
    tmp_path = pathlib.Path(tmp.name)
    try:
        with sync_playwright() as pw:
            browser = (
                pw.chromium.launch(executable_path=chromium) if chromium else pw.chromium.launch()
            )
            page = browser.new_page(color_scheme="light")
            page.emulate_media(media="print", color_scheme="light")
            page.goto(tmp_path.as_uri(), wait_until="networkidle")
            page.evaluate("() => document.fonts.ready.then(() => true)")
            missing = page.evaluate(
                "fs => fs.filter(f => !document.fonts.check(f, 'hover'))", FONTS
            )
            for face in missing:
                print(
                    f"warning: {face} did not load; the PDF uses a fallback font", file=sys.stderr
                )
            page.pdf(
                path=str(PDF),
                prefer_css_page_size=True,
                print_background=True,
                outline=True,
                tagged=True,
            )
            browser.close()
    finally:
        tmp_path.unlink(missing_ok=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--chromium", help="path to a Chromium or Chrome binary to use instead of Playwright's"
    )
    args = ap.parse_args()
    export(args.chromium)
    write_sums()
    print(f"wrote {PDF.relative_to(DOCS.parent)} and {SUMS.relative_to(DOCS.parent)}")


if __name__ == "__main__":
    main()
