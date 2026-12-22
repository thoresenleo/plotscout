# SPDX-License-Identifier: GPL-3.0-or-later
"""A simple building mass: footprint, floors and a flat or gable roof.

Coordinates are metres in EPSG:31254, heights metres above the vertical datum
of the elevation models. All figures are early design estimates.
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from math import atan2, cos, floor, hypot, isfinite, radians, sin, tan

import numpy as np
from osgeo import ogr

FLAT, GABLE = "flat", "gable"
# Accepted inputs. The dock offers exactly these ranges.
FLOORS = (1, 60)
FLOOR_HEIGHT_M = (2.0, 10.0)
PITCH_DEG = (1.0, 75.0)
BASEMENT_FLOORS = (0, 5)
SLAB_M = (0.0, 2.0)
WORKING_SPACE_M = (0.0, 3.0)
MIN_AREA_M2 = 1.0
MAX_AREA_M2 = 100_000.0
# Vertices closer than this are one point.
SNAP_M = 0.001
# Sample spacing for the excavation and the most samples taken.
SAMPLE_M = 0.25
MAX_SAMPLES = 400_000
# Share of the excavation area that needs known terrain.
MIN_TERRAIN_SHARE = 0.95

Point = tuple[float, float]
Vertex = tuple[float, float, float]


class DesignError(ValueError):
    """Rejected design input with a stable code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class Design:
    """Footprint ring without the closing point, counterclockwise."""

    footprint: tuple[Point, ...]
    floors: int = 2
    floor_height_m: float = 3.0
    roof: str = FLAT
    pitch_deg: float = 35.0
    # False: the ridge runs along the longer side of the footprint.
    ridge_across: bool = False
    basement_floors: int = 0
    basement_height_m: float = 2.8
    # Ground floor level. None takes the mean terrain under the footprint.
    ground_level_m: float | None = None
    slab_m: float = 0.3
    # Extra room around the footprint for the excavation pit.
    working_space_m: float = 0.0

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Design":
        try:
            values = dict(data)
            values["footprint"] = tuple((float(x), float(y)) for x, y in values["footprint"])
            design = cls(**values)
            validate(design)
        except (KeyError, TypeError, ValueError) as error:
            raise DesignError("stored_design") from error
        return design


def signed_area(ring) -> float:
    total = 0.0
    for (x1, y1), (x2, y2) in zip(ring, (*ring[1:], ring[0])):
        # Shifted to the first vertex, so large coordinates keep their precision.
        total += (x1 - ring[0][0]) * (y2 - ring[0][1]) - (x2 - ring[0][0]) * (y1 - ring[0][1])
    return total / 2


def clean_ring(points) -> tuple[Point, ...]:
    """Drop repeated points and the closing point and orient counterclockwise."""
    ring: list[Point] = []
    for x, y in points:
        point = (float(x), float(y))
        if not ring or hypot(point[0] - ring[-1][0], point[1] - ring[-1][1]) > SNAP_M:
            ring.append(point)
    if len(ring) > 1 and hypot(ring[0][0] - ring[-1][0], ring[0][1] - ring[-1][1]) <= SNAP_M:
        ring.pop()
    if len(ring) >= 3 and signed_area(ring) < 0:
        ring.reverse()
    return tuple(ring)


def _polygon(ring) -> ogr.Geometry:
    line = ogr.Geometry(ogr.wkbLinearRing)
    for x, y in (*ring, ring[0]):
        line.AddPoint_2D(x, y)
    polygon = ogr.Geometry(ogr.wkbPolygon)
    polygon.AddGeometry(line)
    return polygon


def validate(design: Design) -> None:
    ring = design.footprint
    if len(ring) < 3 or not all(isfinite(value) for point in ring for value in point):
        raise DesignError("footprint_points")
    if not _polygon(ring).IsValid():
        raise DesignError("footprint_crosses")
    if not MIN_AREA_M2 <= abs(signed_area(ring)) <= MAX_AREA_M2:
        raise DesignError("footprint_size")
    if signed_area(ring) < 0:
        raise DesignError("footprint_points")
    checks = (
        ("floors", design.floors, FLOORS),
        ("floor_height", design.floor_height_m, FLOOR_HEIGHT_M),
        ("basement", design.basement_floors, BASEMENT_FLOORS),
        ("basement_height", design.basement_height_m, FLOOR_HEIGHT_M),
        ("slab", design.slab_m, SLAB_M),
        ("working_space", design.working_space_m, WORKING_SPACE_M),
    )
    for name, value, (low, high) in checks:
        if not low <= value <= high:
            raise DesignError(name)
    if design.roof not in (FLAT, GABLE):
        raise DesignError("roof")
    if design.roof == GABLE and not PITCH_DEG[0] <= design.pitch_deg <= PITCH_DEG[1]:
        raise DesignError("pitch")
    if design.ground_level_m is not None and not -500 < design.ground_level_m < 5000:
        raise DesignError("ground_level")


def _hull(points) -> list[Point]:
    ordered = sorted(points)

    def half(sequence):
        chain: list[Point] = []
        for point in sequence:
            while len(chain) > 1 and (
                (chain[-1][0] - chain[-2][0]) * (point[1] - chain[-2][1])
                - (chain[-1][1] - chain[-2][1]) * (point[0] - chain[-2][0])
            ) <= 0:
                chain.pop()
            chain.append(point)
        return chain[:-1]

    return half(ordered) + half(reversed(ordered))


@dataclass(frozen=True, slots=True)
class Ridge:
    """Ridge line of a gable roof in the frame of the smallest bounding rectangle."""

    origin: Point
    # Unit vector along the ridge.
    along: Point
    half_width: float
    half_length: float

    def offset(self, x, y):
        """Distance to the ridge line, positive to its left. Works on arrays."""
        return (y - self.origin[1]) * self.along[0] - (x - self.origin[0]) * self.along[1]


def ridge_of(ring, across: bool = False) -> Ridge:
    base = ring[0]
    local = [(x - base[0], y - base[1]) for x, y in ring]
    hull = _hull(local)
    best = None
    for (x1, y1), (x2, y2) in zip(hull, hull[1:] + hull[:1]):
        length = hypot(x2 - x1, y2 - y1)
        if length <= SNAP_M:
            continue
        ux, uy = (x2 - x1) / length, (y2 - y1) / length
        us = [x * ux + y * uy for x, y in hull]
        vs = [y * ux - x * uy for x, y in hull]
        area = (max(us) - min(us)) * (max(vs) - min(vs))
        if best is None or area < best[0] - 1e-9:
            best = (area, ux, uy, min(us), max(us), min(vs), max(vs))
    _, ux, uy, u0, u1, v0, v1 = best
    if (u1 - u0 < v1 - v0) != across:
        ux, uy, u0, u1, v0, v1 = -uy, ux, v0, v1, -u1, -u0
    middle_u, middle_v = (u0 + u1) / 2, (v0 + v1) / 2
    origin = (
        base[0] + middle_u * ux - middle_v * uy,
        base[1] + middle_u * uy + middle_v * ux,
    )
    return Ridge(origin, (ux, uy), (v1 - v0) / 2, (u1 - u0) / 2)


@dataclass(frozen=True)
class Shape:
    """The roof surface of one design above a given ground floor level."""

    design: Design
    ground: float
    ridge: Ridge

    @property
    def eaves(self) -> float:
        return self.ground + self.design.floors * self.design.floor_height_m

    def roof_height(self, x, y):
        """Roof level above a point of the footprint. Works on arrays."""
        if self.design.roof == FLAT:
            return self.eaves + 0 * (x + y)
        rise = tan(radians(self.design.pitch_deg))
        return self.eaves + np.maximum(
            0.0, self.ridge.half_width - np.abs(self.ridge.offset(x, y))
        ) * rise

    @property
    def top(self) -> float:
        if self.design.roof == FLAT:
            return self.eaves
        return self.eaves + self.ridge.half_width * tan(radians(self.design.pitch_deg))


def shape_of(design: Design, ground: float) -> Shape:
    validate(design)
    return Shape(design, ground, ridge_of(design.footprint, design.ridge_across))


def roof_faces(shape: Shape) -> list[tuple[Point, ...]]:
    """Plane roof areas as counterclockwise rings."""
    ring = shape.design.footprint
    if shape.design.roof == FLAT:
        return [ring]
    ridge = shape.ridge
    (ox, oy), (ux, uy) = ridge.origin, ridge.along
    reach = 2 * (ridge.half_length + ridge.half_width) + 1
    faces = []
    for side in (1, -1):
        nx, ny = -uy * side, ux * side
        half_plane = _polygon(clean_ring([
            (ox - ux * reach, oy - uy * reach),
            (ox + ux * reach, oy + uy * reach),
            (ox + ux * reach + nx * reach, oy + uy * reach + ny * reach),
            (ox - ux * reach + nx * reach, oy - uy * reach + ny * reach),
        ]))
        piece = _polygon(ring).Intersection(half_plane)
        for part in _polygons(piece):
            outline = part.GetGeometryRef(0)
            face = clean_ring(
                outline.GetPoint_2D(index) for index in range(outline.GetPointCount())
            )
            if len(face) >= 3 and abs(signed_area(face)) > SNAP_M:
                faces.append(face)
    return faces


def _polygons(geometry: ogr.Geometry):
    kind = ogr.GT_Flatten(geometry.GetGeometryType())
    if kind == ogr.wkbPolygon:
        if not geometry.IsEmpty():
            yield geometry
    else:
        for index in range(geometry.GetGeometryCount()):
            yield from _polygons(geometry.GetGeometryRef(index))


def triangulate(ring) -> list[tuple[int, int, int]]:
    """Ear clipping of a simple counterclockwise ring. Uses every vertex."""
    base = ring[0]
    points = [(x - base[0], y - base[1]) for x, y in ring]

    def cross(a, b, c):
        return (
            (points[b][0] - points[a][0]) * (points[c][1] - points[a][1])
            - (points[b][1] - points[a][1]) * (points[c][0] - points[a][0])
        )

    remaining = list(range(len(points)))
    triangles = []
    while len(remaining) > 3:
        for position, b in enumerate(remaining):
            a = remaining[position - 1]
            c = remaining[(position + 1) % len(remaining)]
            if cross(a, b, c) <= 1e-9:
                continue
            # A vertex on an edge of the ear also blocks it.
            if any(
                cross(a, b, p) >= -1e-9 and cross(b, c, p) >= -1e-9 and cross(c, a, p) >= -1e-9
                for p in remaining if p not in (a, b, c)
            ):
                continue
            triangles.append((a, b, c))
            del remaining[position]
            break
        else:
            raise DesignError("footprint_crosses")
    if cross(*remaining) > 1e-9:
        triangles.append(tuple(remaining))
    return triangles


@dataclass(frozen=True)
class Mesh:
    vertices: list[Vertex]
    faces: list[tuple[int, ...]]

    def volume(self) -> float:
        """Enclosed volume of a closed mesh with outward faces."""
        if not self.faces:
            return 0.0
        base = np.array(self.vertices[0])
        points = np.array(self.vertices) - base
        total = 0.0
        for face in self.faces:
            for second, third in zip(face[1:-1], face[2:]):
                total += float(np.dot(points[face[0]], np.cross(points[second], points[third])))
        return total / 6


class _Builder:
    def __init__(self) -> None:
        self.vertices: list[Vertex] = []
        self._index: dict[tuple, int] = {}
        self.faces: list[tuple[int, ...]] = []

    def vertex(self, x: float, y: float, z: float) -> int:
        key = (round(x / SNAP_M), round(y / SNAP_M), round(z / SNAP_M))
        if key not in self._index:
            self._index[key] = len(self.vertices)
            self.vertices.append((x, y, z))
        return self._index[key]

    def face(self, corners) -> None:
        indices: list[int] = []
        for index in corners:
            if index not in indices:
                indices.append(index)
        if len(indices) >= 3:
            self.faces.append(tuple(indices))


def prism(shape: Shape, base: float, top: Callable[[float, float], float]) -> Mesh:
    """Closed solid from a level base to the given roof surface."""
    ring = shape.design.footprint
    faces = roof_faces(shape)
    # Wall segments break where the ridge crosses the outline.
    outline: list[Point] = []
    on_roof = [point for face in faces for point in face]
    for (x1, y1), (x2, y2) in zip(ring, (*ring[1:], ring[0])):
        outline.append((x1, y1))
        dx, dy = x2 - x1, y2 - y1
        length = hypot(dx, dy)
        between = {}
        for x, y in on_roof:
            share = ((x - x1) * dx + (y - y1) * dy) / length**2
            distance = abs((x - x1) * dy - (y - y1) * dx) / length
            if distance <= 2 * SNAP_M and SNAP_M < share * length < length - SNAP_M:
                between[round(share * length / (2 * SNAP_M))] = (share, (x, y))
        outline.extend(point for _, point in sorted(between.values()))

    builder = _Builder()
    for (x1, y1), (x2, y2) in zip(outline, outline[1:] + outline[:1]):
        builder.face((
            builder.vertex(x1, y1, base), builder.vertex(x2, y2, base),
            builder.vertex(x2, y2, float(top(x2, y2))),
            builder.vertex(x1, y1, float(top(x1, y1))),
        ))
    for triangle in triangulate(tuple(outline)):
        builder.face(tuple(builder.vertex(*outline[i], base) for i in reversed(triangle)))
    for face in faces:
        rim = clean_ring(face)
        for triangle in triangulate(rim):
            builder.face(tuple(
                builder.vertex(*rim[i], float(top(*rim[i]))) for i in triangle
            ))
    return Mesh(builder.vertices, builder.faces)


def building_mesh(shape: Shape) -> Mesh:
    """The mass above the ground floor level."""
    return prism(shape, shape.ground, shape.roof_height)


def basement_mesh(shape: Shape) -> Mesh | None:
    design = shape.design
    if not design.basement_floors:
        return None
    flat = Shape(replace(design, roof=FLAT), shape.ground, shape.ridge)
    bottom = shape.ground - design.basement_floors * design.basement_height_m - design.slab_m
    return prism(flat, bottom, lambda _x, _y: shape.ground)


def inside(ring, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Even-odd test for arrays of points."""
    result = np.zeros(np.broadcast(x, y).shape, dtype=bool)
    for (x1, y1), (x2, y2) in zip(ring, (*ring[1:], ring[0])):
        if y1 == y2:
            continue
        crosses = (y1 > y) != (y2 > y)
        result ^= crosses & (x < x1 + (y - y1) * (x2 - x1) / (y2 - y1))
    return result


def cells_inside(ring, transform, shape_: tuple[int, int]):
    """Row and column slices around the ring, a mask of its cells and their centres."""
    left, step, _, top, _, _ = transform
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    rows, columns = shape_
    c0, c1 = max(0, floor((min(xs) - left) / step)), min(columns, floor((max(xs) - left) / step) + 1)
    r0, r1 = max(0, floor((top - max(ys)) / step)), min(rows, floor((top - min(ys)) / step) + 1)
    if c1 <= c0 or r1 <= r0:
        return None
    x = left + (np.arange(c0, c1) + 0.5) * step
    y = top - (np.arange(r0, r1) + 0.5) * step
    x, y = np.meshgrid(x, y)
    return (slice(r0, r1), slice(c0, c1)), inside(ring, x, y), x, y


def burn_in(shape: Shape, surface: np.ndarray, transform) -> tuple[np.ndarray, np.ndarray]:
    """Replace the surface under the footprint by the design. Also return those cells."""
    result = surface.copy()
    covered = np.zeros(surface.shape, dtype=bool)
    found = cells_inside(shape.design.footprint, transform, surface.shape)
    if found is not None:
        window, mask, x, y = found
        roof = np.asarray(shape.roof_height(x, y), dtype=np.float64)
        part = result[window]
        part[mask] = roof[mask]
        covered[window] = mask
    return result, covered


def _bilinear(heights: np.ndarray, transform, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    left, step, _, top, _, _ = transform
    column = (x - left) / step - 0.5
    row = (top - y) / step - 0.5
    rows, columns = heights.shape
    total, weight = np.zeros(x.shape), np.zeros(x.shape)
    r0, c0 = np.floor(row).astype(np.int64), np.floor(column).astype(np.int64)
    for dr in (0, 1):
        for dc in (0, 1):
            r, c = r0 + dr, c0 + dc
            share = (1 - np.abs(row - r)) * (1 - np.abs(column - c))
            ok = (r >= 0) & (r < rows) & (c >= 0) & (c < columns)
            values = np.where(ok, heights[np.clip(r, 0, rows - 1), np.clip(c, 0, columns - 1)],
                              np.nan)
            ok = np.isfinite(values) & (share > 0)
            total[ok] += share[ok] * values[ok]
            weight[ok] += share[ok]
    return np.divide(total, weight, out=np.full(x.shape, np.nan), where=weight > 0.25)


def _pit(ring, margin: float) -> list[tuple[Point, ...]]:
    if margin <= 0:
        return [ring]
    widened = _polygon(ring).Buffer(margin, 8)
    return [
        clean_ring(
            part.GetGeometryRef(0).GetPoint_2D(i)
            for i in range(part.GetGeometryRef(0).GetPointCount())
        )
        for part in _polygons(widened)
    ]


def _terrain_samples(rings, heights, transform):
    """Terrain under a fine raster of sample points inside the rings."""
    area = sum(abs(signed_area(ring)) for ring in rings)
    spacing = max(SAMPLE_M, (area / MAX_SAMPLES) ** 0.5)
    xs = [p[0] for ring in rings for p in ring]
    ys = [p[1] for ring in rings for p in ring]
    x = np.arange(min(xs) + spacing / 2, max(xs), spacing)
    y = np.arange(min(ys) + spacing / 2, max(ys), spacing)
    if not x.size or not y.size:
        return area, np.empty(0)
    x, y = np.meshgrid(x, y)
    keep = np.zeros(x.shape, dtype=bool)
    for ring in rings:
        keep |= inside(ring, x, y)
    return area, _bilinear(heights, transform, x[keep], y[keep])


def mean_terrain(design: Design, heights: np.ndarray, transform) -> float | None:
    """Mean terrain level under the footprint, or None with too many gaps."""
    _, samples = _terrain_samples([design.footprint], heights, transform)
    known = samples[np.isfinite(samples)]
    if not samples.size or known.size < MIN_TERRAIN_SHARE * samples.size:
        return None
    return round(float(known.mean()), 2)


@dataclass(frozen=True, slots=True)
class Figures:
    footprint_m2: float
    floor_area_m2: float
    volume_above_m3: float
    volume_below_m3: float
    ground_level_m: float | None
    # Heights above the ground floor level.
    eaves_height_m: float
    top_height_m: float
    # Earth to remove and to bring in. None without terrain data.
    cut_m3: float | None
    fill_m3: float | None

    @property
    def volume_m3(self) -> float:
        return self.volume_above_m3 + self.volume_below_m3


def figures(design: Design, heights: np.ndarray | None = None, transform=None) -> Figures:
    """Areas, volumes and earthwork. Terrain is optional."""
    validate(design)
    level = design.ground_level_m
    if level is None and heights is not None:
        level = mean_terrain(design, heights, transform)
    shape = shape_of(design, level if level is not None else 0.0)
    area = signed_area(design.footprint)
    above = 0.0
    for face in roof_faces(shape):
        # The volume under a plane equals area times the height at the centroid.
        centre = _polygon(face).Centroid()
        above += abs(signed_area(face)) * float(
            shape.roof_height(centre.GetX(), centre.GetY()) - shape.ground
        )
    depth = design.basement_floors * design.basement_height_m + design.slab_m

    cut = fill = None
    if heights is not None and level is not None:
        pit_area, samples = _terrain_samples(
            _pit(design.footprint, design.working_space_m), heights, transform
        )
        known = samples[np.isfinite(samples)]
        if samples.size and known.size >= MIN_TERRAIN_SHARE * samples.size:
            bottom = level - depth
            share = pit_area / known.size
            cut = float(np.maximum(known - bottom, 0).sum() * share)
            fill = float(np.maximum(bottom - known, 0).sum() * share)

    return Figures(
        footprint_m2=area,
        floor_area_m2=area * (design.floors + design.basement_floors),
        volume_above_m3=above,
        volume_below_m3=area * depth,
        ground_level_m=level,
        eaves_height_m=shape.eaves - shape.ground,
        top_height_m=shape.top - shape.ground,
        cut_m3=cut,
        fill_m3=fill,
    )


def rectangle(x: float, y: float, width: float, depth: float, rotation_deg: float = 0.0):
    """Counterclockwise footprint around a centre, turned counterclockwise."""
    c, s = cos(radians(rotation_deg)), sin(radians(rotation_deg))
    return tuple(
        (x + a * width / 2 * c - b * depth / 2 * s, y + a * width / 2 * s + b * depth / 2 * c)
        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))
    )


def ridge_bearing(ridge: Ridge) -> float:
    """Grid azimuth of the ridge in degrees, from 0 to 180."""
    return (90 - atan2(ridge.along[1], ridge.along[0]) * 180 / np.pi) % 180
