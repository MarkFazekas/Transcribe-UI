"""Helpers of the pricing log tests (plans/secure-gpus.md part A2): the recorded facts and the logged lines."""

import shlex

import pytest
from pydantic import JsonValue

from support.launch import PODS, run_row
from support.runpod_api import FAKE_CUDA_VERSION, FAKE_DATA_CENTER, FAKE_GPU_ID, FAKE_GPU_PRICE
from support.runs import RunsWorld

# Loggers of the launch steps and of the summary.
STEP_LOGGER = "transcribe_ui.runs.pricing"
SUMMARY_LOGGER = "transcribe_ui.runs.pricing_summary"
# Prefixes of the two lines.
STEP_PREFIX = "launch step: "
SUMMARY_PREFIX = "pricing summary: "
# The machine's facts as the fake serves them: GPU type, CUDA version, data center, price.
RECORDED = (FAKE_GPU_ID, FAKE_CUDA_VERSION, FAKE_DATA_CENTER, FAKE_GPU_PRICE)
# Only the price: what the answer to a create gives without the machine's fields.
PRICE_ONLY = (None, None, None, FAKE_GPU_PRICE)
# The display name of the fake's GPU.
GPU_NAME = "RTX A4500"


def facts(world: RunsWorld, run_id: str) -> tuple[object, ...]:
    """Return the run's recorded facts: GPU type, CUDA version, data center, price."""
    payload = run_row(world, run_id)[1]
    return (payload.gpu_type_id, payload.cuda_version, payload.data_center_id, payload.pod_price_per_hour_usd)


def pod_body(world: RunsWorld, pod_id: str) -> dict[str, JsonValue]:
    """Return the fake's stored body of the pod (a test changes it as Runpod would)."""
    records = world.cloud.api.pods.records
    body: dict[str, JsonValue] = records[pod_id].body
    return body


def reads_by_id(world: RunsWorld, pod_id: str) -> int:
    """Return how many times the pod was read by id."""
    return world.cloud.api.count("GET", f"{PODS}/{pod_id}")


def logged_lines(caplog: pytest.LogCaptureFixture, logger: str, prefix: str) -> list[dict[str, str]]:
    """Return the logger's lines with the prefix, each as its `key=value` pairs (quoted values unquoted)."""
    messages = [record.getMessage() for record in caplog.records if record.name == logger]
    texts = [message.removeprefix(prefix) for message in messages if message.startswith(prefix)]
    return [dict(pair.split("=", 1) for pair in shlex.split(text)) for text in texts]
