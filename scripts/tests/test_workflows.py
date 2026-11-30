"""The structure of the GitHub workflows: what a later edit must not break silently.

Every workflow: each job has a timeout, each action is pinned by its commit SHA with the version
as a comment (the form Dependabot updates), every uv is the same pinned version, and only the
tooling lint installs the workflow linters (`lint-ci`). `ci.yml`: one paths filter per check
target, each covering its member's folder; every push to `main` runs on its own; `ci-ok` always
runs and needs every other job; the split legs name every shard of one suite, whose durations
file parses, and the shards together collect exactly the suite's selected tests (pytest-split
guarantees it by construction; this guards an upgrade or a changed option: each shard and the
whole suite are collected, not run, with the commands `scripts/check.py` builds).
`release-desktop.yml`: a pull request starts on a label without a paths filter, every job waits
for `scope`, `publish` stays on `main` and needs `release-check` to pass, a failed leg does not
stop the next job (the file check decides, so the uploads end every build leg), and the label is
spelled the same everywhere.
"""

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from check import DURATIONS_FILE, Part, Split, Target, build_steps, discover_targets
from check_xdist import xdist_args

REPO_ROOT = Path(__file__).resolve().parents[2]
# The workflows.
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
# The ci workflow, with the paths filters and the test matrix.
CI = WORKFLOWS / "ci.yml"
# The desktop release workflow.
RELEASE_DESKTOP = WORKFLOWS / "release-desktop.yml"
# The worker image workflow.
RELEASE_WORKER = WORKFLOWS / "release-worker.yml"
# Encoding of the workflow files.
ENCODING = "utf-8"
# The prefix that turns a paths pattern into an exclusion.
NEGATION = "!"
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

# Seconds one collection may take (a few seconds warm, about 20 cold).
COLLECT_TIMEOUT_S = 300
# The aggregate job of the ci workflow, the only required check.
AGGREGATE_JOB = "ci-ok"
# The setup-uv action, whose `version` input pins uv.
SETUP_UV = "astral-sh/setup-uv@"
# A `version` input naming the workflow's `UV_VERSION`.
UV_VERSION_INPUT = "${{ env.UV_VERSION }}"
# What leaves the `lint-ci` group (the workflow linters) out of a `uv sync`: the option itself, or
# the tooling lint's array that holds it for every other target.
LINT_GROUP_EXCLUDED = ("--no-group lint-ci", '"${no_lint_ci[@]}"')
# `uv sync` options that leave the root's default groups (and so `lint-ci`) out anyway: a
# member's sync, no default groups, or only the named groups. Not a bare `--no-dev`, which drops
# only `dev`.
WITHOUT_DEFAULT_GROUPS = ("--package", "--no-default-groups", "--only-")
# The lint job's install step, which installs `lint-ci` for the tooling target only.
LINT_INSTALL_STEP = "Install (the workflow linters only for the tooling target)"
# Seconds the lint job's install script may take with a stand-in `uv`.
INSTALL_SCRIPT_TIMEOUT_S = 30
# File mode of the stand-in `uv`: executable.
EXECUTABLE_MODE = 0o755
# `uv run` options that never sync the environment.
NO_SYNC = ("--no-sync", "--no-project")
# The key of a job's steps.
STEPS = "steps"

type Mapping = dict[str, Any]
# The test ids a collection selected.
type Collection = list[str]


def load(path: Path) -> Mapping:
    """Return a parsed workflow, with its `on` triggers under `"on"` (YAML 1.1 reads the key as True)."""
    raw: dict[str | bool, Any] = yaml.safe_load(path.read_text(encoding=ENCODING))
    return {"on" if key is True else str(key): setting for key, setting in raw.items()}


def jobs_of(path: Path) -> Mapping:
    """Return a workflow's jobs by name."""
    jobs: Mapping = load(path)["jobs"]
    return jobs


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
    steps = jobs_of(CI)["changes"][STEPS]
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
    jobs = jobs_of(path)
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
    steps = jobs_of(CI)["changes"][STEPS]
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


def _collect(target: Target, shard: Split | None) -> subprocess.Popen[str]:
    """Start collecting the target's suite or one shard of it, as `check.py --only test [--split]` runs it."""
    # The xdist workers of a CI leg, which checks this one target.
    xdist = xdist_args([target.name], serial=False)
    step = build_steps(target, fix=False, parts=frozenset((Part.TEST,)), split=shard, xdist=xdist)[0]
    # Without the warnings summary, whose lines name tests too (each would count again).
    return subprocess.Popen(
        [*step.argv, "--collect-only", "-p", "no:warnings"],
        cwd=REPO_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding=ENCODING,
    )


def _collected(target: Target, process: subprocess.Popen[str]) -> Collection:
    """Return the test ids a collection selected (after `-m "not integration"` and the shard)."""
    output, _ = process.communicate(timeout=COLLECT_TIMEOUT_S)
    assert process.returncode == 0, output
    # A test id starts with the suite's folder; any other line (a summary) is no test.
    return [line for line in output.splitlines() if line.startswith(f"{target.test_path}/") and "::" in line]


def _stop(process: subprocess.Popen[str]) -> None:
    """Kill a collection that is still running (another one failed or timed out)."""
    if process.poll() is None:
        process.kill()
        process.communicate()


def collect_all(target: Target, shards: list[Split]) -> tuple[Collection, list[Collection]]:
    """Return the selected tests of the whole suite and of each shard, all collected at once."""
    with contextlib.ExitStack() as running:
        processes = []
        # Each kill is registered as soon as its collection starts, so a failing start cannot
        # leave an earlier collection running.
        for shard in (None, *shards):
            started = _collect(target, shard)
            running.callback(_stop, started)
            processes.append(started)
        whole, *parts = [_collected(target, process) for process in processes]
    return whole, parts


def test_the_shards_together_are_the_whole_suite() -> None:
    """The shards of each split leg share no test and together select exactly the suite's tests."""
    legs = split_legs()
    assert legs
    targets = {target.name: target for target in discover_targets()}
    for name, shards in legs.items():
        whole, parts = collect_all(targets[name], shards)
        ids = [test for part in parts for test in part]
        assert all(parts)
        assert len(ids) == len(set(ids)), "a test is in two shards"
        assert set(ids) == set(whole), "the shards miss or add tests against the unsplit collection"


def test_ci_ok_needs_every_job() -> None:
    """The required check always runs and waits for every other job, so no failure escapes it."""
    jobs = jobs_of(CI)
    aggregate = jobs[AGGREGATE_JOB]
    assert aggregate["if"] == "always()"
    assert set(needed(aggregate)) == set(jobs) - {AGGREGATE_JOB}
    steps = yaml.safe_dump(aggregate[STEPS])
    unread = [job for job in needed(aggregate) if f"needs.{job}.result" not in steps]
    assert not unread


def _uv_version(step: Mapping, workflow: Mapping) -> str:
    """Return the uv version a setup-uv step pins (empty when none), resolving the workflow's `UV_VERSION`."""
    version = str(step.get("with", {}).get("version", ""))
    return str(workflow["env"]["UV_VERSION"]) if version == UV_VERSION_INPUT else version


def uv_versions() -> dict[str, str]:
    """Return each setup-uv step's pinned uv version, by workflow, job and step position."""
    versions = {}
    for path in workflow_paths():
        workflow = load(path)
        steps = [
            (f"{path.name}:{name}:{position}", step)
            for name, job in workflow["jobs"].items()
            for position, step in enumerate(job.get(STEPS, []))
        ]
        for place, step in steps:
            if str(step.get("uses", "")).startswith(SETUP_UV):
                versions[place] = _uv_version(step, workflow)
    return versions


def test_every_workflow_pins_the_same_uv() -> None:
    """Every setup-uv step installs one known uv, the same everywhere (Dependabot does not bump it)."""
    versions = uv_versions()
    assert versions
    assert len(set(versions.values())) == 1, versions
    assert re.fullmatch(r"\d+\.\d+\.\d+", next(iter(versions.values())))


def _commands(path: Path) -> list[str]:
    """Return a workflow's lines that are not comments."""
    lines = (line.strip() for line in path.read_text(encoding=ENCODING).splitlines())
    return [line for line in lines if not line.startswith("#")]


@pytest.mark.parametrize("path", workflow_paths(), ids=lambda path: path.name)
def test_lint_ci_only_in_the_tooling_lint(path: Path) -> None:
    """Every `uv sync` that takes the default groups leaves `lint-ci` out; `uv run` never syncs."""
    lines = _commands(path)
    syncs = [
        line for line in lines if "uv sync" in line and not any(option in line for option in WITHOUT_DEFAULT_GROUPS)
    ]
    runs = [line for line in lines if re.search(r"\buv run\b", line)]
    with_linters = [line for line in syncs if not any(option in line for option in LINT_GROUP_EXCLUDED)]
    syncing_runs = [line for line in runs if not any(option in line for option in NO_SYNC)]
    assert (with_linters, syncing_runs) == ([], [])


def _installed_groups(script: str, target: str, tmp_path: Path) -> str:
    """Run the lint job's install script for a target with a stand-in `uv` that prints its arguments."""
    stand_in = tmp_path / "uv"
    stand_in.write_text('#!/bin/sh\necho "$@"\n', encoding=ENCODING)
    stand_in.chmod(EXECUTABLE_MODE)
    bash = shutil.which("bash")
    assert bash is not None
    completed = subprocess.run(
        [bash, "-e", "-c", script],
        env={**os.environ, "TARGET": target, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        encoding=ENCODING,
        timeout=INSTALL_SCRIPT_TIMEOUT_S,
        check=True,
    )
    return completed.stdout.strip()


@pytest.mark.skipif(sys.platform == "win32", reason="runs the install script with bash and a `#!/bin/sh` stand-in")
def test_only_the_tooling_lint_installs_lint_ci(tmp_path: Path) -> None:
    """The lint job's install takes `lint-ci` for the tooling target and leaves it out for the others."""
    steps = jobs_of(CI)["lint"][STEPS]
    script = next(step["run"] for step in steps if step.get("name") == LINT_INSTALL_STEP)
    tooling = _installed_groups(script, "tooling", tmp_path)
    desktop = _installed_groups(script, "desktop", tmp_path)
    assert (tooling, desktop) == (
        "sync --locked --all-packages",
        "sync --locked --all-packages --no-group lint-ci",
    )


def test_a_label_starts_a_pull_request_run() -> None:
    """GitHub applies a paths filter to `labeled` events too, so the label alone could never start a run."""
    pull_request = load(RELEASE_DESKTOP)["on"]["pull_request"]
    assert "labeled" in pull_request["types"]
    assert "paths" not in pull_request


def test_release_worker_ignores_test_only_changes() -> None:
    """Pull requests and pushes skip the image build for tests, which `.dockerignore` keeps out of the image."""
    triggers = load(RELEASE_WORKER)["on"]
    patterns = triggers["pull_request"]["paths"]
    assert triggers["push"]["paths"] == patterns
    ignored = (REPO_ROOT / ".dockerignore").read_text(encoding=ENCODING).splitlines()
    rows = [
        ("apps/worker/**", "!apps/worker/tests/**", "apps/*/tests"),
        ("packages/contracts/**", "!packages/contracts/tests/**", "packages/*/tests"),
    ]
    assert [negation for _, negation, _ in rows] == [pattern for pattern in patterns if pattern.startswith(NEGATION)]
    for positive, negation, ignore_line in rows:
        assert {positive, negation} <= set(patterns)
        assert patterns.index(positive) < patterns.index(negation), "a negation only narrows the patterns before it"
        assert ignore_line in ignored


def test_ci_filters_have_no_negations() -> None:
    """The tests of the worker and contracts run in `ci.yml` on their own changes, so its filters negate nothing."""
    patterns = [pattern for filtered in ci_filters().values() for pattern in flattened(filtered)]
    negated = [pattern for pattern in patterns if pattern.startswith(NEGATION)]
    assert patterns
    assert not negated


def test_every_release_job_waits_for_scope() -> None:
    """`ffmpeg` runs only when `scope` decides to build; every other job needs it, directly or not."""
    jobs = jobs_of(RELEASE_DESKTOP)
    assert needed(jobs["ffmpeg"]) == ["scope"]
    assert "needs.scope.outputs.build == 'true'" in jobs["ffmpeg"]["if"]
    waiting = [name for name in jobs if name != "scope" and "scope" not in ancestors(jobs, name)]
    assert not waiting


def test_publish_stays_on_main() -> None:
    """Only a push to main or a dispatch on main publishes, in the `desktop-release` environment, after `release-check` passed."""
    publish = jobs_of(RELEASE_DESKTOP)["publish"]
    condition = f"${{{{ !cancelled() && needs.release-check.result == 'success' && {MAIN_ONLY} }}}}"
    assert (publish["if"], publish["environment"]) == (condition, "desktop-release")


@pytest.mark.parametrize(("job", "after"), [("build", "ffmpeg"), ("release-check", "build")])
def test_a_failed_leg_does_not_stop_the_next_job(job: str, after: str) -> None:
    """A macOS leg that fails or gets no runner leaves only its platform out; a cancelled or unbuilt run runs nothing."""
    jobs = jobs_of(RELEASE_DESKTOP)
    assert needed(jobs[job]) == [after]
    assert jobs[job]["if"] == f"${{{{ !cancelled() && needs.{after}.result != 'skipped' }}}}"


def test_the_uploads_end_every_build_leg() -> None:
    """A build leg's files exist only when all its checks passed: its two uploads are its last steps, unconditional."""
    steps = jobs_of(RELEASE_DESKTOP)["build"][STEPS]
    uploads = [position for position, step in enumerate(steps) if "upload-artifact@" in str(step.get("uses", ""))]
    assert uploads == [len(steps) - 2, len(steps) - 1]
    assert all("if" not in step for step in steps[-2:])


def test_the_label_is_spelled_the_same_everywhere() -> None:
    """The concurrency group, `scope`'s condition and its FORCED check all name the same label."""
    labels = [match["label"] for match in LABEL_NAME.finditer(RELEASE_DESKTOP.read_text(encoding=ENCODING))]
    assert (labels.count(RELEASE_LABEL), len(labels)) == (LABEL_PLACES, LABEL_PLACES)
