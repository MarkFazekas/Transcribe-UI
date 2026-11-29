"""The look of the README's screenshots (plan m8 M8.6): the app painted as `run_gui` paints it, on any machine."""

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager

from PySide6.QtGui import QColor, QPalette

from transcribe_ui.api.classes import AppearanceChoice
from transcribe_ui.gui.application import use_appearance
from transcribe_ui.gui.constants import FALLBACK_ACCENT

# The appearance of the pictures: the light scheme with the default tint of the backgrounds.
PICTURED_APPEARANCE = AppearanceChoice(appearance="light", tinted_backgrounds=True)


@contextmanager
def pictured_look() -> Iterator[None]:
    """Paint the application as `run_gui` does (`use_appearance`), in the light scheme with the default tint.

    The offscreen platform has no accent colour of its own, so the pictures use `FALLBACK_ACCENT`
    (the colour of the app's icon) and look the same on every machine. The platform's look comes
    back when the block ends.
    """
    with ExitStack() as stack:
        use_appearance(PICTURED_APPEARANCE, stack, accent=_app_accent)
        yield


def _app_accent(_platform: QPalette) -> QColor:
    return QColor(FALLBACK_ACCENT)
