"""聚合逻辑测试。"""

import unittest

from climate_clock import aggregate
from climate_clock.models import DailySeries
from tests.support import make_series


class TestMonthlyNormals(unittest.TestCase):
    def test_basic_values(self):
        normals = aggregate.monthly_normals(make_series((2020, 2021)), 2020, 2021)
        self.assertEqual(len(normals.months), 12)
        self.assertEqual(normals.months[0].tmean, 5.0)
        self.assertEqual(normals.months[0].precip, 10.0)
        self.assertEqual(normals.annual_mean_temp, 5.0)
        self.assertEqual(normals.annual_precip, 780.0)
        self.assertEqual(normals.period, "2020–2021")

    def test_multiple_days_averaged(self):
        normals = aggregate.monthly_normals(make_series((2020, 2020), days_per_month=3), 2020, 2020)
        self.assertEqual(normals.months[0].tmean, 5.0)
        # 每月 3 天，每天 10mm，月总量 30mm
        self.assertEqual(normals.months[0].precip, 30.0)

    def test_missing_values_counted(self):
        series = make_series((2020, 2020))
        tmax = list(series.tmax)
        precip = list(series.precip)
        tmax[0] = None
        precip[5] = None
        broken = DailySeries(series.dates, tuple(tmax), series.tmin, tuple(precip))
        normals = aggregate.monthly_normals(broken, 2020, 2020)
        self.assertEqual(normals.missing_days, 2)
        self.assertIsNone(normals.months[0].tmean)
        self.assertIsNone(normals.months[5].precip)

    def test_invalid_dates_skipped(self):
        series = DailySeries(
            dates=("2020-01-01", "bad-date", "2020-13-01", "2020-02-01"),
            tmax=(10.0, 10.0, 10.0, 10.0),
            tmin=(0.0, 0.0, 0.0, 0.0),
            precip=(1.0, 1.0, 1.0, 1.0),
        )
        normals = aggregate.monthly_normals(series)
        self.assertEqual(normals.missing_days, 2)
        self.assertEqual(normals.months[0].tmean, 5.0)
        self.assertEqual(normals.months[1].tmean, 5.0)

    def test_year_inference(self):
        normals = aggregate.monthly_normals(make_series((2018, 2019)))
        self.assertEqual((normals.start_year, normals.end_year), (2018, 2019))

    def test_all_missing(self):
        series = DailySeries(
            dates=("2020-01-01",),
            tmax=(None,), tmin=(None,), precip=(None,),
        )
        normals = aggregate.monthly_normals(series, 2020, 2020)
        self.assertIsNone(normals.annual_mean_temp)
        self.assertIsNone(normals.annual_precip)
        self.assertEqual(normals.missing_days, 1)

    def test_length_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            DailySeries(("2020-01-01",), (1.0,), (0.0, 0.0), (2.0,))

    def test_rows_serialization(self):
        normals = aggregate.monthly_normals(make_series((2020, 2020)), 2020, 2020)
        rows = normals.rows()
        self.assertEqual(rows[0]["label"], "1月")
        self.assertIn(rows[0]["wet"], ("湿润", "干旱", "—"))

    def test_tavg_used_when_extremes_missing(self):
        """只报 TAVG 的站也要能算出月均温（中国站常见）。

        最高/最低温留空、只给日平均气温时，月均温来自 TAVG，
        而月均最高/最低温保持缺测，不能拿 TAVG 冒充。
        """
        series = make_series((2020, 2020), days_per_month=2)
        n = len(series.dates)
        only_avg = DailySeries(
            dates=series.dates,
            tmax=(None,) * n, tmin=(None,) * n, precip=series.precip,
            tavg=tuple(7.0 for _ in range(n)),
        )
        normals = aggregate.monthly_normals(only_avg, 2020, 2020)
        self.assertEqual(normals.months[0].tmean, 7.0)
        self.assertIsNone(normals.months[0].tmax)
        self.assertIsNone(normals.months[0].tmin)
        self.assertEqual(normals.annual_mean_temp, 7.0)

    def test_tavg_wins_over_extremes(self):
        """有日平均气温时优先用它，不用 (tmax+tmin)/2。

        TAVG 是台站直接统计的日均值，跨年份口径一致；TMAX/TMIN 常只有
        近年才有，混着算会在交界处接出一条台阶。
        """
        series = make_series((2020, 2020), days_per_month=2)   # tmax 10 / tmin 0
        n = len(series.dates)
        mixed = DailySeries(
            dates=series.dates, tmax=series.tmax, tmin=series.tmin,
            precip=series.precip, tavg=tuple(7.0 for _ in range(n)),
        )
        normals = aggregate.monthly_normals(mixed, 2020, 2020)
        self.assertEqual(normals.months[0].tmean, 7.0)          # 不是 5.0
        self.assertEqual(normals.months[0].tmax, 10.0)         # 两端仍取实测
        self.assertEqual(normals.months[0].tmin, 0.0)

    def test_temp_and_precip_ratios_are_separate(self):
        """气温够、降水不够的月份仍要丢弃，否则月总量会算低。"""
        series = make_series((2020, 2020), days_per_month=10)
        n = len(series.dates)
        precip = list(series.precip)
        for index in range(0, n, 2):        # 一半的日子缺降水
            precip[index] = None
        holed = DailySeries(series.dates, series.tmax, series.tmin, tuple(precip),
                            tavg=tuple(5.0 for _ in range(n)))
        strict = aggregate.monthly_normals(
            holed, 2020, 2020, min_temp_ratio=0.9, min_precip_ratio=0.9)
        self.assertIsNone(strict.months[0].precip)
        # 降水要求放宽后，气温与降水都还能出结果
        loose = aggregate.monthly_normals(
            holed, 2020, 2020, min_temp_ratio=0.9, min_precip_ratio=0.3)
        self.assertIsNotNone(loose.months[0].precip)

    def test_month_year_counts_accepts_tavg(self):
        series = make_series((2020, 2021), days_per_month=1)
        n = len(series.dates)
        only_avg = DailySeries(
            dates=series.dates,
            tmax=(None,) * n, tmin=(None,) * n, precip=series.precip,
            tavg=tuple(6.0 for _ in range(n)),
        )
        self.assertEqual(aggregate.month_year_counts(only_avg)[0], 2)


class TestCompleteYears(unittest.TestCase):
    """整年 12 个月都完整的年份才是可用年份（缺年份不否掉站点）。"""

    def test_all_months_complete(self):
        series = make_series((2019, 2021), days_per_month=1)
        self.assertEqual(aggregate.complete_years(series), (2019, 2020, 2021))

    def test_one_missing_month_breaks_the_year(self):
        series = make_series((2019, 2021), days_per_month=1)
        keep = [i for i, d in enumerate(series.dates) if not d.startswith("2020-06")]
        trimmed = DailySeries(
            dates=tuple(series.dates[i] for i in keep),
            tmax=tuple(series.tmax[i] for i in keep),
            tmin=tuple(series.tmin[i] for i in keep),
            precip=tuple(series.precip[i] for i in keep),
        )
        self.assertEqual(aggregate.complete_years(trimmed), (2019, 2021))

    def test_drop_from_lets_current_year_count(self):
        """当年当前月被整月剔除后，今年仍该算作完整年（否则永远用不上今年）。"""
        series = make_series((2026, 2026), days_per_month=1)
        self.assertEqual(aggregate.complete_years(series, drop_from=(2026, 7)),
                         (2026,))
        # 数据齐全时，有没有 drop_from 都该判为完整年
        self.assertEqual(aggregate.complete_years(series), (2026,))

    def test_only_years_limits_normals(self):
        """only_years 只让完整年份参与平均，半截年份不会拉偏气候态。"""
        series = make_series((2019, 2020), days_per_month=1)
        n = len(series.dates)
        tmax = tuple(10.0 if d.startswith("2019") else 100.0
                     for d in series.dates)
        two_years = DailySeries(series.dates, tmax, (0.0,) * n,
                                series.precip)
        self.assertEqual(len(series.dates), n)
        limited = aggregate.monthly_normals(two_years, 2019, 2020,
                                           only_years={2019})
        self.assertEqual(limited.months[0].tmean, 5.0)
        both = aggregate.monthly_normals(two_years, 2019, 2020)
        self.assertEqual(both.months[0].tmean, 27.5)


if __name__ == "__main__":
    unittest.main()
