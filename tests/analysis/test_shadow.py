# SPDX-License-Identifier: GPL-3.0-or-later
"""Shadows, sun hours and the distant horizon over synthetic height grids."""

import unittest
from math import atan, degrees, radians, tan

try:
    import numpy as np
except ModuleNotFoundError as error:
    raise unittest.SkipTest("NumPy (QGIS Python) is required") from error

from plotscout.analysis.shadow import (
    HORIZON_BINS, Horizon, SunStep, horizon_from_grid, shadow_mask, sun_hours,
)


def block(size=41, height=10.0):
    """Flat ground with one raised cell in the middle."""
    grid = np.zeros((size, size))
    grid[size // 2, size // 2] = height
    return grid


class ShadowMaskTest(unittest.TestCase):
    def test_flat_ground_has_no_shadow(self):
        for azimuth in (0, 37, 90, 180, 251):
            for elevation in (0.5, 10, 45, 89):
                self.assertFalse(shadow_mask(np.zeros((20, 30)), 1, azimuth, elevation).any())

    def test_shadow_points_away_from_the_sun(self):
        centre = 20
        # Sun azimuth and the (row, column) direction the shadow falls in.
        for azimuth, (row, column) in {
            180: (-1, 0), 0: (1, 0), 90: (0, -1), 270: (0, 1), 135: (-1, -1), 315: (1, 1),
        }.items():
            with self.subTest(azimuth=azimuth):
                shaded = shadow_mask(block(), 1, azimuth, 45)
                self.assertTrue(shaded[centre + row * 3, centre + column * 3])
                self.assertFalse(shaded[centre - row * 3, centre - column * 3])
                self.assertFalse(shaded[centre, centre], "The roof itself is sunlit")

    def test_shadow_length_follows_height_and_elevation(self):
        for elevation in (20, 30, 45, 60):
            for cell in (0.5, 1.0, 2.0):
                with self.subTest(elevation=elevation, cell=cell):
                    shaded = shadow_mask(block(201), cell, 180, elevation)
                    length = shaded[:100, 100].sum() * cell
                    self.assertAlmostEqual(
                        length, 10 / tan(radians(elevation)), delta=cell + 0.2
                    )

    def test_diagonal_shadow_has_the_same_metric_length(self):
        shaded = shadow_mask(block(101), 1, 135, 45)
        cells = sum(shaded[50 - k, 50 - k] for k in range(1, 40))
        self.assertAlmostEqual(cells * 2**0.5, 10, delta=1.5)

    def test_wall_shades_the_whole_strip_behind_it_up_to_the_grid_edge(self):
        grid = np.zeros((20, 10))
        grid[10, :] = 100
        shaded = shadow_mask(grid, 1, 180, 10)
        self.assertTrue(shaded[:10].all())
        self.assertFalse(shaded[10:].any())

    def test_sun_below_the_horizon_shades_everything(self):
        grid = np.zeros((4, 4))
        grid[0, 0] = np.nan
        shaded = shadow_mask(grid, 1, 90, -1)
        self.assertEqual(int(shaded.sum()), 15)

    def test_gaps_cast_no_shadow_and_stay_unshaded(self):
        grid = block()
        grid[20, 20] = np.nan
        grid[10, 10] = np.nan
        shaded = shadow_mask(grid, 1, 180, 30)
        self.assertFalse(shaded.any())
        self.assertFalse(shadow_mask(np.full((3, 3), np.nan), 1, 180, 30).any())

    def test_large_absolute_heights_keep_their_precision(self):
        shaded = shadow_mask(block(101) + 3000, 1, 180, 45)
        self.assertEqual(int(shaded[:50, 50].sum()), 9)

    def test_rejects_a_cell_size_of_zero(self):
        with self.assertRaises(ValueError):
            shadow_mask(block(), 0, 180, 45)


class SunHoursTest(unittest.TestCase):
    STEPS = (SunStep(90, 20, 2.0), SunStep(180, 40, 3.0), SunStep(270, 20, 2.0))

    def test_open_ground_collects_all_hours_and_shaded_ground_fewer(self):
        hours = sun_hours(block(), 1, self.STEPS)
        self.assertEqual(hours[0, 0], 7)
        self.assertEqual(hours[20, 20], 7)
        self.assertEqual(hours[17, 20], 4, "North of the block misses the noon sun")
        self.assertEqual(hours[20, 17], 5, "West of the block misses the morning sun")
        self.assertEqual(hours[23, 20], 7, "South of the block stays sunny")

    def test_gaps_stay_empty(self):
        grid = block()
        grid[0, 0] = np.nan
        self.assertTrue(np.isnan(sun_hours(grid, 1, self.STEPS)[0, 0]))

    def test_a_distant_skyline_removes_low_sun(self):
        angles = np.zeros(HORIZON_BINS)
        angles[HORIZON_BINS // 8:3 * HORIZON_BINS // 8] = 25  # 45 to 135 degrees
        hours = sun_hours(block(), 1, self.STEPS, Horizon(angles))
        self.assertEqual(hours[0, 0], 5)

    def test_night_steps_and_an_empty_day_give_zero(self):
        self.assertEqual(sun_hours(block(), 1, (SunStep(0, -5, 1),))[0, 0], 0)
        self.assertEqual(sun_hours(block(), 1, ())[0, 0], 0)

    def test_reports_progress_and_can_be_canceled(self):
        seen = []
        sun_hours(block(), 1, self.STEPS, progress=seen.append)
        self.assertEqual(seen[-1], 100)
        self.assertEqual(len(seen), 3)
        self.assertIsNone(sun_hours(block(), 1, self.STEPS, canceled=lambda: True))


class HorizonTest(unittest.TestCase):
    def ridge(self, distance, height, step=20, size=501):
        """Terrain with one east-west ridge south of the centre."""
        grid = np.zeros((size, size))
        middle = size // 2
        grid[middle + round(distance / step), :] = height
        half = size * step / 2
        return grid, (-half, step, 0, half, 0, -step)

    def test_angle_of_a_southern_ridge(self):
        grid, transform = self.ridge(2000, 500)
        horizon = horizon_from_grid(grid, transform, 0, 0, 0, 100)
        self.assertAlmostEqual(horizon.angle(180), degrees(atan(499.7 / 2000)), delta=0.2)
        self.assertEqual(horizon.angle(0), 0)
        self.assertTrue(horizon.hides(180, 10))
        self.assertFalse(horizon.hides(180, 20))

    def test_observer_height_and_curvature_lower_the_skyline(self):
        grid, transform = self.ridge(4000, 100)
        low = horizon_from_grid(grid, transform, 0, 0, 0, 100)
        high = horizon_from_grid(grid, transform, 0, 0, 50, 100)
        self.assertGreater(low.angle(180), high.angle(180))
        # Curvature and refraction take about 1.1 m off a ridge 4 km away.
        self.assertLess(low.angle(180), degrees(atan(100 / 4000)))

    def test_near_terrain_and_missing_data_are_ignored(self):
        grid, transform = self.ridge(200, 500)
        self.assertEqual(horizon_from_grid(grid, transform, 0, 0, 0, 400).angle(180), 0)
        self.assertEqual(
            horizon_from_grid(np.full_like(grid, np.nan), transform, 0, 0, 0, 100).angle(180), 0
        )

    def test_interpolates_between_bins_and_wraps_around_north(self):
        angles = np.zeros(HORIZON_BINS)
        angles[0] = 10
        horizon = Horizon(angles)
        self.assertAlmostEqual(horizon.angle(360), 10)
        self.assertAlmostEqual(horizon.angle(-0.25), 5)
        self.assertAlmostEqual(horizon.angle(0.25), 5)


if __name__ == "__main__":
    unittest.main()
