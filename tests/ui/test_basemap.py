# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the base map controls without loading any tile."""

import unittest

try:
    import qgis.core
except ModuleNotFoundError as error:
    if error.name != "qgis":
        raise
    raise unittest.SkipTest("QGIS Python is required for base map tests") from error

from qgis.core import QgsRectangle, QgsProject, QgsVectorLayer
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QCoreApplication, QEvent
from qgis.PyQt.QtWidgets import QComboBox, QLabel, QPushButton, QWidget
from qgis.testing import start_app

from plotscout.providers.basemap import BASE_MAPS
from plotscout.ui.basemap import BaseMapControls


class BaseMapTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = start_app()

    def setUp(self):
        self.project = QgsProject.instance()
        self.project.clear()
        self.parent = QWidget()
        self.canvas = QgsMapCanvas()
        self.canvas.setRenderFlag(False)
        self.controls = BaseMapControls(self.parent, self.canvas, lambda english, _german: english)
        self.choice = self.controls.findChild(QComboBox, "PlotScoutBaseMap")
        self.button = self.controls.findChild(QPushButton, "PlotScoutShowBaseMap")
        self.addCleanup(self._clean_up)

    def _clean_up(self):
        self.project.clear()
        self.parent.deleteLater()
        self.canvas.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_tile_sources_use_rows_before_columns(self):
        for base_map in BASE_MAPS:
            self.assertIn("/google3857/{z}/{y}/{x}.", base_map.uri)
            self.assertTrue(base_map.uri.startswith("type=xyz&url=https://"), base_map.uri)

    def test_nothing_is_added_before_the_button_is_pressed(self):
        self.assertFalse(self.project.mapLayers())
        credit = self.controls.findChild(QLabel, "PlotScoutBaseMapCredit")
        self.assertIn("Data source: basemap.at", credit.text())

    def test_the_visible_credit_follows_the_language(self):
        controls = BaseMapControls(self.parent, self.canvas, lambda _english, german: german)
        credit = controls.findChild(QLabel, "PlotScoutBaseMapCredit")
        self.assertIn("Datenquelle: basemap.at", credit.text())

    def test_empty_project_gets_the_data_crs_and_a_tyrol_view(self):
        self.button.click()
        layer, = self.project.mapLayers().values()
        self.assertTrue(layer.isValid())
        self.assertEqual(layer.metadata().rights(), ["Data source: basemap.at"])
        self.assertEqual(self.project.crs().authid(), "EPSG:31254")
        self.assertEqual(self.canvas.mapSettings().destinationCrs().authid(), "EPSG:31254")
        self.assertGreater(self.canvas.extent().width(), 200_000)

    def test_a_view_outside_tyrol_is_moved_there(self):
        self.button.click()
        self.canvas.setExtent(QgsRectangle(-800, 500, -700, 600))
        self.button.click()
        self.assertGreater(self.canvas.extent().width(), 200_000)
        self.canvas.setExtent(QgsRectangle(80_000, 236_000, 80_500, 236_500))
        self.button.click()
        self.assertLess(self.canvas.extent().width(), 2_000)

    def test_switching_maps_shows_one_and_does_not_duplicate(self):
        self.button.click()
        self.choice.setCurrentIndex(1)
        self.button.click()
        self.choice.setCurrentIndex(0)
        self.button.click()
        self.assertEqual(len(self.project.mapLayers()), 2)
        visible = [
            node.layer().customProperty("plotscout/basemap")
            for node in self.project.layerTreeRoot().findLayers() if node.isVisible()
        ]
        self.assertEqual(visible, ["streets"])

    def test_existing_project_keeps_its_crs_and_the_map_stays_below(self):
        sites = QgsVectorLayer("Polygon?crs=EPSG:31255", "sites", "memory")
        self.project.addMapLayer(sites)
        self.project.setCrs(sites.crs())
        self.button.click()
        self.assertEqual(self.project.crs().authid(), "EPSG:31255")
        names = [node.name() for node in self.project.layerTreeRoot().children()]
        self.assertEqual(names[0], "sites")
        self.assertTrue(names[1].startswith("basemap.at"))
