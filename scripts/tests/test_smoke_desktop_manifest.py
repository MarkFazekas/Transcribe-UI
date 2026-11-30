"""The manifest check of the Windows smoke test: `longPathAware` in both executables' manifests."""

import pytest
from smoke_desktop_checks import Smoke, check_manifests, long_path_aware
from smoke_desktop_process import HostLauncher

# The application part of the default manifest of PyInstaller 6.22.
AWARE = (
    b'<application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>'
    b'<longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>'
    b"</windowsSettings></application>"
)
# A manifest that declares the setting off.
NOT_AWARE = AWARE.replace(b">true<", b">false<")
# A manifest without the setting.
WITHOUT = b'<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0"></assembly>'


@pytest.mark.parametrize(("manifest", "aware"), [(AWARE, True), (NOT_AWARE, False), (WITHOUT, False)])
def test_long_path_aware(manifest: bytes, aware: bool) -> None:  # noqa: FBT001 - a parametrized expectation
    """Only a manifest that declares `longPathAware` true passes."""
    assert long_path_aware(manifest) is aware


def _smoke() -> Smoke:
    return Smoke("cli.exe", "gui.exe", "1", HostLauncher({}), 1, 1, {})


def _reader(path: str) -> bytes:
    if path == "gui.exe":
        msg = "No RT_MANIFEST resources found"
        raise ValueError(msg)
    return AWARE


def test_check_names_executables_without_it() -> None:
    """The check fails for an executable whose manifest lacks the setting or cannot be read."""
    assert check_manifests(_smoke(), lambda _path: AWARE).passed
    outcome = check_manifests(_smoke(), _reader)
    assert not outcome.passed
    assert outcome.detail == "gui.exe: no manifest could be read (ValueError: No RT_MANIFEST resources found)"
    assert (
        check_manifests(_smoke(), lambda _path: None).detail
        == "cli.exe: it has no manifest\ngui.exe: it has no manifest"
    )
