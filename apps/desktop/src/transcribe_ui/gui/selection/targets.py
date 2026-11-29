"""The languages a new job transcribes into, and in which mode: the job's, and single files' (§3.3).

Qt-free. The job's languages apply to every selected file; a file can have its own instead
(`item_languages`). A file's own languages are kept while it is unticked, so ticking it again
brings them back, but a request names only the files the latest preview selected (the
backend refuses an entry for a file outside the selection). Careful mode works the same way:
every file (`careful`), or single files (`careful_paths`), normal mode otherwise.
"""

from collections.abc import Callable, Iterable, Mapping
from types import MappingProxyType

from transcribe_ui.batches.classes import ItemLanguages
from transcribe_ui.gui.selection.constants import Languages


class CarefulChoice:
    """Which files are transcribed in careful mode: every file (the job's choice), or single files."""

    def __init__(self, notify: Callable[[], None]) -> None:
        """Start with normal mode for every file; `notify` tells about a change."""
        self._notify = notify
        self.every = False
        # The files chosen one by one, in the order they were chosen.
        self._files: dict[str, None] = {}

    def use_every(self, *, careful: bool) -> None:
        """Transcribe every file carefully, or only the files chosen one by one."""
        self.every = careful
        self._notify()

    def use_file(self, path: str, *, careful: bool) -> None:
        """Choose careful mode for a single file, or take it back."""
        self._files.pop(path, None)
        if careful:
            self._files[path] = None
        self._notify()

    def chosen(self, path: str) -> bool:
        """Return whether the file itself is chosen for careful mode."""
        return path in self._files

    def of(self, path: str) -> bool:
        """Return whether a file is transcribed carefully (every file, or this one)."""
        return self.every or path in self._files

    def files(self) -> frozenset[str]:
        """Return the files chosen one by one."""
        return frozenset(self._files)

    def paths(self, selected: frozenset[str]) -> tuple[str, ...]:
        """Return the request's `careful_paths`: the selected files chosen one by one."""
        return tuple(path for path in self._files if path in selected)

    def reset(self, *, every: bool, paths: Iterable[str]) -> None:
        """Start again with these choices (no notification: the caller notifies)."""
        self.every = every
        self._files = dict.fromkeys(paths)


class TargetModel:
    """The job's target languages and modes, and each file's own ones."""

    def __init__(self, notify: Callable[[], None]) -> None:
        """Start without languages, in normal mode; `notify` tells the page about a change."""
        self._notify = notify
        self.languages: tuple[str, ...] = ()
        # Counts the changes, so the tree's language column repaints only then.
        self.version = 0
        # Own languages per file path, in the order they were set.
        self._own: dict[str, tuple[str, ...]] = {}
        self.careful = CarefulChoice(self._changed)

    def use_languages(self, languages: tuple[str, ...]) -> None:
        """Set the job's languages."""
        self.languages = languages
        self._changed()

    def use_own(self, path: str, languages: tuple[str, ...] | None) -> None:
        """Give a file its own languages; None (or none) gives it the job's again."""
        self._own.pop(path, None)
        if languages:
            self._own[path] = languages
        self._changed()

    def own(self, path: str) -> tuple[str, ...] | None:
        """Return a file's own languages, or None when it takes the job's."""
        return self._own.get(path)

    def own_map(self) -> Mapping[str, Languages]:
        """Return every file's own languages (a copy)."""
        return MappingProxyType(dict(self._own))

    def of(self, path: str) -> tuple[str, ...]:
        """Return the languages a file is transcribed into."""
        return self._own.get(path, self.languages)

    def entries(self, selected: frozenset[str]) -> tuple[ItemLanguages, ...]:
        """Return the request's `item_languages`: the own languages of the selected files."""
        entries = []
        for path, languages in self._own.items():
            if path in selected:
                entries.append(ItemLanguages(path=path, languages=languages))
        return tuple(entries)

    def reset(
        self,
        languages: tuple[str, ...],
        own: Iterable[ItemLanguages] = (),
        careful: tuple[bool, Iterable[str]] = (False, ()),
    ) -> None:
        """Start again with these languages and modes (a reopened job's, or the languages kept for a new job).

        `careful`: whether every file is transcribed carefully, and the single files that are.
        """
        self.languages = languages
        self._own = {entry.path: entry.languages for entry in own}
        every, paths = careful
        self.careful.reset(every=every, paths=paths)
        self._changed()

    def _changed(self) -> None:
        self.version += 1
        self._notify()
