# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in base map so that a site can be found in an empty project."""

from collections.abc import Callable

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsMessageLog,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
)
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import Qt, pyqtSlot
from qgis.PyQt.QtWidgets import QComboBox, QLabel, QPushButton, QVBoxLayout, QWidget

from ..providers.basemap import ATTRIBUTION, BASE_MAPS, HOME_URL, LICENSE_URL
from ..providers.tirol import COVERAGE_BOUNDS, HORIZONTAL_CRS

LAYER_PROPERTY = "plotscout/basemap"
_NAMES = {
    "streets": ("Street map", "Straßenkarte"),
    "orthophoto": ("Aerial image", "Luftbild"),
    "relief": ("Terrain relief", "Geländeschummerung"),
}


class BaseMapControls(QWidget):
    def __init__(
        self,
        parent: QWidget,
        canvas: QgsMapCanvas,
        label: Callable[[str, str], str],
    ) -> None:
        super().__init__(parent)
        self._canvas = canvas
        self._label = label
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self._choice = QComboBox()
        self._choice.setObjectName("PlotScoutBaseMap")
        for base_map in BASE_MAPS:
            self._choice.addItem(label(*_NAMES[base_map.map_id]), base_map)
        caption = QLabel(label("&Base map", "&Hintergrundkarte"))
        caption.setBuddy(self._choice)
        button = QPushButton(label("Show base &map", "Hintergrundkarte an&zeigen"))
        button.setObjectName("PlotScoutShowBaseMap")
        button.clicked.connect(self._show)
        credit = QLabel(
            f'<a href="{HOME_URL}">{label(ATTRIBUTION, "Datenquelle: basemap.at")}</a> · '
            f'<a href="{LICENSE_URL}">CC BY 4.0</a>'
        )
        credit.setObjectName("PlotScoutBaseMapCredit")
        credit.setTextFormat(Qt.TextFormat.RichText)
        credit.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        credit.setOpenExternalLinks(True)
        credit.setWordWrap(True)
        self._status = QLabel()
        self._status.setObjectName("PlotScoutBaseMapStatus")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        self._status.hide()
        for widget in (caption, self._choice, button, credit, self._status):
            layout.addWidget(widget)

    @pyqtSlot()
    def _show(self) -> None:
        """Add the chosen map below all layers, or show it again."""
        base_map = self._choice.currentData()
        project = QgsProject.instance()
        tree = project.layerTreeRoot()
        existing = {
            layer.customProperty(LAYER_PROPERTY): layer
            for layer in project.mapLayers().values()
            if layer.customProperty(LAYER_PROPERTY)
        }
        empty = not project.mapLayers()
        layer = existing.get(base_map.map_id)
        if layer is None:
            title = f"basemap.at · {self._label(*_NAMES[base_map.map_id])}"
            layer = QgsRasterLayer(base_map.uri, title, "wms")
            if not layer.isValid():
                QgsMessageLog.logMessage(
                    f"basemap={base_map.map_id} code=basemap_invalid",
                    "PlotScout", Qgis.MessageLevel.Warning,
                )
                self._status.setText(self._label(
                    "The base map could not be added.",
                    "Die Hintergrundkarte konnte nicht hinzugefügt werden.",
                ))
                self._status.show()
                return
            layer.setCustomProperty(LAYER_PROPERTY, base_map.map_id)
            metadata = layer.metadata()
            metadata.setRights([ATTRIBUTION])
            metadata.setLicenses([f"CC BY 4.0 · {LICENSE_URL}"])
            metadata.setAbstract(f"{ATTRIBUTION}\n{HOME_URL}")
            layer.setMetadata(metadata)
            if empty:
                # Set before adding, so QGIS does not adopt the tile CRS.
                project.setCrs(QgsCoordinateReferenceSystem(HORIZONTAL_CRS))
            project.addMapLayer(layer, False)
            tree.addLayer(layer)
        self._status.hide()
        for other in (*existing.values(), layer):
            node = tree.findLayer(other.id())
            if node is not None:
                node.setItemVisibilityChecked(other is layer)
        if empty:
            self._canvas.setDestinationCrs(project.crs())
        if empty or not self._view_shows_tyrol():
            self._show_tyrol()
        self._canvas.refresh()

    def _to_canvas(self) -> QgsCoordinateTransform:
        return QgsCoordinateTransform(
            QgsCoordinateReferenceSystem(HORIZONTAL_CRS),
            self._canvas.mapSettings().destinationCrs(),
            QgsProject.instance(),
        )

    def _view_shows_tyrol(self) -> bool:
        """A project without a saved view opens far outside the map's content."""
        try:
            coverage = self._to_canvas().transformBoundingBox(QgsRectangle(*COVERAGE_BOUNDS))
        except QgsCsException:
            return True
        return coverage.intersects(self._canvas.extent())

    def _show_tyrol(self) -> None:
        try:
            coverage = self._to_canvas().transformBoundingBox(QgsRectangle(*COVERAGE_BOUNDS))
        except QgsCsException:
            return
        self._canvas.setExtent(coverage)
