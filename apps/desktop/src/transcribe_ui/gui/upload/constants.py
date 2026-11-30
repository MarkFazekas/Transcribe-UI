"""Constants of step 3 of a job, the audio extraction and the upload (plan m8 §M8.14; requirements T7)."""

from typing import Final

# Stages of a job past its upload: its step 3 says the upload is complete.
PAST_UPLOAD_STAGES: Final = frozenset(("transcription", "download", "done"))
# Percent of a whole (the phase bar's range while bytes are sent).
PERCENT: Final = 100
# Key of the step's Stop button on its action row.
STOP_KEY: Final = "stop"
# Key of the step's Details button (the error of the upload) on its action row.
DETAILS_KEY: Final = "details"
