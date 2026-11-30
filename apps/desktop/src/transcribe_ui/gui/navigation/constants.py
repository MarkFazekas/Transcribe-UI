"""Constants of the left navigation (architecture §3.1 "GUI" "Shell")."""

from typing import Final

# Item data role of an entry's page key (`Qt.ItemDataRole.UserRole`).
KEY_ROLE: Final = 256
# Item data role of an entry's level (`Qt.ItemDataRole.UserRole` + 1).
LEVEL_ROLE: Final = 257
# Level of a page's own entry.
PAGE_LEVEL: Final = 0
# Item data role of an entry's target below a page (`Qt.ItemDataRole.UserRole` + 2).
TARGET_ROLE: Final = 258
# Level of an entry below a page (a job below Jobs), drawn indented.
SUB_LEVEL: Final = 1
# Level of an entry below such an entry (a step of the open job), drawn indented twice.
STEP_LEVEL: Final = 2
# Keys that choose the highlighted entry besides Enter (`Qt.Key.Key_Space`, `Qt.Key.Key_Select`);
# their values, as this module stays Qt-free like the package's other constants.
CHOOSING_KEYS: Final = frozenset((0x20, 0x1010000))
# Milliseconds in a second (Qt's keyboard input interval is in milliseconds).
MS_PER_S: Final = 1000
