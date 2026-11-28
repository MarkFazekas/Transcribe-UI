"""Colour arithmetic of the GUI's appearance (Qt-free; architecture §3.1 "GUI", "Appearance").

Contrast follows WCAG 2.2: the relative luminance of sRGB colours and the ratio
`(lighter + 0.05) / (darker + 0.05)`, from 1 (no contrast) to 21 (black on white).
`gui/appearance.py` turns the results into Qt colours.
"""

from functools import partial

from transcribe_ui.gui import constants

# An opaque sRGB colour (red, green, blue).
type Rgb = constants.Rgb


def _linear(channel: int) -> float:
    share = channel / constants.CHANNEL_MAX
    if share <= constants.SRGB_LINEAR_LIMIT:
        return share / constants.SRGB_LINEAR_SCALE
    shifted = (share + constants.SRGB_OFFSET) / constants.SRGB_SCALE
    return float(shifted**constants.SRGB_GAMMA)


def luminance(colour: Rgb) -> float:
    """Return the relative luminance of a colour (0 black, 1 white)."""
    weighted = zip(constants.LUMINANCE_WEIGHTS, map(_linear, colour), strict=True)
    return sum(weight * channel for weight, channel in weighted)


def contrast(first: Rgb, second: Rgb) -> float:
    """Return the contrast ratio of two colours (1 to 21; the order does not matter)."""
    luminances = (luminance(first), luminance(second))
    lighter, darker = max(luminances), min(luminances)
    offset = constants.LUMINANCE_OFFSET
    return (lighter + offset) / (darker + offset)


def is_dark(colour: Rgb) -> bool:
    """Return whether white text has more contrast on the colour than black text (a dark surface)."""
    return contrast(colour, constants.WHITE) > contrast(colour, constants.BLACK)


def _mixed_channel(strength: float, own: int, other: int) -> int:
    return round(own + (other - own) * strength)


def mix(surface: Rgb, accent: Rgb, strength: float) -> Rgb:
    """Return `surface` with `strength` (0 to 1) of `accent` mixed in."""
    red, green, blue = map(partial(_mixed_channel, strength), surface, accent)
    return red, green, blue


def text_on(fill: Rgb, preferred: Rgb) -> Rgb:
    """Return the text colour of an accent-coloured fill: `preferred` when it reads well enough, else black or white.

    `preferred` is the OS's convention (Windows 11: white on the accent in light mode, black in
    dark mode); it is kept while it has `ACCENT_TEXT_CONTRAST`, otherwise the better of black and
    white is used (a light accent such as teal gets black text in light mode).
    """
    if contrast(fill, preferred) >= constants.ACCENT_TEXT_CONTRAST:
        return preferred
    return constants.WHITE if is_dark(fill) else constants.BLACK


def readable_tint(surface: Rgb, accent: Rgb, text: Rgb, strength: float) -> Rgb:
    """Return `surface` tinted with `accent`, as strong as `strength` allows while `text` keeps its contrast.

    The strength is lowered in steps of `TINT_STEP` until `text` has `SURFACE_TEXT_CONTRAST` on
    the tint; the untinted surface when no tint allows it (its own contrast is then the OS's).
    """
    steps = round(strength / constants.TINT_STEP)
    for step in range(steps, 0, -1):
        tinted = mix(surface, accent, step * constants.TINT_STEP)
        if contrast(tinted, text) >= constants.SURFACE_TEXT_CONTRAST:
            return tinted
    return surface
