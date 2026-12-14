"""浏览器桥接层测试：只覆盖参数校验等无需网络的路径。"""

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path

BRIDGE = Path(__file__).resolve().parents[1] / "web" / "bridge.py"


def _load_bridge():
    spec = importlib.util.spec_from_file_location("web_bridge", BRIDGE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestBridgeCoordinates(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        previous = os.environ.get("CLIMATE_CACHE_DIR")
        os.environ["CLIMATE_CACHE_DIR"] = cls._tmp.name
        try:
            cls.bridge = _load_bridge()
        finally:
            if previous is None:
                os.environ.pop("CLIMATE_CACHE_DIR", None)
            else:
                os.environ["CLIMATE_CACHE_DIR"] = previous

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_exposes_render_at(self):
        self.assertTrue(callable(getattr(self.bridge, "render_at", None)))
        self.assertTrue(callable(getattr(self.bridge, "render", None)))

    def test_non_numeric_rejected(self):
        payload = json.loads(self.bridge.render_at("abc", "1", 2016, 2025))
        self.assertFalse(payload["ok"])
        self.assertIn("数字", payload["error"])

    def test_out_of_range_rejected(self):
        payload = json.loads(self.bridge.render_at(120, 0, 2016, 2025))
        self.assertFalse(payload["ok"])
        self.assertIn("纬度", payload["error"])

        payload = json.loads(self.bridge.render_at(30, 200, 2016, 2025))
        self.assertFalse(payload["ok"])

    def test_empty_city_rejected(self):
        payload = json.loads(self.bridge.render("   ", 2016, 2025))
        self.assertFalse(payload["ok"])
        self.assertIn("城市", payload["error"])

    def test_station_argument_validation(self):
        payload = json.loads(self.bridge.render_station("abc", 1, 2017, 2026))
        self.assertFalse(payload["ok"])
        self.assertIn("格式", payload["error"])

        payload = json.loads(self.bridge.render_station(45, 200, 2017, 2026))
        self.assertFalse(payload["ok"])

    def test_station_grid_values_are_optional(self):
        """格点值用于算差值，缺了或乱填都不该把整次查询弄失败。"""
        self.assertIsNone(self.bridge._optional_float(None))
        self.assertIsNone(self.bridge._optional_float(""))
        self.assertIsNone(self.bridge._optional_float("abc"))
        self.assertEqual(self.bridge._optional_float("18.2"), 18.2)

        payload = json.loads(
            self.bridge.render_station("abc", 1, 2017, 2026, 12.0, "x", None)
        )
        self.assertFalse(payload["ok"])
        self.assertIn("格式", payload["error"])

    def test_exposes_on_demand_functions(self):
        self.assertTrue(callable(getattr(self.bridge, "render_station", None)))
        self.assertTrue(callable(getattr(self.bridge, "render_wind", None)))
        self.assertTrue(callable(getattr(self.bridge, "search", None)))
        self.assertTrue(callable(getattr(self.bridge, "render_location", None)))

    def test_search_flags_same_name_places(self):
        """「路桥」在浙江台州与河北邯郸都有：必须两个都标 same_name，交给用户选。"""
        payload = json.loads(self.bridge.search("路桥", 8))
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["core"], "路桥")
        same = [c for c in payload["candidates"] if c["same_name"]]
        self.assertGreaterEqual(len(same), 2, payload["candidates"])
        chains = {(c["admin1"], c["admin2"]) for c in same}
        self.assertIn(("浙江", "台州市"), chains)
        self.assertIn(("河北", "邯郸市"), chains)

    def test_search_prefix_matches_are_not_same_name(self):
        """「三门」不应因为「三门峡市」「三门坡镇」而被当成歧义。"""
        payload = json.loads(self.bridge.search("三门", 8))
        same = [c for c in payload["candidates"] if c["same_name"]]
        self.assertEqual([c["name"] for c in same], ["三门"])
        others = {c["name"] for c in payload["candidates"] if not c["same_name"]}
        self.assertTrue(any("三门峡" in name for name in others), others)

    def test_render_location_validation(self):
        self.assertFalse(json.loads(self.bridge.render_location("abc", 2017, 2026))["ok"])
        bad = json.dumps({"latitude": 120, "longitude": 0})
        self.assertFalse(json.loads(self.bridge.render_location(bad, 2017, 2026))["ok"])


if __name__ == "__main__":
    unittest.main()
