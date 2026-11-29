"""Texts of the accounts, the cloud setup and the first start (architecture §3.1 "Language of the texts").

Qt-free. Each text is translated when it is shown (`tr`), never at import time.
"""

from dataclasses import dataclass

from transcribe_ui.credentials.classes import (
    CheckedService,
    CheckOutcome,
    CredentialStatus,
    KeyringState,
    ServiceCheck,
)
from transcribe_ui.gui.settings.constants import NoticeKind
from transcribe_ui.i18n.catalog import ntr, tr
from transcribe_ui.i18n.credential_texts import (
    credential_examples,
    credential_labels,
    credential_rules,
    scope_explanations,
    scope_resource,
)
from transcribe_ui.i18n.texts import code_text
from transcribe_ui.runpod.classes import (
    CloudObjectKind,
    CloudObjectStatus,
    DeleteBackupVolumeResponse,
    SetupCloudResponse,
)
from transcribe_ui.runpod.constants import REQUIRED_SCOPES


def credential_label(name: str) -> str:
    """Return the label of a credential's field (the CLI's prompt label: one source of the texts)."""
    labels: dict[str, str] = dict(credential_labels().items())
    return labels[name]


def credential_hint(field: str) -> str:
    """Return how to fix a credential the request's validator refused (the CLI's rule texts)."""
    rules: dict[str, str] = dict(credential_rules().items())
    return rules.get(field, tr("This value is not valid."))


def credential_source(credential: CredentialStatus) -> str:
    """Return where a credential is set (never its value)."""
    if credential.source == "keyring":
        return tr("Stored in the keyring")
    if credential.source == "environment":
        return tr("From the environment variable {variable}").format(variable=credential.environment_variable)
    return tr("Not set")


def credential_placeholder(credential: CredentialStatus) -> str:
    """Return the hint shown in a credential's empty field: an example of the value while none is set."""
    if credential.source == "missing":
        examples: dict[str, str] = dict(credential_examples().items())
        return examples[credential.name]
    return tr("Type a new value to replace it")


def credential_placeholders(name: str) -> tuple[str, ...]:
    """Return every hint a credential's empty field can show (its width fits the widest)."""
    examples: dict[str, str] = dict(credential_examples().items())
    return examples[name], tr("Type a new value to replace it")


def r2_permission_note() -> str:
    """Return what the R2 API token must be allowed to do."""
    return tr("The R2 API token needs the Object Read & Write permission for this bucket.")


def runpod_permission_lines() -> tuple[str, ...]:
    """Return the Runpod key's required scopes, one line per resource with what the app does with them."""
    explanations = scope_explanations()
    grouped: dict[str, list[str]] = {}
    for scope in REQUIRED_SCOPES:
        grouped.setdefault(scope_resource(scope), []).append(scope)
    lines: list[str] = []
    for resource, scopes in grouped.items():
        lines.append(_permission_line(scopes, explanations[resource]))
    return tuple(lines)


def _permission_line(scopes: list[str], explanation: str) -> str:
    joined = ", ".join(scopes)
    return f"{joined}: {explanation}"


def runpod_permission_text() -> str:
    """Return the text of the expandable "Required permissions" section under the Runpod key."""
    lines = (
        tr("The key needs these permissions:"),
        *(f"• {line}" for line in runpod_permission_lines()),
        tr(
            "Templates, secrets and volumes are needed for the first cloud setup; later runs mainly use pods and catalog."
        ),
    )
    return "\n".join(lines)


def keyring_note(keyring: KeyringState) -> str:
    """Return what the accounts page says about the keyring ("" when it is usable)."""
    if keyring == "unavailable":
        return tr(
            "This system has no keyring, so the values cannot be stored here. Set the environment variables "
            "instead, then restart the app.",
        )
    if keyring == "failed":
        return tr(
            "The keyring cannot be used right now (it may be locked). Unlock it, or use the environment variables."
        )
    return ""


def runpod_optional_note() -> str:
    """Return the first-run note on the optional Runpod key (R2-only role, architecture §3.9)."""
    return tr(
        "The Runpod API key is optional. Without it, this computer prepares, uploads and downloads jobs, and "
        "another computer that has the key starts the transcription.",
    )


@dataclass(frozen=True)
class CheckRow:
    """The result of trying one service's credentials."""

    service: str
    outcome: CheckOutcome
    outcome_label: str
    text: str


def check_row(check: ServiceCheck) -> CheckRow:
    """Return the result of a service's check as the accounts page shows it."""
    text = code_text("check", check.code, check.details, check.message)
    service = service_label(check.service)
    return CheckRow(service, check.outcome, outcome_label(check.outcome), text)


def service_label(service: CheckedService) -> str:
    """Return the name of a checked service."""
    return {"r2": tr("R2 storage"), "runpod": tr("Runpod")}[service]


def outcome_label(outcome: CheckOutcome) -> str:
    """Return the short result of a credential check."""
    labels: dict[CheckOutcome, str] = {
        "ok": tr("OK"),
        "read_only": tr("Read-only key"),
        "missing": tr("Not set"),
        "failed": tr("Failed"),
    }
    return labels[outcome]


def object_kind(kind: CloudObjectKind) -> str:
    """Return the name of a kind of cloud object."""
    kinds: dict[CloudObjectKind, str] = {
        "global_volume": tr("Backup volume"),
        "secret": tr("Secret"),
        "template": tr("Worker template"),
    }
    return kinds[kind]


def object_state(cloud_object: CloudObjectStatus) -> str:
    """Return how a cloud object compares with what the app needs."""
    if cloud_object.state == "outdated":
        return tr("Outdated ({fields})").format(fields=", ".join(cloud_object.outdated_fields))
    states = {
        "ok": tr("Ready"),
        "missing": tr("Missing"),
        "duplicated": tr("Duplicated"),
    }
    return states[cloud_object.state]


def setup_summary(response: SetupCloudResponse) -> str:
    """Return what `setup_cloud` did, as one line."""
    outcomes = [cloud_object.outcome for cloud_object in response.cloud_objects]
    removed = sum(cloud_object.duplicates_removed for cloud_object in response.cloud_objects)
    summary = tr("Cloud setup done: {created} created, {updated} updated, {unchanged} unchanged.").format(
        created=outcomes.count("created"),
        updated=outcomes.count("updated"),
        unchanged=outcomes.count("unchanged"),
    )
    if not removed:
        return summary
    duplicates = ntr("{count} duplicate removed.", "{count} duplicates removed.", removed).format(count=removed)
    return f"{summary} {duplicates}"


def volume_summary(response: DeleteBackupVolumeResponse) -> str:
    """Return what `delete_backup_volume` did, as one line."""
    if not response.deleted_volume_ids:
        return tr("There is no backup volume to delete.")
    return tr("The backup volume was deleted. Run Set up before the next transcription.")


def notice_text(notice: NoticeKind, error: str) -> str:
    """Return the window's start-up notice (`error`: the failed cloud check's text)."""
    if notice == "accounts":
        start = tr("Enter the R2 storage values under Settings, Accounts to start.")
        return f"{start} {runpod_optional_note()}"
    if notice == "cloud_setup":
        return tr("The cloud setup is incomplete or outdated, so transcription cannot start from this computer yet.")
    return tr("The cloud setup could not be checked: {error}").format(error=error)
