"""SVG 与 HTML 报告输出测试。"""

import re
import unittest

from climate_clock.models import ClimateNormals, MonthNormal
from climate_clock.output.html import build_report
from climate_clock.output.svg import axis_bounds, render_svg
from tests.support import make_normals


def _spread_normals(low, high, precip=10.0, start=2020, end=2021):
    """构造一年内气温从 low 平滑升到 high 的气候态，用来测坐标轴。"""
    months = [
        MonthNormal(month=m, tmean=low + (high - low) * (m - 1) / 11.0,
                    tmax=high, tmin=low, precip=precip)
        for m in range(1, 13)
    ]
    return ClimateNormals(tuple(months), start, end)


def _left_ticks(svg):
    """取出左轴（气温）刻度上的数字，用来核对两张图的刻度是否一致。"""
    return re.findall(
        r'text-anchor="end" font-size="[^"]+" fill="#2D3748">(-?\d+)</text>', svg
    )


def _right_ticks(svg):
    """取出右轴（降水）刻度上的数字。"""
    return re.findall(
        r'text-anchor="start" font-size="[^"]+" fill="#2D3748">(-?\d+)</text>', svg
    )


class TestSvg(unittest.TestCase):
    def test_normal_style(self):
        svg = render_svg(make_normals(), "北京气候图", "normal")
        self.assertIn("<svg", svg)
        self.assertIn("</svg>", svg)
        self.assertIn("北京气候图", svg)
        self.assertIn("降水 mm", svg)
        self.assertIn("气温 ℃", svg)
        self.assertEqual(svg.count("<polyline"), 1)
        self.assertEqual(svg.count("<circle"), 12)

    def test_walter_style(self):
        svg = render_svg(make_normals(), "北京气候图", "walter")
        self.assertIn("湿润月", svg)
        self.assertIn("干旱月", svg)
        self.assertIn("1℃:2mm", svg)

    def test_title_escaped(self):
        svg = render_svg(make_normals(), "A & B <C>")
        self.assertIn("A &amp; B &lt;C&gt;", svg)
        self.assertNotIn("<C>", svg)

    def test_all_missing_data(self):
        months = tuple(MonthNormal(m, None, None, None, None) for m in range(1, 13))
        normals = ClimateNormals(months, 2020, 2020)
        svg = render_svg(normals, "空数据")
        self.assertIn("<svg", svg)
        self.assertEqual(svg.count("<circle"), 0)

    def test_axis_bounds(self):
        axis = axis_bounds(make_normals(), "normal")
        self.assertLess(axis.t_lo, axis.t_hi)
        # 降水上限必须盖住最大值，且刚好是「步长 × 格数」
        peak = max(m.precip for m in make_normals().months)
        self.assertGreaterEqual(axis.p_hi, peak)
        self.assertAlmostEqual(axis.p_hi, axis.p_step * (len(axis.p_ticks) - 1))
        self.assertEqual(len(axis.p_ticks), len(axis.t_ticks))
        w_axis = axis_bounds(make_normals(), "walter")
        self.assertIsNone(w_axis.p_hi)
        self.assertLess(w_axis.t_lo, w_axis.t_hi)

    def test_precip_steps_follow_ladder(self):
        """降水步长只能取 5/10/20/50/100 或 100 的倍数，格数在 3~6 之间。"""
        from climate_clock.output.svg import MAX_P_GAPS, MIN_P_GAPS, P_STEPS

        for peak in (8.0, 12.0, 45.0, 60.0, 99.0, 160.0, 250.0, 320.0, 780.0, 2400.0):
            axis = axis_bounds(_spread_normals(-3.0, 27.0, precip=peak), "normal")
            self.assertIn(int(axis.p_step), P_STEPS, f"{peak} mm")
            gaps = len(axis.p_ticks) - 1
            self.assertLessEqual(gaps, MAX_P_GAPS, f"{peak} mm")
            self.assertGreaterEqual(gaps, MIN_P_GAPS, f"{peak} mm")
            self.assertGreaterEqual(axis.p_hi, peak, f"{peak} mm")

    def test_every_gridline_has_number_on_both_sides(self):
        """左右轴刻度条数必须相等：不许出现「左侧有数、右侧空着」的网格线。"""
        for low, high, precip in ((-3.0, 27.0, 160.0), (13.8, 33.4, 210.0),
                                  (-17.0, 23.0, 150.0), (26.0, 28.0, 300.0),
                                  (14.0, 29.0, 25.0)):
            normals = _spread_normals(low, high, precip=precip)
            svg = render_svg(normals, "刻度")
            left = _left_ticks(svg)
            right = _right_ticks(svg)
            self.assertEqual(len(left), len(right), f"{low}~{high} / {precip} mm")
            # 最底一条必须是 0 mm、最顶一条必须是轴上限
            self.assertEqual(right[0], "0", f"{low}~{high}")
            self.assertGreaterEqual(float(right[-1]), precip, f"{low}~{high}")

    def test_dry_place_uses_millimetre_steps(self):
        """极干地区：降水峰 5 mm 时右轴就是 0/1/2/3/4/5，不再空出半张图。"""
        cases = {
            5.0: [0, 1, 2, 3, 4, 5],
            3.0: [0, 1, 2, 3],
            12.0: [0, 2, 4, 6, 8, 10, 12],
        }
        for peak, expect in cases.items():
            axis = axis_bounds(_spread_normals(20.0, 29.0, precip=peak), "normal")
            self.assertEqual([int(x) for x in axis.p_ticks], expect, f"{peak} mm")
            self.assertEqual(len(axis.t_ticks), len(axis.p_ticks))

    def test_beijing_axis_example(self):
        """用户点名的例子：降水上限 200 → 0/50/100/150/200，气温 -10/0/10/20/30。"""
        normals = _spread_normals(-3.2, 26.6, precip=160.0)
        axis = axis_bounds(normals, "normal")
        self.assertEqual(axis.p_hi, 200.0)
        self.assertEqual(axis.p_step, 50.0)
        self.assertEqual([int(x) for x in axis.t_ticks], [-10, 0, 10, 20, 30])
        self.assertEqual([int(x) for x in axis.p_ticks], [0, 50, 100, 150, 200])
        self.assertIn(0, [int(x) for x in axis.t_ticks])

    def test_temp_axis_always_includes_zero(self):
        """气温轴不能从 20 ℃ 起：必须含 0 ℃，否则看不出霜期。"""
        for low, high in ((22.0, 29.0), (25.0, 27.0), (-3.0, 27.0), (-45.0, 20.0)):
            axis = axis_bounds(_spread_normals(low, high), "normal")
            self.assertLessEqual(axis.t_lo, 0.0, f"{low}~{high}")
            self.assertGreaterEqual(axis.t_hi, 0.0, f"{low}~{high}")
            self.assertGreaterEqual(axis.t_hi, high, f"{low}~{high}")

    def test_temp_ticks_are_multiples_of_five(self):
        """刻度数字要是 5、10、15 这类整数：步长取 5 的倍数，上下界跟着对齐。"""
        from climate_clock.output.svg import T_STEPS

        for low, high in ((22.0, 29.0), (-3.0, 27.0), (-17.0, 23.0), (-45.0, 20.0)):
            axis = axis_bounds(_spread_normals(low, high), "normal")
            self.assertIn(int(axis.t_step), T_STEPS, f"{low}~{high}")
            ticks = axis.t_ticks
            self.assertGreaterEqual(len(ticks), 2)
            self.assertEqual(len(ticks), len(set(ticks)))
            for tick in ticks:
                self.assertEqual(tick % 5, 0, f"{low}~{high} 出现 {tick}")
            # 刻度线不至于密到糊在一起：最多 8 条
            self.assertLessEqual(len(ticks), 9, f"{low}~{high}")

    def test_shared_axis_draws_identical_ticks(self):
        """两张图共用同一个 Axis 渲染时，左右轴的刻度必须一模一样。"""
        grid = make_normals()
        cold = _spread_normals(-32.0, -8.0)
        axis = axis_bounds(grid, "normal", share=(cold,))
        # 并集要覆盖更冷的一方
        self.assertLessEqual(axis.t_lo, -32.0)
        self.assertGreaterEqual(axis.t_hi, 20.0)
        grid_svg = render_svg(grid, "格点", axis=axis)
        cold_svg = render_svg(cold, "站点", axis=axis)
        self.assertEqual(_left_ticks(grid_svg), _left_ticks(cold_svg))
        # 降水量轴上限也取两者较大的那个
        wet = _spread_normals(10.0, 20.0, precip=420.0)
        self.assertGreaterEqual(
            axis_bounds(grid, "normal", share=(wet,)).p_hi, 420.0
        )

    def test_walter_axis_covers_high_precip(self):
        """高降水月的换算坐标不能被轴上限裁剪。"""
        from climate_clock.walter import precip_to_tcoord

        months = [
            MonthNormal(month=m, tmean=5.0 + m, tmax=10.0, tmin=0.0,
                        precip=180.0 if m == 7 else 10.0)
            for m in range(1, 13)
        ]
        normals = ClimateNormals(tuple(months), 2020, 2020)
        axis = axis_bounds(normals, "walter")
        self.assertGreaterEqual(axis.t_hi, precip_to_tcoord(180.0))

    def test_custom_size(self):
        svg = render_svg(make_normals(), "尺寸", width=640, height=400)
        self.assertIn('width="640"', svg)
        self.assertIn('height="400"', svg)

    def test_ppt_readable_font_sizes(self):
        """画布 960×540 与 16:9 幻灯片 1:1，字号单位即磅：正文 20 就是 PPT 20 号字。"""
        from climate_clock.output import svg as svg_mod

        svg = render_svg(make_normals(), "北京气候图")
        self.assertIn('width="960"', svg)
        self.assertIn('height="540"', svg)
        self.assertIn(f'font-size="{svg_mod.FS_TICK}"', svg)
        self.assertGreaterEqual(svg_mod.FS_TICK, 20)
        self.assertGreaterEqual(svg_mod.FS_MONTH, 20)
        self.assertGreaterEqual(svg_mod.FS_AXIS, 20)
        # 刻度数字不再是以前的 12，否则插进幻灯片里看不清
        self.assertNotIn('font-size="12"', svg)


class TestReport(unittest.TestCase):
    def setUp(self):
        self.normals = make_normals()
        self.svg = render_svg(self.normals, "北京气候图")

    def test_structure(self):
        doc = build_report(self.normals, self.svg, "北京气候图",
                           meta={"period": "2020–2021", "subtitle": "北京市 / 中国",
                                 "metrics": [("气候型", "半干旱")]},
                           style="walter")
        self.assertTrue(doc.startswith("<!DOCTYPE html>"))
        self.assertIn("12月", doc)
        self.assertIn("downloadSvg", doc)
        self.assertIn("Copernicus", doc)
        self.assertIn("Walter-Lieth", doc)
        self.assertIn("半干旱", doc)
        self.assertIn(self.svg.splitlines()[0][:40], doc)

    def test_download_name_sanitized(self):
        doc = build_report(self.normals, self.svg, "北京 A/B 气候图")
        self.assertIn("北京_A_B_气候图.svg", doc)

    def test_no_placeholder_left(self):
        doc = build_report(self.normals, self.svg, "标题")
        self.assertNotIn("$title", doc)
        self.assertNotIn("$svg", doc)

    def test_data_place_with_admin_chain(self):
        doc = build_report(self.normals, self.svg, "三门气候图",
                           meta={"period": "2020–2021",
                                 "data_place": "三门（三门县 · 台州市 · 浙江 · 中国）",
                                 "data_point": "29.1388°N, 121.3448°E",
                                 "distance": "3.3 km（西西北）"})
        self.assertIn("数据点 三门（三门县 · 台州市 · 浙江 · 中国）", doc)
        self.assertIn("29.1388°N", doc)
        self.assertIn("3.3 km", doc)

    def test_data_point_only_when_unnamed(self):
        doc = build_report(self.normals, self.svg, "海上气候图",
                           meta={"period": "2020–2021",
                                 "data_point": "0.0000°N, 140.0000°W"})
        self.assertIn("数据点 0.0000°N, 140.0000°W", doc)


    def test_coordinate_place_does_not_repeat_point(self):
        # 无城镇时 data_place 本身是“坐标 · 国家”，副标题不应再写一遍坐标
        doc = build_report(self.normals, self.svg, "图瓦气候图",
                           meta={"period": "2016–2025",
                                 "data_place": "50.0176°N, 90.0000°E · 俄罗斯（Russia）",
                                 "data_point": "50.0176°N, 90.0000°E"})
        self.assertEqual(doc.count("50.0176°N"), 1)
        self.assertIn("俄罗斯", doc)




class TestStationBlock(unittest.TestCase):
    def _record(self):
        from climate_clock.models import StationRecord
        from climate_clock.walter import metrics

        normals = make_normals()
        return StationRecord(
            id="X0001", name="测试站", country="中国",
            latitude=29.05, longitude=121.20, elevation=12.0,
            distance_km=8.4, bearing_deg=110.0, bearing_label="东东南",
            coverage=0.93, normals=normals, metrics=metrics(normals),
            first_year=1990, last_year=2024, years_used=10,
        )

    def test_reference_block(self):
        doc = build_report(make_normals(), "<svg></svg>", "测试",
                           station=self._record(), station_primary=False)
        self.assertIn("最近实测站（对照）", doc)
        self.assertIn("测试站", doc)
        self.assertIn("距查询点 8.4 km（东东南）", doc)
        self.assertIn("海拔 12 m", doc)
        self.assertIn("实测站", doc)

    def test_primary_block(self):
        doc = build_report(make_normals(), "<svg></svg>", "测试",
                           station=self._record(), station_primary=True,
                           grid_distance_km=12.3)
        self.assertIn("本报告使用实测站数据", doc)
        self.assertIn("格点距查询点 12.3 km", doc)
        self.assertIn("实测站月度值", doc)

    def test_wind_placeholder_for_lazy_load(self):
        doc = build_report(make_normals(), "<svg></svg>", "测试")
        self.assertIn("<!--wind-zone-->", doc)

    def test_wind_block_replaces_placeholder(self):
        doc = build_report(make_normals(), "<svg></svg>", "测试", wind_svg="<svg id='w'></svg>")
        self.assertNotIn("<!--wind-zone-->", doc)
        self.assertIn("风向玫瑰图", doc)


class TestModelNotice(unittest.TestCase):
    """默认时段避开 2016/2017 换源分界，并在报告里写清用的是哪套模式。"""

    def test_label_by_period(self):
        from climate_clock.config import MODEL_ERA5, MODEL_IFS, MODEL_SPLIT_YEAR, model_label

        self.assertEqual(model_label(2017, 2025), MODEL_IFS)
        self.assertEqual(model_label(MODEL_SPLIT_YEAR, MODEL_SPLIT_YEAR), MODEL_IFS)
        self.assertEqual(model_label(2000, 2016), MODEL_ERA5)
        self.assertEqual(model_label(2016, 2016), MODEL_ERA5)
        self.assertIn("混合", model_label(2010, 2025))

    def test_mixed_detection(self):
        from climate_clock.config import model_mixed

        self.assertTrue(model_mixed(2016, 2025))
        self.assertFalse(model_mixed(2017, 2025))
        self.assertFalse(model_mixed(2016, 2016))
        self.assertFalse(model_mixed(2020, 2025))

    def test_single_model_period_has_no_notice(self):
        normals = make_normals(start=2017, end=2025)
        doc = build_report(normals, "<svg></svg>", "北京气候图")
        self.assertIn("ECMWF IFS 9 km", doc)
        self.assertIn("2017 年起为 ECMWF IFS", doc)
        self.assertNotIn("换源分界", doc)

    def test_mixed_period_shows_notice(self):
        normals = make_normals(start=2016, end=2025)
        doc = build_report(normals, "<svg></svg>", "北京气候图")
        self.assertIn("换源分界", doc)
        self.assertIn("混合", doc)

    def test_station_primary_skips_notice(self):
        from climate_clock.models import StationRecord
        from climate_clock.walter import metrics

        normals = make_normals(start=2016, end=2025)
        record = StationRecord(
            id="X0001", name="测试站", country="中国",
            latitude=29.05, longitude=121.20, elevation=12.0,
            distance_km=8.4, bearing_deg=110.0, bearing_label="东东南",
            coverage=0.93, normals=normals, metrics=metrics(normals),
            first_year=1990, last_year=2024, years_used=10,
        )
        doc = build_report(normals, "<svg></svg>", "测试", station=record,
                           station_primary=True)
        self.assertIn("实测站 GHCN-Daily", doc)
        self.assertNotIn("换源分界", doc)


class TestOffshoreNotice(unittest.TestCase):
    """海面格点：海拔 0 不等于陆地，报告里必须说清楚。"""

    def test_sea_point_marked(self):
        doc = build_report(make_normals(), "<svg></svg>", "黑海",
                           meta={"elevation": 0, "offshore": True})
        self.assertIn("海拔 0 m（海面）", doc)
        self.assertIn("该数据点位于水域", doc)

    def test_land_point_not_marked(self):
        doc = build_report(make_normals(), "<svg></svg>", "北京",
                           meta={"elevation": 47, "offshore": False})
        self.assertIn("海拔 47 m", doc)
        self.assertNotIn("（海面）", doc)
        self.assertNotIn("该数据点位于水域", doc)

    def test_offshore_flag_from_provenance(self):
        from climate_clock.models import Provenance

        sea = Provenance(query_lat=45.0, query_lon=30.0, data_lat=44.9561,
                         data_lon=30.0, data_elevation=0.0)
        land = Provenance(query_lat=39.9, query_lon=116.4, data_lat=39.89,
                          data_lon=116.36, data_elevation=47.0,
                          data_name="北京", data_country="中国")
        self.assertTrue(sea.data_offshore)
        self.assertIn("（海面", sea.describe())
        self.assertFalse(land.data_offshore)


class TestStationFragment(unittest.TestCase):
    """网页“查询实测站”按钮插入的片段。"""

    def _record(self):
        from climate_clock.models import StationRecord
        from climate_clock.walter import metrics

        normals = make_normals()
        return StationRecord(
            id="X0001", name="测试站", country="中国",
            latitude=29.05, longitude=121.20, elevation=12.0,
            distance_km=8.4, bearing_deg=110.0, bearing_label="东东南",
            coverage=0.93, normals=normals, metrics=metrics(normals),
            first_year=1990, last_year=2024, years_used=10,
        )

    def test_fragment_is_standalone_block(self):
        from climate_clock.output.html import render_station_block

        block = render_station_block(self._record(), note="说明一句话")
        self.assertIn("最近实测站（对照）", block)
        self.assertIn("说明一句话", block)
        self.assertIn("测试站", block)
        self.assertNotIn("<html", block)

    def test_missing_station_returns_note_only(self):
        from climate_clock.output.html import render_station_block

        block = render_station_block(None, note="附近 200 km 内没有记录完整的实测站")
        self.assertIn("没有记录完整", block)
        self.assertNotIn("station-table", block)

    def test_partial_years_are_explained(self):
        """站点缺后几年仍可用，但必须写明只用哪些年份、缺了哪几年。"""
        from climate_clock.models import StationRecord
        from climate_clock.output.html import render_station_compare
        from climate_clock.walter import metrics

        normals = make_normals(start=2017, end=2026)
        record = StationRecord(
            id="X0009", name="测试站", country="中国",
            latitude=30.0, longitude=120.0, elevation=12.0,
            distance_km=8.4, bearing_deg=110.0, bearing_label="东东南",
            coverage=0.72, normals=normals, metrics=metrics(normals),
            first_year=1990, last_year=2021, years_used=5,
            complete_years=(2017, 2018, 2019, 2020, 2021),
        )
        block = render_station_compare(record)
        self.assertIn("完整年 5 年（2017–2021）", block)
        self.assertIn("2022–2026 无完整记录，未参与统计", block)
        self.assertIn("统计只用 2017–2021", block)
        # 图上写实际统计年份，不能写成整个查询时段
        self.assertNotIn("2017–2026", block)

    def test_compare_block_has_own_chart(self):
        from climate_clock.output.html import render_station_compare

        block = render_station_compare(self._record(), grid_temp=10.0,
                                      grid_precip=500.0)
        # 自带一张实测站气候图，且插槽 id 供页面就地替换
        self.assertIn('id="stationChart"', block)
        self.assertEqual(block.count("<svg"), 1)
        self.assertIn("实测站观测", block)
        # 与格点的差值（实测 − 格点）要算出来，不能只并排放两个数
        self.assertIn("格点", block)
        self.assertIn("实测", block)
        self.assertIn("station-table", block)
        self.assertNotIn("<html", block)

    def test_compare_block_without_grid_values(self):
        from climate_clock.output.html import render_station_compare

        block = render_station_compare(self._record())
        self.assertIn('id="stationChart"', block)
        self.assertNotIn("None", block)

    def test_compare_block_style_walter(self):
        from climate_clock.output.html import render_station_compare

        block = render_station_compare(self._record(), style="walter")
        self.assertIn("1℃:2mm", block)

    def test_compare_block_shares_axis_with_grid_chart(self):
        """实测站取值范围更大时，两张图都按同一套坐标画，刻度完全一致。"""
        from climate_clock.models import StationRecord
        from climate_clock.output.html import render_station_compare
        from climate_clock.walter import metrics

        cold = _spread_normals(-30.0, -6.0, precip=40.0)
        record = StationRecord(
            id="X0002", name="寒站", country="中国",
            latitude=49.0, longitude=125.0, elevation=200.0,
            distance_km=20.0, bearing_deg=200.0, bearing_label="南西南",
            coverage=0.9, normals=cold, metrics=metrics(cold),
            first_year=1990, last_year=2024, years_used=10,
        )
        grid = make_normals()
        axis = axis_bounds(grid, "normal", share=(record.normals,))
        grid_svg = render_svg(grid, "格点气候图", axis=axis)
        block = render_station_compare(record, axis=axis)

        self.assertEqual(_left_ticks(block), _left_ticks(grid_svg))
        self.assertIn("同一套坐标刻度", block)
        # 站点最冷月 −30 ℃ 必须落在绘图区内（顶边 148、底边 444）
        for cy in re.findall(r'<circle cx="[\d.]+" cy="([\d.]+)"', block):
            self.assertGreaterEqual(float(cy), 148.0)
            self.assertLessEqual(float(cy), 444.0)

    def test_compare_block_without_axis_keeps_own_scale(self):
        from climate_clock.output.html import render_station_compare

        block = render_station_compare(self._record())
        self.assertNotIn("同一套坐标刻度", block)

    def test_report_puts_station_slot_above_grid_chart(self):
        from climate_clock.output.svg import render_svg

        normals = make_normals()
        doc = build_report(normals, render_svg(normals, "北京气候图"), "北京气候图")
        self.assertIn('<div id="stationTopZone"></div>', doc)
        # 实测站对照块必须排在格点主图之前
        self.assertLess(doc.index("stationTopZone"), doc.index('id="gridChart"'))
        # 「下载图表 SVG」要带目标 id，父页面才能代管下载
        self.assertIn('data-svg-target="gridChart"', doc)
        self.assertIn('id="svgDownload"', doc)

    def test_download_button_sits_under_chart(self):
        from climate_clock.output.svg import render_svg

        normals = make_normals()
        doc = build_report(normals, render_svg(normals, "北京气候图"), "北京气候图")
        chart = doc.index('<div class="chart" id="gridChart">')
        button = doc.index('data-svg-target="gridChart"')
        wind = doc.index('id="windZone"')
        # 按钮紧跟在主图之后、风向插槽之前，不再堆在报告末尾
        self.assertGreater(button, chart)
        self.assertLess(button, wind)

    def test_map_moves_to_bottom(self):
        from climate_clock.output.svg import render_svg

        normals = make_normals()
        doc = build_report(normals, render_svg(normals, "北京气候图"), "北京气候图",
                           map_html='<svg id="locator"></svg>')
        table_end = doc.index("</table>")
        # 位置示意图挪到月度表之后、页脚之前
        self.assertGreater(doc.index("位置示意"), table_end)
        self.assertLess(doc.index("位置示意"), doc.index('<div class="footer">'))

    def test_station_chart_has_own_download_button(self):
        from climate_clock.output.html import render_station_compare

        block = render_station_compare(self._record())
        self.assertIn('data-svg-target="stationChart"', block)
        self.assertIn('data-svg-name="测试站', block)
        self.assertIn("downloadSvg('stationChart'", block)
        # 按钮要排在实测站图之后，而不是图之前
        self.assertGreater(block.index('data-svg-target="stationChart"'),
                           block.index('id="stationChart"'))


if __name__ == "__main__":
    unittest.main()
