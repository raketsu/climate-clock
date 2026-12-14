"""世界地图渲染测试（离线内置数据）。"""

import re
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

from climate_clock.output import map as world_map


class TestData(unittest.TestCase):
    def test_index_available(self):
        self.assertTrue(world_map.available())
        rings = world_map._rings()
        self.assertGreater(len(rings), 50)
        self.assertTrue(all(len(ring) >= 3 for ring in rings))

    def test_projection(self):
        self.assertEqual(world_map.project(0, 0), (360.0, 180.0))
        x, y = world_map.project(29.1236, 121.3734)
        self.assertAlmostEqual(x, 602.75, places=2)
        self.assertAlmostEqual(y, 121.75, places=2)
        # 极区被裁剪，避免等距圆柱的极端拉伸
        self.assertEqual(world_map.project(90, 0)[1], world_map.project(world_map.LAT_LIMIT, 0)[1])

    def test_land_path_is_valid(self):
        path = world_map._land_path()
        self.assertTrue(path.startswith("M"))
        self.assertNotIn("nan", path.lower())
        self.assertGreater(path.count("M"), 50)


class TestRender(unittest.TestCase):
    def _svg(self, html):
        return re.search(r"<svg.*?</svg>", html, re.S).group(0)

    def test_svg_is_well_formed(self):
        html = world_map.render_map(29.1236, 121.3734, 29.1388, 121.3448,
                                    data_label="三门", distance_text="3.3 km（西西北）")
        root = ET.fromstring(self._svg(html))
        self.assertTrue(root.tag.endswith("svg"))
        self.assertIn("viewBox", root.attrib)

    def test_close_points_share_one_marker(self):
        html = world_map.render_map(29.1236, 121.3734, 29.1388, 121.3448,
                                    data_label="三门", distance_text="3.3 km")
        self.assertEqual(html.count("<circle"), 1)
        self.assertIn("三门 · 3.3 km", html)
        self.assertNotIn("查询点</text>", html)

    def test_distant_points_draw_connector(self):
        html = world_map.render_map(29.0, 121.0, 40.0, 100.0,
                                    data_label="某站", distance_text="2000 km")
        self.assertEqual(html.count("<circle"), 2)
        self.assertIn("stroke-dasharray", html)
        self.assertIn("查询点", html)
        self.assertIn("某站", html)

    def test_zoom_script_present(self):
        html = world_map.render_map(0, 0, 0, 0)
        self.assertIn("<script>", html)
        self.assertIn('data-zoom="in"', html)

    def test_missing_data_returns_blank(self):
        with patch("climate_clock.output.map._rings", side_effect=OSError("missing")):
            self.assertEqual(world_map.render_map(0, 0, 0, 0), "")


if __name__ == "__main__":
    unittest.main()
