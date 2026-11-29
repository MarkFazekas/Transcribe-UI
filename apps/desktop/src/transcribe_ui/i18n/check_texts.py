"""Catalog entries of the credential checks (`check_credentials`; architecture §3.1 "Language of the texts").

A passed check has its own code; a failed one has an error code, whose entry here (when there
is one) replaces the error's for the accounts page and the set-up wizard: next to the fields.
"""

from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.codes import CodeTable, Details
from transcribe_ui.i18n.credential_texts import scope_line
from transcribe_ui.i18n.error_texts import missing_fields


def check_texts() -> CodeTable:
    """Return the entries of the credential checks that passed (a failed check has an error code)."""
    return {
        "r2_check_passed": tr("R2 accepted the credentials and the bucket can be listed."),
        "runpod_check_passed": tr("Runpod accepted the API key, and it has every permission the app needs."),
        # Shown next to the fields (the set-up wizard or Accounts): no way to another page.
        "credentials_missing.available": _missing_here,
        "runpod_key_missing_scope": _missing_scopes,
        "runpod_key_read_only": tr(
            "Status only: this computer can watch the transcription's state, but cannot start or stop it, set up "
            "the cloud or delete the backup volume.",
        ),
    }


def _missing_scopes(details: Details) -> str:
    """Return the itemised permissions a key lacks (a check names them all), each with what it is for."""
    missing = details.get("missing_scopes")
    if not isinstance(missing, list):
        return tr("The Runpod API key lacks the permission {scope}. Create a key with the permissions the app lists.")
    lines = (
        tr("The Runpod API key lacks these permissions:"),
        *(f"• {scope_line(str(scope))}" for scope in missing),
        tr("Add them to the key, or create a key with every permission listed under the Runpod API key."),
    )
    # Filled already: braces of the texts would be read as fields.
    return "\n".join(lines).replace("{", "{{").replace("}", "}}")


def _missing_here(details: Details) -> str:
    return tr("Not filled in: {missing}. Fill them in above, then test again.").format_map(missing_fields(details))
