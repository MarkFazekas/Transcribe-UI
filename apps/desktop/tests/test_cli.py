"""Flow tests of the CLI frontend: cancellation, request files, stdin, failures, the installed entry point."""

import io
import signal
import subprocess
import sys
import sysconfig
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import override

import pytest

from support.credentials import (
    TEST_ACCESS_KEY_ID,
    TEST_BUCKET,
    TEST_ENDPOINT,
    TEST_RUNPOD_KEY,
    TEST_SECRET,
)
from support.fakes import seeded_ports
from support.golden import SNAPSHOT_DIR
from transcribe_ui.api.backend import Backend
from transcribe_ui.api.classes import ErrorBody, ErrorResponse, GetAppInfoRequest, GetAppInfoResponse, Response
from transcribe_ui.api.errors import CancelledError
from transcribe_ui.api.info import app_version, get_app_info
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.api.routes import Route
from transcribe_ui.api.schema import response_adapter
from transcribe_ui.cli.console import Console
from transcribe_ui.cli.constants import (
    EXIT_CANCELLED,
    EXIT_ERROR,
    EXIT_INVALID_REQUEST,
    EXIT_OK,
    NOT_UTF8_MESSAGE,
    UTF8_BOM,
)
from transcribe_ui.cli.main import main
from transcribe_ui.cli.run_command import BackendFactory
from transcribe_ui.credentials.classes import CredentialName

GET_APP_INFO = b'{"action": "get_app_info"}'
# A request whose problem location echoes a non-ASCII field name.
NON_ASCII_INVALID = '{"action": "get_app_info", "kérés": 1}'.encode()
SUBPROCESS_TIMEOUT_S = 60
CRASH_DETAIL = "internal detail that must not leak"
# Name of the request files the tests write.
REQUEST_FILE = "request.json"
# Every sentinel credential, by name (a store that holds them all).
EVERY_CREDENTIAL: Mapping[CredentialName, str] = MappingProxyType(
    {
        "r2_endpoint_url": TEST_ENDPOINT,
        "r2_bucket": TEST_BUCKET,
        "r2_access_key_id": TEST_ACCESS_KEY_ID,
        "r2_secret_access_key": TEST_SECRET,
        "runpod_api_key": TEST_RUNPOD_KEY,
    },
)


def _interrupt_then_finish(interrupts: int, request: GetAppInfoRequest, context: RequestContext) -> Response:
    for _ in range(interrupts):
        signal.raise_signal(signal.SIGINT)
    context.check_cancelled()
    return get_app_info(request, context)


def _seeded_backend(root: Path) -> Backend:
    # The CLI closes the backend when the command ends (its R2 clients and local state).
    return Backend(seeded_ports(root))


def _broken_backend() -> Backend:
    raise RuntimeError(CRASH_DETAIL)


def _run_with_stderr(request_file: Path, make_backend: BackendFactory | None = None) -> tuple[int, Response, bytes]:
    """Run the request file; return the exit code, the one response on stdout and what stderr got."""
    factory = partial(_seeded_backend, request_file.parent) if make_backend is None else make_backend
    stdout = io.BytesIO()
    stderr = io.BytesIO()
    code = main(["run", str(request_file)], make_backend=factory, console=Console(stdout=stdout, stderr=stderr))
    # Parses one JSON document only: a second response on stdout fails here.
    return code, response_adapter().validate_json(stdout.getvalue()), stderr.getvalue()


def _run(request_file: Path, make_backend: BackendFactory | None = None) -> tuple[int, Response]:
    code, response, _stderr = _run_with_stderr(request_file, make_backend)
    return code, response


def _error_code(response: Response) -> str:
    assert isinstance(response, ErrorResponse)
    return response.error.code


@pytest.mark.parametrize("interrupts", [1, 2])
def test_ctrl_c_cancels_the_request(tmp_path: Path, interrupts: int) -> None:
    """The first Ctrl+C cancels at the next check, a second one at once; both answer alike with 130."""
    run = partial(_interrupt_then_finish, interrupts)
    backend = Backend(seeded_ports(tmp_path), {"get_app_info": Route(run=run, needs_database=False)})
    request_file = tmp_path / REQUEST_FILE
    request_file.write_bytes(GET_APP_INFO)
    original_handler = signal.getsignal(signal.SIGINT)
    code, response = _run(request_file, lambda: backend)
    assert code == EXIT_CANCELLED
    assert response == ErrorResponse(action="get_app_info", error=CancelledError().body())
    assert signal.getsignal(signal.SIGINT) is original_handler


def test_unreadable_request_file_is_refused(tmp_path: Path) -> None:
    """A missing request file is answered with an error response and exit code 2."""
    code, response = _run(tmp_path / "missing.json")
    assert code == EXIT_INVALID_REQUEST
    assert _error_code(response) == "request_unreadable"


def test_utf8_bom_is_accepted(tmp_path: Path) -> None:
    """A UTF-8 request file with a byte order mark (Windows editors) is read."""
    request_file = tmp_path / REQUEST_FILE
    request_file.write_bytes(UTF8_BOM + GET_APP_INFO)
    code, response = _run(request_file)
    assert code == EXIT_OK
    assert isinstance(response, GetAppInfoResponse)


def test_utf16_request_file_is_refused(tmp_path: Path) -> None:
    """A UTF-16 request file (PowerShell 5.1 redirection) is refused with a clear message."""
    request_file = tmp_path / REQUEST_FILE
    request_file.write_bytes(GET_APP_INFO.decode("utf-8").encode("utf-16"))
    code, response = _run(request_file)
    assert code == EXIT_INVALID_REQUEST
    assert isinstance(response, ErrorResponse)
    assert response.error == ErrorBody(code="invalid_request", message=NOT_UTF8_MESSAGE)


def test_failure_outside_a_request_answers_json(tmp_path: Path) -> None:
    """A failure outside `Backend.execute` (here building the backend) gives `internal_error`, exit 1."""
    request_file = tmp_path / REQUEST_FILE
    request_file.write_bytes(GET_APP_INFO)
    code, response = _run(request_file, _broken_backend)
    assert code == EXIT_ERROR
    assert _error_code(response) == "internal_error"
    assert CRASH_DETAIL not in response_adapter().dump_json(response).decode("utf-8")


class CloseFails(Backend):
    """A backend whose `close` fails after closing (a client or the database that cannot be closed)."""

    @override
    def close(self) -> None:
        """Close the seeded state, then fail.

        Raises:
            OSError: Always.
        """
        super().close()
        raise OSError(CRASH_DETAIL)


class CloseInterrupted(Backend):
    """A backend whose `close` is interrupted by a Ctrl+C (after the command answered)."""

    @override
    def close(self) -> None:
        """Close the seeded state, then stop as a Ctrl+C does.

        Raises:
            KeyboardInterrupt: Always.
        """
        super().close()
        raise KeyboardInterrupt


def _with_credentials(root: Path, backend: type[Backend]) -> Backend:
    """Return `backend` over seeded ports whose store holds every sentinel credential."""
    ports = seeded_ports(root)
    ports.credentials.store(EVERY_CREDENTIAL)
    return backend(ports)


@pytest.mark.usefixtures("no_credential_logs")
@pytest.mark.parametrize(
    ("backend", "logged"),
    [
        (CloseFails, "Closing the backend failed after the command"),
        (CloseInterrupted, "Closing the backend was interrupted after the command"),
    ],
)
def test_a_failing_close_keeps_the_answer(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, backend: type[Backend], logged: str
) -> None:
    """A close that fails or is interrupted after the command is only logged: one response, the command's exit code.

    Nothing reaches stderr, and the logged traceback shows no credential (`no_credential_logs`).
    """
    request_file = tmp_path / REQUEST_FILE
    request_file.write_bytes(GET_APP_INFO)
    code, response, stderr = _run_with_stderr(request_file, partial(_with_credentials, tmp_path, backend))
    assert (code, stderr) == (EXIT_OK, b"")
    assert isinstance(response, GetAppInfoResponse)
    assert logged in caplog.text


def test_missing_command_is_refused() -> None:
    """A command line without a command is answered with an error response and exit code 2."""
    stdout = io.BytesIO()
    assert main([], console=Console(stdout=stdout)) == EXIT_INVALID_REQUEST
    assert _error_code(response_adapter().validate_json(stdout.getvalue())) == "invalid_arguments"


def test_cli_schema_prints_the_request_union() -> None:
    """`transcribe-ui schema` prints the request union's schema (the committed snapshot)."""
    stdout = io.BytesIO()
    assert main(["schema"], console=Console(stdout=stdout)) == EXIT_OK
    assert stdout.getvalue() == (SNAPSHOT_DIR / "Request.schema.json").read_bytes()


def _run_entry_point(*args: str | Path, stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    name = "transcribe-ui.exe" if sys.platform == "win32" else "transcribe-ui"
    script = Path(sysconfig.get_path("scripts")) / name
    return subprocess.run(  # noqa: S603 - runs the entry point installed from this repo
        [script, *args],
        input=stdin,
        capture_output=True,
        timeout=SUBPROCESS_TIMEOUT_S,
        check=False,
    )


def test_installed_entry_point_runs_a_request(tmp_path: Path) -> None:
    """The installed `transcribe-ui` script runs a request and prints UTF-8 JSON with LF line ends."""
    request_file = tmp_path / "kérés.json"
    request_file.write_bytes(GET_APP_INFO)
    completed = _run_entry_point("run", request_file)
    assert completed.returncode == EXIT_OK, completed.stderr
    assert not completed.stderr
    assert b"\r" not in completed.stdout
    assert completed.stdout.endswith(b"}\n")
    response = response_adapter().validate_json(completed.stdout)
    assert isinstance(response, GetAppInfoResponse)


def test_installed_entry_point_prints_the_version() -> None:
    """`transcribe-ui --version` prints the app version with an LF line end."""
    completed = _run_entry_point("--version")
    assert completed.returncode == EXIT_OK, completed.stderr
    assert completed.stdout == f"transcribe-ui {app_version()}\n".encode()


@pytest.mark.parametrize(
    ("document", "expected"),
    [(GET_APP_INFO, EXIT_OK), (NON_ASCII_INVALID, EXIT_INVALID_REQUEST)],
)
def test_installed_entry_point_reads_stdin(tmp_path: Path, document: bytes, expected: int) -> None:
    """The installed script reads a piped UTF-8 request with `run -` and answers like `run <file>`."""
    request_file = tmp_path / REQUEST_FILE
    request_file.write_bytes(document)
    piped = _run_entry_point("run", "-", stdin=document)
    assert piped.returncode == expected, piped.stderr
    assert not piped.stderr
    response_adapter().validate_json(piped.stdout)
    from_file = _run_entry_point("run", request_file)
    assert (piped.returncode, piped.stdout) == (from_file.returncode, from_file.stdout)


def test_credentials_refused_from_a_pipe() -> None:
    """`credentials` with a pipe on stdin asks nothing and answers `invalid_arguments` (exit 2)."""
    completed = _run_entry_point("credentials", stdin=b"secret\n")
    assert completed.returncode == EXIT_INVALID_REQUEST
    assert not completed.stderr
    assert _error_code(response_adapter().validate_json(completed.stdout)) == "invalid_arguments"
