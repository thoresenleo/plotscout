# SPDX-License-Identifier: GPL-3.0-or-later
"""Validate, mask and write a Tyrol terrain result using GDAL."""

from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from osgeo import gdal, osr

from ..analysis.model import AnalysisResult
from ..contracts import DatasetSpec, RunError, RunErrorCode, RunRequest
from ..providers.tirol import (
    HORIZONTAL_CRS,
    MARGIN_CELLS,
    MAX_BYTES,
    TERRAIN,
    VERTICAL_CRS,
    TerrainQuery,
)
from .derivatives import write_derivatives
from .model import DatasetOutput, LayerFile
from .raster import check_grid, selection_mask

NODATA = -9999.0


def _read_grid(path: Path, query: TerrainQuery) -> tuple[np.ndarray, np.ndarray]:
    try:
        if not 0 < path.stat().st_size <= MAX_BYTES:
            raise RunError(RunErrorCode.INVALID_RASTER)
        with path.open("rb") as source:
            header = source.read(4)
        if header not in (b"II*\0", b"MM\0*", b"II+\0", b"MM\0+"):
            raise RunError(RunErrorCode.INVALID_RASTER)
        raster = gdal.OpenEx(str(path), gdal.OF_RASTER, allowed_drivers=["GTiff"])
        if raster is None:
            raise RunError(RunErrorCode.INVALID_RASTER)
        check_grid(raster, query, 1)
        band = raster.GetRasterBand(1)
        if (
            band.DataType != gdal.GDT_Float32
            or band.GetScale() not in (None, 1)
            or band.GetOffset() not in (None, 0)
        ):
            raise RunError(RunErrorCode.INVALID_RASTER)
        values = band.ReadAsArray()
        mask = band.GetMaskBand().ReadAsArray()
        if values is None or mask is None:
            raise RunError(RunErrorCode.INVALID_RASTER)
    except (OSError, RuntimeError) as error:
        raise RunError(RunErrorCode.INVALID_RASTER) from error

    # The TIRIS terrain coverages encode unlabelled gaps as zero.
    valid = (mask != 0) & np.isfinite(values) & (values != 0)
    return values, valid


def write_terrain(
    request: RunRequest,
    query: TerrainQuery,
    source: Path,
    destination: Path,
    *,
    from_cache: bool,
    canceled: Callable[[], bool],
    progress: Callable[[float], None],
    spec: DatasetSpec = TERRAIN,
) -> DatasetOutput | None:
    """Write terrain.tif with its analyses, or surface.tif for the surface model."""
    role = "terrain" if spec == TERRAIN else "surface"
    analyses = request.analyses if spec == TERRAIN else ()
    values, valid = _read_grid(source, query)
    if canceled():
        return None
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(31254)
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    selected = selection_mask(request, query, crs)
    usable = selected & valid
    selected_cells = int(np.count_nonzero(selected))
    valid_cells = int(np.count_nonzero(usable))
    if not selected_cells:
        raise RunError(RunErrorCode.NO_CELLS)
    if not valid_cells:
        raise RunError(RunErrorCode.NO_COVERAGE)

    margin = MARGIN_CELLS
    grid = np.where(usable, values, NODATA)[margin:-margin, margin:-margin]
    retrieved = datetime.fromtimestamp(source.stat().st_mtime, timezone.utc)
    provenance = {
        "dataset_id": spec.dataset_id,
        "attribution": spec.attribution,
        "license": spec.license_url,
        "source": spec.source_url,
        "catalog": spec.catalog_url,
        "source_date": None,
        "retrieved_utc": retrieved.isoformat(),
        "horizontal_crs": HORIZONTAL_CRS,
        "elevation_datum": VERTICAL_CRS,
        "elevation_unit": "m",
        "resolution_m": query.resolution_m,
        "source_coverage": query.coverage,
        "coverage": "complete" if valid_cells == selected_cells else "partial",
        "valid_cells": valid_cells,
        "selected_cells": selected_cells,
        "source_cached": from_cache,
        "processing": (
            "Resampled by the service with nearest neighbour where the grid differs "
            "from the source. Masked by polygon at pixel centers. Unlabelled WCS "
            "zero fill and invalid source pixels are written as NoData."
        ),
    }

    files = [LayerFile(role, f"{role}.tif")]
    try:
        step = query.resolution_m
        transform = (
            query.bounds[0] + margin * step, step, 0,
            query.bounds[3] - margin * step, 0, -step,
        )
        _write_geotiff(destination / f"{role}.tif", grid, crs, transform, provenance)
        if analyses and not canceled():
            # Preserve neighboring elevations until after the engine derives the products.
            with TemporaryDirectory(prefix=".analysis-", dir=destination) as work:
                buffered = Path(work) / "buffered-terrain.tif"
                buffered_transform = (query.bounds[0], step, 0, query.bounds[3], 0, -step)
                _write_geotiff(buffered, np.where(valid, values, NODATA), crs,
                               buffered_transform, provenance)
                derivatives = write_derivatives(request, buffered, destination, provenance,
                                                canceled, progress)
                provenance["analyses"] = {
                    kind.value: _analysis_metadata(result) for kind, result in derivatives
                }
                files.extend(
                    LayerFile(kind.value, result.path.name, result.layer_name)
                    for kind, result in derivatives
                )
    except (OSError, RuntimeError) as error:
        raise RunError(RunErrorCode.OUTPUT) from error
    if canceled():
        return None
    return DatasetOutput(spec, tuple(files), provenance, from_cache)


def write_context(
    query: TerrainQuery,
    source: Path,
    destination: Path,
    *,
    from_cache: bool,
    canceled: Callable[[], bool],
    spec: DatasetSpec,
    role: str,
) -> DatasetOutput | None:
    """Write a complete elevation grid without the polygon mask."""
    values, valid = _read_grid(source, query)
    if canceled():
        return None
    valid_cells = int(np.count_nonzero(valid))
    if not valid_cells:
        raise RunError(RunErrorCode.NO_COVERAGE)
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(31254)
    crs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    retrieved = datetime.fromtimestamp(source.stat().st_mtime, timezone.utc)
    provenance = {
        "dataset_id": spec.dataset_id,
        "attribution": spec.attribution,
        "license": spec.license_url,
        "source": spec.source_url,
        "catalog": spec.catalog_url,
        "source_date": None,
        "retrieved_utc": retrieved.isoformat(),
        "horizontal_crs": HORIZONTAL_CRS,
        "elevation_datum": VERTICAL_CRS,
        "elevation_unit": "m",
        "resolution_m": query.resolution_m,
        "source_coverage": query.coverage,
        # Gaps outside Tyrol are expected in the surroundings.
        "coverage": "complete" if valid_cells == valid.size else "unknown",
        "valid_cells": valid_cells,
        "selected_cells": int(valid.size),
        "source_cached": from_cache,
        "processing": (
            "Resampled by the service with nearest neighbour where the grid differs "
            "from the source. Unlabelled WCS zero fill is written as NoData."
        ),
    }
    step = query.resolution_m
    transform = (query.bounds[0], step, 0, query.bounds[3], 0, -step)
    try:
        _write_geotiff(
            destination / f"{role}.tif", np.where(valid, values, NODATA), crs,
            transform, provenance,
        )
    except (OSError, RuntimeError) as error:
        raise RunError(RunErrorCode.OUTPUT) from error
    return DatasetOutput(spec, (LayerFile(role, f"{role}.tif"),), provenance, from_cache)


def _analysis_metadata(result: AnalysisResult) -> dict:
    return {
        "file": result.path.name,
        "layer": result.layer_name,
        "feature_count": result.feature_count,
        "coverage": asdict(result.coverage) if result.coverage is not None else None,
        "parameters": dict(result.parameters),
    }


def _write_geotiff(
    path: Path,
    grid: np.ndarray,
    crs: osr.SpatialReference,
    transform: tuple[float, ...],
    provenance: dict,
) -> None:
    raster = gdal.GetDriverByName("GTiff").Create(
        str(path), grid.shape[1], grid.shape[0], 1, gdal.GDT_Float32,
        options=["COMPRESS=DEFLATE", "PREDICTOR=3", "TILED=YES"],
    )
    if raster is None:
        raise RunError(RunErrorCode.OUTPUT)
    band = raster.GetRasterBand(1)
    if any((
        raster.SetGeoTransform(transform),
        raster.SetSpatialRef(crs),
        raster.SetMetadata({
            key.upper(): str(value) for key, value in provenance.items() if value is not None
        }),
        band.SetNoDataValue(NODATA),
        band.SetUnitType("m"),
        band.WriteArray(grid),
        raster.FlushCache(),
    )):
        raise RunError(RunErrorCode.OUTPUT)
