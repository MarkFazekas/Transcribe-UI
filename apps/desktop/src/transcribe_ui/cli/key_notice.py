"""The notice `credentials` tells once a read-only Runpod key is stored (architecture §3.6 "Read-only key").

The GUI asks whether a read-only key was meant before storing it; the CLI asks nothing: it
stores the key and tells on the prompt (stderr) what the key allows and what not.
"""

from transcribe_ui.api.backend import Backend
from transcribe_ui.api.ports import CancelFlag
from transcribe_ui.cli.interrupts import interrupts_cancel
from transcribe_ui.cli.prompt import Prompt
from transcribe_ui.i18n.credential_texts import read_only_text
from transcribe_ui.runpod.classes import CheckRunpodKeyRequest, CheckRunpodKeyResponse


def tell_if_read_only(prompt: Prompt, backend: Backend) -> None:
    """Tell what a read-only Runpod key allows once one is stored (the GUI asks first; the CLI only tells).

    A probe that fails, or Ctrl+C during it, tells nothing: the key is stored either way.
    """
    flag = CancelFlag()
    try:
        with interrupts_cancel(flag):
            response = backend.execute(CheckRunpodKeyRequest(action="check_runpod_key"), None, flag)
    except KeyboardInterrupt:
        return
    if isinstance(response, CheckRunpodKeyResponse) and response.access == "read_only":
        prompt.tell(read_only_text())
