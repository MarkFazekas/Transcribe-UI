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
    on_accent_preferred,
    qt_colour,
    rgb,
    scheme_of,
    text_need,
)
from transcribe_ui.gui.colours import is_dark, mix, readable_tint, text_on

# A model index as a delegate receives it.
type ItemIndex = QModelIndex | QPersistentModelIndex


def _press_strength(button: QPushButton) -> float:
    if button.isDown():
        return constants.PRIMARY_PRESSED_STRENGTH
    if button.underMouse():
        return constants.PRIMARY_HOVER_STRENGTH
    return 1


def primary_palette(button: QPushButton) -> QPalette | None:
    """Return the palette a primary button is painted with: the accent fill and readable text; None: native."""
    # The OS's own answer; only `Appearance` takes an injected one (for its tests), painters have none.
    if not button.isEnabled() or high_contrast():
        return None
    palette = QPalette(button.palette())
    window = rgb(active(palette, QPalette.ColorRole.Window))
    accent = rgb(active(palette, QPalette.ColorRole.Accent))
    fill = mix(window, accent, _press_strength(button))
    scheme = constants.DARK if is_dark(window) else constants.LIGHT
    text = text_on(fill, on_accent_preferred(scheme))
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive):
        palette.setColor(group, QPalette.ColorRole.Button, qt_colour(fill))
        palette.setColor(group, QPalette.ColorRole.ButtonText, qt_colour(text))
    return palette


class PrimaryButton(QPushButton):
    """A push button filled with the accent colour: the one main action of its page, step or dialog.

    The style paints it as any button (its shape, focus and states stay native); only its palette
    has the accent as the button colour, lighter while hovered or pressed. A disabled one, and
    every one in high contrast mode, is painted as a normal button. Styles that ignore the
    palette (the native macOS style) show it as a normal button.
    """

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        """A primary button with `text`."""
        super().__init__(text, parent)
        # Repainted when the mouse enters or leaves it (its hover colour).
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    @override
    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint as a plain push button paints itself, with the accent palette."""
        palette = primary_palette(self)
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
