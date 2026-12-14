"""Open-Meteo 访问层：地理编码与历史日值，返回领域模型。"""

import datetime as dt
from dataclasses import asdict

from . import cache
from .config import CACHE_VERSION, DAILY_CORE, DAILY_WIND, MIN_YEAR, Settings
from .errors import ConfigError, DataUnavailable
from .http import get_json
from .models import DailySeries, Location


def _as_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _geo_key(language, count, city):
    return f"v{CACHE_VERSION}|geo|{language}|{count}|{city.casefold()}"


def geocode(city, settings=None, count=None, use_cache=True):
    """城市名 -> Location 列表。同名城市可能多条。"""
    settings = settings or Settings()
    city = (city or "").strip()
    if not city:
        return []
    count = count or settings.geocode_count
    key = _geo_key(settings.language, count, city)

    if use_cache:
        cached = cache.get("geocode", key, settings)
        if cached is not None:
            return [Location(**item) for item in cached]

    data = get_json(
        settings.geocode_url,
        {"name": city, "count": count, "language": settings.language},
        settings,
    )
    locations = []
    for item in data.get("results") or []:
        locations.append(
            Location(
                id=item.get("id"),
                name=item.get("name", ""),
                country=item.get("country", ""),
                admin1=item.get("admin1", ""),
                admin2=item.get("admin2", ""),
                latitude=float(item["latitude"]),
                longitude=float(item["longitude"]),
                elevation=item.get("elevation"),
                timezone=item.get("timezone", ""),
                feature=item.get("feature_code", ""),
                population=int(item.get("population") or 0),
                source="open-meteo",
            )
        )

    if use_cache:
        cache.put("geocode", key, [asdict(loc) for loc in locations], settings=settings)
    return locations


def _validate_years(start_year, end_year):
    current_year = dt.date.today().year
    if start_year < MIN_YEAR:
        raise ConfigError(f"起始年份不能早于 {MIN_YEAR}")
    if end_year > current_year:
        raise ConfigError(f"结束年份不能晚于当前年份 {current_year}")
    if start_year > end_year:
        raise ConfigError("起始年份不能晚于结束年份")


def _end_date(end_year):
    """归档接口不接受未来日期：结束年晚于今天时截到当天。"""
    last = f"{end_year}-12-31"
    today = dt.date.today().isoformat()
    return today if last > today else last


def _daily_key(latitude, longitude, start_year, end_year, with_wind=False):
    return (f"v{CACHE_VERSION}|daily|{latitude:.5f}|{longitude:.5f}|"
            f"{start_year}|{end_year}|w{1 if with_wind else 0}")


def _wind_key(latitude, longitude, start_year, end_year):
    return (f"v{CACHE_VERSION}|wind|{latitude:.5f}|{longitude:.5f}|"
            f"{start_year}|{end_year}")


def _wind_arrays(daily, n):
    """取风向/风速数组，缺失时返回空元组（不阻塞主流程）。"""
    wind_dir = daily.get("wind_direction_10m_dominant") or []
    wind_speed = daily.get("wind_speed_10m_max") or []
    if not wind_dir or not wind_speed:
        return (), ()
    return tuple(wind_dir[:n]), tuple(wind_speed[:n])


def fetch_daily(location, start_year, end_year, settings=None, use_cache=True,
                with_wind=False):
    """拉取日值，返回 (DailySeries, from_cache)。

    数组长度不一致时按最短长度截断，避免尾部错位。
    ``with_wind`` 为真时一并取日主导风向与日最大风速（同一次请求）。
    """
    settings = settings or Settings()
    _validate_years(start_year, end_year)
    latitude, longitude = round(location.latitude, 5), round(location.longitude, 5)
    key = _daily_key(latitude, longitude, start_year, end_year, with_wind)

    if use_cache:
        cached = cache.get("daily", key, settings)
        if cached is not None:
            return (
                DailySeries(
                    dates=tuple(cached["dates"]),
                    tmax=tuple(cached["tmax"]),
                    tmin=tuple(cached["tmin"]),
                    precip=tuple(cached["precip"]),
                    elevation=cached.get("elevation"),
                    timezone=cached.get("timezone", ""),
                    grid_lat=cached.get("grid_lat"),
                    grid_lon=cached.get("grid_lon"),
                    wind_dir=tuple(cached.get("wind_dir") or ()),
                    wind_speed=tuple(cached.get("wind_speed") or ()),
                ),
                True,
            )

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": f"{start_year}-01-01",
        "end_date": _end_date(end_year),
        "daily": DAILY_CORE,
        "timezone": "auto",
        "temperature_unit": "celsius",
        "precipitation_unit": "mm",
    }
    if with_wind:
        params["daily"] = f"{DAILY_CORE},{DAILY_WIND}"
        params["wind_speed_unit"] = "ms"

    data = get_json(settings.archive_url, params, settings)
    daily = data.get("daily") or {}
    dates = daily.get("time") or []
    if not dates:
        raise DataUnavailable("接口未返回日值数据，请检查坐标与年份范围")

    tmax = daily.get("temperature_2m_max") or []
    tmin = daily.get("temperature_2m_min") or []
    precip = daily.get("precipitation_sum") or []
    n = min(len(dates), len(tmax), len(tmin), len(precip))
    if n == 0:
        raise DataUnavailable("日值数组为空")

    wind_dir, wind_speed = _wind_arrays(daily, n) if with_wind else ((), ())
    series = DailySeries(
        dates=tuple(dates[:n]),
        tmax=tuple(tmax[:n]),
        tmin=tuple(tmin[:n]),
        precip=tuple(precip[:n]),
        elevation=data.get("elevation", location.elevation),
        timezone=data.get("timezone", location.timezone),
        grid_lat=_as_float(data.get("latitude")),
        grid_lon=_as_float(data.get("longitude")),
        wind_dir=wind_dir,
        wind_speed=wind_speed,
    )
    if use_cache:
        cache.put(
            "daily",
            key,
            {
                "dates": list(series.dates),
                "tmax": list(series.tmax),
                "tmin": list(series.tmin),
                "precip": list(series.precip),
                "elevation": series.elevation,
                "timezone": series.timezone,
                "grid_lat": series.grid_lat,
                "grid_lon": series.grid_lon,
                "wind_dir": list(series.wind_dir),
                "wind_speed": list(series.wind_speed),
            },
            settings=settings,
        )
    return series, False


def fetch_wind(location, start_year, end_year, settings=None, use_cache=True):
    """只取日主导风向与日最大风速，返回 ``(dates, dirs, speeds)``。

    与 :func:`fetch_daily` 分开，是为了“先不出风图、用户点了再查”这一交互：
    单独一次请求只取 2 个变量，比整份重取便宜。
    """
    settings = settings or Settings()
    _validate_years(start_year, end_year)
    latitude, longitude = round(location.latitude, 5), round(location.longitude, 5)
    key = _wind_key(latitude, longitude, start_year, end_year)

    if use_cache:
        cached = cache.get("wind", key, settings)
        if cached is not None:
            return (tuple(cached["dates"]), tuple(cached["dir"]),
                    tuple(cached["speed"]))

    params = {
        "latitude": latitude,
        "longitude": longitude,
        "start_date": f"{start_year}-01-01",
        "end_date": _end_date(end_year),
        "daily": DAILY_WIND,
        "timezone": "auto",
        "wind_speed_unit": "ms",
    }
    data = get_json(settings.archive_url, params, settings)
    daily = data.get("daily") or {}
    dates = daily.get("time") or []
    if not dates:
        raise DataUnavailable("接口未返回风向数据")
    dirs, speeds = _wind_arrays(daily, len(dates))
    if not dirs:
        raise DataUnavailable("接口未返回风向数据")

    if use_cache:
        cache.put("wind", key,
                  {"dates": list(dates), "dir": list(dirs), "speed": list(speeds)},
                  settings=settings)
    return tuple(dates), dirs, speeds
