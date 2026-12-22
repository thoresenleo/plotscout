# SPDX-License-Identifier: GPL-3.0-or-later
"""Cast shadows over a north-up height grid and add up sun hours.

Grids are arrays with row 0 in the north and square cells in metres. NaN marks
missing data: it casts no shadow and stays NaN in results. Azimuths are
clockwise from grid north.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from math import cos, degrees, floor, hypot, pi, radians, sin, tan

import numpy as np

# Height noise of the laser models. An obstacle must rise this much above the
# line to the sun.
TOLERANCE_M = 0.1
EARTH_RADIUS_M = 6_371_000
# Share of the curvature that refraction bends back.
TERRESTRIAL_REFRACTION = 0.13
HORIZON_BINS = 720


@dataclass(frozen=True, slots=True)
class SunStep:
    """One sun position in grid terms and the hours it stands for."""

    azimuth: float
    elevation: float
    hours: float


@dataclass(frozen=True, slots=True)
class Horizon:
    """Elevation angle of the distant skyline for equally spaced grid azimuths."""

    angles: np.ndarray

    def angle(self, azimuth: float) -> float:
        count = len(self.angles)
        position = (azimuth % 360) / 360 * count
        low = floor(position)
        share = position - low
        return float(
            self.angles[low % count] * (1 - share) + self.angles[(low + 1) % count] * share
        )

    def hides(self, azimuth: float, elevation: float) -> bool:
        return elevation <= self.angle(azimuth)


def shadow_mask(
    surface: np.ndarray,
    cell_m: float,
    azimuth: float,
    elevation: float,
    canceled: Callable[[], bool] = lambda: False,
) -> np.ndarray:
    """True where the surface lies in the shadow of another part of the grid.

    From every cell a line runs towards the sun, one cell per step along the
    dominant direction. The cell is shaded if the surface rises above that line.
    """
    if not cell_m > 0:
        raise ValueError("The cell size must be positive")
    rows, columns = surface.shape
    if elevation <= 0:
        return np.isfinite(surface)
    shaded = np.zeros(surface.shape, dtype=bool)
    valid = np.isfinite(surface)
    if elevation >= 90 or not valid.any():
        return shaded
    heights = np.where(valid, surface, -np.inf).astype(np.float32)
    lowest = float(np.min(surface[valid]))
    relief = float(np.max(surface[valid])) - lowest
    # Heights above the lowest point keep single precision exact to millimetres.
    heights -= np.float32(lowest)
    threshold = np.where(valid, heights + np.float32(TOLERANCE_M), np.inf).astype(np.float32)

    east, north = sin(radians(azimuth)), cos(radians(azimuth))
    scale = max(abs(east), abs(north))
    column_step, row_step = east / scale, -north / scale
    rise = cell_m / scale * tan(radians(elevation))
    for k in range(1, max(rows, columns)):
        climbed = k * rise
        if climbed > relief or canceled():
            break
        row, column = floor(k * row_step + 0.5), floor(k * column_step + 0.5)
        if abs(row) >= rows or abs(column) >= columns:
            break
        observer = (
            slice(max(0, -row), rows - max(0, row)),
            slice(max(0, -column), columns - max(0, column)),
        )
        obstacle = (
            slice(max(0, row), rows - max(0, -row)),
            slice(max(0, column), columns - max(0, -column)),
        )
        shaded[observer] |= heights[obstacle] > threshold[observer] + np.float32(climbed)
    return shaded


def sun_hours(
    surface: np.ndarray,
    cell_m: float,
    steps: Sequence[SunStep],
    horizon: Horizon | None = None,
    canceled: Callable[[], bool] = lambda: False,
    progress: Callable[[float], None] = lambda _percent: None,
) -> np.ndarray | None:
    """Hours of direct sun per cell for the given steps. None when canceled."""
    valid = np.isfinite(surface)
    hours = np.zeros(surface.shape, dtype=np.float32)
    for index, step in enumerate(steps):
        if canceled():
            return None
        if step.elevation > 0 and not (
            horizon is not None and horizon.hides(step.azimuth, step.elevation)
        ):
            shaded = shadow_mask(surface, cell_m, step.azimuth, step.elevation, canceled)
            hours[~shaded] += np.float32(step.hours)
        progress(100 * (index + 1) / len(steps))
    if canceled():
        return None
    hours[~valid] = np.nan
    return hours


def horizon_from_grid(
    heights: np.ndarray,
    geotransform: Sequence[float],
    x: float,
    y: float,
    observer_height: float,
    near_m: float,
) -> Horizon:
    """Skyline seen from one point over a coarse terrain grid.

    Terrain closer than near_m is left to the detailed shadow grid. Earth
    curvature and refraction lower distant ground.
    """
    left, step, _, top, _, _ = geotransform
    rows, columns = heights.shape
    corners = [
        (left + column * step, top - row * step)
        for row in (0, rows) for column in (0, columns)
    ]
    far_m = max(hypot(cx - x, cy - y) for cx, cy in corners)
    angles = np.full(HORIZON_BINS, 0.0)
    if far_m <= near_m:
        return Horizon(angles)
    distances = np.arange(max(near_m, step), far_m + step, step, dtype=np.float64)
    drop = distances**2 * (1 - TERRESTRIAL_REFRACTION) / (2 * EARTH_RADIUS_M)
    azimuths = np.arange(HORIZON_BINS) * (2 * pi / HORIZON_BINS)
    for index, azimuth in enumerate(azimuths):
        column = np.floor((x + distances * sin(azimuth) - left) / step).astype(np.int64)
        row = np.floor((top - y - distances * cos(azimuth)) / step).astype(np.int64)
        inside = (row >= 0) & (row < rows) & (column >= 0) & (column < columns)
        if not inside.any():
            continue
        values = heights[row[inside], column[inside]]
        known = np.isfinite(values)
        if not known.any():
            continue
        rise = values[known] - observer_height - drop[inside][known]
        angles[index] = max(0.0, degrees(float(np.max(np.arctan(rise / distances[inside][known])))))
    return Horizon(angles)

