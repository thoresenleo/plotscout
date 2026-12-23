# SPDX-License-Identifier: GPL-3.0-or-later
"""Sun data loading, shadows and sun hours from synthetic run files."""

import json
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    from osgeo import gdal, osr
except ModuleNotFoundError as error:
    if error.name != "osgeo":
        raise
    raise unittest.SkipTest("QGIS Python is required for raster tests") from error

import numpy as np

from plotscout.analysis.shadow import Horizon
from plotscout.analysis.sun import daylight
from plotscout.contracts import RunError, RunErrorCode
from plotscout.design.building import Design, rectangle
from plotscout.workflow.site import (
    HOURS_NODATA, SHADOW_NODATA, SunData, compute_impact, compute_shadow, compute_sun_hours,
    direct_sun, load_grid, load_site, load_skyline, locate, shadow_at, sun_steps,
)

# A point in central Innsbruck on the EPSG:31254 grid.
X, Y = 80_400.0, 236_600.0
SIZE, CELL = 501, 1.0


def write(path, values, step=CELL, x=X, y=Y, epsg=31254):
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(epsg)
    rows, columns = values.shape
    with gdal.GetDriverByName("GTiff").Create(
        str(path), columns, rows, 1, gdal.GDT_Float32
    ) as raster:
        raster.SetGeoTransform((x - columns * step / 2, step, 0, y + rows * step / 2, 0, -step))
        raster.SetSpatialRef(crs)
        band = raster.GetRasterBand(1)
        band.SetNoDataValue(-9999)
        band.WriteArray(values)


def sun_run(root: Path, *, mountain=0.0, block=20.0) -> SunData:
    """Flat ground at 600 m with a 20 by 20 m block in the middle."""
    ground = np.full((SIZE, SIZE), 600.0)
    surface = ground.copy()
    surface[240:261, 240:261] += block
    surface[0, 0] = -9999
    write(root / "sun_terrain.tif", ground)
    write(root / "sun_surface.tif", surface)
    far = np.full((501, 501), 600.0)
    if mountain:
        far[400, :] += mountain  # 3 km south of the centre
    write(root / "horizon.tif", far, step=20.0)
    return SunData.in_directory(root)


class SiteTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.data = sun_run(self.root)
        self.noon = datetime(2026, 12, 21, 11, 0, tzinfo=timezone.utc)

    def test_mountains_shorten_the_day_of_direct_sun(self):
        day = date(2026, 12, 21)
        location = locate(X, Y)
        sunrise, sunset = daylight(day, location.latitude, location.longitude)
        flat = Horizon(np.zeros(360))
        first, last, interrupted = direct_sun(flat, location, day)
        self.assertFalse(interrupted)
        self.assertLess(first - sunrise, timedelta(minutes=10))
        self.assertLess(sunset - last, timedelta(minutes=10))
        later, earlier, _ = direct_sun(Horizon(np.full(360, 10.0)), location, day)
        self.assertGreater(later, first + timedelta(minutes=60))
        self.assertLess(earlier, last - timedelta(minutes=60))
        # The winter sun stays below 20 degrees here.
        self.assertIsNone(direct_sun(Horizon(np.full(360, 30.0)), location, day))
        # A single peak due south hides the sun around noon only.
        angles = np.zeros(360)
        angles[170:191] = 40.0
        self.assertTrue(direct_sun(Horizon(angles), location, day)[2])

    def test_skyline_is_read_from_the_far_terrain(self):
        horizon, location = load_skyline(sun_run(self.root, mountain=1000.0))
        self.assertGreater(horizon.angle(180), 15)
        self.assertLess(horizon.angle(0), 1)
        self.assertAlmostEqual(location.latitude, 47.26, delta=0.03)

    def test_location_includes_the_meridian_convergence(self):
        location = locate(X, Y)
        self.assertAlmostEqual(location.latitude, 47.26, delta=0.03)
        self.assertAlmostEqual(location.longitude, 11.39, delta=0.03)
        # East of the 10 degree 20 minute meridian, true north points west of grid north.
        expected = -(location.longitude - (10 + 20 / 60)) * np.sin(np.radians(location.latitude))
        self.assertAlmostEqual(location.north_bearing, expected, delta=0.02)
        self.assertAlmostEqual(location.grid_azimuth(0), (location.north_bearing) % 360)

    def test_winter_noon_shadow_of_the_block_points_north(self):
        site = load_site(self.data)
        shadow = shadow_at(site, self.noon)
        self.assertEqual(shadow.cells[200, 250], 1, "40 m north of the block is shaded")
        self.assertEqual(shadow.cells[300, 250], 0, "South of the block is sunny")
        self.assertEqual(shadow.cells[250, 250], 0, "The roof is sunny")
        self.assertEqual(shadow.cells[0, 0], SHADOW_NODATA)
        self.assertFalse(shadow.below_horizon)
        self.assertFalse(shadow.behind_mountains)
        # 20 m at 19.3 degrees reach about 57 m beyond the block.
        length = int((shadow.cells[:240, 250] == 1).sum())
        self.assertAlmostEqual(length, 57, delta=3)

    def test_night_and_mountains_shade_everything(self):
        night = shadow_at(load_site(self.data), datetime(2026, 12, 21, 23, tzinfo=timezone.utc))
        self.assertTrue(night.below_horizon)
        self.assertEqual(night.cells[300, 250], 1)
        with TemporaryDirectory() as directory:
            behind = load_site(sun_run(Path(directory), mountain=1500.0))
            shadow = shadow_at(behind, self.noon)
        self.assertTrue(shadow.behind_mountains)
        self.assertEqual(shadow.cells[300, 250], 1)

    def test_sun_hours_fall_behind_the_block_and_behind_mountains(self):
        steps = sun_steps(load_site(self.data), date(2026, 12, 21), 10)
        daylight = sum(step.hours for step in steps)
        result = compute_sun_hours(
            self.data, self.root / "out", date(2026, 12, 21), 10, lambda: False, lambda _: None
        )
        with gdal.Open(str(result.raster)) as raster:
            hours = raster.ReadAsArray()
            self.assertEqual(raster.GetRasterBand(1).GetNoDataValue(), HOURS_NODATA)
            self.assertIn("Land Tirol", raster.GetMetadataItem("ATTRIBUTION"))
            # 100 m of surroundings are cut from every edge.
            self.assertEqual(hours.shape, (301, 301))
            self.assertAlmostEqual(raster.GetGeoTransform()[0], X - SIZE / 2 + 100)
        self.assertAlmostEqual(float(hours[280, 150]), daylight, delta=0.05)
        self.assertLess(float(hours[130, 150]), daylight - 2)
        self.assertAlmostEqual(result.maximum_hours, daylight, delta=0.05)
        self.assertTrue(result.skyline)
        provenance = json.loads((result.directory / "sun.json").read_text("utf-8"))
        self.assertEqual(provenance["date"], "2026-12-21")
        self.assertTrue(provenance["mountain_skyline"])
        with TemporaryDirectory() as directory:
            low = compute_sun_hours(
                sun_run(Path(directory), mountain=900.0), self.root / "out",
                date(2026, 12, 21), 10, lambda: False, lambda _: None,
            )
        self.assertLess(low.maximum_hours, daylight - 1)

    def test_shadow_run_writes_a_dated_file_and_never_reuses_a_folder(self):
        results = [
            compute_shadow(self.data, self.root / "out", self.noon, lambda: False, lambda _: None)
            for _ in range(2)
        ]
        self.assertEqual(results[0].raster.name, "shadow_2026-12-21_1200.tif")
        self.assertNotEqual(results[0].directory, results[1].directory)
        self.assertGreater(results[0].share_shaded, 0)

    def test_cancel_leaves_no_result(self):
        out = self.root / "out"
        self.assertIsNone(compute_sun_hours(
            self.data, out, date(2026, 6, 21), 10, lambda: True, lambda _: None
        ))
        self.assertIsNone(compute_shadow(
            self.data, out, self.noon, lambda: True, lambda _: None
        ))
        self.assertFalse(out.exists())

    def test_without_a_skyline_file_the_result_says_so(self):
        (self.root / "horizon.tif").unlink()
        data = SunData.in_directory(self.root)
        self.assertIsNone(data.horizon)
        self.assertIsNone(load_site(data).horizon)

    def test_missing_and_unsuitable_files_are_reported(self):
        self.assertIsNone(SunData.in_directory(self.root / "nothing"))
        with self.assertRaises(RunError) as caught:
            load_grid(self.root / "nothing.tif")
        self.assertEqual(caught.exception.code, RunErrorCode.MISSING_DATA)
        (self.root / "broken.tif").write_bytes(b"not a raster")
        write(self.root / "utm.tif", np.zeros((5, 5)), epsg=32632)
        write(self.root / "other.tif", np.zeros((5, 5)))
        for name in ("broken.tif", "utm.tif"):
            with self.assertRaises(RunError) as caught:
                load_grid(self.root / name)
            self.assertEqual(caught.exception.code, RunErrorCode.INVALID_RASTER, name)
        with self.assertRaises(RunError):
            load_site(SunData(self.root / "other.tif", self.data.surface, None))
        write(self.root / "empty.tif", np.full((SIZE, SIZE), -9999.0))
        with self.assertRaises(RunError) as caught:
            load_site(SunData(self.data.terrain, self.root / "empty.tif", None))
        self.assertEqual(caught.exception.code, RunErrorCode.NO_COVERAGE)

    def test_output_folder_that_is_a_file_is_reported(self):
        (self.root / "file").write_text("x")
        with self.assertRaises(RunError) as caught:
            compute_shadow(
                self.data, self.root / "file", self.noon, lambda: False, lambda _: None
            )
        self.assertEqual(caught.exception.code, RunErrorCode.OUTPUT)


class ImpactTest(unittest.TestCase):
    """A 12 m block south of one neighbour and far from another, in December."""

    NEIGHBOURS = [
        list(rectangle(X, Y + 18, 10, 8)),     # just north of the design
        list(rectangle(X - 90, Y - 90, 10, 8)),  # far to the south west
        list(rectangle(X, Y, 6, 6)),           # inside the footprint: replaced
    ]

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.data = sun_run(self.root, block=0)
        self.design = Design(rectangle(X, Y, 14, 10), floors=4, floor_height_m=3.0)
        self.noon = datetime(2026, 12, 21, 11, 0, tzinfo=timezone.utc)

    def impact(self, design=None, neighbours=NEIGHBOURS, **kwargs):
        return compute_impact(
            self.data, design or self.design, neighbours, self.root / "out",
            date(2026, 12, 21), self.noon, 10,
            kwargs.get("canceled", lambda: False), lambda _: None,
        )

    def test_reports_lost_sun_new_shadow_and_the_affected_neighbour(self):
        result = self.impact()
        self.assertEqual(result.figures.ground_level_m, 600)
        self.assertAlmostEqual(result.figures.footprint_m2, 140)
        self.assertGreater(result.lost_area_m2, 200)
        self.assertGreater(result.worst_loss_h, 3)
        # 12 m at 19 degrees: a shadow about 34 m long and 14 m wide at noon.
        self.assertAlmostEqual(result.new_shadow_m2, 14 * 34, delta=120)
        self.assertEqual((result.neighbours, result.neighbours_affected), (2, 1))
        self.assertGreater(result.neighbour_worst_h, 3)
        with gdal.Open(str(result.loss)) as raster:
            loss = raster.ReadAsArray()
            self.assertEqual(raster.GetRasterBand(1).GetNoDataValue(), HOURS_NODATA)
        self.assertEqual(loss[150, 150], HOURS_NODATA, "Under the design")
        self.assertGreater(loss[135, 150], 3, "North of the design")
        self.assertEqual(loss[180, 150], 0, "South of the design")
        with gdal.Open(str(result.new_shadow)) as raster:
            new = raster.ReadAsArray()
        self.assertEqual((new[130, 150], new[180, 150], new[150, 150]), (1, 0, 0))
        report = json.loads((result.directory / "design.json").read_text("utf-8"))
        self.assertEqual(report["design"]["floors"], 4)
        self.assertEqual(report["neighbouring_buildings_affected"], 1)
        self.assertEqual(report["figures"]["excavation_m3"], 42.0)

    def test_without_a_buildings_layer_neighbours_are_unknown(self):
        result = self.impact(neighbours=None)
        self.assertIsNone(result.neighbours)
        self.assertIsNone(result.neighbour_worst_h)

    def test_design_outside_the_sun_data_is_refused(self):
        for centre in ((X + 500, Y), (X + 230, Y)):
            with self.assertRaises(RunError) as caught:
                self.impact(Design(rectangle(*centre, 10, 10)))
            self.assertEqual(caught.exception.code, RunErrorCode.OUTSIDE_DATA)
        self.assertFalse((self.root / "out").exists())

    def test_cancel_writes_nothing(self):
        self.assertIsNone(self.impact(canceled=lambda: True))
        self.assertFalse((self.root / "out").exists())


if __name__ == "__main__":
    unittest.main()
