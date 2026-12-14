"""命令行入口：python -m climate_clock 北京 --out 北京气候图.html"""

import argparse
import json
import sys
from pathlib import Path

from . import __version__, cache
from .config import (DEFAULT_END_YEAR, DEFAULT_START_YEAR, MIN_YEAR,
                     MODEL_SPLIT_YEAR, Settings, model_label, model_mixed)
from .errors import ClimateClockError
from .output.html import build_report
from .output.map import render_map
from .output.svg import render_svg
from .output.windrose import render_windrose
from .service import (
    attach_station,
    attach_station_preview,
    build_result,
    build_result_with_fallback,
    result_from_city,
    result_from_sample,
    search_locations,
)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="climate-clock",
        description="输入城市，查询多年平均气温/降水并生成自包含 HTML 气候图。",
    )
    parser.add_argument("city", nargs="?", help="城市名，如 北京 / Beijing，或经纬度 31.23,121.47")
    parser.add_argument("--city", dest="city_opt", help="城市名（与位置参数等价）")
    parser.add_argument("--lat", type=float, help="纬度（需与 --lon 同时提供，-90~90）")
    parser.add_argument("--lon", type=float, help="经度（需与 --lat 同时提供，-180~180）")
    parser.add_argument("--years", nargs=2, type=int, metavar=("START", "END"),
                        default=[DEFAULT_START_YEAR, DEFAULT_END_YEAR],
                        help=f"统计年份范围（{MIN_YEAR}–当前年），"
                             f"默认 {DEFAULT_START_YEAR} {DEFAULT_END_YEAR}"
                             f"（{MODEL_SPLIT_YEAR} 年起 IFS 9km，之前 ERA5 0.25°，"
                             f"跨 {MODEL_SPLIT_YEAR} 年混用会有台阶）")
    parser.add_argument("--style", choices=["normal", "walter"], default="normal",
                        help="normal=双轴图；walter=Walter-Lieth 标准图")
    parser.add_argument("--count", type=int, default=8, help="城市候选项数量，默认 8")
    parser.add_argument("--pick", type=int, default=1,
                        help="多个同名城市时选择第 N 个候选（从 1 开始）")
    parser.add_argument("--out", help="输出 HTML 路径，默认 <城市>_气候图.html")
    parser.add_argument("--json", action="store_true",
                        help="以 JSON 输出结构化结果，不生成 HTML")
    parser.add_argument("--no-cache", action="store_true", help="跳过缓存，强制联网")
    parser.add_argument("--wind", action="store_true",
                        help="同时取风向数据并绘制风向玫瑰图（默认不查，省一次请求）")
    parser.add_argument("--station", action="store_true",
                        help="额外查询最近实测站并附对照表（NOAA GHCN-Daily，多一次请求；"
                             "默认只显示最近站的距离与方位）")
    parser.add_argument("--no-fallback", action="store_true",
                        help="数据缺失时报错，不自动改用最近的城市")
    parser.add_argument("--no-map", action="store_true", help="不生成世界地图定位示意图")
    parser.add_argument("--offline", action="store_true",
                        help="离线模式：读取 --sample 指定的本地 JSON")
    parser.add_argument("--sample", help="离线样例 JSON 路径（API 原始格式）")
    parser.add_argument("--clear-cache", action="store_true", help="清空缓存后退出")
    parser.add_argument("--cache-info", action="store_true", help="查看缓存统计后退出")
    parser.add_argument("--version", action="version", version=f"climate-clock {__version__}")
    return parser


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
        # 海面格点：海拔 0 且无地名无国家，数值是模式的海面气象值
        "offshore": bool(provenance and provenance.data_offshore),
    }


def _print_candidates(locations):
    print("找到多个候选，默认使用第 1 个；可用 --pick N 指定：")
    for index, location in enumerate(locations[:8], start=1):
        tag = "本地索引" if location.source == "local" else "在线"
        print(f"  {index}. {location.label()} [{tag}] "
              f"({location.latitude}, {location.longitude})")


def run(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    if args.clear_cache:
        print(f"已清除 {cache.clear(settings=settings)} 条缓存 · {cache.stats(settings)['path']}")
        return 0
    if args.cache_info:
        info = cache.stats(settings)
        print(f"缓存目录: {info['path']}")
        print("条目: " + (", ".join(f"{k}={v}" for k, v in info["counts"].items()) or "空"))
        return 0

    use_cache = not args.no_cache
    start_year, end_year = args.years
    city = args.city_opt or args.city

    if args.lat is not None or args.lon is not None:
        if args.lat is None or args.lon is None:
            parser.error("--lat 与 --lon 需要同时提供")
        if not (-90 <= args.lat <= 90 and -180 <= args.lon <= 180):
            parser.error("经纬度超出范围：纬度 -90~90，经度 -180~180")
        city = f"{args.lat},{args.lon}"

    try:
        if args.offline:
            if not args.sample:
                parser.error("--offline 需要同时提供 --sample <JSON 路径>")
            result = result_from_sample(args.sample, city=city)
            source = "离线样例"
        else:
            if not city:
                parser.error("请提供城市名，或使用 --offline --sample")
            locations = search_locations(city, settings=settings, count=args.count,
                                         use_cache=use_cache)
            if len(locations) > 1:
                _print_candidates(locations)
            pick = max(1, min(args.pick, len(locations))) - 1
            location = locations[pick]
            source_tag = "本地中文索引" if location.source == "local" else "Open-Meteo"
            print(f"已选择: {location.label()}（来源：{source_tag}）")
            with_wind = args.wind
            if args.no_fallback:
                result = build_result(location, start_year, end_year,
                                      settings=settings, use_cache=use_cache,
                                      with_wind=with_wind)
            else:
                result = build_result_with_fallback(location, start_year, end_year,
                                                    settings=settings, use_cache=use_cache,
                                                    with_wind=with_wind)
            # 最近站的距离/方位来自本地索引，不联网；只有 --station 才真去 NOAA 取数
            result = attach_station_preview(result)
            if args.station and not args.offline:
                result = attach_station(result, settings=settings, use_cache=use_cache)
            source = "本地缓存" if result.from_cache else "在线查询"
    except ClimateClockError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1

    if args.json:
        payload = result.to_dict()
        payload["source"] = source
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    meta = _meta(result)
    title = result.title()
    svg = render_svg(result.normals, title=title, style=args.style, meta=meta)
    wind_svg = render_windrose(result.wind, title=f"{result.location.name} 风向玫瑰图")
    map_html = ""
    if result.provenance is not None and not args.no_map:
        provenance = result.provenance
        map_html = render_map(
            provenance.query_lat, provenance.query_lon,
            provenance.data_lat, provenance.data_lon,
            data_label=provenance.data_label,
            distance_text=provenance.offset_text if provenance.distance_km >= 0.5 else "",
            title=f"{provenance.data_label} 位置示意",
        )
    document = build_report(
        result.normals, svg, title=title, meta=meta, style=args.style,
        wind_svg=wind_svg, map_html=map_html,
        station=result.station,
        station_primary=result.source_kind == "station",
        station_note=result.station_note,
        grid_distance_km=(result.provenance.distance_km
                          if result.source_kind == "station" and result.provenance else None),
    )

    out = Path(args.out) if args.out else Path(f"{result.location.name}_气候图.html")
    out.write_text(document, encoding="utf-8")

    print(f"\n数据来源: {source}")
    print(f"统计时段: {result.normals.period}"
          f"（{model_label(result.normals.start_year, result.normals.end_year)}）")
    if model_mixed(result.normals.start_year, result.normals.end_year):
        print(f"注意: 时段跨越 {MODEL_SPLIT_YEAR} 年换源分界，"
              f"{MODEL_SPLIT_YEAR - 1} 年及以前为 ERA5 0.25°、"
              f"{MODEL_SPLIT_YEAR} 年起为 IFS 9km，交界处约有 1 ℃ 台阶。",
              file=sys.stderr)
    if result.provenance is not None:
        print(f"数据点: {result.provenance.describe()}")
    print(f"年平均气温: {result.normals.annual_mean_temp} ℃")
    print(f"年降水量: {result.normals.annual_precip} mm")
    print(f"湿润月 {result.metrics.wet_count} 个 / 干旱月 {result.metrics.dry_count} 个 "
          f"→ {result.metrics.regime}")
    if result.station is not None and result.source_kind != "station":
        site = result.station
        print(f"最近实测站: {site.label} · {site.country} · "
              f"距查询点 {site.offset_text} · 有效率 {site.coverage * 100:.0f}% · "
              f"{site.normals.annual_mean_temp} ℃ / {site.normals.annual_precip} mm")
    elif result.station_preview:
        site = result.station_preview[0]
        print(f"最近实测站: {site.summary_text}（加 --station 可取数对照）")
    if result.wind is not None:
        share = result.wind.share(result.wind.dominant_sector) * 100
        print(f"主导风向: {result.wind.dominant_label}（{share:.0f}% 天数）· "
              f"平均风速 {result.wind.mean_speed} m/s · 样本 {result.wind.n_days} 天")
    print(f"已生成: {out.resolve()}")
    return 0


def main():
    sys.exit(run())


if __name__ == "__main__":
    main()
