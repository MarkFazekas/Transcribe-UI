"""The typed Runpod keys the accounts page need not ask about again, kept as salted hashes only.

Qt-free. The salt is random and lives as long as the window's view-models, so a hash says nothing
outside this process and a key's text is never kept.
"""

import hashlib
import hmac
import secrets

from pydantic import SecretStr

from transcribe_ui.gui.settings.constants import KEY_HASH_SALT_BYTES


class KeyHashes:
    """Salted hashes of Runpod keys (HMAC-SHA-256 with a random salt per instance)."""

    def __init__(self) -> None:
        """Start empty, with a fresh random salt."""
        self._salt = secrets.token_bytes(KEY_HASH_SALT_BYTES)
        self._kept: set[str] = set()

    def digest(self, key: SecretStr) -> str:
        """Return the key's salted hash."""
        plain = key.get_secret_value().encode()
        return hmac.new(self._salt, plain, hashlib.sha256).hexdigest()

    def add(self, digest: str) -> None:
        """Remember a key by its hash."""
        self._kept.add(digest)

    def holds(self, digest: str) -> bool:
        """Return whether a key with this hash was remembered."""
        return digest in self._kept

    def discard(self, digest: str) -> None:
        """Forget a key by its hash (nothing happens if it was not remembered)."""
        self._kept.discard(digest)
