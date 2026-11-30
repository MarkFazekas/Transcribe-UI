"""Smoke test of the built worker image (CI, no GPU): one real run with the fake engine.

Usage: `uv run scripts/smoke_worker_image.py <image>`

Starts an S3 server (moto, in Docker) and a fake Runpod API on localhost, uploads one batch
with a short tone and the run's lease listing it, and runs the image as a pod would
(entry → worker → self-termination) with `TRANSCRIBE_ENGINE=fake`.

Checks: the container exited 0 and the pod was deleted through the API; the run's claim names
the pod, the job result and `_done.json` exist and the run status is "finished". Then, inside the image: the CUDA libraries
of the torch wheels load (no GPU needed), and without any network (and in Hugging Face's offline
mode) the GPU stack imports, the Whisper model resolves the way the engine loads it
(`local_files_only`), the baked aligners of the default languages load, WhisperX's Silero VAD is
built and run on silence exactly as the engine does, the Whisper model's and the Hugging Face
aligners' repositories are in the cache, and none of them holds its weights twice
(`pytorch_model.bin` and a converted `model.safetensors`). Last, on the CPU: the engine's GPU
self-test and runtime versions fit the installed libraries (its `WhisperModel.transcribe`
options bind to the real signature, its convolution runs, every runtime version but the device
name reads), so an API change fails here instead of at every pod's engine start.
"""

import argparse
import shutil
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from typing import TYPE_CHECKING
from urllib.request import urlopen

import boto3
from smoke_fixtures import API_KEY, BATCH_ID, BUCKET, ITEM_ID, LANGUAGE, POD_ID, FakeRunpod, upload_batch

from transcribe_contracts import claim_layout, layout
from transcribe_contracts.reading import read_batch_summary, read_job_result, read_run_claim, read_run_status

if TYPE_CHECKING:
    from types_boto3_s3.client import S3Client

MOTO_IMAGE = "motoserver/moto:5.2.6@sha256:344e076f31ad1f5ff1ec4492f741e7d42911d1c7a1ef9b1590f56c340b968513"
MOTO_CONTAINER = "transcribe-smoke-moto"
WORKER_CONTAINER = "transcribe-smoke-worker"
S3_PORT = 5000
S3_URL = f"http://127.0.0.1:{S3_PORT}"
RUN_ID = "01JDA4B7C8D9E0F1G2H3J4K5M6"
RUN_TIMEOUT_S = 900
STARTUP_TIMEOUT_S = 60
POLL_S = 0.5
THROWAWAY_CREDENTIAL = "smoke"
# Python run in the image: the CUDA libraries of the torch wheels load (no GPU needed), so a
# wrong library path fails here.
CUDA_LIBRARY_CHECK = "import ctypes; ctypes.CDLL('libcublas.so.12'); ctypes.CDLL('libcudnn.so.9')"
# Python run in the image without network, through the same calls as the engine and the bake:
# the Whisper model with local_files_only, the aligners of the default languages, and the VAD
# built and run on silence. Then the Whisper and Hugging Face aligner repositories must be in the
# cache (so the next check cannot pass on an empty one) and no baked model may hold its weights
# twice (transformers' safetensors conversion). That check relies on the bake caching models
# through `from_pretrained`, which fetches one weight format; a bake that snapshot-downloaded
# whole repositories would need allow-patterns to pass.
OFFLINE_MODEL_CHECK = """
import os
import pathlib
import whisperx
from faster_whisper.utils import download_model
from whisperx.alignment import DEFAULT_ALIGN_MODELS_HF, DEFAULT_ALIGN_MODELS_TORCH
from transcribe_contracts.constants import DEFAULT_LANGUAGES
from transcribe_worker.engine import constants
from transcribe_worker.engine.silero import check_vad
import transcribe_worker.engine.whisperx_engine
whisper = pathlib.Path(download_model(constants.MODEL, local_files_only=True)).parents[1].name
for language in DEFAULT_LANGUAGES:
    whisperx.load_align_model(language_code=language, device="cpu")
check_vad()
expected = {whisper} | {
    "models--" + DEFAULT_ALIGN_MODELS_HF[language].replace("/", "--")
    for language in DEFAULT_LANGUAGES
    if language not in DEFAULT_ALIGN_MODELS_TORCH
}
repos = list(pathlib.Path(os.environ["HF_HOME"], "hub").glob("models--*"))
missing = expected - {repo.name for repo in repos}
assert not missing, f"not in the cache: {sorted(missing)}"
for repo in repos:
    names = {path.name for path in repo.glob("snapshots/*/*")}
    torch_weights = names & {"pytorch_model.bin", "pytorch_model.bin.index.json"}
    safetensors = names & {"model.safetensors", "model.safetensors.index.json"}
    assert not (torch_weights and safetensors), f"{repo.name}: weights twice"
"""

# Python run in the image without network or GPU: the GPU self-test's decode options bind to the
# installed faster-whisper `WhisperModel.transcribe` (the model class the engine loads), its
# convolution runs on the CPU, and the runtime versions read (only the device name needs a GPU).
SELF_TEST_API_CHECK = """
import inspect
from whisperx.asr import WhisperModel
from transcribe_worker.engine.whisperx_engine import runtime_versions, self_test_convolution, self_test_options
inspect.signature(WhisperModel.transcribe).bind(None, None, **self_test_options())
assert self_test_convolution("cpu") == 0
versions = runtime_versions()
failed = {name: version for name, version in versions.items() if version.startswith("error") and name != "torch_device"}
assert not failed, failed
"""


class SmokeError(AssertionError):
    """A smoke check failed."""


def docker(*args: str, timeout_s: float | None = None, quiet: bool = False) -> int:
    """Run a docker command and return its exit code (`quiet` hides its error output)."""
    executable = shutil.which("docker")
    if executable is None:
        msg = "docker is not installed"
        raise SmokeError(msg)
    stderr = subprocess.DEVNULL if quiet else None
    argv = [executable, *args]
    completed = subprocess.run(argv, timeout=timeout_s, stderr=stderr, check=False)
    return completed.returncode


def s3_client() -> "S3Client":
    """Return a boto3 S3 client for the local moto server."""
    return boto3.client(
        "s3",
        endpoint_url=S3_URL,
        region_name="us-east-1",
        aws_access_key_id=THROWAWAY_CREDENTIAL,
        aws_secret_access_key=THROWAWAY_CREDENTIAL,
    )


def run_worker(image: str, api: FakeRunpod) -> int:
    """Run the image as a pod would and return the container's exit code."""
    env = {
        "RUNPOD_POD_ID": POD_ID,
        "RUNPOD_API_KEY": API_KEY,
        "RUNPOD_API_BASE_URL": api.base_url,
        "MAX_RUNTIME_S": str(RUN_TIMEOUT_S),
        "TRANSCRIBE_RUN_ID": RUN_ID,
        "TRANSCRIBE_ENGINE": "fake",
        "TRANSCRIBE_BACKUP_DIR": "/tmp/backups",  # noqa: S108 - inside the throwaway container
        "R2_ENDPOINT_URL": S3_URL,
        "R2_BUCKET": BUCKET,
        "R2_ACCESS_KEY_ID": THROWAWAY_CREDENTIAL,
        "R2_SECRET_ACCESS_KEY": THROWAWAY_CREDENTIAL,
    }
    env_args: list[str] = []
    for name, setting in env.items():
        env_args.extend(("--env", f"{name}={setting}"))
    run_args = ("run", "--rm", "--name", WORKER_CONTAINER, "--network", "host", *env_args, image)
    return docker(*run_args, timeout_s=RUN_TIMEOUT_S)


def read_object(client: "S3Client", key: str) -> bytes:
    """Return an object's body."""
    body: bytes = client.get_object(Bucket=BUCKET, Key=key)["Body"].read()
    return body


def check_outputs(client: "S3Client", api: FakeRunpod, exit_code: int) -> None:
    """Check what the run left behind.

    Raises:
        SmokeError: A check failed.
    """
    run_outcome = (exit_code, api.deleted.is_set())
    if run_outcome != (0, True):
        msg = f"(container exit code, pod deleted) = {run_outcome}, expected (0, True)"
        raise SmokeError(msg)
    result_key = layout.result_json_key(BATCH_ID, ITEM_ID, LANGUAGE)
    done_key = layout.done_key(BATCH_ID)
    status_key = layout.run_status_key(RUN_ID)
    job = read_job_result(result_key, read_object(client, result_key))
    done = read_batch_summary(done_key, read_object(client, done_key))
    status = read_run_status(status_key, read_object(client, status_key))
    found = (claimant(client), job.status, done.counts.ok, status.state)
    expected = (POD_ID, "ok", 1, "finished")
    if found != expected:
        msg = f"(claim pod id, job status, ok count, run state) = {found}, expected {expected}"
        raise SmokeError(msg)


def claimant(client: "S3Client") -> str:
    """Return the pod id the run's claim names."""
    claim_key = claim_layout.run_claim_key(RUN_ID)
    return read_run_claim(claim_key, read_object(client, claim_key)).pod_id


def check_image_contents(image: str) -> None:
    """Check that the CUDA libraries load, the baked models load offline as the engine does, and the self-test fits.

    The model check runs without network and with `HF_HUB_OFFLINE=1`, so it proves the baked
    cache is complete; that is stricter than a pod, which is online.

    Raises:
        SmokeError: A check failed.
    """
    python = ("run", "--rm", "--entrypoint", "python")
    cuda = docker(*python, image, "-c", CUDA_LIBRARY_CHECK)
    offline = docker(*python, "--network", "none", "--env", "HF_HUB_OFFLINE=1", image, "-c", OFFLINE_MODEL_CHECK)
    self_test = docker(*python, "--network", "none", image, "-c", SELF_TEST_API_CHECK)
    if cuda or offline or self_test:
        msg = (
            f"image contents: CUDA libraries exit {cuda}, offline models exit {offline}, self-test API exit {self_test}"
        )
        raise SmokeError(msg)


def wait_for_s3() -> None:
    """Wait until the moto server answers.

    Raises:
        SmokeError: It did not start in time.
    """
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while time.monotonic() < deadline:
        if _answers(S3_URL):
            return
        time.sleep(POLL_S)
    msg = "the moto server did not start"
    raise SmokeError(msg)


def _answers(url: str) -> bool:
    try:
        urlopen(url, timeout=POLL_S).close()  # noqa: S310 - fixed local URL
    except OSError:
        return False
    return True


def smoke(image: str) -> None:
    """Run every smoke check against the image."""
    with ExitStack() as cleanup:
        if docker("run", "-d", "--rm", "--name", MOTO_CONTAINER, "-p", f"127.0.0.1:{S3_PORT}:5000", MOTO_IMAGE):
            msg = "could not start the moto server"
            raise SmokeError(msg)
        cleanup.callback(docker, "stop", MOTO_CONTAINER)
        api = FakeRunpod()
        threading.Thread(target=api.serve_forever, daemon=True).start()
        cleanup.callback(api.shutdown)
        # Normally already removed by --rm; this catches a container left by a timeout.
        cleanup.callback(docker, "rm", "-f", WORKER_CONTAINER, quiet=True)
        wait_for_s3()
        client = s3_client()
        upload_batch(client, RUN_ID)
        check_outputs(client, api, run_worker(image, api))
    check_image_contents(image)


def main() -> int:
    """Parse the arguments and run the smoke test."""
    parser = argparse.ArgumentParser(description="Smoke test of the built worker image.")
    parser.add_argument("image", help="image to test, e.g. transcribe-ui-worker:smoke")
    smoke(parser.parse_args().image)
    sys.stdout.write("worker image smoke test passed\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
