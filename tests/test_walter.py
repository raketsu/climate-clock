"""Walter-Lieth 换算与指标测试。"""

import unittest

from climate_clock import walter
from climate_clock.models import ClimateNormals, MonthNormal


def normals_from(tmean, precip):
    months = tuple(
        MonthNormal(month=i + 1, tmean=tmean, tmax=tmean + 5, tmin=tmean - 5, precip=precip)
        for i in range(12)
    )
    return ClimateNormals(months=months, start_year=2020, end_year=2020)


class TestConversion(unittest.TestCase):
    def test_below_limit(self):
        self.assertEqual(walter.precip_to_tcoord(20), 10.0)
        self.assertEqual(walter.precip_to_tcoord(0), 0.0)
        self.assertEqual(walter.precip_to_tcoord(100), 50.0)

    def test_above_limit(self):
        self.assertAlmostEqual(walter.precip_to_tcoord(200), 60.0)
        self.assertAlmostEqual(walter.precip_to_tcoord(300), 70.0)

    def test_roundtrip(self):
        for precip in (0, 20, 99, 100, 150, 400):
            self.assertAlmostEqual(walter.tcoord_to_precip(walter.precip_to_tcoord(precip)), precip)

    def test_none_passthrough(self):
        self.assertIsNone(walter.precip_to_tcoord(None))


class TestMetrics(unittest.TestCase):
    def test_all_wet(self):
        metrics = walter.metrics(normals_from(tmean=5, precip=50))
        self.assertEqual(metrics.wet_count, 12)
        self.assertEqual(metrics.dry_count, 0)
        self.assertEqual(metrics.regime, "全年湿润（perhumid）")

    def test_all_dry(self):
        metrics = walter.metrics(normals_from(tmean=25, precip=10))
        self.assertEqual(metrics.dry_count, 12)
        self.assertEqual(metrics.regime, "干旱（arid）")

    def test_semi_arid(self):
        months = []
        for i in range(12):
            dry = i < 4
            months.append(MonthNormal(
                month=i + 1,
                tmean=20,
                tmax=25, tmin=15,
                precip=10 if dry else 60,
            ))
        metrics = walter.metrics(ClimateNormals(tuple(months), 2020, 2020))
        self.assertEqual(metrics.dry_count, 4)
        self.assertEqual(metrics.regime, "半干旱（semi-arid）")

    def test_seasonal(self):
        months = []
        for i in range(12):
            months.append(MonthNormal(
                month=i + 1, tmean=20, tmax=25, tmin=15,
                precip=10 if i == 0 else 60,
            ))
        metrics = walter.metrics(ClimateNormals(tuple(months), 2020, 2020))
        self.assertEqual(metrics.dry_count, 1)
        self.assertEqual(metrics.regime, "季节性干旱（seasonally dry）")

    def test_frost_months(self):
        metrics = walter.metrics(normals_from(tmean=-3, precip=5))
        self.assertEqual(metrics.frost_months, tuple(range(1, 13)))

    def test_missing_months_ignored(self):
        months = (MonthNormal(1, None, None, None, None),) + tuple(
            MonthNormal(m, 20, 25, 15, 10) for m in range(2, 13)
        )
        metrics = walter.metrics(ClimateNormals(months, 2020, 2020))
        self.assertEqual(metrics.dry_count, 11)


if __name__ == "__main__":
    unittest.main()
