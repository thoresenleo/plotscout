# SPDX-License-Identifier: GPL-3.0-or-later
"""Load the sun data of a study and compute shadows and sun hours from it.

Everything here runs on plain files and arrays, so it can run in a task.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timezone
from math import atan2, degrees
from pathlib import Path
from uuid import uuid4

import numpy as np
from osgeo import gdal, osr

from ..analysis.shadow import (
    Horizon, SunStep, horizon_from_grid, shadow_mask, sun_hours,
)
from ..analysis.sun import SunPosition, day_samples, sun_position, to_local
from ..contracts import RunError, RunErrorCode
from ..providers.tirol import ATTRIBUTION, HORIZONTAL_CRS, LICENSE_URL, SUN_BUFFER_M

SHADOW_NODATA = 255
HOURS_NODATA = -9999.0
# Result rasters keep this much of the surroundings around the study area.
KEEP_BUFFER_M = SUN_BUFFER_M / 2
# The mountain skyline is seen from this far above the ground at the centre.
OBSERVER_ABOVE_M = 2.0
CREDIT = f"{ATTRIBUTION} (CC BY 4.0), modified"


@dataclass(frozen=True)
class Grid:
    """A north-up elevation raster in EPSG:31254 with gaps as NaN."""

    heights: np.ndarray
    transform: tuple[float, float, float, float, float, float]

    @property
    def cell(self) -> float:
        return self.transform[1]

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        left, step, _, top, _, _ = self.transform
        rows, columns = self.heights.shape
        return left, top - rows * step, left + columns * step, top

    @property
    def centre(self) -> tuple[float, float]:
        xmin, ymin, xmax, ymax = self.bounds
        return (xmin + xmax) / 2, (ymin + ymax) / 2

    def window(self, margin: float) -> tuple[slice, slice]:
        """Cells left after removing a margin in metres from every edge."""
        cells = int(margin / self.cell)
        rows, columns = self.heights.shape
        if 2 * cells >= min(rows, columns):
            cells = 0
        return slice(cells, rows - cells), slice(cells, columns - cells)

    def shifted(self, window: tuple[slice, slice]) -> tuple[float, ...]:
        left, step, _, top, _, _ = self.transform
        rows, columns = window
        return left + columns.start * step, step, 0.0, top - rows.start * step, 0.0, -step


@dataclass(frozen=True)
class SunData:
    """The elevation files a finished run left for the sun calculation."""

    terrain: Path
    surface: Path
    horizon: Path | None

    @classmethod
    def in_directory(cls, directory: Path) -> "SunData | None":
        terrain, surface = directory / "sun_terrain.tif", directory / "sun_surface.tif"
        if not terrain.is_file() or not surface.is_file():
            return None
        horizon = directory / "horizon.tif"
        return cls(terrain, surface, horizon if horizon.is_file() else None)

    @property
    def directory(self) -> Path:
        return self.surface.parent


@dataclass(frozen=True)
class Location:
    """Where the sun stands above the site, in map terms."""

    latitude: float
    longitude: float
    # Grid azimuth of true north, the meridian convergence with its sign flipped.
    north_bearing: float

    def position(self, when: datetime) -> SunPosition:
        return sun_position(when, self.latitude, self.longitude)

    def grid_azimuth(self, azimuth: float) -> float:
        return (azimuth + self.north_bearing) % 360


@dataclass(frozen=True)
class Site:
    terrain: Grid
    surface: Grid
    horizon: Horizon | None
    location: Location


def load_grid(path: Path) -> Grid:
    if not path.is_file():
        raise RunError(RunErrorCode.MISSING_DATA)
    try:
        with gdal.ExceptionMgr(), gdal.Open(str(path)) as raster:
            band = raster.GetRasterBand(1)
            values = band.ReadAsArray().astype(np.float64)
            nodata = band.GetNoDataValue()
            transform = raster.GetGeoTransform()
            crs = raster.GetSpatialRef()
            code = None if crs is None else crs.GetAuthorityCode(None)
    except RuntimeError as error:
        raise RunError(RunErrorCode.INVALID_RASTER) from error
    if (
        code != HORIZONTAL_CRS.split(":")[1]
        or transform[2] or transform[4]
        or transform[1] <= 0 or abs(transform[1] + transform[5]) > 1e-9
    ):
        raise RunError(RunErrorCode.INVALID_RASTER)
    gaps = ~np.isfinite(values)
    if nodata is not None:
        gaps |= values == nodata
    values[gaps] = np.nan
    return Grid(values, tuple(transform))


def locate(x: float, y: float) -> Location:
    """Geographic position of a point in EPSG:31254 and its grid north."""
    source, target = osr.SpatialReference(), osr.SpatialReference()
    source.ImportFromEPSG(31254)
    target.ImportFromEPSG(4326)
    for reference in (source, target):
        reference.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    there = osr.CoordinateTransformation(source, target)
    back = osr.CoordinateTransformation(target, source)
    longitude, latitude = there.TransformPoint(x, y)[:2]
    here = back.TransformPoint(longitude, latitude)
    north = back.TransformPoint(longitude, latitude + 0.001)
    bearing = degrees(atan2(north[0] - here[0], north[1] - here[1]))
    return Location(latitude, longitude, bearing)


def load_site(data: SunData) -> Site:
    terrain, surface = load_grid(data.terrain), load_grid(data.surface)
    if terrain.heights.shape != surface.heights.shape or not np.allclose(
        terrain.transform, surface.transform
    ):
        raise RunError(RunErrorCode.INVALID_RASTER)
    if not np.isfinite(surface.heights).any():
        raise RunError(RunErrorCode.NO_COVERAGE)
    x, y = surface.centre
    horizon = None
    if data.horizon is not None:
        far = load_grid(data.horizon)
        ground = terrain.heights[terrain.window(KEEP_BUFFER_M)]
        known = ground[np.isfinite(ground)]
        if known.size:
            xmin, ymin, xmax, ymax = surface.bounds
            horizon = horizon_from_grid(
                far.heights, far.transform, x, y,
                float(np.median(known)) + OBSERVER_ABOVE_M,
                max(min(xmax - xmin, ymax - ymin) / 2, far.cell),
            )
    return Site(terrain, surface, horizon, locate(x, y))


def sun_steps(site: Site, day: date, step_minutes: float) -> list[SunStep]:
    location = site.location
    return [
        SunStep(
            location.grid_azimuth(sample.position.azimuth),
            sample.position.apparent_elevation,
            sample.hours,
        )
        for sample in day_samples(day, location.latitude, location.longitude, step_minutes)
    ]


@dataclass(frozen=True)
class Shadow:
    """One moment: 1 shaded, 0 sunlit, SHADOW_NODATA where the model has gaps."""

    cells: np.ndarray
    position: SunPosition
    below_horizon: bool
    behind_mountains: bool


def shadow_at(
    site: Site, when: datetime, surface: np.ndarray | None = None,
    canceled: Callable[[], bool] = lambda: False,
) -> Shadow | None:
    surface = site.surface.heights if surface is None else surface
    position = site.location.position(when)
    azimuth = site.location.grid_azimuth(position.azimuth)
    below = position.apparent_elevation <= 0
    mountains = not below and site.horizon is not None and site.horizon.hides(
        azimuth, position.apparent_elevation
    )
    valid = np.isfinite(surface)
    if below or mountains:
        cells = valid.astype(np.uint8)
    else:
        cells = shadow_mask(
            surface, site.surface.cell, azimuth, position.apparent_elevation, canceled
        ).astype(np.uint8)
    if canceled():
        return None
    cells[~valid] = SHADOW_NODATA
    return Shadow(cells, position, below, mountains)


def hours_on(
    site: Site, day: date, step_minutes: float, surface: np.ndarray | None = None,
    canceled: Callable[[], bool] = lambda: False,
    progress: Callable[[float], None] = lambda _percent: None,
) -> np.ndarray | None:
    surface = site.surface.heights if surface is None else surface
    return sun_hours(
        surface, site.surface.cell, sun_steps(site, day, step_minutes),
        site.horizon, canceled, progress,
    )


def new_result_directory(root: Path, kind: str) -> Path:
    """A fresh folder for one calculation. Earlier results are never replaced."""
    stamp = datetime.now(timezone.utc)
    directory = root / f"plotscout-{kind}-{stamp:%Y%m%d-%H%M%S}-{uuid4().hex[:6]}"
    try:
        directory.mkdir(parents=True, exist_ok=False)
    except OSError as error:
        raise RunError(RunErrorCode.OUTPUT) from error
    return directory


def write_raster(
    path: Path, values: np.ndarray, transform: tuple[float, ...], *, nodata: float,
    description: str,
) -> None:
    """Write a byte or float GeoTIFF in EPSG:31254 with its credit as a tag."""
    crs = osr.SpatialReference()
    crs.ImportFromEPSG(31254)
    byte = values.dtype == np.uint8
    if not byte:
        values = np.where(np.isfinite(values), values, nodata).astype(np.float32)
    try:
        with gdal.ExceptionMgr():
            raster = gdal.GetDriverByName("GTiff").Create(
                str(path), values.shape[1], values.shape[0], 1,
                gdal.GDT_Byte if byte else gdal.GDT_Float32, options=["COMPRESS=DEFLATE"],
            )
            raster.SetGeoTransform(transform)
            raster.SetSpatialRef(crs)
            raster.SetMetadata({"ATTRIBUTION": CREDIT, "DESCRIPTION": description,
                                "LICENSE": LICENSE_URL})
            band = raster.GetRasterBand(1)
            band.SetNoDataValue(nodata)
            band.WriteArray(values)
            raster.FlushCache()
            del band, raster
    except (OSError, RuntimeError) as error:
        raise RunError(RunErrorCode.OUTPUT) from error


def write_json(path: Path, content: dict) -> None:
    try:
        path.write_text(
            json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    except OSError as error:
        raise RunError(RunErrorCode.OUTPUT) from error


@dataclass(frozen=True)
class SunResult:
    """Files of one sun calculation and the numbers the dock reports."""

    directory: Path
    raster: Path
    day: date
    when: datetime | None = None
    position: SunPosition | None = None
    below_horizon: bool = False
    behind_mountains: bool = False
    share_shaded: float = 0.0
    median_hours: float = 0.0
    maximum_hours: float = 0.0
    skyline: bool = True


def _inner(site: Site, values: np.ndarray) -> tuple[np.ndarray, tuple[float, ...]]:
    window = site.surface.window(KEEP_BUFFER_M)
    return values[window], site.surface.shifted(window)


def _provenance(site: Site, data: SunData) -> dict:
    return {
        "credit": CREDIT,
        "license": LICENSE_URL,
        "horizontal_crs": HORIZONTAL_CRS,
        "latitude": round(site.location.latitude, 6),
        "longitude": round(site.location.longitude, 6),
        "grid_north_bearing_deg": round(site.location.north_bearing, 4),
        "cell_m": site.surface.cell,
        "mountain_skyline": site.horizon is not None,
        "source_run": data.directory.name,
        "method": (
            "Sun position after NOAA/Meeus with refraction. Each cell of the surface "
            "model is shaded if the model rises above the line to the sun. Distant "
            "mountains are taken from a 20 m terrain grid as one skyline for the site. "
            "Clouds are not considered."
        ),
    }


def compute_shadow(
    data: SunData, root: Path, when: datetime,
    canceled: Callable[[], bool], progress: Callable[[float], None],
) -> SunResult | None:
    site = load_site(data)
    progress(20)
    shadow = shadow_at(site, when, canceled=canceled)
    if shadow is None:
        return None
    local = to_local(when)
    cells, transform = _inner(site, shadow.cells)
    known = cells != SHADOW_NODATA
    share = float(np.mean(cells[known] == 1)) if known.any() else 0.0
    directory = new_result_directory(root, "shadow")
    raster = directory / f"shadow_{local:%Y-%m-%d_%H%M}.tif"
    write_raster(raster, cells, transform, nodata=SHADOW_NODATA,
                 description="Shadow (1) and sunlight (0)")
    write_json(directory / "sun.json", {
        **_provenance(site, data),
        "local_time": local.isoformat(timespec="minutes"),
        "sun_azimuth_deg": round(shadow.position.azimuth, 2),
        "sun_elevation_deg": round(shadow.position.apparent_elevation, 2),
        "behind_mountains": shadow.behind_mountains,
    })
    progress(100)
    return SunResult(
        directory, raster, local.date(), when=local, position=shadow.position,
        below_horizon=shadow.below_horizon, behind_mountains=shadow.behind_mountains,
        share_shaded=share, skyline=site.horizon is not None,
    )


def compute_sun_hours(
    data: SunData, root: Path, day: date, step_minutes: float,
    canceled: Callable[[], bool], progress: Callable[[float], None],
) -> SunResult | None:
    site = load_site(data)
    hours = hours_on(site, day, step_minutes, canceled=canceled, progress=progress)
    if hours is None:
        return None
    hours, transform = _inner(site, hours)
    known = hours[np.isfinite(hours)]
    directory = new_result_directory(root, "sunhours")
    raster = directory / f"sun_hours_{day:%Y-%m-%d}.tif"
    write_raster(raster, hours, transform, nodata=HOURS_NODATA,
                 description="Hours of direct sun on the day without clouds")
    write_json(directory / "sun.json", {
        **_provenance(site, data), "date": day.isoformat(), "step_minutes": step_minutes,
    })
    return SunResult(
        directory, raster, day,
        median_hours=float(np.median(known)) if known.size else 0.0,
        maximum_hours=float(known.max()) if known.size else 0.0,
        skyline=site.horizon is not None,
    )
