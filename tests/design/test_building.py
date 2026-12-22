# SPDX-License-Identifier: GPL-3.0-or-later
"""Figures, roofs, meshes and earthwork of the design building."""

import unittest
from collections import Counter
from dataclasses import replace
from math import tan, radians

try:
    import numpy as np
    from osgeo import ogr  # noqa: F401
except ModuleNotFoundError as error:
    raise unittest.SkipTest("QGIS Python is required for design tests") from error

from plotscout.design.building import (
    GABLE, Design, DesignError, Shape, basement_mesh, building_mesh, burn_in, clean_ring,
    figures, mean_terrain, rectangle, ridge_bearing, ridge_of, roof_faces, shape_of,
    signed_area, triangulate, validate,
)

X, Y = 80_400.0, 236_600.0
L_SHAPE = clean_ring([
    (X, Y), (X + 20, Y), (X + 20, Y + 8), (X + 8, Y + 8), (X + 8, Y + 16), (X, Y + 16),
])
# A U with the opening to the north: the ridge crosses the outline four times
# when it runs north to south.
U_SHAPE = clean_ring([
    (X, Y), (X + 18, Y), (X + 18, Y + 12), (X + 12, Y + 12), (X + 12, Y + 4),
    (X + 6, Y + 4), (X + 6, Y + 12), (X, Y + 12),
])


def house(**changes) -> Design:
    values = {"footprint": rectangle(X, Y, 12, 8), "floors": 2, "floor_height_m": 3.0,
              "ground_level_m": 600.0} | changes
    return Design(**values)


def flat_terrain(level=600.0, step=1.0, size=60):
    heights = np.full((size, size), level)
    return heights, (X - size * step / 2, step, 0, Y + size * step / 2, 0, -step)


class FigureTest(unittest.TestCase):
    def test_flat_roof_areas_and_volumes(self):
        result = figures(house(basement_floors=1, basement_height_m=2.5, slab_m=0.3))
        self.assertAlmostEqual(result.footprint_m2, 96)
        self.assertAlmostEqual(result.floor_area_m2, 288)
        self.assertAlmostEqual(result.volume_above_m3, 96 * 6)
        self.assertAlmostEqual(result.volume_below_m3, 96 * 2.8)
        self.assertAlmostEqual(result.volume_m3, 96 * 8.8)
        self.assertEqual((result.eaves_height_m, result.top_height_m), (6, 6))
        self.assertIsNone(result.cut_m3)

    def test_gable_roof_on_a_rectangle_matches_the_prism_formula(self):
        for pitch in (15, 35, 45, 60):
            result = figures(house(roof=GABLE, pitch_deg=pitch))
            rise = 4 * tan(radians(pitch))
            self.assertAlmostEqual(result.top_height_m, 6 + rise, places=6)
            self.assertAlmostEqual(result.volume_above_m3, 96 * 6 + 0.5 * 8 * rise * 12, places=4)

    def test_ridge_follows_the_long_side_and_can_be_turned(self):
        for rotation in (0, 30, 90, 135):
            ring = rectangle(X, Y, 12, 8, rotation)
            ridge = ridge_of(ring)
            self.assertAlmostEqual(ridge.half_width, 4, places=6)
            self.assertAlmostEqual(ridge.half_length, 6, places=6)
            self.assertAlmostEqual(ridge_bearing(ridge), (90 - rotation) % 180, places=4)
            self.assertAlmostEqual(ridge_of(ring, across=True).half_width, 6, places=6)
        turned = figures(house(roof=GABLE, pitch_deg=45, ridge_across=True))
        self.assertAlmostEqual(turned.top_height_m, 12)

    def test_complex_footprints_keep_an_exact_volume(self):
        for ring in (L_SHAPE, U_SHAPE):
            for across in (False, True):
                design = house(footprint=ring, roof=GABLE, pitch_deg=40, ridge_across=across)
                shape = shape_of(design, 600)
                self.assertAlmostEqual(
                    sum(signed_area(face) for face in roof_faces(shape)), signed_area(ring),
                    places=4,
                )
                mesh = building_mesh(shape)
                self.assertAlmostEqual(
                    mesh.volume(), figures(design).volume_above_m3, delta=0.05
                )


class MeshTest(unittest.TestCase):
    def assert_closed(self, mesh):
        """Every edge is used once in each direction."""
        edges = Counter()
        for face in mesh.faces:
            for start, end in zip(face, (*face[1:], face[0])):
                edges[(start, end)] += 1
        self.assertTrue(mesh.faces)
        for (start, end), count in edges.items():
            self.assertEqual((count, edges[(end, start)]), (1, 1), (start, end))

    def test_meshes_are_closed_and_face_outwards(self):
        for ring in (rectangle(X, Y, 12, 8, 17), L_SHAPE, U_SHAPE):
            for roof in ("flat", GABLE):
                for across in (False, True):
                    with self.subTest(corners=len(ring), roof=roof, across=across):
                        design = house(footprint=ring, roof=roof, ridge_across=across,
                                       basement_floors=2)
                        shape = shape_of(design, 600)
                        mesh = building_mesh(shape)
                        self.assert_closed(mesh)
                        self.assertGreater(mesh.volume(), 0)
                        below = basement_mesh(shape)
                        self.assert_closed(below)
                        self.assertAlmostEqual(
                            below.volume(), signed_area(ring) * (2 * 2.8 + 0.3), delta=0.05
                        )

    def test_no_basement_no_basement_mesh(self):
        self.assertIsNone(basement_mesh(shape_of(house(), 600)))

    def test_triangulation_uses_every_vertex_and_keeps_the_area(self):
        ring = clean_ring([(0, 0), (4, 0), (8, 0), (8, 4), (6, 4), (6, 2), (4, 2), (4, 4),
                           (2, 4), (0, 4), (0, 2)])
        triangles = triangulate(ring)
        self.assertEqual({index for tri in triangles for index in tri}, set(range(len(ring))))
        area = sum(signed_area([ring[i] for i in tri]) for tri in triangles)
        self.assertAlmostEqual(area, signed_area(ring))
        self.assertTrue(all(signed_area([ring[i] for i in tri]) > 0 for tri in triangles))


class SurfaceTest(unittest.TestCase):
    def test_burn_in_replaces_only_the_footprint(self):
        heights, transform = flat_terrain()
        heights[:] = 620  # an old, taller building everywhere
        design = house(roof=GABLE, pitch_deg=45)
        burned, covered = burn_in(shape_of(design, 600), heights, transform)
        self.assertAlmostEqual(covered.sum(), 96, delta=20)
        self.assertTrue((burned[~covered] == 620).all())
        self.assertGreater(burned[covered].min(), 605.9)
        self.assertLessEqual(burned[covered].max(), 610)
        self.assertGreater(burned[covered].max(), 609)

    def test_footprint_outside_the_grid_changes_nothing(self):
        heights, transform = flat_terrain()
        far = house(footprint=rectangle(X + 5000, Y, 10, 10))
        burned, covered = burn_in(shape_of(far, 600), heights, transform)
        self.assertFalse(covered.any())
        self.assertTrue((burned == heights).all())


class EarthworkTest(unittest.TestCase):
    def test_cut_on_level_ground_is_slab_and_basement(self):
        heights, transform = flat_terrain()
        result = figures(house(ground_level_m=None), heights, transform)
        self.assertEqual(result.ground_level_m, 600)
        self.assertAlmostEqual(result.cut_m3, 96 * 0.3, delta=0.2)
        self.assertAlmostEqual(result.fill_m3, 0, delta=0.01)
        deep = figures(house(basement_floors=1, basement_height_m=3), heights, transform)
        self.assertAlmostEqual(deep.cut_m3, 96 * 3.3, delta=1)

    def test_working_space_widens_the_pit(self):
        heights, transform = flat_terrain()
        wide = figures(house(basement_floors=1, working_space_m=1.0), heights, transform)
        # A 14 by 10 m pit with rounded corners.
        self.assertAlmostEqual(wide.cut_m3, (96 + 40 + 3.14) * 3.1, delta=6)

    def test_sloped_ground_needs_cut_and_fill(self):
        heights, transform = flat_terrain()
        columns = transform[0] + (np.arange(heights.shape[1]) + 0.5)
        heights[:] = 600 + 0.25 * (columns - X)  # rises 3 m across the house
        result = figures(house(ground_level_m=None, slab_m=0.0), heights, transform)
        self.assertEqual(result.ground_level_m, 600)
        # Each half: 6 m long, 8 m deep, mean depth 0.75 m.
        self.assertAlmostEqual(result.cut_m3, 36, delta=0.5)
        self.assertAlmostEqual(result.fill_m3, 36, delta=0.5)

    def test_missing_terrain_gives_no_earthwork(self):
        heights, transform = flat_terrain()
        heights[:, :30] = np.nan
        design = house(ground_level_m=None)
        self.assertIsNone(mean_terrain(design, heights, transform))
        result = figures(design, heights, transform)
        self.assertIsNone(result.cut_m3)
        self.assertIsNone(result.ground_level_m)
        self.assertIsNone(figures(house(footprint=rectangle(X + 900, Y, 5, 5)),
                                  heights, transform).cut_m3)


class ValidationTest(unittest.TestCase):
    def assert_code(self, code, **changes):
        with self.assertRaises(DesignError) as caught:
            validate(house(**changes))
        self.assertEqual(caught.exception.code, code)

    def test_rejects_unusable_input(self):
        self.assert_code("footprint_points", footprint=((X, Y), (X + 1, Y)))
        self.assert_code("footprint_points", footprint=((X, Y), (X + 1, Y), (float("nan"), Y)))
        self.assert_code("footprint_crosses",
                         footprint=((X, Y), (X + 9, Y + 9), (X + 9, Y), (X, Y + 9)))
        self.assert_code("footprint_size", footprint=rectangle(X, Y, 0.5, 0.5))
        self.assert_code("footprint_size", footprint=rectangle(X, Y, 400, 400))
        self.assert_code("floors", floors=0)
        self.assert_code("floor_height", floor_height_m=1.0)
        self.assert_code("pitch", roof=GABLE, pitch_deg=80)
        self.assert_code("basement", basement_floors=9)
        self.assert_code("working_space", working_space_m=10)
        self.assert_code("roof", roof="dome")
        self.assert_code("ground_level", ground_level_m=90_000)

    def test_ring_cleaning(self):
        clockwise = [(0, 0), (0, 2), (2, 2), (2, 2), (2, 0), (0, 0)]
        ring = clean_ring(clockwise)
        self.assertEqual(len(ring), 4)
        self.assertEqual(signed_area(ring), 4)

    def test_stored_design_round_trip(self):
        design = house(roof=GABLE, basement_floors=1, ground_level_m=None)
        self.assertEqual(Design.from_dict(design.as_dict()), design)
        for broken in ({}, {"footprint": [[0, 0]]}, design.as_dict() | {"unknown": 1}):
            with self.assertRaises(DesignError):
                Design.from_dict(broken)


if __name__ == "__main__":
    unittest.main()
