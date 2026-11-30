"""The user docs' relative links lead somewhere (plan m8 M8.6): files exist and anchors name a heading.

A link (`[text](target)`, `[text](target "title")`, an image `![alt](target)`) outside fenced code
blocks and inline code spans counts. Links with a scheme (`https:` and the like) are not followed. A
relative target must name a file or folder of the repository; its `#anchor`, and a bare `#anchor`,
must be the GitHub anchor of a heading in the Markdown file it points to.

Known limits of this small parser (the docs do not use these forms; extend it when they do): a
target containing `)` or a space, a title in `'...'` or `(...)`, an image nested in a link's
text, reference-style links (`[text][ref]`), code spans that run over a line end, links from
the repository root (`/docs/x.md`, read as an absolute path), and an anchor on a target that is
not Markdown (`file.py#L10`, reported as a missing heading).
"""

import re
from collections import Counter
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
# The user docs whose links are checked.
DOCS = ("README.md", "docs/cli.md", "docs/gpus.md")
# A Markdown link or image: its target (no spaces in targets), then an optional quoted title.
LINK = re.compile(r"!?\[[^\]]*\]\((?P<target>[^)\s]+)(?:\s+\"[^\"]*\")?\)")
# An inline code span: a run of "`" marks, its text, the same run again.
CODE_SPAN = re.compile(r"(`+)(?:.+?)\1")
# A target with a URL scheme (`https:` and the like): not checked.
SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
# A heading (`#` to `######` and its text).
HEADING = re.compile(r"^#{1,6}\s+(?P<text>.+?)\s*#*\s*$")
# A fence line: up to three spaces, then three or more "`" or "~" marks, then the rest.
FENCE = re.compile(r"^ {0,3}(?P<fence>`{3,}|~{3,})(?P<rest>.*)$")
# Characters GitHub drops from a heading's anchor (everything but word characters, spaces and hyphens).
DROPPED = re.compile(r"[^\w\- ]")


def _closes(fence: str, line: str) -> bool:
    """Return whether the line closes the block `fence` opened: the same character, at least as many, nothing after."""
    match = FENCE.match(line)
    if match is None or match["rest"].strip():
        return False
    closing = match["fence"]
    return closing[0] == fence[0] and len(closing) >= len(fence)


def outside_fences(path: Path) -> list[str]:
    """Return the file's lines outside fenced code blocks."""
    lines: list[str] = []
    fence: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if fence is not None:
            fence = None if _closes(fence, line) else fence
            continue
        opening = FENCE.match(line)
        if opening is not None:
            fence = opening["fence"]
            continue
        lines.append(line)
    return lines


def prose_lines(path: Path) -> list[str]:
    """Return the file's lines outside fenced code blocks, without their inline code spans."""
    return [CODE_SPAN.sub("", line) for line in outside_fences(path)]


def github_anchor(heading: str) -> str:
    """Return the anchor GitHub gives a heading: lower case, punctuation dropped, spaces as hyphens."""
    return DROPPED.sub("", heading.strip().lower()).replace(" ", "-")


def anchors(path: Path) -> set[str]:
    """Return the anchors of the file's headings; a repeated anchor also gets `-1`, `-2`, ... as GitHub numbers them."""
    seen: Counter[str] = Counter()
    found: set[str] = set()
    for line in outside_fences(path):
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
    broken = broken_links(REPO_ROOT / name)
    assert not broken, broken


def test_readme_links_gpu_page() -> None:
    """The README links the GPU speeds and costs page on one line, so the link check sees it."""
    assert "docs/gpus.md" in _link_targets(REPO_ROOT / "README.md")


def test_github_anchors() -> None:
    """Headings become GitHub's anchors: code marks and punctuation dropped, underscores kept."""
    shown = [github_anchor(text) for text in ("Several computers on one bucket", "`scan_tree`", "Exit codes (CLI)")]
    assert shown == ["several-computers-on-one-bucket", "scan_tree", "exit-codes-cli"]


def test_titles_fences_spans_and_repeats(tmp_path: Path) -> None:
    """A titled link counts; links in fences (closed only by their own kind) or code spans do not; repeats get `-1`."""
    doc = tmp_path / "doc.md"
    lines = (
        "# Doc",
        "## Part",
        "## Part",
        '[a](#part "A title") [b](#part-1) [c](#part-2) `[d](gone.md)`',
        "~~~~",
        "```",
        "[e](gone.md)",
        "~~~~",
        "[f](missing.md)",
    )
    doc.write_text("\n".join(lines), encoding="utf-8")
    assert broken_links(doc) == ["#part-2: no heading with that anchor", "missing.md: no such file"]


@pytest.mark.parametrize("name", DOCS)
def test_no_latest_download_link_to_a_macos_file(name: str) -> None:
    """A release may lack the macOS files (their legs may get no runner), so `latest/download` would 404 for them."""
    text = (REPO_ROOT / name).read_text(encoding="utf-8")
    assert not re.findall(r"/releases/latest/download/transcribe-ui-macos-", text)
