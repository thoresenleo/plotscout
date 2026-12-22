# SPDX-License-Identifier: GPL-3.0-or-later
"""Sun position against JPL Horizons and the NREL SPA example, and local time."""

import unittest
from datetime import date, datetime, timedelta, timezone

from plotscout.analysis.sun import (
    austrian_offset, day_samples, daylight, from_local, refraction, sun_position, to_local,
)

INNSBRUCK = (47.2692, 11.4041)

# NASA JPL Horizons, ephemeris DE441, queried 2026-12-23: observer table,
# quantity 4 (apparent azimuth and elevation, APPARENT=AIRLESS), geodetic site
# 11.4041 E, 47.2692 N, 0.6 km. Columns: UTC, azimuth, elevation without air.
HORIZONS = (
    ((2026, 3, 20, 7, 0), 108.617801, 16.262356),
    ((2026, 6, 21, 4, 0), 60.552652, 5.112571),
    ((2026, 6, 21, 10, 0), 140.804401, 61.720882),
    ((2026, 9, 23, 14, 30), 238.942709, 25.191606),
    ((2026, 12, 21, 7, 30), 130.685534, 3.419017),
    ((2026, 12, 21, 11, 0), 176.980474, 19.236145),
    ((2027, 2, 10, 13, 45), 215.667610, 21.275319),
    ((2030, 4, 15, 16, 0), 263.066637, 19.872088),
)
TOLERANCE_DEG = 0.02


class SunPositionTest(unittest.TestCase):
    def test_matches_jpl_horizons(self):
        for moment, azimuth, elevation in HORIZONS:
            with self.subTest(moment=moment):
                when = datetime(*moment, tzinfo=timezone.utc)
                position = sun_position(when, *INNSBRUCK)
                self.assertAlmostEqual(position.azimuth, azimuth, delta=TOLERANCE_DEG)
                self.assertAlmostEqual(position.elevation, elevation, delta=TOLERANCE_DEG)

    def test_matches_nrel_spa_example(self):
        # Reda and Andreas, NREL/TP-560-34302, appendix A.5, as reproduced in
        # the pvlib test suite: 2003-10-17 12:30:30 at UTC-7. e0 is the
        # topocentric elevation without refraction.
        when = datetime(2003, 10, 17, 19, 30, 30, tzinfo=timezone.utc)
        position = sun_position(when, 39.742476, -105.1786)
        self.assertAlmostEqual(position.azimuth, 194.340241, delta=TOLERANCE_DEG)
        self.assertAlmostEqual(position.elevation, 39.872046, delta=TOLERANCE_DEG)
        # The published 39.888378 includes refraction at 820 mbar and 11 C.
        self.assertAlmostEqual(position.apparent_elevation, 39.888378, delta=TOLERANCE_DEG)

    def test_time_zone_of_the_input_does_not_matter(self):
        utc = datetime(2026, 6, 21, 10, 0, tzinfo=timezone.utc)
        summer = datetime(2026, 6, 21, 12, 0, tzinfo=timezone(timedelta(hours=2)))
        self.assertEqual(sun_position(utc, *INNSBRUCK), sun_position(summer, *INNSBRUCK))

    def test_rejects_a_time_without_zone(self):
        with self.assertRaises(ValueError):
            sun_position(datetime(2026, 6, 21, 12, 0), *INNSBRUCK)

    def test_refraction_is_largest_at_the_horizon_and_never_negative_above_it(self):
        self.assertAlmostEqual(refraction(0), 0.48, delta=0.02)
        self.assertGreater(refraction(0), refraction(10))
        self.assertGreater(refraction(10), refraction(45))
        self.assertGreaterEqual(refraction(90), 0)


class AustrianTimeTest(unittest.TestCase):
    def test_summer_time_changes_on_the_last_sundays(self):
        def offset(*moment):
            return austrian_offset(datetime(*moment, tzinfo=timezone.utc)) / timedelta(hours=1)

        # 2026: 29 March and 25 October, each at 01:00 UTC.
        self.assertEqual(offset(2026, 3, 29, 0, 59), 1)
        self.assertEqual(offset(2026, 3, 29, 1, 0), 2)
        self.assertEqual(offset(2026, 10, 25, 0, 59), 2)
        self.assertEqual(offset(2026, 10, 25, 1, 0), 1)

    def test_local_time_round_trip_and_the_two_odd_hours(self):
        for moment in ((2026, 1, 15, 8, 30), (2026, 7, 1, 17, 0), (2026, 12, 21, 0, 0)):
            local = datetime(*moment)
            self.assertEqual(to_local(from_local(local)).replace(tzinfo=None), local)
        # 02:30 does not exist on 29 March and counts as 03:30.
        self.assertEqual(
            to_local(from_local(datetime(2026, 3, 29, 2, 30))).replace(tzinfo=None),
            datetime(2026, 3, 29, 3, 30),
        )
        # 02:30 happens twice on 25 October: the summer time one is used.
        self.assertEqual(
            from_local(datetime(2026, 10, 25, 2, 30)),
            datetime(2026, 10, 25, 0, 30, tzinfo=timezone.utc),
        )

    def test_agrees_with_the_system_time_zone_database(self):
        try:
            from zoneinfo import ZoneInfo
            vienna = ZoneInfo("Europe/Vienna")
        except (ImportError, KeyError):
            self.skipTest("No time zone database")
        moment = datetime(2026, 1, 1, tzinfo=timezone.utc)
        while moment.year < 2031:
            self.assertEqual(
                austrian_offset(moment), moment.astimezone(vienna).utcoffset(), moment
            )
            moment += timedelta(hours=13)


class DaylightTest(unittest.TestCase):
    def test_solstice_day_lengths_in_innsbruck(self):
        def hours(day):
            sunrise, sunset = daylight(day, *INNSBRUCK)
            return (sunset - sunrise).total_seconds() / 3600

        # Published day lengths for Innsbruck: about 15 h 55 min and 8 h 30 min.
        self.assertAlmostEqual(hours(date(2026, 6, 21)), 15.9, delta=0.2)
        self.assertAlmostEqual(hours(date(2026, 12, 21)), 8.5, delta=0.2)

    def test_sunrise_is_the_moment_the_upper_limb_appears(self):
        sunrise, sunset = daylight(date(2026, 3, 20), *INNSBRUCK)
        for moment in (sunrise, sunset):
            self.assertAlmostEqual(
                sun_position(moment, *INNSBRUCK).elevation, -0.833, delta=0.01
            )

    def test_polar_night_and_midnight_sun_do_not_fail(self):
        self.assertIsNone(daylight(date(2026, 12, 21), 80, 15))
        self.assertEqual(day_samples(date(2026, 12, 21), 80, 15), [])
        sunrise, sunset = daylight(date(2026, 6, 21), 80, 15)
        self.assertAlmostEqual((sunset - sunrise).total_seconds(), 86400, delta=1)

    def test_samples_cover_the_daylight_exactly(self):
        sunrise, sunset = daylight(date(2026, 6, 21), *INNSBRUCK)
        for step in (1, 10, 37, 5000):
            samples = day_samples(date(2026, 6, 21), *INNSBRUCK, step)
            self.assertAlmostEqual(
                sum(sample.hours for sample in samples),
                (sunset - sunrise).total_seconds() / 3600, places=6,
            )
            self.assertTrue(all(sunrise < sample.when < sunset for sample in samples))
        with self.assertRaises(ValueError):
            day_samples(date(2026, 6, 21), *INNSBRUCK, 0)


if __name__ == "__main__":
    unittest.main()
