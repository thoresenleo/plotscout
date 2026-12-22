# SPDX-License-Identifier: GPL-3.0-or-later
"""Adapt terrain artifacts to the local analysis engine."""

from collections.abc import Callable
from pathlib import Path

from osgeo import gdal
from qgis.core import QgsCoordinateTransformContext

from ..analysis.model import AnalysisError, AnalysisResult, GeometryInput, RasterSource
from ..analysis.raster import analyze_aspect, analyze_slope, generate_contours
from ..contracts import RunError, RunErrorCode, RunRequest, TerrainAnalysis
from .model import MODIFICATIONS


def write_derivatives(
    request: RunRequest,
    source: Path,
    destination: Path,
    metadata: dict,
    canceled: Callable[[], bool],
    progress: Callable[[float], None],
) -> tuple[tuple[TerrainAnalysis, AnalysisResult], ...]:
    raster = RasterSource(
        source, metadata=tuple((key, str(value)) for key, value in metadata.items()
                               if value is not None)
    )
    aoi = GeometryInput(request.study_area.geometry_wkb, request.study_area.crs_auth_id)
    # The validated AOI and the analysis DEM use the same projected CRS.
    context = QgsCoordinateTransformContext()
    options = dict(context=context, cancelled=canceled)
    outputs = []
    try:
        for index, analysis in enumerate(request.analyses):
            progress(max(1, index * 100 / len(request.analyses)))
            if analysis == TerrainAnalysis.CONTOURS:
                result = generate_contours(
                    raster, aoi, destination / "contours.gpkg",
                    interval_m=request.contour_interval_m, **options,
                )
            elif analysis == TerrainAnalysis.SLOPE:
                result = analyze_slope(raster, aoi, destination / "slope.tif", **options)
            else:
                result = analyze_aspect(raster, aoi, destination / "aspect.tif", **options)
            if analysis != TerrainAnalysis.CONTOURS:
                _write_credit(result.path, metadata, MODIFICATIONS[analysis.value])
            outputs.append((analysis, result))
    except AnalysisError as error:
        if error.code == "contour_limit":
            raise RunError(RunErrorCode.CONTOUR_LIMIT) from error
        if error.code == "analysis_cancelled" and canceled():
            return ()
        raise RunError(RunErrorCode.ANALYSIS_FAILED) from error
    return tuple(outputs)


def _write_credit(path: Path, source: dict, modification: str) -> None:
    """Tag a derived GeoTIFF so that tools other than QGIS see the credit."""
    with gdal.ExceptionMgr(), gdal.Open(str(path), gdal.GA_Update) as dataset:
        for key in ("attribution", "license", "catalog"):
            dataset.SetMetadataItem(key.upper(), source[key])
        dataset.SetMetadataItem("MODIFICATION", modification)
