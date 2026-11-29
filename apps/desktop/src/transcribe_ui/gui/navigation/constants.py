"""Constants of the left navigation (architecture §3.1 "GUI" "Shell")."""

from typing import Final

# Item data role of an entry's page key (`Qt.ItemDataRole.UserRole`).
KEY_ROLE: Final = 256
# Item data role of an entry's level (`Qt.ItemDataRole.UserRole` + 1).
LEVEL_ROLE: Final = 257
# Level of a page's own entry.
PAGE_LEVEL: Final = 0
# Level of the entry below a page (the open job below Jobs), drawn indented.
SUB_LEVEL: Final = 1
