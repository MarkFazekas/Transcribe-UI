"""Models of the Runpod REST v2 responses the owner's cancel reads (`pipeline/competitors.py`).

Only the fields it needs are declared; everything else (including `env`, which can hold
secrets) is ignored and never logged. Parsed leniently, like the reaper's lists (the shared models are in `runpod_rest`): a field that
is not a JSON string becomes None, and a list item that is not an object is dropped.
"""

from pydantic import Field, model_validator

from transcribe_worker.runpod_rest.classes import ApiModel, LenientText, Pagination


class OwnPod(ApiModel):
    """The worker's own pod (`GET /v2/pods/{id}`): its name carries the run id."""

    name: LenientText = None


class QueuedPod(ApiModel):
    """A queued pod as `GET /v2/queued-pods` lists it."""

    queued_pod_id: LenientText = Field(default=None, alias="id")
    name: LenientText = None
    status: LenientText = None
    # The pod it deployed as, once deployed.
    pod_id: LenientText = Field(default=None, alias="podId")


class QueuedPodPage(ApiModel):
    """One page of `GET /v2/queued-pods`."""

    entries: list[QueuedPod] = Field(alias="queuedPods")
    pagination: Pagination

    @model_validator(mode="before")
    @classmethod
    def _drop_non_objects(cls, raw: object) -> object:
        if not isinstance(raw, dict):
            return raw
        listed = raw.get("queuedPods")
        if not isinstance(listed, list):
            return raw
        return {**raw, "queuedPods": [candidate for candidate in listed if isinstance(candidate, dict)]}
