# SPDX-License-Identifier: GPL-3.0-or-later
"""Sun, building and export steps with synthetic data, offscreen."""

import json
import time
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

try:
    import qgis.core
except ModuleNotFoundError as error:
    if error.name != "qgis":
        raise
    raise unittest.SkipTest("QGIS Python is required for dock tests") from error

from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QCoreApplication, QDate, QEvent, Qt, QTime, qInstallMessageHandler
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QLabel, QMainWindow, QPushButton,
    QScrollArea, QSpinBox, QTimeEdit,
)
from qgis.testing import start_app

from plotscout.contracts import StudyArea
from plotscout.design.building import mean_terrain, rectangle
from plotscout.ui.dock import PlotScoutDock
from plotscout.workflow.compute import ComputeJob
from plotscout.workflow.run import ROLE_PROPERTY, RUN_PROPERTY

from . import use_desktop_font
from tests.workflow.test_scene import square, write_buildings
from tests.workflow.test_site import X, Y, sun_run


class StepsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = start_app()

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = QgsProject.instance()
        self.project.clear()
        self.window = QMainWindow()
        font = self.window.font()
        font.setPointSize(9)
        self.window.setFont(font)
        self.canvas = QgsMapCanvas()
        self.addCleanup(self.app.setTranslation, self.app.translation())
        self.addCleanup(self.clean_up)
        self.docks = []

    def clean_up(self):
        for dock in self.docks:
            dock.dispose()
        self.project.clear()
        self.window.deleteLater()
        self.canvas.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def open_dock(self, language="en") -> PlotScoutDock:
        self.app.setTranslation(language)
        dock = PlotScoutDock(
            self.window, validate_study_area=Mock(), run_controller=Mock(),
            map_canvas=self.canvas,
        )
        self.docks.append(dock)
        self.window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self.window.resize(340, 700)
        self.window.show()
        self.app.processEvents()
        return dock

    def load_data(self, buildings=True):
        run = self.root / "plotscout-20260101-000000-abcdef"
        run.mkdir()
        data = sun_run(run)
        layers = [(QgsRasterLayer(str(data.surface), "surface", "gdal"), "sun_surface")]
        if buildings:
            path = run / "buildings.gpkg"
            write_buildings(path, [(square(X - 10, Y - 10, 21),), (square(X - 5, Y + 45, 10),)],
                            heights=[(600.0, 20.0), (600.0, 6.0)])
            layers.append(
                (QgsVectorLayer(f"{path}|layername=buildings", "buildings", "ogr"), "buildings")
            )
        for layer, role in layers:
            self.assertTrue(layer.isValid())
            layer.setCustomProperty(ROLE_PROPERTY, role)
            layer.setCustomProperty(RUN_PROPERTY, str(run))
            self.project.addMapLayer(layer)
        self.app.processEvents()
        return data

    def child(self, dock, kind, name):
        widget = dock.findChild(kind, name)
        self.assertIsNotNone(widget, name)
        return widget

    def wait(self, dock):
        deadline = time.monotonic() + 60
        while dock._job.busy:
            self.assertLess(time.monotonic(), deadline, "calculation did not finish")
            self.app.processEvents()
            time.sleep(0.01)
        self.app.processEvents()

    def group_layers(self):
        group = self.project.layerTreeRoot().findGroup("PlotScout")
        return [] if group is None else [node.layer() for node in group.findLayers()]

    def test_without_data_the_steps_explain_what_is_missing(self):
        dock = self.open_dock("de")
        self.assertIn("Noch keine Sonnendaten",
                      self.child(dock, QLabel, "PlotScoutSunData").text())
        for name in ("PlotScoutSunShadow", "PlotScoutSunHours", "PlotScoutDesignImpact",
                     "PlotScoutSceneExport"):
            self.assertFalse(self.child(dock, QPushButton, name).isEnabled(), name)
        self.assertIn("Grundriss", self.child(dock, QLabel, "PlotScoutDesignFigures").text())
        self.assertIn("in Schritt 2", self.child(dock, QLabel, "PlotScoutSceneContents").text())

    def test_every_step_fits_a_narrow_dock_in_both_languages(self):
        use_desktop_font(self)
        messages = []
        previous = qInstallMessageHandler(
            lambda kind, context, message: messages.append(message)
        )
        self.addCleanup(qInstallMessageHandler, previous)
        for language in ("en", "de"):
            with self.subTest(language=language):
                dock = self.open_dock(language)
                self.load_data_once()
                dock._building.set_footprint(rectangle(X + 40, Y, 12, 8))
                roof = self.child(dock, QComboBox, "PlotScoutDesignRoof")
                roof.setCurrentIndex(1)
                scroll = dock.findChild(QScrollArea)
                for key in ("site", "data", "sun", "building", "export"):
                    self.child(dock, QPushButton, f"PlotScoutStep_{key}").click()
                    for button in dock.findChildren(QPushButton):
                        button.ensurePolished()
                    for name in ("saved", "data", "analysis", "output", "sun", "building",
                                 "export"):
                        section = dock.findChild(qgis.PyQt.QtWidgets.QToolButton,
                                                 f"PlotScoutMore_{name}")
                        if section is not None:
                            section.setChecked(True)
                    self.app.processEvents()
                    self.assertEqual(scroll.horizontalScrollBar().maximum(), 0, key)
                    self.assertLessEqual(dock.width(), 340, key)
                dock.dispose()
                self.docks.remove(dock)
                self.window.removeDockWidget(dock)
                dock.deleteLater()
        self.assertFalse([m for m in messages if "stylesheet" in m.lower()], messages)

    def load_data_once(self):
        if not self.project.mapLayers():
            self.load_data()

    def test_shadow_and_sun_hours_become_layers(self):
        dock = self.open_dock()
        self.load_data()
        shadow = self.child(dock, QPushButton, "PlotScoutSunShadow")
        self.assertTrue(shadow.isEnabled())
        self.child(dock, QDateEdit, "PlotScoutSunDate").setDate(QDate(2026, 12, 21))
        self.child(dock, QTimeEdit, "PlotScoutSunTime").setTime(QTime(12, 0))
        position = self.child(dock, QLabel, "PlotScoutSunPosition")
        self.assertIn("azimuth", position.text())
        self.assertIn("With mountains: sun from", position.text())

        shadow.click()
        self.wait(dock)
        result = self.child(dock, QLabel, "PlotScoutSunResult").text()
        self.assertIn("in shadow", result)
        self.child(dock, QSpinBox, "PlotScoutSunStep").setValue(60)
        self.child(dock, QPushButton, "PlotScoutSunHours").click()
        self.wait(dock)
        self.assertIn("cloudless", self.child(dock, QLabel, "PlotScoutSunResult").text())
        names = [layer.name() for layer in self.group_layers()]
        self.assertIn("Shadow 2026-12-21 12:00", names)
        self.assertIn("Sun hours 2026-12-21", names)
        hours = next(layer for layer in self.group_layers() if layer.name().startswith("Sun hours"))
        legend = hours.renderer().shader().rasterShaderFunction().legendSettings()
        self.assertEqual(legend.suffix(), " h")

    def test_design_figures_neighbour_shadow_export_and_reload(self):
        dock = self.open_dock("de")
        self.load_data()
        dock._building.set_footprint(rectangle(X, Y + 25, 12, 8))
        figures = self.child(dock, QLabel, "PlotScoutDesignFigures").text()
        self.assertIn("Grundfläche: 96 m²", figures)
        self.assertIn("Brutto-Geschossfläche: 192 m²", figures)
        self.assertIn("Aushub", figures)
        self.child(dock, QSpinBox, "PlotScoutDesignFloors").setValue(4)
        self.child(dock, QDoubleSpinBox, "PlotScoutDesignFloorHeight").setValue(3.5)
        self.assertEqual(dock._building.design.floors, 4)
        figures = self.child(dock, QLabel, "PlotScoutDesignFigures")
        self.assertNotIn("Bestandsgebäude", figures.text())
        # On top of the first building of the test data.
        dock._building.set_footprint(rectangle(X, Y, 12, 8))
        self.assertIn("Überschneidet Bestandsgebäude: 1.", figures.text())
        dock._building.set_footprint(rectangle(X, Y + 25, 12, 8))
        self.child(dock, QDateEdit, "PlotScoutSunDate").setDate(QDate(2026, 12, 21))
        self.child(dock, QSpinBox, "PlotScoutSunStep").setValue(60)

        impact = self.child(dock, QPushButton, "PlotScoutDesignImpact")
        self.assertTrue(impact.isEnabled())
        impact.click()
        self.wait(dock)
        result = self.child(dock, QLabel, "PlotScoutDesignResult").text()
        self.assertIn("Nachbargebäude im geladenen Gebiet: 2", result)
        names = [layer.name() for layer in self.group_layers()]
        self.assertIn("Verlorene Sonnenstunden 21.12.2026", names)
        self.assertIn("Neuer Schatten 21.12.2026 12:00", names)

        export = self.child(dock, QPushButton, "PlotScoutSceneExport")
        self.assertIn("Ihr Entwurf", self.child(dock, QLabel, "PlotScoutSceneContents").text())
        export.click()
        self.wait(dock)
        text = self.child(dock, QLabel, "PlotScoutSceneResult").text()
        self.assertIn("Gespeichert", text)
        # A long path would widen the dock and cut off its buttons.
        self.assertNotIn(str(self.root), text)
        self.assertEqual(len(list(self.root.glob("plotscout-scene-*/plotscout_scene.obj"))), 1)

        stored = json.loads(self.project.readEntry("PlotScout", "design", "")[0])
        self.assertEqual(stored["floors"], 4)
        saved = self.root / "project.qgz"
        self.assertTrue(self.project.write(str(saved)))
        self.project.clear()
        self.app.processEvents()
        self.assertIsNone(dock._building.design)
        self.assertTrue(self.project.read(str(saved)))
        self.app.processEvents()
        self.assertEqual(dock._building.design.floors, 4)
        self.assertEqual(self.child(dock, QSpinBox, "PlotScoutDesignFloors").value(), 4)

        self.child(dock, QPushButton, "PlotScoutDesignDelete").click()
        self.assertIsNone(dock._building.design)
        self.assertFalse(self.project.readEntry("PlotScout", "design", "")[1])

        # Values changed after deleting must not leak into the restored design.
        self.child(dock, QSpinBox, "PlotScoutDesignFloors").setValue(7)
        undo = self.child(dock, QPushButton, "PlotScoutDesignUndo")
        self.assertFalse(undo.isHidden())
        undo.click()
        self.assertEqual(dock._building.design.floors, 4)
        self.assertEqual(self.child(dock, QSpinBox, "PlotScoutDesignFloors").value(), 4)
        self.assertTrue(self.project.readEntry("PlotScout", "design", "")[1])
        self.assertTrue(undo.isHidden())

    def test_a_rectangle_stays_resizable_after_reopening_the_project(self):
        dock = self.open_dock()
        shape = self.child(dock, QComboBox, "PlotScoutDesignShape")
        shape.setCurrentIndex(shape.findData("sized"))
        width = self.child(dock, QDoubleSpinBox, "PlotScoutDesignWidth")
        width.setValue(20)
        dock._building.set_footprint(rectangle(X, Y, 20, 9, 0), (X, Y))
        saved = self.root / "project.qgz"
        self.assertTrue(self.project.write(str(saved)))
        self.project.clear()
        shape.setCurrentIndex(shape.findData("draw"))
        width.setValue(12)
        self.assertTrue(self.project.read(str(saved)))
        self.app.processEvents()
        self.assertEqual((shape.currentData(), width.value()), ("sized", 20))
        width.setValue(30)
        xs = [point[0] for point in dock._building.design.footprint]
        self.assertAlmostEqual(max(xs) - min(xs), 30)

    def test_step_three_leads_to_the_sun_data_without_loading(self):
        dock = self.open_dock()
        sun = self.child(dock, QCheckBox, "PlotScoutSunDataset")
        buildings = self.child(dock, QCheckBox, "PlotScoutBuildingsDataset")
        sun.setChecked(False)
        buildings.setChecked(False)
        want = self.child(dock, QPushButton, "PlotScoutSunWantData")
        self.assertFalse(want.isHidden())
        want.click()
        self.assertTrue(sun.isChecked() and buildings.isChecked())
        self.assertEqual(dock._steps.current, "data")
        dock._dataset_controls._controller.start.assert_not_called()
        self.load_data()
        self.assertTrue(want.isHidden())

    def test_a_design_outside_the_data_is_explained(self):
        dock = self.open_dock()
        self.load_data(buildings=False)
        dock._building.set_footprint(rectangle(X + 3000, Y, 12, 8))
        self.child(dock, QPushButton, "PlotScoutDesignImpact").click()
        self.wait(dock)
        self.assertIn("outside the loaded data",
                      self.child(dock, QLabel, "PlotScoutDesignResult").text())

    def test_crossing_outline_is_explained_and_not_stored(self):
        dock = self.open_dock()
        dock._building.set_footprint(((X, Y), (X + 10, Y + 10), (X + 10, Y), (X, Y + 10)))
        self.assertIsNone(dock._building.design)
        self.assertIn("crosses", self.child(dock, QLabel, "PlotScoutDesignFigures").text())
        self.assertFalse(self.project.readEntry("PlotScout", "design", "")[1])

    def test_first_use_starts_with_drawing_and_captures_do_not_chain(self):
        dock = self.open_dock()
        method = self.child(dock, QComboBox, "PlotScoutAreaMethod")
        self.assertEqual(method.currentData(), "rectangle")
        start = self.canvas.mapTool()

        self.child(dock, QPushButton, "PlotScoutCaptureArea").click()
        area_tool = self.canvas.mapTool()
        self.child(dock, QPushButton, "PlotScoutDesignDraw").click()
        design_tool = self.canvas.mapTool()
        self.assertIs(design_tool, dock._building._tool)
        dock._building.cancel_drawing()
        self.assertIsNot(self.canvas.mapTool(), area_tool)
        self.assertEqual(self.canvas.mapTool(), start)

        # Closing the dock ends a drawing in step 4.
        self.child(dock, QPushButton, "PlotScoutDesignDraw").click()
        dock.close()
        self.assertIsNot(self.canvas.mapTool(), dock._building._tool)

    def test_a_typed_ground_floor_level_starts_at_the_terrain(self):
        dock = self.open_dock()
        self.load_data(buildings=False)
        dock._building.set_footprint(rectangle(X + 40, Y, 12, 8))
        automatic = self.child(dock, QCheckBox, "PlotScoutDesignAutoLevel")
        level = self.child(dock, QDoubleSpinBox, "PlotScoutDesignLevel")
        level.setValue(1234)
        automatic.setChecked(False)
        terrain = dock._building._terrain()
        expected = mean_terrain(dock._building.design, terrain.heights, terrain.transform)
        self.assertAlmostEqual(level.value(), expected, delta=0.05)
        self.assertAlmostEqual(dock._building.design.ground_level_m, expected, delta=0.05)

    def test_canceling_a_calculation_is_acknowledged(self):
        dock = self.open_dock()
        calculations = dock._building._context.calculations
        messages = []

        def slow(canceled, progress):
            while not canceled():
                time.sleep(0.01)

        self.assertTrue(calculations.run(slow, None, lambda result, text: messages.append(text)))
        cancel = self.child(dock, QPushButton, "PlotScoutCalcCancel")
        cancel.click()
        self.assertFalse(cancel.isEnabled())
        self.assertIn("Canceling", self.child(dock, QLabel, "PlotScoutCalcStatus").text())
        self.wait(dock)
        self.assertEqual(messages, ["Calculation canceled."])

    def test_sun_data_is_one_choice_that_loads_three_datasets(self):
        dock = self.open_dock()
        controls = dock._dataset_controls
        controls.set_study_area(
            StudyArea(b"synthetic", "EPSG:31254", (X, Y, X + 100, Y + 100), 10_000)
        )
        resolution = self.child(dock, QComboBox, "PlotScoutSunResolution")
        self.child(dock, QCheckBox, "PlotScoutSunDataset").setChecked(False)
        self.assertTrue(resolution.isHidden())
        self.child(dock, QCheckBox, "PlotScoutSunDataset").setChecked(True)
        self.assertFalse(resolution.isHidden())
        from qgis.gui import QgsFileWidget

        self.child(dock, QgsFileWidget, "PlotScoutOutputDirectory").setFilePath(str(self.root))
        self.assertIn("sun data", self.child(dock, QLabel, "PlotScoutEstimate").text())
        action = self.child(dock, QPushButton, "PlotScoutRunAction")
        self.assertTrue(action.isEnabled())
        action.click()
        request = controls._controller.start.call_args.args[0]
        self.assertEqual(
            request.dataset_ids[-3:], ("tiris-sun-dtm", "tiris-sun-dsm", "tiris-horizon")
        )
        self.assertEqual(request.sun_resolution_m, 1.0)


class ComputeJobTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = start_app()

    def run_job(self, function, cancel=False):
        job = ComputeJob(QgsProject.instance(), None)
        self.addCleanup(job.shutdown)
        seen = []
        job.finished.connect(lambda result, error: seen.append((result, error)))
        self.assertTrue(job.start(function))
        self.assertFalse(job.start(function), "one calculation at a time")
        if cancel:
            job.cancel()
        deadline = time.monotonic() + 30
        while not seen:
            self.assertLess(time.monotonic(), deadline)
            self.app.processEvents()
            time.sleep(0.01)
        return seen[0]

    def test_result_errors_and_cancellation(self):
        from plotscout.contracts import RunError, RunErrorCode

        self.assertEqual(self.run_job(lambda canceled, progress: 7), (7, None))

        def fail(canceled, progress):
            raise RunError(RunErrorCode.OUTSIDE_DATA)

        self.assertEqual(self.run_job(fail), (None, RunErrorCode.OUTSIDE_DATA))

        def crash(canceled, progress):
            raise KeyError("x")

        self.assertEqual(self.run_job(crash), (None, RunErrorCode.UNEXPECTED))

        def slow(canceled, progress):
            while not canceled():
                time.sleep(0.01)
            return None

        self.assertEqual(self.run_job(slow, cancel=True), (None, None))


if __name__ == "__main__":
    unittest.main()
