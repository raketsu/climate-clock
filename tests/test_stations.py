"""实测站（GHCN-Daily）索引与 CSV 解析测试。不联网。"""

import unittest

from climate_clock import stations
from climate_clock.errors import DataUnavailable

SAMPLE_CSV = (
    '"STATION","DATE","PRCP","TMAX","TMIN"\n'
    '"X0001","2020-01-01","0.0","2.0","-8.0"\n'
    '"X0001","2020-01-03","1.5","4.0","-1.0"\n'
    '"X0001","2020-01-04","","",""\n'
)


class TestIndex(unittest.TestCase):
    def test_index_loaded(self):
        self.assertGreater(stations.count(), 5000)

    def test_nearest_is_sorted_and_within_radius(self):
        hits = stations.nearest(29.14, 121.34, radius=300, limit=3)
        self.assertTrue(hits)
        distances = [distance for distance, _ in hits]
        self.assertEqual(distances, sorted(distances))
        self.assertTrue(all(0 <= d <= 300 for d in distances))

    def test_station_lookup_roundtrip(self):
        distance, site = stations.nearest(29.14, 121.34, radius=300, limit=1)[0]
        again = stations.station(site.id)
        self.assertIsNotNone(again)
        self.assertEqual(again.name, site.name)
        self.assertEqual((again.latitude, again.longitude),
                         (site.latitude, site.longitude))

    def test_unknown_station_returns_none(self):
        self.assertIsNone(stations.station("ZZZ00000000"))

    def test_cover_check(self):
        _, site = stations.nearest(29.14, 121.34, radius=300, limit=1)[0]
        self.assertTrue(site.covers(site.first_year, site.last_year))
        self.assertFalse(site.covers(site.last_year + 1, site.last_year + 2))

    def test_cover_allows_in_progress_end_year(self):
        """统计到“今年”时，清单只到去年不该被第一道门否掉。

        曾因此出现“所有城市都提示最近站未覆盖该时段”：end_year 取当前年，
        而索引里的 last_year 停在去年，covers() 全判 False。
        """
        site = stations.Station("X0001", "测试站", "中国", "China",
                                30.0, 120.0, 10.0, 1990, 2025)
        self.assertTrue(site.covers(2017, 2026))
        self.assertFalse(site.covers(2017, 2027))
        self.assertFalse(site.covers(2017, 2026, slack=0))
        # 站开测得比查询起点晚，仍然要否掉
        self.assertFalse(site.covers(1980, 2026))

    def test_end_date_never_in_future(self):
        today = stations.dt.date.today().isoformat()
        self.assertEqual(stations._end_date(2035), today)
        self.assertEqual(stations._end_date(2020), "2020-12-31")

    def test_offset_reports_direction(self):
        _, site = stations.nearest(29.14, 121.34, radius=300, limit=1)[0]
        distance, bearing, label = stations.offset(29.14, 121.34, site)
        self.assertGreater(distance, 0)
        self.assertTrue(0 <= bearing < 360)
        self.assertTrue(label)


class TestParseCsv(unittest.TestCase):
    def test_continuous_dates_and_missing(self):
        dates, tmax, tmin, precip, tavg = stations.parse_csv(SAMPLE_CSV, 2020, 2020)
        self.assertEqual(len(dates), 366)
        self.assertEqual(dates[0], "2020-01-01")
        self.assertEqual(tmax[0], 2.0)
        self.assertIsNone(tmax[1])          # 1 月 2 日缺行
        self.assertEqual(precip[2], 1.5)
        self.assertIsNone(tmax[3])          # 空值
        self.assertIsNone(precip[3])
        self.assertEqual(len(tavg), 366)    # 没有 TAVG 列时整列为缺测
        self.assertTrue(all(value is None for value in tavg))

    def test_empty_csv_raises(self):
        with self.assertRaises(DataUnavailable):
            stations.parse_csv("", 2020, 2020)

    def test_header_only_raises(self):
        with self.assertRaises(DataUnavailable):
            stations.parse_csv('"STATION","DATE","PRCP","TMAX","TMIN"\n', 2020, 2020)

    def test_unexpected_header_raises(self):
        with self.assertRaises(DataUnavailable):
            stations.parse_csv('"FOO","BAR"\n"1","2"\n', 2020, 2020)

    def test_sentinel_value_is_missing(self):
        text = ('"STATION","DATE","TMAX","TMIN","PRCP"\n'
                '"X","2020-01-01","-9999","-9999","-9999"\n')
        _, tmax, tmin, precip, _ = stations.parse_csv(text, 2020, 2020)
        self.assertIsNone(tmax[0])
        self.assertIsNone(tmin[0])
        self.assertIsNone(precip[0])


class TestParseGhcn(unittest.TestCase):
    """AWS 镜像的长表解析：中国站“有 TAVG、无 TMAX/TMIN”的情形。"""

    TEXT = (
        "ID,DATE,ELEMENT,DATA_VALUE,M_FLAG,Q_FLAG,S_FLAG,OBS_TIME\n"
        "CHM00054511,20200101,TAVG,15,,,X,1200\n"
        "CHM00054511,20200101,PRCP,0,,,X,1200\n"
        "CHM00054511,20200102,TAVG,-25,,,X,1200\n"
        "CHM00054511,20200102,PRCP,12,,,X,1200\n"
        "CHM00054511,20200103,TMAX,52,,,X,1200\n"
        "CHM00054511,20200103,TMIN,41,,,X,1200\n"
        "CHM00054511,20200103,PRCP,3,,,X,1200\n"
    )

    def test_tavg_column_is_kept(self):
        dates, tmax, tmin, precip, tavg = stations.parse_ghcn_csv(
            self.TEXT, 2020, 2020)
        self.assertEqual(tavg[0], 1.5)      # 0.1 ℃ -> ℃
        self.assertEqual(tavg[1], -2.5)     # 负值不能被当成缺测
        self.assertIsNone(tavg[2])          # 这天只有最高/最低温
        self.assertIsNone(tmax[0])
        self.assertEqual(tmax[2], 5.2)
        self.assertEqual(len(dates), 366)

    def test_quality_flag_still_rejected(self):
        text = "X,20200101,TAVG,15,,Q,X,1200\nX,20200101,PRCP,0,,,X,1200\n"
        _, _, _, _, tavg = stations.parse_ghcn_csv(text, 2020, 2020)
        self.assertIsNone(tavg[0])


if __name__ == "__main__":
    unittest.main()
