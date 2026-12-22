# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise typed rectangles and study areas stored in a project."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    import qgis.core
except ModuleNotFoundError as error:
    if error.name != "qgis":
        raise
    raise unittest.SkipTest("QGIS Python is required for study area tests") from error

from qgis.core import QgsCoordinateReferenceSystem, QgsPointXY, QgsProject
from qgis.testing import start_app

from plotscout.aoi.saved import delete_area, load_area, save_area, saved_areas
from plotscout.aoi.selection import study_area_from_rectangle
from plotscout.contracts import StudyAreaError, StudyAreaErrorCode


class RectangleAndSavedAreaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = start_app()

    def rectangle(self, width, height, rotation):
        project = QgsProject()
        return study_area_from_rectangle(
            QgsPointXY(80400, 236600), width, height, rotation,
            QgsCoordinateReferenceSystem("EPSG:31254"), project.transformContext(),
        )

    def test_rectangle_has_the_typed_size_and_rotation(self):
        flat = self.rectangle(60, 40, 0)
        self.assertEqual(flat.bounds, (80370, 236580, 80430, 236620))
        self.assertAlmostEqual(flat.area_m2, 2400)
        for actual, expected in zip(self.rectangle(60, 40, 90).bounds,
                                    (80380, 236570, 80420, 236630)):
            self.assertAlmostEqual(actual, expected)
        tilted = self.rectangle(60, 40, 30)
        self.assertAlmostEqual(tilted.area_m2, 2400)
        self.assertAlmostEqual(tilted.bounds[2] - tilted.bounds[0], 71.96, places=2)

    def test_rectangle_rejects_empty_and_oversized_input(self):
        for size, code in (
            ((0, 10, 0), StudyAreaErrorCode.INVALID_GEOMETRY),
            ((5000, 5000, 0), StudyAreaErrorCode.AREA_TOO_LARGE),
        ):
            with self.assertRaises(StudyAreaError) as caught:
                self.rectangle(*size)
            self.assertEqual(caught.exception.code, code)

    def test_saved_areas_survive_reopening_the_project(self):
        area = self.rectangle(60, 40, 30)
        project = QgsProject()
        save_area(project, "Grundstück Süd", area)
        with TemporaryDirectory() as directory:
            path = str(Path(directory) / "site.qgz")
            self.assertTrue(project.write(path))
            reopened = QgsProject()
            self.assertTrue(reopened.read(path))
            self.assertEqual(list(saved_areas(reopened)), ["Grundstück Süd"])
            loaded = load_area(reopened, "Grundstück Süd", reopened.transformContext())
            self.assertAlmostEqual(loaded.area_m2, area.area_m2)
            delete_area(reopened, "Grundstück Süd")
            self.assertEqual(saved_areas(reopened), {})
            with self.assertRaises(StudyAreaError):
                load_area(reopened, "Grundstück Süd", reopened.transformContext())
