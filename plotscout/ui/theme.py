# SPDX-License-Identifier: GPL-3.0-or-later
"""Light Ember style for the PlotScout dock only. The rest of QGIS is untouched."""

from pathlib import Path

from qgis.PyQt.QtGui import QColor, QPalette
from qgis.PyQt.QtWidgets import QWidget

# Tokens of the light Ember theme.
SURFACE = "#ffffff"
SUNKEN = "#f4f4f3"
HOVER = "#ebebea"
LINE = "#e6e6e4"
LINE_STRONG = "#d4d4d2"
INK = "#141414"
INK_SOFT = "#525252"
INK_MUTED = "#6b6b6b"
INK_DISABLED = "#a3a3a3"
EMBER = "#b8481a"
EMBER_HOVER = "#a03e15"
EMBER_SOFT = "#fbeee7"
ON_EMBER = "#ffffff"

_ICONS = (Path(__file__).parent / "icons").as_posix()

STYLE = f"""
QDockWidget#PlotScoutDock::title {{
    background: {SURFACE}; border-bottom: 1px solid {LINE}; padding: 6px 8px;
}}
QWidget {{ background-color: {SURFACE}; color: {INK}; }}
QWidget:disabled {{ color: {INK_DISABLED}; }}
QLabel {{ background: transparent; }}
QLabel[muted="true"] {{ color: {INK_MUTED}; }}
QLabel[heading="true"] {{ font-weight: 600; padding-top: 6px; }}

QPushButton, QToolButton {{
    background: {SURFACE}; border: 1px solid {LINE_STRONG}; border-radius: 8px;
    padding: 5px 10px; min-height: 20px;
}}
QPushButton:hover, QToolButton:hover {{ background: {HOVER}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {LINE}; }}
QPushButton:focus, QToolButton:focus {{ border: 1px solid {EMBER}; }}
QPushButton:disabled {{ background: {SUNKEN}; border-color: {LINE}; color: {INK_DISABLED}; }}
QPushButton[primary="true"] {{
    background: {EMBER}; border-color: {EMBER}; color: {ON_EMBER}; font-weight: 600;
}}
QPushButton[primary="true"]:hover {{ background: {EMBER_HOVER}; border-color: {EMBER_HOVER}; }}
QPushButton[primary="true"]:focus {{ border: 2px solid {INK}; padding: 4px 9px; }}
QPushButton[primary="true"]:disabled {{
    background: {HOVER}; border-color: {HOVER}; color: {INK_MUTED};
}}
QPushButton[step="true"] {{
    background: {SURFACE}; border: none; border-top: 1px solid {LINE}; border-radius: 0;
    padding: 9px 4px; text-align: left; font-weight: 600; color: {INK_SOFT};
}}
QPushButton[step="true"]:hover {{ background: {SUNKEN}; }}
QPushButton[step="true"]:checked {{ color: {EMBER}; }}
QPushButton[step="true"]:focus {{ background: {EMBER_SOFT}; }}
QToolButton[section="true"] {{
    border: 1px solid transparent; padding: 3px 2px; color: {INK_SOFT}; font-weight: 600;
}}
QToolButton[section="true"]:focus {{ border: 1px solid {EMBER}; }}

QComboBox, QLineEdit, QAbstractSpinBox {{
    background: {SURFACE}; border: 1px solid {LINE_STRONG}; border-radius: 8px;
    padding: 3px 8px; min-height: 22px;
    selection-background-color: {EMBER}; selection-color: {ON_EMBER};
}}
QComboBox:focus, QLineEdit:focus, QAbstractSpinBox:focus {{ border-color: {EMBER}; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right; width: 20px; border: none;
}}
QComboBox::down-arrow {{ image: url("{_ICONS}/down.svg"); width: 10px; height: 10px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE}; border: 1px solid {LINE_STRONG};
    selection-background-color: {EMBER_SOFT}; selection-color: {INK}; outline: 0;
}}
QAbstractSpinBox {{ padding-right: 22px; }}
QAbstractSpinBox::up-button {{
    subcontrol-origin: border; subcontrol-position: top right; width: 20px; border: none;
}}
QAbstractSpinBox::down-button {{
    subcontrol-origin: border; subcontrol-position: bottom right; width: 20px; border: none;
}}
QAbstractSpinBox::up-arrow {{ image: url("{_ICONS}/up.svg"); width: 9px; height: 9px; }}
QAbstractSpinBox::down-arrow {{ image: url("{_ICONS}/down.svg"); width: 9px; height: 9px; }}
QDateEdit::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right; width: 20px; border: none;
}}
QDateEdit::down-arrow {{ image: url("{_ICONS}/down.svg"); width: 10px; height: 10px; }}

QCheckBox {{ spacing: 8px; padding: 2px 0; }}
QCheckBox::indicator {{
    width: 15px; height: 15px; border: 1px solid {LINE_STRONG}; border-radius: 4px;
    background: {SURFACE};
}}
QCheckBox::indicator:checked {{
    background: {EMBER}; border-color: {EMBER}; image: url("{_ICONS}/check.svg");
}}
QCheckBox::indicator:focus {{ border: 1px solid {EMBER}; }}
QCheckBox::indicator:disabled {{ background: {SUNKEN}; border-color: {LINE}; }}
QCheckBox::indicator:checked:disabled {{ background: {INK_DISABLED}; }}

QProgressBar {{
    background: {HOVER}; border: none; border-radius: 4px; max-height: 8px; color: transparent;
}}
QProgressBar::chunk {{ background: {EMBER}; border-radius: 4px; }}

QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: {LINE_STRONG}; border-radius: 4px; min-height: 24px; margin: 1px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QToolTip {{ background: {INK}; color: {ON_EMBER}; border: none; padding: 5px; }}
QFrame[footer="true"] {{ border-top: 1px solid {LINE}; }}
"""


def apply(widget: QWidget) -> None:
    palette = widget.palette()
    palette.setColor(QPalette.ColorRole.Link, QColor(EMBER))
    palette.setColor(QPalette.ColorRole.LinkVisited, QColor(EMBER_HOVER))
    widget.setPalette(palette)
    widget.setStyleSheet(STYLE)
