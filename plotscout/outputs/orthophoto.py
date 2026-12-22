# SPDX-License-Identifier: GPL-3.0-or-later
"""Write a polygon-masked RGB orthophoto with a transparency band."""

from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from osgeo import gdal

from ..contracts import RunError, RunErrorCode, RunRequest
from ..providers.tirol import HORIZONTAL_CRS, ORTHOPHOTO, ORTHOPHOTO_MAX_BYTES, TerrainQuery
from .model import DatasetOutput, LayerFile
from .raster import check_grid, grid_transform, selection_mask

CHANNELS = (gdal.GCI_RedBand, gdal.GCI_GreenBand, gdal.GCI_BlueBand)


def write_orthophoto(
    request: RunRequest,
    query: TerrainQuery,
    source: Path,
    destination: Path,
    *,
    from_cache: bool,
    canceled: Callable[[], bool],
) -> DatasetOutput | None:
    try:
        if not 0 < source.stat().st_size <= ORTHOPHOTO_MAX_BYTES:
            raise RunError(RunErrorCode.INVALID_RASTER)
        raster = gdal.OpenEx(str(source), gdal.OF_RASTER, allowed_drivers=["GTiff"])
        if raster is None:
            raise RunError(RunErrorCode.INVALID_RASTER)
        with raster:
            crs = check_grid(raster, query, 3)
            arrays = []
            valid = np.ones((query.height, query.width), dtype=bool)
            for index, color in enumerate(CHANNELS, 1):
                band = raster.GetRasterBand(index)
                if (
                    band.DataType != gdal.GDT_Byte
                    or band.GetColorInterpretation() not in (gdal.GCI_Undefined, color)
                ):
                    raise RunError(RunErrorCode.INVALID_RASTER)
                samples, band_mask = band.ReadAsArray(), band.GetMaskBand().ReadAsArray()
                if samples is None or band_mask is None:
                    raise RunError(RunErrorCode.INVALID_RASTER)
                arrays.append(samples)
                valid &= band_mask != 0
    except (OSError, RuntimeError) as error:
        raise RunError(RunErrorCode.INVALID_RASTER) from error

    if canceled():
        return None
    selected = selection_mask(request, query, crs)
    if not selected.any():
        raise RunError(RunErrorCode.NO_CELLS)
    # TIRIS supplies unlabelled black fill outside the RGB mosaic.
    rgb = np.stack(arrays)
    opaque = selected & valid & np.any(rgb != 0, axis=0)
    count = int(opaque.sum())
    if not count:
        raise RunError(RunErrorCode.NO_COVERAGE)
    total = int(selected.sum())
    details = {
        "dataset_id": ORTHOPHOTO.dataset_id,
        "attribution": ORTHOPHOTO.attribution,
        "source": ORTHOPHOTO.source_url,
        "catalog": ORTHOPHOTO.catalog_url,
        "license": ORTHOPHOTO.license_url,
        "source_date": None,
        "retrieved_utc": datetime.fromtimestamp(source.stat().st_mtime, timezone.utc).isoformat(),
        "horizontal_crs": HORIZONTAL_CRS,
        "resolution_m": query.resolution_m,
        "native_resolution_m": ORTHOPHOTO.resolution_m,
        "coverage": "complete" if count == total else "partial",
        "valid_cells": count,
        "selected_cells": total,
        "source_cached": from_cache,
        "processing": (
            "Masked by polygon at pixel centers. Provider masks and RGB=(0,0,0) "
            "are treated as transparent. Genuine pure-black pixels may also be masked."
        ),
    }

    path = destination / "orthophoto.tif"
    try:
        target = gdal.GetDriverByName("GTiff").Create(
            str(path), query.width, query.height, 4, gdal.GDT_Byte,
            options=["TILED=YES", "COMPRESS=DEFLATE", "PHOTOMETRIC=RGB", "ALPHA=YES"],
        )
        if target is None:
            raise RunError(RunErrorCode.OUTPUT)
        with target:
            if any((
                target.SetGeoTransform(grid_transform(query)),
                target.SetSpatialRef(crs),
                target.SetMetadata({
                    key.upper(): str(value) for key, value in details.items() if value is not None
                }),
            )):
                raise RunError(RunErrorCode.OUTPUT)
            for index, pixels in enumerate(rgb, 1):
                if canceled():
                    return None
                if target.GetRasterBand(index).WriteArray(np.where(opaque, pixels, 0)):
                    raise RunError(RunErrorCode.OUTPUT)
            if target.GetRasterBand(4).WriteArray(opaque.astype(np.uint8) * 255):
                raise RunError(RunErrorCode.OUTPUT)
            if target.FlushCache():
                raise RunError(RunErrorCode.OUTPUT)
    except (OSError, RuntimeError) as error:
        raise RunError(RunErrorCode.OUTPUT) from error
    return DatasetOutput(ORTHOPHOTO, (LayerFile("orthophoto", path.name),), details, from_cache)
