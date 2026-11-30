"""Constants of step 3 of a job, the audio extraction and the upload (plan m8 §M8.14; requirements T7)."""

from typing import Final

# Outcome of `run_upload` that leaves files in review.
ITEMS_IN_REVIEW_OUTCOME: Final = "items_in_review"
# Stage of the progress event the upload sends while it sends an object's bytes (a measured phase).
BYTES_STAGE: Final = "upload_bytes"
# Percent of a whole (the phase bar's range while bytes are sent).
PERCENT: Final = 100
# Key of the step's Stop button on its action row.
STOP_KEY: Final = "stop"
# Key of the step's Details button (the error of the upload) on its action row.
DETAILS_KEY: Final = "details"
