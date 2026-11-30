"""Constants of the transcription engines (WhisperX settings, architecture §5.3), the engine process and the fake."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

# Engine process message, sent first: the GPU facts NVML gives (so a start that dies still logs the GPU).
MESSAGE_GPU: Final = "gpu"
# Engine process message: models loaded and the GPU self-test passed; payload = a `ReadyReport` as a dict
# (settings of normal and careful mode, runtime versions, self-test seconds).
MESSAGE_READY: Final = "ready"
# Engine process message: the engine could not be built or its GPU self-test failed; payload = a
# `StartFailure` as a dict (the stage, the sanitized error, the child's frames, the runtime versions).
MESSAGE_START_FAILED: Final = "start_failed"
# Engine process message: a job finished; payload = the transcript as a dict.
MESSAGE_OK: Final = "ok"
# Engine process message: a job failed; payload = error text.
MESSAGE_ERROR: Final = "error"
# Parts of a pipe message: its kind and its payload.
MESSAGE_PARTS: Final = 2
# Seconds the engine process gets to exit before it is killed.
STOP_TIMEOUT_S: Final = 30.0

# Name of the module-level function of an engine module ("module:callable") that returns its runtime
# versions; the engine process reads it before the models load, so a start failure still has them.
RUNTIME_READER: Final = "runtime_versions"
# What replaces a secret value or a key-like value in a sanitized text.
REDACTED: Final = "[redacted]"
# Secret values shorter than this are not replaced (the empty one included): replacing them would
# mangle the text without hiding anything worth hiding.
REDACT_MIN_CHARS: Final = 8
# A URL's user information (`user:password@`, up to the authority's last "@", so a password with
# a raw "@" goes whole; group 1: the scheme and "://", kept); it is replaced. Accepted gaps: a
# password with a raw "/", "?" or "#" (an RFC 3986 violation by the sender) is not matched, nor is
# a URL whose scheme is longer than 32 characters (the bound keeps the pattern linear).
URL_CREDENTIALS_PATTERN: Final = r"(\b[A-Za-z][A-Za-z0-9+.-]{0,31}://)[^\s/?#'\"]+@"
# A URL and its query string, if any (group 1: the URL without it, kept); the query is dropped. The
# query is optional, so a URL without one is matched (unchanged) and read once, not again from
# each "://" in it.
URL_QUERY_PATTERN: Final = r"(\b[A-Za-z][A-Za-z0-9+.-]{0,31}://[^\s?#'\"]*+)(?:\?[^\s#'\"]*)?"
# An Authorization header or field and its value, with or without a scheme (group 1 kept).
AUTHORIZATION_PATTERN: Final = r"(?i)(\bauthorization[\"']?\s*[:=]\s*[\"']?)(?:(?:bearer|basic)\s+)?[^\s,;'\"]+"
# A bearer token anywhere else (group 1 kept).
BEARER_PATTERN: Final = r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/=-]+"
# A key-like name (`api_key`, `access_key_id`, `secret`, `token`, `password`, an S3 query signature, ...).
# It is a run of word characters and "-" holding such a word, matched whole; the atomic group and
# the possessive rest keep it linear (no other split of the run is tried once one fails).
KEY_NAME_PATTERN: Final = r"(?>[\w-]*?(?:key|secret|token|password|passwd|signature|credential))[\w-]*+"
# Where a key-like name may start: not inside a run of word characters and "-" (one start per
# run, so a long run is read once, not once per "-" in it).
KEY_NAME_START: Final = r"(?<![\w-])"
# A key-like name assigned with "=" and its value, quoted or bare (group 1 kept).
KEY_ASSIGNMENT_PATTERN: Final = rf"(?i)({KEY_NAME_START}{KEY_NAME_PATTERN}\s*=\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;&]+)"
# A quoted key-like name with ":" (JSON, the text of a Python dictionary) and its value (group 1 kept).
KEY_FIELD_PATTERN: Final = rf"(?i)([\"']{KEY_NAME_PATTERN}[\"']\s*:\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;}}]+)"
# A header-like key name joined by "-" or "_" (`X-Api-Key:`, `aws_secret_access_key:`) and its
# value (group 1 kept); a bare `KeyError:` is no such name. The key-like word follows the run's
# first "-" or "_" (after its leading dashes and a word character), found without backtracking.
KEY_HEADER_PATTERN: Final = rf"(?i)({KEY_NAME_START}-*+\w[^\W_]*+[_-]{KEY_NAME_PATTERN}\s*:\s*)\S+"
# The text the patterns read is cut to this many times the sanitized text's limit first, so their
# cost stays bounded by the limit whatever the input (a guard: each pattern is linear on its own);
# the secret values are replaced in the whole text before the cut. Accepted gap: a URL or key
# value the cut splits is not matched, which shows only when the patterns removed more than three
# quarters of the cut text (the result keeps its first `limit` characters).
SANITIZE_SPAN_FACTOR: Final = 4
# Marks a shortened text: the end of a cut message, the start of a cut file name.
ELLIPSIS: Final = "\N{HORIZONTAL ELLIPSIS}"
# GPU probe built in the engine process ("module:callable"): NVML, read through ctypes.
GPU_PROBE_FACTORY: Final = "transcribe_worker.engine.gpu:NvmlProbe"
# Seconds between two readings of the device memory in use while a job's engine step runs.
GPU_SAMPLE_INTERVAL_S: Final = 0.5
# Seconds the engine waits for the memory sampler thread to stop after a step.
GPU_SAMPLER_STOP_TIMEOUT_S: Final = 5.0
# NVML shared library; the NVIDIA container runtime mounts it into the container.
NVML_LIBRARY: Final = "libnvidia-ml.so.1"
# NVML return code of a successful call (`NVML_SUCCESS`).
NVML_SUCCESS: Final = 0
# Index of the GPU whose figures are read (a pod of this app has one GPU).
NVML_DEVICE_INDEX: Final = 0
# Buffer size for an NVML device name (`NVML_DEVICE_NAME_V2_BUFFER_SIZE`).
NVML_NAME_BUFFER_SIZE: Final = 96
# Buffer size for the NVML driver version (`NVML_SYSTEM_DRIVER_VERSION_BUFFER_SIZE`).
NVML_DRIVER_BUFFER_SIZE: Final = 80
# NVML encodes a CUDA version as major * 1000 + minor * 10 (12080 is 12.8).
NVML_CUDA_MAJOR_FACTOR: Final = 1000
# Divisor of the minor part of an NVML CUDA version (see NVML_CUDA_MAJOR_FACTOR).
NVML_CUDA_MINOR_FACTOR: Final = 10
# Text of an unknown GPU figure in the log.
UNKNOWN: Final = "unknown"
# Bytes per MiB, the unit of the GPU memory figures in the log.
BYTES_PER_MIB: Final = 1024**2

# Fake engine: prefix of a scripted fake audio file (anything else is "speech").
FAKE_SCRIPT_PREFIX: Final = b"FAKE:"
# Fake engine: seconds it reports for loading the alignment model.
FAKE_ALIGNER_S: Final = 0.5
# Fake engine: seconds it reports for loading the audio.
FAKE_LOAD_S: Final = 1.5
# Fake engine: seconds it reports for the VAD and the transcription.
FAKE_ASR_S: Final = 2.5
# Fake engine: seconds it reports for the alignment.
FAKE_ALIGN_S: Final = 1.0
# Fake engine: seconds per word of the generated word times.
FAKE_WORD_S: Final = 0.4
# Fake engine: text of an unscripted file (real audio in the image smoke test).
FAKE_DEFAULT_TEXT: Final = "This is a fake transcript."
# Fake engine: segment repeated by the "loop" script in normal mode.
FAKE_LOOP_TEXT: Final = "Thank you for watching."
# Fake engine: how often the "loop" script repeats its segment.
FAKE_LOOP_COUNT: Final = 12
# Fake engine: exit code of the "crash" script (simulates a native crash).
FAKE_CRASH_EXIT_CODE: Final = 70
# Fake engine: environment variable naming a file whose existence makes the engine fail to start.
FAKE_BROKEN_FLAG_ENV: Final = "TRANSCRIBE_FAKE_BROKEN_FLAG"
# Fake engine: environment variable naming a file whose existence makes the GPU self-test fail
# (its decode step, or its torch step when the file holds FAKE_SELF_TEST_TORCH_MARK).
FAKE_SELF_TEST_FAIL_FLAG_ENV: Final = "TRANSCRIBE_FAKE_SELF_TEST_FAIL_FLAG"
# Fake engine: content of the self-test flag file that makes the torch step fail instead of the decode.
FAKE_SELF_TEST_TORCH_MARK: Final = "torch"
# Fake engine: seconds after its answer at which the "quit" script ends the engine process.
FAKE_QUIT_DELAY_S: Final = 0.1
# Fake engine: seconds the "hang" script sleeps.
FAKE_HANG_S: Final = 3600.0
# Fake GPU probe built in the engine process by the flow tests ("module:callable").
FAKE_GPU_PROBE_FACTORY: Final = "transcribe_worker.engine.fake_gpu:FakeGpuProbe"
# Fake GPU probe: the device name it reports.
FAKE_GPU_NAME: Final = "Fake GPU"
# Fake GPU probe: the total memory it reports, in MiB.
FAKE_GPU_MEMORY_TOTAL_MIB: Final = 24564.0
# Fake GPU probe: the memory in use it reports at every reading, in MiB.
FAKE_GPU_MEMORY_USED_MIB: Final = 4321.0

# Engine name recorded in EngineInfo; also the distribution whose installed version is recorded.
ENGINE_NAME: Final = "whisperx"
# Whisper model (the `ctranslate2` conversion, resolved through the HF cache under HF_HOME).
MODEL: Final = "large-v3"
# Device of the Whisper and the alignment models.
DEVICE: Final = "cuda"
# Compute type of the Whisper model in `ctranslate2`.
COMPUTE_TYPE: Final = "float16"
# Segments decoded together by the batched (normal mode) pipeline.
BATCH_SIZE: Final = 16

# Careful mode decodes one window at a time (faster-whisper's sequential transcribe).
CAREFUL_BATCH_SIZE: Final = 1
# Beam width of careful mode.
CAREFUL_BEAM_SIZE: Final = 5
# Temperatures tried in order when a careful decode fails the thresholds below.
CAREFUL_TEMPERATURES: Final = (0, 0.2, 0.4, 0.6, 0.8, 1.0)
# A decode whose text compresses better than this (gzip ratio) is treated as a repetition loop.
CAREFUL_COMPRESSION_RATIO_THRESHOLD: Final = 2.4
# A decode whose average token log probability is below this is retried at a higher temperature.
CAREFUL_LOG_PROB_THRESHOLD: Final = -1.0
# A window with a higher no-speech probability (and a failed log probability check) is silence.
CAREFUL_NO_SPEECH_THRESHOLD: Final = 0.6
# Careful mode does not feed the previous window's text as a prompt (stops hallucination chains).
CAREFUL_CONDITION_ON_PREVIOUS_TEXT: Final = False
# Careful mode filters non-speech with faster-whisper's bundled Silero VAD.
CAREFUL_VAD_FILTER: Final = True
# Careful-mode VAD: split at pauses of 500 ms (default 2 s) so music between lines is cut out
# (research/whisper.md §4); 400 ms padding keeps word edges.
CAREFUL_VAD_MIN_SILENCE_MS: Final = 500
# Padding around each detected speech region in careful mode.
CAREFUL_VAD_SPEECH_PAD_MS: Final = 400

# Logger of WhisperX's `asr` module, which notes a model loaded without a language (WhisperX 3.8 `load_model`).
WHISPERX_ASR_LOGGER: Final = "whisperx.asr"
# Start of that notice; dropped, since every job forces its language (no detection runs).
NO_LANGUAGE_NOTICE: Final = "No language specified"

# Start of the ValueError message WhisperX raises when a language has no default alignment model.
NO_ALIGN_MODEL_MESSAGE: Final = "No default align-model for language"

# Torch hub repository WhisperX asks for its Silero VAD (redirected to the baked local copy).
SILERO_HUB_REPO: Final = "snakers4/silero-vad"
# Torch hub entry point of the Silero VAD.
SILERO_HUB_MODEL: Final = "silero_vad"
# Silero VAD release baked into the image, and its commit (the archive is fetched by commit).
SILERO_RELEASE_TAG: Final = "v6.3"
# Commit of SILERO_RELEASE_TAG in snakers4/silero-vad.
SILERO_COMMIT: Final = "63d4a2a7bfce8cd9bb39ed8fa0afcb5236d73e01"
# Source archive of SILERO_COMMIT (codeload, not the rate-limited GitHub API).
SILERO_ARCHIVE_URL: Final = f"https://codeload.github.com/snakers4/silero-vad/tar.gz/{SILERO_COMMIT}"
# SHA-256 of that archive, checked before it is unpacked.
SILERO_ARCHIVE_SHA256: Final = "f39a3de8508467b2bbd25bd72bee17d0d5fdfd3d16800c671b441ccf3a77cf61"
# Folder under the torch hub dir ($TORCH_HOME/hub) holding the unpacked Silero repository.
SILERO_HUB_DIR_NAME: Final = "snakers4_silero-vad_master"
# WhisperX 3.8.6 default VAD options (`asr.load_model`), passed explicitly with our own Silero.
WHISPERX_VAD_OPTIONS: Final[Mapping[str, float]] = MappingProxyType(
    {"chunk_size": 30, "vad_onset": 0.5, "vad_offset": 0.363},
)
# Seconds allowed for a model download at image build time.
DOWNLOAD_TIMEOUT_S: Final = 300
# Sample rate of the audio the engine receives (16 kHz mono, as Whisper needs).
SAMPLE_RATE_HZ: Final = 16000
# Seconds of silence the GPU self-test at the engine's start decodes (a few seconds in all).
SELF_TEST_SECONDS: Final = 1
# Language the GPU self-test decodes in (forced, so no detection runs).
SELF_TEST_LANGUAGE: Final = "en"
# Samples of the convolution the GPU self-test runs through torch (cuDNN, as the aligners use it).
SELF_TEST_KERNEL_SIZE: Final = 10
# Seconds of silence the VAD self-check of the image smoke test runs on.
VAD_CHECK_SECONDS: Final = 2
# Attempts to download a pinned archive at image build (rate limits, server and connection errors retried).
DOWNLOAD_ATTEMPTS: Final = 4
# Seconds before the first retry; multiplied by the attempt number.
DOWNLOAD_RETRY_DELAY_S: Final = 5.0
