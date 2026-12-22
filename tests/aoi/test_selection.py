# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise study area geometry with in-memory QGIS inputs."""

import unittest
from dataclasses import FrozenInstanceError
from math import pi

try:
    import qgis.core
except ModuleNotFoundError as error:
    if error.name != "qgis":
        raise
    raise unittest.SkipTest("QGIS Python is required for study area tests") from error

from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransformContext,
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsVectorLayer,
)
from qgis.testing import start_app

from plotscout.aoi import study_area_from_selection
from plotscout.aoi.selection import study_area_from_polygon, study_area_from_radius
from plotscout.contracts import StudyAreaError, StudyAreaErrorCode as ErrorCode

SQUARE = "POLYGON ((80000 236000, 80100 236000, 80100 236100, 80000 236100, 80000 236000))"


class StudyAreaSelectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = start_app()

    def make_layer(
        self, *geometries: str | None, crs="EPSG:31254", geometry_type="Polygon"
    ) -> QgsVectorLayer:
        layer = QgsVectorLayer(f"{geometry_type}?crs={crs}", "Study areas", "memory")
        self.assertTrue(layer.isValid())
        features = []
        for wkt in geometries:
            feature = QgsFeature(layer.fields())
            if wkt:
                feature.setGeometry(QgsGeometry.fromWkt(wkt))
            features.append(feature)
        success, added = layer.dataProvider().addFeatures(features)
        self.assertTrue(success)
        layer.selectByIds([feature.id() for feature in added])
        return layer

    def validate(self, layer):
        return study_area_from_selection(layer, QgsCoordinateTransformContext())

    def assert_rejection(self, layer, code):
        with self.assertRaises(StudyAreaError) as caught:
            self.validate(layer)
        self.assertEqual(caught.exception.code, code)

    def test_selected_polygon_returns_immutable_metric_snapshot(self):
        layer = self.make_layer(SQUARE)
        selected_before = layer.selectedFeatureIds()
        study_area = self.validate(layer)

        self.assertEqual(study_area.crs_auth_id, "EPSG:31254")
        self.assertEqual(study_area.bounds, (80000, 236000, 80100, 236100))
        self.assertEqual(study_area.area_m2, 10_000)
        self.assertIsInstance(study_area.geometry_wkb, bytes)
        self.assertEqual(layer.selectedFeatureIds(), selected_before)
        self.assertEqual(self.validate(layer), study_area)
        with self.assertRaises(FrozenInstanceError):
            study_area.area_m2 = 0

    def test_geographic_input_is_reprojected_to_metres(self):
        layer = self.make_layer(
            "POLYGON ((11.39 47.26, 11.391 47.26, 11.391 47.261, "
            "11.39 47.261, 11.39 47.26))",
            crs="EPSG:4326",
        )
        area = self.validate(layer)
        self.assertEqual(area.crs_auth_id, "EPSG:31254")
        self.assertAlmostEqual(area.area_m2, 8420, delta=100)
        self.assertGreater(area.bounds[0], 70_000)
        self.assertEqual(layer.crs().authid(), "EPSG:4326")

    def test_drawn_polygon_uses_the_same_snapshot_as_a_layer(self):
        context = QgsCoordinateTransformContext()
        drawn = study_area_from_polygon(
            QgsGeometry.fromWkt(SQUARE), QgsCoordinateReferenceSystem("EPSG:31254"), context
        )
        self.assertEqual(drawn, self.validate(self.make_layer(SQUARE)))
        with self.assertRaises(StudyAreaError) as caught:
            study_area_from_polygon(
                QgsGeometry.fromWkt("POLYGON ((0 0, 100 100, 100 0, 0 100, 0 0))"),
                QgsCoordinateReferenceSystem("EPSG:31254"), context,
            )
        self.assertEqual(caught.exception.code, ErrorCode.INVALID_GEOMETRY)

    def test_radius_uses_metres_even_when_the_map_crs_is_geographic(self):
        context = QgsCoordinateTransformContext()
        source_crs = QgsCoordinateReferenceSystem("EPSG:4326")
        center = QgsPointXY(11.39, 47.26)
        area = study_area_from_radius(center, 100, source_crs, context)
        xmin, ymin, xmax, ymax = area.bounds
        self.assertEqual(area.crs_auth_id, "EPSG:31254")
        self.assertAlmostEqual(xmax - xmin, 200)
        self.assertAlmostEqual(ymax - ymin, 200)
        self.assertAlmostEqual(area.area_m2, pi * 100**2, delta=15)
        with self.assertRaises(StudyAreaError) as caught:
            study_area_from_radius(center, 2000, source_crs, context)
        self.assertEqual(caught.exception.code, ErrorCode.BOUNDS_TOO_LARGE)

    def test_multipart_snapshot_preserves_holes_and_drops_z(self):
        original = (
            "MULTIPOLYGON Z (((80000 236000 7, 80100 236000 7, 80100 236100 7, "
            "80000 236100 7, 80000 236000 7), (80020 236020 7, 80020 236040 7, "
            "80040 236040 7, 80040 236020 7, 80020 236020 7)), "
            "((80150 236000 7, 80200 236000 7, 80200 236050 7, 80150 236050 7, "
            "80150 236000 7)))"
        )
        layer = self.make_layer(original, geometry_type="MultiPolygonZ")
        study_area = self.validate(layer)
        geometry = QgsGeometry()
        geometry.fromWkb(study_area.geometry_wkb)

        self.assertEqual(study_area.area_m2, 10_000 - 400 + 2500)
        self.assertEqual(geometry.wkbType(), Qgis.WkbType.MultiPolygon)
        self.assertEqual(len(geometry.asMultiPolygon()), 2)
        self.assertEqual(len(geometry.asMultiPolygon()[0]), 2)
        self.assertEqual(
            layer.selectedFeatures()[0].geometry().asWkt(),
            QgsGeometry.fromWkt(original).asWkt(),
        )

    def test_selection_rejections_and_recovery(self):
        self.assert_rejection(None, ErrorCode.NO_LAYER)
        point_layer = QgsVectorLayer("Point?crs=EPSG:31254", "Point", "memory")
        self.assert_rejection(point_layer, ErrorCode.INVALID_LAYER)
        layer = self.make_layer(SQUARE, SQUARE)
        self.assert_rejection(layer, ErrorCode.MULTIPLE_SELECTION)
        first_id = next(iter(layer.selectedFeatureIds()))
        layer.removeSelection()
        self.assert_rejection(layer, ErrorCode.NO_SELECTION)
        layer.select(first_id)
        self.assertEqual(self.validate(layer).area_m2, 10_000)

    def test_selected_id_that_no_longer_exists_is_rejected(self):
        layer = self.make_layer(SQUARE)
        layer.selectByIds([9999])
        self.assert_rejection(layer, ErrorCode.FEATURE_UNAVAILABLE)

    def test_empty_invalid_and_unknown_crs(self):
        self.assert_rejection(self.make_layer(None), ErrorCode.EMPTY_GEOMETRY)
        self.assert_rejection(
            self.make_layer("POLYGON ((0 0, 100 100, 100 0, 0 100, 0 0))"),
            ErrorCode.INVALID_GEOMETRY,
        )
        layer = self.make_layer(SQUARE)
        layer.setCrs(QgsCoordinateReferenceSystem())
        self.assert_rejection(layer, ErrorCode.INVALID_CRS)

    def test_out_of_domain_coordinates_are_rejected(self):
        layer = self.make_layer(
            "POLYGON ((11 91, 12 91, 12 92, 11 92, 11 91))", crs="EPSG:4326"
        )
        self.assert_rejection(layer, ErrorCode.TRANSFORM_FAILED)

    def test_area_and_envelope_caps_are_independent(self):
        self.assert_rejection(
            self.make_layer("POLYGON ((0 0, 5000 0, 5000 5000, 0 5000, 0 0))"),
            ErrorCode.AREA_TOO_LARGE,
        )
        self.assert_rejection(
            self.make_layer(
                "POLYGON ((0 0, 5000 0, 5000 100, 100 100, 100 5000, 0 5000, 0 0))"
            ),
            ErrorCode.BOUNDS_TOO_LARGE,
        )
