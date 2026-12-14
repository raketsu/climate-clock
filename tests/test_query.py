"""查询词规范化与变体生成测试。"""

import unittest

from climate_clock.query import (
    lazy_pinyin,
    normalize_text,
    parse_coords,
    parse_query,
    strip_admin_suffix,
)


class TestNormalize(unittest.TestCase):
    def test_fullwidth_and_spaces(self):
        self.assertEqual(normalize_text("　三门县，浙江 "), "三门县,浙江")

    def test_suffix_stripping(self):
        cases = {
            "三门县": "三门",
            "杭州市": "杭州",
            "海游街道": "海游",
            "台州市": "台州",
            "北京": "北京",
            "三亚": "三亚",
            "门": "门",
        }
        for raw, expected in cases.items():
            self.assertEqual(strip_admin_suffix(raw), expected, raw)


class TestParse(unittest.TestCase):
    def test_county_suffix(self):
        parsed = parse_query("三门县")
        self.assertEqual(parsed.core, "三门")
        self.assertIn("三门", parsed.variants)
        self.assertIn("三门县", parsed.variants)

    def test_full_admin_path(self):
        parsed = parse_query("浙江省台州市三门县")
        self.assertEqual(parsed.province, "浙江")
        self.assertEqual(parsed.city, "台州")
        self.assertEqual(parsed.core, "三门")
        self.assertIn("三门, 浙江", parsed.variants)

    def test_municipality_not_duplicated(self):
        parsed = parse_query("北京市")
        self.assertEqual(parsed.core, "北京")
        self.assertNotIn("北京, 北京", parsed.variants)

    def test_comma_qualifier(self):
        parsed = parse_query("三门, 浙江")
        self.assertEqual(parsed.core, "三门")
        self.assertEqual(parsed.province, "浙江")

    def test_foreign_city(self):
        parsed = parse_query("Paris")
        self.assertEqual(parsed.core, "Paris")
        self.assertEqual(parsed.variants, ("Paris",))

    def test_no_empty_variants(self):
        for raw in ("", "   ", ",", "浙江省"):
            parsed = parse_query(raw)
            self.assertTrue(all(v.strip() for v in parsed.variants))


@unittest.skipIf(lazy_pinyin is None, "未安装 pypinyin")
class TestPinyin(unittest.TestCase):
    def test_pinyin(self):
        self.assertEqual(parse_query("三门").pinyin, "Sanmen")
        self.assertEqual(parse_query("海游").pinyin, "Haiyou")
        self.assertIn("Sanmen", parse_query("三门县").variants)


class TestParseCoords(unittest.TestCase):
    def test_decimal_forms(self):
        for raw in ("31.2304,121.4737", "31.2304 121.4737", "31.2304，121.4737",
                    "121.4737,31.2304"):
            self.assertEqual(parse_coords(raw), (31.2304, 121.4737), raw)

    def test_hemisphere_letters(self):
        for raw in ("31.23N, 121.47E", "N31.23 E121.47", "31.23°N 121.47°E",
                    "N 31.23 E 121.47", "北纬31.23 东经121.47"):
            self.assertEqual(parse_coords(raw), (31.23, 121.47), raw)

    def test_dms(self):
        self.assertAlmostEqual(parse_coords("""31°13'49"N 121°28'25"E""")[0], 31.2303, places=3)
        self.assertAlmostEqual(parse_coords("""31°13'49"N 121°28'25"E""")[1], 121.4736, places=3)
        self.assertAlmostEqual(parse_coords("31° 13′ 49″ N 121° 28′ 25″ E")[1], 121.4736, places=3)

    def test_negative(self):
        self.assertEqual(parse_coords("-33.87,151.21"), (-33.87, 151.21))
        self.assertEqual(parse_coords("S33.87 W70.55"), (-33.87, -70.55))

    def test_place_names_are_not_coords(self):
        for raw in ("三门", "三门县", "北京", "Atlantis", "2025", "31.2", ""):
            self.assertIsNone(parse_coords(raw), raw)

    def test_out_of_range(self):
        self.assertIsNone(parse_coords("91.0,200.0"))
        self.assertIsNone(parse_coords("95,190"))
        # 首个分量超过 90 时按“经度, 纬度”理解
        self.assertEqual(parse_coords("100,50"), (50.0, 100.0))

    def test_ambiguous_without_separator(self):
        self.assertIsNone(parse_coords("31.23N121.47E"))
        self.assertIsNone(parse_coords("S33.87W70.55"))


if __name__ == "__main__":
    unittest.main()
