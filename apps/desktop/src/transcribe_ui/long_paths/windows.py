"""Windows' long-path switch: its state, and switching it on with administrator rights.

`RtlAreLongPathsEnabled` (ntdll) is true only when the switch (`LongPathsEnabled` in the
registry) is on and the executable's manifest declares `longPathAware` (PyInstaller's and
python.exe's do); Windows reads the switch when a process starts, so a switch turned on later
takes a restart. Switching it on runs the system's `reg.exe` with the `runas` verb
(`ShellExecuteExW`): Windows asks the user for administrator rights (UAC), a declined prompt
fails with `ERROR_CANCELLED`, and the call waits until `reg.exe` has ended.

Only imported on Windows (`long_paths/ports.py`).
"""

import ntpath
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from ctypes import Structure, byref, c_int, c_long, c_ubyte, c_void_p, create_unicode_buffer, sizeof, wintypes

from transcribe_ui.long_paths.classes import LongPathState
from transcribe_ui.long_paths.constants import (
    ENABLE_ARGUMENTS,
    ENABLE_TIMEOUT_S,
    FILE_SYSTEM_KEY,
    LONG_PATHS_VALUE,
    REASON_TIMEOUT,
    REG_PROGRAM,
)
from transcribe_ui.long_paths.ports import Elevation, state_of

# Tells mypy (and a stray import elsewhere) that the rest is Windows-only.
assert sys.platform == "win32"

import winreg  # noqa: E402 - exists only on Windows, so after the guard
from ctypes import WinDLL, get_last_error  # noqa: E402 - exist only on Windows, so after the guard

# Windows error of a declined administrator prompt (`ERROR_CANCELLED`).
ERROR_CANCELLED = 1223
# `ShellExecuteExW` mask `SEE_MASK_NOCLOSEPROCESS`: return the started process's handle.
MASK_NO_CLOSE_PROCESS = 0x40
# `ShellExecuteExW` mask `SEE_MASK_NOASYNC`: finish before returning (the calling thread has no message loop).
MASK_NO_ASYNC = 0x100
# `ShellExecuteExW` mask `SEE_MASK_FLAG_NO_UI`: no error dialog of its own (the app shows the error).
MASK_NO_UI = 0x400
# Show command `SW_HIDE`: no console window for `reg.exe`.
SHOW_HIDDEN = 0
# Verb that runs a program with administrator rights.
RUN_AS_VERB = "runas"
# `WaitForSingleObject` result: the process has ended (`WAIT_OBJECT_0`).
WAIT_DONE = 0
# `WaitForSingleObject` result: the time ran out (`WAIT_TIMEOUT`).
WAIT_TIMED_OUT = 0x102
# `CoInitializeEx` flags `COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE`, which `ShellExecuteExW` asks for.
COM_APARTMENT = 0x2 | 0x4
# `CoInitializeEx` results after which `CoUninitialize` is due (`S_OK`, `S_FALSE`).
COM_STARTED = frozenset((0, 1))
# Milliseconds per second.
MS_PER_S = 1000
# Characters of the buffer that takes the system folder's path.
SYSTEM_FOLDER_BUFFER = 1024


class ShellExecuteInfo(Structure):
    """`SHELLEXECUTEINFOW`."""

    _fields_ = (  # noqa: WPS120 - the ctypes API names this attribute
        ("cbSize", wintypes.DWORD),
        ("fMask", wintypes.ULONG),
        ("hwnd", wintypes.HWND),
        ("lpVerb", wintypes.LPCWSTR),
        ("lpFile", wintypes.LPCWSTR),
        ("lpParameters", wintypes.LPCWSTR),
        ("lpDirectory", wintypes.LPCWSTR),
        ("nShow", c_int),
        ("hInstApp", wintypes.HINSTANCE),
        ("lpIDList", c_void_p),
        ("lpClass", wintypes.LPCWSTR),
        ("hkeyClass", wintypes.HKEY),
        ("dwHotKey", wintypes.DWORD),
        ("hIconOrMonitor", wintypes.HANDLE),
        ("hProcess", wintypes.HANDLE),
    )


def _kernel32() -> WinDLL:
    library = WinDLL("kernel32", use_last_error=True)
    library.GetSystemDirectoryW.argtypes = (wintypes.LPWSTR, wintypes.UINT)
    library.GetSystemDirectoryW.restype = wintypes.UINT
    library.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    library.WaitForSingleObject.restype = wintypes.DWORD
    library.GetExitCodeProcess.argtypes = (wintypes.HANDLE, wintypes.LPDWORD)
    library.GetExitCodeProcess.restype = wintypes.BOOL
    library.CloseHandle.argtypes = (wintypes.HANDLE,)
    library.CloseHandle.restype = wintypes.BOOL
    return library


def _shell32() -> WinDLL:
    library = WinDLL("shell32", use_last_error=True)
    library.ShellExecuteExW.argtypes = (c_void_p,)
    library.ShellExecuteExW.restype = wintypes.BOOL
    return library


def _windows_error(code: int) -> Elevation:
    return Elevation("failed", f"windows_error_{code}")


def process_long_paths() -> bool:
    """Return whether this process can use paths longer than MAX_PATH (switch on and manifest aware)."""
    try:
        check = WinDLL("ntdll").RtlAreLongPathsEnabled
    except AttributeError:
        # Windows before 10 version 1607 has no long paths.
        return False
    check.argtypes = ()
    check.restype = c_ubyte
    return bool(check())


def switch_on() -> bool:
    """Return whether Windows' long-path switch is on in the registry (missing or unreadable: off)."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, FILE_SYSTEM_KEY) as key:
            switch, kind = winreg.QueryValueEx(key, LONG_PATHS_VALUE)
    except OSError:
        return False
    return kind == winreg.REG_DWORD and bool(switch)


def system_program(name: str) -> str:
    """Return the path of a program in Windows' system folder (not looked up on `PATH`).

    Raises:
        OSError: The system folder cannot be read.
    """
    buffer = create_unicode_buffer(SYSTEM_FOLDER_BUFFER)
    length = _kernel32().GetSystemDirectoryW(buffer, SYSTEM_FOLDER_BUFFER)
    if not length or length >= SYSTEM_FOLDER_BUFFER:
        code = get_last_error()
        raise OSError(code, f"GetSystemDirectoryW failed (Windows error {code})")
    return ntpath.join(buffer.value, name)


@contextmanager
def _com_apartment() -> Iterator[None]:
    """Initialise COM on this thread for `ShellExecuteExW`, as Windows asks; a thread that has it keeps it."""
    ole32 = WinDLL("ole32")
    ole32.CoInitializeEx.argtypes = (c_void_p, wintypes.DWORD)
    # Not ctypes' HRESULT, which raises for `RPC_E_CHANGED_MODE` (COM already set up otherwise: fine).
    ole32.CoInitializeEx.restype = c_long
    started = ole32.CoInitializeEx(None, COM_APARTMENT) in COM_STARTED
    try:
        yield
    finally:
        if started:
            ole32.CoUninitialize()


def _waited(process: int, timeout_s: float) -> Elevation:
    kernel32 = _kernel32()
    waited = kernel32.WaitForSingleObject(process, int(timeout_s * MS_PER_S))
    if waited == WAIT_TIMED_OUT:
        return Elevation("failed", REASON_TIMEOUT)
    if waited != WAIT_DONE:
        return _windows_error(get_last_error())
    exit_code = wintypes.DWORD()
    if not kernel32.GetExitCodeProcess(process, byref(exit_code)):
        return _windows_error(get_last_error())
    if exit_code.value:
        return Elevation("failed", f"exit_code_{exit_code.value}")
    return Elevation("enabled")


def run_elevated(program: str, arguments: str, timeout_s: float) -> Elevation:
    """Run the program with administrator rights, hidden, and wait up to `timeout_s` for it to end successfully."""
    execution = ShellExecuteInfo()
    execution.cbSize = sizeof(execution)
    execution.fMask = MASK_NO_CLOSE_PROCESS | MASK_NO_ASYNC | MASK_NO_UI
    execution.lpVerb = RUN_AS_VERB
    execution.lpFile = program
    execution.lpParameters = arguments
    execution.nShow = SHOW_HIDDEN
    with _com_apartment():
        started = _shell32().ShellExecuteExW(byref(execution))
        code = 0 if started else get_last_error()
    if code == ERROR_CANCELLED:
        return Elevation("declined")
    if not started:
        return _windows_error(code)
    process = execution.hProcess
    if not process:
        # No process was started (Windows handed the request elsewhere): nothing to wait for.
        return Elevation("failed", "no_process")
    # The waiting only calls Windows, which reports failures by its results: nothing raises here.
    waited = _waited(process, timeout_s)
    _kernel32().CloseHandle(process)
    return waited


class WindowsLongPaths:
    """Windows' long-path switch, read and set for real."""

    def state(self) -> LongPathState:
        """Return the long-path state now (the switch is read from the registry at every call)."""
        return state_of(process=process_long_paths(), switch=switch_on())

    def enable(self) -> Elevation:
        """Switch long paths on through the system's `reg.exe` with administrator rights; wait until it ended."""
        try:
            program = system_program(REG_PROGRAM)
        except OSError as error:
            return _windows_error(error.errno or 0)
        return run_elevated(program, ENABLE_ARGUMENTS, ENABLE_TIMEOUT_S)
