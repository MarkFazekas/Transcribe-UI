"""Constants of Windows' long-path support (architecture §3.5 "Long paths")."""

from typing import Final

# Registry key, below HKEY_LOCAL_MACHINE, of Windows' long-path switch.
FILE_SYSTEM_KEY: Final = r"SYSTEM\CurrentControlSet\Control\FileSystem"
# Registry value of the switch: a DWORD, 1 when long paths are on for every program.
LONG_PATHS_VALUE: Final = "LongPathsEnabled"
# Command-line arguments of `reg.exe` that switch long paths on (run with administrator rights).
ENABLE_ARGUMENTS: Final = rf'add "HKLM\{FILE_SYSTEM_KEY}" /v {LONG_PATHS_VALUE} /t REG_DWORD /d 1 /f'
# The program that sets the registry value, in Windows' system folder.
REG_PROGRAM: Final = "reg.exe"
# Seconds `reg.exe` may take once the user allowed it; after that the request fails.
ENABLE_TIMEOUT_S: Final = 30
# Error code: the user declined the administrator prompt (UAC); nothing was changed.
ERROR_LONG_PATHS_DECLINED: Final = "long_paths_declined"
# Error code: long paths could not be switched on (details: `reason`).
ERROR_LONG_PATHS_FAILED: Final = "long_paths_failed"
# `reason` of a failure: the setting was not on after `reg.exe` reported success.
REASON_NOT_SET: Final = "not_set"
# `reason` of a failure: `reg.exe` did not finish within ENABLE_TIMEOUT_S.
REASON_TIMEOUT: Final = "timeout"
