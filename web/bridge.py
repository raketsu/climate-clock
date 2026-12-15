"""浏览器端桥接层：把 climate_clock 的核心能力暴露给 JavaScript。

由 Pyodide 加载执行，不依赖任何第三方包。约定：所有对外函数只收发
字符串（JSON），避免 PyProxy 在 JS/Python 之间来回转换。
"""

import json
import os
import sys

ROOT = "/home/pyodide"
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

os.environ.setdefault("CLIMATE_CACHE_DIR", "/tmp/climate-clock-cache")

from climate_clock import service  # noqa: E402
from climate_clock.config import model_label, model_mixed, set_proxy  # noqa: E402
from climate_clock.models import Location  # noqa: E402
from climate_clock.output.html import (build_report,  # noqa: E402
                                        render_station_compare)
from climate_clock.output.map import render_map  # noqa: E402
from climate_clock.output.svg import axis_bounds, render_svg  # noqa: E402
from climate_clock.output.windrose import render_windrose  # noqa: E402
from climate_clock.query import strip_admin_suffix  # noqa: E402

# 最近一次主查询的格点气候态。实测站图插入后要按「两图共用一套坐标」重画主图，
# 这里留着就不用再向 Open-Meteo 取一次数（Pyodide 的缓存只在本次页面会话有效）。
_LAST_GRID = {}


def _meta(result):
    """与 cli._meta 保持一致，保证网页与命令行产出的报告同款。"""
    location = result.location
    provenance = result.provenance
    return {
        "period": result.normals.period,
        "start_year": result.normals.start_year,
        "end_year": result.normals.end_year,
        # 本时段命中的再分析模式；mixed=True 表示跨了 2016/2017 换源分界
        "model": model_label(result.normals.start_year, result.normals.end_year),
        "model_mixed": model_mixed(result.normals.start_year, result.normals.end_year),
        "subtitle": " / ".join(x for x in (location.admin1, location.country) if x),
        "elevation": (result.series.elevation
                      if result.series.elevation is not None else location.elevation),
        "metrics": [
            ("湿润月 / 干旱月", f"{result.metrics.wet_count} / {result.metrics.dry_count}"),
            ("气候型", result.metrics.regime),
        ],
        "provenance": provenance,
        "distance": provenance.offset_text if provenance else "",
        "data_point": provenance.data_point if provenance else "",
        "data_place": provenance.data_title if provenance else "",
        "query_point": provenance.query_point if provenance else "",
        # 海面格点：海拔 0 且无地名无国家，数值是模式的海面气象值
        "offshore": bool(provenance and provenance.data_offshore),
    }


def _error(exc):
    return json.dumps(
        {"ok": False, "error": f"{type(exc).__name__}: {exc}"},
        ensure_ascii=False,
    )


def _render(result, style="normal"):
    """把已取数的结果渲染成自包含 HTML 报告，返回 JSON 字符串。"""
    try:
        meta = _meta(result)
        title = result.title()
        svg = render_svg(result.normals, title=title, style=style, meta=meta)
        wind_svg = render_windrose(
            result.wind, title=f"{result.location.name} 风向玫瑰图"
        )
        map_html = ""
        if result.provenance is not None:
            p = result.provenance
            map_html = render_map(
                p.query_lat, p.query_lon, p.data_lat, p.data_lon,
                data_label=p.data_label,
                distance_text=p.offset_text if p.distance_km >= 0.5 else "",
                title=f"{p.data_label} 位置示意",
            )
        document = build_report(
            result.normals, svg, title=title, meta=meta, style=style,
            wind_svg=wind_svg, map_html=map_html,
            station=result.station,
            station_primary=result.source_kind == "station",
            station_note=result.station_note,
            grid_distance_km=(result.provenance.distance_km
                              if result.source_kind == "station" and result.provenance
                              else None),
        )
    except Exception as exc:
        return _error(exc)

    provenance = result.provenance
    site = result.station
    # 记下这次主查询的气候态与取值范围：点“查询最近实测站”时，两张图要按
    # 同一套坐标重画，有了它就不必再向 Open-Meteo 取一次数。
    _LAST_GRID.clear()
    _LAST_GRID.update({
        "normals": result.normals,
        "title": title,
        "meta": meta,
        "style": style,
        "target": ((round(provenance.query_lat, 4), round(provenance.query_lon, 4))
                   if provenance is not None else None),
    })
    summary = {
        "title": title,
        "place": provenance.data_title if provenance else "",
        "distance": provenance.offset_text if provenance else "",
        "elevation": provenance.data_elevation if provenance else None,
        "offshore": bool(provenance and provenance.data_offshore),
        "period": result.normals.period,
        "start_year": result.normals.start_year,
        "end_year": result.normals.end_year,
        # 本时段命中的再分析模式；mixed=True 表示跨了 2016/2017 换源分界
        "model": model_label(result.normals.start_year, result.normals.end_year),
        "model_mixed": model_mixed(result.normals.start_year, result.normals.end_year),
        "mean_temp": result.normals.annual_mean_temp,
        "precip": result.normals.annual_precip,
        "regime": result.metrics.regime,
        "wind": (f"{result.wind.dominant_label} "
                 f"{result.wind.share(result.wind.dominant_sector) * 100:.0f}%"
                 if result.wind is not None else ""),
        "source": result.source_kind,
        "note": result.station_note,
        # 最近实测站（本地索引，零网络）：距离/方位/记录跨度，供“查询实测站”按钮
        "station_preview": [
            {
                "id": item.id,
                "name": item.name,
                "country": item.country,
                "distance": item.offset_text,
                "distance_km": item.distance_km,
                "span": item.record_span,
                "covers": item.covers,
                "gap": item.gap,
                "text": item.summary_text,
            }
            for item in result.station_preview
        ],
        # 按需加载（风向 / 实测站）用：记住查询点与数据点坐标，点按钮时不再重新解析城市
        "wind_target": ([round(provenance.query_lat, 5), round(provenance.query_lon, 5)]
                        if provenance is not None else None),
        "query_target": ([round(provenance.query_lat, 5), round(provenance.query_lon, 5)]
                         if provenance is not None else None),
        "grid_distance_km": (round(provenance.distance_km, 2)
                             if provenance is not None else None),
    }
    if site is not None:
        summary["station"] = {
            "name": site.name,
            "id": site.id,
            "country": site.country,
            "elevation": site.elevation,
            "distance": site.offset_text,
            "coverage": round(site.coverage, 3),
            "years": site.years_used,
            "mean_temp": site.normals.annual_mean_temp,
            "precip": site.normals.annual_precip,
            "primary": result.source_kind == "station",
        }
    return json.dumps({"ok": True, "html": document, "summary": summary},
                      ensure_ascii=False)


def _candidate(loc, core):
    """一个候选地点的对外字段。``same_name`` 表示「同名」（去掉 县/区/市 后一致）。"""
    return {
        "name": loc.name,
        "admin1": loc.admin1,
        "admin2": loc.admin2,
        "country": loc.country,
        "latitude": round(loc.latitude, 5),
        "longitude": round(loc.longitude, 5),
        "label": loc.label(),
        "feature": loc.feature,
        "population": loc.population,
        "match": loc.match,
        "same_name": strip_admin_suffix(loc.name) == core,
    }


def search(city, count=8):
    """城市名 → 候选列表，供前端做「同名地区」选择。

    只做解析、不取气候数据，所以很快（本地索引命中时完全离线）。
    """
    city = (city or "").strip()
    if not city:
        return json.dumps({"ok": False, "error": "请输入城市名"}, ensure_ascii=False)
    try:
        locations = service.search_locations(city, count=int(count))
    except Exception as exc:
        return _error(exc)

    core = strip_admin_suffix(city)
    candidates = [_candidate(loc, core) for loc in locations]
    return json.dumps({"ok": True, "core": core, "candidates": candidates},
                      ensure_ascii=False)


def render_location(payload_json, start_year, end_year, style="normal"):
    """按**用户选定的候选**出报告：坐标、名称、行政区全部取自这一条。

    这样就不会再按名字重新排序——同名地点里选哪个，就查哪个。
    """
    try:
        data = json.loads(payload_json)
        latitude = float(data["latitude"])
        longitude = float(data["longitude"])
        start_year = int(start_year)
        end_year = int(end_year)
    except (TypeError, ValueError, KeyError) as exc:
        return json.dumps({"ok": False, "error": f"候选参数格式不正确：{exc}"},
                          ensure_ascii=False)
    if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
        return json.dumps({"ok": False, "error": "经纬度超出范围"}, ensure_ascii=False)

    location = Location(
        name=str(data.get("name") or "").strip(),
        latitude=latitude,
        longitude=longitude,
        country=data.get("country") or "",
        admin1=data.get("admin1") or "",
        admin2=data.get("admin2") or "",
        feature=data.get("feature") or "",
        population=int(data.get("population") or 0),
        source="pick",
    )
    try:
        result = service.build_result_with_fallback(location, start_year, end_year)
        result = service.attach_station_preview(result)
    except Exception as exc:
        return _error(exc)

    return _render(result, style)


def render(city, start_year, end_year, style="normal"):
    """查城市 → 生成自包含 HTML 报告，返回 JSON 字符串。

    城市名也可以直接是经纬度文本（如 ``35.69, 139.69``），由 query.parse_coords 解析。
    """
    city = (city or "").strip()
    if not city:
        return json.dumps({"ok": False, "error": "请输入城市名"}, ensure_ascii=False)

    try:
        # 默认不查 NOAA 站点：主查询只走 Open-Meteo，站点由用户点按钮后再取
        result = service.result_from_city(city, int(start_year), int(end_year),
                                          station=False)
        result = service.attach_station_preview(result)
    except Exception as exc:  # 网络、无数据、配置错误都转成可读消息
        return _error(exc)

    return _render(result, style)


def render_at(latitude, longitude, start_year, end_year, style="normal"):
    """按经纬度 → 生成自包含 HTML 报告，返回 JSON 字符串。"""
    try:
        latitude = float(latitude)
        longitude = float(longitude)
    except (TypeError, ValueError):
        return json.dumps({"ok": False, "error": "经纬度必须是数字"}, ensure_ascii=False)
    if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
        return json.dumps(
            {"ok": False, "error": "纬度需在 -90~90、经度需在 -180~180 之间"},
            ensure_ascii=False,
        )

    try:
        result = service.result_from_coords(
            latitude, longitude, int(start_year), int(end_year), station=False
        )
        result = service.attach_station_preview(result)
    except Exception as exc:
        return _error(exc)

    return _render(result, style)


def render_wind(latitude, longitude, start_year, end_year):
    """按需加载风向：只请求 2 个风变量，返回可直接插入报告的 HTML 片段。"""
    try:
        latitude = float(latitude)
        longitude = float(longitude)
        start_year = int(start_year)
        end_year = int(end_year)
    except (TypeError, ValueError):
        return json.dumps({"ok": False, "error": "参数格式不正确"}, ensure_ascii=False)
    if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
        return json.dumps({"ok": False, "error": "经纬度超出范围"}, ensure_ascii=False)

    try:
        stats = service.wind_for(latitude, longitude, start_year, end_year)
    except Exception as exc:
        return _error(exc)
    if stats is None:
        return json.dumps({"ok": False, "error": "接口未返回风向数据"}, ensure_ascii=False)

    svg = render_windrose(stats, title="风向玫瑰图")
    share = stats.share(stats.dominant_sector) * 100
    block = ('<h2>风向玫瑰图</h2><div class="chart">' + svg + "</div>"
             f'<p class="note">主导风向 {stats.dominant_label}'
             f"（{share:.0f}% 天数）· 平均风速 {stats.mean_speed} m/s · "
             f"基于 {stats.n_days} 个日主导风向</p>")
    return json.dumps({
        "ok": True,
        "html": block,
        "summary": {"wind": f"{stats.dominant_label} {share:.0f}%"},
    }, ensure_ascii=False)


def _optional_float(value):
    """可选数字参数：None / 空串 / 非数字都当没给，不让对比信息拖垮整次查询。"""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _grid_matches(latitude, longitude):
    """当前主查询是不是就这个点（换过城市后不能拿旧气候态对齐新站）。"""
    target = _LAST_GRID.get("target")
    if not target:
        return False
    return abs(target[0] - latitude) < 0.01 and abs(target[1] - longitude) < 0.01


def render_station(latitude, longitude, start_year, end_year, grid_distance_km=None,
                   grid_temp=None, grid_precip=None, style="normal"):
    """按需查询最近实测站，返回可插入报告**上方**的对比区块。

    只取站点、不改主数据：站点比格点更近时也不会把整份报告换成站点版，
    免得用户点一下按钮就丢失原来的格点图。返回块里带实测站自己的气候图，
    与下方格点主图上下并置，便于直接对比。
    """
    try:
        latitude = float(latitude)
        longitude = float(longitude)
        start_year = int(start_year)
        end_year = int(end_year)
        grid_distance = _optional_float(grid_distance_km)
        grid_temp = _optional_float(grid_temp)
        grid_precip = _optional_float(grid_precip)
    except (TypeError, ValueError):
        return json.dumps({"ok": False, "error": "参数格式不正确"}, ensure_ascii=False)
    if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
        return json.dumps({"ok": False, "error": "经纬度超出范围"}, ensure_ascii=False)

    try:
        record, note = service.station_detail(latitude, longitude, start_year, end_year)
    except Exception as exc:
        return _error(exc)

    if record is None:
        message = note or "附近 200 km 内没有记录完整的实测站"
        return json.dumps(
            {"ok": True, "html": f'<p class="note">实测站：{message}。</p>',
             "station": None, "note": message},
            ensure_ascii=False,
        )

    # 两张图共用一套坐标：站点取值范围更大时，主图也要跟着重画，否则上下并置
    # 却刻度不同，根本没法逐月比。重画用的是内存里留着的格点气候态，不再取数。
    axis = None
    grid_svg = ""
    if _grid_matches(latitude, longitude):
        grid = _LAST_GRID
        axis = axis_bounds(grid["normals"], style, share=(record.normals,))
        grid_svg = render_svg(grid["normals"], title=grid["title"], style=style,
                              meta=grid["meta"], axis=axis)

    block = render_station_compare(
        record, note=note, grid_distance_km=grid_distance, style=style,
        grid_temp=grid_temp, grid_precip=grid_precip,
        grid_model=model_label(start_year, end_year), axis=axis,
    )
    return json.dumps({
        "ok": True,
        "html": block,
        "note": note,
        # 按统一坐标重画的主图；前端就地替换 #gridChart 里的 SVG
        "grid_svg": grid_svg,
        "axis": ({"t_lo": axis.t_lo, "t_hi": axis.t_hi,
                  "t_step": axis.t_step, "p_hi": axis.p_hi,
                  "p_step": axis.p_step,
                  "t_ticks": axis.t_ticks, "p_ticks": axis.p_ticks}
                 if axis is not None else None),
        "station": {
            "name": record.name,
            "id": record.id,
            "country": record.country,
            "elevation": record.elevation,
            "distance": record.offset_text,
            "distance_km": record.distance_km,
            "span": record.record_span,
            "coverage": round(record.coverage, 3),
            "years_used": record.years_used,
            "mean_temp": record.normals.annual_mean_temp,
            "precip": record.normals.annual_precip,
            "closer_than_grid": bool(grid_distance is not None
                                     and record.distance_km < grid_distance),
        },
    }, ensure_ascii=False)


def probe(url):
    """诊断用：用 open_url 直接取一个 URL，回传字节数与耗时。

    浏览器里同步 XHR 的异常表现（返回慢、卡死）与 fetch 差别很大，先量一下
    才能判断是网络问题还是 Pyodide 的取数路径问题。
    """
    import time

    from pyodide.http import open_url  # noqa: WPS433

    t0 = time.time()
    try:
        text = open_url(url).read()
        return json.dumps({"ok": True, "bytes": len(text),
                           "secs": round(time.time() - t0, 1)}, ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}",
                           "secs": round(time.time() - t0, 1)}, ensure_ascii=False)


def set_transport(proxy_base, proxy_first="0"):
    """前端探测完直连后调用：设置 Open-Meteo 取数通道。

    ``proxy_base`` 为空表示不启用同源转发；``proxy_first="1"`` 表示直连不可达、
    先走转发。service/api 每次调用都会新建 Settings()，这里设的是运行期默认值，
    对之后的取数立即生效，不需要重建整个运行时。
    """
    first = str(proxy_first).strip().lower() in ("1", "true", "yes", "on")
    base = str(proxy_base or "").strip()
    set_proxy(base, first)
    return json.dumps({"ok": True, "proxy_base": base, "proxy_first": bool(base) and first},
                      ensure_ascii=False)


def diagnose():
    """返回运行环境信息，供页面自检。"""
    from climate_clock import local_index, world_index

    return json.dumps({
        "python": sys.version.split()[0],
        "platform": sys.platform,
        "browser": True,
        "china_places": local_index.size(),
        "world_places": world_index.place_count(),
        "world_countries": world_index.country_count(),
        "cache_dir": os.environ.get("CLIMATE_CACHE_DIR", ""),
    }, ensure_ascii=False)
