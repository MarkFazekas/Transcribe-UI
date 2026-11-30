"""Catalog entry of the launch's GPU cost question (`launch_gpu_cost`, plans/secure-gpus.md §7).

Its details hold one figure per GPU above the cost line (`gpu_names`, `per_hundred_hours_usd`,
`extra_percent`, in order), which a template cannot pair up, so the text is built here with the
amounts as the active language writes them and returned with its braces escaped (it is a template).
"""

from pydantic import JsonValue

from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.codes import Details
from transcribe_ui.i18n.formats import format_number
from transcribe_ui.runs.constants import COST_DECIMALS

# One GPU above the line: its name, its cost per 100 h of audio and how many percent above the cheapest.
type Figure = tuple[str, str, str]


def gpu_cost_text(details: Details) -> str:
    """Return the cost question: the GPUs above the line with their figures, then what that means."""
    figures = _figures(details)
    fields = {
        "cheapest": str(details.get("cheapest_name")),
        "cheapest_cost": _usd(details.get("cheapest_per_hundred_hours_usd")),
        "ratio": str(details.get("ratio_percent")),
    }
    head = _head(figures, fields)
    tail = tr(
        "The machine starts on the first free GPU from the top; if none is free, it waits for all the checked "
        "GPUs and takes the first that frees up, which may be a dearer one. Start anyway?",
    )
    text = f"{head} {tail}"
    return text.replace("{", "{{").replace("}", "}}")


def _head(figures: list[Figure], fields: dict[str, str]) -> str:
    if len(figures) == 1:
        return _one(figures[0], fields)
    return _several(figures, fields)


def _one(figure: Figure, fields: dict[str, str]) -> str:
    name, cost, extra = figure
    template = tr(
        "The {gpu} costs more than {ratio}% above the {cheapest} per 100 h of audio (${cost}, +{extra}%, "
        "against ${cheapest_cost}).",
    )
    return template.format_map({**fields, "gpu": name, "cost": cost, "extra": extra})


def _several(figures: list[Figure], fields: dict[str, str]) -> str:
    names = [name for name, _cost, _extra in figures]
    each = [_each(figure) for figure in figures]
    earlier = tr(", the ").join(names[:-1])
    last = "".join(names[-1:])
    gpus = tr("{earlier} and the {last}").format_map({"earlier": earlier, "last": last})
    template = tr(
        "The {gpus} cost more than {ratio}% above the {cheapest} per 100 h of audio ({figures}; against "
        "${cheapest_cost}).",
    )
    return template.format_map({**fields, "gpus": gpus, "figures": "; ".join(each)})


def _each(figure: Figure) -> str:
    name, cost, extra = figure
    return tr("{gpu} ${cost}, +{extra}%").format_map({"gpu": name, "cost": cost, "extra": extra})


def _figures(details: Details) -> list[Figure]:
    names = [str(name) for name in _entries(details, "gpu_names")]
    costs = [_usd(cost) for cost in _entries(details, "per_hundred_hours_usd")]
    extras = [str(extra) for extra in _entries(details, "extra_percent")]
    return list(zip(names, costs, extras, strict=False))


def _entries(details: Details, key: str) -> list[JsonValue]:
    """Return the entries of a list detail (an absent or other value: none)."""
    found = details.get(key)
    return found if isinstance(found, list) else []


def _usd(cost: JsonValue) -> str:
    """Return a dollar amount as the active language writes it (two decimals)."""
    if isinstance(cost, int | float):
        return format_number(float(cost), COST_DECIMALS)
    return ""
