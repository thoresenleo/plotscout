# SPDX-License-Identifier: GPL-3.0-or-later
"""PlotScout dock regression tests."""

import os

# UI tests never open windows on the developer's screen.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# Offscreen Qt on Windows finds no fonts by itself and then measures far too wide.
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ["WINDIR"], "Fonts"))


def use_desktop_font(test) -> None:
    """Measure with the font of QGIS on Windows. Styled widgets use the application font."""
    if os.name == "nt":
        from qgis.PyQt.QtGui import QFont

        test.addCleanup(test.app.setFont, test.app.font())
        test.app.setFont(QFont("Segoe UI", 9))
