"""Streamlit 网页界面冒烟测试（未安装 streamlit 时自动跳过）。"""

import unittest
from pathlib import Path
from unittest.mock import patch

from climate_clock import service
from climate_clock.models import Location, Provenance, WindStats

try:
    from streamlit.testing.v1 import AppTest
    HAS_STREAMLIT = True
except ImportError:  # pragma: no cover - 仅在装了 web 附加依赖时运行
    HAS_STREAMLIT = False

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "sample" / "beijing_2025_daily.json"


def _fake_locations():
    return [
        Location(name="三门", admin2="台州市", admin1="浙江", country="中国",
                 latitude=29.12358, longitude=121.37344, source="local", match=0),
        Location(name="三门峡市", admin1="河南", country="中国",
                 latitude=34.78081, longitude=111.19287, source="local", match=1),
    ]


@unittest.skipUnless(HAS_STREAMLIT, "未安装 streamlit，跳过网页界面测试")
class TestWebapp(unittest.TestCase):
    def _app(self):
        return AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()

    def _switch_to_coords(self, at):
        next(r for r in at.radio if r.label == "输入方式").set_value("经纬度").run()
        return {widget.label: widget for widget in at.number_input}, \
               {widget.label: widget for widget in at.selectbox}

    def test_initial_state_prompts_for_city(self):
        at = self._app()
        self.assertFalse(at.exception)
        self.assertTrue(any("输入城市" in info.value for info in at.info))

    def test_city_mode_has_single_text_field(self):
        at = self._app()
        self.assertEqual([t.label for t in at.text_input], ["城市名"])
        self.assertEqual({s.label for s in at.selectbox}, set())

    def test_coord_mode_builds_lat_lon_string(self):
        at = self._app()
        inputs, selects = self._switch_to_coords(at)
        self.assertEqual(inputs["经度°"].value, None)
        self.assertEqual(inputs["经度′"].value, 0.0)
        self.assertEqual(selects["E/W"].value, "E")
        self.assertEqual(selects["N/S"].value, "N")

        inputs["经度°"].set_value(121)
        inputs["纬度°"].set_value(31)
        with patch("climate_clock.webapp.search_locations",
                   return_value=_fake_locations()) as mocked:
            at.run()
            next(b for b in at.button if b.label == "查询坐标").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(mocked.call_args.args[0], "31.000000,121.000000")

    def test_coord_mode_handles_south_west(self):
        at = self._app()
        inputs, selects = self._switch_to_coords(at)
        inputs["经度°"].set_value(70)
        inputs["纬度°"].set_value(33)
        selects["E/W"].set_value("W")
        selects["N/S"].set_value("S")
        with patch("climate_clock.webapp.search_locations",
                   return_value=_fake_locations()) as mocked:
            at.run()
            next(b for b in at.button if b.label == "查询坐标").click().run()
        self.assertEqual(mocked.call_args.args[0], "-33.000000,-70.000000")

    def test_coord_mode_requires_degrees(self):
        at = self._app()
        self._switch_to_coords(at)
        with patch("climate_clock.webapp.search_locations") as mocked:
            at.run()
            next(b for b in at.button if b.label == "查询坐标").click().run()
        mocked.assert_not_called()
        self.assertTrue(any("经纬度" in error.value for error in at.error))

    def test_coord_mode_accepts_one_decimal(self):
        at = self._app()
        inputs, selects = self._switch_to_coords(at)
        inputs["经度°"].set_value(121.5)
        inputs["纬度°"].set_value(31.2)
        inputs["纬度′"].set_value(30.5)
        with patch("climate_clock.webapp.search_locations",
                   return_value=_fake_locations()) as mocked:
            at.run()
            next(b for b in at.button if b.label == "查询坐标").click().run()
        # 31.2 + 30.5/60 = 31.708333
        self.assertEqual(mocked.call_args.args[0], "31.708333,121.500000")

    def test_coord_mode_rejects_degree_overflow(self):
        at = self._app()
        inputs, _ = self._switch_to_coords(at)
        inputs["经度°"].set_value(121)
        inputs["纬度°"].set_value(90)
        inputs["纬度′"].set_value(30)   # 90.5 > 90
        with patch("climate_clock.webapp.search_locations") as mocked:
            at.run()
            next(b for b in at.button if b.label == "查询坐标").click().run()
        mocked.assert_not_called()
        self.assertTrue(any("超范围" in error.value for error in at.error))

    def test_search_and_build_renders_metrics(self):
        result = service.result_from_sample(SAMPLE, city="北京")
        at = self._app()
        with patch("climate_clock.webapp.search_locations", return_value=_fake_locations()), \
                patch("climate_clock.webapp.build_result_with_fallback", return_value=result):
            at.run()
            search = next(b for b in at.button if b.label == "查询城市")
            search.click().run()
        self.assertFalse(at.exception)
        metrics = {m.label: m.value for m in at.metric}
        self.assertIn("年平均气温", metrics)
        self.assertEqual(metrics["年降水量"], "569.5 mm")
        self.assertEqual(metrics["气候型"], result.metrics.regime)
        self.assertTrue(any("数据位置" in c.value for c in at.caption))

    def test_map_and_wind_sections_render(self):
        base = service.result_from_sample(SAMPLE, city="北京")
        result = service.ClimateResult(
            location=Location(name="北京", latitude=39.9075, longitude=116.3972,
                              admin1="北京市", country="中国"),
            series=base.series, normals=base.normals, metrics=base.metrics,
            from_cache=True,
            provenance=Provenance(query_lat=39.9075, query_lon=116.3972,
                                  data_lat=39.8946, data_lon=116.3598,
                                  distance_km=3.5, bearing_deg=245.7,
                                  bearing_label="西西南"),
            wind=WindStats(sectors=(5, 4, 3, 2, 1, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10),
                           speeds=tuple((1, 1, 0, 0, 0) for _ in range(16)),
                           mean_speed=4.8, n_days=64, dominant_sector=15),
        )
        at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=60).run()
        with patch("climate_clock.webapp.search_locations", return_value=[result.location]), \
                patch("climate_clock.webapp.build_result_with_fallback", return_value=result):
            at.run()
            next(b for b in at.button if b.label == "查询城市").click().run()
        self.assertFalse(at.exception)
        headings = [m.value for m in at.markdown if m.value.startswith("#####")]
        self.assertIn("##### 位置示意", headings)
        self.assertIn("##### 风向玫瑰图", headings)

    def test_admin_chain_caption(self):
        base = service.result_from_sample(SAMPLE, city="三门")
        result = service.ClimateResult(
            location=base.location, series=base.series, normals=base.normals,
            metrics=base.metrics, from_cache=True,
            provenance=Provenance(query_lat=29.1388, query_lon=121.3448,
                                  data_lat=29.1388, data_lon=121.3448,
                                  distance_km=3.3, bearing_deg=290.0,
                                  bearing_label="西西北", reason="坐标输入",
                                  data_name="三门", data_county="三门县",
                                  data_prefecture="台州市", data_province="浙江",
                                  data_country="中国"),
            wind=None,
        )
        at = self._app()
        with patch("climate_clock.webapp.search_locations", return_value=[result.location]), \
                patch("climate_clock.webapp.build_result_with_fallback", return_value=result):
            at.run()
            next(b for b in at.button if b.label == "查询城市").click().run()
        self.assertFalse(at.exception)
        captions = [c.value for c in at.caption]
        self.assertTrue(any("三门县" in c and "台州市" in c for c in captions), captions)
        self.assertTrue(
            any("行政层级：三门 → 三门县 → 台州市 → 浙江 → 中国" == c for c in captions),
            captions,
        )

    def test_abroad_chain_caption(self):
        base = service.result_from_sample(SAMPLE, city="巴黎")
        result = service.ClimateResult(
            location=base.location, series=base.series, normals=base.normals,
            metrics=base.metrics, from_cache=True,
            provenance=Provenance(query_lat=48.8566, query_lon=2.3522,
                                  data_lat=48.8928, data_lon=2.2920,
                                  distance_km=6.0, bearing_deg=305.0,
                                  bearing_label="西北", reason="坐标输入",
                                  data_name="巴黎（Paris）",
                                  data_prefecture="法兰西岛（Île-de-France）",
                                  data_country="法国（France）",
                                  data_foreign=True),
            wind=None,
        )
        at = self._app()
        with patch("climate_clock.webapp.search_locations", return_value=[result.location]), \
                patch("climate_clock.webapp.build_result_with_fallback", return_value=result):
            at.run()
            next(b for b in at.button if b.label == "查询城市").click().run()
        self.assertFalse(at.exception)
        captions = [c.value for c in at.caption]
        self.assertTrue(
            any(c == "行政层级：巴黎（Paris） → 法兰西岛（Île-de-France） → 法国（France）"
                for c in captions),
            captions,
        )


if __name__ == "__main__":
    unittest.main()
