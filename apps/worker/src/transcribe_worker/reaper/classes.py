"""Pydantic models of the Runpod REST v2 list responses the reaper reads.

Only the fields the reaper needs are declared; everything else (including pod `env`, which
can hold secrets) is ignored and never logged.
"""

from pydantic import Field, model_validator

from transcribe_worker.runpod_rest.classes import ApiModel, LenientText, Pagination


class ListedPod(ApiModel):
    """A pod or a queued pod as the list endpoints return it (id, name, status, createdAt).

    Parsed leniently: the list also holds foreign pods, and no value of these four fields
    (missing, null, a number, an object, ...) can fail the list; a non-string becomes None.
    Entries without a string name and status are foreign; the id and `createdAt` of app
    entries are validated per entry (`reap`).
    """

    pod_id: LenientText = Field(default=None, alias="id")
    name: LenientText = None
    status: LenientText = None
    created_at: LenientText = Field(default=None, alias="createdAt")


class Page(ApiModel):
    """One page of a list response.

    List items that are not JSON objects (null, a string, a number, ...) are dropped before
    validation and only counted in `dropped`, so one odd item cannot fail the page.
    """

    entries: list[ListedPod]
    pagination: Pagination
    dropped: int = 0

    @model_validator(mode="before")
    @classmethod
    def _drop_non_objects(cls, raw: object) -> object:
        if not isinstance(raw, dict):
            return raw
        key = cls.model_fields["entries"].alias or "entries"
        raw_items = raw.get(key)
        if not isinstance(raw_items, list):
            return raw
        kept = [candidate for candidate in raw_items if isinstance(candidate, dict)]
        # Always set here, so a `dropped` key in the response cannot hide a dropped item.
        return {**raw, key: kept, "dropped": len(raw_items) - len(kept)}


class PodPage(Page):
    """One page of `GET /v2/pods`."""

    entries: list[ListedPod] = Field(alias="pods")


class QueuedPodPage(Page):
    """One page of `GET /v2/queued-pods`."""

    entries: list[ListedPod] = Field(alias="queuedPods")


class Listing(ApiModel):
    """Every entry of one list endpoint (all pages) and the count of dropped non-object items."""

    entries: list[ListedPod]
    dropped: int
