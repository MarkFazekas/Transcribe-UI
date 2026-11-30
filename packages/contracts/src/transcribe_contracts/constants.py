"""Constants of the R2 data contract."""

from collections.abc import Mapping
from datetime import timedelta
from types import MappingProxyType
from typing import Final

# Version of the data contract written into every JSON object; readers refuse another major.
SCHEMA_VERSION: Final = "1.3"
# Major part of SCHEMA_VERSION; a new major means an incompatible change.
SCHEMA_MAJOR: Final = 1
# Shape of a schema version string ("<major>.<minor>").
SCHEMA_VERSION_PATTERN: Final = r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"

# Key prefix of the manifests; a manifest there means "batch ready for the worker".
BATCH_METADATA_PREFIX: Final = "batch_metadata/"
# Suffix of manifest and result objects.
JSON_SUFFIX: Final = ".json"
# Suffix of subtitle objects.
SRT_SUFFIX: Final = ".srt"
# Sub-folder of a batch holding the uploaded audio.
AUDIO_FOLDER: Final = "audio"
# Sub-folder of a batch holding the subtitles and job results.
RESULTS_FOLDER: Final = "results"
# Object name of the batch summary written by the worker after the last job.
DONE_OBJECT_NAME: Final = "_done.json"
# Object name of the marker a desktop writes in a batch's prefix before it deletes a batch it does
# not know, and deletes last: a cleanup interrupted after the manifest delete is resumed by it.
DELETING_OBJECT_NAME: Final = "_deleting.json"
# Key prefix of per-run objects written by the worker.
RUNS_PREFIX: Final = "runs/"
# Object name of a run's heartbeat and progress.
RUN_STATUS_OBJECT_NAME: Final = "status.json"
# Object name of a run's log.
RUN_LOG_OBJECT_NAME: Final = "worker.log"
# Object name of a run's lease: the batches the run may process, written by the launching desktop.
RUN_LEASE_OBJECT_NAME: Final = "launch.json"
# Object name of a run's claim (1.3): the pod that owns the run, created once with `If-None-Match: *`.
RUN_CLAIM_OBJECT_NAME: Final = "claim.json"
# Start of the object names of a run's releases (1.3): `released-<pod_id>.json` (report) and `.log`.
RELEASED_OBJECT_PREFIX: Final = "released-"
# Suffix of a released pod's log.
LOG_SUFFIX: Final = ".log"
# Path parts that name the folder itself or its parent; a stored path never contains them.
DOT_PARTS: Final = frozenset((".", ".."))
# Separators of a stored path's parts, by path flavour (Windows also accepts "/").
PATH_SEPARATORS: Final = MappingProxyType({"windows": r"[\\/]", "posix": "/"})
# Characters that would split a key segment into folders (S3 uses "/"; "\\" is refused too).
KEY_SEPARATORS: Final = frozenset("/\\")
# Prefix of the audio track marker in an audio object name ("<ulid>.a<track>.<ext>").
TRACK_MARKER: Final = "a"

# Batch id: "batch_YYYYMMDD_HHmmss", with "_<n>" appended on a same-second collision.
BATCH_ID_PATTERN: Final = r"^batch_[0-9]{8}_[0-9]{6}(?:_[2-9]|_[1-9][0-9]+)?$"
# ULID in canonical Crockford base32 upper case (item ids and run ids).
ULID_PATTERN: Final = r"^[0-9A-HJKMNP-TV-Z]{26}$"
# Crockford base32 digits of a ULID.
ULID_ALPHABET: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
# Characters of a ULID.
ULID_LENGTH: Final = 26
# Bits of a ULID holding the millisecond timestamp.
ULID_TIME_BITS: Final = 48
# Bits of a ULID holding randomness.
ULID_RANDOM_BITS: Final = 80
# Audio file extension without the dot; lower case so keys are canonical.
AUDIO_EXTENSION_PATTERN: Final = r"^[a-z0-9]{1,10}$"

# Prefix of every pod and queued pod the app creates; the reaper and the single-worker check match it.
POD_NAME_PREFIX: Final = "transcribe-ui-"
# Separator between the run id and the deadline in a pod name.
POD_NAME_DEADLINE_SEPARATOR: Final = "-until-"
# strftime/strptime format of the deadline in a pod name (UTC, whole minutes).
POD_DEADLINE_FORMAT: Final = "%Y%m%dT%H%MZ"
# Full pod name "transcribe-ui-<run ULID>-until-<YYYYMMDDTHHMMZ>"; groups `run_id` and `deadline`.
POD_NAME_PATTERN: Final = r"^transcribe-ui-(?P<run_id>[0-9A-HJKMNP-TV-Z]{26})-until-(?P<deadline>[0-9]{8}T[0-9]{4}Z)$"
# Resolution of the deadline in a pod name; deadlines are rounded up to it.
POD_DEADLINE_RESOLUTION: Final = timedelta(minutes=1)
# Longest pod name we build: the v2 spec sets no maximum, so we keep to a DNS label (63).
POD_NAME_MAX_LENGTH: Final = 63
# A Runpod pod id as a claim and a release key carry it (1.3): letters and digits only, so it is
# always one safe key segment and file name part.
POD_ID_PATTERN: Final = r"^[A-Za-z0-9]{1,64}$"

# GPU name of a claim whose worker could not read NVML; readers treat it as a missing name.
UNKNOWN_GPU_NAME: Final = "unknown"
# Shape of a release reason and a diagnostic stage (1.3): open sets, so a later worker may add
# values that older readers show generically.
OPEN_NAME_PATTERN: Final = r"^[a-z][a-z_]{0,31}$"
# Release reasons the 1.3 worker and desktop write: the GPU self-test failed, the engine could not
# start (a model load included), or the claimant stopped before it was ready (the desktop's).
RELEASE_REASON_SELF_TEST: Final = "self_test"
RELEASE_REASON_ENGINE_START: Final = "engine_start"
RELEASE_REASON_DIED: Final = "died"
# Diagnostic stages the 1.3 worker writes: the model load, the self-test's decode and torch steps,
# and a start that timed out or died without saying where.
STAGE_MODEL_LOAD: Final = "model_load"
STAGE_SELF_TEST_DECODE: Final = "self_test_decode"
STAGE_SELF_TEST_TORCH: Final = "self_test_torch"
STAGE_UNKNOWN: Final = "unknown"
# Longest error text of a diagnostic (and of the error the worker writes on that path).
DIAGNOSTIC_TEXT_MAX: Final = 2000
# Longest short text of a diagnostic or a claim (a GPU name, a version, a frame's function).
DIAGNOSTIC_NAME_MAX: Final = 200
# Longest file name of a diagnostic frame.
DIAGNOSTIC_FILE_MAX: Final = 300
# Most frames of the traceback summary in a diagnostic (the last ones).
DIAGNOSTIC_FRAMES_MAX: Final = 10
# Most exception types of a diagnostic (the error and its causes).
DIAGNOSTIC_EXCEPTIONS_MAX: Final = 5
# Most entries of the runtime versions in a diagnostic.
DIAGNOSTIC_RUNTIME_MAX: Final = 16

# Shape of a repeat kind in a job result's checks: an open set (`words`, `segments` today), so a later
# worker may add kinds that older readers skip.
REPEAT_KIND_PATTERN: Final = r"^[a-z][a-z_]{0,31}$"
# Repeat kinds the 1.2 worker reports: a word or phrase repeated in a row inside one segment, and
# consecutive segments with the same text.
REPEAT_KIND_WORDS: Final = "words"
REPEAT_KIND_SEGMENTS: Final = "segments"

# Shape of a language code in stored objects (ISO 639-1, or 639-3 such as "haw", "yue").
LANGUAGE_CODE_PATTERN: Final = r"^[a-z]{2,3}$"

# Languages Whisper large-v3 can transcribe, code -> English name (from openai/whisper tokenizer).
WHISPER_LANGUAGES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "en": "English",
        "zh": "Chinese",
        "de": "German",
        "es": "Spanish",
        "ru": "Russian",
        "ko": "Korean",
        "fr": "French",
        "ja": "Japanese",
        "pt": "Portuguese",
        "tr": "Turkish",
        "pl": "Polish",
        "ca": "Catalan",
        "nl": "Dutch",
        "ar": "Arabic",
        "sv": "Swedish",
        "it": "Italian",
        "id": "Indonesian",
        "hi": "Hindi",
        "fi": "Finnish",
        "vi": "Vietnamese",
        "he": "Hebrew",
        "uk": "Ukrainian",
        "el": "Greek",
        "ms": "Malay",
        "cs": "Czech",
        "ro": "Romanian",
        "da": "Danish",
        "hu": "Hungarian",
        "ta": "Tamil",
        "no": "Norwegian",
        "th": "Thai",
        "ur": "Urdu",
        "hr": "Croatian",
        "bg": "Bulgarian",
        "lt": "Lithuanian",
        "la": "Latin",
        "mi": "Maori",
        "ml": "Malayalam",
        "cy": "Welsh",
        "sk": "Slovak",
        "te": "Telugu",
        "fa": "Persian",
        "lv": "Latvian",
        "bn": "Bengali",
        "sr": "Serbian",
        "az": "Azerbaijani",
        "sl": "Slovenian",
        "kn": "Kannada",
        "et": "Estonian",
        "mk": "Macedonian",
        "br": "Breton",
        "eu": "Basque",
        "is": "Icelandic",
        "hy": "Armenian",
        "ne": "Nepali",
        "mn": "Mongolian",
        "bs": "Bosnian",
        "kk": "Kazakh",
        "sq": "Albanian",
        "sw": "Swahili",
        "gl": "Galician",
        "mr": "Marathi",
        "pa": "Punjabi",
        "si": "Sinhala",
        "km": "Khmer",
        "sn": "Shona",
        "yo": "Yoruba",
        "so": "Somali",
        "af": "Afrikaans",
        "oc": "Occitan",
        "ka": "Georgian",
        "be": "Belarusian",
        "tg": "Tajik",
        "sd": "Sindhi",
        "gu": "Gujarati",
        "am": "Amharic",
        "yi": "Yiddish",
        "lo": "Lao",
        "uz": "Uzbek",
        "fo": "Faroese",
        "ht": "Haitian Creole",
        "ps": "Pashto",
        "tk": "Turkmen",
        "nn": "Nynorsk",
        "mt": "Maltese",
        "sa": "Sanskrit",
        "lb": "Luxembourgish",
        "my": "Myanmar",
        "bo": "Tibetan",
        "tl": "Tagalog",
        "mg": "Malagasy",
        "as": "Assamese",
        "tt": "Tatar",
        "haw": "Hawaiian",
        "ln": "Lingala",
        "ha": "Hausa",
        "ba": "Bashkir",
        "jw": "Javanese",
        "su": "Sundanese",
        "yue": "Cantonese",
    },
)
# Languages with a default WhisperX alignment model (whisperx 3.8.6 alignment.py).
ALIGNMENT_LANGUAGES: Final = frozenset(
    (
        "ar",
        "ca",
        "cs",
        "da",
        "de",
        "el",
        "en",
        "es",
        "eu",
        "fa",
        "fi",
        "fr",
        "gl",
        "he",
        "hi",
        "hr",
        "hu",
        "id",
        "it",
        "ja",
        "ka",
        "ko",
        "lv",
        "ml",
        "nl",
        "nn",
        "no",
        "pl",
        "pt",
        "ro",
        "ru",
        "sk",
        "sl",
        "sv",
        "te",
        "tl",
        "tr",
        "uk",
        "ur",
        "vi",
        "zh",
    ),
)
# Languages enabled in a fresh installation.
DEFAULT_LANGUAGES: Final = ("hu", "en")
