# SPDX-License-Identifier: GPL-3.0-or-later
"""Grid and polygon mask helpers shared by TIRIS raster outputs."""

import numpy as np
from osgeo import gdal, ogr, osr

from ..contracts import RunError, RunErrorCode, RunRequest
from ..providers.tirol import TerrainQuery


def grid_transform(query: TerrainQuery) -> tuple[float, ...]:
    step = query.resolution_m
    return query.bounds[0], step, 0, query.bounds[3], 0, -step


def check_grid(raster: gdal.Dataset, query: TerrainQuery, bands: int) -> osr.SpatialReference:
    crs = raster.GetSpatialRef()
    if (
        (raster.RasterXSize, raster.RasterYSize, raster.RasterCount)
        != (query.width, query.height, bands)
        or crs is None
        or crs.GetAuthorityName(None) != "EPSG"
        or crs.GetAuthorityCode(None) != "31254"
        or not np.allclose(
            raster.GetGeoTransform(), grid_transform(query), rtol=0, atol=1e-6
        )
    ):
        raise RunError(RunErrorCode.INVALID_RASTER)
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    return crs


def selection_mask(
    request: RunRequest, query: TerrainQuery, crs: osr.SpatialReference
) -> np.ndarray:
    geometry = ogr.CreateGeometryFromWkb(request.study_area.geometry_wkb)
    if geometry is None or geometry.IsEmpty():
        raise RunError(RunErrorCode.INVALID_REQUEST)
    driver = ogr.GetDriverByName("MEM") or ogr.GetDriverByName("Memory")
    features = driver.CreateDataSource("selection")
    layer = features.CreateLayer("selection", crs, geom_type=geometry.GetGeometryType())
    feature = ogr.Feature(layer.GetLayerDefn())
    feature.SetGeometry(geometry)
    if layer.CreateFeature(feature) != 0:
        raise RunError(RunErrorCode.INVALID_REQUEST)
    mask = gdal.GetDriverByName("MEM").Create(
        "", query.width, query.height, 1, gdal.GDT_Byte
    )
    mask.SetGeoTransform(grid_transform(query))
    mask.SetSpatialRef(crs)
    if gdal.RasterizeLayer(mask, [1], layer, burn_values=[1]) != 0:
        raise RunError(RunErrorCode.INVALID_REQUEST)
    return mask.ReadAsArray() != 0
