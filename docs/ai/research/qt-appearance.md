# Qt appearance facts (2026-11-28)

Facts for M8.7 (`plans/m8.md`): how Qt 6.12's Windows theme and `windows11` style use the
palette, the accent colour and the colour scheme. Legend: [V] verified from the source given;
[I] inference, checked on the Windows build. Sources: qtbase branch `6.12`,
`src/plugins/platforms/windows/qwindowstheme.cpp` (theme),
`src/plugins/styles/modernwindows/qwindows11style.cpp` (style),
`src/widgets/styles/qproxystyle.cpp`, `src/widgets/styles/qstyle.cpp`
(https://github.com/qt/qtbase/tree/6.12).

## Accent colour and colour scheme (Windows theme)

- [V] The theme reads the accent and its six shades from WinRT `UISettings`
  (`Accent`, `AccentLight1..3`, `AccentDark1..3`); without WinRT from the registry
  `AccentColor` (DWM), with shades made by `lighter(120)`/`darker(120)` (theme,
  `qt_accentColor`).
- [V] Light palette: `Accent` = AccentDark1 ("default accent color for controls on Light mode"),
  `Highlight` = the accent, `Window` = `COLOR_BTNFACE`, `Base` = `COLOR_WINDOW`. Dark palette:
  `Window` #1E1E1E, `Base` #2D2D2D (background `lighter(150)`), `Button` #3C3C3C, `Accent` =
  AccentLight2, `HighlightedText` black or white by the accent's lightness (theme,
  `populateLightSystemBasePalette`, `populateDarkSystemBasePalette`).
- [V] `QStyleHints.setColorScheme` reaches `QWindowsTheme::requestColorScheme`, which stores an
  override that `effectiveColorScheme` returns, and refreshes the palettes and the windows' dark
  title bars (theme). High contrast mode reports `Qt::ColorScheme::Unknown` (theme
  `effectiveColorScheme`; style `polish(QPalette&)`: `highContrastTheme = colorScheme() ==
  Unknown`).
- [V] `QWindowsTheme::effectiveColorScheme` returns `Unknown` in high contrast before it looks
  at a requested scheme, and `contrastPreference` returns `HighContrast` from the same query
  (theme). `QStyleHints::accessibility()` (`QAccessibilityHints`, Qt 6.10) carries
  `contrastPreference` and `contrastPreferenceChanged`, updated with every theme change
  (`src/gui/kernel/qstylehints.cpp` `QStyleHintsPrivate::update`).
- [V] The Windows accent changes only the palette; Qt sends no `colorSchemeChanged` for it. A
  theme change runs `QGuiApplicationPrivate::handleThemeChanged`: the style hints first
  (`colorSchemeChanged`), then `updatePalette`, which resolves the application's palette over
  the new theme palette and, only when the result differs, sends `ApplicationPaletteChange`
  synchronously to the application object (and to the widgets); `paletteChanged` is deprecated
  since 6.0 (`src/gui/kernel/qguiapplication.cpp`, `src/widgets/kernel/qapplication.cpp`).

## How the windows11 style paints (what a palette can change)

- [V] `polish(QPalette&)` in light mode sets `Window` #F3F3F3 (the grey background), `Base`
  white, `Button` white at 70 %, `Highlight` = `Accent`, text black at 89 %, but each role only
  when the application did not set it (`SET_IF_UNRESOLVED`, which tests `isBrushSet` of the
  application palette). So an application palette's `Window`/`Base` win.
- [V] Push buttons (`CE_PushButtonBevel`): the fill is `controlFillBrush`, the palette's
  `Button` brush only when the button's own palette has it set (`isBrushSet(Current,
  Button)`), else hard-coded WinUI fills that change with hover and press; a default button only
  gets an accent-coloured border. The label colour is `controlTextColor`: the palette's
  `ButtonText` only when set, else WinUI text colours. Checked buttons use the accent fill with
  WinUI's alpha steps (`calculateAccentColor`: 100 %, 90 % hover, 80 % pressed).
- [V] Line edits and spin boxes (`inputFillBrush`): the palette's brush of the widget's
  background role only when set on the widget's own palette, else WinUI fills.
- [V] Item views (`CE_ItemViewItem`): a selected or hovered item is a rounded rectangle in the
  hard-coded `subtleHighlightColor` (grey, alpha-based); only with `alternatingRowColors` is a
  selected item filled with the accent (and its text `textOnAccentPrimary`: white in light,
  black in dark). A `QListView` (not icon mode) gets a 3 px accent mark at the left of the
  selected item. An item that is not selected or hovered is filled with its `backgroundBrush`.
- [V] Tab widget panes, tab bar bases and scroll-area frames are filled with the palette's
  `Base`; group boxes draw only a frame; menus use `Window`; header sections use `Button`.
  Strokes, dividers and the subtle fills are WinUI colours with alpha, so they blend with any
  background.
- [V] No widget in `qcombobox.cpp`, `qmenu.cpp`, `qwidget.cpp`, `qtabbar.cpp`,
  `qabstractitemview.cpp`, `qlineedit.cpp` or `qapplication.cpp` checks the style's name, and
  `QProxyStyle` has no name of its own (`QStyle::name` is set only by `QStyleFactory`).

## Palette resolution (verified locally, PySide6 6.12.0, Fusion, offscreen)

- [V] After `QApplication.setPalette` with `Window` set, a widget's
  `palette().isBrushSet(Active, Window)` is false, also when the role is set on its parent's
  palette. Only the widget's own `setPalette` (or a style option's copied palette with the role
  set) makes `isBrushSet` true. So application-wide tints of `Window`/`Base` never switch the
  windows11 style's buttons or fields to flat palette fills.
- [V] `QApplication.setPalette(QPalette())` after a palette with set roles goes back to the
  platform's palette of the current scheme (a `QPalette()` has no resolved roles).
- [V] The offscreen platform ignores `setColorScheme` (its scheme stays `Unknown`, Fusion's
  light palette stays), so a requested scheme must be checked against the palette.

## Consequences for M8.7

- Primary buttons get the accent through their own palette (`Button`, `ButtonText`), painted
  by the style as usual; hover and pressed shades are computed by the app, since a palette
  brush replaces the style's state fills.
- The selected navigation item is handed to the style as not selected with an
  accent-tinted `backgroundBrush` (the style's own selection colour is hard-coded grey), and
  the accent mark is drawn by the app.
- Background tints (option B) can go into the application palette's `Window` and `Base` with
  the native style kept: buttons and fields keep WinUI's semi-transparent fills over them.
- [I] Fusion is not needed for any of it; macOS's native style ignores palette fills, so there
  primary buttons look like other buttons.
