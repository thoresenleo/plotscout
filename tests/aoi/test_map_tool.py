# SPDX-License-Identifier: GPL-3.0-or-later
"""Drive the map capture tool with synthetic mouse events."""

import unittest

try:
    import qgis.core
except ModuleNotFoundError as error:
    if error.name != "qgis":
        raise
    raise unittest.SkipTest("QGIS Python is required for map tool tests") from error

from qgis.core import QgsCoordinateReferenceSystem, QgsProject, QgsRectangle
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtCore import QPoint, Qt
from qgis.PyQt.QtTest import QTest
from qgis.testing import start_app

from plotscout.aoi.map_tool import StudyAreaMapTool
from plotscout.contracts import StudyArea, StudyAreaError


class RectangleCaptureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = start_app()

    def setUp(self):
        self.canvas = QgsMapCanvas()
        self.canvas.resize(400, 400)
        self.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:31254"))
        self.canvas.show()
        self.canvas.setExtent(QgsRectangle(80300, 236500, 80500, 236700))
        self.app.processEvents()
        self.tool = StudyAreaMapTool(self.canvas, QgsProject.instance())
        self.results = []
        self.tool.finished.connect(self.results.append)
        self.addCleanup(self.canvas.deleteLater)
        self.addCleanup(self.tool.dispose)

    def position(self, x, y):
        screen = self.canvas.getCoordinateTransform().transform(x, y)
        return QPoint(round(screen.x()), round(screen.y()))

    def mouse(self, action, x, y, button=Qt.MouseButton.LeftButton):
        action(self.canvas.viewport(), button, pos=self.position(x, y))

    def assert_hectare(self):
        self.assertEqual(len(self.results), 1)
        self.assertIsInstance(self.results[0], StudyArea)
        self.assertAlmostEqual(self.results[0].area_m2, 10_000, delta=300)

    def test_two_clicks_make_a_rectangle(self):
        self.tool.begin(rectangle=True)
        self.mouse(QTest.mouseClick, 80350, 236550)
        self.assertEqual(self.results, [])
        self.mouse(QTest.mouseClick, 80450, 236650)
        self.assert_hectare()

    def test_drag_makes_a_rectangle(self):
        self.tool.begin(rectangle=True)
        self.mouse(QTest.mousePress, 80450, 236650)
        self.mouse(QTest.mouseRelease, 80350, 236550)
        self.assert_hectare()

    def test_flat_rectangle_is_rejected_and_right_click_cancels(self):
        self.tool.begin(rectangle=True)
        self.mouse(QTest.mouseClick, 80350, 236550)
        self.mouse(QTest.mouseClick, 80450, 236550)
        self.assertIsInstance(self.results.pop(), StudyAreaError)
        self.tool.begin(rectangle=True)
        self.mouse(QTest.mouseClick, 80350, 236550)
        self.mouse(QTest.mouseClick, 80450, 236650, Qt.MouseButton.RightButton)
        self.assertEqual(self.results, [None])


if __name__ == "__main__":
    unittest.main()
