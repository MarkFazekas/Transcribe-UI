"""Appearance choices of the GUI tests (plan m8 M8.7)."""

from transcribe_ui.api.classes import AppearanceChoice, AppearanceSetting


def painted(setting: AppearanceSetting, *, tinted: bool = True) -> AppearanceChoice:
    """Return the choice of `setting` with the background tint on (the default) or off."""
    return AppearanceChoice(appearance=setting, tinted_backgrounds=tinted)
