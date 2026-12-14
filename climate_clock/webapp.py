"""Streamlit 网页界面（可选依赖 streamlit，matplotlib 为可选增强）。"""

import io

import streamlit as st
import streamlit.components.v1 as components

from . import cache, geo
from .config import (
    DEFAULT_END_YEAR,
    DEFAULT_START_YEAR,
    MIN_YEAR,
    MODEL_SPLIT_YEAR,
    Settings,
    model_label,
    model_mixed,
)
from .errors import ClimateClockError
from .output.html import build_report
from .output.map import render_map
from .output.svg import render_svg
from .output.windrose import render_windrose
from .service import (
    apply_wind,
    attach_station,
    attach_station_preview,
    build_result_with_fallback,
    search_locations,
)

try:
    from .output import chart_mpl
    HAS_MATPLOTLIB = True
except ImportError:
    HAS_MATPLOTLIB = False


def _embed_html(fragment, height):
    """嵌入自带脚本的 HTML 片段。

    Streamlit ≥1.68 用 st.iframe 取代了 components.html（后者 2026-06 移除），
    这里做一层兼容，旧版本仍可运行。
    """
    iframe = getattr(st, "iframe", None)
    if callable(iframe):
        iframe(fragment, height=height)
    else:  # pragma: no cover - 仅旧版 Streamlit
        components.html(fragment, height=height, scrolling=False)


def _meta(result):
    location = result.location
    provenance = result.provenance
    return {
        "period": result.normals.period,
        "subtitle": " / ".join(x for x in (location.admin1, location.country) if x),
        "elevation": result.series.elevation if result.series.elevation is not None else location.elevation,
        "metrics": [
            ("湿润月 / 干旱月", f"{result.metrics.wet_count} / {result.metrics.dry_count}"),
            ("气候型", result.metrics.regime),
        ],
        "provenance": provenance,
        "distance": provenance.offset_text if provenance else "",
        "data_point": provenance.data_point if provenance else "",
        "data_place": provenance.data_title if provenance else "",
        "query_point": provenance.query_point if provenance else "",
    }


def _render_chart(result, style, title, meta):
    if HAS_MATPLOTLIB:
        fig = (chart_mpl.plot_walter_lieth(result.normals, title, meta)
               if style == "walter" else chart_mpl.plot_dual_axis(result.normals, title, meta))
        st.pyplot(fig)
        st.download_button(
            "下载图表 PNG", chart_mpl.fig_to_png(fig),
            file_name=f"{result.location.name}_气候图.png", mime="image/png",
        )
    else:
        st.caption("未检测到 matplotlib，使用零依赖 SVG 图表。")
        svg = render_svg(result.normals, title=title, style=style, meta=meta)
        _embed_html(svg, 580)
        st.download_button(
            "下载图表 SVG", svg.encode("utf-8"),
            file_name=f"{result.location.name}_气候图.svg", mime="image/svg+xml",
        )


def _coord_row(label, degree_limit, positive, negative, hemisphere_label, key):
    """一行坐标输入：度 | 分 | 方向（度与分均可输入 1 位小数）。

    标签刻意用「°」「′」和 E/W、N/S，保持 1–3 个字符，
    避免侧栏窄列里换行导致同一行输入框上下错位。
    """
    col_deg, col_min, col_dir = st.columns([1.0, 0.9, 0.9])
    degrees = col_deg.number_input(
        f"{label}°", min_value=0.0, max_value=float(degree_limit), value=None,
        step=0.1, format="%.1f", key=f"{key}_deg", placeholder="度",
    )
    minutes = col_min.number_input(
        f"{label}′", min_value=0.0, max_value=59.9, value=0.0,
        step=0.1, format="%.1f", key=f"{key}_min",
    )
    direction = col_dir.selectbox(
        hemisphere_label, (positive, negative), index=0, key=f"{key}_dir",
    )
    return degrees, minutes, direction == negative


def _combine(degrees, minutes, negative):
    if degrees is None:
        return None
    value = float(degrees) + float(minutes or 0) / 60.0
    return -value if negative else value


def main():
    st.set_page_config(page_title="城市气候图生成器", page_icon="🌤️", layout="wide")
    settings = Settings.from_env()

    st.title("城市气温与降水气候图")
    st.caption(
        "输入城市 → 查询 Open-Meteo ERA5 历史数据 → 按月聚合为多年气候态 → 绘制气温降水图。"
        "数据非商业用途，源自 ECMWF ERA5 / Copernicus Climate Change Service。"
    )

    with st.sidebar:
        st.header("查询设置")
        mode = st.radio("输入方式", ("城市名", "经纬度"), horizontal=True)

        target = ""
        if mode == "城市名":
            target = (st.text_input(
                "城市名", value="北京",
                help="中文或英文均可，如 三门县、北京、Paris；也可加省份消歧：三门, 浙江",
            ) or "").strip()
        else:
            st.caption("经度一行、纬度一行；度与分均可输入 1 位小数，「度」留空则无法查询")
            lon_deg, lon_min, lon_west = _coord_row("经度", 180, "E", "W", "E/W", "lon")
            lat_deg, lat_min, lat_south = _coord_row("纬度", 90, "N", "S", "N/S", "lat")
            longitude = _combine(lon_deg, lon_min, lon_west)
            latitude = _combine(lat_deg, lat_min, lat_south)
            if latitude is None or longitude is None:
                st.caption("请填写经度与纬度的「度」")
            elif abs(latitude) > 90 or abs(longitude) > 180:
                st.error("度数与分数合计超范围：纬度需 ≤ 90°，经度需 ≤ 180°")
                latitude = longitude = None
            else:
                target = f"{latitude:.6f},{longitude:.6f}"
                st.caption(f"坐标：{geo.format_coord(latitude, longitude)}")

        years = st.slider("统计年份范围", MIN_YEAR, DEFAULT_END_YEAR,
                          value=(DEFAULT_START_YEAR, DEFAULT_END_YEAR))
        st.caption(
            f"{MODEL_SPLIT_YEAR} 年起为 ECMWF IFS（9 km），{MODEL_SPLIT_YEAR - 1} 年及以前为 "
            f"ERA5（0.25°）；两段在交界处约有 1 ℃ 台阶，默认从 {MODEL_SPLIT_YEAR} 年开始。"
        )
        style_label = st.radio("图表样式", ["双轴气温降水图", "Walter-Lieth 标准图"])
        if mode == "城市名":
            count = st.number_input("同名城市候选项数量", min_value=1, max_value=20,
                                    value=settings.geocode_count)
        else:
            count = settings.geocode_count
        use_cache = st.checkbox("使用本地缓存（7 天）", value=True)
        want_station = st.checkbox("查询最近实测站（额外一次 NOAA 请求）", value=False,
                                   help="不勾选时只显示最近站的距离与方位，不发请求")
        want_wind = st.checkbox("加载风向玫瑰图（额外一次请求）", value=False)

        col_search, col_clear = st.columns(2)
        with col_search:
            search = st.button("查询城市" if mode == "城市名" else "查询坐标",
                               type="primary")
        with col_clear:
            if st.button("清除缓存"):
                st.info(f"已清除 {cache.clear(settings=settings)} 条缓存")

        st.markdown("---")
        st.markdown(
            "**数据口径**\n\n"
            "- 气温：日最高/最低温均值，按月求多年平均\n"
            "- 降水：逐年同月总量，再对多年求平均\n"
            "- Walter-Lieth：1℃:2mm，P<2T 为干旱月"
        )

    if search:
        if not target:
            st.error("请输入城市名，或填写经纬度的「度」后再查询。")
            st.stop()
        with st.spinner("正在检索位置…"):
            try:
                locations = search_locations(target, settings=settings, count=int(count),
                                             use_cache=use_cache)
            except ClimateClockError as exc:
                st.error(f"城市检索失败：{exc}")
                locations = []
        st.session_state.locations = locations
        st.session_state.auto_build = bool(locations)

    locations = st.session_state.get("locations") or []
    if not locations:
        st.info("请在左侧输入城市并点击「查询城市」。")
        st.stop()

    if len(locations) > 1:
        index = st.selectbox(
            f"找到 {len(locations)} 个候选，请选择：",
            options=list(range(len(locations))),
            format_func=lambda i: (
                f"{locations[i].label()} "
                f"[{'本地' if locations[i].source == 'local' else '在线'}] "
                f"({locations[i].latitude}, {locations[i].longitude})"
            ),
            key="location_index",
        )
    else:
        index = 0

    generate = st.button("生成 / 更新图表")
    auto_build = st.session_state.pop("auto_build", False)

    if not (auto_build or generate):
        result = st.session_state.get("result")
        if result is None:
            st.info("已找到城市，请点击「生成 / 更新图表」。")
            st.stop()
    else:
        with st.spinner("正在获取历史日值数据（首次查询可能需几秒）…"):
            try:
                result = build_result_with_fallback(locations[index], years[0], years[1],
                                                    settings=settings, use_cache=use_cache,
                                                    with_wind=want_wind)
                result = attach_station_preview(result)
                if want_station:
                    result = attach_station(result, settings=settings, use_cache=use_cache)
            except ClimateClockError as exc:
                st.error(f"数据获取失败：{exc}")
                st.stop()
        st.session_state.result = result

    result = st.session_state.get("result")
    if result is None:
        st.stop()
    if want_wind and result.wind is None:
        with st.spinner("正在获取风向数据…"):
            try:
                result = apply_wind(result, settings=settings, use_cache=use_cache)
                st.session_state.result = result
            except ClimateClockError as exc:
                st.warning(f"风向数据获取失败：{exc}")
    if result.from_cache:
        st.caption("本次结果来自本地缓存。")
    if result.provenance is not None:
        st.caption(f"数据位置：{result.provenance.describe()}")
        if result.provenance.data_name or result.provenance.data_admin:
            chain = result.provenance.data_admin
            if result.provenance.data_name:
                chain = (result.provenance.data_name,) + chain
            st.caption("行政层级：" + " → ".join(chain))
    if result.source_kind == "station":
        st.success("本报告使用实测站数据（实测站比再分析格点更近），未使用格点数据。")
    elif result.station is not None:
        site = result.station
        st.markdown("##### 最近实测站（对照）")
        st.caption(
            f"{site.label} · {site.country} · 海拔 {site.elevation:.0f} m · "
            f"距查询点 {site.offset_text} · 有效率 {site.coverage * 100:.0f}% · "
            f"年均 {site.normals.annual_mean_temp} ℃ / 年降水 {site.normals.annual_precip} mm"
        )
        st.dataframe(
            [{"月份": m.label, "均温 ℃": m.tmean, "降水 mm": m.precip}
             for m in site.normals.months],
            hide_index=True,
        )
    if result.station is None and result.station_preview:
        site = result.station_preview[0]
        st.caption(f"最近实测站：{site.summary_text}。"
                   "勾选侧栏「查询最近实测站」可取数并附表。")
    if result.station_note:
        st.caption(result.station_note)

    style = "walter" if style_label == "Walter-Lieth 标准图" else "normal"
    title = result.title()
    meta = _meta(result)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("年平均气温", f"{result.normals.annual_mean_temp} ℃")
    c2.metric("年降水量", f"{result.normals.annual_precip} mm")
    c3.metric("湿润月 / 干旱月", f"{result.metrics.wet_count} / {result.metrics.dry_count}")
    c4.metric("气候型", result.metrics.regime)

    _render_chart(result, style, title, meta)

    map_html = ""
    if result.provenance is not None:
        provenance = result.provenance
        map_html = render_map(
            provenance.query_lat, provenance.query_lon,
            provenance.data_lat, provenance.data_lon,
            data_label=provenance.data_label,
            distance_text=provenance.offset_text if provenance.distance_km >= 0.5 else "",
            title=f"{provenance.data_label} 位置示意",
        )

    if map_html:
        st.markdown("##### 位置示意")
        _embed_html(map_html, 380)

    if result.wind is not None:
        st.markdown("##### 风向玫瑰图")
        _embed_html(
            render_windrose(result.wind, title=f"{result.location.name} 风向玫瑰图"), 430
        )
        st.caption(
            f"主导风向 {result.wind.dominant_label}"
            f"（{result.wind.share(result.wind.dominant_sector) * 100:.0f}% 天数）· "
            f"平均风速 {result.wind.mean_speed} m/s · 基于 {result.wind.n_days} 个日主导风向"
        )

    svg = render_svg(result.normals, title=title, style=style, meta=meta)
    document = build_report(
        result.normals, svg, title=title, meta=meta, style=style,
        wind_svg=render_windrose(result.wind, title=f"{result.location.name} 风向玫瑰图"),
        map_html=map_html,
        station=result.station,
        station_primary=result.source_kind == "station",
        station_note=result.station_note,
        grid_distance_km=(result.provenance.distance_km
                          if result.source_kind == "station" and result.provenance else None),
    )
    st.download_button(
        "下载完整 HTML 报告", document.encode("utf-8"),
        file_name=f"{result.location.name}_气候报告.html", mime="text/html",
    )

    with st.expander("查看 12 个月数据"):
        st.dataframe(result.normals.rows())

    st.caption(
        f"坐标 {result.location.coordinates()} · 时区 {result.location.timezone or '—'} · "
        f"统计 {result.normals.period} · 缺测日 {result.normals.missing_days} 天 · "
        f"数据来源：Open-Meteo / {model_label(result.normals.start_year, result.normals.end_year)}"
        " / Copernicus C3S"
    )
    if model_mixed(result.normals.start_year, result.normals.end_year):
        st.warning(
            f"统计时段跨越 {MODEL_SPLIT_YEAR} 年换源分界：{MODEL_SPLIT_YEAR - 1} 年及以前为 "
            f"ERA5 0.25°、{MODEL_SPLIT_YEAR} 年起为 IFS 9 km，交界处约有 1 ℃ 的系统性差异。"
        )
