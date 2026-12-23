# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the M1 dock's input and presentation in QGIS."""

import unittest
from unittest.mock import Mock

try:
    import qgis.core
except ModuleNotFoundError as error:
    if error.name != "qgis":
        raise
    raise unittest.SkipTest("QGIS Python is required for dock tests") from error

from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorLayer
from qgis.gui import QgsMapLayerComboBox
from qgis.PyQt.QtCore import QCoreApplication, QEvent, Qt
from qgis.PyQt.QtTest import QTest
from qgis.PyQt.QtWidgets import QLabel, QMainWindow, QPushButton, QScrollArea
from qgis.testing import start_app

from plotscout.contracts import StudyArea, StudyAreaError, StudyAreaErrorCode
from plotscout.providers.tirol import ATTRIBUTION, LICENSE_URL, TERMS_URL
from plotscout.ui.dock import PlotScoutDock

from . import use_desktop_font


class StudyAreaDockTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = start_app()

    def setUp(self):
        self.project = QgsProject.instance()
        self.snapshot = StudyArea(
            b"synthetic WKB", "EPSG:31254", (0, 0, 1, 1), 2_350_000
        )
        self.validator = Mock(return_value=self.snapshot)
        use_desktop_font(self)
        self.window = QMainWindow()
        font = self.window.font()
        font.setPointSize(9)
        self.window.setFont(font)
        self.addCleanup(self.clean_up_qgis_objects)
        self.addCleanup(self.app.setTranslation, self.app.translation())

    def clean_up_qgis_objects(self):
        self.window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.project.clear()

    def open_dock(self, language: str = "en") -> PlotScoutDock:
        self.app.setTranslation(language)
        dock = PlotScoutDock(self.window, validate_study_area=self.validator)
        self.window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self.window.resize(320, 240)
        self.window.show()
        self.app.processEvents()
        return dock

    def make_layer(
        self, name: str, geometry: str = "Polygon"
    ) -> tuple[QgsVectorLayer, list[int]]:
        layer = QgsVectorLayer(f"{geometry}?crs=EPSG:31254", name, "memory")
        self.assertTrue(layer.isValid())
        features = [QgsFeature(), QgsFeature()]
        if geometry == "Polygon":
            polygon = QgsGeometry.fromWkt("POLYGON ((0 0, 1 0, 1 1, 0 1, 0 0))")
            for feature in features:
                feature.setGeometry(polygon)
        success, added = layer.dataProvider().addFeatures(features)
        self.assertTrue(success)
        self.project.addMapLayer(layer)
        self.app.processEvents()
        return layer, [feature.id() for feature in added]

    def widgets(
        self, dock: PlotScoutDock
    ) -> tuple[QgsMapLayerComboBox, QPushButton, QLabel]:
        return (
            dock.findChild(QgsMapLayerComboBox, "PlotScoutPolygonLayer"),
            dock.findChild(QPushButton, "PlotScoutApplySelection"),
            dock.findChild(QLabel, "PlotScoutStudyAreaStatus"),
        )

    def test_polygon_picker_tracks_selection_edits_and_layer_removal(self):
        dock = self.open_dock()
        picker, apply, status = self.widgets(dock)
        self.assertFalse(apply.isEnabled())
        self.assertIn("Add or choose a polygon layer", status.text())

        self.make_layer("Roads", "LineString")
        self.assertEqual(picker.count(), 0)
        layer, ids = self.make_layer("Study polygons")
        self.assertIs(picker.currentLayer(), layer)
        self.assertFalse(apply.isEnabled())
        self.assertIn("Select one feature", status.text())

        layer.selectByIds(ids)
        self.assertFalse(apply.isEnabled())
        self.assertIn("2 features selected", status.text())
        self.validator.assert_not_called()

        layer.selectByIds(ids[:1])
        self.assertTrue(apply.isEnabled())
        apply.click()
        self.validator.assert_called_once_with(layer)
        self.assertIs(dock.study_area, self.snapshot)
        self.assertEqual(status.text(), "Study area accepted · 2.35 km²")

        layer.selectByIds(ids[1:])
        self.assertIsNone(dock.study_area)
        self.assertTrue(apply.isEnabled())
        self.assertIn("Apply the selection again", status.text())

        apply.click()
        alternate, alternate_ids = self.make_layer("Second polygon layer")
        alternate.selectByIds(alternate_ids[:1])
        picker.setLayer(alternate)
        self.assertIsNone(dock.study_area)
        apply.click()
        self.validator.assert_called_with(alternate)

        layer.removeSelection()
        self.assertIs(dock.study_area, self.snapshot)
        self.project.removeMapLayer(alternate)
        self.app.processEvents()
        self.assertIsNone(dock.study_area)
        self.assertIs(picker.currentLayer(), layer)
        self.assertFalse(apply.isEnabled())

        self.project.clear()
        self.app.processEvents()
        self.assertEqual(picker.count(), 0)
        self.assertIn("Add or choose a polygon layer", status.text())

    def test_geometry_edit_invalidates_the_accepted_area(self):
        layer, ids = self.make_layer("Study polygons")
        layer.selectByIds(ids[:1])
        dock = self.open_dock()
        _, apply, status = self.widgets(dock)
        apply.click()

        self.assertTrue(layer.startEditing())
        larger = QgsGeometry.fromWkt("POLYGON ((0 0, 2 0, 2 2, 0 2, 0 0))")
        self.assertTrue(layer.changeGeometry(ids[0], larger))
        self.assertIsNone(dock.study_area)
        self.assertIn("Apply the selection again", status.text())
        self.assertTrue(apply.isEnabled())
        self.assertTrue(layer.rollBack())

    def test_german_errors_and_retry_preserve_input(self):
        layer, ids = self.make_layer("Flächen")
        layer.selectByIds(ids[:1])
        dock = self.open_dock("de_DE")
        picker, apply, status = self.widgets(dock)

        self.assertIn("Ein Objekt ausgewählt", status.text())
        self.validator.side_effect = StudyAreaError(StudyAreaErrorCode.INVALID_GEOMETRY)
        apply.click()
        self.assertIn("Polygongeometrie ist ungültig", status.text())
        self.assertIsNone(dock.study_area)
        self.assertIs(picker.currentLayer(), layer)
        self.assertTrue(apply.isEnabled())
        self.assertEqual(layer.selectedFeatureIds(), ids[:1])

        self.validator.side_effect = StudyAreaError(StudyAreaErrorCode.BOUNDS_TOO_LARGE)
        apply.click()
        self.assertIn("Ausdehnung überschreitet den Grenzwert", status.text())

        self.validator.side_effect = None
        apply.click()
        self.assertEqual(status.text(), "Untersuchungsgebiet übernommen · 2,35 km²")
        self.assertIs(dock.study_area, self.snapshot)

    def test_dataset_credit_links_license_and_terms(self):
        self.app.setTranslation("de")
        dock = PlotScoutDock(
            self.window, validate_study_area=self.validator, run_controller=Mock()
        )
        self.window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        credit = dock.findChild(QLabel, "PlotScoutDataCredit")
        self.assertTrue(credit.openExternalLinks())
        for text in (ATTRIBUTION, LICENSE_URL, TERMS_URL, "Nutzungsbedingungen"):
            self.assertIn(text, credit.text())

    def test_narrow_dock_supports_keyboard_activation(self):
        layer, ids = self.make_layer("Long polygon layer name " * 12)
        layer.selectByIds(ids[:1])
        dock = self.open_dock("de")
        picker, apply, _ = self.widgets(dock)
        scroll = dock.findChild(QScrollArea)
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        self.assertLessEqual(dock.width(), 320)
        self.assertTrue(
            any(label.buddy() is picker for label in dock.findChildren(QLabel))
        )

        self.window.activateWindow()
        picker.setFocus()
        self.app.processEvents()
        QTest.keyClick(picker, Qt.Key.Key_Tab)
        self.assertTrue(apply.hasFocus())
        QTest.keyClick(apply, Qt.Key.Key_Space)
        self.validator.assert_called_once_with(layer)
