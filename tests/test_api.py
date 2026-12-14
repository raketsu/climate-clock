"""API 访问层测试：解析、缓存、年份校验与截断。"""

import tempfile
import unittest
from unittest.mock import patch

from climate_clock import api
from climate_clock.errors import ConfigError, DataUnavailable
from climate_clock.models import Location
from tests.support import temp_settings

GEO_PAYLOAD = {
    "results": [
        {
            "id": 1816670,
            "name": "Beijing",
            "latitude": 39.9075,
            "longitude": 116.39723,
            "elevation": 44.0,
            "country": "中国",
            "admin1": "北京市",
            "timezone": "Asia/Shanghai",
        },
        {
            "id": 2038349,
            "name": "Beijing",
            "latitude": 42.0,
            "longitude": 123.0,
            "country": "中国",
            "admin1": "辽宁省",
        },
    ]
}

DAILY_PAYLOAD = {
    "daily": {
        "time": ["2020-01-01", "2020-01-02", "2020-02-01"],
        "temperature_2m_max": [2.0, 4.0, 8.0],
        "temperature_2m_min": [-8.0, -6.0, -2.0],
        "precipitation_sum": [0.0, 1.0, 3.0],
    },
    "elevation": 50.0,
    "timezone": "Asia/Shanghai",
}


class ApiTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = temp_settings(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()


class TestGeocode(ApiTestBase):
    def test_mapping(self):
        with patch("climate_clock.api.get_json", return_value=GEO_PAYLOAD) as mocked:
            locations = api.geocode("北京", settings=self.settings)
        self.assertEqual(len(locations), 2)
        self.assertEqual(locations[0].name, "Beijing")
        self.assertEqual(locations[0].label(), "Beijing / 北京市 / 中国")
        self.assertAlmostEqual(locations[0].latitude, 39.9075)
        self.assertEqual(locations[1].elevation, None)
        mocked.assert_called_once()

    def test_second_call_uses_cache(self):
        with patch("climate_clock.api.get_json", return_value=GEO_PAYLOAD) as mocked:
            api.geocode("北京", settings=self.settings)
            api.geocode("北京", settings=self.settings)
        self.assertEqual(mocked.call_count, 1)

    def test_no_cache_flag(self):
        with patch("climate_clock.api.get_json", return_value=GEO_PAYLOAD) as mocked:
            api.geocode("北京", settings=self.settings, use_cache=False)
            api.geocode("北京", settings=self.settings, use_cache=False)
        self.assertEqual(mocked.call_count, 2)

    def test_empty_and_blank(self):
        with patch("climate_clock.api.get_json", return_value={"results": []}):
            self.assertEqual(api.geocode("Atlantis", settings=self.settings), [])
        with patch("climate_clock.api.get_json") as mocked:
            self.assertEqual(api.geocode("   ", settings=self.settings), [])
        mocked.assert_not_called()


class TestFetchDaily(ApiTestBase):
    def location(self):
        return Location(name="Beijing", latitude=39.9075, longitude=116.39723)

    def test_normalization_and_cache(self):
        with patch("climate_clock.api.get_json", return_value=DAILY_PAYLOAD) as mocked:
            series, from_cache = api.fetch_daily(self.location(), 2020, 2020, settings=self.settings)
            self.assertFalse(from_cache)
            self.assertEqual(series.n_days, 3)
            self.assertEqual(series.tmax, (2.0, 4.0, 8.0))
            self.assertEqual(series.elevation, 50.0)

            series2, from_cache2 = api.fetch_daily(self.location(), 2020, 2020, settings=self.settings)
            self.assertTrue(from_cache2)
            self.assertEqual(series2.dates, series.dates)
        self.assertEqual(mocked.call_count, 1)

    def test_missing_daily_raises(self):
        with patch("climate_clock.api.get_json", return_value={"daily": {}}):
            with self.assertRaises(DataUnavailable):
                api.fetch_daily(self.location(), 2020, 2020, settings=self.settings)

    def test_truncates_mismatched_arrays(self):
        payload = {
            "daily": {
                "time": ["2020-01-01", "2020-01-02", "2020-01-03"],
                "temperature_2m_max": [1.0, 2.0],
                "temperature_2m_min": [0.0, 1.0, 2.0],
                "precipitation_sum": [0.0, 0.0, 0.0],
            }
        }
        with patch("climate_clock.api.get_json", return_value=payload):
            series, _ = api.fetch_daily(self.location(), 2020, 2020, settings=self.settings)
        self.assertEqual(series.n_days, 2)

    def test_year_validation(self):
        with self.assertRaises(ConfigError):
            api.fetch_daily(self.location(), 1900, 2020, settings=self.settings)
        with self.assertRaises(ConfigError):
            api.fetch_daily(self.location(), 2021, 2020, settings=self.settings)
        with self.assertRaises(ConfigError):
            api.fetch_daily(self.location(), 2020, 2100, settings=self.settings)

    def test_request_parameters(self):
        with patch("climate_clock.api.get_json", return_value=DAILY_PAYLOAD) as mocked:
            api.fetch_daily(self.location(), 2019, 2020, settings=self.settings,
                            with_wind=True)
        params = mocked.call_args.args[1]
        self.assertEqual(params["start_date"], "2019-01-01")
        self.assertEqual(params["end_date"], "2020-12-31")
        self.assertEqual(params["timezone"], "auto")
        self.assertIn("precipitation_sum", params["daily"])
        self.assertIn("wind_direction_10m_dominant", params["daily"])
        self.assertEqual(params["wind_speed_unit"], "ms")

    def test_wind_can_be_disabled(self):
        with patch("climate_clock.api.get_json", return_value=DAILY_PAYLOAD) as mocked:
            series, _ = api.fetch_daily(self.location(), 2020, 2020,
                                        settings=self.settings, with_wind=False)
        params = mocked.call_args.args[1]
        self.assertNotIn("wind", params["daily"])
        self.assertNotIn("wind_speed_unit", params)
        self.assertFalse(series.has_wind)

    def test_grid_coordinates_kept(self):
        payload = dict(DAILY_PAYLOAD, latitude=39.875, longitude=116.375)
        with patch("climate_clock.api.get_json", return_value=payload):
            series, _ = api.fetch_daily(self.location(), 2020, 2020, settings=self.settings)
        self.assertEqual(series.grid_lat, 39.875)
        self.assertEqual(series.grid_lon, 116.375)

    def test_wind_arrays_passed_through(self):
        payload = {
            "daily": {
                "time": ["2020-01-01", "2020-01-02"],
                "temperature_2m_max": [2.0, 4.0],
                "temperature_2m_min": [-8.0, -6.0],
                "precipitation_sum": [0.0, 1.0],
                "wind_direction_10m_dominant": [45, 180],
                "wind_speed_10m_max": [3.5, 7.2],
            }
        }
        with patch("climate_clock.api.get_json", return_value=payload):
            series, _ = api.fetch_daily(self.location(), 2020, 2020,
                                        settings=self.settings, with_wind=True)
        self.assertTrue(series.has_wind)
        self.assertEqual(series.wind_dir, (45, 180))
        self.assertEqual(series.wind_speed, (3.5, 7.2))

    def test_wind_keys_missing_is_tolerated(self):
        with patch("climate_clock.api.get_json", return_value=DAILY_PAYLOAD):
            series, _ = api.fetch_daily(self.location(), 2020, 2020, settings=self.settings)
        self.assertEqual(series.wind_dir, ())
        self.assertFalse(series.has_wind)


if __name__ == "__main__":
    unittest.main()


class TestFetchWind(ApiTestBase):
    """风向按需加载：只请求两个风变量，并单独缓存。"""

    def location(self):
        return Location(name="Beijing", latitude=39.9075, longitude=116.39723)

    def test_requests_only_wind_variables(self):
        payload = {"daily": {
            "time": ["2020-01-01", "2020-01-02"],
            "wind_direction_10m_dominant": [90, 180],
            "wind_speed_10m_max": [5.0, 2.5],
        }}
        with patch("climate_clock.api.get_json", return_value=payload) as mocked:
            dates, directions, speeds = api.fetch_wind(
                self.location(), 2020, 2020, settings=self.settings)
        params = mocked.call_args.args[1]
        self.assertEqual(params["daily"], "wind_speed_10m_max,wind_direction_10m_dominant")
        self.assertEqual(params["wind_speed_unit"], "ms")
        self.assertEqual(dates, ("2020-01-01", "2020-01-02"))
        self.assertEqual(directions, (90, 180))
        self.assertEqual(speeds, (5.0, 2.5))

    def test_cached_on_second_call(self):
        payload = {"daily": {
            "time": ["2020-01-01"],
            "wind_direction_10m_dominant": [0],
            "wind_speed_10m_max": [3.0],
        }}
        with patch("climate_clock.api.get_json", return_value=payload) as mocked:
            api.fetch_wind(self.location(), 2020, 2020, settings=self.settings)
            api.fetch_wind(self.location(), 2020, 2020, settings=self.settings)
        self.assertEqual(mocked.call_count, 1)

    def test_missing_wind_raises(self):
        with patch("climate_clock.api.get_json", return_value={"daily": {"time": []}}):
            with self.assertRaises(DataUnavailable):
                api.fetch_wind(self.location(), 2020, 2020, settings=self.settings)
