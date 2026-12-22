# SPDX-License-Identifier: GPL-3.0-or-later
"""Terrain clipping, contours and DEM derivatives on the source pixel grid."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from math import ceil, floor, isfinite
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr
from qgis.core import Qgis, QgsCoordinateTransformContext, QgsGeometry

from .geometry import prepare_aoi, read_crs
from .model import (
    AnalysisError,
    AnalysisResult,
    CancellationCheck,
    ElevationSummary,
    GeometryInput,
    Metadata,
    RasterCoverage,
    RasterSource,
    check_cancelled,
    staged_output,
)
from .vector import write_clipped

MAX_WINDOW_CELLS = 4_000_000
MAX_CONTOUR_LEVELS = 1_000
TILE_SIZE = 512
METRE_UNITS = {"m", "meter", "meters", "metre", "metres"}
TIFF_OPTIONS = ["TILED=YES", "COMPRESS=DEFLATE"]


@dataclass(frozen=True)
class Window:
    x: int
    y: int
    width: int
    height: int

    def tiles(self) -> Iterator[tuple[int, int, int, int]]:
        for y in range(0, self.height, TILE_SIZE):
            for x in range(0, self.width, TILE_SIZE):
                yield x, y, min(TILE_SIZE, self.width - x), min(TILE_SIZE, self.height - y)


@dataclass(frozen=True)
class DemWindow:
    path: Path
    aoi: QgsGeometry
    clip: Window
    crs_wkt: str
    left: float
    top: float
    cell_size: float
    within_extent: bool
    minimum: float
    maximum: float
    unit_assumed: bool

    def grid(self, x: int = 0, y: int = 0) -> tuple[float, ...]:
        size = self.cell_size
        return self.left + x * size, size, 0.0, self.top - y * size, 0.0, -size

    def parameters(self, method: str, band: int) -> Metadata:
        return (
            ("method", method),
            ("band", str(band)),
            ("vertical_unit", "m"),
            ("vertical_unit_assumed", str(self.unit_assumed).lower()),
            ("aoi_within_source_extent", str(self.within_extent).lower()),
            ("source_window_has_elevation", str(self.minimum <= self.maximum).lower()),
            ("qgis_version", Qgis.QGIS_VERSION),
            ("gdal_version", gdal.VersionInfo("RELEASE_NAME")),
        )


def analyze_terrain(
    source: RasterSource,
    aoi: GeometryInput,
    destination: Path,
    *,
    context: QgsCoordinateTransformContext,
    cancelled: CancellationCheck = None,
) -> AnalysisResult:
    """Stage an AOI-masked DEM and summarize valid selected elevations."""
    return _terrain_result(source, aoi, destination, "terrain", context, cancelled)


def analyze_slope(
    source: RasterSource,
    aoi: GeometryInput,
    destination: Path,
    *,
    context: QgsCoordinateTransformContext,
    cancelled: CancellationCheck = None,
) -> AnalysisResult:
    """Stage the Horn slope in degrees."""
    return _terrain_result(source, aoi, destination, "slope", context, cancelled)


def analyze_aspect(
    source: RasterSource,
    aoi: GeometryInput,
    destination: Path,
    *,
    context: QgsCoordinateTransformContext,
    cancelled: CancellationCheck = None,
) -> AnalysisResult:
    """Stage the downhill azimuth clockwise from grid north, with flats undefined."""
    return _terrain_result(source, aoi, destination, "aspect", context, cancelled)


def generate_contours(
    source: RasterSource,
    aoi: GeometryInput,
    destination: Path,
    *,
    interval_m: float,
    context: QgsCoordinateTransformContext,
    base_m: float = 0.0,
    cancelled: CancellationCheck = None,
) -> AnalysisResult:
    """Generate metre contours and intersect each line with the exact AOI."""
    with (
        staged_output(destination, ".gpkg", "contours", cancelled) as staged,
        gdal.ExceptionMgr(),
        ogr.ExceptionMgr(),
    ):
        if not isfinite(interval_m) or interval_m <= 0 or not isfinite(base_m):
            raise AnalysisError(
                "invalid_interval", "Use a finite positive interval and finite base."
            )
        dem = _prepare_dem(source, aoi, context, staged.parent, 1, cancelled)
        raw_path = staged.parent / "raw_contours.gpkg"
        with (
            gdal.Open(str(dem.path)) as dataset,
            ogr.GetDriverByName("GPKG").CreateDataSource(str(raw_path)) as raw,
        ):
            lines = raw.CreateLayer("raw", dataset.GetSpatialRef(), ogr.wkbLineString)
            lines.CreateField(ogr.FieldDefn("elevation_m", ogr.OFTReal))
            if dem.minimum <= dem.maximum:
                lowest = (dem.minimum - base_m) / interval_m
                highest = (dem.maximum - base_m) / interval_m
                if (
                    not isfinite(lowest) or not isfinite(highest)
                    or max(abs(lowest), abs(highest)) >= 2**52
                    or floor(highest) - ceil(lowest) + 1 > MAX_CONTOUR_LEVELS
                ):
                    raise AnalysisError(
                        "contour_limit", "Contour levels exceed the analysis limit."
                    )
                with _gdal_progress(cancelled) as progress:
                    status = gdal.ContourGenerateEx(
                        dataset.GetRasterBand(1),
                        lines,
                        options=[
                            f"LEVEL_INTERVAL={interval_m:.17g}",
                            f"LEVEL_BASE={base_m:.17g}",
                            "ELEV_FIELD=0",
                            "COMMIT_INTERVAL=-1",
                            "NODATA=nan",
                        ],
                        callback=progress,
                    )
                    if status != gdal.CE_None:
                        raise RuntimeError("GDAL contour generation did not complete.")

        with ogr.Open(str(raw_path)) as raw:
            count = write_clipped(raw.GetLayer(0), dem.aoi, staged, "contours", cancelled)

    parameters = dem.parameters("gdal_contour", source.band) + (
        ("interval_m", str(interval_m)),
        ("base_m", str(base_m)),
    )
    return AnalysisResult(
        destination, "contours", dem.crs_wkt, source.metadata, parameters,
        feature_count=count, resolution_m=dem.cell_size,
    )


@contextmanager
def _gdal_progress(
    cancelled: CancellationCheck,
) -> Iterator[Callable[[float, str, object], int]]:
    stopped = False

    def progress(_fraction: float, _message: str, _data: object) -> int:
        nonlocal stopped
        stopped = cancelled is not None and cancelled()
        return int(not stopped)

    try:
        yield progress
    except RuntimeError as error:
        if stopped:
            raise AnalysisError(
                "analysis_cancelled", "Analysis was cancelled."
            ) from error
        raise
    if stopped:
        raise AnalysisError("analysis_cancelled", "Analysis was cancelled.")


def _terrain_result(
    source: RasterSource,
    aoi: GeometryInput,
    destination: Path,
    product: str,
    context: QgsCoordinateTransformContext,
    cancelled: CancellationCheck,
) -> AnalysisResult:
    with (
        staged_output(destination, ".tif", product, cancelled) as staged,
        gdal.ExceptionMgr(),
        ogr.ExceptionMgr(),
    ):
        is_elevation = product == "terrain"
        dem = _prepare_dem(
            source, aoi, context, staged.parent, int(not is_elevation), cancelled
        )
        values_path = dem.path
        method = "terrain_clip"
        if not is_elevation:
            values_path = staged.parent / "derivative.tif"
            method = f"gdal_horn_{product}"
            with _gdal_progress(cancelled) as progress:
                derivative = gdal.DEMProcessing(
                    str(values_path),
                    str(dem.path),
                    product,
                    alg="Horn",
                    scale=1.0,
                    computeEdges=False,
                    slopeFormat="degree",
                    zeroForFlat=False,
                    callback=progress,
                )
                derivative.Close()
        coverage, elevations = _mask_raster(
            values_path, dem, staged, is_elevation, cancelled
        )
    return AnalysisResult(
        destination, None, dem.crs_wkt, source.metadata,
        dem.parameters(method, source.band),
        resolution_m=dem.cell_size,
        coverage=coverage,
        elevations=elevations,
    )


def _prepare_dem(
    source: RasterSource,
    aoi: GeometryInput,
    context: QgsCoordinateTransformContext,
    scratch: Path,
    halo: int,
    cancelled: CancellationCheck,
) -> DemWindow:
    if source.path.suffix.lower() not in {".tif", ".tiff"} or not source.path.is_file():
        raise AnalysisError("invalid_dem", "Expected a local GeoTIFF elevation model.")
    dataset = gdal.OpenEx(str(source.path), gdal.OF_RASTER, allowed_drivers=["GTiff"])
    if dataset is None:
        raise AnalysisError("invalid_dem", "The elevation model could not be opened.")
    with dataset:
        if not 1 <= source.band <= dataset.RasterCount:
            raise AnalysisError("invalid_band", "The elevation band does not exist.")
        band = dataset.GetRasterBand(source.band)
        if gdal.DataTypeIsComplex(band.DataType):
            raise AnalysisError(
                "invalid_dem", "Elevation samples must be real numbers."
            )
        if band.GetScale() not in (None, 1) or band.GetOffset() not in (None, 0):
            raise AnalysisError(
                "invalid_dem", "Normalize band scale and offset before analysis."
            )
        unit = (band.GetUnitType() or "").strip().lower()
        if unit not in METRE_UNITS and (unit or not source.assume_metres):
            raise AnalysisError(
                "invalid_elevation_unit", "Elevation samples must be in metres."
            )
        crs_wkt = dataset.GetProjection()
        crs = read_crs(crs_wkt)
        if (
            crs.type() != Qgis.CrsType.Projected
            or crs.mapUnits() != Qgis.DistanceUnit.Meters
        ):
            raise AnalysisError(
                "invalid_dem_crs", "The elevation grid must use projected metres."
            )
        grid = dataset.GetGeoTransform(can_return_null=True)
        if grid is None or any(not isfinite(value) for value in grid):
            raise AnalysisError(
                "invalid_dem_grid", "A finite raster geotransform is required."
            )
        left, size, rotation_x, top, rotation_y, y_size = grid
        if size <= 0 or y_size != -size or rotation_x != 0 or rotation_y != 0:
            raise AnalysisError(
                "invalid_dem_grid", "Use a north-up square elevation grid."
            )

        mask = prepare_aoi(aoi, crs, context)
        bounds = mask.boundingBox()
        width, height = dataset.RasterXSize, dataset.RasterYSize
        min_column = (bounds.xMinimum() - left) / size
        max_column = (bounds.xMaximum() - left) / size
        min_row = (top - bounds.yMaximum()) / size
        max_row = (top - bounds.yMinimum()) / size
        within_extent = (
            0 <= min_column <= max_column <= width
            and 0 <= min_row <= max_row <= height
        )
        x0 = floor(min(width, max(0, min_column)))
        y0 = floor(min(height, max(0, min_row)))
        x1 = ceil(min(width, max(0, max_column)))
        y1 = ceil(min(height, max(0, max_row)))
        if x1 <= x0 or y1 <= y0:
            raise AnalysisError(
                "no_dem_overlap", "The AOI does not overlap the elevation grid."
            )
        work_x0, work_y0 = max(0, x0 - halo), max(0, y0 - halo)
        work = Window(
            work_x0, work_y0, min(width, x1 + halo) - work_x0, min(height, y1 + halo) - work_y0
        )
        if work.width * work.height > MAX_WINDOW_CELLS:
            raise AnalysisError(
                "dem_window_limit", "The study area exceeds the analysis cell limit."
            )
        clip = Window(x0 - work_x0, y0 - work_y0, x1 - x0, y1 - y0)
        normalized = scratch / "normalized.tif"
        work_grid = (left + work.x * size, size, 0.0, top - work.y * size, 0.0, y_size)
        minimum, maximum = _normalize(
            band, normalized, work, work_grid, crs_wkt, cancelled
        )
    return DemWindow(
        normalized, mask, clip, crs_wkt, work_grid[0], work_grid[3], size,
        within_extent,
        minimum, maximum, not unit,
    )


def _normalize(
    source: gdal.Band,
    path: Path,
    work: Window,
    grid: tuple[float, ...],
    crs: str,
    cancelled: CancellationCheck,
) -> tuple[float, float]:
    minimum, maximum = float("inf"), -float("inf")
    mask = source.GetMaskBand()
    nodata = source.GetNoDataValue()
    with gdal.GetDriverByName("GTiff").Create(
        str(path), work.width, work.height, 1, gdal.GDT_Float64, options=TIFF_OPTIONS
    ) as dataset:
        dataset.SetGeoTransform(grid)
        dataset.SetProjection(crs)
        band = dataset.GetRasterBand(1)
        band.SetUnitType("m")
        band.SetNoDataValue(float("nan"))
        for x, y, width, height in work.tiles():
            region = (work.x + x, work.y + y, width, height)
            check_cancelled(cancelled)
            values = source.ReadAsArray(*region)
            valid = np.isfinite(values) & (mask.ReadAsArray(*region) != 0)
            if nodata is not None:
                valid &= values != nodata
            if valid.any():
                samples = values[valid]
                minimum = min(minimum, float(samples.min()))
                maximum = max(maximum, float(samples.max()))
            band.WriteArray(np.where(valid, values, np.nan), x, y)
    return minimum, maximum


def _mask_raster(
    values_path: Path,
    dem: DemWindow,
    output_path: Path,
    is_elevation: bool,
    cancelled: CancellationCheck,
) -> tuple[RasterCoverage, ElevationSummary | None]:
    window = dem.clip
    grid = dem.grid(window.x, window.y)
    valid_count, selected = 0, 0
    minimum, maximum, total = float("inf"), -float("inf"), 0.0
    with (
        gdal.GetDriverByName("MEM").Create("", window.width, window.height, 1) as mask,
        gdal.Open(str(values_path)) as values,
        gdal.GetDriverByName("GTiff").Create(
            str(output_path), window.width, window.height, 1,
            gdal.GDT_Float64 if is_elevation else gdal.GDT_Float32, options=TIFF_OPTIONS,
        ) as output,
    ):
        mask.SetGeoTransform(grid)
        mask.SetProjection(dem.crs_wkt)
        _burn_aoi(mask, dem.aoi)
        output.SetGeoTransform(grid)
        output.SetProjection(dem.crs_wkt)
        target = output.GetRasterBand(1)
        target.SetUnitType("m" if is_elevation else "degree")
        target.SetNoDataValue(float("nan"))
        source = values.GetRasterBand(1)
        mask_band = mask.GetRasterBand(1)
        nodata = source.GetNoDataValue()
        for x, y, width, height in window.tiles():
            check_cancelled(cancelled)
            cells = source.ReadAsArray(x + window.x, y + window.y, width, height)
            inside = mask_band.ReadAsArray(x, y, width, height) != 0
            valid = inside & np.isfinite(cells)
            if nodata is not None:
                valid &= cells != nodata
            selected += int(inside.sum())
            valid_count += int(valid.sum())
            if is_elevation and valid.any():
                samples = cells[valid]
                minimum = min(minimum, float(samples.min()))
                maximum = max(maximum, float(samples.max()))
                total += float(samples.sum(dtype=np.float64))
            target.WriteArray(np.where(valid, cells, np.nan), x, y)
    coverage = RasterCoverage(selected, valid_count, dem.within_extent)
    summary = None
    if is_elevation and valid_count:
        summary = ElevationSummary(minimum, maximum, total / valid_count)
    return coverage, summary


def _burn_aoi(dataset: gdal.Dataset, aoi: QgsGeometry) -> None:
    srs = dataset.GetSpatialRef()
    with ogr.GetDriverByName("MEM").CreateDataSource("") as vectors:
        layer = vectors.CreateLayer("aoi", srs)
        feature = ogr.Feature(layer.GetLayerDefn())
        feature.SetGeometry(ogr.CreateGeometryFromWkb(bytes(aoi.asWkb())))
        layer.CreateFeature(feature)
        gdal.RasterizeLayer(dataset, [1], layer, burn_values=[1])
