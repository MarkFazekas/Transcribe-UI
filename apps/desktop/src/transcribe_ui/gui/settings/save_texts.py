"""Messages of Save and Test on the accounts page (architecture §3.1 "Language of the texts").

Qt-free. Each text is translated when it is shown (`tr`), never at import time.
"""

from transcribe_ui.i18n.catalog import tr


def save_problem_message() -> str:
    """Return the message of a save the request's validator refused."""
    return tr("Fix the marked fields, then save again.")


def test_problem_message() -> str:
    """Return the message of a test the request's validator refused."""
    return tr("Fix the marked fields, then test again.")


def saving_message() -> str:
    """Return the message while a store is in flight."""
    return tr("Saving...")


def probing_key_message() -> str:
    """Return the message while a typed Runpod key is probed before it is stored."""
    return tr("Checking the Runpod API key...")


def saved_message(*, key_rejected: bool) -> str:
    """Return the message of a store that succeeded (`key_rejected`: Runpod refused the Runpod key stored)."""
    if key_rejected:
        return tr(
            "Saved. Runpod rejected the Runpod API key (expired, revoked or mistyped); enter a valid key to "
            "start transcription from this computer.",
        )
    return tr("Saved.")
