"""The pytest-xdist workers of `scripts/check.py` (docs/ai/tooling.md has the measurements).

The desktop and worker tests run on xdist workers. `check.py` runs its targets at the same time,
so when several of these suites run at once each gets at most its share of the CPUs, and
together they start no more workers than there are CPUs. Standard library only.
"""

import os
from collections.abc import Collection

# Targets whose tests run on pytest-xdist workers; the others' suites are too short to gain.
PARALLEL_TARGETS = frozenset(("desktop", "worker"))
# pytest-xdist: one worker per CPU, each test sent to the next free worker (`load`).
PARALLEL_ARGS = ("-n", "auto", "--dist", "load")
# The cap on the workers of `-n auto`, set when several suites share the CPUs.
MAX_WORKERS_OPTION = "--maxprocesses"


def xdist_args(checked: Collection[str], *, serial: bool) -> tuple[str, ...]:
    """Return the xdist arguments of the parallel targets' tests; `checked` names the targets of the run.

    None with `serial`; with several parallel targets in `checked`, each is capped to its share of the CPUs.
    """
    if serial:
        return ()
    sharing = len(PARALLEL_TARGETS.intersection(checked))
    if sharing <= 1:
        return PARALLEL_ARGS
    # The CPUs this process may use (its affinity), logical ones.
    share = max(1, (os.process_cpu_count() or 1) // sharing)
    return (*PARALLEL_ARGS, MAX_WORKERS_OPTION, str(share))
