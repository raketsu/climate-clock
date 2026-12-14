"""球面几何工具测试。"""

import unittest

from climate_clock import geo


class TestDistance(unittest.TestCase):
    def test_beijing_shanghai(self):
        distance = geo.haversine_km(39.9042, 116.4074, 31.2304, 121.4737)
        self.assertAlmostEqual(distance, 1067, delta=15)

    def test_same_point_is_zero(self):
        self.assertEqual(geo.haversine_km(30.0, 120.0, 30.0, 120.0), 0.0)

    def test_antimeridian_crossing(self):
        # 179°E 与 179°W 相距约 2° 经度
        distance = geo.haversine_km(0.0, 179.0, 0.0, -179.0)
        self.assertAlmostEqual(distance, 222.4, delta=2)

    def test_one_degree_latitude(self):
        self.assertAlmostEqual(geo.haversine_km(0, 0, 1, 0), 111.19, delta=0.1)


class TestBearing(unittest.TestCase):
    def test_cardinal(self):
        self.assertAlmostEqual(geo.bearing_deg(0, 0, 10, 0), 0.0, places=3)
        self.assertAlmostEqual(geo.bearing_deg(0, 0, 0, 10), 90.0, places=3)
        self.assertAlmostEqual(geo.bearing_deg(0, 0, -10, 0), 180.0, places=3)
        self.assertAlmostEqual(geo.bearing_deg(0, 0, 0, -10), 270.0, places=3)

    def test_northeast_is_45(self):
        self.assertAlmostEqual(geo.bearing_deg(0, 0, 10, 10), 44.6, delta=1)

    def test_labels(self):
        self.assertEqual(geo.bearing_label(0), "北")
        self.assertEqual(geo.bearing_label(22.5), "北东北")
        self.assertEqual(geo.bearing_label(90), "东")
        self.assertEqual(geo.bearing_label(180), "南")
        self.assertEqual(geo.bearing_label(270), "西")
        self.assertEqual(geo.bearing_label(359), "北")
        self.assertEqual(geo.bearing_label(-20), "北西北")


class TestFormat(unittest.TestCase):
    def test_coord(self):
        self.assertEqual(geo.format_coord(29.12358, 121.37344), "29.1236°N, 121.3734°E")
        self.assertEqual(geo.format_coord(-33.87, -70.55, digits=2), "33.87°S, 70.55°W")

    def test_describe_offset(self):
        self.assertEqual(geo.describe_offset(0.2, "北"), "同一点位")
        self.assertEqual(geo.describe_offset(4.24, "东南"), "4.2 km（东南）")
        self.assertEqual(geo.describe_offset(42.4, "东南"), "42 km（东南）")


if __name__ == "__main__":
    unittest.main()
