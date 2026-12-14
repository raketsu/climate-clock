"""实测站索引与日值：NOAA GHCN-Daily。

项目默认使用再分析格点（ERA5 / IFS），它是模式值而非实测。这里提供“最近
实测站”作为对照：索引来自 GHCN-Daily 的站点清单与要素清单，日值按需向
NOAA 的 Climate Data Online 服务请求（宽表 CSV，只取 TMAX/TMIN/PRCP）。

数据为美国联邦政府作品，属公有领域，无署名义务（仍在 README 致谢）。
"""

import csv
import datetime as dt
import gzip
import io
import json
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Optional

from . import cache, geo
from .config import CACHE_VERSION, Settings
from .errors import ClimateClockError, DataUnavailable, NetworkError
from .http import get_text, get_tail, in_browser
from .models import DailySeries

INDEX_FILE = "data/ghcn_stations.json.gz"

# 只在这个半径内找站；再远已经失去“对照”意义
SEARCH_RADIUS_KM = 200.0
# 最多尝试几个候选站（有的站近年停测、有的缺降水）
MAX_CANDIDATES = 3
# 站点有效日比例低于此值视为不可用，换下一个
MIN_COVERAGE = 0.8

# 进程内记忆：NCEI 在这台机器上连不通时，别再让每次点击都先等一轮超时
_NCEI_BLOCKED = False


@dataclass(frozen=True)
class Station:
    id: str
    name: str
    country: str
    country_en: str
    latitude: float
    longitude: float
    elevation: Optional[float]
    first_year: int
    last_year: int

    def label(self) -> str:
        return f"{self.name}（{self.country}）" if self.country else self.name

    def covers(self, start_year, end_year, slack: int = 1) -> bool:
        """清单里的记录跨度是否能罩住查询时段。

        ``slack`` 留一年余量，原因有两个：GHCN 清单快照本身比实际数据晚
        （下载时最后一列常停在去年），而 ``end_year`` 又常是“今年”这种还没
        过完的年份。差这一年不该在这里否掉——真有没有数据，取回来数一遍
        才知道，``service.station_report`` 会用实际日期判断。
        """
        if self.first_year > start_year:
            return False
        return self.last_year >= end_year - max(0, slack)

    def overlaps(self, start_year, end_year) -> bool:
        """清单跨度与查询时段是否有交集（只做第一道粗筛）。

        不再要求完整罩住时段：站点常在时段中途停测、或早年缺若干年，只要有
        一段落在时段里就值得取回来数；里面是否有“整年完整”的记录、够不够
        用，由 ``service.station_report`` 按实际日值判断。
        """
        return self.first_year <= end_year and self.last_year >= start_year


@lru_cache(maxsize=1)
def _payload():
    raw = resources.files("climate_clock").joinpath(INDEX_FILE).read_bytes()
    return json.loads(gzip.decompress(raw).decode("utf-8"))


def _station(row, countries):
    country = countries[row[5]] if 0 <= row[5] < len(countries) else ["", ""]
    return Station(
        id=row[0],
        name=row[1],
        country=country[0],
        country_en=country[1],
        latitude=float(row[2]),
        longitude=float(row[3]),
        elevation=None if row[4] is None else float(row[4]),
        first_year=int(row[6]),
        last_year=int(row[7]),
    )


def count():
    return len(_payload()["stations"])


def station(station_id):
    """按 ID 取站点元数据，找不到返回 None。"""
    payload = _payload()
    countries, rows = payload["countries"], payload["stations"]
    for row in rows:
        if row[0] == station_id:
            return _station(row, countries)
    return None


def nearest(latitude, longitude, radius=SEARCH_RADIUS_KM, limit=MAX_CANDIDATES):
    """按直线距离返回最近站点：``[(距离 km, Station), ...]``。"""
    payload = _payload()
    countries, rows = payload["countries"], payload["stations"]
    scored = []
    for row in rows:
        distance = geo.haversine_km(latitude, longitude, row[2], row[3])
        if distance <= radius:
            scored.append((distance, row))
    scored.sort(key=lambda item: item[0])
    return [(distance, _station(row, countries)) for distance, row in scored[:limit]]


def _daily_key(station_id, start_year, end_year):
    return f"v{CACHE_VERSION}|st|{station_id}|{start_year}|{end_year}"


def _to_float(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    if value <= -9999:      # GHCN 缺测标记
        return None
    return value


def _date_range(start_year, end_year):
    import datetime as dt

    day = dt.date(start_year, 1, 1)
    end = dt.date(end_year, 12, 31)
    dates = []
    while day <= end:
        dates.append(day.isoformat())
        day += dt.timedelta(days=1)
    return dates


def parse_csv(text, start_year, end_year):
    """宽表 CSV -> 连续日期序列（缺测日为 None）。

    返回 ``(dates, tmax, tmin, precip, tavg)``；没有数据时抛 DataUnavailable。
    """
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise DataUnavailable("站点接口未返回数据")

    columns = {name.strip().upper(): name for name in reader.fieldnames}
    if "DATE" not in columns:
        raise DataUnavailable(f"站点数据格式异常: {reader.fieldnames}")

    def cell(row, name):
        key = columns.get(name, "")
        return _to_float(row.get(key, "")) if key else None

    values = {}
    for row in reader:
        date = (row.get(columns["DATE"]) or "").strip()
        if not date:
            continue
        values[date] = (
            cell(row, "TMAX"),
            cell(row, "TMIN"),
            cell(row, "PRCP"),
            cell(row, "TAVG"),
        )
    if not values:
        raise DataUnavailable("站点在该时段没有观测记录")

    dates = _date_range(start_year, end_year)
    tmax, tmin, precip, tavg = [], [], [], []
    for date in dates:
        hi, lo, prcp, avg = values.get(date, (None, None, None, None))
        tmax.append(hi)
        tmin.append(lo)
        precip.append(prcp)
        tavg.append(avg)
    return tuple(dates), tuple(tmax), tuple(tmin), tuple(precip), tuple(tavg)


def _end_date(end_year):
    """CDO 不接受未来日期：结束年晚于今天时截到当天。"""
    last = f"{end_year}-12-31"
    today = dt.date.today().isoformat()
    return today if last > today else last


def _iso_date(compact):
    """GHCN 的 YYYYMMDD → YYYY-MM-DD。"""
    return f"{compact[:4]}-{compact[4:6]}-{compact[6:8]}"


def _first_date(text, lines=300):
    """镜像文件尾段的第一个日期，用于判断尾段够不够长。"""
    for line in text.splitlines()[:lines]:
        parts = line.split(",")
        if len(parts) > 1 and len(parts[1]) == 8 and parts[1].isdigit():
            return parts[1]
    return ""


def parse_ghcn_csv(text, start_year, end_year):
    """GHCN-Daily 长表 CSV（AWS 镜像）-> 连续日期序列。

    列固定为 ``ID,DATE,ELEMENT,DATA_VALUE,M_FLAG,Q_FLAG,S_FLAG,OBS_TIME``；
    TMAX/TMIN/TAVG 以 0.1 ℃、PRCP 以 0.1 mm 存整数，-9999 表示缺测，Q_FLAG
    非空表示未通过质控，都按缺测处理。尾段请求会从半行开始，所以不依赖表头，
    直接按列位置切分，并丢掉解析不出来的行。

    中国站常见的坑：TAVG 天天有，TMAX/TMIN 却只从 2020 年前后才有、且只有
    一部分日子。所以 TAVG 单独存一列，交给聚合层在缺最高/最低温时兜底。
    """
    rows = text.splitlines()
    if rows and not rows[0].startswith("ID,"):
        rows = rows[1:]  # 第一行是半截的，丢掉

    wanted = {"TMAX": 0, "TMIN": 1, "PRCP": 2, "TAVG": 3}
    values = {}
    for line in rows:
        parts = line.split(",")
        if len(parts) < 8:
            continue
        _, date, element, raw_value, _mflag, qflag = parts[:6]
        element = element.strip().upper()
        if element not in wanted or qflag.strip():
            continue
        date = date.strip()
        if len(date) != 8 or not date.isdigit():
            continue
        if not start_year <= int(date[:4]) <= end_year:
            continue
        raw = _to_float(raw_value)
        if raw is None or raw <= -999:
            continue
        slot = values.setdefault(_iso_date(date), [None, None, None, None])
        slot[wanted[element]] = raw / 10.0

    if not values:
        raise DataUnavailable("站点在该时段没有观测记录")

    dates = _date_range(start_year, end_year)
    tmax, tmin, precip, tavg = [], [], [], []
    for date in dates:
        hi, lo, prcp, avg = values.get(date, (None, None, None, None))
        tmax.append(hi)
        tmin.append(lo)
        precip.append(prcp)
        tavg.append(avg)
    return tuple(dates), tuple(tmax), tuple(tmin), tuple(precip), tuple(tavg)


def _station_text(site, start_year, end_year, quick, settings):
    """取站点 CSV，返回 ``(文本, 是否来自镜像)``。

    先问 NCEI 的 access 服务（按日期范围取，最省流量）；它在部分地区连不上，
    再退到 AWS 的 GHCN 开放数据镜像，用 Range 只取文件尾段（最近十几年）。
    NCEI 一旦在本次会话里失败过，后面就不再先等它超时——否则每点一次按钮
    都要白等一轮网络超时。
    """
    global _NCEI_BLOCKED

    first_error = None
    # 浏览器里 NCEI 只能走同步 XHR，设不了超时：对方不响应时整页会永久卡死
    # （实测海口一次卡住 8 分钟以上）。AWS 镜像带 CORS、支持 Range，实测
    # 500 KB 尾段只要 2 秒多，所以浏览器里直接走镜像。
    if not _NCEI_BLOCKED and not in_browser():
        try:
            text = get_text(
                settings.station_url,
                {
                    "dataset": settings.station_dataset,
                    "stations": site.id,
                    "startDate": f"{start_year}-01-01",
                    # 结束日期不能写未来：CDO 对未来日期直接报错
                    "endDate": _end_date(end_year),
                    "dataTypes": "TMAX,TMIN,PRCP,TAVG",
                    "format": "csv",
                    "units": "metric",
                    "includeAttributes": "false",
                },
                quick,
            )
            return text, False
        except ClimateClockError as exc:
            first_error = exc
            _NCEI_BLOCKED = True

    pattern = settings.station_mirror_url
    if not pattern:
        raise first_error or NetworkError("站点数据不可用")

    url = pattern.format(station=site.id)
    size = max(100_000, int(settings.station_tail_bytes))
    mirror = settings.with_overrides(timeout=settings.station_mirror_timeout,
                                     retries=0)
    last_error = first_error
    for attempt in range(2):
        try:
            text = get_tail(url, size, mirror)
        except ClimateClockError as exc:
            raise exc from first_error
        head = _first_date(text)
        # 尾段没回到起始年，说明这段年份的记录很稀，放大几倍再试一次
        if not head or int(head[:4]) <= start_year or attempt == 1:
            return text, True
        last_error = NetworkError("镜像尾段不够长，已放大重试")
        size *= 3
    raise last_error


def fetch_series(site, start_year, end_year, settings=None, use_cache=True):
    """取站点日值并转成 DailySeries（日期连续，缺测为 None）。"""
    settings = settings or Settings()
    # 站点数据是“按需”附加项：默认 30 秒 × 3 次重试，一旦 NOAA 不可达，浏览器
    # 主线程会被卡住两分多钟。这里单独收紧，失败了快速返回，让用户自己决定重试。
    quick = settings.with_overrides(timeout=min(settings.timeout, 8.0),
                                    retries=0)
    key = _daily_key(site.id, start_year, end_year)

    if use_cache:
        cached = cache.get("station", key, settings)
        if cached is not None:
            return DailySeries(
                dates=tuple(cached["dates"]),
                tmax=tuple(cached["tmax"]),
                tmin=tuple(cached["tmin"]),
                precip=tuple(cached["precip"]),
                tavg=tuple(cached.get("tavg") or ()),
                elevation=site.elevation,
                grid_lat=site.latitude,
                grid_lon=site.longitude,
            )

    text, mirrored = _station_text(site, start_year, end_year, quick, settings)
    if mirrored:
        dates, tmax, tmin, precip, tavg = parse_ghcn_csv(text, start_year, end_year)
    else:
        dates, tmax, tmin, precip, tavg = parse_csv(text, start_year, end_year)

    if use_cache:
        cache.put(
            "station",
            key,
            {"dates": list(dates), "tmax": list(tmax),
             "tmin": list(tmin), "precip": list(precip), "tavg": list(tavg)},
            settings=settings,
        )

    return DailySeries(
        dates=dates, tmax=tmax, tmin=tmin, precip=precip, tavg=tavg,
        elevation=site.elevation,
        grid_lat=site.latitude,
        grid_lon=site.longitude,
    )


def offset(latitude, longitude, site):
    """站点相对查询点的距离与方位。"""
    distance = geo.haversine_km(latitude, longitude, site.latitude, site.longitude)
    bearing = geo.bearing_deg(latitude, longitude, site.latitude, site.longitude)
    return distance, bearing, geo.bearing_label(bearing)
