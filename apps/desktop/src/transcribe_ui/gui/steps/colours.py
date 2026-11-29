"""The colours of the step header's tracks (Qt-free; `gui/steps/view.py` paints them).

The steps up to the job's own are filled with the accent colour, kept at `TRACK_CONTRAST` against
the window (mixed towards the window's text while it is too faint, as a light accent on a light
window); the steps after it get a faint line of the window's text. The state is also in the titles
(a check mark, the current one bold), so the colours are never its only sign.
"""

from transcribe_ui.gui.colours import contrast, mix
from transcribe_ui.gui.constants import Rgb
from transcribe_ui.gui.steps.constants import TRACK_CONTRAST, TRACK_STEP, UPCOMING_SHARE, StepState


def filled_track(accent: Rgb, window: Rgb, text: Rgb) -> Rgb:
    """Return the accent, mixed towards `text` only as far as it needs to keep `TRACK_CONTRAST` on `window`."""
    steps = round(1 / TRACK_STEP)
    for step in range(steps + 1):
        colour = mix(accent, text, step * TRACK_STEP)
        if contrast(colour, window) >= TRACK_CONTRAST:
            return colour
    return text


def track_colour(state: StepState, accent: Rgb, window: Rgb, text: Rgb) -> Rgb:
    """Return the colour of a step's track on `window` (`text`: the window's text colour)."""
    if state == "upcoming":
        return mix(window, text, UPCOMING_SHARE)
    return filled_track(accent, window, text)
