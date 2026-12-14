"""境外地名与国家反查（GeoNames 城市点 + Natural Earth 国界）。

只在中国地名索引没有覆盖时才使用：给任意境外坐标找最近的城镇（中英文名、
一级行政区），并可按点落国界确定国家；两者都没有时调用方退回十进制坐标。
"""

import gzip
import json
import math
import unicodedata
from functools import lru_cache
from importlib import resources

_PLACES = "data/world_places.json.gz"
_COUNTRIES = "data/world_countries.json.gz"

# 查询词里可以去掉的行政后缀（中文名与英文名共用一套轻量规则）
_QUERY_SUFFIXES = ("特别行政区", "自治区", "市", "府", "都", "县", "区", "省", "州")
_FEATURE_RANK = {"PPLC": 5, "PPLA": 4, "PPLA2": 3, "PPLA3": 2, "PPLA4": 1}

# 境外城镇点的要素等级并不可靠（纽约被 GeoNames 标成 PPL），因此主要看人口：
# 得分 = 距离 - 人口加成 - 级别加成，人口越多、级别越高越容易被选中。
LEVEL_BONUS_KM = {"PPLC": 8.0, "PPLA": 5.0, "PPLA2": 3.0, "PPLA3": 1.0}
POP_UNIT_KM = 5.0
POP_LIMIT_KM = 30.0
PLACE_RADIUS_KM = 40.0


def _population_bonus(population):
    if not population:
        return 0.0
    return min(POP_LIMIT_KM, POP_UNIT_KM * math.log10(max(1, population)))


def _read(name):
    raw = resources.files("climate_clock").joinpath(name).read_bytes()
    return json.loads(gzip.decompress(raw).decode("utf-8"))


@lru_cache(maxsize=1)
def _places():
    try:
        return _read(_PLACES)["places"]
    except (OSError, ValueError, KeyError):
        return []


@lru_cache(maxsize=1)
def _country_payload():
    try:
        payload = _read(_COUNTRIES)
    except (OSError, ValueError, KeyError):
        return {"countries": [], "names": {}}
    return {"countries": payload.get("countries") or [], "names": payload.get("names") or {}}


def _distance_km(lat1, lon1, lat2, lon2):
    radius = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def available():
    return bool(_places())


def place_count():
    return len(_places())


def country_count():
    return len(_country_payload()["countries"])


def _norm(text):
    """NFKC + 去首尾空白 + casefold，用于名称比较。"""
    return unicodedata.normalize("NFKC", text or "").strip().casefold()


@lru_cache(maxsize=1)
def _name_index():
    """归一化名称 -> 城镇记录列表，中英文各建一份键。"""
    index = {}
    for place in _places():
        for field in ("z", "n"):
            value = _norm(place.get(field))
            if value:
                index.setdefault(value, []).append(place)
    return index


def _strip_suffix(query):
    for suffix in _QUERY_SUFFIXES:
        if len(query) > len(suffix) and query.endswith(suffix):
            return query[: -len(suffix)]
    return query


def search(name, limit=8):
    """按中文名或英文名在境外城镇里检索，返回 [(匹配等级, 城镇记录)]。

    匹配等级：0=精确，1=前缀。用于 Open-Meteo 地理编码查不到的情况——
    例如「大阪」在接口里返回空，「东京」只返回国内同名村庄，
    而这里的 Natural Earth 中文译名能直接命中大阪市与东京都。
    """
    query = _norm(name)
    if not query:
        return []
    stripped = _strip_suffix(query)

    index = _name_index()
    hits = {}
    for key in (query, stripped):
        for place in index.get(key, ()):
            hits.setdefault(id(place), (0, place))
    if not hits:
        for key, places in index.items():
            if key.startswith(query) or (stripped != query and key.startswith(stripped)):
                for place in places:
                    hits.setdefault(id(place), (1, place))
        if not hits:
            return []

    ranked = sorted(
        hits.values(),
        key=lambda item: (
            item[0],
            -int(item[1].get("o") or 0),
            -_FEATURE_RANK.get(item[1].get("f"), 0),
        ),
    )
    return ranked[:limit]


def nearest_place(latitude, longitude, radius=PLACE_RADIUS_KM):
    """返回 (距离 km, 城市记录) 或 None；按“距离 - 级别加成”取最小。"""
    if latitude is None or longitude is None:
        return None
    best = None
    best_score = None
    for place in _places():
        distance = _distance_km(latitude, longitude, place["y"], place["x"])
        if distance > radius:
            continue
        score = (distance - LEVEL_BONUS_KM.get(place["f"], 0.0)
                 - _population_bonus(place.get("o")))
        if best_score is None or score < best_score:
            best = (distance, place)
            best_score = score
    return best


def _in_ring(lon, lat, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > lat) != (yj > lat):
            if lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                inside = not inside
        j = i
    return inside


def country_at(latitude, longitude):
    """点所在的国界多边形；落在多个要素内时取包围盒更小的（处理飞地）。"""
    if latitude is None or longitude is None:
        return None
    best = None
    best_area = None
    for country in _country_payload()["countries"]:
        west, south, east, north = country["bbox"]
        if not (west <= longitude <= east and south <= latitude <= north):
            continue
        for ring in country["r"]:
            if _in_ring(longitude, latitude, ring):
                area = (east - west) * (north - south)
                if best_area is None or area < best_area:
                    best, best_area = country, area
                break
    return best


def country_name(iso):
    if not iso:
        return None
    return _country_payload()["names"].get(iso)
