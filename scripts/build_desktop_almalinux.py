"""Where the AlmaLinux build container's packages come from (docs/ai/plans/m8.md, M8.3).

Used by `scripts/build_desktop_packages.py`: the AlmaLinux release of the container (its
`/etc/os-release`) and the vault URL of a package's source RPM, which the notices name for each
OS package. Standard library only.

Run as a script in the container (`python -B scripts/build_desktop_almalinux.py dnf-vault`), it
prints the dnf options, one per line, that name the vault's repositories of the container's own
release (`--repofrompath`, each checked with AlmaLinux's signing key and skipped when the vault
has no folder for the release yet): the release workflow reinstalls the library packages with
their documentation from there and from the regular repositories, so the reinstall finds the
installed versions also after AlmaLinux has moved on to its next minor release. Outside
AlmaLinux it prints nothing.
"""

import platform
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import MappingProxyType

# The OS release file (ID and VERSION_ID name the AlmaLinux release of the build container).
OS_RELEASE = Path("/etc/os-release")
# Where AlmaLinux keeps the source RPMs of each release (`<vault>/<release>/<repository>/Source/Packages/`).
ALMALINUX_VAULT = "https://vault.almalinux.org"
# The AlmaLinux repositories by dnf's repository ids, as the vault names their folders.
ALMALINUX_REPOSITORIES = MappingProxyType({"baseos": "BaseOS", "appstream": "AppStream", "crb": "CRB"})
# Prefix of the dnf ids of the vault repositories, before the regular repository id.
VAULT_REPOSITORY_PREFIX = "almalinux-vault-"
# AlmaLinux's package signing key of a major release (`<prefix><major>`).
SIGNING_KEY_PREFIX = "file:///etc/pki/rpm-gpg/RPM-GPG-KEY-AlmaLinux-"
# The command that prints the dnf options of the vault repositories.
DNF_VAULT_COMMAND = "dnf-vault"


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
    """Return where the source RPM of an AlmaLinux package is: its vault URL, or the folders it is in.

    `repository` is dnf's id of the repository the package came from, a regular one (`baseos`) or a
    vault one (`almalinux-vault-baseos`) alike.
    """
    folder = ALMALINUX_REPOSITORIES.get((repository or "").removeprefix(VAULT_REPOSITORY_PREFIX))
    if folder is not None:
        packages = f"{ALMALINUX_VAULT}/{release}/{folder}/Source/Packages"
        return f"Source: {srpm}, {packages}/{srpm}"
    folders = ", ".join(ALMALINUX_REPOSITORIES.values())
    return f"Source: {srpm}, in {ALMALINUX_VAULT}/{release}/<{folders}>/Source/Packages/"


def dnf_vault_options(release: Mapping[str, str], machine: str) -> list[str]:
    """Return dnf's options for the vault repositories of the OS release (none outside AlmaLinux)."""
    version = release.get("VERSION_ID", "")
    if release.get("ID") != "almalinux" or not version:
        return []
    key = f"{SIGNING_KEY_PREFIX}{version.split('.', 1)[0]}"
    options = []
    for repository, folder in ALMALINUX_REPOSITORIES.items():
        name = f"{VAULT_REPOSITORY_PREFIX}{repository}"
        url = f"{ALMALINUX_VAULT}/{version}/{folder}/{machine}/os/"
        options.append(f"--repofrompath={name},{url}")
        options.append(f"--setopt={name}.gpgcheck=1")
        options.append(f"--setopt={name}.gpgkey={key}")
        # Optional: the vault has no folder for the current minor release yet (the regular repositories serve it).
        options.append(f"--setopt={name}.skip_if_unavailable=1")
    return options


def main(argv: Sequence[str] | None = None) -> int:
    """Print the dnf options of the vault repositories, one per line; return the exit code."""
    given = sys.argv[1:] if argv is None else argv
    if list(given) != [DNF_VAULT_COMMAND]:
        sys.stderr.write(f"usage: build_desktop_almalinux.py {DNF_VAULT_COMMAND}\n")
        return 2
    for option in dnf_vault_options(os_release(), platform.machine()):
        sys.stdout.write(f"{option}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
