"""The GPU choice of a launch: each candidate's price and figures, their order and the cost line (plans/secure-gpus.md §7).

- Prices: one catalog read gives every candidate's Secure price; a candidate the catalog does
  not list (or lists without a usable price: none, not finite, zero or below), or a catalog that
  cannot be read, uses its fallback price with a note, never an error.
- The order: by the cost per 100 h of audio, price x (`EXPECTED_STARTUP_S` + `HUNDRED_HOURS_AUDIO_S`
  x `EXPECTED_REAL_TIME_FACTOR` / speed factor), cheapest first; equal figures keep the list's
  order. The figure is computed exactly (fractions of the decimal prices and factors), so the
  order and the cost line never depend on float rounding.
- The cheapest is always checked; the others when the request names them (an id that is not a
  candidate is refused before, `runs/estimate.py` `require_known`).
- The cost line: an option is above it when its figure x 10 > the cheapest's x 13
  (`COST_CONFIRM_RATIO`, strictly).
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction

from transcribe_ui.runpod.account import CatalogApi
from transcribe_ui.runpod.classes import GpuCandidate
from transcribe_ui.runpod.errors import RunpodApiError
from transcribe_ui.runs.classes import CostEstimate, GpuOption
from transcribe_ui.runs.constants import (
    COST_CONFIRM_RATIO,
    COST_RATIO_DECIMALS,
    EXPECTED_REAL_TIME_FACTOR,
    EXPECTED_STARTUP_S,
    HUNDRED_HOURS_AUDIO_S,
    HUNDRED_HOURS_DECIMALS,
    PERCENT,
    SECONDS_PER_HOUR,
)

# Why a candidate uses its fallback price, when the catalog could not be read at all.
UNREADABLE_NOTE = "The Runpod price list could not be read; the estimate uses the usual price."
# The same, for the overall range of several GPUs.
UNREADABLE_NOTE_PLURAL = "The Runpod price list could not be read; the estimate uses the usual prices."


@dataclass(frozen=True)
class Priced:
    """A candidate with the price a plan uses for it and its exact cost per 100 h of audio."""

    candidate: GpuCandidate
    # The price per hour (USD), exact, and whether the catalog gave it (else the fallback).
    price: Fraction
    from_catalog: bool
    hundred_hours: Fraction

    @property
    def gpu_type_id(self) -> str:
        """Return the candidate's GPU type id."""
        return self.candidate.gpu_type_id

    @property
    def speed_factor(self) -> float:
        """Return the speed factor as the responses and the payload keep it."""
        return float(self.candidate.speed_factor)

    @property
    def price_usd(self) -> float:
        """Return the price as the responses and the payload keep it."""
        return float(self.price)

    def note(self, *, catalog_read: bool) -> str | None:
        """Return why this candidate uses its fallback price (None with the catalog's)."""
        if self.from_catalog:
            return None
        if not catalog_read:
            return UNREADABLE_NOTE
        return f"The Runpod price list does not list the {self.candidate.name}; the estimate uses its usual price."


@dataclass(frozen=True)
class Prices:
    """The catalog's Secure prices by GPU type id, as read once for a plan (None: the catalog could not be read)."""

    listed: Mapping[str, float] | None

    @classmethod
    def read(cls, catalog: CatalogApi) -> "Prices":
        """Read the catalog once; a failure gives every candidate its fallback (a cancelled request still stops)."""
        try:
            return cls(catalog.secure_prices())
        except RunpodApiError:
            return cls(None)

    @property
    def readable(self) -> bool:
        """Return whether the catalog could be read."""
        return self.listed is not None

    def priced(self, gpus: Iterable[GpuCandidate]) -> tuple[Priced, ...]:
        """Return the candidates priced, cheapest per 100 h of audio first (a stable order)."""
        found = [self._priced(candidate) for candidate in gpus]
        return tuple(sorted(found, key=lambda each: each.hundred_hours))

    def _priced(self, candidate: GpuCandidate) -> Priced:
        catalog = self.listed or {}
        listed = catalog.get(candidate.gpu_type_id)
        usable = listed is not None and math.isfinite(listed) and listed > 0
        price = Fraction(repr(listed)) if usable else Fraction(candidate.fallback_price_usd)
        hundred_hours = hundred_hours_usd(price, Fraction(candidate.speed_factor))
        return Priced(candidate, price, from_catalog=usable, hundred_hours=hundred_hours)


def hundred_hours_usd(price: Fraction, speed_factor: Fraction) -> Fraction:
    """Return the cost of 100 h of audio, exactly: one typical start-up plus 100 h at the typical pace there."""
    work_s = HUNDRED_HOURS_AUDIO_S * Fraction(str(EXPECTED_REAL_TIME_FACTOR)) / speed_factor
    return price * (EXPECTED_STARTUP_S + work_s) / SECONDS_PER_HOUR


def checked_ids(ordered: Sequence[Priced], gpu_types: Iterable[str]) -> tuple[str, ...]:
    """Return the checked GPU type ids in the plan's order: the cheapest always, the others when named."""
    named = frozenset(gpu_types)
    ids = [each.gpu_type_id for each in ordered]
    others = [gpu_type for gpu_type in ids[1:] if gpu_type in named]
    return (*ids[:1], *others)


def above_cost_ratio(option: Fraction, cheapest: Fraction) -> bool:
    """Return whether the option's cost per 100 h is more than `COST_CONFIRM_RATIO` times the cheapest's (exact)."""
    return option > cheapest * Fraction(COST_CONFIRM_RATIO)


@dataclass(frozen=True)
class OptionFigures:
    """What an option shows besides its price and speed: its cost range and whether it is checked."""

    cost: CostEstimate
    checked: bool


def gpu_option(each: Priced, cheapest: Priced, figures: OptionFigures) -> GpuOption:
    """Return the option of a priced candidate (`cheapest`: the first of the order)."""
    candidate = each.candidate
    ratio = each.hundred_hours / cheapest.hundred_hours if cheapest.hundred_hours else Fraction(1)
    return GpuOption(
        gpu_type_id=candidate.gpu_type_id,
        name=candidate.name,
        vram_gb=candidate.vram_gb,
        price_per_hour_usd=each.price_usd,
        price_source="catalog" if each.from_catalog else "fallback",
        speed_factor=each.speed_factor,
        speed_source=candidate.speed_source,
        per_hundred_hours_usd=round(float(each.hundred_hours), HUNDRED_HOURS_DECIMALS),
        cost_ratio=round(float(ratio), COST_RATIO_DECIMALS),
        extra_percent=max(math.ceil((ratio - 1) * PERCENT), 0),
        above_cost_ratio=above_cost_ratio(each.hundred_hours, cheapest.hundred_hours),
        cost=figures.cost,
        checked=figures.checked,
        required=each is cheapest,
    )


def overall_note(fallbacks: Sequence[Priced], *, catalog_read: bool) -> str | None:
    """Return the note of the overall range: which checked GPUs use their fallback price (None: none)."""
    if not fallbacks:
        return None
    if not catalog_read:
        return UNREADABLE_NOTE_PLURAL if len(fallbacks) > 1 else UNREADABLE_NOTE
    if len(fallbacks) == 1:
        return fallbacks[0].note(catalog_read=True)
    names = [f"the {each.candidate.name}" for each in fallbacks]
    earlier = ", ".join(names[:-1])
    listed = f"{earlier} and {names[-1]}"
    return f"The Runpod price list does not list {listed}; the estimate uses their usual prices."
