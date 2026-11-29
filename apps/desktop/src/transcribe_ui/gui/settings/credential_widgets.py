"""Widgets of the credential fields: the show / hide eye of a secret, the expandable Runpod permissions.

The eye is painted here (no icon file, no SVG plugin): an outline in a grey that reads on light
and dark fields (at least 3:1, WCAG's rule for icons), crossed out while the value is shown.
"""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QLabel, QLineEdit, QToolButton, QVBoxLayout, QWidget

from transcribe_ui.gui.dialogs import wrapped_label
from transcribe_ui.gui.settings.account_texts import runpod_permission_text
from transcribe_ui.gui.settings.constants import (
    EYE_ARC_CONTROLS,
    EYE_CORNERS,
    EYE_ICON_COLOUR,
    EYE_ICON_SIZE,
    EYE_ICON_STROKE,
    EYE_PUPIL_RADIUS,
    EYE_SLASH,
)
from transcribe_ui.i18n.catalog import tr


def _point(coordinates: tuple[float, float]) -> QPointF:
    across, down = coordinates
    return QPointF(across, down)


def _eye_path() -> QPainterPath:
    """Return the outline of an eye in the unit square: two arcs from corner to corner."""
    left, right = EYE_CORNERS
    top, bottom = EYE_ARC_CONTROLS
    path = QPainterPath(_point(left))
    path.quadTo(_point(top), _point(right))
    path.quadTo(_point(bottom), _point(left))
    return path


def _draw_eye(painter: QPainter, *, crossed: bool) -> None:
    """Draw the eye in the unit square; `crossed` adds the slash of "hide"."""
    painter.setPen(QPen(QColor(EYE_ICON_COLOUR), EYE_ICON_STROKE))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(_eye_path())
    diameter = 2 * EYE_PUPIL_RADIUS
    corner = (1 - diameter) / 2
    painter.drawEllipse(QRectF(corner, corner, diameter, diameter))
    if crossed:
        start, end = EYE_SLASH
        painter.drawLine(_point(start), _point(end))


def eye_icon(*, crossed: bool) -> QIcon:
    """Return the eye icon; `crossed` (the value is shown) adds the slash of "hide"."""
    pixmap = QPixmap(EYE_ICON_SIZE, EYE_ICON_SIZE)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(EYE_ICON_SIZE, EYE_ICON_SIZE)
    _draw_eye(painter, crossed=crossed)
    painter.end()
    return QIcon(pixmap)


class RevealAction(QAction):
    """The eye at the end of a secret's field: shows or hides what was typed (starts hidden)."""

    def __init__(self, field: QLineEdit) -> None:
        """Add the eye to `field` and hide its value."""
        super().__init__(field)
        self._field = field
        self.setCheckable(True)
        field.addAction(self, QLineEdit.ActionPosition.TrailingPosition)
        self.button = _action_button(field, self)
        # Reachable with Tab and Space, as the field's own buttons are not by default.
        self.button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._show(shown=False)
        self.toggled.connect(self._show)
        # Emptied (stored, discarded, or deleted by hand): hidden again.
        field.textChanged.connect(self._text_changed)

    def hide_value(self) -> None:
        """Hide the value again (its field was emptied)."""
        self.setChecked(False)

    def _text_changed(self, text: str) -> None:
        if not text:
            self.hide_value()

    def _show(self, shown: bool) -> None:  # noqa: FBT001 -- the signature of `toggled`.
        self._field.setEchoMode(QLineEdit.EchoMode.Normal if shown else QLineEdit.EchoMode.Password)
        self.setIcon(eye_icon(crossed=shown))
        text = tr("Hide") if shown else tr("Show")
        self.setText(text)
        self.setToolTip(text)
        self.button.setAccessibleName(text)


def _action_button(field: QLineEdit, action: QAction) -> QToolButton:
    """Return the button Qt made for a field's action."""
    made = field.findChildren(QToolButton)
    return next(button for button in made if button.defaultAction() is action)


def _header(parent: QWidget) -> QToolButton:
    title = tr("Required permissions")
    header = QToolButton(parent)
    header.setText(title)
    header.setAccessibleName(title)
    header.setCheckable(True)
    header.setAutoRaise(True)
    header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    header.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    return header


def _body(parent: QWidget) -> QLabel:
    body = wrapped_label(runpod_permission_text(), parent)
    body.setTextInteractionFlags(
        Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard,
    )
    return body


class PermissionsSection(QWidget):
    """The Runpod key's required permissions with what each is for, under a header that expands it (collapsed)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        """Start collapsed."""
        super().__init__(parent)
        self.header = _header(self)
        self.body = _body(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.header, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.body)
        self.header.toggled.connect(self._expand)
        self._expand(expanded=False)

    def _expand(self, expanded: bool) -> None:  # noqa: FBT001 -- the signature of `toggled`.
        self.header.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.body.setVisible(expanded)
