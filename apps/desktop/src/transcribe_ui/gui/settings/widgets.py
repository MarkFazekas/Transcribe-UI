"""Small widgets of the settings area: a field's error line, a path field with Browse, text updates."""

from collections.abc import Callable, Iterable

from PySide6.QtCore import QDir, QSize
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyle,
    QStyleOptionFrame,
    QWidget,
)

from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.gui.settings.constants import LINE_EDIT_SLACK, LINE_EDIT_TEXT_MARGIN
from transcribe_ui.i18n.catalog import tr

# Asks the user for a path (a file dialog); None when cancelled. Tests replace it.
type Chooser = Callable[[QWidget], str | None]


def show_text(label: QLabel, text: str) -> None:
    """Show `text` in `label`, hiding the label while the text is empty."""
    if label.text() != text:
        label.setText(text)
    label.setVisible(bool(text))


def set_field_text(field: QLineEdit, text: str) -> None:
    """Set a field's text only when it differs, so the cursor does not jump while the user types."""
    if field.text() != text:
        field.setText(text)


def fit_texts(field: QLineEdit, texts: Iterable[str]) -> None:
    """Make `field` at least as wide as its widest text (its placeholders) needs in its style and font.

    A dialog opens at its layout's size hint, and a line edit hints only about 17 characters, so a
    longer placeholder was cut ("Adja meg az ..."). The width is the style's own size of a line
    edit around that text, computed as Qt computes a line edit's size hint.
    """
    metrics = field.fontMetrics()
    widest = max((metrics.horizontalAdvance(text) for text in texts), default=0)
    margins = field.textMargins()
    frame = margins.left() + margins.right()
    padding = 2 * LINE_EDIT_TEXT_MARGIN + LINE_EDIT_SLACK + frame
    text_size = QSize(widest + padding, metrics.height())
    option = QStyleOptionFrame()
    field.initStyleOption(option)
    needed = field.style().sizeFromContents(QStyle.ContentsType.CT_LineEdit, option, text_size, field)
    field.setMinimumWidth(needed.width())


def error_line(parent: QWidget) -> QLabel:
    """Return the hidden line that shows how to fix a field."""
    label = wrapped_label("", parent)
    label.setVisible(False)
    return label


def native(path: str) -> str | None:
    """Return a path from a Qt file dialog with this OS's separators; None when the dialog was cancelled."""
    return QDir.toNativeSeparators(path) if path else None


def choose_program(title: str, parent: QWidget) -> str | None:
    """Ask for a program file in a file dialog titled `title`; None when cancelled."""
    path, _filter = QFileDialog.getOpenFileName(parent, title)
    return native(path)


def choose_folder(title: str, parent: QWidget) -> str | None:
    """Ask for a folder in a folder dialog titled `title`; None when cancelled."""
    return native(QFileDialog.getExistingDirectory(parent, title))


class PathField(QWidget):
    """A path's text field and a Browse button; empty means none (the field's placeholder says what)."""

    def __init__(self, placeholder: str, chooser: Chooser, parent: QWidget | None = None) -> None:
        """Show `placeholder` while empty; Browse asks `chooser`."""
        super().__init__(parent)
        self.chooser = chooser
        self.edit = QLineEdit(self)
        self.edit.setPlaceholderText(placeholder)
        self.edit.setClearButtonEnabled(True)
        fit_texts(self.edit, (placeholder,))
        self.browse_button = QPushButton(tr("Browse..."), self)
        self.browse_button.clicked.connect(self._browse)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.edit, 1)
        layout.addWidget(self.browse_button)

    def _browse(self) -> None:
        chosen = self.chooser(self)
        if chosen is not None:
            # `setText` emits `textChanged`, which the form follows.
            self.edit.setText(chosen)
