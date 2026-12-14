"""本地中国地名索引测试。"""

import unittest

from climate_clock import local_index


class TestLocalIndex(unittest.TestCase):
    def test_index_available(self):
        self.assertTrue(local_index.available())
        self.assertGreater(local_index.size(), 10000)

    def test_sanmen_county(self):
        results = local_index.search("三门", limit=5)
        self.assertTrue(results)
        first = results[0]
        self.assertEqual(first.name, "三门")
        self.assertEqual(first.admin1, "浙江")
        self.assertEqual(first.admin2, "台州市")
        self.assertEqual(first.source, "local")
        self.assertEqual(first.match, 0)
        self.assertAlmostEqual(first.latitude, 29.12358, places=3)

    def test_haiyou_alias(self):
        results = local_index.search("海游", limit=3)
        self.assertTrue(results)
        self.assertEqual(results[0].name, "海游")
        self.assertEqual(results[0].admin2, "台州市")

    def test_prefix_match_marked(self):
        results = local_index.search("三门", limit=5)
        self.assertTrue(any(item.match == 1 for item in results))

    def test_unknown_place(self):
        self.assertEqual(local_index.search("不存在的地名XYZ"), [])

    def test_single_char_only_exact(self):
        self.assertTrue(all(item.match == 0 for item in local_index.search("门")))

    def test_label_has_no_duplicate_city(self):
        results = local_index.search("台州", limit=3)
        self.assertTrue(results)
        self.assertEqual(results[0].label(), "台州 / 浙江 / 中国")


class TestNearestNames(unittest.TestCase):
    """反查坐标名称：按行政级别加权，避免拿到街道办碎片。"""

    def test_beijing_grid_point_named_after_city(self):
        hit = local_index.nearest_label(39.8946, 116.3598)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[1].name, "北京")
        self.assertEqual(hit[1].feature, "PPLC")

    def test_sanmen_grid_point(self):
        hit = local_index.nearest_label(29.1388, 121.3448)
        self.assertIsNotNone(hit)
        self.assertEqual(hit[1].name, "三门")
        self.assertLess(hit[0], 10)

    def test_shanghai_grid_point(self):
        hit = local_index.nearest_label(31.2304, 121.4737)
        self.assertEqual(hit[1].name, "上海")

    def test_no_name_over_open_ocean(self):
        self.assertIsNone(local_index.nearest_label(0.0, -140.0))

    def test_historical_alias_not_used(self):
        # GeoNames 把乌鲁木齐记为“迪化”，构建时已按“市”后缀重选
        hit = local_index.nearest_label(43.8256, 87.6168)
        self.assertEqual(hit[1].name, "乌鲁木齐")

    def test_nearest_county_fills_county_level(self):
        found = local_index.nearest_county(29.1388, 121.3448)
        self.assertIsNotNone(found)
        county = found[1]
        self.assertEqual(county["n"], "三门县")
        self.assertEqual(county["c"], "台州市")
        self.assertEqual(county["p"], "浙江")
        self.assertGreater(local_index.county_size(), 2000)


if __name__ == "__main__":
    unittest.main()
