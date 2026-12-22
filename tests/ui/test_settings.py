# SPDX-License-Identifier: GPL-3.0-or-later
"""The dock remembers the choices of the last started run."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

try:
    import qgis.core
except ModuleNotFoundError as error:
    if error.name != "qgis":
        raise
    raise unittest.SkipTest("QGIS Python is required for dock tests") from error

from qgis.core import QgsProject, QgsSettings
from qgis.gui import QgsFileWidget
from qgis.PyQt.QtCore import QSettings
from qgis.PyQt.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QMainWindow, QPushButton
from qgis.testing import start_app

from plotscout.contracts import StudyArea
from plotscout.ui.dock import PlotScoutDock


class RememberedSettingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = start_app()

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = str(Path(directory.name) / "out")
        previous = QSettings.defaultFormat()
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, directory.name)
        self.addCleanup(QSettings.setDefaultFormat, previous)
        # Never touch the real profile of whoever runs the tests.
        self.assertTrue(Path(QgsSettings().fileName()).is_relative_to(directory.name))
        QgsSettings().remove("PlotScout/dock")
        QgsProject.instance().clear()

    def open_dock(self):
        window = QMainWindow()
        self.addCleanup(window.deleteLater)
        return PlotScoutDock(window, validate_study_area=Mock(), run_controller=Mock())

    def test_defaults_then_choices_return_after_a_started_run(self):
        dock = self.open_dock()
        interval = dock.findChild(QDoubleSpinBox, "PlotScoutContourInterval")
        self.assertEqual((interval.value(), interval.minimum()), (1.0, 0.5))

        datasets = dock._dataset_controls
        datasets.set_study_area(StudyArea(b"synthetic", "EPSG:31254", (0, 0, 10, 10), 100))
        for name in ("PlotScoutTerrainDataset", "PlotScoutAnalysis_contours", "PlotScoutDxf"):
            dock.findChild(QCheckBox, name).setChecked(True)
        interval.setValue(0.5)
        resolution = dock.findChild(QComboBox, "PlotScoutTerrainResolution")
        resolution.setCurrentIndex(resolution.findData(1.0))
        dock.findChild(QgsFileWidget, "PlotScoutOutputDirectory").setFilePath(self.folder)
        dock.findChild(QPushButton, "PlotScoutRunAction").click()

        restored = self.open_dock()
        for name in ("PlotScoutTerrainDataset", "PlotScoutAnalysis_contours", "PlotScoutDxf"):
            self.assertTrue(restored.findChild(QCheckBox, name).isChecked(), name)
        self.assertFalse(restored.findChild(QCheckBox, "PlotScoutRoadsDataset").isChecked())
        self.assertEqual(
            restored.findChild(QDoubleSpinBox, "PlotScoutContourInterval").value(), 0.5
        )
        self.assertEqual(
            restored.findChild(QComboBox, "PlotScoutTerrainResolution").currentData(), 1.0
        )
        self.assertEqual(
            restored.findChild(QgsFileWidget, "PlotScoutOutputDirectory").filePath(), self.folder
        )
