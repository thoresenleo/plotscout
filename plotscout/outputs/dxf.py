# SPDX-License-Identifier: GPL-3.0-or-later
"""Write contours, buildings and roads of one run as a DXF drawing for CAD."""

from collections.abc import Callable, Iterator
from math import floor, isfinite
from pathlib import Path
import re

import numpy as np
from osgeo import gdal, ogr

from ..contracts import RunError, RunErrorCode
from .heights import GROUND_FIELD, HEIGHT_FIELD
from .model import DatasetOutput

FILENAME = "site.dxf"
CONTOUR_LAYER = "HOEHENLINIEN"
BUILDING_LAYER = "GEBAEUDE"
ROOF_LAYER = "GEBAEUDE_DACH"
ROAD_LAYER = "STRASSEN"
CREDIT_LAYER = "QUELLE"
_LAYERS = {
    "contours": CONTOUR_LAYER, "buildings": BUILDING_LAYER, "roads": ROAD_LAYER,
    "parcels": "GRUNDSTUECKE", "zoning": "WIDMUNG", "flood_zones": "GEFAHRENZONEN",
    "flood_areas": "FUNKTIONSBEREICHE",
}


class _Heights:
    """Bilinear terrain heights from the unmasked source grid with its margin."""

    def __init__(self, path: Path) -> None:
        with gdal.Open(str(path)) as raster:
            self.left, self.step, _, self.top, _, _ = raster.GetGeoTransform()
            values = raster.GetRasterBand(1).ReadAsArray().astype(np.float64)
        # Unlabelled gaps are zero, as for the terrain output.
        self.values = np.where(np.isfinite(values) & (values != 0), values, np.nan)

    def at(self, x: float, y: float) -> float | None:
        column = (x - self.left) / self.step - 0.5
        row = (self.top - y) / self.step - 0.5
        total = weight = 0.0
        for r in (floor(row), floor(row) + 1):
            for c in (floor(column), floor(column) + 1):
                if not (0 <= r < self.values.shape[0] and 0 <= c < self.values.shape[1]):
                    continue
                share = max(0.0, 1 - abs(row - r)) * max(0.0, 1 - abs(column - c))
                value = float(self.values[r, c])
                if share > 0 and isfinite(value):
                    total += share * value
                    weight += share
        return total / weight if weight else None


def _declare_metres(path: Path) -> None:
    """GDAL's header template declares inches, which makes CAD rescale on import."""
    data = path.read_bytes()
    for name, value in ((b"INSUNITS", b"6"), (b"MEASUREMENT", b"1")):
        data, found = re.subn(
            rb"(\$" + name + rb"\r?\n *70\r?\n *)\d+", rb"\g<1>" + value, data, count=1
        )
        if not found:
            raise RunError(RunErrorCode.OUTPUT)
    path.write_bytes(data)


def _paths(geometry: ogr.Geometry) -> Iterator[ogr.Geometry]:
    """Yield the line strings and polygon rings of any geometry."""
    if geometry.GetGeometryCount():
        for index in range(geometry.GetGeometryCount()):
            yield from _paths(geometry.GetGeometryRef(index))
    elif geometry.GetPointCount() > 1:
        yield geometry


def _line(points: list[tuple[float, float]], heights: list[float] | None) -> ogr.Geometry:
    line = ogr.Geometry(ogr.wkbLineString if heights is None else ogr.wkbLineString25D)
    for index, (x, y) in enumerate(points):
        if heights is None:
            line.AddPoint_2D(x, y)
        else:
            line.AddPoint(x, y, heights[index])
    return line


def _lines(
    role: str, geometry: ogr.Geometry, elevation: float | None, terrain: _Heights | None
) -> Iterator[ogr.Geometry]:
    draped = role not in ("contours", "buildings")
    if draped and terrain is not None:
        geometry = geometry.Clone()
        geometry.Segmentize(terrain.step)
    for path in _paths(geometry):
        points = [path.GetPoint_2D(index) for index in range(path.GetPointCount())]
        if role == "contours":
            yield _line(points, [elevation] * len(points))
        elif terrain is None:
            yield _line(points, None)
        elif role == "buildings":
            # One height per outline, at its lowest ground point.
            dense = path.Clone()
            dense.Segmentize(terrain.step)
            found = [
                height for index in range(dense.GetPointCount())
                if (height := terrain.at(*dense.GetPoint_2D(index))) is not None
            ]
            if found:
                yield _line(points, [min(found)] * len(points))
        else:
            # Other lines follow the ground and break where the terrain has a gap.
            run, run_heights = [], []
            for point in [*points, None]:
                height = None if point is None else terrain.at(*point)
                if height is None:
                    if len(run) > 1:
                        yield _line(run, run_heights)
                    run, run_heights = [], []
                else:
                    run.append(point)
                    run_heights.append(height)


def _roof(feature: ogr.Feature) -> float | None:
    """Estimated roof level of one building, if heights were calculated."""
    fields = [feature.GetFieldIndex(name) for name in (GROUND_FIELD, HEIGHT_FIELD)]
    if min(fields) < 0 or not all(feature.IsFieldSetAndNotNull(index) for index in fields):
        return None
    return sum(feature.GetField(index) for index in fields)


def write_dxf(
    outputs: list[DatasetOutput],
    stage: Path,
    terrain_source: Path | None,
    origin: tuple[float, float],
    attribution: str,
    canceled: Callable[[], bool],
) -> dict | None:
    """Combine the staged vector layers. Return the provenance entry."""
    path = stage / FILENAME
    counts = {}
    try:
        with gdal.ExceptionMgr(), ogr.ExceptionMgr():
            terrain = _Heights(terrain_source) if terrain_source is not None else None
            with ogr.GetDriverByName("DXF").CreateDataSource(str(path)) as drawing:
                target = drawing.CreateLayer("entities")

                def add(layer: str, geometry: ogr.Geometry, style: str | None = None) -> None:
                    feature = ogr.Feature(target.GetLayerDefn())
                    feature.SetField("Layer", layer)
                    feature.SetGeometry(geometry)
                    if style is not None:
                        feature.SetStyleString(style)
                    target.CreateFeature(feature)

                for result in outputs:
                    for item in result.files:
                        if item.role not in _LAYERS:
                            continue
                        counts[_LAYERS[item.role]] = 0
                        with gdal.OpenEx(str(stage / item.filename), gdal.OF_VECTOR) as source:
                            for feature in source.GetLayerByName(item.layer_name):
                                if canceled():
                                    return None
                                geometry = feature.GetGeometryRef()
                                if geometry is None:
                                    continue
                                elevation = (
                                    feature.GetField("elevation_m")
                                    if item.role == "contours" else None
                                )
                                for line in _lines(item.role, geometry, elevation, terrain):
                                    add(_LAYERS[item.role], line)
                                    counts[_LAYERS[item.role]] += 1
                                roof = _roof(feature) if item.role == "buildings" else None
                                if roof is not None:
                                    for line in _lines("contours", geometry, roof, terrain):
                                        add(ROOF_LAYER, line)
                                        counts[ROOF_LAYER] = counts.get(ROOF_LAYER, 0) + 1

                anchor = ogr.Geometry(ogr.wkbPoint)
                if terrain is None:
                    anchor.AddPoint_2D(*origin)
                else:
                    # Keep the credit next to the drawing instead of far below it.
                    anchor.AddPoint(*origin, float(np.nanmin(terrain.values)))
                add(CREDIT_LAYER, anchor, f'LABEL(f:"Arial",t:"{attribution}",s:2g)')
            _declare_metres(path)
    except (OSError, RuntimeError) as error:
        raise RunError(RunErrorCode.OUTPUT) from error
    return {
        "file": FILENAME,
        "horizontal_crs": "EPSG:31254",
        "units": "m",
        "entities": counts,
        "heights": (
            "none; all lines are flat at zero" if terrain is None else
            "Contours at their level. Roads, parcel and planning outlines follow "
            "the terrain model. Each building "
            "outline lies flat at its lowest ground point. GEBAEUDE_DACH, if present, "
            "repeats outlines at the estimated median roof height."
        ),
    }
