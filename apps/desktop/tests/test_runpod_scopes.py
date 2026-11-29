"""The Runpod key check probes every required scope (plan m8 M8.7; architecture §3.6).

A key that lacks scopes gets every missing one listed at once, in `REQUIRED_SCOPES` order; a
rejected key stays "rejected"; and no probe ever creates, changes or deletes anything.
"""

from pathlib import Path

from support.runpod import FULL_CREDENTIALS, Cloud
from support.runpod_api import FakeSettings
from transcribe_ui.api.ports import CancelFlag, DiscardProgress, RequestContext
from transcribe_ui.credentials.classes import ServiceCheck
from transcribe_ui.i18n.texts import code_text
from transcribe_ui.runpod.check import check_runpod
from transcribe_ui.runpod.constants import REQUIRED_SCOPES, SCOPE_PODS_READ, SCOPE_PROBE_ID

# The methods a probe may use: listings and deletes of an id no object has.
PROBE_METHODS = frozenset(("GET", "DELETE"))


def _checked(tmp_path: Path, cloud: Cloud) -> ServiceCheck:
    context = RequestContext(cloud.ports(tmp_path), DiscardProgress(), CancelFlag())
    return check_runpod(context)


def test_a_read_only_pods_key_lists_every_other_scope(tmp_path: Path) -> None:
    """A key with only pods:read fails with the eight others, in order, each shown with what it is for."""
    cloud = Cloud(settings=FakeSettings(scopes=frozenset((SCOPE_PODS_READ,))))
    checked = _checked(tmp_path, cloud)
    others = [scope for scope in REQUIRED_SCOPES if scope != SCOPE_PODS_READ]
    assert (checked.outcome, checked.code, checked.details.get("missing_scopes")) == (
        "failed",
        "runpod_key_missing_scope",
        others,
    )
    text = code_text("check", checked.code, checked.details, checked.message)
    listed = [line.removeprefix("• ").split(": ", 1)[0] for line in text.splitlines()[1:-1]]
    assert listed == others


def test_a_full_key_passes_and_changes_nothing(tmp_path: Path) -> None:
    """With every scope the check passes; it only lists and deletes an id no object has."""
    cloud = Cloud(credentials=FULL_CREDENTIALS)
    assert _checked(tmp_path, cloud).outcome == "ok"
    seen = cloud.api.seen()
    assert {request.method for request in seen} == PROBE_METHODS
    deletes = [request.path for request in seen if request.method == "DELETE"]
    assert all(path.endswith(f"/{SCOPE_PROBE_ID}") for path in deletes)
    assert len(seen) == len(REQUIRED_SCOPES)


def test_a_rejected_key_is_not_a_missing_scope(tmp_path: Path) -> None:
    """A 401 stays "key rejected", whatever the scopes would say."""
    cloud = Cloud(credentials={"runpod_api_key": "rpa_WRONG"}, settings=FakeSettings(scopes=frozenset()))
    assert _checked(tmp_path, cloud).code == "runpod_key_rejected"
