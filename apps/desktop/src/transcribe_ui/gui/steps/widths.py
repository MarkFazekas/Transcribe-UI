"""How the step header shares its width among its steps (Qt-free; `gui/steps/view.py` lays them out).

While every step's title fits an equal share, the steps get equal shares (equal tracks). Otherwise
each step gets at least the width its title asks for, and the steps with shorter titles share
what is left equally: the most even split in which every title shows whole. Narrower than the
titles ask in all, the widest steps give way first, each down to its least width (its title is
cut); narrower still, every step gets its least width.
"""

from collections.abc import Sequence

# Widths in pixels, one per step.
type Widths = Sequence[int]
# A step's least and greatest width, in pixels.
type Span = tuple[int, int]


def share_widths(total: int, wanted: Widths, least: Widths) -> tuple[int, ...]:
    """Return each step's width of `total` pixels; `wanted`: what its title asks for, `least`: its least width."""
    if total >= sum(wanted):
        # Every title whole: the shorter ones raised to one level, the others at their need.
        spans = [(need, total) for need in wanted]
    else:
        # The widest steps lowered to one level, none below its least width.
        pairs = zip(least, wanted, strict=True)
        spans = [_lowered(low, need) for low, need in pairs]
    return _levelled(total, spans)


def _lowered(low: int, need: int) -> Span:
    return min(low, need), need


def _clamped(level: int, span: Span) -> int:
    low, high = span
    return min(max(level, low), high)


def _grows(level: int, span: Span) -> bool:
    """Return whether the next level gives the step a pixel more."""
    low, high = span
    return low <= level < high


def _sum_at(level: int, spans: Sequence[Span]) -> int:
    """Return the sum of the widths clamped to `level`."""
    return sum(_clamped(level, span) for span in spans)


def _top_level(total: int, spans: Sequence[Span]) -> int:
    """Return the highest level whose clamped widths sum to `total` at most (a binary search)."""
    below = 0
    above = max(high for _low, high in spans) + 1
    while above - below > 1:
        middle = (below + above) // 2
        if _sum_at(middle, spans) <= total:
            below = middle
        else:
            above = middle
    return below


def _levelled(total: int, spans: Sequence[Span]) -> tuple[int, ...]:
    """Return each width clamped to the highest level that fits `total`; the pixels left go to the first steps."""
    if not spans:
        return ()
    lows = [low for low, _high in spans]
    if total <= sum(lows):
        return tuple(lows)
    level = _top_level(total, spans)
    widths = [_clamped(level, span) for span in spans]
    rest = total - sum(widths)
    for index, span in enumerate(spans):
        # Only a step at the level takes a pixel more (as the next level would give it).
        if rest and _grows(level, span):
            widths[index] += 1
            rest -= 1
    return tuple(widths)
