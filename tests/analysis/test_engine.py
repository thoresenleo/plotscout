# SPDX-License-Identifier: GPL-3.0-or-later
"""Reference datasets with analytically known geometry and elevation."""

import importlib.util
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest import mock

if importlib.util.find_spec("qgis") is None:
    raise unittest.SkipTest("The analysis references require the QGIS 3.44 Python runtime.")

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import (
    Qgis,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCoordinateTransformContext,
    QgsGeometry,
    QgsRasterLayer,
    QgsVectorLayer,
)
from qgis.testing import start_app

from plotscout.analysis.geometry import measure
from plotscout.analysis.model import AnalysisError, GeometryInput, RasterSource, VectorSource
from plotscout.analysis.raster import (
    analyze_aspect,
    analyze_slope,
    analyze_terrain,
    generate_contours,
)
from plotscout.analysis.vector import clip_vector, generate_schwarzplan

CRS = "EPSG:32632"
X = 600_000
Y = 5_200_000
CELL = 10
SOURCE_METADATA = (("license", "fixture"), ("attribution", "synthetic"))


def setUpModule() -> None:
    global APP
    gdal.UseExceptions()
    ogr.UseExceptions()
    osr.UseExceptions()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    APP = start_app()


def snapshot(wkt: str, crs: str = CRS) -> GeometryInput:
    return GeometryInput(bytes(QgsGeometry.fromWkt(wkt).asWkb()), crs)


def box(x0: float, y0: float, x1: float, y1: float) -> str:
    return f"({x0} {y0}, {x1} {y0}, {x1} {y1}, {x0} {y1}, {x0} {y0})"


def rectangle(x0: float, y0: float, x1: float, y1: float, crs: str = CRS) -> GeometryInput:
    return snapshot(f"POLYGON ({box(x0, y0, x1, y1)})", crs)


class EngineReferenceTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.context = QgsCoordinateTransformContext()

    def dem(
        self,
        values: np.ndarray,
        *,
        unit: str = "m",
        crs: str = CRS,
        invalid_cell: tuple[int, int] | None = None,
    ) -> RasterSource:
        path = self.directory / "dem.tif"
        srs = osr.SpatialReference()
        srs.SetFromUserInput(crs)
        with gdal.GetDriverByName("GTiff").Create(
            str(path), values.shape[1], values.shape[0], 1, gdal.GDT_Float64
        ) as dataset:
            dataset.SetProjection(srs.ExportToWkt())
            dataset.SetGeoTransform((X, CELL, 0, Y, 0, -CELL))
            band = dataset.GetRasterBand(1)
            band.SetUnitType(unit)
            band.SetNoDataValue(-32768)
            band.WriteArray(values)
            if invalid_cell is not None:
                dataset.CreateMaskBand(gdal.GMF_PER_DATASET)
                mask = np.full(values.shape, 255, dtype=np.uint8)
                mask[invalid_cell] = 0
                band.GetMaskBand().WriteArray(mask)
        return RasterSource(path, metadata=SOURCE_METADATA)

    def vectors(self, geometry_type: int, wkts: list[str], crs: str = CRS) -> VectorSource:
        path = self.directory / "source.gpkg"
        srs = osr.SpatialReference()
        srs.SetFromUserInput(crs)
        with ogr.GetDriverByName("GPKG").CreateDataSource(str(path)) as dataset:
            layer = dataset.CreateLayer(
                "input", srs, geometry_type, options=["FID=source_id", "GEOMETRY_NAME=shape"]
            )
            layer.CreateField(ogr.FieldDefn("tag", ogr.OFTString))
            layer.CreateField(ogr.FieldDefn("floors", ogr.OFTInteger))
            for index, wkt in enumerate(wkts):
                feature = ogr.Feature(layer.GetLayerDefn())
                feature.SetField("tag", f"feature-{index}")
                feature.SetFieldNull("floors")
                feature.SetFID(10 + index)
                feature.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
                layer.CreateFeature(feature)
        return VectorSource(path, "input", SOURCE_METADATA)

    def run_raster(self, operation, source, aoi, name="result.tif", **parameters):
        return operation(
            source, aoi, self.directory / name, context=self.context, **parameters
        )

    def assert_error(self, code, function, *args, **kwargs):
        with self.assertRaises(AnalysisError) as raised:
            function(*args, **kwargs)
        self.assertEqual(raised.exception.code, code)

    def test_terrain_grid_holes_nonfinite_and_summary(self) -> None:
        values = np.arange(49, dtype=np.float64).reshape((7, 7))
        values[2, 2] = -32768
        values[2, 3] = np.inf
        source = self.dem(values, invalid_cell=(2, 4))
        aoi = snapshot(f"POLYGON ({box(X+10, Y-60, X+60, Y-10)},"
                       f"{box(X+30, Y-40, X+40, Y-30)})")
        result = self.run_raster(analyze_terrain, source, aoi)
        expected = values[1:6, 1:6].copy()
        expected[1, 1:4] = np.nan
        expected[2, 2] = np.nan
        with gdal.Open(str(result.path)) as output:
            self.assertEqual(output.GetGeoTransform(), (X+10, 10, 0, Y-10, 0, -10))
            self.assertEqual(output.GetRasterBand(1).GetUnitType(), "m")
            self.assertTrue(math.isnan(output.GetRasterBand(1).GetNoDataValue()))
            np.testing.assert_array_equal(output.ReadAsArray(), expected)
        self.assertEqual(result.source_metadata, SOURCE_METADATA)
        self.assertEqual(result.resolution_m, CELL)
        self.assertTrue(QgsRasterLayer(str(result.path), "terrain").isValid())
        self.assertEqual(result.coverage.selected_cells, 24)
        self.assertEqual(result.coverage.valid_cells, 21)
        self.assertTrue(result.coverage.aoi_within_source_extent)
        self.assertEqual(result.elevations.minimum_m, np.nanmin(expected))
        self.assertEqual(result.elevations.maximum_m, np.nanmax(expected))
        self.assertAlmostEqual(result.elevations.mean_m, np.nanmean(expected))

    def test_plane_slope_and_aspect_keep_halo(self) -> None:
        # Elevation increases 10 m east and 5 m north per 10 m cell.
        rows, columns = np.indices((7, 7))
        source = self.dem((100 + 10 * columns - 5 * rows).astype(np.float64))
        aoi = rectangle(X+20, Y-50, X+50, Y-20)
        slope = self.run_raster(analyze_slope, source, aoi, "slope.tif")
        aspect = self.run_raster(analyze_aspect, source, aoi, "aspect.tif")
        for result, expected in (
            (slope, math.degrees(math.atan(math.hypot(1, 0.5)))),
            (aspect, math.degrees(math.atan2(-1, -0.5)) % 360),
        ):
            with gdal.Open(str(result.path)) as output:
                self.assertEqual(output.GetRasterBand(1).GetUnitType(), "degree")
                np.testing.assert_allclose(output.ReadAsArray(), expected, atol=1e-5)
                self.assertEqual(result.coverage.valid_cells, 9)

    def test_flat_aspect_and_missing_neighbourhood(self) -> None:
        flat = np.full((7, 7), 150.0)
        flat[3, 3] = -32768
        source = self.dem(flat)
        aoi = rectangle(X-10, Y-70, X+70, Y)
        slope = self.run_raster(analyze_slope, source, aoi, "slope.tif")
        aspect = self.run_raster(analyze_aspect, source, aoi, "aspect.tif")
        expected = np.full((7, 7), np.nan)
        expected[1:-1, 1:-1] = 0.0
        expected[2:5, 2:5] = np.nan
        with gdal.Open(str(slope.path)) as output:
            np.testing.assert_array_equal(output.ReadAsArray(), expected)
        self.assertFalse(slope.coverage.aoi_within_source_extent)
        self.assertEqual(slope.coverage.valid_cells, 16)
        with gdal.Open(str(aspect.path)) as output:
            self.assertTrue(np.isnan(output.ReadAsArray()).all())
        self.assertEqual(aspect.coverage.valid_cells, 0)

    def test_contour_elevations_and_analytic_clip_with_hole(self) -> None:
        values = np.tile(np.arange(7, dtype=np.float64), (7, 1)) * 10
        source = self.dem(values)
        exterior = box(X+12, Y-57, X+58, Y-12)
        hole = box(X+30, Y-40, X+40, Y-25)
        aoi = snapshot(f"POLYGON ({exterior}, {hole})")
        first = self.run_raster(
            generate_contours, source, aoi, "contours.gpkg", interval_m=20, base_m=10
        )
        self.assertEqual(first.feature_count, 3)
        layer = QgsVectorLayer(f"{first.path}|layername=contours", "reference", "ogr")
        self.assertTrue(layer.isValid())
        self.assertEqual(layer.featureCount(), 3)
        geometries = {}
        with ogr.Open(str(first.path)) as output:
            for feature in output.GetLayerByName(first.layer_name):
                elevation = feature["elevation_m"]
                geometry = feature.GetGeometryRef()
                xmin, xmax, ymin, ymax = geometry.GetEnvelope()
                self.assertAlmostEqual(xmin, X + 5 + elevation, places=4)
                self.assertAlmostEqual(xmax, xmin, places=4)
                self.assertAlmostEqual(ymin, Y-57)
                self.assertAlmostEqual(ymax, Y-12)
                geometries[elevation] = geometry.Length()
        self.assertEqual(geometries, {10.0: 45.0, 30.0: 30.0, 50.0: 45.0})

    def test_contour_honours_nodata(self) -> None:
        values = np.tile(np.arange(7, dtype=np.float64), (7, 1)) * 10
        values[2:5, 2:5] = -32768
        source = self.dem(values)
        aoi = rectangle(X, Y-70, X+70, Y)
        result = self.run_raster(generate_contours, source, aoi, "out.gpkg", interval_m=10)
        self.assertGreater(result.feature_count, 0)
        hole = ogr.CreateGeometryFromWkt(f"POLYGON ({box(X+21, Y-49, X+49, Y-21)})")
        with ogr.Open(str(result.path)) as output:
            for feature in output.GetLayerByName("contours"):
                self.assertFalse(feature.GetGeometryRef().Intersects(hole))

    def test_raster_rejects_units_geographic_crs_and_interval(self) -> None:
        values = np.ones((3, 3))
        aoi = rectangle(X, Y-30, X+30, Y)
        source = self.dem(values, unit="")
        self.assert_error("invalid_elevation_unit", self.run_raster, analyze_terrain, source, aoi)
        with_assumption = RasterSource(source.path, assume_metres=True)
        result = self.run_raster(analyze_terrain, with_assumption, aoi)
        self.assertIn(("vertical_unit_assumed", "true"), result.parameters)
        feet = self.dem(values, unit="ft")
        self.assert_error(
            "invalid_elevation_unit", self.run_raster, analyze_terrain,
            RasterSource(feet.path, assume_metres=True), aoi, "feet.tif",
        )
        geographic = self.dem(values, crs="EPSG:4326")
        self.assert_error(
            "invalid_dem_crs", self.run_raster, analyze_terrain, geographic, aoi, "geo.tif"
        )
        self.assert_error(
            "invalid_interval", self.run_raster, generate_contours, geographic, aoi,
            "contours.gpkg", interval_m=0,
        )

    def test_schwarzplan_multipolygon_hole_schema_and_empty_result(self) -> None:
        small = box(X+42, Y-48, X+48, Y-42)
        large = box(X-10, Y-40, X+40, Y)
        touches = box(X+50, Y-40, X+60, Y-30)
        source = self.vectors(
            ogr.wkbMultiPolygon, [f"MULTIPOLYGON (({large}), ({small}))",
                                  f"MULTIPOLYGON (({touches}))"]
        )
        aoi = snapshot(f"POLYGON ({box(X, Y-50, X+50, Y)},"
                       f"{box(X+10, Y-30, X+30, Y-10)})")
        result = generate_schwarzplan(
            source, aoi, self.directory / "schwarzplan.gpkg", context=self.context
        )
        self.assertEqual(result.feature_count, 1)
        self.assertEqual(result.source_metadata, SOURCE_METADATA)
        with ogr.Open(str(result.path)) as output:
            layer = output.GetLayerByName(result.layer_name)
            self.assertEqual(layer.GetFIDColumn(), "source_id")
            self.assertEqual(layer.GetGeometryColumn(), "shape")
            feature = layer.GetNextFeature()
            geometry = feature.GetGeometryRef()
            self.assertEqual(feature.GetFID(), 10)
            self.assertEqual(feature["tag"], "feature-0")
            self.assertIsNone(feature["floors"])
            self.assertEqual(geometry.GetGeometryCount(), 2)
            self.assertAlmostEqual(geometry.GetArea(), 40*40 + 6*6 - 20*20)
        empty = generate_schwarzplan(
            source, rectangle(X+100, Y-10, X+120, Y+10),
            self.directory / "empty.gpkg", context=self.context
        )
        self.assertEqual(empty.feature_count, 0)
        with ogr.Open(str(empty.path)) as output:
            self.assertEqual(output.GetLayerByName("schwarzplan").GetGeomType(), ogr.wkbMultiPolygon)

    def test_line_clip_reprojects_and_discards_point_touches(self) -> None:
        source = self.vectors(
            ogr.wkbLineString,
            [
                f"LINESTRING ({X-10} {Y-20}, {X+70} {Y-20})",
                f"LINESTRING ({X-10} {Y-40}, {X} {Y-40})",
            ],
        )
        native = snapshot(f"POLYGON ({box(X, Y-50, X+60, Y)},"
                          f"{box(X+20, Y-30, X+40, Y-10)})")
        geometry = QgsGeometry()
        geometry.fromWkb(native.geometry_wkb)
        transform = QgsCoordinateTransform(
            QgsCoordinateReferenceSystem(CRS), QgsCoordinateReferenceSystem("EPSG:4326"),
            self.context
        )
        self.assertEqual(geometry.transform(transform), Qgis.GeometryOperationResult.Success)
        result = clip_vector(
            source, GeometryInput(bytes(geometry.asWkb()), "EPSG:4326"),
            self.directory / "clip.gpkg", context=self.context,
        )
        self.assertEqual(result.feature_count, 1)
        with ogr.Open(str(result.path)) as output:
            layer = output.GetLayerByName("clipped")
            self.assertEqual(layer.GetSpatialRef().GetAuthorityCode(None), "32632")
            feature = layer.GetNextFeature()
            result_geometry = feature.GetGeometryRef()
            self.assertEqual(result_geometry.GetGeometryCount(), 2)
            self.assertAlmostEqual(result_geometry.Length(), 40, places=5)

    def test_clip_keeps_line_parts_of_mixed_intersection(self) -> None:
        source = self.vectors(
            ogr.wkbMultiLineString,
            [
                f"MULTILINESTRING (({X-10} {Y-20}, {X+50} {Y-20}),"
                f" ({X-10} {Y-40}, {X} {Y-40}))",
            ],
        )
        result = clip_vector(
            source, rectangle(X, Y-50, X+40, Y),
            self.directory / "mixed.gpkg", context=self.context,
        )
        self.assertEqual(result.feature_count, 1)
        with ogr.Open(str(result.path)) as output:
            feature = output.GetLayerByName("clipped").GetNextFeature()
            geometry = feature.GetGeometryRef()
            self.assertEqual(geometry.GetGeometryCount(), 1)
            self.assertAlmostEqual(geometry.Length(), 40)

    def test_points_on_boundary_are_retained(self) -> None:
        source = self.vectors(
            ogr.wkbPoint, [f"POINT ({X} {Y-10})", f"POINT ({X-10} {Y-10})"]
        )
        result = clip_vector(
            source, rectangle(X, Y-20, X+20, Y),
            self.directory / "points.gpkg", context=self.context,
        )
        self.assertEqual(result.feature_count, 1)
        with ogr.Open(str(result.path)) as output:
            feature = output.GetLayerByName("clipped").GetNextFeature()
            self.assertEqual(feature.GetFID(), 10)

    def test_measure_planar_us_survey_feet_and_ellipsoidal(self) -> None:
        polygon = snapshot(f"POLYGON ({box(X, Y, X+100, Y+200)},"
                           f"{box(X+10, Y+10, X+30, Y+40)})")
        dimensions = measure(polygon, context=self.context)
        self.assertEqual(dimensions.area_m2, 19400)
        self.assertEqual(dimensions.perimeter_m, 700)
        line = snapshot("LINESTRING (0 0, 300 400)", "EPSG:2263")
        self.assertAlmostEqual(measure(line, context=self.context).length_m, 500*1200/3937)
        equator = snapshot("LINESTRING (0 0, 1 0)", "EPSG:4326")
        self.assert_error("invalid_crs", measure, equator, context=self.context)
        ground = measure(equator, context=self.context, ellipsoid="EPSG:7030")
        self.assertAlmostEqual(ground.length_m, 111319.490793, places=5)

    def test_output_is_published_without_hard_link_support(self) -> None:
        aoi = rectangle(X, Y-70, X+70, Y)
        source = self.dem(np.ones((7, 7)))
        with (
            mock.patch("plotscout.analysis.model.os_name", "posix"),
            mock.patch("plotscout.analysis.model.link", side_effect=OSError("no hard links")),
        ):
            self.run_raster(analyze_terrain, source, aoi, "result.tif")
        self.assertTrue((self.directory / "result.tif").is_file())
        self.assertFalse(list(self.directory.glob(".plotscout-*")))

    def test_output_is_exclusive_and_cancellation_removes_stage(self) -> None:
        aoi = rectangle(X, Y-70, X+70, Y)
        source = self.dem(np.ones((7, 7)))
        occupied = self.directory / "occupied.tif"
        occupied.write_bytes(b"existing")
        self.assert_error(
            "output_exists", self.run_raster, analyze_terrain, source, aoi, occupied.name
        )
        self.assertEqual(occupied.read_bytes(), b"existing")

        checks = iter((False, False, True))
        self.assert_error(
            "analysis_cancelled", self.run_raster, analyze_terrain, source, aoi,
            cancelled=lambda: next(checks, True)
        )
        self.assertFalse((self.directory / "result.tif").exists())
        self.assertFalse(list(self.directory.glob(".plotscout-*")))
