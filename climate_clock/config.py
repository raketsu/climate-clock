"""集中配置：dataclass 参数对象 + 环境变量覆盖。"""

import os
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
# NOAA GHCN-Daily 日均摘要（宽表 CSV，可直接按日期范围取单站数据）
STATION_URL = "https://www.ncei.noaa.gov/access/services/data/v1"
STATION_DATASET = "daily-summaries"
# 备选源：AWS 上的 GHCN-Daily 开放数据镜像（单站全历史 CSV，长表）。
# ncei.noaa.gov 在部分地区会连不上，这里用 HTTP Range 只取文件尾段（最近十几
# 年），把一次几 MB 的下载压到不足 1 MB。留空可关闭。
STATION_MIRROR_URL = "https://noaa-ghcn-pds.s3.amazonaws.com/csv/by_station/{station}.csv"
STATION_TAIL_BYTES = 500_000
# 镜像是整段下载，速度常只有几十 KB/s，超时要放宽（NCEI 那条仍用 8 秒快速失败）
STATION_MIRROR_TIMEOUT = 60.0

DAILY_CORE = "temperature_2m_max,temperature_2m_min,precipitation_sum"
# 日主导风向 + 日最大风速：与核心变量同一次请求，不额外消耗调用配额
DAILY_WIND = "wind_speed_10m_max,wind_direction_10m_dominant"
DAILY_VARIABLES = DAILY_CORE

MIN_YEAR = 1940

# Open-Meteo 归档接口在不指定 models 时走 best_match：2017 年起是 ECMWF IFS
# （约 9 km / 0.0703°），2016 及以前退回 ERA5（0.25°）。两套模式在交界处有
# 约 1 ℃ 量级的系统性差异，混在一个气候态里会同时污染“过去”和“现在”，
# 因此默认统计时段从 2017 起，只覆盖 IFS 一段。
MODEL_SPLIT_YEAR = 2017
MODEL_IFS = "ECMWF IFS 9 km"
MODEL_ERA5 = "ECMWF ERA5 0.25°"

DEFAULT_START_YEAR = MODEL_SPLIT_YEAR
# 统计到“现在”：结束年取当前年，当年未过完的月份由 aggregate 剔除
DEFAULT_END_YEAR = date.today().year
MAX_END_YEAR = DEFAULT_END_YEAR

MODEL_NOTE = (
    f"Open-Meteo 归档数据在未指定模式时自动选源：{MODEL_SPLIT_YEAR} 年起为 "
    f"{MODEL_IFS}，{MODEL_SPLIT_YEAR - 1} 年及以前为 {MODEL_ERA5}。"
    "两段数据来自不同模式，跨段拼接会在交界处产生约 1 ℃ 的台阶，"
    f"所以默认统计时段从 {MODEL_SPLIT_YEAR} 年开始；自定义时段跨过该年时请留意这一差异。"
)


def model_label(start_year, end_year=None):
    """返回统计时段对应的再分析模式名称，供报告与界面标注。"""
    end_year = start_year if end_year is None else end_year
    if start_year >= MODEL_SPLIT_YEAR:
        return MODEL_IFS
    if end_year < MODEL_SPLIT_YEAR:
        return MODEL_ERA5
    return f"{MODEL_ERA5} + {MODEL_IFS} 混合"


def model_mixed(start_year, end_year):
    """时段是否跨越了模式分界年（此时数值会受换源影响）。"""
    return start_year < MODEL_SPLIT_YEAR <= end_year

CACHE_VERSION = 4


def default_cache_dir() -> Path:
    override = os.environ.get("CLIMATE_CACHE_DIR")
    if override:
        return Path(override)
    return Path.home() / ".climate-clock" / "cache"


def _env_float(name, default):
    try:
        return float(os.environ[name])
    except (KeyError, ValueError):
        return default


def _env_int(name, default):
    try:
        return int(os.environ[name])
    except (KeyError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    """一次请求所需的全部外部参数，便于测试时替换。"""

    geocode_url: str = GEOCODE_URL
    archive_url: str = ARCHIVE_URL
    station_url: str = STATION_URL
    station_dataset: str = STATION_DATASET
    station_mirror_url: str = STATION_MIRROR_URL
    station_tail_bytes: int = STATION_TAIL_BYTES
    station_mirror_timeout: float = STATION_MIRROR_TIMEOUT
    user_agent: str = "climate-clock/2.0 (educational; Open-Meteo non-commercial)"
    timeout: float = 30.0
    retries: int = 2
    backoff: float = 0.6
    cache_ttl: int = 7 * 24 * 3600
    cache_dir: Path = field(default_factory=default_cache_dir)
    geocode_count: int = 8
    language: str = "zh"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            timeout=_env_float("CLIMATE_TIMEOUT", cls.timeout),
            retries=_env_int("CLIMATE_RETRIES", cls.retries),
            backoff=_env_float("CLIMATE_BACKOFF", cls.backoff),
            cache_ttl=_env_int("CLIMATE_CACHE_TTL", cls.cache_ttl),
            cache_dir=default_cache_dir(),
            # 置空（CLIMATE_STATION_MIRROR=）可关掉镜像回退
            station_mirror_url=os.environ.get("CLIMATE_STATION_MIRROR",
                                              cls.station_mirror_url),
        )

    def with_overrides(self, **kwargs) -> "Settings":
        return replace(self, **kwargs)


DEFAULT_SETTINGS = Settings()
