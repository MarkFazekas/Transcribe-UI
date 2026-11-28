"""The command-line reference (`docs/cli.md`) documents every request action and every request field."""

import re
from pathlib import Path
from typing import Final, get_args

from pydantic import BaseModel

from transcribe_ui.api.classes import Request

# The reference document at the repository root.
REFERENCE: Final = Path(__file__).resolve().parents[3] / "docs" / "cli.md"
# A level 2 or level 3 heading: it ends the section of the request above it.
HEADING: Final = re.compile(r"^#{2,3} ", re.MULTILINE)
# The heading of a request's section: three hashes and the action in grave accents.
ACTION_HEADING: Final = re.compile(r"^### `([^`]+)`\s*$", re.MULTILINE)


def _request_models() -> dict[str, type[BaseModel]]:
    """Return every request model of the `Request` union by its `action`."""
    union = get_args(Request.__value__)[0]
    models: dict[str, type[BaseModel]] = {}
    for model in get_args(union):
        models[get_args(model.model_fields["action"].annotation)[0]] = model
    return models


def _sections(text: str) -> dict[str, list[str]]:
    """Return the text of the section of each action heading, by action (a repeated heading adds a section)."""
    sections: dict[str, list[str]] = {}
    for found in ACTION_HEADING.finditer(text):
        following = HEADING.search(text, found.end())
        start = found.end()
        end = len(text) if following is None else following.start()
        sections.setdefault(found.group(1), []).append(text[start:end])
    return sections


def test_reference_has_one_section_per_request_action() -> None:
    """Every action of the `Request` union has exactly one section, and no section names another action."""
    sections = _sections(REFERENCE.read_text(encoding="utf-8"))
    actions = set(_request_models())
    missing = sorted(actions - set(sections))
    unknown = sorted(set(sections) - actions)
    repeated = sorted(action for action, found in sections.items() if len(found) > 1)
    assert not missing, f"docs/cli.md has no heading of the form ### `action` for: {missing}"
    assert not unknown, f"docs/cli.md has headings for actions that do not exist: {unknown}"
    assert not repeated, f"docs/cli.md has more than one heading for: {repeated}"


def test_reference_names_every_request_field() -> None:
    """Each request's section mentions each field of the request model as `field` (the `action` excepted)."""
    sections = _sections(REFERENCE.read_text(encoding="utf-8"))
    undocumented: dict[str, list[str]] = {}
    for action, model in _request_models().items():
        text = "".join(sections.get(action, []))
        fields = [field for field in model.model_fields if field != "action" and f"`{field}`" not in text]
        if fields:
            undocumented[action] = sorted(fields)
    assert not undocumented, f"docs/cli.md does not mention these request fields in their section: {undocumented}"
