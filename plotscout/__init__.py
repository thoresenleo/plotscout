# SPDX-License-Identifier: GPL-3.0-or-later
"""QGIS plugin entry point."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from qgis.gui import QgisInterface

    from .plugin import PlotScoutPlugin


def classFactory(iface: QgisInterface) -> PlotScoutPlugin:
    """Create the plugin instance for the QGIS desktop loader."""
    from .plugin import PlotScoutPlugin

    return PlotScoutPlugin(iface)
