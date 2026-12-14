"""境外地名与国界反查测试。"""

import unittest

from climate_clock import world_index


class TestWorldPlaces(unittest.TestCase):
    def test_data_available(self):
        self.assertTrue(world_index.available())
        self.assertGreater(world_index.place_count(), 30000)
        self.assertGreaterEqual(world_index.country_count(), 170)

    def test_paris(self):
        hit = world_index.nearest_place(48.8566, 2.3522)
        self.assertIsNotNone(hit)
        distance, place = hit
        self.assertLess(distance, 5)
        self.assertEqual(place["n"], "Paris")
        self.assertEqual(place["z"], "巴黎")
        self.assertEqual(place["a1"], "Île-de-France")
        self.assertEqual(place["a1z"], "法兰西岛")
        self.assertEqual(place["cc"], "FR")

    def test_tokyo_has_chinese_name(self):
        hit = world_index.nearest_place(35.6895, 139.6917)
        self.assertEqual(hit[1]["z"], "东京")

    def test_rural_point_finds_town_within_radius(self):
        hit = world_index.nearest_place(46.5, 2.5)
        self.assertIsNotNone(hit)
        self.assertLess(hit[0], 40)

    def test_open_ocean_has_no_place(self):
        self.assertIsNone(world_index.nearest_place(0.0, -140.0))

    def test_admin1_chinese_names(self):
        # 美国的州有现成中文译名
        hit = world_index.nearest_place(34.0522, -118.2437)
        self.assertEqual(hit[1]["a1"], "California")
        self.assertEqual(hit[1]["a1z"], "加利福尼亚州")

    def test_admin1_chinese_missing_falls_back_to_english(self):
        hit = world_index.nearest_place(23.8103, 90.4125)  # 达卡
        self.assertEqual(hit[1]["a1"], "Dhaka Division")
        self.assertEqual(hit[1]["a1z"], "")

    def test_english_only_places_exist(self):
        # 小城镇常常没有中文名，此时只显示外文
        without_chinese = [
            place for place in world_index._places() if not place["z"]
        ][:1]
        self.assertTrue(without_chinese)


class TestNameSearch(unittest.TestCase):
    """按名称检索：Open-Meteo 地理编码查不到「大阪」时靠这里兜底。"""

    def test_chinese_exact(self):
        hits = world_index.search("大阪")
        self.assertTrue(hits)
        match, place = hits[0]
        self.assertEqual(match, 0)
        self.assertEqual(place["n"], "Osaka")
        self.assertEqual(place["cc"], "JP")

    def test_chinese_with_suffix(self):
        # 「大阪市」应能去掉“市”后命中同一条记录
        hits = world_index.search("大阪市")
        self.assertTrue(hits)
        self.assertEqual(hits[0][1]["n"], "Osaka")

    def test_tokyo_beats_homonyms(self):
        hits = world_index.search("东京")
        self.assertTrue(hits)
        self.assertEqual(hits[0][1]["n"], "Tokyo")
        self.assertEqual(hits[0][1]["cc"], "JP")

    def test_english_case_insensitive(self):
        hits = world_index.search("london")
        self.assertTrue(hits)
        self.assertEqual(hits[0][1]["n"], "London")
        self.assertEqual(hits[0][1]["cc"], "GB")

    def test_population_ordering(self):
        # 同名的 London 有英国与加拿大两个，人口多的排前面
        hits = world_index.search("London")
        self.assertGreaterEqual(len(hits), 2)
        self.assertGreater(hits[0][1]["o"], hits[1][1]["o"])

    def test_no_match(self):
        self.assertEqual(world_index.search("这个地方不存在"), [])

    def test_empty_query(self):
        self.assertEqual(world_index.search(""), [])
        self.assertEqual(world_index.search(None), [])


class TestWorldCountries(unittest.TestCase):
    def test_france(self):
        country = world_index.country_at(48.8566, 2.3522)
        self.assertIsNotNone(country)
        self.assertEqual((country["z"], country["e"]), ("法国", "France"))

    def test_hong_kong_is_china(self):
        country = world_index.country_at(22.3193, 114.1694)
        self.assertEqual(country["z"], "中国香港")
        self.assertEqual(country["e"], "Hong Kong, China")

    def test_macao_is_china(self):
        country = world_index.country_at(22.1987, 113.5439)
        self.assertEqual(country["iso"], "MO")
        self.assertEqual(country["z"], "中国澳门")

    def test_taiwan_is_china(self):
        country = world_index.country_at(25.0330, 121.5654)
        self.assertEqual(country["iso"], "TW")
        self.assertEqual(country["z"], "中国台湾")
        self.assertEqual(country["e"], "Taiwan, China")

    def test_mainland_is_china(self):
        country = world_index.country_at(39.9042, 116.4074)
        self.assertEqual((country["iso"], country["z"]), ("CN", "中国"))

    def test_open_ocean_has_no_country(self):
        self.assertIsNone(world_index.country_at(0.0, -140.0))

    def test_country_name_lookup(self):
        self.assertEqual(world_index.country_name("FR")["z"], "法国")
        self.assertIsNone(world_index.country_name("ZZ"))


if __name__ == "__main__":
    unittest.main()
