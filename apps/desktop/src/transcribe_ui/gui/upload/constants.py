"""Constants of step 3 of a job, the audio extraction and the upload (plan m8 §M8.14; requirements T7)."""

from typing import Final

from transcribe_ui.batches.responses import BatchStage
from transcribe_ui.gui.steps.constants import DONE_STAGE, DOWNLOAD_STEP, TRANSCRIPTION_STEP

# Stages of a job past its upload: its step 3 says the upload is complete.
PAST_UPLOAD_STAGES: Final[frozenset[BatchStage]] = frozenset((TRANSCRIPTION_STEP, DOWNLOAD_STEP, DONE_STAGE))
# Percent of a whole (the phase bar's range while bytes are sent).
PERCENT: Final = 100
# Key of the step's Stop button on its action row.
STOP_KEY: Final = "stop"
# Key of the step's Details button (the error of the upload) on its action row.
DETAILS_KEY: Final = "details"
