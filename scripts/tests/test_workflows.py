"""The structure of the GitHub workflows: what a later edit must not break silently.

Every workflow: each job has a timeout and each action is pinned by its commit SHA with the
version as a comment (the form Dependabot updates). `ci.yml`: one paths filter per check target,
each covering its member's folder; every push to `main` runs on its own; the split legs name
every shard of one suite, whose durations file parses, and the shards together collect exactly the
whole suite (pytest-split guarantees it by construction; this guards an upgrade or a changed
option: each shard is collected, not run, with the command `scripts/check.py --split` builds).
`release-desktop.yml`: a pull request
starts on a label without a paths filter, every job waits for `scope`, `publish` stays on
`main`, and the label is spelled the same everywhere.
"""

import json
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml
from check import DURATIONS_FILE, Part, Split, Target, build_steps, discover_targets

REPO_ROOT = Path(__file__).resolve().parents[2]
# The workflows.
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
# The ci workflow, with the paths filters and the test matrix.
CI = WORKFLOWS / "ci.yml"
# The desktop release workflow.
RELEASE_DESKTOP = WORKFLOWS / "release-desktop.yml"
# Encoding of the workflow files.
ENCODING = "utf-8"
# The filter that every target's filter includes (shared configuration).
SHARED_FILTER = "shared"
# The label that makes a pull request build the desktop release.
RELEASE_LABEL = "release-build"
# Where the desktop release workflow names the label: the concurrency group, `scope`'s condition, FORCED.
LABEL_PLACES = 3
# An action reference: owner/name[/path]@<40 hex digits>, two spaces, `# v<version>`.
PINNED_USES = re.compile(r"uses: [\w.-]+/[\w./-]+@[0-9a-f]{40}  # v\d+(?:\.\d+)*$")
# A label name compared or looked up in an expression (`label.name != '...'`, `labels.*.name, '...'`).
LABEL_NAME = re.compile(r"labels?(?:\.\*)?\.name(?:\s*[!=]=\s*|,\s*)'(?P<label>[^']*)'")
# The split legs in the matrix step's script: the target, then its shards (`split: ("1/2", "2/2")`).
SPLIT_LEGS = re.compile(r'select\(\. == "(?P<target>\w+)"\)[^\n]*split: \((?P<shards>[^)]*)\)')
# What only a push to main or a dispatch on main may run (the `publish` job's condition).
MAIN_ONLY = (
    "github.ref == 'refs/heads/main' && (github.event_name == 'push' || github.event_name == 'workflow_dispatch')"
)

# Seconds one shard's collection may take (a few seconds warm, about 20 cold).
COLLECT_TIMEOUT_S = 300
# The summary of a deselecting collection: selected/total ("833/2269 tests collected").
COLLECTED = re.compile(r"^(?P<selected>\d+)/(?P<total>\d+) tests collected", re.MULTILINE)

type Mapping = dict[str, Any]


def load(path: Path) -> Mapping:
    """Return a parsed workflow, with its `on` triggers under `"on"` (YAML 1.1 reads the key as True)."""
    raw: dict[str | bool, Any] = yaml.safe_load(path.read_text(encoding=ENCODING))
    return {"on" if key is True else str(key): setting for key, setting in raw.items()}


def workflow_paths() -> list[Path]:
    """Return every workflow file."""
    return sorted(WORKFLOWS.glob("*.yml"))


def needed(job: Mapping) -> list[str]:
    """Return the jobs a job needs (`needs` is a name or a list of names)."""
    needs = job.get("needs", [])
    return [needs] if isinstance(needs, str) else list(needs)


def ancestors(jobs: Mapping, name: str) -> set[str]:
    """Return every job the named job waits for, directly or through others."""
    found: set[str] = set()
    pending = needed(jobs[name])
    while pending:
        parent = pending.pop()
        if parent not in found:
            found.add(parent)
            pending.extend(needed(jobs[parent]))
    return found


def ci_filters() -> Mapping:
    """Return ci.yml's paths filters (the `changes` job's `filters` text, parsed)."""
    steps = load(CI)["jobs"]["changes"]["steps"]
    filters: Mapping = next(yaml.safe_load(step["with"]["filters"]) for step in steps if step.get("id") == "filter")
    return filters


def flattened(patterns: list[Any]) -> list[str]:
    """Return a filter's patterns with the included filters (YAML aliases, nested lists) spread out."""
    flat: list[str] = []
    for pattern in patterns:
        flat.extend(flattened(pattern) if isinstance(pattern, list) else [pattern])
    return flat


@pytest.mark.parametrize("path", workflow_paths(), ids=lambda path: path.name)
def test_every_job_has_a_timeout(path: Path) -> None:
    """A hung job fails within its own limit instead of GitHub's six hours."""
    jobs = load(path)["jobs"]
    without = [name for name, job in jobs.items() if not isinstance(job.get("timeout-minutes"), int)]
    assert not without


@pytest.mark.parametrize("path", workflow_paths(), ids=lambda path: path.name)
def test_every_action_is_pinned_by_sha(path: Path) -> None:
    """`uses: owner/name@<sha>  # v<version>`: immutable, and the form Dependabot keeps up to date."""
    lines = path.read_text(encoding=ENCODING).splitlines()
    unpinned = [line.strip() for line in lines if "uses:" in line and not PINNED_USES.search(line)]
    assert not unpinned


def test_every_target_has_a_paths_filter() -> None:
    """ci.yml filters by target name; each member's filter covers its folder (check.py discovers the members)."""
    filters = ci_filters()
    targets = discover_targets()
    assert set(filters) - {SHARED_FILTER} == {target.name for target in targets}
    members = [target for target in targets if target.name != "tooling"]
    uncovered = [
        target.name for target in members if f"{target.lint_paths[0]}/**" not in flattened(filters[target.name])
    ]
    assert not uncovered


def test_every_push_to_main_runs_on_its_own() -> None:
    """A push's run is never replaced by a later one (paths-filter compares only each push's own commits)."""
    group = load(CI)["concurrency"]["group"]
    assert "github.run_id" in group
    assert "github.event_name == 'pull_request' && github.ref" in group


def split_legs() -> dict[str, list[Split]]:
    """Return the split legs of ci.yml's test matrix: each target's shards."""
    steps = load(CI)["jobs"]["changes"]["steps"]
    script = next(step["run"] for step in steps if step.get("id") == "matrix")
    legs = {}
    for match in SPLIT_LEGS.finditer(script):
        shards = re.findall(r'"([^"]*)"', match["shards"])
        legs[match["target"]] = [Split.parse(shard) for shard in shards]
    return legs


def test_the_split_legs_cover_every_shard() -> None:
    """Each split target runs shards 1..M of the same M, and its suite's durations file maps tests to seconds."""
    legs = split_legs()
    assert legs
    tests = {target.name: target.test_path for target in discover_targets()}
    for target, shards in legs.items():
        splits = {shard.splits for shard in shards}
        assert len(splits) == 1
        assert sorted(shard.group for shard in shards) == list(range(1, splits.pop() + 1))
        durations = json.loads((REPO_ROOT / f"{tests[target]}/{DURATIONS_FILE}").read_text(encoding=ENCODING))
        assert durations
        assert all(
            isinstance(seconds, float) and test.startswith(f"{tests[target]}/") for test, seconds in durations.items()
        )


def _collect(target: Target, shard: Split) -> subprocess.Popen[str]:
    """Start collecting one shard of the target's suite, as `check.py --only test --split` runs it."""
    step = build_steps(target, fix=False, parts=frozenset((Part.TEST,)), split=shard)[0]
    return subprocess.Popen(
        [*step.argv, "--collect-only"],
        cwd=REPO_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding=ENCODING,
    )


def _collected(process: subprocess.Popen[str]) -> tuple[list[str], int]:
    """Return a shard's test ids and the size of the whole suite."""
    output, _ = process.communicate(timeout=COLLECT_TIMEOUT_S)
    assert process.returncode == 0, output
    summary = COLLECTED.search(output)
    assert summary is not None, output
    return [line for line in output.splitlines() if "::" in line], int(summary["total"])


def test_the_shards_together_are_the_whole_suite() -> None:
    """The shards of each split leg share no test and together hold every test of the suite."""
    targets = {target.name: target for target in discover_targets()}
    for name, shards in split_legs().items():
        running = [_collect(targets[name], shard) for shard in shards]
        collected = [_collected(process) for process in running]
        ids = [test for tests, _ in collected for test in tests]
        totals = {total for _, total in collected}
        assert len(totals) == 1
        assert (len(ids), len(set(ids))) == (totals.pop(), len(ids))
        assert all(tests for tests, _ in collected)


def test_a_label_starts_a_pull_request_run() -> None:
    """GitHub applies a paths filter to `labeled` events too, so the label alone could never start a run."""
    pull_request = load(RELEASE_DESKTOP)["on"]["pull_request"]
    assert "labeled" in pull_request["types"]
    assert "paths" not in pull_request


def test_every_release_job_waits_for_scope() -> None:
    """`ffmpeg` runs only when `scope` decides to build; every other job needs it, directly or not."""
    jobs = load(RELEASE_DESKTOP)["jobs"]
    assert needed(jobs["ffmpeg"]) == ["scope"]
    assert "needs.scope.outputs.build == 'true'" in jobs["ffmpeg"]["if"]
    waiting = [name for name in jobs if name != "scope" and "scope" not in ancestors(jobs, name)]
    assert not waiting


def test_publish_stays_on_main() -> None:
    """Only a push to main or a dispatch on main publishes, in the `desktop-release` environment."""
    publish = load(RELEASE_DESKTOP)["jobs"]["publish"]
    assert (publish["if"], publish["environment"]) == (MAIN_ONLY, "desktop-release")


def test_the_label_is_spelled_the_same_everywhere() -> None:
    """The concurrency group, `scope`'s condition and its FORCED check all name the same label."""
    labels = [match["label"] for match in LABEL_NAME.finditer(RELEASE_DESKTOP.read_text(encoding=ENCODING))]
    assert (labels.count(RELEASE_LABEL), len(labels)) == (LABEL_PLACES, LABEL_PLACES)
