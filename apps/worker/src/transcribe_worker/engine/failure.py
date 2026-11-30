"""What the engine process reports when it cannot start: the runtime versions and the `StartFailure`.

Both are built in the engine process: the frames are the child's own, and the runtime versions
are read before the models load, so they are known whatever fails.
"""

import importlib
import traceback
from collections.abc import Callable, Iterator, Mapping, Sequence

from transcribe_contracts.constants import (
    DIAGNOSTIC_EXCEPTIONS_MAX,
    DIAGNOSTIC_FILE_MAX,
    DIAGNOSTIC_FRAMES_MAX,
    DIAGNOSTIC_NAME_MAX,
)
from transcribe_contracts.diagnostic import DiagnosticFrame
from transcribe_worker.engine.classes import StartFailure
from transcribe_worker.engine.constants import RUNTIME_READER
from transcribe_worker.engine.gpu import describe_error
from transcribe_worker.engine.sanitize import bounded, bounded_tail, sanitized


def read_runtime(factory: str) -> dict[str, str]:
    """Return the runtime versions of the engine module a factory path names; never raises.

    The module's `runtime_versions()` (`RUNTIME_READER`) is called without building the engine;
    a module without one reports nothing. Any failure, an import error included, is reported in
    place of the versions, so the start that follows still sends its own `StartFailure`.
    """
    module_name, _, _ = factory.partition(":")
    try:
        module = importlib.import_module(module_name)
        versions = _versions(getattr(module, RUNTIME_READER, None))
    except Exception as error:  # noqa: BLE001 - the versions must never stop the start (or its report)
        return {"error": describe_error(error)}
    return versions


# Runtime versions: name -> version.
type Versions = dict[str, str]
# A module's `runtime_versions`.
type RuntimeReader = Callable[[], Mapping[object, object]]


def _versions(reader: RuntimeReader | None) -> dict[str, str]:
    if reader is None:
        return {}
    pairs = reader().items()
    return {str(name): str(version) for name, version in pairs}


def start_failure(
    stage: str,
    problem: str,
    error: BaseException,
    runtime: dict[str, str],
    secrets: Sequence[str],
) -> StartFailure:
    """Return the sanitized report of a failed start.

    Args:
        stage: Where the start failed (`STAGE_*` of the contracts).
        problem: The error text to report (sanitized here).
        error: The exception, for its types and frames.
        runtime: The runtime versions read before the models load.
        secrets: The worker's secret values, replaced in every text.
    """
    frames = traceback.extract_tb(error.__traceback__)[-DIAGNOSTIC_FRAMES_MAX:]
    return StartFailure(
        stage=stage,
        error=sanitized(problem, secrets),
        exceptions=exception_types(error),
        frames=tuple(_frame(summary, secrets) for summary in frames),
        runtime=_sanitized_versions(runtime, secrets),
    )


def _sanitized_versions(runtime: Versions, secrets: Sequence[str]) -> Versions:
    """Return the runtime versions sanitized (a failed reading's text may hold anything), each bounded."""
    versions: Versions = {}
    for name, version in runtime.items():
        versions[name] = sanitized(version, secrets, DIAGNOSTIC_NAME_MAX)
    return versions


def _frame(summary: traceback.FrameSummary, secrets: Sequence[str]) -> DiagnosticFrame:
    """Return where a frame ran (file, line, function); never its locals, arguments or source line."""
    # Sanitized at full length, then cut from the start: the end of a path names the module.
    filename = sanitized(summary.filename, secrets, limit=len(summary.filename))
    return DiagnosticFrame(
        filename=bounded_tail(filename or "?", DIAGNOSTIC_FILE_MAX),
        line=summary.lineno or 0,
        function=bounded(summary.name or "?", DIAGNOSTIC_NAME_MAX),
    )


def exception_types(error: BaseException) -> tuple[str, ...]:
    """Return the type names of the error and its causes, at most `DIAGNOSTIC_EXCEPTIONS_MAX`."""
    names = (type(link).__name__ for link in _chain(error))
    return tuple(bounded(name, DIAGNOSTIC_NAME_MAX) for name in names)[:DIAGNOSTIC_EXCEPTIONS_MAX]


def _chain(error: BaseException) -> Iterator[BaseException]:
    """Yield the error, then each cause (or, unless suppressed, the context), each once."""
    seen: set[int] = set()
    link: BaseException | None = error
    while link is not None and id(link) not in seen:
        seen.add(id(link))
        yield link
        link = _cause(link)


def _cause(error: BaseException) -> BaseException | None:
    if error.__cause__ is not None or error.__suppress_context__:
        return error.__cause__
    return error.__context__
