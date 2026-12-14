"""把 SVG 与数据表组合成自包含 HTML 报告（模板与代码分离）。"""

from importlib import resources
from string import Template

from ..config import MODEL_NOTE, MODEL_SPLIT_YEAR, model_label, model_mixed
from ..models import ClimateNormals
from .svg import render_svg

FOOTER = (
    "数据来源：Open-Meteo Historical Weather API（ECMWF 再分析，"
    "Copernicus Climate Change Service），非商业用途。城市坐标来自 Open-Meteo Geocoding API。"
    "气温为日最高/最低温均值按月平均；降水为逐年同月总量平均。"
    "Walter-Lieth 图采用 1℃:2mm 刻度（>100mm 压缩）与 Gaussen P&lt;2T 干湿月判据。"
)


def _model_footer(start_year, end_year):
    """在页脚写明本时段实际用的是哪套模式，以及为什么要区分。"""
    return f"{FOOTER} 本图时段使用 {model_label(start_year, end_year)}。{MODEL_NOTE}"


def _offshore_notice(meta):
    """海拔 0 的格点落在水域时，明确说明这是海面气象值而非陆地观测。"""
    if not meta.get("offshore"):
        return ""
    return (
        '<div class="callout">该数据点位于水域（附近无地名可归属），'
        "海拔 0 m 表示海面而不是陆地；数值来自再分析模式在该格点的海面气象结果，"
        "与岸上站点观测会有差别。</div>"
    )


def _mixed_notice(start_year, end_year):
    """时段跨过模式分界年时给出醒目提示，避免把台阶当成气候信号。"""
    if not model_mixed(start_year, end_year):
        return ""
    return (
        '<div class="callout">'
        f"本图时段跨越 {MODEL_SPLIT_YEAR} 年换源分界：{MODEL_SPLIT_YEAR - 1} 年及以前为 "
        f"ERA5 0.25°，{MODEL_SPLIT_YEAR} 年起为 IFS 9 km。两段模式在交界处存在约 1 ℃ "
        f"的系统性差异，跨年份比较时请留意。把起始年改为 {MODEL_SPLIT_YEAR} 可只保留一套模式。"
        "</div>"
    )


def _load_template():
    text = resources.files("climate_clock").joinpath("templates/report.html").read_text(encoding="utf-8")
    return Template(text)


def _fmt(value, digits=1):
    return "—" if value is None else f"{value:.{digits}f}"


def _safe_name(title):
    return "".join(c if (c.isalnum() or c in "-_") else "_" for c in title) or "climate"


def _station_table(record):
    """实测站的月度对照表（只放均温与降水，避免与主表混淆）。"""
    rows = []
    for month in record.normals.months:
        rows.append(
            "<tr>"
            f"<td>{month.label}</td>"
            f"<td>{_fmt(month.tmean, 2)}</td>"
            f"<td>{_fmt(month.precip, 1)}</td>"
            "</tr>"
        )
    return (
        '<table class="station-table"><thead><tr>'
        "<th>月份</th><th>月均温 ℃</th><th>月降水 mm</th>"
        "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>"
    )


def _station_meta_line(record):
    bits = [record.label]
    if record.country:
        bits.append(record.country)
    if record.elevation is not None:
        bits.append(f"海拔 {record.elevation:.0f} m")
    bits.append(f"距查询点 {record.offset_text}")
    if record.record_span:
        bits.append(f"记录 {record.record_span}")
    bits.append(f"本时段有效率 {record.coverage * 100:.0f}%")
    if record.complete_years:
        bits.append(f"完整年 {len(record.complete_years)} 年（{record.stat_period}）")
    if record.missing_text:
        # 站点缺失年份不否掉站点：只用完整的年份算，但必须写明缺了哪几年
        bits.append(f"{record.missing_text} 无完整记录，未参与统计")
    if any(month.tmax is None for month in record.normals.months):
        # 有些站只报日平均气温（GHCN 里的中国站很常见），说明一下免得当成漏算
        bits.append("部分月份仅有平均气温（该站未报最高/最低温）")
    return " · ".join(bits)


def _station_block(record, primary=False, grid_distance=None):
    if record is None:
        return ""
    meta = f'<p class="note">{_station_meta_line(record)}</p>'
    if primary:
        compare = ""
        if grid_distance:
            compare = (f"（格点距查询点 {grid_distance:.1f} km，"
                       f"实测站更近）")
        return (
            '<p class="callout">本报告使用实测站数据' + compare +
            "，未使用格点数据。</p>"
            '<h2>实测站月度值</h2><div class="station">' + meta +
            _station_table(record) + "</div>"
        )
    return (
        "<h2>最近实测站（对照）</h2>"
        '<div class="station">' + meta + _station_table(record) +
        '<p class="note">该站为 GHCN-Daily 实测记录，与上方格点数据来源不同；'
        "两者的差异既有观测与模式的差别，也有站点与格点位置、海拔不同的影响。"
        "</p></div>"
    )


def render_station_block(record, note="", grid_distance_km=None):
    """独立渲染实测站区块（纯表格版），供报告底部作为“对照”使用。"""
    if record is None:
        return f'<p class="note">{note}</p>' if note else ""
    block = _station_block(record, primary=False, grid_distance=grid_distance_km)
    return f'<p class="note">{note}</p>' + block if note else block


def _signed(value, digits=1, unit=""):
    """带正负号的差值，如 ``+0.7 ℃`` / ``−211.7 mm``。"""
    if value is None:
        return ""
    return f"{value:+.{digits}f}{unit}".replace("-", "−")


def _compare_line(record, grid_temp, grid_precip):
    """实测站与格点的年均温 / 年降水差值（实测 − 格点），每条一行。"""
    lines = []
    station_temp = record.normals.annual_mean_temp
    if station_temp is not None:
        text = f"年均温 {station_temp:.2f} ℃"
        if grid_temp is not None:
            text += (f"（格点 {grid_temp:.2f} ℃，"
                     f"实测 {_signed(station_temp - grid_temp, 2, ' ℃')}）")
        lines.append(text)
    station_precip = record.normals.annual_precip
    if station_precip is not None:
        text = f"年降水 {station_precip:.1f} mm"
        if grid_precip is not None:
            text += (f"（格点 {grid_precip:.1f} mm，"
                     f"实测 {_signed(station_precip - grid_precip, 1, ' mm')}）")
        lines.append(text)
    return "<br>".join(lines)


def render_station_compare(record, note="", grid_distance_km=None, style="normal",
                           grid_temp=None, grid_precip=None, grid_model="",
                           axis=None):
    """网页“查询最近实测站”按钮插入的**对比区块**（图 + 表，放在报告靠上处）。

    与 ``render_station_block`` 的区别：这里带一张实测站自己的气候图，且整块
    插在格点主图**上方**，让两个数据源上下并置、直接对比；格点主图保持不动。

    ``axis``：与主图共用的坐标范围（``svg.axis_bounds(..., share=(...)`` 算出来）。
    不传就按站点自己的取值范围画——那样两张图的刻度会对不上。
    """
    if record is None:
        return f'<p class="note">{note}</p>' if note else ""

    chart_meta = {
        # 图上写实际参与统计的年份，而不是查询时段（站点可能缺后几年）
        "period": record.stat_period or record.normals.period,
        "subtitle": " · ".join(x for x in ("实测站 GHCN-Daily", record.country) if x),
        "elevation": record.elevation,
    }
    svg = render_svg(record.normals, title=f"{record.name} 实测站气候图",
                     style=style, meta=chart_meta, axis=axis)
    compare = _compare_line(record, grid_temp, grid_precip)

    closer = ""
    if grid_distance_km is not None and record.distance_km < grid_distance_km:
        closer = f"实测站比格点更近（{record.distance_km:.1f} km < {grid_distance_km:.1f} km）。"

    source = grid_model or "Open-Meteo 再分析格点"
    notice = "<br>".join(bit for bit in (compare, closer) if bit)
    # 每张图下面各带一个下载按钮：目标 id 写死在自己身上，父页面按 data-svg-target 代管，
    # 报告被单独保存时则走模板里的内联 downloadSvg(目标, 文件名)。
    svg_name = f"{_safe_name(f'{record.name} 实测站气候图')}.svg"
    return (
        '<section class="station-top">'
        '<h2>实测站观测（NOAA GHCN-Daily）</h2>'
        f'<p class="note">{_station_meta_line(record)}</p>'
        + (f'<p class="callout">{notice}</p>' if notice else "")
        + f'<div class="chart" id="stationChart">{svg}</div>'
        + '<div class="chart-actions">'
        f'<button type="button" data-svg-target="stationChart" data-svg-name="{svg_name}" '
        f"onclick=\"downloadSvg('stationChart', '{svg_name}')\">下载图表 SVG</button>"
        '</div>'
        + _station_table(record)
        + (f'<p class="note">该站 {record.missing_text} 没有整年完整记录，'
           f"统计只用 {record.stat_period} 这些完整年份，属于正常缺测而非漏算。</p>"
           if record.missing_text else "")
        + f'<p class="note">上图为实测站观测，下图为 {source} 的模式值，两者来源不同；'
        "差异既有观测与模式的差别，也有站点与格点位置、海拔不同的影响。"
        "站点常滞后一年入库，故其统计可能比格点少最近一年。"
        + ("两张图使用同一套坐标刻度（每条网格线左右各一个数字：左侧气温、"
           "右侧降水，气温轴含 0 ℃），上下逐月直接比对即可。" if axis is not None else "")
        + "</p>"
        "</section>"
    )


def build_report(normals: ClimateNormals, svg, title="城市气候图", meta=None, style="normal",
                 wind_svg="", map_html="", station=None, station_primary=False,
                 station_note="", grid_distance_km=None):
    meta = meta or {}
    metrics = [
        ("年平均气温", f"{_fmt(normals.annual_mean_temp, 2)} ℃"),
        ("年降水量", f"{_fmt(normals.annual_precip, 1)} mm"),
        ("数据来源", "实测站 GHCN-Daily" if station_primary
         else model_label(normals.start_year, normals.end_year)),
    ]
    metrics += list(meta.get("metrics", []))
    if meta.get("distance"):
        metrics.append(("数据点距离", meta["distance"]))

    cards = "".join(
        f'<div class="card"><div class="label">{label}</div>'
        f'<div class="value">{value}</div></div>'
        for label, value in metrics
    )

    rows = []
    for month in normals.months:
        wet = "湿润" if month.wet is True else "干旱" if month.wet is False else "—"
        rows.append(
            "<tr>"
            f"<td>{month.label}</td>"
            f"<td>{_fmt(month.tmean, 2)}</td>"
            f"<td>{_fmt(month.tmax, 1)}</td>"
            f"<td>{_fmt(month.tmin, 1)}</td>"
            f"<td>{_fmt(month.precip, 1)}</td>"
            f"<td>{wet}</td>"
            "</tr>"
        )

    style_label = "Walter-Lieth" if style == "walter" else "双轴气温降水图"
    place = meta.get("data_place") or ""
    data_point = meta.get("data_point") or ""
    # 半径内没有城镇时，数据点名称本身就是坐标（如“50.0176°N, 90.0000°E · 俄罗斯（Russia）”），
    # 此时不再单独写一遍“坐标”。
    point_in_place = bool(place and data_point and data_point in place)
    subtitle_line = " · ".join(
        part for part in (
            f"统计时段 {normals.period}",
            f"样式 {style_label}",
            meta.get("subtitle"),
            f"数据点 {place}" if place else None,
            f"坐标 {data_point}" if place and data_point and not point_in_place else None,
            f"数据点 {data_point}" if data_point and not place else None,
            f"海拔 {_fmt(meta['elevation'], 0)} m"
            + ("（海面）" if meta.get("offshore") else "")
            if meta.get("elevation") is not None else None,
            f"缺测日 {normals.missing_days} 天" if normals.missing_days else None,
        ) if part
    )

    source_block = _station_block(station, primary=station_primary,
                                  grid_distance=grid_distance_km)
    if station_note:
        source_block = f'<p class="note">{station_note}</p>' + source_block

    footer = _model_footer(normals.start_year, normals.end_year)
    if station is not None or station_primary:
        footer += " 实测站数据来自 NOAA GHCN-Daily（公有领域）。"

    return _load_template().safe_substitute(
        title=title,
        subtitle_line=subtitle_line,
        cards=cards,
        notice_block=(
            # 主数据是实测站时不存在“换源”问题，不再提示格点模式分界
            (_offshore_notice(meta)
             + (_mixed_notice(normals.start_year, normals.end_year)
                if not station_primary else ""))
        ),
        svg=svg,
        wind_block=(
            '<h2>风向玫瑰图</h2><div class="chart">' + wind_svg + "</div>"
            if wind_svg else "<!--wind-zone-->"
        ),
        map_block=(
            "<h2>位置示意（滚轮缩放 · 拖拽平移 · 双击复位）</h2>"
            '<div class="chart">' + map_html + "</div>"
            if map_html else ""
        ),
        table_rows="".join(rows),
        station_block=source_block,
        download_name=f"{_safe_name(title)}.svg",
        footer=footer,
    )
