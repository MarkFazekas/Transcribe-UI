"""Process entry of the worker container (tini's child, the main process). Standard library only.

Nothing in this package may import third-party code or other parts of `transcribe_worker`:
an import error there must never prevent the pod from being terminated.
"""
