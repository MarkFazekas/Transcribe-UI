"""The engine process's start failure (plans/secure-gpus.md §5a "The GPU report").

`serve` runs in-process with a recording pipe end, so each test sees the `StartFailure` a failed
start sends: its stage, its sanitized error, the child's own (bounded) frames and the runtime
versions read before the models load. The secrets come from the real child configuration
(`WorkerConfig.from_env` over a test environment), as the worker hands them to the engine.
"""

import logging
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from transcribe_contracts.constants import (
    DIAGNOSTIC_FRAMES_MAX,
    DIAGNOSTIC_TEXT_MAX,
    STAGE_MODEL_LOAD,
    STAGE_SELF_TEST_DECODE,
    STAGE_SELF_TEST_TORCH,
)
from transcribe_worker.engine.classes import StartFailure
from transcribe_worker.engine.constants import (
    ELLIPSIS,
    FAKE_BROKEN_FLAG_ENV,
    FAKE_GPU_PROBE_FACTORY,
    FAKE_SELF_TEST_FAIL_FLAG_ENV,
    FAKE_SELF_TEST_TORCH_MARK,
    MESSAGE_GPU,
    MESSAGE_START_FAILED,
    REDACTED,
    WHISPERX_ASR_LOGGER,
)
from transcribe_worker.engine.failure import read_runtime
from transcribe_worker.engine.fake import FakeTranscriber
from transcribe_worker.engine.host import drop_language_notice, serve
from transcribe_worker.engine.sanitize import sanitized
from transcribe_worker.pipeline.config import WorkerConfig

FAKE_FACTORY = "transcribe_worker.engine.fake:FakeTranscriber"
MISSING_FACTORY = "transcribe_worker.engine.no_such_engine:Engine"
NOW = datetime.fromisoformat("2026-11-30T12:00:00+00:00")
# Repetitions of "a." in the long-token test: 100 000 characters.
LONG_TOKEN_PAIRS = 50_000
# Repetitions of a crafted unit ("a-", "a_key-", "a://") that once cost quadratic or cubic time.
CRAFTED_REPEATS = 20_000
# Seconds a sanitizing may take at most in the timing tests (generous; quadratic time takes minutes).
FAST_S = 2
# A URL scheme of the longest length the patterns match (32 characters).
LONGEST_SCHEME = "abcdefghijklmnopqrstuvwxyz+.-012"
# Fake secrets of the test environment: an R2 key pair and a pod key, all long enough to be hidden.
R2_KEY_ID = "r2-key-id-0123456789abcdef"
R2_SECRET = "r2-secret-ABCDEFGHIJKLMNOP"  # noqa: S105 - a fake credential
POD_KEY = "rpa_POD_KEY_0123456789"
# A text a failure might hold: every secret, a signed URL and an Authorization header.
LEAKY = (
    f"upload of https://bucket.example/k?X-Amz-Credential={R2_KEY_ID}&sig=abc failed "
    f"(Authorization: Bearer {POD_KEY}); key id {R2_KEY_ID}, secret {R2_SECRET}"
)
# Frames a deep failure goes through (more than a diagnostic keeps).
DEEP_FRAMES = DIAGNOSTIC_FRAMES_MAX + 5


class RecordingConnection:
    """The parent's end of the pipe as `serve` sees it: it records what is sent, then asks to stop."""

    def __init__(self) -> None:
        """Start with nothing sent."""
        self.sent: list[tuple[str, Any]] = []

    def send(self, message: tuple[str, Any]) -> None:
        """Record a message."""
        self.sent.append(message)

    def recv(self) -> None:
        """Answer the stop message (None) at once."""


@pytest.fixture(autouse=True)
def _no_lasting_filter() -> Iterator[None]:
    """Remove the notice filter `serve` adds to WhisperX's logger."""
    yield
    logging.getLogger(WHISPERX_ASR_LOGGER).removeFilter(drop_language_notice)


def child_config(tmp_path: Path, **overrides: str) -> WorkerConfig:
    """Return the worker configuration a pod with the test secrets would read."""
    env = {
        "TRANSCRIBE_RUN_ID": "01JDA4B7C8D9E0F1G2H3J4K5M6",
        "R2_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com",
        "R2_BUCKET": "bucket",
        "R2_ACCESS_KEY_ID": R2_KEY_ID,
        "R2_SECRET_ACCESS_KEY": R2_SECRET,
        "RUNPOD_POD_ID": "abc123",
        "RUNPOD_API_KEY": POD_KEY,
        "TRANSCRIBE_WORK_DIR": str(tmp_path),
        **overrides,
    }
    return WorkerConfig.from_env(env, NOW)


def start_failure(config: WorkerConfig | None = None, factory: str = FAKE_FACTORY) -> StartFailure:
    """Run a start in-process and return the `StartFailure` it sent (it must fail)."""
    connection = RecordingConnection()
    redacted = () if config is None else config.redacted_values
    serve(connection, factory, FAKE_GPU_PROBE_FACTORY, redacted)  # type: ignore[arg-type]  # a duck-typed pipe end
    assert [kind for kind, _ in connection.sent] == [MESSAGE_GPU, MESSAGE_START_FAILED]
    return StartFailure.model_validate(connection.sent[1][1])


def _leaky_start(_self: FakeTranscriber) -> None:
    raise RuntimeError(LEAKY)


def _deep(depth: int) -> None:
    if depth:
        _deep(depth - 1)
        return
    msg = "deep failure"
    raise RuntimeError(msg)


def _deep_start(_self: FakeTranscriber) -> None:
    _deep(DEEP_FRAMES)


def test_a_model_load_failure_reports_everything(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A model that does not load: stage `model_load`, the error, the child's frames and the versions read before."""
    flag = tmp_path / "broken"
    flag.touch()
    monkeypatch.setenv(FAKE_BROKEN_FLAG_ENV, str(flag))

    failure = start_failure()

    assert (failure.stage, failure.error, failure.exceptions) == (
        STAGE_MODEL_LOAD,
        "FakeError: scripted start failure",
        ("FakeError",),
    )
    assert failure.runtime == {"fake": "1"}
    assert failure.frames[-1].function == "__init__"
    assert failure.frames[-1].filename.endswith("fake.py")


@pytest.mark.parametrize(
    ("mark", "stage"),
    [("", STAGE_SELF_TEST_DECODE), (FAKE_SELF_TEST_TORCH_MARK, STAGE_SELF_TEST_TORCH)],
    ids=["decode", "torch"],
)
def test_a_self_test_failure_names_its_step(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, mark: str, stage: str
) -> None:
    """Each self-test step's failure arrives with its own stage, the GPU in the error and the runtime versions."""
    flag = tmp_path / "gpu-broken"
    flag.write_text(mark, encoding="utf-8")
    monkeypatch.setenv(FAKE_SELF_TEST_FAIL_FLAG_ENV, str(flag))

    failure = start_failure()

    assert failure.stage == stage
    assert failure.error.startswith("GPU self-test failed on Fake GPU (sm_86) after ")
    assert (failure.runtime, failure.frames[-1].function) == ({"fake": "1"}, "_fail_self_test")


def test_frames_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    """A deep failure keeps only the last `DIAGNOSTIC_FRAMES_MAX` frames, the innermost last."""
    monkeypatch.setattr(FakeTranscriber, "__init__", _deep_start)

    failure = start_failure()

    assert len(failure.frames) == DIAGNOSTIC_FRAMES_MAX
    assert {frame.function for frame in failure.frames} == {"_deep"}


def test_a_missing_engine_module_still_reports(tmp_path: Path) -> None:
    """An import error cannot kill the child without a report: the runtime reader returns it in place of the versions."""
    failure = start_failure(child_config(tmp_path), MISSING_FACTORY)

    assert failure.stage == STAGE_MODEL_LOAD
    assert failure.error.startswith("ModuleNotFoundError: ")
    assert failure.runtime["error"].startswith("ModuleNotFoundError: ")


def test_the_runtime_reader_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """A reader that raises, a missing module and a module without a reader: no exception, never."""
    monkeypatch.setattr("transcribe_worker.engine.fake.runtime_versions", _leaky_start)

    assert read_runtime(FAKE_FACTORY)["error"].startswith("TypeError: ")
    assert read_runtime(MISSING_FACTORY)["error"].startswith("ModuleNotFoundError: ")
    assert read_runtime("transcribe_worker.engine.fake_gpu:FakeGpuProbe") == {}


def test_the_child_hides_the_worker_secrets(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The child's report holds no secret value of the real child configuration, no URL query, no bearer token."""
    monkeypatch.setattr(FakeTranscriber, "__init__", _leaky_start)

    failure = start_failure(child_config(tmp_path))

    for secret in (R2_KEY_ID, R2_SECRET, POD_KEY, "X-Amz-Credential", "sig=abc"):
        assert secret not in failure.error
    assert failure.error.count(REDACTED) == len((POD_KEY, R2_KEY_ID, R2_SECRET))
    assert "https://bucket.example/k failed" in failure.error


def test_short_or_missing_secrets_change_nothing(tmp_path: Path) -> None:
    """Secret values under 8 characters (an empty key, none at all) are not hidden: the text stays as it is."""
    config = child_config(tmp_path, R2_ACCESS_KEY_ID="short", RUNPOD_API_KEY="")
    text = "an error naming short and nothing else"

    secrets = [secret.get_secret_value() for secret in config.redacted_values]

    assert secrets == [R2_SECRET]
    assert sanitized(text, secrets) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("GET https://user:pw@host.example/path failed", f"GET https://{REDACTED}@host.example/path failed"),
        ("s3://key:p@ss@bucket/k?sig=abc", f"s3://{REDACTED}@bucket/k"),
        ("https://token@host.example", f"https://{REDACTED}@host.example"),
        ("https://host.example/a@b and mail@example.org", "https://host.example/a@b and mail@example.org"),
        ("git+ssh://user:pw@host.example/repo", f"git+ssh://{REDACTED}@host.example/repo"),
        (f"{LONGEST_SCHEME}://user:pw@host.example", f"{LONGEST_SCHEME}://{REDACTED}@host.example"),
    ],
    ids=["user-password", "at-in-password", "user-only", "no-userinfo", "git-ssh", "longest-scheme"],
)
def test_url_credentials_are_hidden(text: str, expected: str) -> None:
    """A URL's user information (up to the authority's last "@") is replaced; the scheme and host stay."""
    assert sanitized(text, ()) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("api_key=abc", f"api_key={REDACTED}"),
        ('"secret": "x"', f'"secret": {REDACTED}'),
        ("X-Api-Key: v", f"X-Api-Key: {REDACTED}"),
        ("aws_secret_access_key: v", f"aws_secret_access_key: {REDACTED}"),
        ("Authorization: Basic x", f"Authorization: {REDACTED}"),
        ("foo-api_key=abc", f"foo-api_key={REDACTED}"),
        ('"access_key_id": "v"', f'"access_key_id": {REDACTED}'),
        ("KeyError: x", "KeyError: x"),
        ("monkey_patch: x", "monkey_patch: x"),
        ("token_id: x", "token_id: x"),
    ],
    ids=[
        "assignment",
        "json-field",
        "header",
        "underscored-header",
        "authorization-basic",
        "joined-assignment",
        "json-key-id",
        "key-error",
        "no-key-word",
        "key-word-first",
    ],
)
def test_key_like_values_are_hidden(text: str, expected: str) -> None:
    """Key-like values are replaced, names kept; a name without a key-like word after its first "-" or "_" stays."""
    assert sanitized(text, ()) == expected


def test_a_long_scheme_like_token_is_fast() -> None:
    """A long dotted token without "://" costs linear time (the scheme part is bounded)."""
    text = "a." * LONG_TOKEN_PAIRS
    started = time.perf_counter()
    cleaned = sanitized(text, (), limit=len(text))
    assert time.perf_counter() - started < FAST_S
    assert cleaned == text


@pytest.mark.parametrize("unit", ["a-", "a_key-", "a://"], ids=["dashes", "key-names", "schemes"])
def test_a_crafted_text_is_fast(unit: str) -> None:
    """Runs that once cost quadratic or cubic time are read in linear time (no cut: the limit is the length)."""
    text = unit * CRAFTED_REPEATS
    started = time.perf_counter()
    cleaned = sanitized(text, (), limit=len(text))
    assert time.perf_counter() - started < FAST_S
    assert cleaned == text


def test_a_cut_text_is_marked() -> None:
    """A text cut before the patterns ends with the ellipsis, also when the patterns shortened it below the limit."""
    query = "q" * DIAGNOSTIC_TEXT_MAX * 4
    cleaned = sanitized(f"https://host.example/a?{query}", ())
    assert cleaned == f"https://host.example/a{ELLIPSIS}"


def test_the_config_never_shows_the_secrets(tmp_path: Path) -> None:
    """The child configuration's repr and dumps leave the secret values out (the engine gets them as arguments)."""
    config = child_config(tmp_path)

    shown = (repr(config), str(config.model_dump()), config.model_dump_json())

    for text in shown:
        for secret in (R2_KEY_ID, R2_SECRET, POD_KEY):
            assert secret not in text
