# SPDX-License-Identifier: GPL-3.0-or-later
"""Sun position and Austrian civil time without third-party packages.

The position follows the NOAA solar calculator, which implements the low
precision formulas of J. Meeus, Astronomical Algorithms. Between 1950 and 2050
it stays within a few hundredths of a degree of JPL ephemerides, see
tests/analysis/test_sun.py.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from math import acos, asin, atan2, cos, degrees, pi, radians, sin, tan

# Upper limb on a level horizon, with standard refraction.
RISE_ELEVATION_DEG = -0.833


@dataclass(frozen=True, slots=True)
class SunPosition:
    """Azimuth clockwise from true north. Elevations above the level horizon."""

    azimuth: float
    elevation: float
    apparent_elevation: float


@dataclass(frozen=True, slots=True)
class SunSample:
    """A sun position that stands for a span of the day."""

    when: datetime
    position: SunPosition
    hours: float


def _utc(when: datetime) -> datetime:
    if when.tzinfo is None:
        raise ValueError("A time zone is required")
    return when.astimezone(timezone.utc)


def refraction(elevation: float) -> float:
    """Atmospheric lift in degrees for a geometric elevation (NOAA formula)."""
    if elevation > 85:
        return 0.0
    if elevation > 5:
        t = tan(radians(elevation))
        seconds = 58.1 / t - 0.07 / t**3 + 0.000086 / t**5
    elif elevation > -0.575:
        e = elevation
        seconds = 1735 + e * (-518.2 + e * (103.4 + e * (-12.79 + e * 0.711)))
    else:
        seconds = -20.772 / tan(radians(elevation))
    return seconds / 3600


def sun_position(when: datetime, latitude: float, longitude: float) -> SunPosition:
    """Position for an aware time, latitude north and longitude east in degrees."""
    when = _utc(when)
    julian_day = when.timestamp() / 86400 + 2440587.5
    t = (julian_day - 2451545.0) / 36525

    mean_longitude = (280.46646 + t * (36000.76983 + t * 0.0003032)) % 360
    anomaly = radians(357.52911 + t * (35999.05029 - 0.0001537 * t))
    eccentricity = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    center = (
        sin(anomaly) * (1.914602 - t * (0.004817 + 0.000014 * t))
        + sin(2 * anomaly) * (0.019993 - 0.000101 * t)
        + sin(3 * anomaly) * 0.000289
    )
    node = radians(125.04 - 1934.136 * t)
    apparent_longitude = radians(mean_longitude + center - 0.00569 - 0.00478 * sin(node))
    mean_obliquity = 23 + (26 + (
        21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))
    ) / 60) / 60
    obliquity = radians(mean_obliquity + 0.00256 * cos(node))
    declination = asin(sin(obliquity) * sin(apparent_longitude))

    y = tan(obliquity / 2) ** 2
    l0 = radians(mean_longitude)
    equation_of_time = 4 * degrees(
        y * sin(2 * l0)
        - 2 * eccentricity * sin(anomaly)
        + 4 * eccentricity * y * sin(anomaly) * cos(2 * l0)
        - 0.5 * y * y * sin(4 * l0)
        - 1.25 * eccentricity**2 * sin(2 * anomaly)
    )
    minutes = when.hour * 60 + when.minute + (when.second + when.microsecond / 1e6) / 60
    true_solar_time = (minutes + equation_of_time + 4 * longitude) % 1440
    hour_angle = radians(true_solar_time / 4 - 180)

    phi = radians(latitude)
    cos_zenith = sin(phi) * sin(declination) + cos(phi) * cos(declination) * cos(hour_angle)
    elevation = 90 - degrees(acos(max(-1.0, min(1.0, cos_zenith))))
    azimuth = (degrees(atan2(
        sin(hour_angle), cos(hour_angle) * sin(phi) - tan(declination) * cos(phi)
    )) + 180) % 360
    # The sun's parallax lowers it by up to 0.0024 degrees at the surface.
    elevation -= 0.00244 * cos(elevation * pi / 180)
    return SunPosition(azimuth, elevation, elevation + refraction(elevation))


def _last_sunday(year: int, month: int) -> date:
    last = date(year, month, 31)
    return last - timedelta(days=(last.weekday() + 1) % 7)


def austrian_offset(when: datetime) -> timedelta:
    """UTC offset in Austria for an aware time (EU summer time rule since 1996)."""
    when = _utc(when)
    begin = datetime.combine(_last_sunday(when.year, 3), datetime.min.time(), timezone.utc)
    end = datetime.combine(_last_sunday(when.year, 10), datetime.min.time(), timezone.utc)
    summer = begin + timedelta(hours=1) <= when < end + timedelta(hours=1)
    return timedelta(hours=2 if summer else 1)


def to_local(when: datetime) -> datetime:
    """Austrian wall clock time of an aware time."""
    when = _utc(when)
    return when.astimezone(timezone(austrian_offset(when)))


def from_local(local: datetime) -> datetime:
    """UTC of a naive Austrian wall clock time.

    The hour skipped in spring moves forward by one hour. Of the hour repeated
    in autumn the first, summer time occurrence is used.
    """
    if local.tzinfo is not None:
        return _utc(local)
    naive = local.replace(tzinfo=timezone.utc)
    summer = naive - timedelta(hours=2)
    if austrian_offset(summer) == timedelta(hours=2):
        return summer
    return naive - timedelta(hours=1)


def _crossing(low: datetime, high: datetime, latitude: float, longitude: float) -> datetime:
    """Bisect the moment the sun passes the rise elevation between two times."""
    rising = sun_position(low, latitude, longitude).elevation < RISE_ELEVATION_DEG
    while high - low > timedelta(seconds=1):
        middle = low + (high - low) / 2
        below = sun_position(middle, latitude, longitude).elevation < RISE_ELEVATION_DEG
        if below == rising:
            low = middle
        else:
            high = middle
    return low + (high - low) / 2


def daylight(day: date, latitude: float, longitude: float) -> tuple[datetime, datetime] | None:
    """Sunrise and sunset in UTC for an Austrian calendar day on a level horizon.

    Returns None if the sun does not rise and the whole day if it does not set.
    """
    start = from_local(datetime.combine(day, datetime.min.time()))
    end = from_local(datetime.combine(day + timedelta(days=1), datetime.min.time()))
    step = timedelta(minutes=10)
    moments = [start]
    while moments[-1] + step < end:
        moments.append(moments[-1] + step)
    moments.append(end)
    up = [
        sun_position(moment, latitude, longitude).elevation >= RISE_ELEVATION_DEG
        for moment in moments
    ]
    if not any(up):
        return None
    first = up.index(True)
    last = len(up) - 1 - up[::-1].index(True)
    sunrise = start if first == 0 else _crossing(
        moments[first - 1], moments[first], latitude, longitude
    )
    sunset = end if last == len(up) - 1 else _crossing(
        moments[last], moments[last + 1], latitude, longitude
    )
    return sunrise, sunset


def day_samples(
    day: date, latitude: float, longitude: float, step_minutes: float = 10,
) -> list[SunSample]:
    """Split the daylight of one day into equal spans, each sampled at its middle."""
    if not step_minutes > 0:
        raise ValueError("The time step must be positive")
    light = daylight(day, latitude, longitude)
    if light is None:
        return []
    sunrise, sunset = light
    total = (sunset - sunrise).total_seconds()
    count = max(1, round(total / (step_minutes * 60)))
    span = timedelta(seconds=total / count)
    samples = []
    for index in range(count):
        when = sunrise + span * (index + 0.5)
        samples.append(SunSample(
            when, sun_position(when, latitude, longitude), span.total_seconds() / 3600
        ))
    return samples
