# SPDX-License-Identifier: GPL-3.0-or-later
"""Load the sun data of a study and compute shadows and sun hours from it.

Everything here runs on plain files and arrays, so it can run in a task.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from math import atan2, degrees
from pathlib import Path
from uuid import uuid4

import numpy as np
from osgeo import gdal, osr

from ..analysis.shadow import (
    Horizon, SunStep, horizon_from_grid, shadow_mask, sun_hours,
)
from ..analysis.sun import SunPosition, day_samples, daylight, sun_position, to_local
from ..contracts import RunError, RunErrorCode
from ..design.building import (
    Design, Figures, burn_in, cells_inside, clean_ring, figures, shape_of,
)
from ..outputs.scene import SceneSummary, read_footprints, write_scene
from ..providers.tirol import ATTRIBUTION, HORIZONTAL_CRS, LICENSE_URL, SUN_BUFFER_M

SHADOW_NODATA = 255
HOURS_NODATA = -9999.0
# Result rasters keep this much of the surroundings around the study area.
KEEP_BUFFER_M = SUN_BUFFER_M / 2
# The mountain skyline is seen from this far above the ground at the centre.
OBSERVER_ABOVE_M = 2.0
# A loss of sun from this many hours a day counts as noticeable.
NOTICEABLE_HOURS = 0.5
# Ground this close to a neighbouring building counts as part of it.
NEIGHBOUR_MARGIN_M = 2.0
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
    horizon = None if data.horizon is None else _mountains(terrain, data.horizon)
    return Site(terrain, surface, horizon, locate(*surface.centre))


def _mountains(terrain: Grid, path: Path) -> Horizon | None:
    """The distant skyline seen from the middle of the loaded terrain."""
    far = load_grid(path)
    ground = terrain.heights[terrain.window(KEEP_BUFFER_M)]
    known = ground[np.isfinite(ground)]
    if not known.size:
        return None
    x, y = terrain.centre
    xmin, ymin, xmax, ymax = terrain.bounds
    return horizon_from_grid(
        far.heights, far.transform, x, y,
        float(np.median(known)) + OBSERVER_ABOVE_M,
        max(min(xmax - xmin, ymax - ymin) / 2, far.cell),
    )


def load_skyline(data: SunData) -> tuple[Horizon, Location] | None:
    """What is needed for the sun times over the mountains. None without their data."""
    if data.horizon is None:
        return None
    terrain = load_grid(data.terrain)
    horizon = _mountains(terrain, data.horizon)
    return None if horizon is None else (horizon, locate(*terrain.centre))


def direct_sun(
    horizon: Horizon, location: Location, day: date,
) -> tuple[datetime, datetime, bool] | None:
    """First and last minute of sun above the mountains, and whether they interrupt it."""
    light = daylight(day, location.latitude, location.longitude)
    if light is None:
        return None
    sunrise, sunset = light
    seen = []
    for minute in range(int((sunset - sunrise).total_seconds() // 60) + 1):
        position = location.position(sunrise + timedelta(minutes=minute))
        if not horizon.hides(location.grid_azimuth(position.azimuth), position.apparent_elevation):
            seen.append(minute)
    if not seen:
        return None
    return (
        sunrise + timedelta(minutes=seen[0]), sunrise + timedelta(minutes=seen[-1]),
        len(seen) < seen[-1] - seen[0] + 1,
    )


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


@dataclass(frozen=True)
class Impact:
    """What a design takes away from its surroundings on one day."""

    directory: Path
    loss: Path
    hours: Path
    new_shadow: Path
    day: date
    when: datetime
    figures: Figures
    # Ground and roofs outside the design that lose a noticeable amount of sun.
    lost_area_m2: float
    worst_loss_h: float
    # Shaded at the chosen time only because of the design.
    new_shadow_m2: float
    # None without a buildings layer.
    neighbours: int | None = None
    neighbours_affected: int | None = None
    neighbour_worst_h: float | None = None
    skyline: bool = True


def check_design_area(site: Site, design: Design) -> None:
    """The design must lie well inside the sun data, with room for shadows."""
    xmin, ymin, xmax, ymax = site.surface.bounds
    if not all(
        xmin + KEEP_BUFFER_M / 2 <= x <= xmax - KEEP_BUFFER_M / 2
        and ymin + KEEP_BUFFER_M / 2 <= y <= ymax - KEEP_BUFFER_M / 2
        for x, y in design.footprint
    ):
        raise RunError(RunErrorCode.OUTSIDE_DATA)


def neighbour_losses(
    site: Site, loss: np.ndarray, covered: np.ndarray,
    neighbours: list[tuple[tuple[float, float], ...]],
) -> list[float]:
    """Largest loss of sun on and around each building that the design leaves standing."""
    reach = int(np.ceil(NEIGHBOUR_MARGIN_M / site.surface.cell))
    worst = []
    for ring in neighbours:
        ring = clean_ring(ring)
        if len(ring) < 3:
            continue
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        margin = NEIGHBOUR_MARGIN_M
        box = (
            (min(xs) - margin, min(ys) - margin), (max(xs) + margin, min(ys) - margin),
            (max(xs) + margin, max(ys) + margin), (min(xs) - margin, max(ys) + margin),
        )
        found = cells_inside(box, site.surface.transform, loss.shape)
        outline = cells_inside(ring, site.surface.transform, loss.shape)
        if found is None or outline is None:
            continue
        window, _, _, _ = found
        near = np.zeros(loss.shape, dtype=bool)
        inner_window, mask, _, _ = outline
        near[inner_window] = mask
        if not near.any() or (near & covered).sum() > near.sum() / 2:
            # Replaced by the design.
            continue
        grown = near.copy()
        for _ in range(reach):
            step = grown.copy()
            step[1:] |= grown[:-1]
            step[:-1] |= grown[1:]
            step[:, 1:] |= grown[:, :-1]
            step[:, :-1] |= grown[:, 1:]
            grown = step
        values = loss[window][grown[window] & ~covered[window]]
        values = values[np.isfinite(values)]
        if values.size:
            worst.append(float(values.max()))
    return worst


def compute_impact(
    data: SunData, design: Design, neighbours: list | None, root: Path, day: date,
    when: datetime, step_minutes: float,
    canceled: Callable[[], bool], progress: Callable[[float], None],
) -> Impact | None:
    """Compare sun and shadow with and without the design."""
    site = load_site(data)
    check_design_area(site, design)
    result = figures(design, site.terrain.heights, site.terrain.transform)
    if result.ground_level_m is None:
        raise RunError(RunErrorCode.OUTSIDE_DATA)
    shape = shape_of(design, result.ground_level_m)
    built, covered = burn_in(shape, site.surface.heights, site.surface.transform)

    before = hours_on(site, day, step_minutes, canceled=canceled,
                      progress=lambda percent: progress(percent * 0.45))
    if before is None:
        return None
    after = hours_on(site, day, step_minutes, surface=built, canceled=canceled,
                     progress=lambda percent: progress(45 + percent * 0.45))
    if after is None:
        return None
    loss = np.maximum(before - after, 0)
    loss[covered] = np.nan
    now = shadow_at(site, when, canceled=canceled)
    then = shadow_at(site, when, surface=built, canceled=canceled)
    if now is None or then is None:
        return None
    new = ((then.cells == 1) & (now.cells == 0) & ~covered).astype(np.uint8)
    new[then.cells == SHADOW_NODATA] = SHADOW_NODATA

    worst = None if neighbours is None else neighbour_losses(site, loss, covered, neighbours)
    local = to_local(when)
    directory = new_result_directory(root, "design")
    loss_path = directory / f"sun_loss_{day:%Y-%m-%d}.tif"
    hours_path = directory / f"sun_hours_with_design_{day:%Y-%m-%d}.tif"
    shadow_path = directory / f"new_shadow_{local:%Y-%m-%d_%H%M}.tif"
    cell_area = site.surface.cell**2
    inner_loss, transform = _inner(site, loss)
    known = inner_loss[np.isfinite(inner_loss)]
    write_raster(loss_path, inner_loss, transform, nodata=HOURS_NODATA,
                 description="Hours of sun taken away by the design")
    write_raster(hours_path, _inner(site, after)[0], transform, nodata=HOURS_NODATA,
                 description="Hours of direct sun with the design, without clouds")
    inner_new = _inner(site, new)[0]
    write_raster(shadow_path, inner_new, transform, nodata=SHADOW_NODATA,
                 description="Shaded only because of the design")
    impact = Impact(
        directory, loss_path, hours_path, shadow_path, day, local, result,
        lost_area_m2=float(np.count_nonzero(known >= NOTICEABLE_HOURS - 1e-6)) * cell_area,
        worst_loss_h=float(known.max()) if known.size else 0.0,
        new_shadow_m2=float(np.count_nonzero(inner_new == 1)) * cell_area,
        neighbours=None if worst is None else len(worst),
        neighbours_affected=None if worst is None else sum(
            value >= NOTICEABLE_HOURS - 1e-6 for value in worst
        ),
        neighbour_worst_h=None if worst is None else max(worst, default=0.0),
        skyline=site.horizon is not None,
    )
    write_json(directory / "design.json", {
        **_provenance(site, data),
        "date": day.isoformat(), "local_time": local.isoformat(timespec="minutes"),
        "step_minutes": step_minutes, "design": design.as_dict(),
        "figures": {
            "footprint_m2": round(result.footprint_m2, 1),
            "gross_floor_area_m2": round(result.floor_area_m2, 1),
            "volume_above_m3": round(result.volume_above_m3, 1),
            "volume_below_m3": round(result.volume_below_m3, 1),
            "ground_floor_level_m": result.ground_level_m,
            "eaves_height_m": round(result.eaves_height_m, 2),
            "top_height_m": round(result.top_height_m, 2),
            "excavation_m3": None if result.cut_m3 is None else round(result.cut_m3, 1),
            "fill_m3": None if result.fill_m3 is None else round(result.fill_m3, 1),
        },
        "area_losing_sun_m2": round(impact.lost_area_m2, 1),
        "largest_loss_h": round(impact.worst_loss_h, 2),
        "new_shadow_at_time_m2": round(impact.new_shadow_m2, 1),
        "neighbouring_buildings": impact.neighbours,
        "neighbouring_buildings_affected": impact.neighbours_affected,
    })
    progress(100)
    return impact


def compute_scene(
    data: SunData | None, terrain_path: Path | None,
    buildings: tuple[Path, str | None] | None, design: Design | None, root: Path,
    keep_coordinates: bool,
    canceled: Callable[[], bool], progress: Callable[[float], None],
) -> SceneSummary | None:
    """Export the surroundings from the sun data, or else the study area terrain."""
    if data is not None:
        terrain = load_grid(data.terrain)
        surface = load_grid(data.surface).heights
        if surface.shape != terrain.heights.shape:
            raise RunError(RunErrorCode.INVALID_RASTER)
    elif terrain_path is not None:
        terrain = load_grid(terrain_path)
        surface = None
    else:
        raise RunError(RunErrorCode.MISSING_DATA)
    ground = None
    if design is not None:
        ground = figures(design, terrain.heights, terrain.transform).ground_level_m
        if ground is None:
            raise RunError(RunErrorCode.OUTSIDE_DATA)
    footprints = [] if buildings is None else read_footprints(*buildings)
    progress(20)
    directory = new_result_directory(root, "scene")
    return write_scene(
        directory, terrain.heights, terrain.transform, surface=surface,
        footprints=footprints, design=design, ground_level_m=ground,
        keep_coordinates=keep_coordinates, credit=f"{CREDIT} {LICENSE_URL}",
        canceled=canceled, progress=progress,
    )
