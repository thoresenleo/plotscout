# SPDX-License-Identifier: GPL-3.0-or-later
"""Write terrain, existing buildings and the design as one OBJ scene.

The file uses metres with Z up, one group per layer and one object per
building, so that CAD programs such as Rhino can keep them apart.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from math import ceil, floor, sqrt
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr

from ..contracts import RunError, RunErrorCode
from ..design.building import (
    Design, Mesh, basement_mesh, building_mesh, cells_inside, clean_ring, shape_of,
)
from .heights import GROUND_FIELD, HEIGHT_FIELD
from .mesh import grid_mesh

SCENE_FILENAME = "plotscout_scene.obj"
MATERIAL_FILENAME = "plotscout_scene.mtl"
# The terrain is thinned to at most this many vertices.
MAX_TERRAIN_VERTICES = 300_000
# Lower outlines are demolished, underground or not buildings.
MIN_HEIGHT_M = 1.0
# The local origin is a multiple of this.
ORIGIN_STEP_M = 100
CHUNK = 20_000

TERRAIN_GROUP = "Gelaende"
EXISTING_GROUP = "Bestand"
REPLACED_GROUP = "Bestand_unter_Entwurf"
DESIGN_GROUP = "Entwurf"
BASEMENT_GROUP = "Entwurf_Keller"
# Diffuse colours of the materials, which are named like the groups.
COLOURS = {
    TERRAIN_GROUP: (0.70, 0.69, 0.66),
    EXISTING_GROUP: (0.88, 0.88, 0.86),
    REPLACED_GROUP: (0.55, 0.55, 0.58),
    DESIGN_GROUP: (0.72, 0.28, 0.10),
    BASEMENT_GROUP: (0.45, 0.18, 0.07),
}

Ring = tuple[tuple[float, float], ...]


@dataclass(frozen=True, slots=True)
class Footprint:
    """One roof outline: the outer ring counterclockwise, then clockwise holes."""

    rings: tuple[Ring, ...]
    ground_m: float | None = None
    height_m: float | None = None


@dataclass(frozen=True, slots=True)
class SceneSummary:
    path: Path
    terrain_spacing_m: float
    existing: int
    replaced: int
    # Outlines without a usable height.
    skipped: int
    design: bool
    # Added to local coordinates to get EPSG:31254.
    origin: tuple[float, float]


def _rings(polygon: ogr.Geometry) -> tuple[Ring, ...]:
    rings = []
    for number in range(polygon.GetGeometryCount()):
        ring = clean_ring(point[:2] for point in polygon.GetGeometryRef(number).GetPoints())
        if len(ring) >= 3:
            rings.append(ring if number == 0 else ring[::-1])
        elif number == 0:
            return ()
    return tuple(rings)


def read_footprints(path: Path, layer_name: str | None = None) -> list[Footprint]:
    """Read roof outlines and, where present, their estimated heights."""
    footprints = []
    try:
        with gdal.ExceptionMgr(), ogr.ExceptionMgr():
            with gdal.OpenEx(str(path), gdal.OF_VECTOR) as source:
                layer = source.GetLayerByName(layer_name) if layer_name else source.GetLayer(0)
                fields = layer.GetLayerDefn()
                for feature in layer:
                    geometry = feature.GetGeometryRef()
                    if geometry is None or geometry.IsEmpty():
                        continue
                    values = [
                        feature.GetField(name)
                        if fields.GetFieldIndex(name) >= 0
                        and feature.IsFieldSetAndNotNull(name) else None
                        for name in (GROUND_FIELD, HEIGHT_FIELD)
                    ]
                    kind = ogr.GT_Flatten(geometry.GetGeometryType())
                    if kind == ogr.wkbPolygon:
                        polygons = [geometry]
                    elif kind == ogr.wkbMultiPolygon:
                        polygons = [
                            geometry.GetGeometryRef(number)
                            for number in range(geometry.GetGeometryCount())
                        ]
                    else:
                        continue
                    for polygon in polygons:
                        rings = _rings(polygon)
                        if rings:
                            footprints.append(Footprint(rings, *values))
    except (OSError, RuntimeError, AttributeError) as error:
        raise RunError(RunErrorCode.MISSING_DATA) from error
    return footprints


def _polygon(rings) -> ogr.Geometry:
    polygon = ogr.Geometry(ogr.wkbPolygon)
    for ring in rings:
        line = ogr.Geometry(ogr.wkbLinearRing)
        for x, y in (*ring, ring[0]):
            line.AddPoint_2D(x, y)
        polygon.AddGeometry(line)
    return polygon


def extrude(rings, bottom: float, top: float) -> Mesh | None:
    """A closed solid with a flat roof. None where the outline cannot be meshed."""
    points = [point for ring in rings for point in ring]
    count = len(points)
    index = {(round(x, 3), round(y, 3)): number for number, (x, y) in enumerate(points)}
    faces: list[tuple[int, ...]] = []
    try:
        with ogr.ExceptionMgr():
            triangles = _polygon(rings).ConstrainedDelaunayTriangulation()
        for number in range(triangles.GetGeometryCount()):
            corners = triangles.GetGeometryRef(number).GetGeometryRef(0).GetPoints()[:3]
            a, b, c = (index[round(p[0], 3), round(p[1], 3)] for p in corners)
            turn = (
                (points[b][0] - points[a][0]) * (points[c][1] - points[a][1])
                - (points[b][1] - points[a][1]) * (points[c][0] - points[a][0])
            )
            if turn < 0:
                b, c = c, b
            faces.append((a + count, b + count, c + count))
            faces.append((c, b, a))
    except (KeyError, RuntimeError, AttributeError):
        return None
    if not faces:
        return None
    start = 0
    for ring in rings:
        # The outer ring runs counterclockwise and holes clockwise, so the walls
        # of both face away from the solid.
        for offset in range(len(ring)):
            a, b = start + offset, start + (offset + 1) % len(ring)
            faces.append((a, b, b + count, a + count))
        start += len(ring)
    vertices = [(x, y, bottom) for x, y in points] + [(x, y, top) for x, y in points]
    return Mesh(vertices, faces)


def _levels(footprint: Footprint, terrain, surface, transform) -> tuple[float, float] | None:
    """Bottom and roof level of one outline, from the grids or its attributes."""
    if surface is not None:
        found = cells_inside(footprint.rings[0], transform, terrain.shape)
        if found is not None:
            window, mask, x, y = found
            for hole in footprint.rings[1:]:
                inner = cells_inside(hole, transform, terrain.shape)
                if inner is not None:
                    other = np.zeros(terrain.shape, dtype=bool)
                    other[inner[0]] = inner[1]
                    mask = mask & ~other[window]
            ground = terrain[window][mask]
            roof = surface[window][mask]
            known = np.isfinite(ground) & np.isfinite(roof)
            if known.any():
                bottom = float(ground[known].min())
                if float(np.median(roof[known] - ground[known])) < MIN_HEIGHT_M:
                    return None
                return bottom, float(np.median(roof[known]))
    if footprint.ground_m is None or footprint.height_m is None:
        return None
    if footprint.height_m < MIN_HEIGHT_M:
        return None
    return footprint.ground_m, footprint.ground_m + footprint.height_m


def _under_design(footprint: Footprint, outline: ogr.Geometry) -> bool:
    polygon = _polygon(footprint.rings)
    try:
        with ogr.ExceptionMgr():
            shared = polygon.Intersection(outline)
            return shared is not None and shared.GetArea() > polygon.GetArea() / 2
    except RuntimeError:
        return False


def _normal(points) -> tuple[float, float, float]:
    """Unit normal of a planar face, by Newell's method."""
    total = [0.0, 0.0, 0.0]
    for a, b in zip(points, (*points[1:], points[0])):
        for axis in range(3):
            u, v = (axis + 1) % 3, (axis + 2) % 3
            total[axis] += (a[u] - b[u]) * (a[v] + b[v])
    length = sqrt(sum(part * part for part in total))
    if not length:
        return 0.0, 0.0, 1.0
    return tuple(part / length for part in total)


class _Obj:
    """Append objects to an OBJ file. Vertex and normal numbers run through the whole file."""

    def __init__(self, target, origin, canceled) -> None:
        self.target = target
        self.origin = origin
        self.canceled = canceled
        self.written = 0
        self.normals = 0

    def add(self, group: str, name: str, vertices, faces, *, flat: bool = True) -> None:
        """Write one object. Flat faces get a normal each, so that edges stay crisp."""
        self.target.write(f"o {name}\ng {group}\nusemtl {group}\n")
        ox, oy = self.origin
        for start in range(0, len(vertices), CHUNK):
            if self.canceled():
                return
            self.target.write("".join(
                f"v {x - ox:.3f} {y - oy:.3f} {z:.3f}\n"
                for x, y, z in vertices[start:start + CHUNK]
            ))
        first = self.written + 1
        for start in range(0, len(faces), CHUNK):
            if self.canceled():
                return
            lines = []
            for face in faces[start:start + CHUNK]:
                suffix = ""
                if flat:
                    normal = _normal([vertices[int(corner)] for corner in face])
                    lines.append("vn {:.4f} {:.4f} {:.4f}\n".format(*normal))
                    self.normals += 1
                    suffix = f"//{self.normals}"
                corners = " ".join(f"{first + int(corner)}{suffix}" for corner in face)
                lines.append(f"f {corners}\n")
            self.target.write("".join(lines))
        self.written += len(vertices)


def _thinned(terrain: np.ndarray, transform) -> tuple[np.ndarray, np.ndarray, float]:
    left, step, _, top, _, _ = transform
    factor = max(1, ceil(sqrt(terrain.size / MAX_TERRAIN_VERTICES)))
    offset = factor // 2
    heights = terrain[offset::factor, offset::factor]
    vertices, faces = grid_mesh(
        heights, np.isfinite(heights),
        left + (offset + 0.5) * step, top - (offset + 0.5) * step, factor * step,
    )
    return vertices, faces, factor * step


def write_scene(
    directory: Path,
    terrain: np.ndarray,
    transform: tuple[float, ...],
    *,
    surface: np.ndarray | None = None,
    footprints: list[Footprint] | None = None,
    design: Design | None = None,
    ground_level_m: float | None = None,
    keep_coordinates: bool = False,
    credit: str,
    canceled: Callable[[], bool] = lambda: False,
    progress: Callable[[float], None] = lambda _percent: None,
) -> SceneSummary | None:
    """Write the OBJ, its materials and a description. None if canceled."""
    vertices, faces, spacing = _thinned(terrain, transform)
    if not len(faces):
        raise RunError(RunErrorCode.NO_COVERAGE)
    origin = (0.0, 0.0)
    if not keep_coordinates:
        left, step, _, top, _, _ = transform
        rows, columns = terrain.shape
        origin = (
            float(floor((left + columns * step / 2) / ORIGIN_STEP_M) * ORIGIN_STEP_M),
            float(floor((top - rows * step / 2) / ORIGIN_STEP_M) * ORIGIN_STEP_M),
        )
    path = directory / SCENE_FILENAME
    outline = None if design is None else _polygon((design.footprint,))
    existing = replaced = skipped = 0
    header = (
        "PlotScout 3D scene",
        "Units: metres. Z is up.",
        "CRS: MGI / Austria GK West (EPSG:31254), heights as in the elevation models.",
        f"Local origin: add X {origin[0]:.0f} and Y {origin[1]:.0f} to get EPSG:31254.",
        "Existing buildings are roof outlines extruded to an estimated height.",
        credit,
    )
    try:
        with path.open("w", encoding="utf-8", newline="\n") as target:
            target.write("".join(f"# {line}\n" for line in header))
            target.write(f"mtllib {MATERIAL_FILENAME}\n")
            obj = _Obj(target, origin, canceled)
            obj.add(TERRAIN_GROUP, TERRAIN_GROUP, vertices, faces, flat=False)
            progress(60)
            for footprint in footprints or ():
                if canceled():
                    return None
                levels = _levels(footprint, terrain, surface, transform)
                mesh = None if levels is None else extrude(footprint.rings, *levels)
                if mesh is None:
                    skipped += 1
                    continue
                if outline is not None and _under_design(footprint, outline):
                    replaced += 1
                    obj.add(REPLACED_GROUP, f"{REPLACED_GROUP}_{replaced:04d}",
                            mesh.vertices, mesh.faces)
                else:
                    existing += 1
                    obj.add(EXISTING_GROUP, f"{EXISTING_GROUP}_{existing:04d}",
                            mesh.vertices, mesh.faces)
            progress(85)
            if design is not None:
                shape = shape_of(design, ground_level_m)
                mesh = building_mesh(shape)
                obj.add(DESIGN_GROUP, DESIGN_GROUP, mesh.vertices, mesh.faces)
                basement = basement_mesh(shape)
                if basement is not None:
                    obj.add(BASEMENT_GROUP, BASEMENT_GROUP, basement.vertices, basement.faces)
        if canceled():
            return None
        (directory / MATERIAL_FILENAME).write_text(
            "".join(
                f"newmtl {name}\nKd {r:.3f} {g:.3f} {b:.3f}\n\n"
                for name, (r, g, b) in COLOURS.items()
            ),
            encoding="ascii", newline="\n",
        )
        (directory / "scene.json").write_text(json.dumps({
            "file": SCENE_FILENAME,
            "credit": credit,
            "units": "m",
            "up_axis": "Z",
            "horizontal_crs": "EPSG:31254",
            "local_origin": {"x": origin[0], "y": origin[1]},
            "terrain_vertex_spacing_m": spacing,
            "existing_buildings": existing,
            "existing_buildings_under_design": replaced,
            "outlines_without_height": skipped,
            "design": None if design is None else {
                **design.as_dict(), "ground_level_m": ground_level_m,
            },
        }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError as error:
        raise RunError(RunErrorCode.OUTPUT) from error
    progress(100)
    return SceneSummary(path, spacing, existing, replaced, skipped, design is not None, origin)
