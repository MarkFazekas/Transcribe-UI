"""Constants of the Runpod REST v2 calls the reaper and the owner's cancel share."""

from typing import Final

# Most pages read from one list endpoint (1000 items each); more means something is wrong.
MAX_PAGES: Final = 20
# API path of the pod list and of one pod (`/pods/{id}`).
PODS_PATH: Final = "/pods"
# API path of the queued-pod list and of one queued pod (`/queued-pods/{id}`).
QUEUED_PODS_PATH: Final = "/queued-pods"
# Query parameter carrying the pagination cursor.
CURSOR_PARAMETER: Final = "cursor"
# Status of a queued pod that still waits for capacity (every other status is final).
QUEUED_STATUS: Final = "QUEUED"
# Accepted ids of app pods / queued pods (full match); others are left alone (ids go into paths).
ITEM_ID_PATTERN: Final = r"[A-Za-z0-9_-]{1,64}"
