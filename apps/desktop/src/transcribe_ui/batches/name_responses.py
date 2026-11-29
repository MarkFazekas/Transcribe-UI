"""The response of `rename_batch` (architecture §3.3 "Names"); the other batch responses are in `responses.py`."""

from typing import Literal

from transcribe_ui.batches.responses import BatchSummary, OkResponse


class RenameBatchResponse(OkResponse):
    """The batch with its new name."""

    action: Literal["rename_batch"] = "rename_batch"
    batch: BatchSummary
