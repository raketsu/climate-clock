"""领域模型：地点、日值序列、月气候态、Walter-Lieth 指标。"""

from dataclasses import dataclass
from typing import Optional

from . import geo

MONTH_LABELS = ("1月", "2月", "3月", "4月", "5月", "6月",
                "7月", "8月", "9月", "10月", "11月", "12月")


@dataclass(frozen=True)
class Location:
    name: str
    latitude: float
    longitude: float
    country: str = ""
    admin1: str = ""
    admin2: str = ""
    elevation: Optional[float] = None
    timezone: str = ""
    id: Optional[int] = None
    feature: str = ""
    population: int = 0
    source: str = ""
    match: int = 0  # 0=精确，1=前缀，2=包含

    def label(self) -> str:
        parts = []
        for part in (self.name, self.admin2, self.admin1, self.country):
            if not part:
                continue
            if parts and (part == parts[-1] or part.startswith(parts[-1])):
                continue
            parts.append(part)
        return " / ".join(parts)

    def coordinates(self) -> str:
        return f"{self.latitude:.4f}, {self.longitude:.4f}"


@dataclass(frozen=True)
class Provenance:
    """查询点与实际取数点之间的关系。

    ERA5 是 0.25° 格点，接口返回的坐标是网格中心，因此即使城市查询也会与
    查询点存在数公里到数十公里偏移；回退到邻近城市时偏移更大。取数点本身
    也带名称与行政区归属（乡-县-地区-省-国家），便于判断数据到底来自哪里。
    """

    query_lat: float
    query_lon: float
    data_lat: float
    data_lon: float
    distance_km: float = 0.0
    bearing_deg: float = 0.0
    bearing_label: str = ""
    reason: str = ""
    changed: bool = False
    data_name: str = ""
    data_county: str = ""
    data_prefecture: str = ""
    data_province: str = ""
    data_country: str = ""
    data_foreign: bool = False
    data_elevation: Optional[float] = None
    # "grid" = 再分析格点，"station" = GHCN 实测站
    data_kind: str = "grid"
    data_station_id: str = ""

    @property
    def data_point(self) -> str:
        return geo.format_coord(self.data_lat, self.data_lon)

    @property
    def query_point(self) -> str:
        return geo.format_coord(self.query_lat, self.query_lon)

    @property
    def offset_text(self) -> str:
        return geo.describe_offset(self.distance_km, self.bearing_label)

    @property
    def data_admin(self) -> tuple[str, ...]:
        """数据点的行政区归属，由小到大（县 → 地区 → 省 → 国家）。"""
        parts: list[str] = []
        for part in (self.data_county, self.data_prefecture,
                     self.data_province, self.data_country):
            if not part or part in parts or part == self.data_name:
                continue
            parts.append(part)
        return tuple(parts)

    @property
    def data_admin_text(self) -> str:
        return " · ".join(self.data_admin)

    @property
    def data_title(self) -> str:
        """带行政区归属的数据点名称。

        国内：``桑洲（宁海县 · 宁波市 · 浙江 · 中国）``；
        国外各级自带英文括号，改用平铺避免括号套括号：
        ``巴黎（Paris） · Île-de-France · 法国（France）``。
        半径内没有任何城镇时没有名称，用坐标代替，行政区照样保留：
        ``50.0176°N, 90.0000°E · 俄罗斯（Russia）``。
        """
        if self.data_kind == "station":
            label = (f"{self.data_name}（{self.data_station_id}）"
                     if self.data_station_id else self.data_name)
            admin = self.data_admin_text
            return f"{label} · {admin}" if admin else label
        if not self.data_name:
            admin = self.data_admin_text
            return f"{self.data_point} · {admin}" if admin else self.data_point
        admin = self.data_admin_text
        if not admin:
            return self.data_name
        if self.data_foreign:
            return f"{self.data_name} · {admin}"
        return f"{self.data_name}（{admin}）"

    @property
    def data_label(self) -> str:
        """地图标签用的短名称。"""
        return self.data_name or self.data_point

    @property
    def data_offshore(self) -> bool:
        """格点落在水域：附近没有地名、没有归属国，且海拔≈0。

        黑海中部这类格点会被 Open-Meteo 返回 0 m，容易被误读成“陆地观测到
        海拔 0”，实际是再分析模式的海面气象值，需要单独标注。
        """
        return (self.data_kind == "grid"
                and not self.data_name
                and not self.data_country
                and self.data_elevation is not None
                and self.data_elevation <= 1)

    def describe(self) -> str:
        """一行说明：数据取自 X（行政区归属）· 坐标，距查询点 12.4 km（东南）。"""
        if self.data_name:
            text = f"数据取自 {self.data_title} · {self.data_point}"
        else:
            # 没有名称时 data_title 已经是“坐标 · 行政区”，不要再拼一次坐标
            text = f"数据取自 {self.data_title}"
        if self.data_elevation is not None:
            text += f" · 海拔 {self.data_elevation:.0f} m"
            if self.data_offshore:
                text += "（海面，再分析模式值，非陆地观测）"
        if self.distance_km < 0.5:
            text += "（与查询点同一点位）"
        else:
            text += f"，距查询点 {self.offset_text}"
        return f"{text} · {self.reason}" if self.reason else text


@dataclass(frozen=True)
class DailySeries:
    dates: tuple[str, ...]
    tmax: tuple[Optional[float], ...]
    tmin: tuple[Optional[float], ...]
    precip: tuple[Optional[float], ...]
    elevation: Optional[float] = None
    timezone: str = ""
    grid_lat: Optional[float] = None   # 接口实际使用的网格中心纬度
    grid_lon: Optional[float] = None
    wind_dir: tuple[Optional[float], ...] = ()    # 日主导风向（度，风的来向）
    wind_speed: tuple[Optional[float], ...] = ()  # 日最大风速（m/s）
    # 日平均气温：GHCN 有些站只报 TAVG、不报 TMAX/TMIN（中国站尤其常见），
    # 有了它才能在缺最高/最低温时仍然算出月均温。格点数据没有这一列。
    tavg: tuple[Optional[float], ...] = ()

    @property
    def n_days(self) -> int:
        return len(self.dates)

    def __post_init__(self):
        sizes = {len(self.dates), len(self.tmax), len(self.tmin), len(self.precip)}
        if len(sizes) > 1:
            raise ValueError(f"日值数组长度不一致: {sorted(sizes)}")
        for name, values in (("wind_dir", self.wind_dir), ("wind_speed", self.wind_speed),
                             ("tavg", self.tavg)):
            if values and len(values) != len(self.dates):
                raise ValueError(f"{name} 长度与 dates 不一致")

    @property
    def has_wind(self) -> bool:
        return bool(self.wind_dir) and any(v is not None for v in self.wind_dir)


@dataclass(frozen=True)
class MonthNormal:
    month: int
    tmean: Optional[float]
    tmax: Optional[float]
    tmin: Optional[float]
    precip: Optional[float]

    @property
    def label(self) -> str:
        return MONTH_LABELS[self.month - 1]

    @property
    def wet(self) -> Optional[bool]:
        """Gaussen 准则：P < 2T 为干旱月，否则湿润月。"""
        if self.tmean is None or self.precip is None:
            return None
        return self.precip >= 2 * self.tmean


@dataclass(frozen=True)
class ClimateNormals:
    months: tuple[MonthNormal, ...]
    start_year: int
    end_year: int
    missing_days: int = 0
    annual_mean_temp: Optional[float] = None
    annual_precip: Optional[float] = None

    @property
    def period(self) -> str:
        return f"{self.start_year}–{self.end_year}"

    def rows(self):
        """转为展示/序列化用的扁平行。"""
        result = []
        for m in self.months:
            wet = "湿润" if m.wet is True else "干旱" if m.wet is False else "—"
            result.append(
                {
                    "month": m.month,
                    "label": m.label,
                    "tmean": m.tmean,
                    "tmax": m.tmax,
                    "tmin": m.tmin,
                    "precip": m.precip,
                    "wet": wet,
                }
            )
        return result


WIND_SECTOR_LABELS = (
    "北", "北东北", "东北", "东东北", "东", "东东南", "东南", "南东南",
    "南", "南西南", "西南", "西西南", "西", "西西北", "西北", "北西北",
)


@dataclass(frozen=True)
class WindStats:
    """日主导风向统计：16 扇区 × 5 档风速。

    注意：日主导风向是 24 小时聚合值，只能反映“每天刮什么风”，
    无法得到小时级频次与静风比例。
    """

    sectors: tuple[int, ...]                 # 16 个扇区的天数
    speeds: tuple[tuple[int, ...], ...]      # 16 × len(bins) 的天数
    bins: tuple[float, ...] = (3.0, 6.0, 9.0, 12.0)
    mean_speed: Optional[float] = None
    n_days: int = 0
    dominant_sector: int = 0

    @property
    def total(self) -> int:
        return sum(self.sectors)

    @property
    def dominant_label(self) -> str:
        return f"{WIND_SECTOR_LABELS[self.dominant_sector]}风"

    def share(self, sector) -> float:
        total = self.total
        return self.sectors[sector] / total if total else 0.0

    def max_share(self) -> float:
        return max((self.share(i) for i in range(len(self.sectors))), default=0.0)


@dataclass(frozen=True)
class WalterMetrics:
    dry_months: tuple[int, ...]
    wet_months: tuple[int, ...]
    frost_months: tuple[int, ...]
    regime: str

    @property
    def dry_count(self) -> int:
        return len(self.dry_months)

    @property
    def wet_count(self) -> int:
        return len(self.wet_months)


@dataclass(frozen=True)
class StationPreview:
    """只用本地索引就能给出的“最近实测站”信息，零网络请求。

    存在的意义：实测站要额外向 NOAA 取一次数（几秒到几十秒），默认不该为它
    拖慢主查询。先告诉用户最近的站有多远、朝哪个方向、记录到哪一年，由用户
    决定要不要真的取数。
    """

    id: str
    name: str
    country: str
    elevation: Optional[float]
    distance_km: float
    bearing_deg: float
    bearing_label: str
    first_year: int = 0
    last_year: int = 0
    # 索引里的记录跨度是否覆盖查询时段（只看年份，不代表每月都有数据）
    covers: bool = False
    # 记录跨度缺了哪几年，如「缺 2025–2026」；不缺则为空
    gap: str = ""

    @property
    def offset_text(self) -> str:
        return geo.describe_offset(self.distance_km, self.bearing_label)

    @property
    def label(self) -> str:
        return f"{self.name}（{self.id}）"

    @property
    def record_span(self) -> str:
        if not self.first_year or not self.last_year:
            return ""
        return f"{self.first_year}–{self.last_year}"

    @property
    def summary_text(self) -> str:
        """一句话：站名 · 距离方位 · 记录跨度。"""
        bits = [self.label]
        if self.country:
            bits.append(self.country)
        bits.append(f"距查询点 {self.offset_text}")
        span = self.record_span
        if span:
            bits.append(f"记录 {span}" + (f"（{self.gap}）" if self.gap else ""))
        return " · ".join(bits)


@dataclass(frozen=True)
class StationRecord:
    """一个实测站及其在查询时段内算出的气候态。

    实测站与查询点是两个不同的位置，距离方位必须一并给出，否则容易被误读为
    “就在这个点上测的”。
    """

    id: str
    name: str
    country: str
    latitude: float
    longitude: float
    elevation: Optional[float]
    distance_km: float
    bearing_deg: float
    bearing_label: str
    coverage: float
    normals: "ClimateNormals"
    metrics: "WalterMetrics"
    first_year: int = 0
    last_year: int = 0
    # 查询时段内“12 个月都有完整记录”的年份数
    years_used: int = 0
    # 实际取回的日值最后一年；清单快照可能滞后，这里记录真实情况
    data_last_year: int = 0
    # 真正参与统计的年份（12 个月完整）。站点常在时段中途停测或缺若干年，
    # 只要这些年份够用就采用，并在说明里写清缺了哪几年。
    complete_years: tuple[int, ...] = ()

    @property
    def offset_text(self) -> str:
        return geo.describe_offset(self.distance_km, self.bearing_label)

    @property
    def label(self) -> str:
        """站名（站号），用于标题与对照说明。"""
        return f"{self.name}（{self.id}）"

    @property
    def record_span(self) -> str:
        """记录跨度；取到实际日值时以真实最后一年为准。"""
        if not self.first_year or not self.last_year:
            return ""
        end = self.data_last_year or self.last_year
        return f"{self.first_year}–{end}"

    @property
    def stat_period(self) -> str:
        """实际参与统计的年份：连续写区间，分散就逐个列出。"""
        years = self.complete_years
        if not years:
            return ""
        if len(years) == 1:
            return str(years[0])
        if years == tuple(range(years[0], years[-1] + 1)):
            return f"{years[0]}–{years[-1]}"
        return "、".join(str(year) for year in years)

    @property
    def missing_years(self) -> tuple[int, ...]:
        """查询时段内没有完整记录、因而未参与统计的年份。"""
        used = set(self.complete_years)
        return tuple(year for year in range(self.normals.start_year,
                                           self.normals.end_year + 1)
                     if year not in used)

    @property
    def missing_text(self) -> str:
        """缺失年份压成短文案，如「2024–2026」；不缺则为空串。"""
        years = self.missing_years
        if not years:
            return ""
        groups = []
        start = prev = years[0]
        for year in years[1:]:
            if year == prev + 1:
                prev = year
                continue
            groups.append((start, prev))
            start = prev = year
        groups.append((start, prev))
        return "、".join(str(a) if a == b else f"{a}–{b}" for a, b in groups)

    @property
    def coordinates(self) -> str:
        return geo.format_coord(self.latitude, self.longitude)
