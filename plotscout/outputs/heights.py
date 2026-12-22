# SPDX-License-Identifier: GPL-3.0-or-later
"""Estimate building heights from the surface and terrain models."""

from collections.abc import Callable
from math import ceil, floor
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr

from ..contracts import RunError, RunErrorCode

GROUND_FIELD = "ground_m"
HEIGHT_FIELD = "height_m"
MAXIMUM_FIELD = "height_max_m"
MAX_RESOLUTION_M = 1.0


def _read(path: Path) -> tuple[np.ndarray, tuple[float, ...]]:
    with gdal.Open(str(path)) as raster:
        values = raster.GetRasterBand(1).ReadAsArray().astype(np.float64)
        grid = raster.GetGeoTransform()
    # Unlabelled gaps are zero in both TIRIS elevation models.
    return np.where(np.isfinite(values) & (values != 0), values, np.nan), grid


def _inside(geometry: ogr.Geometry, grid, shape) -> tuple[slice, slice, np.ndarray] | None:
    """Return the grid window of one outline and its cells by pixel centre."""
    left, step, _, top, _, _ = grid
    xmin, xmax, ymin, ymax = geometry.GetEnvelope()
    x0, x1 = max(0, floor((xmin - left) / step)), min(shape[1], ceil((xmax - left) / step))
    y0, y1 = max(0, floor((top - ymax) / step)), min(shape[0], ceil((top - ymin) / step))
    if x1 <= x0 or y1 <= y0:
        return None
    with gdal.GetDriverByName("MEM").Create("", x1 - x0, y1 - y0, 1) as mask:
        mask.SetGeoTransform((left + x0 * step, step, 0, top - y0 * step, 0, -step))
        with ogr.GetDriverByName("MEM").CreateDataSource("") as vectors:
            layer = vectors.CreateLayer("outline")
            feature = ogr.Feature(layer.GetLayerDefn())
            feature.SetGeometry(geometry)
            layer.CreateFeature(feature)
            gdal.RasterizeLayer(mask, [1], layer, burn_values=[1])
        cells = mask.ReadAsArray() != 0
    return slice(y0, y1), slice(x0, x1), cells


def add_building_heights(
    buildings: Path,
    layer_name: str,
    terrain_source: Path,
    surface_source: Path,
    canceled: Callable[[], bool],
) -> dict | None:
    """Add ground and height fields to the staged buildings. Return provenance."""
    try:
        with gdal.ExceptionMgr(), ogr.ExceptionMgr():
            terrain, grid = _read(terrain_source)
            surface, surface_grid = _read(surface_source)
            if terrain.shape != surface.shape or not np.allclose(grid, surface_grid):
                raise RunError(RunErrorCode.INVALID_RASTER)
            above = surface - terrain
            measured = total = 0
            with gdal.OpenEx(str(buildings), gdal.OF_VECTOR | gdal.OF_UPDATE) as source:
                layer = source.GetLayerByName(layer_name)
                for name in (GROUND_FIELD, HEIGHT_FIELD, MAXIMUM_FIELD):
                    if layer.GetLayerDefn().GetFieldIndex(name) < 0:
                        layer.CreateField(ogr.FieldDefn(name, ogr.OFTReal))
                for identifier in [feature.GetFID() for feature in layer]:
                    if canceled():
                        return None
                    total += 1
                    feature = layer.GetFeature(identifier)
                    geometry = feature.GetGeometryRef()
                    window = None if geometry is None else _inside(geometry, grid, terrain.shape)
                    if window is None:
                        continue
                    rows, columns, cells = window
                    heights = above[rows, columns][cells]
                    heights = heights[np.isfinite(heights)]
                    if not heights.size:
                        continue
                    ground = terrain[rows, columns][cells]
                    feature.SetField(GROUND_FIELD, round(float(np.nanmin(ground)), 2))
                    feature.SetField(
                        HEIGHT_FIELD, round(max(0.0, float(np.median(heights))), 2)
                    )
                    feature.SetField(
                        MAXIMUM_FIELD, round(max(0.0, float(np.percentile(heights, 95))), 2)
                    )
                    layer.SetFeature(feature)
                    measured += 1
    except (OSError, RuntimeError) as error:
        raise RunError(RunErrorCode.OUTPUT) from error
    return {
        "buildings": total,
        "measured": measured,
        "method": (
            "Surface model minus terrain model at pixel centres inside each roof "
            "outline: height_m is the median, height_max_m the 95th percentile and "
            "ground_m the lowest terrain value. Estimates, not surveyed heights. "
            "Trees over a roof and changes between the survey dates distort them."
        ),
    }
