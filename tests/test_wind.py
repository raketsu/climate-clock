"""风向统计测试。"""

import unittest

from climate_clock import wind
from climate_clock.models import DailySeries
from climate_clock.output.windrose import render_windrose


def wind_series(pairs):
    """pairs: [(风向, 风速), ...]"""
    dates = tuple(f"2020-01-{index + 1:02d}" for index in range(len(pairs)))
    return DailySeries(
        dates=dates,
        tmax=(10.0,) * len(pairs),
        tmin=(0.0,) * len(pairs),
        precip=(0.0,) * len(pairs),
        wind_dir=tuple(direction for direction, _ in pairs),
        wind_speed=tuple(speed for _, speed in pairs),
    )


class TestBins(unittest.TestCase):
    def test_sector_index(self):
        self.assertEqual(wind.sector_index(0), 0)
        self.assertEqual(wind.sector_index(22.5), 1)
        self.assertEqual(wind.sector_index(90), 4)
        self.assertEqual(wind.sector_index(180), 8)
        self.assertEqual(wind.sector_index(270), 12)
        self.assertEqual(wind.sector_index(359), 0)
        self.assertEqual(wind.sector_index(-10), 0)

    def test_speed_bin(self):
        self.assertEqual(wind.speed_bin(0.0), 0)
        self.assertEqual(wind.speed_bin(2.9), 0)
        self.assertEqual(wind.speed_bin(3.0), 1)
        self.assertEqual(wind.speed_bin(6.0), 2)
        self.assertEqual(wind.speed_bin(11.9), 3)
        self.assertEqual(wind.speed_bin(12.0), 4)
        self.assertEqual(wind.speed_bin(40.0), 4)


class TestStats(unittest.TestCase):
    def test_counts_and_dominant(self):
        series = wind_series([(0, 2), (10, 2), (0, 8), (90, 5), (180, 15)])
        stats = wind.wind_stats(series)
        self.assertEqual(stats.total, 5)
        self.assertEqual(stats.sectors[0], 3)   # 0° 与 10° 都落在“北”扇区
        self.assertEqual(stats.sectors[4], 1)   # 东
        self.assertEqual(stats.sectors[8], 1)   # 南
        self.assertEqual(stats.dominant_sector, 0)
        self.assertEqual(stats.dominant_label, "北风")
        self.assertEqual(stats.speeds[0], (2, 0, 1, 0, 0))  # 2,2 m/s 落在首档，8 m/s 落在 6–9 档
        self.assertAlmostEqual(stats.mean_speed, 6.4, places=1)

    def test_share(self):
        stats = wind.wind_stats(wind_series([(0, 2), (0, 2), (90, 2), (90, 2)]))
        self.assertAlmostEqual(stats.share(0), 0.5)
        self.assertAlmostEqual(stats.max_share(), 0.5)

    def test_missing_values_are_skipped(self):
        series = DailySeries(
            dates=("2020-01-01", "2020-01-02", "2020-01-03"),
            tmax=(1.0, 1.0, 1.0), tmin=(0.0, 0.0, 0.0), precip=(0.0, 0.0, 0.0),
            wind_dir=(None, 90, 90), wind_speed=(3.0, None, 5.0),
        )
        stats = wind.wind_stats(series)
        self.assertEqual(stats.total, 1)
        self.assertEqual(stats.sectors[4], 1)

    def test_no_wind_returns_none(self):
        series = DailySeries(dates=("2020-01-01",), tmax=(1.0,), tmin=(0.0,), precip=(0.0,))
        self.assertIsNone(wind.wind_stats(series))
        self.assertIsNone(wind.wind_stats(None))


class TestRose(unittest.TestCase):
    def test_renders_wedges(self):
        stats = wind.wind_stats(wind_series([(0, 2), (90, 5), (90, 15), (180, 8)]))
        svg = render_windrose(stats)
        self.assertTrue(svg.startswith("<svg"))
        self.assertEqual(svg.count("<path"), 4)         # 4 个非空风速档
        self.assertNotIn("nan", svg.lower())
        self.assertIn("北", svg)
        self.assertIn("主导风向", svg)

    def test_empty_returns_blank(self):
        self.assertEqual(render_windrose(None), "")

    def test_single_sector_full_radius(self):
        stats = wind.wind_stats(wind_series([(0, 2), (0, 2)]))
        svg = render_windrose(stats)
        self.assertIn("132.00", svg)   # 唯一扇区占满半径
        self.assertIn("100%", svg)


if __name__ == "__main__":
    unittest.main()
