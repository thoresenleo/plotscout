# SPDX-License-Identifier: GPL-3.0-or-later
"""3D scene export: closed solids, layers, origin and existing buildings."""

import json
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

try:
    from osgeo import gdal, ogr, osr
except ModuleNotFoundError as error:
    if error.name != "osgeo":
        raise
    raise unittest.SkipTest("QGIS Python is required for raster tests") from error

import numpy as np

from plotscout.contracts import RunError, RunErrorCode
from plotscout.design.building import GABLE, Design, Mesh, rectangle
from plotscout.outputs.scene import extrude, read_footprints
from plotscout.workflow.site import compute_scene

from .test_site import X, Y, sun_run


def square(x, y, size):
    return ((x, y), (x + size, y), (x + size, y + size), (x, y + size))


def open_edges(mesh: Mesh) -> int:
    """Edges of a closed solid are used once in each direction."""
    edges = Counter()
    for face in mesh.faces:
        for a, b in zip(face, (*face[1:], face[0])):
            edges[a, b] += 1
    return sum(1 for (a, b), count in edges.items() if count != 1 or edges[b, a] != 1)


def read_obj(path: Path):
    """Objects with their group, vertices and faces as local indices."""
    vertices, objects = [], {}
    name = group = None
    for line in path.read_text(encoding="utf-8").splitlines():
        kind, _, rest = line.partition(" ")
        if kind == "o":
            name = rest
        elif kind == "g":
            group = rest
            objects[name] = {"group": group, "faces": []}
        elif kind == "v":
            vertices.append(tuple(map(float, rest.split())))
        elif kind == "f":
            objects[name]["faces"].append(
                tuple(int(part.split("/")[0]) - 1 for part in rest.split()))
    return vertices, objects


def solid(vertices, faces) -> Mesh:
    used = sorted({corner for face in faces for corner in face})
    index = {old: new for new, old in enumerate(used)}
    return Mesh([vertices[i] for i in used],
                [tuple(index[corner] for corner in face) for face in faces])


def write_buildings(path: Path, outlines, heights=None):
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(31254)
    with ogr.GetDriverByName("GPKG").CreateDataSource(str(path)) as source:
        layer = source.CreateLayer("buildings", crs, ogr.wkbPolygon)
        if heights is not None:
            for name in ("ground_m", "height_m"):
                layer.CreateField(ogr.FieldDefn(name, ogr.OFTReal))
        for number, rings in enumerate(outlines):
            polygon = ogr.Geometry(ogr.wkbPolygon)
            for ring in rings:
                line = ogr.Geometry(ogr.wkbLinearRing)
                for x, y in (*ring, ring[0]):
                    line.AddPoint_2D(x, y)
                polygon.AddGeometry(line)
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetGeometry(polygon)
            if heights is not None and heights[number] is not None:
                feature.SetField("ground_m", heights[number][0])
                feature.SetField("height_m", heights[number][1])
            layer.CreateFeature(feature)


class ExtrusionTest(unittest.TestCase):
    def test_courtyard_building_is_closed_with_the_exact_volume(self):
        outer = square(0, 0, 10)
        hole = square(3, 3, 4)[::-1]
        mesh = extrude((outer, hole), 600.0, 606.0)
        self.assertEqual(open_edges(mesh), 0)
        self.assertAlmostEqual(mesh.volume(), (100 - 16) * 6, places=6)

    def test_concave_outline_at_large_coordinates(self):
        ring = tuple((X + x, Y + y) for x, y in
                     ((0, 0), (12, 0), (12, 5), (5, 5), (5, 11), (0, 11)))
        mesh = extrude((ring,), 600.0, 603.0)
        self.assertEqual(open_edges(mesh), 0)
        self.assertAlmostEqual(mesh.volume(), (12 * 5 + 5 * 6) * 3, places=4)


class SceneTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        # A 20 m high block stands on flat ground at 600 m in the middle.
        self.data = sun_run(self.root)
        self.block = square(X - 10, Y - 10, 21)
        self.buildings = self.root / "buildings.gpkg"
        write_buildings(self.buildings, [
            (self.block,),
            (square(X + 100, Y + 100, 10),),  # no height in the surface model
        ])

    def export(self, design=None, buildings=True, data=True, terrain=None, keep=False):
        return compute_scene(
            self.data if data else None, terrain,
            (self.buildings, "buildings") if buildings else None, design, self.root,
            keep, lambda: False, lambda _percent: None,
        )

    def test_groups_local_origin_and_closed_solids(self):
        design = Design(rectangle(X + 40, Y, 12, 8, 30), floors=2, roof=GABLE, pitch_deg=40,
                        basement_floors=1)
        summary = self.export(design)
        self.assertEqual((summary.existing, summary.replaced, summary.skipped), (1, 0, 1))
        self.assertEqual(summary.origin, (80_400.0, 236_600.0))
        vertices, objects = read_obj(summary.path)
        self.assertEqual(
            {entry["group"] for entry in objects.values()},
            {"Gelaende", "Bestand", "Entwurf", "Entwurf_Keller"},
        )
        for name, entry in objects.items():
            if name != "Gelaende":
                with self.subTest(name=name):
                    self.assertEqual(open_edges(solid(vertices, entry["faces"])), 0)
                    self.assertGreater(solid(vertices, entry["faces"]).volume(), 0)
        block = solid(vertices, objects["Bestand_0001"]["faces"])
        self.assertAlmostEqual(min(v[2] for v in block.vertices), 600, places=2)
        self.assertAlmostEqual(max(v[2] for v in block.vertices), 620, places=2)
        self.assertAlmostEqual(min(v[0] for v in block.vertices), -10, places=2)
        # Terrain is thinned to at most 300000 vertices and faces up.
        terrain = objects["Gelaende"]["faces"]
        self.assertLessEqual(len({i for face in terrain for i in face}), 300_000)
        a, b, c = (np.array(vertices[i]) for i in terrain[0])
        self.assertGreater(np.cross(b - a, c - a)[2], 0)
        text = summary.path.with_suffix(".mtl").read_text(encoding="ascii")
        self.assertIn("newmtl Entwurf\n", text)
        described = json.loads((summary.path.parent / "scene.json").read_text(encoding="utf-8"))
        self.assertEqual(described["local_origin"], {"x": 80_400.0, "y": 236_600.0})
        self.assertEqual(described["design"]["ground_level_m"], 600.0)

    def test_building_faces_have_flat_normals_and_the_terrain_none(self):
        summary = self.export(Design(rectangle(X + 40, Y, 12, 8, 30), floors=2))
        normals, faces, group = [], {}, None
        for line in summary.path.read_text(encoding="utf-8").splitlines():
            kind, _, rest = line.partition(" ")
            if kind == "g":
                group = rest
            elif kind == "vn":
                normals.append(tuple(map(float, rest.split())))
            elif kind == "f":
                faces.setdefault(group, []).append(
                    [part.split("/")[2:] for part in rest.split()])
        self.assertFalse(any(corner for face in faces.pop("Gelaende") for corner in face))
        used = [{int(corner[0]) for corner in face} for group in faces.values() for face in group]
        self.assertTrue(all(len(numbers) == 1 for numbers in used))
        self.assertEqual(sorted(numbers.pop() for numbers in used), list(range(1, len(normals) + 1)))
        # A flat roof building has walls, one level down and level up.
        self.assertEqual({round(normal[2], 3) for normal in normals}, {-1.0, 0.0, 1.0})
        for normal in normals:
            self.assertAlmostEqual(float(np.linalg.norm(normal)), 1.0, places=3)

    def test_building_under_the_design_is_kept_apart(self):
        summary = self.export(Design(rectangle(X, Y, 30, 30)))
        self.assertEqual((summary.existing, summary.replaced), (0, 1))
        _, objects = read_obj(summary.path)
        self.assertIn("Bestand_unter_Entwurf_0001", objects)

    def test_real_coordinates_on_request(self):
        summary = self.export(keep=True, buildings=False)
        self.assertEqual(summary.origin, (0.0, 0.0))
        vertices, _ = read_obj(summary.path)
        self.assertGreater(min(v[0] for v in vertices), X - 260)

    def test_study_area_terrain_and_stored_heights_without_sun_data(self):
        write_buildings(self.buildings, [(self.block,), (square(X + 100, Y + 100, 10),)],
                        heights=[(600.0, 7.5), None])
        summary = self.export(data=False, terrain=self.data.terrain)
        self.assertEqual((summary.existing, summary.skipped), (1, 1))
        vertices, objects = read_obj(summary.path)
        block = solid(vertices, objects["Bestand_0001"]["faces"])
        self.assertAlmostEqual(max(v[2] for v in block.vertices), 607.5, places=2)

    def test_missing_data_and_a_design_outside_are_reported(self):
        with self.assertRaises(RunError) as caught:
            self.export(data=False)
        self.assertEqual(caught.exception.code, RunErrorCode.MISSING_DATA)
        with self.assertRaises(RunError) as caught:
            self.export(Design(rectangle(X + 5000, Y, 10, 10)))
        self.assertEqual(caught.exception.code, RunErrorCode.OUTSIDE_DATA)

    def test_unreadable_buildings_file(self):
        with self.assertRaises(RunError) as caught:
            read_footprints(self.root / "nothing.gpkg")
        self.assertEqual(caught.exception.code, RunErrorCode.MISSING_DATA)


if __name__ == "__main__":
    unittest.main()
