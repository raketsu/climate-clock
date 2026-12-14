"""服务编排层测试。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from climate_clock import service, stations
from climate_clock.errors import ConfigError, DataUnavailable, LocationNotFound
from climate_clock.models import DailySeries, Location
from tests.support import temp_settings

SAMPLE = Path(__file__).resolve().parents[1] / "sample" / "beijing_2025_daily.json"


class ServiceTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = temp_settings(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class TestLocation(ServiceTestBase):
    def test_search_empty_raises(self):
        # 用世界索引里也不存在的词；「Atlantis」在南非有同名小镇，不能用作反例
        with patch("climate_clock.api.geocode", return_value=[]):
            with self.assertRaises(LocationNotFound):
                service.search_locations("zzqqnotaplace", settings=self.settings)

    def test_pick_out_of_range(self):
        locations = [Location(name="A", latitude=1, longitude=2)]
        with patch("climate_clock.api.geocode", return_value=locations):
            with self.assertRaises(LocationNotFound):
                service.resolve_location("A", settings=self.settings, pick=2)

    def test_pick_second(self):
        locations = [
            Location(name="A", latitude=1, longitude=2),
            Location(name="B", latitude=3, longitude=4),
        ]
        with patch("climate_clock.api.geocode", return_value=locations):
            selected = service.resolve_location("A", settings=self.settings, pick=1)
        self.assertEqual(selected.name, "B")


class TestSearchFallback(ServiceTestBase):
    def test_local_index_hit_skips_api(self):
        with patch("climate_clock.api.geocode") as mocked:
            locations = service.search_locations("海游", settings=self.settings)
        self.assertEqual(locations[0].name, "海游")
        self.assertEqual(locations[0].source, "local")
        mocked.assert_not_called()

    def test_county_suffix_uses_local(self):
        locations = service.search_locations("三门县", settings=self.settings)
        self.assertEqual(locations[0].name, "三门")
        self.assertEqual(locations[0].admin2, "台州市")

    def test_fallback_to_api(self):
        fake = [Location(name="Paris", latitude=48.85, longitude=2.35,
                         country="法国", source="open-meteo")]
        with patch("climate_clock.api.geocode", return_value=fake) as mocked:
            locations = service.search_locations("Paris", settings=self.settings)
        self.assertEqual(locations[0].source, "open-meteo")
        mocked.assert_called()

    def test_network_error_propagates(self):
        from climate_clock.errors import NetworkError

        with patch("climate_clock.api.geocode", side_effect=NetworkError("offline")):
            with self.assertRaises(NetworkError):
                service.search_locations("Atlantis", settings=self.settings)


class TestWorldNameFallback(ServiceTestBase):
    """Open-Meteo 查不到中文名时，用世界索引里的 Natural Earth 译名兜底。

    反例来自真实反馈：查「东京」得到黑龙江的「东京城」（数据点画在东北），
    查「大阪」拼音回退命中内蒙古的「Daban」，浏览器里没有 pypinyin 时直接报未找到。
    """

    def test_tokyo_beats_domestic_village(self):
        # 本地索引会命中「东京城」（PPLA4，人口 0），应被东京都替换
        with patch("climate_clock.api.geocode") as mocked:
            locations = service.search_locations("东京", settings=self.settings)
        self.assertEqual(locations[0].name, "东京")
        self.assertEqual(locations[0].country, "日本")
        self.assertAlmostEqual(locations[0].latitude, 35.69, places=1)
        mocked.assert_not_called()

    def test_osaka_without_api_and_without_pinyin(self):
        # 模拟浏览器环境：地理编码返回空，且没有拼音回退
        with patch("climate_clock.api.geocode", return_value=[]):
            locations = service.search_locations("大阪", settings=self.settings)
        self.assertEqual(locations[0].name, "大阪")
        self.assertEqual(locations[0].country, "日本")
        self.assertEqual(locations[0].source, "world")

    def test_small_domestic_name_kept(self):
        # 精确到「东京城」时不应再被替换成东京
        locations = service.search_locations("东京城", settings=self.settings)
        self.assertEqual(locations[0].name, "东京城")
        self.assertEqual(locations[0].admin1, "黑龙江")

    def test_upgrade_skips_prefix_match(self):
        # 前缀命中不足以替换，只有精确同名才升级
        small = Location(name="X", latitude=1, longitude=2, feature="PPL", population=0)
        self.assertIsNone(service._world_upgrade("Osak", [small]))

    def test_upgrade_keeps_major_candidate(self):
        # 已有首都级候选时不动
        big = Location(name="北京", latitude=39.9, longitude=116.4,
                       feature="PPLC", population=18_000_000)
        self.assertIsNone(service._world_upgrade("东京", [big]))

    def test_upgrade_ignores_unknown_term(self):
        small = Location(name="某村", latitude=1, longitude=2, feature="PPL", population=0)
        self.assertIsNone(service._world_upgrade("zzqqnotaplace", [small]))


class TestBuildResult(ServiceTestBase):
    def test_build(self):
        series = DailySeries(
            dates=("2020-01-01", "2020-02-01"),
            tmax=(10.0, 20.0), tmin=(0.0, 10.0), precip=(10.0, 20.0),
        )
        location = Location(name="测试城", latitude=1.0, longitude=2.0)
        with patch("climate_clock.api.fetch_daily", return_value=(series, True)):
            result = service.build_result(location, 2020, 2020, settings=self.settings)
        self.assertTrue(result.from_cache)
        self.assertEqual(result.title(), "测试城 气温与降水气候图")
        self.assertEqual(result.normals.period, "2020–2020")
        self.assertEqual(result.normals.months[0].tmean, 5.0)


class TestCoordinates(ServiceTestBase):
    def test_search_by_coords_returns_single_point(self):
        locations = service.search_locations("31.2304,121.4737", settings=self.settings)
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].source, "coords")
        self.assertAlmostEqual(locations[0].latitude, 31.2304)

    def test_label_near_known_place(self):
        label = service.coord_label(29.1236, 121.3734)
        self.assertTrue(label.endswith("附近"), label)

    def test_label_far_from_any_place(self):
        label = service.coord_label(0.0, -140.0)
        self.assertIn("°N", label)

    def test_provenance_uses_grid_coordinates(self):
        series = DailySeries(
            dates=("2020-01-01",),
            tmax=(10.0,), tmin=(0.0,), precip=(1.0,),
            grid_lat=29.0, grid_lon=121.25,
        )
        location = Location(name="三门附近", latitude=29.05, longitude=121.20,
                            source="coords")
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            result = service.build_result(location, 2020, 2020, settings=self.settings,
                                          query_point=(29.05, 121.20))
        provenance = result.provenance
        self.assertIsNotNone(provenance)
        self.assertEqual((provenance.data_lat, provenance.data_lon), (29.0, 121.25))
        self.assertGreater(provenance.distance_km, 5)
        self.assertEqual(provenance.reason, "坐标输入")
        self.assertTrue(provenance.data_point.endswith("°E"))
        self.assertIn("°", provenance.describe())

    def test_provenance_zero_distance_when_no_grid(self):
        series = DailySeries(dates=("2020-01-01",), tmax=(10.0,), tmin=(0.0,),
                             precip=(1.0,))
        location = Location(name="测试城", latitude=30.0, longitude=120.0)
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            result = service.build_result(location, 2020, 2020, settings=self.settings)
        self.assertEqual(result.provenance.distance_km, 0.0)
        self.assertEqual(result.provenance.offset_text, "同一点位")

    def test_provenance_names_data_point_with_admin_chain(self):
        series = DailySeries(dates=("2020-01-01",), tmax=(10.0,), tmin=(0.0,),
                             precip=(1.0,), grid_lat=29.1388, grid_lon=121.3448)
        location = Location(name="三门附近", latitude=29.1388, longitude=121.3448,
                            source="coords")
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            result = service.build_result(location, 2020, 2020, settings=self.settings,
                                          query_point=(29.1388, 121.3448))
        provenance = result.provenance
        self.assertEqual(provenance.data_name, "三门")
        self.assertEqual(provenance.data_county, "三门县")
        self.assertEqual(provenance.data_prefecture, "台州市")
        self.assertEqual(provenance.data_province, "浙江")
        self.assertEqual(provenance.data_country, "中国")
        self.assertEqual(provenance.data_label, "三门")
        # 乡/镇 → 县 → 地区 → 省 → 国家
        self.assertEqual(
            provenance.data_title, "三门（三门县 · 台州市 · 浙江 · 中国）"
        )
        self.assertIn("三门县", provenance.describe())
        self.assertIn("台州市", provenance.describe())

    def test_provenance_keeps_query_name_abroad(self):
        series = DailySeries(dates=("2020-01-01",), tmax=(10.0,), tmin=(0.0,),
                             precip=(1.0,), grid_lat=48.8574, grid_lon=2.3522)
        location = Location(name="Paris", latitude=48.8566, longitude=2.3522,
                            admin1="Île-de-France", country="法国", source="open-meteo")
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            result = service.build_result(location, 2020, 2020, settings=self.settings,
                                          query_point=(48.8566, 2.3522))
        provenance = result.provenance
        self.assertEqual(provenance.data_name, "巴黎（Paris）")
        self.assertEqual(provenance.data_prefecture, "法兰西岛（Île-de-France）")
        self.assertEqual(provenance.data_country, "法国（France）")
        self.assertTrue(provenance.data_foreign)
        self.assertEqual(provenance.data_title,
                         "巴黎（Paris） · 法兰西岛（Île-de-France） · 法国（France）")
        self.assertIn("法国（France）", provenance.describe())

    def test_provenance_without_name_falls_back_to_coordinates(self):
        series = DailySeries(dates=("2020-01-01",), tmax=(10.0,), tmin=(0.0,),
                             precip=(1.0,), grid_lat=0.0, grid_lon=-140.0)
        location = Location(name="0.0000°N, 140.0000°W", latitude=0.0,
                            longitude=-140.0, source="coords")
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            result = service.build_result(location, 2020, 2020, settings=self.settings,
                                          query_point=(0.0, -140.0))
        provenance = result.provenance
        self.assertEqual(provenance.data_name, "")
        self.assertEqual(provenance.data_admin, ())
        self.assertEqual(provenance.data_label, provenance.data_point)
        self.assertIn("°W", provenance.describe())

    def test_country_never_used_as_data_point_name(self):
        """半径内没有城镇时，国家只能进行政区归属，不能当数据点名称。

        反例：输入 50, 90（俄罗斯图瓦共和国，方圆 40 km 无城镇），
        原先显示“数据点：俄罗斯”，把国家当成了地名。
        """
        series = DailySeries(dates=("2020-01-01",), tmax=(10.0,), tmin=(0.0,),
                             precip=(1.0,), grid_lat=50.0176, grid_lon=90.0)
        location = Location(name="50.0000°N, 90.0000°E", latitude=50.0,
                            longitude=90.0, source="coords")
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            result = service.build_result(location, 2020, 2020, settings=self.settings,
                                          query_point=(50.0, 90.0))
        provenance = result.provenance
        self.assertEqual(provenance.data_name, "")
        self.assertIn("俄罗斯", provenance.data_country)
        self.assertTrue(provenance.data_foreign)
        # 名称位置换成坐标，行政区照样保留，且坐标不重复出现
        self.assertIn("°N", provenance.data_title)
        self.assertIn("俄罗斯", provenance.data_title)
        self.assertEqual(provenance.data_title.count("°N"), 1)
        self.assertEqual(provenance.data_label, provenance.data_point)

    def test_to_dict_contains_provenance(self):
        series = DailySeries(dates=("2020-01-01",), tmax=(10.0,), tmin=(0.0,),
                             precip=(1.0,), grid_lat=30.1, grid_lon=120.1)
        location = Location(name="测试城", latitude=30.0, longitude=120.0)
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            result = service.build_result(location, 2020, 2020, settings=self.settings)
        payload = result.to_dict()
        self.assertIn("distance_km", payload["provenance"])


class TestFallback(ServiceTestBase):
    def _series(self, value):
        return DailySeries(dates=("2020-01-01", "2020-01-02"),
                           tmax=(value, value), tmin=(value, value),
                           precip=(value, value))

    def test_valid_ratio(self):
        good = self._series(10.0)
        self.assertEqual(service.valid_ratio(good), 1.0)
        empty = DailySeries(dates=("2020-01-01", "2020-01-02"),
                            tmax=(None, 10.0), tmin=(None, 0.0), precip=(None, 1.0))
        self.assertEqual(service.valid_ratio(empty), 0.5)
        self.assertEqual(service.valid_ratio(
            DailySeries(dates=(), tmax=(), tmin=(), precip=())), 0.0)

    def test_falls_back_to_nearest_place(self):
        target = Location(name="无人区", latitude=29.12, longitude=121.37, source="coords")

        def fake_fetch(location, start, end, **kwargs):
            if location.name == "无人区":
                return self._series(None), False
            return self._series(10.0), False

        with patch("climate_clock.api.fetch_daily", side_effect=fake_fetch):
            result = service.build_result_with_fallback(target, 2020, 2020,
                                                        settings=self.settings)
        self.assertNotEqual(result.location.name, "无人区")
        self.assertTrue(result.provenance.changed)
        self.assertIn("原位置无可用数据", result.provenance.reason)
        self.assertGreater(result.provenance.distance_km, 0)

    def test_keeps_original_when_data_is_good(self):
        location = Location(name="三门", latitude=29.12, longitude=121.37)
        with patch("climate_clock.api.fetch_daily", return_value=(self._series(10.0), False)):
            result = service.build_result_with_fallback(location, 2020, 2020,
                                                        settings=self.settings)
        self.assertEqual(result.location.name, "三门")
        self.assertFalse(result.provenance.changed)

    def test_returns_partial_when_all_candidates_fail(self):
        target = Location(name="全空", latitude=29.12, longitude=121.37)
        with patch("climate_clock.api.fetch_daily", return_value=(self._series(None), False)):
            result = service.build_result_with_fallback(target, 2020, 2020,
                                                        settings=self.settings,
                                                        max_candidates=1)
        self.assertEqual(result.location.name, "全空")   # 无可用替代时保留原结果

    def test_raises_when_fetch_always_fails(self):
        target = Location(name="报错点", latitude=29.12, longitude=121.37)
        with patch("climate_clock.api.fetch_daily", side_effect=DataUnavailable("空")):
            with self.assertRaises(DataUnavailable):
                service.build_result_with_fallback(target, 2020, 2020,
                                                   settings=self.settings, max_candidates=1)


class TestSample(ServiceTestBase):
    def test_result_from_sample(self):
        result = service.result_from_sample(SAMPLE, city="北京")
        self.assertEqual(result.location.name, "北京")
        self.assertEqual(result.normals.start_year, 2025)
        self.assertEqual(result.normals.end_year, 2025)
        self.assertEqual(result.normals.annual_mean_temp, 12.55)
        self.assertEqual(result.normals.annual_precip, 569.5)
        self.assertTrue(result.from_cache)

    def test_to_dict(self):
        payload = service.result_from_sample(SAMPLE).to_dict()
        self.assertIn("location", payload)
        self.assertEqual(len(payload["months"]), 12)
        self.assertIn("walter", payload)
        self.assertIn("regime", payload["walter"])
        self.assertEqual(payload["period"], "2025–2025")

    def test_missing_sample(self):
        with self.assertRaises(ConfigError):
            service.result_from_sample(Path(self.tmp.name) / "nope.json")

    def test_series_from_payload_truncates(self):
        payload = {"daily": {"time": ["2020-01-01", "2020-01-02"],
                             "temperature_2m_max": [1.0],
                             "temperature_2m_min": [0.0],
                             "precipitation_sum": [0.0]}}
        series, _ = service.series_from_payload(payload)
        self.assertEqual(series.n_days, 1)

    def test_series_from_empty_payload(self):
        with self.assertRaises(DataUnavailable):
            service.series_from_payload({"daily": {}})


class TestAbroadNaming(ServiceTestBase):
    """境外与港澳台数据点：中文名 + 括号英文，再给行政区层级。"""

    def _provenance(self, latitude, longitude, name="查询点", source="coords"):
        series = DailySeries(dates=("2020-01-01",), tmax=(10.0,), tmin=(0.0,),
                             precip=(1.0,))
        location = Location(name=name, latitude=latitude, longitude=longitude,
                            source=source)
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            result = service.build_result(location, 2020, 2020, settings=self.settings,
                                          query_point=(latitude, longitude))
        return result.provenance

    def test_paris_chain_uses_flat_join(self):
        provenance = self._provenance(48.8566, 2.3522, name="Paris", source="open-meteo")
        self.assertEqual(
            provenance.data_title,
            "巴黎（Paris） · 法兰西岛（Île-de-France） · 法国（France）",
        )
        self.assertIn("（Paris）", provenance.data_name)
        self.assertTrue(provenance.data_foreign)

    def test_english_only_when_no_chinese_name(self):
        provenance = self._provenance(64.1466, -21.9426)  # 雷克雅未克
        self.assertIn("（", provenance.data_name)
        self.assertIn("冰岛（Iceland）", provenance.data_country)

    def test_state_with_chinese_name(self):
        provenance = self._provenance(34.0522, -118.2437)
        self.assertEqual(
            provenance.data_title,
            "洛杉矶（Los Angeles） · 加利福尼亚州（California） · 美国（United States of America）",
        )

    def test_state_without_chinese_name_keeps_english(self):
        provenance = self._provenance(23.8103, 90.4125)
        self.assertIn("Dhaka Division", provenance.data_title)
        self.assertIn("孟加拉国（Bangladesh）", provenance.data_country)

    def test_hong_kong(self):
        provenance = self._provenance(22.3193, 114.1694, name="香港", source="open-meteo")
        self.assertEqual(provenance.data_title, "香港（Hong Kong） · 中国（China）")

    def test_macao_not_swallowed_by_guangdong(self):
        provenance = self._provenance(22.1987, 113.5439)
        self.assertEqual(provenance.data_title, "澳门（Macau） · 中国（China）")

    def test_taiwan(self):
        provenance = self._provenance(25.0330, 121.5654, name="台北", source="open-meteo")
        self.assertEqual(provenance.data_title, "台北（Taipei） · 中国台湾（Taiwan, China）")

    def test_mainland_keeps_chinese_only_format(self):
        provenance = self._provenance(39.9042, 116.4074, name="北京", source="local")
        self.assertEqual(provenance.data_title, "北京（中国）")
        self.assertFalse(provenance.data_foreign)


if __name__ == "__main__":
    unittest.main()


class TestStationPriority(ServiceTestBase):
    """实测站与格点的取舍：更近的实测站接管整份报告。"""

    def _year_series(self, tmin=(0.0,), grid=(29.0, 121.25), elevation=50.0):
        import datetime as dt

        day = dt.date(2020, 1, 1)
        dates = []
        while day <= dt.date(2020, 12, 31):
            dates.append(day.isoformat())
            day += dt.timedelta(days=1)
        size = len(dates)
        lo = (tmin * size) if len(tmin) == 1 else tmin
        return DailySeries(
            dates=tuple(dates),
            tmax=(10.0,) * size,
            tmin=lo,
            precip=(2.0,) * size,
            elevation=elevation,
            grid_lat=grid[0],
            grid_lon=grid[1],
        )

    def _grid_result(self):
        location = Location(name="测试城", latitude=29.05, longitude=121.20)
        with patch("climate_clock.api.fetch_daily",
                   return_value=(self._year_series(), False)):
            return service.build_result(location, 2020, 2020, settings=self.settings)

    def _site(self, latitude, longitude, elevation=12.0):
        from climate_clock import stations

        return stations.Station(
            id="X0001", name="测试站", country="中国", country_en="China",
            latitude=latitude, longitude=longitude, elevation=elevation,
            first_year=1990, last_year=2024,
        )

    def test_closer_station_becomes_primary(self):
        grid = self._grid_result()
        self.assertGreater(grid.provenance.distance_km, 5)
        with patch("climate_clock.stations.nearest",
                   return_value=[(0.2, self._site(29.05, 121.20))]), \
                patch("climate_clock.stations.fetch_series",
                      return_value=self._year_series(grid=(29.05, 121.20), elevation=12.0)):
            result = service.attach_station(grid, settings=self.settings, use_cache=False)

        self.assertEqual(result.source_kind, "station")
        self.assertEqual(result.provenance.data_kind, "station")
        self.assertEqual(result.provenance.data_station_id, "X0001")
        self.assertIn("海拔", result.provenance.describe())
        self.assertIn("X0001", result.provenance.data_title)
        self.assertIsNotNone(result.station)
        self.assertEqual(result.normals.annual_mean_temp, 5.0)

    def test_farther_station_is_only_a_reference(self):
        grid = self._grid_result()
        with patch("climate_clock.stations.nearest",
                   return_value=[(80.0, self._site(30.0, 121.8))]), \
                patch("climate_clock.stations.fetch_series",
                      return_value=self._year_series(grid=(30.0, 121.8))):
            result = service.attach_station(grid, settings=self.settings, use_cache=False)

        self.assertEqual(result.source_kind, "grid")
        self.assertEqual(result.provenance.data_kind, "grid")
        self.assertIsNotNone(result.station)
        self.assertEqual(result.station.name, "测试站")
        self.assertEqual(result.normals.annual_mean_temp, grid.normals.annual_mean_temp)

    def test_incomplete_station_is_skipped_with_note(self):
        grid = self._grid_result()
        broken = self._year_series(tmin=(None,), grid=(29.05, 121.20))
        with patch("climate_clock.stations.nearest",
                   return_value=[(0.2, self._site(29.05, 121.20))]), \
                patch("climate_clock.stations.fetch_series", return_value=broken):
            result = service.attach_station(grid, settings=self.settings, use_cache=False)

        self.assertIsNone(result.station)
        self.assertEqual(result.source_kind, "grid")
        self.assertIn("未采用", result.station_note)

    def test_no_station_leaves_empty_note(self):
        grid = self._grid_result()
        with patch("climate_clock.stations.nearest", return_value=[]):
            result = service.attach_station(grid, settings=self.settings, use_cache=False)
        self.assertIsNone(result.station)
        self.assertEqual(result.station_note, "")

    def test_provenance_records_elevation(self):
        grid = self._grid_result()
        self.assertEqual(grid.provenance.data_elevation, 50.0)
        self.assertIn("海拔 50 m", grid.provenance.describe())


class TestWindOnDemand(ServiceTestBase):
    def test_wind_not_fetched_by_default(self):
        series = DailySeries(dates=("2020-01-01",), tmax=(10.0,), tmin=(0.0,), precip=(0.0,))
        location = Location(name="测试城", latitude=1.0, longitude=2.0)
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)) as mocked:
            result = service.build_result(location, 2020, 2020, settings=self.settings)
        self.assertFalse(mocked.call_args.kwargs.get("with_wind", False))
        self.assertIsNone(result.wind)

    def test_apply_wind_fills_stats(self):
        series = DailySeries(dates=("2020-01-01", "2020-01-02"),
                             tmax=(10.0, 11.0), tmin=(0.0, 1.0), precip=(0.0, 0.0))
        location = Location(name="测试城", latitude=1.0, longitude=2.0)
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            result = service.build_result(location, 2020, 2020, settings=self.settings)

        with patch("climate_clock.api.fetch_wind",
                   return_value=(("2020-01-01", "2020-01-02"), (0, 0), (2.0, 4.0))):
            filled = service.apply_wind(result, settings=self.settings, use_cache=False)
        self.assertIsNotNone(filled.wind)
        self.assertEqual(filled.wind.dominant_label, "北风")


class TestStationOnDemand(ServiceTestBase):
    """实测站默认只给距离方位（本地索引），要不要取数由调用方决定。"""

    def test_preview_has_no_network(self):
        with patch("climate_clock.stations.fetch_series") as mocked:
            items = service.station_preview(45.0, 30.0, 2017, 2026)
        self.assertFalse(mocked.called)
        self.assertTrue(items)
        first = items[0]
        self.assertIn("距查询点", first.summary_text)
        self.assertTrue(first.bearing_label)
        self.assertGreater(first.distance_km, 0)

    def test_preview_sorted_by_distance(self):
        items = service.station_preview(45.0, 30.0, 2017, 2026, limit=3)
        distances = [item.distance_km for item in items]
        self.assertEqual(distances, sorted(distances))

    def test_attach_preview_keeps_grid(self):
        series = DailySeries(dates=("2020-01-01",), tmax=(10.0,), tmin=(0.0,), precip=(0.0,))
        location = Location(name="黑海", latitude=45.0, longitude=30.0)
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            result = service.build_result(location, 2020, 2020, settings=self.settings)
        filled = service.attach_station_preview(result)
        self.assertEqual(filled.source_kind, "grid")
        self.assertIsNone(filled.station)
        self.assertTrue(filled.station_preview)

    def test_partial_current_month_dropped(self):
        # 当年“当前月”只过了几天，不能当整月参与平均：只剩往年同月的记录
        from datetime import date

        today = date.today()
        month = today.month
        series = DailySeries(
            dates=(f"{today.year - 1}-{month:02d}-01",
                   f"{today.year}-{month:02d}-01",
                   f"{today.year}-{month:02d}-02"),
            tmax=(10.0, 20.0, 20.0), tmin=(0.0, 10.0, 10.0), precip=(0.0, 5.0, 5.0),
        )
        loc = Location(name="测试", latitude=1.0, longitude=2.0)
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)):
            dropped = service.build_result(loc, today.year - 1, today.year,
                                           settings=self.settings)
        with patch("climate_clock.api.fetch_daily", return_value=(series, False)), \
                patch.object(service, "_drop_from", return_value=None):
            kept = service.build_result(loc, today.year - 1, today.year,
                                        settings=self.settings)

        dropped_month = dropped.normals.months[month - 1]
        kept_month = kept.normals.months[month - 1]
        # 丢弃后只剩去年那一年（(10+0)/2 = 5 ℃）；混入今年两天后变 (5+15)/2
        self.assertEqual(dropped_month.tmean, 5.0)
        self.assertEqual(kept_month.tmean, 10.0)

    def test_preview_names_missing_year(self):
        """预览要直接写出缺哪一年，而不是笼统说“未覆盖该时段”。

        索引快照通常只到去年，end_year 却是“今年”，过去这里把每一站都判成
        未覆盖，页面于是对任何城市都提示“未覆盖该时段，无有效记录”。
        """
        items = service.station_preview(39.9075, 116.397, 2017, 2026)
        self.assertTrue(items)
        first = items[0]
        self.assertTrue(first.covers)
        # 只差“当年”这一年不写成缺失：清单滞后一年是常态，写“缺”会误导
        self.assertEqual(first.gap, "")
        self.assertNotIn("未覆盖该时段", first.summary_text)
        self.assertIn("记录", first.summary_text)

    def test_note_when_span_misses_window(self):
        """记录跨度与查询时段完全不相交时，才在取数前就否掉并写清原因。"""
        site = stations.Station("X0001", "测试站", "中国", "China",
                                30.0, 120.0, 10.0, 1990, 2010)
        with patch("climate_clock.stations.nearest", return_value=[(12.0, site)]), \
                patch("climate_clock.stations.fetch_series") as fetched:
            record, note = service.station_detail(30.0, 120.0, 2017, 2026)
        self.assertFalse(fetched.called)   # 交集都没有，不必浪费一次网络请求
        self.assertIsNone(record)
        self.assertIn("止于 2010", note)
        self.assertIn("早于时段起点 2017", note)
        self.assertIn("未采用", note)
        # 没取到数就说“无有效记录”会误导，必须区分原因
        self.assertNotIn("无有效记录", note)

    @staticmethod
    def _series_for_years(years, start_year=2017, end_year=2026):
        """构造只在这些年份有日值的序列（模拟站点整段缺测）。"""
        import datetime as dt

        days = []
        for year in years:
            start, stop = dt.date(year, 1, 1), dt.date(year, 12, 31)
            while start <= stop:
                days.append(start.isoformat())
                start += dt.timedelta(days=1)
        return DailySeries(
            dates=tuple(days),
            tmax=tuple([20.0] * len(days)),
            tmin=tuple([10.0] * len(days)),
            precip=tuple([5.0] * len(days)),
        )

    def test_station_accepted_when_early_years_missing(self):
        """站点近年停测、只剩时段前几年完整，也该采用，并写明缺哪几年。"""
        site = stations.Station("X0003", "测试站", "中国", "China",
                                30.0, 120.0, 10.0, 1990, 2021)
        series = self._series_for_years(range(2017, 2022))
        with patch("climate_clock.stations.nearest", return_value=[(12.0, site)]), \
                patch("climate_clock.stations.fetch_series", return_value=series):
            record, note = service.station_detail(30.0, 120.0, 2017, 2026)

        self.assertIsNotNone(record)
        self.assertEqual(note, "")
        self.assertEqual(record.complete_years, (2017, 2018, 2019, 2020, 2021))
        self.assertEqual(record.years_used, 5)
        self.assertEqual(record.stat_period, "2017–2021")
        self.assertEqual(record.missing_text, "2022–2026")
        # 只用完整年份，气候态仍算得出来
        self.assertAlmostEqual(record.normals.annual_mean_temp, 15.0, places=1)

    def test_station_accepted_with_middle_gap(self):
        """中间缺几年也算可用，缺失年份要如实列出来。"""
        site = stations.Station("X0004", "测试站", "中国", "China",
                                30.0, 120.0, 10.0, 1990, 2024)
        series = self._series_for_years((2017, 2018, 2022, 2023))
        with patch("climate_clock.stations.nearest", return_value=[(12.0, site)]), \
                patch("climate_clock.stations.fetch_series", return_value=series):
            record, note = service.station_detail(30.0, 120.0, 2017, 2026)

        self.assertIsNotNone(record)
        self.assertEqual(note, "")
        self.assertEqual(record.stat_period, "2017、2018、2022、2023")
        self.assertEqual(record.missing_text, "2019–2021、2024–2026")

    def test_station_rejected_with_too_few_complete_years(self):
        """完整年不足 3 年时仍不采用，但要说清是“完整年不够”。"""
        site = stations.Station("X0005", "测试站", "中国", "China",
                                30.0, 120.0, 10.0, 1990, 2023)
        series = self._series_for_years((2020, 2021))
        with patch("climate_clock.stations.nearest", return_value=[(12.0, site)]), \
                patch("climate_clock.stations.fetch_series", return_value=series):
            record, note = service.station_detail(30.0, 120.0, 2017, 2026)

        self.assertIsNone(record)
        self.assertIn("只有 2 年有完整记录", note)
        self.assertIn("2020–2021", note)
        self.assertIn("要求 ≥3", note)

    def test_station_accepted_when_data_ends_last_year(self):
        """清单只到去年、实际数据也到去年的站，应当被采用并如实标注。"""
        import datetime as dt

        site = stations.Station("X0002", "测试站", "中国", "China",
                                30.0, 120.0, 10.0, 1990, 2025)
        days = []
        start, stop = dt.date(2017, 1, 1), dt.date(2025, 12, 31)
        while start <= stop:
            days.append(start.isoformat())
            start += dt.timedelta(days=1)
        series = DailySeries(
            dates=tuple(days),
            tmax=tuple([20.0] * len(days)),
            tmin=tuple([10.0] * len(days)),
            precip=tuple([5.0] * len(days)),
        )
        with patch("climate_clock.stations.nearest", return_value=[(12.0, site)]), \
                patch("climate_clock.stations.fetch_series", return_value=series):
            record, note = service.station_detail(30.0, 120.0, 2017, 2026)

        self.assertIsNotNone(record)
        self.assertEqual(note, "")
        self.assertEqual(record.data_last_year, 2025)
        self.assertEqual(record.record_span, "1990–2025")
        self.assertEqual(record.years_used, 9)
        self.assertAlmostEqual(record.normals.annual_mean_temp, 15.0, places=1)
