"""Where the AlmaLinux build container's packages come from (docs/ai/plans/m8.md, M8.3).

Used by `scripts/build_desktop_packages.py`: the AlmaLinux release of the container (its
`/etc/os-release`) and the vault URL of a package's source RPM, which the notices name for each
OS package. Standard library only.
"""

from pathlib import Path
from types import MappingProxyType

# The OS release file (ID and VERSION_ID name the AlmaLinux release of the build container).
OS_RELEASE = Path("/etc/os-release")
# Where AlmaLinux keeps the source RPMs of each release (`<vault>/<release>/<repository>/Source/Packages/`).
ALMALINUX_VAULT = "https://vault.almalinux.org"
# The AlmaLinux repositories by dnf's repository ids, as the vault names their folders.
ALMALINUX_REPOSITORIES = MappingProxyType({"baseos": "BaseOS", "appstream": "AppStream", "crb": "CRB"})


def _unquoted(field: str) -> str:
    """Return an OS release field without its surrounding space and quotes."""
    return field.strip().strip('"')


def os_release(path: Path = OS_RELEASE) -> dict[str, str]:
    """Return the fields of the OS release file (empty when it cannot be read)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    assignments = (line for line in text.splitlines() if "=" in line)
    pairs = (line.split("=", 1) for line in assignments)
    return {key.strip(): _unquoted(field) for key, field in pairs}


def vault_source(srpm: str, release: str, repository: str | None) -> str:
    """Return where the source RPM of an AlmaLinux package is: its vault URL, or the folders it is in."""
    folder = ALMALINUX_REPOSITORIES.get(repository or "")
    if folder is not None:
        packages = f"{ALMALINUX_VAULT}/{release}/{folder}/Source/Packages"
        return f"Source: {srpm}, {packages}/{srpm}"
    folders = ", ".join(ALMALINUX_REPOSITORIES.values())
    return f"Source: {srpm}, in {ALMALINUX_VAULT}/{release}/<{folders}>/Source/Packages/"
