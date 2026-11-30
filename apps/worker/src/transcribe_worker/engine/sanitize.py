"""The sanitizer of the texts a GPU diagnostic carries (architecture §5.3 "GPU report").

Used in the engine process (its start failure) and by the run (the diagnostic and the failed
status's error on that path); it lives in `engine` because the engine never imports `pipeline`.
It replaces the worker's secret values and URL user information (`user:password@`), drops URL
query strings, replaces Authorization and bearer values and key-like values (`key=`,
`"secret": ...`, `X-Api-Key: ...`), and bounds the text. Secret values shorter than
`REDACT_MIN_CHARS` are left alone. The patterns read at most `SANITIZE_SPAN_FACTOR` times the
limit (a bound on their time whatever the input); the secret values are replaced in the whole
text first, so the cut never splits one.
"""

import re
from collections.abc import Iterable

from transcribe_contracts.constants import DIAGNOSTIC_TEXT_MAX
from transcribe_worker.engine.constants import (
    AUTHORIZATION_PATTERN,
    BEARER_PATTERN,
    ELLIPSIS,
    KEY_ASSIGNMENT_PATTERN,
    KEY_FIELD_PATTERN,
    KEY_HEADER_PATTERN,
    REDACT_MIN_CHARS,
    REDACTED,
    SANITIZE_SPAN_FACTOR,
    URL_CREDENTIALS_PATTERN,
    URL_QUERY_PATTERN,
)


def hidden_values(candidates: Iterable[str | None]) -> tuple[str, ...]:
    """Return the secret values worth replacing: set, at least `REDACT_MIN_CHARS` long, each once."""
    kept = {candidate for candidate in candidates if candidate and len(candidate) >= REDACT_MIN_CHARS}
    # Longest first, so a secret that contains another is replaced whole.
    return tuple(sorted(kept, key=len, reverse=True))


def sanitized(text: str, secrets: Iterable[str], limit: int = DIAGNOSTIC_TEXT_MAX) -> str:
    """Return the text without secrets, URL credentials and queries, key-like values; at most `limit` characters."""
    for secret in hidden_values(secrets):
        text = text.replace(secret, REDACTED)
    span = limit * SANITIZE_SPAN_FACTOR
    cut = len(text) > span
    text = text[:span]
    text = re.sub(URL_CREDENTIALS_PATTERN, rf"\1{REDACTED}@", text)
    text = re.sub(URL_QUERY_PATTERN, r"\1", text)
    # Each key-like pattern keeps its group 1 (the name and separator) and replaces the value.
    for key_like in (
        AUTHORIZATION_PATTERN,
        BEARER_PATTERN,
        KEY_ASSIGNMENT_PATTERN,
        KEY_FIELD_PATTERN,
        KEY_HEADER_PATTERN,
    ):
        text = re.sub(key_like, rf"\1{REDACTED}", text)
    if cut and len(text) <= limit:
        # Shortened below the limit by the patterns: still marked as cut.
        return f"{text[: limit - len(ELLIPSIS)]}{ELLIPSIS}"
    return bounded(text, limit)


def bounded(text: str, limit: int) -> str:
    """Return the text cut to at most `limit` characters, its end marked when cut."""
    if len(text) <= limit:
        return text
    return f"{text[: limit - len(ELLIPSIS)]}{ELLIPSIS}"


def bounded_tail(text: str, limit: int) -> str:
    """Return the text's end, at most `limit` characters, its start marked when cut (a file name)."""
    if len(text) <= limit:
        return text
    start = len(text) - limit + len(ELLIPSIS)
    return f"{ELLIPSIS}{text[start:]}"
