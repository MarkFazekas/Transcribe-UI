"""Constants of the step header (plan m6 §1 "Layout"; at the window's bottom since M8.12)."""

from typing import Final, Literal

# Where a step stands for a job: before the job's stage, the job's stage, or after it.
type StepState = Literal["done", "current", "upcoming"]

# The steps of the guided flow in order, by their `BatchStage` code (the stage `done` is past all of them).
STEPS: Final = ("files", "review_upload", "transcription", "download")
# Shown before the title of a step that is done.
DONE_MARK: Final = "✓"
# The least a step's title shows while its share of the width is too narrow (wider: the full title).
TITLE_LEAST_TEXT: Final = "✓ 1. …"
# Height of a step's track (the bar above its title), in pixels.
TRACK_HEIGHT: Final = 4
# Corner radius of a track, in pixels.
TRACK_RADIUS: Final = 2.0
# Contrast the track of a done or current step keeps against the window (WCAG 2.2 1.4.11, non-text).
TRACK_CONTRAST: Final = 3.0
# Step by which that track's accent is mixed towards the window's text until it has `TRACK_CONTRAST`.
TRACK_STEP: Final = 0.05
# Share of the window's text mixed into the window's colour for the track of an upcoming step.
UPCOMING_SHARE: Final = 0.25
# Space between a track and its title, in pixels.
TRACK_GAP: Final = 4
