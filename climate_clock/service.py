"""业务编排层：地点解析 -> 取数 -> 聚合 -> 指标，供 CLI 与网页共用。"""

import json
from dataclasses import asdict, dataclass, replace
from datetime import date
from pathlib import Path
from typing import Optional

from . import (aggregate, api, geo, local_index, ranking, stations, walter,
               world_index)
from .config import Settings, model_label, model_mixed
from .errors import ClimateClockError, ConfigError, DataUnavailable, LocationNotFound
from .query import parse_coords, parse_query
from .models import (
    ClimateNormals,
    DailySeries,
    Location,
    Provenance,
    StationPreview,
    StationRecord,
    WalterMetrics,
    WindStats,
)
from .wind import wind_stats

# 有效日比例低于该阈值视为该点“没有可用数据”，触发就近回退
MIN_VALID_RATIO = 0.9
# 坐标反查名称时，最近地名在此距离内则命名为“XX附近”
NEARBY_NAME_KM = 15.0
# 这些级别的地点本身不是县/区，需要再往上找一级行政区
COUNTY_LOOKUP_FEATURES = ("PPLA4", "PPLA5", "PPL", "")
# 本地索引命中且距离在此范围内，直接采用，不再查境外数据
LOCAL_CONFIDENT_KM = 15.0
# 港澳台：本地索引未覆盖，命名时按境外流程处理
SPECIAL_REGIONS = ("HK", "MO", "TW")
# 当前候选“不够显著”时，去世界索引找同名大城市：低于此人口视为小地名
MINOR_POPULATION = 20_000
# 世界索引里的同名城市达到此人口（或是首都/首府）才值得替换掉小地名
NOTABLE_POPULATION = 100_000
MAJOR_FEATURES = ("PPLC", "PPLA")
# 实测站搜索半径与候选数；再远已失去“对照”意义
STATION_RADIUS_KM = 200.0
STATION_CANDIDATES = 2
# 站点某个“年-月”有效日低于此比例就丢弃该月，避免把降水总量算低
STATION_MONTH_RATIO = 0.9
# 判“这一年能不能算一个完整年”：每月有效日不低于六成即可（够算出月值）。
# 门槛故意低于 STATION_MONTH_RATIO：只要某月缺了几天就整年作废太苛刻——
# 哈尔滨 2021 年只因 2 月少 3 天就被判不合格，而它完全可以用来算气候态。
STATION_YEAR_RATIO = 0.6
# 时段内至少要有多年的“整年完整记录”，否则气候态不可信
STATION_MIN_YEARS = 3
# 月均最高/最低温要有一半的日子两端齐全才值得显示（北京站常只有两三天）
STATION_EXTREME_RATIO = 0.5


@dataclass(frozen=True)
class ClimateResult:
    location: Location
    series: DailySeries
    normals: ClimateNormals
    metrics: WalterMetrics
    from_cache: bool = False
    provenance: Optional[Provenance] = None
    wind: Optional[WindStats] = None
    # "grid" = 报告主数据是再分析格点；"station" = 主数据是实测站
    source_kind: str = "grid"
    station: Optional[StationRecord] = None
    station_note: str = ""
    # 最近实测站的距离/方位/记录跨度（本地索引，零网络）；查不查由调用方决定
    station_preview: tuple = ()

    def title(self) -> str:
        return f"{self.location.name} 气温与降水气候图"

    def to_dict(self) -> dict:
        return {
            "location": asdict(self.location),
            "period": self.normals.period,
            "years": {"start": self.normals.start_year, "end": self.normals.end_year},
            # 本时段实际命中的再分析模式；跨分界年时 mixed=True，数值含换源台阶
            "model": model_label(self.normals.start_year, self.normals.end_year),
            "model_mixed": model_mixed(self.normals.start_year, self.normals.end_year),
            "source_kind": self.source_kind,
            "station": (None if self.station is None else {
                "id": self.station.id,
                "name": self.station.name,
                "country": self.station.country,
                "elevation": self.station.elevation,
                "distance_km": self.station.distance_km,
                "bearing": self.station.bearing_label,
                "coverage": round(self.station.coverage, 3),
                "years_used": self.station.years_used,
                "annual_mean_temp": self.station.normals.annual_mean_temp,
                "annual_precip": self.station.normals.annual_precip,
            }),
            "station_note": self.station_note,
            "station_preview": [
                {
                    "id": item.id,
                    "name": item.name,
                    "country": item.country,
                    "elevation": item.elevation,
                    "distance_km": item.distance_km,
                    "bearing": item.bearing_label,
                    "first_year": item.first_year,
                    "last_year": item.last_year,
                    "covers": item.covers,
                }
                for item in self.station_preview
            ],
            "annual_mean_temp": self.normals.annual_mean_temp,
            "annual_precip": self.normals.annual_precip,
            "missing_days": self.normals.missing_days,
            "months": self.normals.rows(),
            "walter": {
                "dry_months": list(self.metrics.dry_months),
                "wet_months": list(self.metrics.wet_months),
                "frost_months": list(self.metrics.frost_months),
                "dry_count": self.metrics.dry_count,
                "wet_count": self.metrics.wet_count,
                "regime": self.metrics.regime,
            },
            "provenance": asdict(self.provenance) if self.provenance else None,
            "wind": (
                {
                    "sectors": list(self.wind.sectors),
                    "speeds": [list(row) for row in self.wind.speeds],
                    "bins": list(self.wind.bins),
                    "mean_speed": self.wind.mean_speed,
                    "n_days": self.wind.n_days,
                    "dominant_sector": self.wind.dominant_sector,
                    "dominant_label": self.wind.dominant_label,
                }
                if self.wind
                else None
            ),
            "from_cache": self.from_cache,
        }


@dataclass(frozen=True)
class _Origin:
    """数据点名称与行政区归属（由小到大）。"""

    name: str = ""
    county: str = ""
    prefecture: str = ""
    province: str = ""
    country: str = ""
    foreign: bool = False


def _label(zh, en):
    """有中文就“中文（英文）”，没有中文就只留外文。"""
    zh = (zh or "").strip()
    en = (en or "").strip()
    if zh and en and zh != en:
        return f"{zh}（{en}）"
    return zh or en


def _origin_from_index(data_lat, data_lon, hit=None):
    if hit is None:
        hit = local_index.nearest_label(data_lat, data_lon)
    if hit is None:
        return None
    _, place = hit
    county = ""
    prefecture = place.admin2
    if place.feature in COUNTY_LOOKUP_FEATURES:
        found = local_index.nearest_county(data_lat, data_lon, province=place.admin1)
        if found is not None:
            county = found[1]["n"]
            prefecture = prefecture or found[1]["c"]
    return _Origin(place.name, county, prefecture, place.admin1, "中国")


def _is_country_name(text, country):
    """一级行政区名与国家名重合时（如台北的 Taiwan）不再重复显示。"""
    if not text or not country:
        return False
    lowered = text.lower()
    candidates = {country.get("z", ""), country.get("e", "")}
    candidates |= {part.strip() for part in country.get("e", "").split(",")}
    return lowered in {item.lower() for item in candidates if item}


def _origin_abroad(data_lat, data_lon, country=None):
    """境外点位：最近城镇 → 一级行政区 → 国家；都没有则返回 None。"""
    if country is None:
        country = world_index.country_at(data_lat, data_lon)
    if country is not None and country.get("iso") == "CN":
        country = None  # 中国境内但本地索引未覆盖，交给调用方回退

    hit = world_index.nearest_place(data_lat, data_lon)
    if hit is not None:
        _, place = hit
        name = _label(place["z"], place["n"])
        if place["cc"] == "CN":
            return _Origin(name=place["z"] or place["n"], country="中国")
        if country is None:
            country = world_index.country_name(place["cc"])
        if place["cc"] in ("HK", "MO"):
            # 港澳本身是国家一级行政区，国家统一写“中国”，不再重复区级名称
            country = {"z": "中国", "e": "China"}
        admin1 = "" if place["cc"] in ("HK", "MO") else (place["a1"] or "")
        admin1_zh = "" if place["cc"] in ("HK", "MO") else (place.get("a1z") or "")
        prefecture = ""
        if admin1 and admin1 not in (place["n"], place["z"]) and not _is_country_name(admin1, country):
            prefecture = _label(admin1_zh, admin1)
        elif admin1_zh and not _is_country_name(admin1_zh, country):
            prefecture = _label(admin1_zh, admin1)
        return _Origin(
            name=name,
            prefecture=prefecture,
            country=_label(country["z"], country["e"]) if country else "",
            foreign=True,
        )

    if country is not None:
        # 半径内没有城镇：只记国家作为行政区归属，名称留空由调用方用坐标代替。
        # 国家是行政区层级，不能顶替“数据点名称”，否则会显示成“数据点：俄罗斯”。
        return _Origin(name="", country=_label(country["z"], country["e"]), foreign=True)
    return None


def _data_origin(data_lat, data_lon, location):
    """给实际取数点命名，并补上行政区归属。

    中国境内用本地 GeoNames 索引（按级别加权取最近，避免落在街道办名下）；
    境外用全球城市点与国界多边形，中文名缺失时只显示外文；
    两级都查不到（如公海）时退回查询地点名称或十进制坐标。
    """
    region = world_index.country_at(data_lat, data_lon)
    if region is not None and region.get("iso") in SPECIAL_REGIONS:
        # 港澳台：本地索引未覆盖（港澳个别点位还会被广东地名抢走），先走境外流程
        origin = _origin_abroad(data_lat, data_lon, country=region)
        if origin is not None:
            return origin

    hit = local_index.nearest_label(data_lat, data_lon)
    if hit is not None and hit[0] <= LOCAL_CONFIDENT_KM:
        return _origin_from_index(data_lat, data_lon, hit)

    if hit is not None:
        # 本地命中但偏远：可能是港澳台点位被大陆地名抢走，比较一下境外城镇
        world = world_index.nearest_place(data_lat, data_lon)
        if (world is not None and world[1]["cc"] in SPECIAL_REGIONS
                and world[0] < hit[0]):
            origin = _origin_abroad(data_lat, data_lon)
            if origin is not None:
                return origin
        return _origin_from_index(data_lat, data_lon, hit)

    origin = _origin_abroad(data_lat, data_lon)
    if origin is not None:
        return origin

    if location.source != "coords" and location.name and "°" not in location.name:
        country = location.country or ""
        return _Origin(
            location.name,
            prefecture=location.admin2,
            province=location.admin1,
            country=country,
            foreign=bool(country and country not in ("中国", "China")),
        )
    return _Origin()


def _provenance(query_point, series, location, reason="", changed=False):
    """计算查询点与实际取数点（网格中心或被回退的点）的关系。"""
    query_lat, query_lon = query_point
    data_lat = series.grid_lat if series.grid_lat is not None else location.latitude
    data_lon = series.grid_lon if series.grid_lon is not None else location.longitude
    distance = geo.haversine_km(query_lat, query_lon, data_lat, data_lon)
    bearing = geo.bearing_deg(query_lat, query_lon, data_lat, data_lon)
    origin = _data_origin(data_lat, data_lon, location)
    return Provenance(
        query_lat=query_lat,
        query_lon=query_lon,
        data_lat=data_lat,
        data_lon=data_lon,
        distance_km=round(distance, 2),
        bearing_deg=round(bearing, 1),
        bearing_label=geo.bearing_label(bearing),
        reason=reason,
        changed=changed,
        data_name=origin.name,
        data_county=origin.county,
        data_prefecture=origin.prefecture,
        data_province=origin.province,
        data_country=origin.country,
        data_foreign=origin.foreign,
        data_elevation=series.elevation,
        data_kind="grid",
    )


def _station_provenance(query_point, record):
    """实测站作为主数据时的来源说明：站名、站号、海拔、距离方位。"""
    return Provenance(
        query_lat=query_point[0],
        query_lon=query_point[1],
        data_lat=record.latitude,
        data_lon=record.longitude,
        distance_km=round(record.distance_km, 2),
        bearing_deg=round(record.bearing_deg, 1),
        bearing_label=record.bearing_label,
        reason=f"实测站 GHCN-Daily · 有效率 {record.coverage * 100:.0f}%",
        changed=False,
        data_name=record.name,
        data_country=record.country,
        data_foreign=bool(record.country and record.country not in ("中国", "China")),
        data_elevation=record.elevation,
        data_kind="station",
        data_station_id=record.id,
    )


def _skipped_note(skipped):
    """说明最近那个站为何没被采用，避免用户以为漏掉了。"""
    if not skipped:
        return ""
    site, distance, coverage, reason = skipped[0]
    head = f"最近的实测站 {site.name}（{site.id}，{distance:.0f} km）"
    if reason == "取数失败":
        # 与“数据本身不够”区分开：这种情况重试就可能成功
        return f"{head}取数失败（网络或接口超时，可重试），未采用"
    detail = f"，有效日 {coverage * 100:.0f}%" if coverage else ""
    return f"{head}{reason}{detail}，未采用"


def station_report(latitude, longitude, start_year, end_year, settings=None,
                   use_cache=True, radius=STATION_RADIUS_KM,
                   candidates=STATION_CANDIDATES):
    """找最近一个“数据够用”的实测站，返回 ``(StationRecord, DailySeries, 说明)``。

    站点的年际记录常有整段缺测，因此逐个候选检查覆盖率；都不合格时返回
    ``(None, None, 说明)``，由调用方回落到格点数据。
    """
    settings = settings or Settings()
    skipped = []
    for distance, site in stations.nearest(latitude, longitude,
                                           radius=radius, limit=candidates):
        # 只要求清单跨度与时段有交集：站点缺若干年、或中途停测都还能用，
        # 关键看剩下有没有“整年完整”的记录（下面按实际日值判断）。
        if not site.overlaps(start_year, end_year):
            if site.last_year < start_year:
                reason = (f"的记录止于 {site.last_year} 年，"
                          f"早于时段起点 {start_year}")
            else:
                reason = (f"的记录始于 {site.first_year} 年，"
                          f"晚于时段终点 {end_year}")
            skipped.append((site, distance, 0.0, reason))
            continue
        try:
            series = stations.fetch_series(site, start_year, end_year,
                                           settings=settings, use_cache=use_cache)
        except ClimateClockError:
            skipped.append((site, distance, 0.0, "取数失败"))
            continue

        coverage = valid_ratio(series)
        # 清单里的跨度可能偏乐观（快照滞后或站中途停测），以实际取回的日值为准。
        # 只报 TAVG 的年份也算有数据，否则会把这类站误判成“没有有效日值”。
        years = sorted({int(day[:4]) for index, day in enumerate(series.dates)
                        if _has_temp(series, index)})
        if not years:
            skipped.append((site, distance, 0.0, "没有有效日值"))
            continue
        data_last_year = years[-1]

        drop_from = _drop_from(start_year, end_year)
        # 只要时段里有“整年都能算出月值”的年份就够用；缺哪几年不否掉站点，
        # 而是在记录里带上 complete_years，由说明写明。
        complete = aggregate.complete_years(
            series, min_month_ratio=STATION_YEAR_RATIO, drop_from=drop_from)
        years_used = len(complete)
        # 时段本身不足 3 年时，能要求的上限就是时段年数
        required = min(STATION_MIN_YEARS, end_year - start_year + 1)
        if years_used < required:
            detail = (f"，完整年为 {_years_text(complete)}" if complete else "，没有任何一年 12 个月齐全")
            skipped.append((site, distance, coverage,
                            f"在时段内只有 {years_used} 年有完整记录{detail}"
                            f"（要求 ≥{required} 年）"))
            continue

        normals = aggregate.monthly_normals(series, start_year, end_year,
                                            min_temp_ratio=STATION_MONTH_RATIO,
                                            min_precip_ratio=STATION_MONTH_RATIO,
                                            min_extreme_ratio=STATION_EXTREME_RATIO,
                                            drop_from=drop_from,
                                            only_years=set(complete))
        if any(m.tmean is None or m.precip is None for m in normals.months):
            skipped.append((site, distance, coverage,
                            "在完整年份里仍有整月缺测，凑不出 12 个月"))
            continue

        bearing = geo.bearing_deg(latitude, longitude, site.latitude, site.longitude)
        record = StationRecord(
            id=site.id,
            name=site.name,
            country=site.country,
            latitude=site.latitude,
            longitude=site.longitude,
            elevation=site.elevation,
            distance_km=round(distance, 2),
            bearing_deg=round(bearing, 1),
            bearing_label=geo.bearing_label(bearing),
            coverage=round(coverage, 4),
            normals=normals,
            metrics=walter.metrics(normals),
            first_year=site.first_year,
            last_year=site.last_year,
            years_used=years_used,
            data_last_year=data_last_year,
            complete_years=complete,
        )
        return record, series, _skipped_note(skipped)
    return None, None, _skipped_note(skipped)


def _years_text(years):
    """年份列表压成短文案：连续写区间，分散就逐个列出。"""
    years = tuple(sorted(years))
    if not years:
        return ""
    if len(years) == 1:
        return str(years[0])
    if years == tuple(range(years[0], years[-1] + 1)):
        return f"{years[0]}–{years[-1]}"
    return "、".join(str(year) for year in years)


def _gap_text(site, start_year, end_year):
    """清单跨度缺哪几年，如「缺 2025–2026」；不缺则返回空串。

    只差 ``end_year`` 这一年时不写“缺”：end_year 是还没过完的当年，而清单
    快照本身又常滞后一年，写了容易让人以为站里真没有这几年的数据。实际
    有没有，取数后由 ``station_report`` 按真实日期判断并在报告里说明。
    """
    def years(a, b):
        return str(a) if a == b else f"{a}–{b}"

    parts = []
    if site.first_year > start_year:
        parts.append(years(start_year, site.first_year - 1))
    if site.last_year <= end_year - 2:
        parts.append(years(site.last_year + 1, end_year))
    return "缺 " + "、".join(parts) if parts else ""


def station_preview(latitude, longitude, start_year, end_year,
                    radius=STATION_RADIUS_KM, limit=STATION_CANDIDATES):
    """只用本地 GHCN 索引列出最近的站，不发任何网络请求。

    返回 ``(StationPreview, ...)``，按距离升序。
    """
    items = []
    for distance, site in stations.nearest(latitude, longitude,
                                           radius=radius, limit=limit):
        bearing = geo.bearing_deg(latitude, longitude, site.latitude, site.longitude)
        items.append(
            StationPreview(
                id=site.id,
                name=site.name,
                country=site.country,
                elevation=site.elevation,
                distance_km=round(distance, 2),
                bearing_deg=round(bearing, 1),
                bearing_label=geo.bearing_label(bearing),
                first_year=site.first_year,
                last_year=site.last_year,
                covers=site.covers(start_year, end_year),
                gap=_gap_text(site, start_year, end_year),
            )
        )
    return tuple(items)


def attach_station_preview(result):
    """把“最近站有多远”挂到结果上，不触发 NOAA 请求。"""
    provenance = result.provenance
    if provenance is None:
        return result
    items = station_preview(provenance.query_lat, provenance.query_lon,
                            result.normals.start_year, result.normals.end_year)
    return replace(result, station_preview=items)


def station_detail(latitude, longitude, start_year, end_year, settings=None,
                   use_cache=True):
    """按需取一个可用实测站，返回 ``(StationRecord | None, 说明)``。

    与 ``attach_station`` 的区别是**不改变报告主数据**：调用方拿到站点后自行
    决定怎么展示，避免“点一下按钮整份报告变成站点版”。
    """
    record, _series, note = station_report(
        latitude, longitude, start_year, end_year, settings=settings,
        use_cache=use_cache,
    )
    return record, note


def attach_station(result, settings=None, use_cache=True):
    """把实测站挂到格点结果上；实测站更近时改由它作为报告主数据。"""
    provenance = result.provenance
    if provenance is None:
        return result
    point = (provenance.query_lat, provenance.query_lon)
    start_year, end_year = result.normals.start_year, result.normals.end_year

    record, series, note = station_report(point[0], point[1], start_year, end_year,
                                          settings=settings, use_cache=use_cache)
    if record is None:
        return replace(result, station_note=note)

    if record.distance_km < provenance.distance_km:
        # 实测站比格点更近：整份报告改用实测站，格点数字不再展示
        return replace(
            result,
            series=series,
            normals=record.normals,
            metrics=record.metrics,
            provenance=_station_provenance(point, record),
            source_kind="station",
            station=record,
            station_note=note,
        )
    return replace(result, station=record, station_note=note, source_kind="grid")


def wind_for(latitude, longitude, start_year, end_year, settings=None, use_cache=True):
    """按需取风向（只请求 2 个风变量）。"""
    settings = settings or Settings()
    location = Location(name="风", latitude=latitude, longitude=longitude)
    dates, directions, speeds = api.fetch_wind(
        location, start_year, end_year, settings=settings, use_cache=use_cache
    )
    size = len(dates)
    series = DailySeries(
        dates=dates,
        tmax=(None,) * size,
        tmin=(None,) * size,
        precip=(None,) * size,
        wind_dir=directions,
        wind_speed=speeds,
        grid_lat=latitude,
        grid_lon=longitude,
    )
    return wind_stats(series)


def apply_wind(result, settings=None, use_cache=True):
    """给已生成的结果补上风向统计（网页的“风向”按钮走这条路）。"""
    if result.wind is not None:
        return result
    provenance = result.provenance
    latitude = provenance.query_lat if provenance else result.location.latitude
    longitude = provenance.query_lon if provenance else result.location.longitude
    stats = wind_for(latitude, longitude, result.normals.start_year,
                     result.normals.end_year, settings=settings, use_cache=use_cache)
    return replace(result, wind=stats)


def _location_from_world(place, match=0):
    """世界索引记录 -> Location。"""
    country = world_index.country_name(place.get("cc", ""))
    return Location(
        name=place.get("z") or place.get("n") or "",
        latitude=float(place["y"]),
        longitude=float(place["x"]),
        country=country["z"] if country else "",
        admin1=place.get("a1z") or place.get("a1") or "",
        feature=place.get("f", ""),
        population=int(place.get("o") or 0),
        source="world",
        match=match,
    )


def _world_upgrade(term, current):
    """当前候选都只是小地名、而世界索引里有同名大城市时，把后者提到最前。

    典型场景：查「东京」时国内索引给出黑龙江的「东京城」，查「大阪」时拼音
    回退命中内蒙古的「Daban」。这两个都不是用户要的，东京都（973 万）与
    大阪市（275 万）才是。只有当现有最佳候选人口很小、且世界索引给出精确
    同名大城市时才替换，避免把国内小地名误伤成境外城市。
    """
    if not current:
        return None
    best = current[0]
    if best.feature in MAJOR_FEATURES or int(best.population or 0) >= MINOR_POPULATION:
        return None
    # 只处理“国内小地名撞了境外大城市中文名”这一种情况；
    # 已经是境外候选时不再替换，否则会把缺少人口元数据的正常结果顶掉。
    if best.source != "local" and (best.country or "") != "中国":
        return None
    hits = world_index.search(term, limit=1)
    if not hits:
        return None
    match, place = hits[0]
    if match != 0:  # 只接受精确同名，前缀命中太容易误伤
        return None
    if (int(place.get("o") or 0) < NOTABLE_POPULATION
            and place.get("f") not in MAJOR_FEATURES):
        return None
    upgraded = _location_from_world(place, match)
    rest = [item for item in current if item.name != upgraded.name]
    return [upgraded] + rest


def search_locations(city, settings=None, count=None, use_cache=True):
    """先查本地中文索引，再按“去后缀 → 加省限定 → 拼音”回退到 Open-Meteo。

    输入形如经纬度时直接返回该点（不做地名检索）。
    """
    settings = settings or Settings()
    count = count or settings.geocode_count

    coords = parse_coords(city)
    if coords:
        return [location_from_coords(*coords)]

    parsed = parse_query(city)

    local = local_index.search(
        parsed.core, limit=count, province=parsed.province, city=parsed.city
    )
    if local:
        ranked = ranking.rank(local, parsed.province, parsed.city, limit=count)
        return _world_upgrade(parsed.core, ranked) or ranked

    last_error = None
    for variant in parsed.variants[:4]:
        try:
            locations = api.geocode(
                variant, settings=settings, count=count, use_cache=use_cache
            )
        except ClimateClockError as exc:
            last_error = exc
            continue
        if locations:
            ranked = ranking.rank(locations, parsed.province, parsed.city, limit=count)
            return _world_upgrade(parsed.core, ranked) or ranked

    if last_error is not None:
        # 本地无结果且接口全部失败：保留网络错误，避免误报“城市不存在”
        raise last_error

    # 接口彻底查不到（如「大阪」返回空）：用 Natural Earth 中文译名兜底
    foreign = world_index.search(parsed.core, limit=count)
    if foreign:
        return [_location_from_world(place, match) for match, place in foreign]

    raise LocationNotFound(
        f"未找到城市「{city}」，可尝试去掉“县/区/市”等后缀，改用拼音/英文名，"
        f"或直接输入经纬度（如 34.69, 135.50）"
    )


def resolve_location(city, settings=None, pick=0, count=None, use_cache=True):
    locations = search_locations(city, settings=settings, count=count, use_cache=use_cache)
    if not 0 <= pick < len(locations):
        raise LocationNotFound(f"候选序号 {pick + 1} 超出范围（共 {len(locations)} 个）")
    return locations[pick]


def coord_label(latitude, longitude, max_km=NEARBY_NAME_KM):
    """给坐标起个中文名：附近有地名就叫“XX附近”，否则用十进制坐标。"""
    nearest = local_index.nearest_places(latitude, longitude, limit=1, max_km=max_km)
    if nearest:
        return f"{nearest[0][1].name}附近"
    return geo.format_coord(latitude, longitude)


def location_from_coords(latitude, longitude):
    return Location(
        name=coord_label(latitude, longitude),
        latitude=latitude,
        longitude=longitude,
        source="coords",
    )


def _drop_from(start_year, end_year):
    """默认统计到“今年”时，返回需要丢弃的起始年月（当年当前月）。

    当年数据只到查询当天，把这几天的降水当整月总量会把该月均值拉低。
    """
    today = date.today()
    if end_year >= today.year:
        return (today.year, today.month)
    return None


def build_result(location, start_year, end_year, settings=None, use_cache=True,
                 query_point=None, reason="", changed=False, with_wind=False):
    settings = settings or Settings()
    series, from_cache = api.fetch_daily(
        location, start_year, end_year, settings=settings, use_cache=use_cache,
        with_wind=with_wind,
    )
    normals = aggregate.monthly_normals(series, start_year, end_year,
                                        drop_from=_drop_from(start_year, end_year))
    point = query_point or (location.latitude, location.longitude)
    if not reason and location.source == "coords":
        reason = "坐标输入"
    provenance = _provenance(point, series, location, reason=reason, changed=changed)
    return ClimateResult(
        location=location,
        series=series,
        normals=normals,
        metrics=walter.metrics(normals),
        from_cache=from_cache,
        provenance=provenance,
        wind=wind_stats(series),
    )


def _has_temp(series, index):
    """某天是否有可用气温：最高+最低温齐全，或至少有日平均气温。"""
    if index >= len(series.dates):
        return False
    if index < len(series.tmax) and index < len(series.tmin):
        if series.tmax[index] is not None and series.tmin[index] is not None:
            return True
    return bool(series.tavg) and index < len(series.tavg) and series.tavg[index] is not None


def valid_ratio(series):
    """气温与降水均非空的天数占比，用于判断该点是否“有可用数据”。

    气温按“有最高+最低温，或至少有日平均气温”算：GHCN 的中国站常只报
    TAVG，若坚持要三要素齐全，北京这类大站的有效率会被算成 13%。
    """
    total = len(series.dates)
    if not total:
        return 0.0
    valid = 0
    for index in range(total):
        if _has_temp(series, index) and series.precip[index] is not None:
            valid += 1
    return valid / total


def _same_point(location, point):
    return (round(location.latitude, 4) == round(point[0], 4)
            and round(location.longitude, 4) == round(point[1], 4))


def build_result_with_fallback(location, start_year, end_year, settings=None,
                              use_cache=True, with_wind=False, max_candidates=3):
    """取数；该点数据不可用时改用直线距离最近且有数据的城市。

    判定标准：有效日比例低于 ``MIN_VALID_RATIO``，或接口直接报无数据。
    """
    settings = settings or Settings()
    point = (location.latitude, location.longitude)

    result = None
    last_error = None
    try:
        result = build_result(location, start_year, end_year, settings=settings,
                              use_cache=use_cache, with_wind=with_wind)
    except DataUnavailable as exc:
        last_error = exc

    if result is not None and valid_ratio(result.series) >= MIN_VALID_RATIO:
        return result

    for distance, place in local_index.nearest_places(point[0], point[1],
                                                      limit=max_candidates + 1):
        if _same_point(place, point):
            continue
        try:
            candidate = build_result(
                place, start_year, end_year, settings=settings,
                use_cache=use_cache, with_wind=with_wind, query_point=point,
                reason=f"原位置无可用数据，改用最近的「{place.name}」"
                       f"（{distance:.0f} km）",
                changed=True,
            )
        except DataUnavailable as exc:
            last_error = exc
            continue
        if valid_ratio(candidate.series) >= MIN_VALID_RATIO:
            return candidate

    if result is not None:  # 数据不全，但比直接报错更有用
        return result
    raise last_error or DataUnavailable("该位置及其附近城市均无可用气象数据")


def result_from_city(city, start_year, end_year, settings=None, pick=0, use_cache=True,
                     with_wind=False, fallback=True, station=True):
    settings = settings or Settings()
    location = resolve_location(city, settings=settings, pick=pick, use_cache=use_cache)
    if fallback:
        result = build_result_with_fallback(location, start_year, end_year,
                                            settings=settings, use_cache=use_cache,
                                            with_wind=with_wind)
    else:
        result = build_result(location, start_year, end_year, settings=settings,
                              use_cache=use_cache, with_wind=with_wind)
    return attach_station(result, settings=settings, use_cache=use_cache) if station else result


def result_from_coords(latitude, longitude, start_year, end_year, settings=None,
                       use_cache=True, name=None, with_wind=False, fallback=True,
                       station=True):
    """按经纬度取数；名称按最近地名反查，便于报告标题可读。"""
    location = location_from_coords(latitude, longitude)
    if name:
        location = Location(
            name=name, latitude=latitude, longitude=longitude,
            source="coords", feature=location.feature,
        )
    if fallback:
        result = build_result_with_fallback(location, start_year, end_year,
                                            settings=settings, use_cache=use_cache,
                                            with_wind=with_wind)
    else:
        result = build_result(location, start_year, end_year, settings=settings,
                              use_cache=use_cache, query_point=(latitude, longitude),
                              reason="坐标输入", with_wind=with_wind)
    return attach_station(result, settings=settings, use_cache=use_cache) if station else result


def series_from_payload(payload, location=None):
    """把 API 原始 JSON（或离线样例）转成 DailySeries。"""
    daily = (payload or {}).get("daily") or {}
    dates = daily.get("time") or []
    if not dates:
        raise DataUnavailable("样例/接口数据缺少 daily.time")
    tmax = daily.get("temperature_2m_max") or []
    tmin = daily.get("temperature_2m_min") or []
    precip = daily.get("precipitation_sum") or []
    n = min(len(dates), len(tmax), len(tmin), len(precip))
    if n == 0:
        raise DataUnavailable("日值数组为空")
    if location is None:
        location = Location(
            name=payload.get("name") or "示例城市",
            latitude=payload.get("latitude") or 0.0,
            longitude=payload.get("longitude") or 0.0,
            elevation=payload.get("elevation"),
            timezone=payload.get("timezone", ""),
        )
    return DailySeries(
        dates=tuple(dates[:n]),
        tmax=tuple(tmax[:n]),
        tmin=tuple(tmin[:n]),
        precip=tuple(precip[:n]),
        elevation=payload.get("elevation", location.elevation),
        timezone=payload.get("timezone", location.timezone),
    ), location


def result_from_sample(path, city=None):
    """离线样例 -> ClimateResult（年份由数据推断）。"""
    sample_path = Path(path)
    if not sample_path.exists():
        raise ConfigError(f"样例文件不存在: {sample_path}")
    payload = json.loads(sample_path.read_text(encoding="utf-8"))
    series, location = series_from_payload(payload)
    if city:
        location = Location(
            name=city,
            latitude=location.latitude,
            longitude=location.longitude,
            country=location.country,
            admin1=location.admin1,
            elevation=location.elevation,
            timezone=location.timezone,
            id=location.id,
        )
    years = sorted({int(d[:4]) for d in series.dates if len(d) >= 4 and d[:4].isdigit()})
    if not years:
        raise DataUnavailable("样例数据无法推断年份")
    normals = aggregate.monthly_normals(series, years[0], years[-1])
    point = (location.latitude, location.longitude)
    return ClimateResult(
        location=location,
        series=series,
        normals=normals,
        metrics=walter.metrics(normals),
        from_cache=True,
        provenance=_provenance(point, series, location, reason="离线样例"),
        wind=wind_stats(series),
    )
