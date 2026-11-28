"""The user docs' relative links lead somewhere (plan m8 M8.6): files exist and anchors name a heading.

A link (`[text](target)`, an image `![alt](target)`) outside a fenced code block counts. Links
with a scheme (`https:` and the like) are not followed. A relative target must name a file or folder
of the repository; its `#anchor`, and a bare `#anchor`, must be the GitHub anchor of a heading in
the Markdown file it points to.
"""

import re
from collections import Counter
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
# The user docs whose links are checked.
DOCS = ("README.md", "docs/cli.md")
# A Markdown link or image: its target up to the closing parenthesis (no spaces in targets).
LINK = re.compile(r"!?\[[^\]]*\]\((?P<target>[^)\s]+)\)")
# A target with a URL scheme (`https:` and the like): not checked.
SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
# A heading (`#` to `######` and its text).
HEADING = re.compile(r"^#{1,6}\s+(?P<text>.+?)\s*#*\s*$")
# The start or end of a fenced code block.
FENCE = re.compile(r"^\s*(```|~~~)")
# Characters GitHub drops from a heading's anchor (everything but word characters, spaces and hyphens).
DROPPED = re.compile(r"[^\w\- ]")


def prose_lines(path: Path) -> list[str]:
    """Return the file's lines outside fenced code blocks."""
    lines: list[str] = []
    fenced = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if FENCE.match(line):
            fenced = not fenced
        elif not fenced:
            lines.append(line)
    return lines


def github_anchor(heading: str) -> str:
    """Return the anchor GitHub gives a heading: lower case, punctuation dropped, spaces as hyphens."""
    return DROPPED.sub("", heading.strip().lower()).replace(" ", "-")


def anchors(path: Path) -> set[str]:
    """Return the anchors of the file's headings; a repeated anchor also gets `-1`, `-2`, ... as GitHub numbers them."""
    seen: Counter[str] = Counter()
    found: set[str] = set()
    for line in prose_lines(path):
        heading = HEADING.match(line)
        if heading is None:
            continue
        anchor = github_anchor(heading["text"])
        found.add(f"{anchor}-{seen[anchor]}" if seen[anchor] else anchor)
        seen[anchor] += 1
    return found


def _link_targets(doc: Path) -> list[str]:
    """Return the targets of the doc's links outside fenced code blocks, except those with a scheme."""
    found = [match["target"] for line in prose_lines(doc) for match in LINK.finditer(line)]
    return [target for target in found if not SCHEME.match(target)]


def _problem(doc: Path, target: str) -> str | None:
    """Return why a relative link of the doc leads nowhere, or None."""
    path_part, _, anchor = target.partition("#")
    linked = (doc.parent / path_part).resolve() if path_part else doc
    if not linked.exists():
        return "no such file"
    if anchor and (linked.suffix != ".md" or anchor not in anchors(linked)):
        return "no heading with that anchor"
    return None


def broken_links(doc: Path) -> list[str]:
    """Return each relative link of the doc whose file or anchor is not there, with the reason."""
    problems = ((target, _problem(doc, target)) for target in _link_targets(doc))
    return [f"{target}: {problem}" for target, problem in problems if problem is not None]


@pytest.mark.parametrize("name", DOCS)
def test_relative_links_lead_somewhere(name: str) -> None:
    """Every relative link of the doc names an existing file, and its anchor a heading there."""
    assert broken_links(REPO_ROOT / name) == []


def test_github_anchors() -> None:
    """Headings become GitHub's anchors: code marks and punctuation dropped, underscores kept."""
    shown = [github_anchor(text) for text in ("Several computers on one bucket", "`scan_tree`", "Exit codes (CLI)")]
    assert shown == ["several-computers-on-one-bucket", "scan_tree", "exit-codes-cli"]
