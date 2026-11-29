"""The texts of the credentials a user types: labels and rules (CLI `credentials`, GUI Accounts page).

Also what a read-only Runpod key allows (the GUI's question and notes, the CLI's notice).
"""

from pydantic import JsonValue

from transcribe_ui.credentials.classes import CredentialName
from transcribe_ui.credentials.constants import (
    R2_ACCESS_KEY_ID,
    R2_BUCKET,
    R2_ENDPOINT_URL,
    R2_SECRET_ACCESS_KEY,
    RUNPOD_API_KEY,
    TOKEN_MAX_LENGTH,
)
from transcribe_ui.i18n.catalog import tr
from transcribe_ui.i18n.constants import LIST_SEPARATOR


def credential_labels() -> dict[CredentialName, str]:
    """Return the prompt label of each credential in the active language."""
    return {
        R2_ENDPOINT_URL: tr("R2 endpoint URL"),
        R2_BUCKET: tr("R2 bucket name"),
        R2_ACCESS_KEY_ID: tr("R2 access key ID"),
        R2_SECRET_ACCESS_KEY: tr("R2 secret access key"),
        RUNPOD_API_KEY: tr("Runpod API key"),
    }


def credential_rules() -> dict[CredentialName, str]:
    """Return what each credential must look like, shown when an answer is refused.

    The rules are those of `credentials/classes.py` (a test ties the English texts to its
    messages); the texts never contain the answer.
    """
    key_rule = tr(
        "A key must be ASCII without spaces or control characters, at most {max_length} characters,"
        " and not only '*' characters.",
    ).format(max_length=TOKEN_MAX_LENGTH)
    return {
        R2_ENDPOINT_URL: tr(
            "The endpoint URL must be an https URL with a host name only (https://<account>.r2.cloudflarestorage.com).",
        ),
        R2_BUCKET: tr(
            "The bucket name must be 3-63 lower-case letters, digits and hyphens, not starting or"
            " ending with a hyphen.",
        ),
        R2_ACCESS_KEY_ID: key_rule,
        R2_SECRET_ACCESS_KEY: key_rule,
        RUNPOD_API_KEY: key_rule,
    }


def credential_examples() -> dict[CredentialName, str]:
    """Return the example or format shown in a credential's empty field (clearly not a real value)."""
    return {
        R2_ENDPOINT_URL: tr("e.g. https://<account-id>.r2.cloudflarestorage.com"),
        R2_BUCKET: tr("e.g. transcribe-ui"),
        R2_ACCESS_KEY_ID: tr("e.g. 0123456789abcdef0123456789abcdef"),
        R2_SECRET_ACCESS_KEY: tr("64 hexadecimal characters"),
        RUNPOD_API_KEY: tr("e.g. rpa_..."),
    }


def scope_explanations() -> dict[str, str]:
    """Return what the app does with each Runpod resource its key needs scopes of, by resource (`pods`)."""
    return {
        "pods": tr("start, watch and stop the transcription machine (pod), and cancel a queued start."),
        "templates": tr("create and update the Runpod template that tells the pod which worker image to run."),
        "secrets": tr(
            "store the R2 values as Runpod secrets so the pod can reach the bucket; the app sees only the"
            " secret names, never the values.",
        ),
        "volumes": tr("create the small Global Volume that keeps backup copies of the results."),
        "catalog": tr("read GPU prices for the cost estimate before a run."),
    }


def credential_names_text(names: JsonValue) -> str:
    """Return credential names (a detail's list) as their field labels, joined (an unknown name as it is)."""
    labels: dict[str, str] = dict(credential_labels().items())
    listed = names if isinstance(names, list) else [names]
    shown = [_label(labels, str(name)) for name in listed]
    return LIST_SEPARATOR.join(shown)


def _label(labels: dict[str, str], name: str) -> str:
    return labels.get(name, name)


def scope_resource(scope: str) -> str:
    """Return the Runpod resource of a scope (`pods` of `pods:read`)."""
    resource, _separator, _access = scope.partition(":")
    return resource


def scope_line(scope: str) -> str:
    """Return a scope with what the app does with it ("pods:write: start, watch ...")."""
    explanation = scope_explanations().get(scope_resource(scope), "")
    return f"{scope}: {explanation}" if explanation else scope


def write_permission_hint() -> str:
    """Return why a Runpod write is unavailable with a read-only key (a disabled button's tooltip, a note)."""
    return tr("Needs a Runpod API key with write permission; this computer's key is read-only.")


def read_only_text() -> str:
    """Return what a read-only key allows and what not (the Cloud page's note, the accounts' question, the CLI)."""
    return tr(
        "This Runpod API key is read-only. With it, this computer can watch the transcription: its state, the "
        "cloud machines, the progress, the elapsed time and the cost. It cannot start or stop transcription, "
        "set up the cloud or delete the backup volume; that needs a Runpod API key with write permission.",
    )
