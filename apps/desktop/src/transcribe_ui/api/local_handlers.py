"""Handlers of the requests that never open the database (architecture §3.1).

App info, the third-party notices, scans, settings, credentials, the cloud setup and the GPUs
checked at the last start, and switching Windows' long paths on: a second
process (the CLI while the GUI holds the writer lock) can run them. `api/routes.py` marks them
so in the dispatch table.
"""

from collections.abc import Callable, Mapping
from types import MappingProxyType
from typing import Any

from transcribe_ui.api.classes import Response
from transcribe_ui.api.info import get_app_info, get_third_party_notices
from transcribe_ui.api.ports import RequestContext
from transcribe_ui.credentials.services import check_credentials, credentials_status, store_credentials
from transcribe_ui.discovery.recent import get_recent_folder
from transcribe_ui.discovery.services import preview_selection, scan_tree
from transcribe_ui.long_paths.services import enable_long_paths
from transcribe_ui.runpod.check import check_runpod_key
from transcribe_ui.runpod.setup import cloud_setup_status, setup_cloud
from transcribe_ui.runpod.write_access import RefusingReadOnly
from transcribe_ui.runs.recent_gpus import get_recent_gpus
from transcribe_ui.state.requests import get_settings, reset_settings, update_settings

# A request handler: the request and its context in, the response out.
type RequestRunner = Callable[[Any, RequestContext], Response]


def local_handlers() -> Mapping[str, RequestRunner]:
    """Return the handlers of the requests that need no database, by request `action`."""
    return MappingProxyType(
        {
            "get_app_info": get_app_info,
            "get_third_party_notices": get_third_party_notices,
            "scan_tree": scan_tree,
            "preview_selection": preview_selection,
            "get_settings": get_settings,
            "update_settings": update_settings,
            "reset_settings": reset_settings,
            "get_recent_folder": get_recent_folder,
            "get_recent_gpus": get_recent_gpus,
            "store_credentials": store_credentials,
            "credentials_status": credentials_status,
            "check_credentials": check_credentials,
            "check_runpod_key": check_runpod_key,
            "setup_cloud": RefusingReadOnly(setup_cloud),
            "cloud_setup_status": cloud_setup_status,
            "enable_long_paths": enable_long_paths,
        },
    )
