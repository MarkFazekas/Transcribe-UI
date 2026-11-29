"""The accent colour on widgets: primary buttons and the selected navigation item (architecture §3.1 "GUI").

Both are painted by the platform's style; only the colours they are handed change
(`gui/appearance.py` builds the palette with the accent). In Windows' high contrast mode, and
for a disabled button, they are painted natively.
"""

from typing import override

from PySide6.QtCore import QModelIndex, QPersistentModelIndex, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPaintEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionButton,
    QStyleOptionViewItem,
    QStylePainter,
    QWidget,
)

from transcribe_ui.gui import constants
from transcribe_ui.gui.appearance import (
    active,
    high_contrast,
    qt_colour,
    rgb,
    scheme_of,
    text_need,
)
from transcribe_ui.gui.colours import readable_tint

# A model index as a delegate receives it.
type ItemIndex = QModelIndex | QPersistentModelIndex


def _face_strength(button: QPushButton, scheme: constants.Scheme) -> float:
    strength = constants.PRIMARY_TINT[scheme]
    if button.isDown():
        return strength + constants.PRIMARY_PRESSED_EXTRA
    if button.underMouse():
        return strength + constants.PRIMARY_HOVER_EXTRA
    return strength


def primary_palette(button: QPushButton) -> QPalette | None:
    """Return the palette a next-step button is painted with: a soft accent face; None: native.

    The face is the field background (`Base`) tinted with the accent, stronger while hovered or
    pressed, weakened until the button's text keeps 7:1.
    """
    # The OS's own answer; only `Appearance` takes an injected one (for its tests), painters have none.
    if not button.isEnabled() or high_contrast():
        return None
    palette = QPalette(button.palette())
    base = active(palette, QPalette.ColorRole.Base)
    accent = rgb(active(palette, QPalette.ColorRole.Accent))
    need = text_need(palette, QPalette.ColorRole.ButtonText, constants.SURFACE_TEXT_CONTRAST)
    strength = _face_strength(button, scheme_of(base))
    face = readable_tint(rgb(base), accent, strength, (need,))
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        palette.setColor(group, QPalette.ColorRole.Button, qt_colour(face))
    return palette


class PrimaryButton(QPushButton):
    """The next-step button of its page, step or dialog: a soft accent face, an accent border, bold text.

    The style paints it as any button (its shape, focus and states stay native); it is handed
    the soft accent as the button colour (`primary_palette`) and drawn as a default button, which
    native styles outline (the windows11 style with the accent). A disabled one, and every one
    in high contrast mode, is painted as a normal button (with its bold text). Styles that
    ignore the palette (the native macOS style) show it as their default button.
    """

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        """A next-step button with `text` (bold, so it also stands out without colour)."""
        super().__init__(text, parent)
        font = self.font()
        font.setBold(True)
        self.setFont(font)
        # Repainted when the mouse enters or leaves it (its hover colour).
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        # Painted as the next step; False paints it as a plain button while another step comes first.
        self.next_step = True

    def mark_next_step(self, next_step: bool) -> None:  # noqa: FBT001 -- one flag, named by the method
        """Paint it as the next step (soft accent, bold) or, while another action is the next step, as a plain button."""
        if next_step == self.next_step:
            return
        self.next_step = next_step
        font = self.font()
        font.setBold(next_step)
        self.setFont(font)
        self.update()

    @override
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint as a plain push button paints itself, with the soft accent and the default button's border."""
        palette = primary_palette(self) if self.next_step else None
        if palette is None:
            super().paintEvent(event)
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.palette = palette
        option.features |= QStyleOptionButton.ButtonFeature.DefaultButton
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        painter.end()


def destructive_palette(button: QPushButton) -> QPalette | None:
    """Return the palette a destructive button is painted with: a red face, white text; None: native.

    A disabled button, every one in high contrast mode, and every one under a style that ignores
    the palette's face colour (`NATIVE_FACE_STYLES`: white text would be left on its grey face)
    is painted natively; its bold text still marks it.
    """
    native_face = button.style().name() in constants.NATIVE_FACE_STYLES
    if not button.isEnabled() or native_face or high_contrast():
        return None
    palette = QPalette(button.palette())
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        palette.setColor(group, QPalette.ColorRole.Button, QColor(constants.DESTRUCTIVE_FACE))
        palette.setColor(group, QPalette.ColorRole.ButtonText, QColor(constants.DESTRUCTIVE_TEXT))
    return palette


class DestructiveButton(QPushButton):
    """The button that deletes what cannot be restored (the red Delete of a dialog); never the default button."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        """A destructive button with `text` (bold, so it also stands out without colour)."""
        super().__init__(text, parent)
        font = self.font()
        font.setBold(True)
        self.setFont(font)
        # Enter accepts the default button of the dialog (Cancel), never this one.
        self.setAutoDefault(False)

    @override
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint as a plain push button paints itself, in red."""
        palette = destructive_palette(self)
        if palette is None:
            super().paintEvent(event)
            return
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.palette = palette
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        painter.end()


def selected_item_colour(palette: QPalette) -> QColor:
    """Return the background of the selected navigation item: the list's background tinted with the accent."""
    base = active(palette, QPalette.ColorRole.Base)
    accent = rgb(active(palette, QPalette.ColorRole.Accent))
    need = text_need(palette, QPalette.ColorRole.Text, constants.SURFACE_TEXT_CONTRAST)
    strength = constants.SELECTED_TINT[scheme_of(base)]
    return qt_colour(readable_tint(rgb(base), accent, strength, (need,)))


def _mark_rect(row: QStyleOptionViewItem) -> QRectF:
    """Return where the accent mark of a selected row goes: a short bar at its leading edge."""
    rect = row.rect
    width = constants.NAVIGATION_MARK_WIDTH
    left = rect.left() + constants.NAVIGATION_MARK_INSET
    if row.direction == Qt.LayoutDirection.RightToLeft:
        left = rect.right() - constants.NAVIGATION_MARK_INSET - width
    height = rect.height() / 2
    return QRectF(left, rect.top() + height / 2, width, height)


def _room_for_mark(style: QStyle, row: QStyleOptionViewItem) -> bool:
    """Return whether the style leaves room for the mark before the text (windows11 does; Fusion does not)."""
    text = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, row, row.widget)
    if row.direction == Qt.LayoutDirection.RightToLeft:
        gap = row.rect.right() - text.right()
    else:
        gap = text.left() - row.rect.left()
    return gap >= constants.NAVIGATION_MARK_INSET + constants.NAVIGATION_MARK_WIDTH


def _draw_mark(painter: QPainter, row: QStyleOptionViewItem, colour: QColor) -> None:
    radius = constants.NAVIGATION_MARK_RADIUS
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(colour)
    painter.drawRoundedRect(_mark_rect(row), radius, radius)
    painter.restore()


class NavigationDelegate(QStyledItemDelegate):
    """Paints the selected navigation item with an accent-tinted background and an accent mark.

    The mark (as the windows11 style's own) is drawn only where the style leaves room for it
    before the text.

    The style still paints the item (its shape, text and focus): it is handed the item as not
    selected, with the tinted background, so the text keeps the list's own colour (readable by
    `SURFACE_TEXT_CONTRAST`); the windows11 style's own selection is a grey fill whose colour
    no palette changes. Other items, and every item in high contrast mode, are painted natively.
    """

    @override
    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: ItemIndex) -> None:
        """Paint one navigation item."""
        if not option.state & QStyle.StateFlag.State_Selected or high_contrast():
            super().paint(painter, option, index)
            return
        row = QStyleOptionViewItem(option)
        self.initStyleOption(row, index)
        row.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
        row.backgroundBrush = QBrush(selected_item_colour(row.palette))
        widget = row.widget
        style = QApplication.style() if widget is None else widget.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, row, painter, widget)
        if _room_for_mark(style, row):
            _draw_mark(painter, row, active(row.palette, QPalette.ColorRole.Accent))
