"""本地中国地名索引：中文名/别名 -> 坐标（GeoNames 数据，CC BY 4.0）。"""

import gzip
import heapq
import json
from functools import lru_cache
from importlib import resources

from . import geo
from .models import Location

FEATURE_RANK = {
    "PPLC": 0, "PPLA": 1, "PPLA2": 2, "PPLA3": 3,
    "PPLA4": 4, "PPLA5": 5, "PPL": 6,
}

# 反查坐标名称时的行政级别“距离折算”：级别越高，允许离得稍远一点
# （否则北京市中心的网格点会被 1.5 km 外的街道办名字抢走）
LEVEL_BONUS_KM = {
    "PPLC": 25.0, "PPLA": 15.0, "PPLA2": 10.0, "PPLA3": 5.0,
    "PPLA4": 0.0, "PPLA5": 0.0, "PPL": 0.0,
}

# 名称反查的搜索半径：网格点通常落在 30 km 内
LABEL_RADIUS_KM = 30.0

# 县/区一级反查半径：跨省时容易误判，超过该距离就不再补县名
COUNTY_RADIUS_KM = 60.0

_RESOURCE = "data/china_places.json.gz"


@lru_cache(maxsize=1)
def _payload():
    raw = resources.files("climate_clock").joinpath(_RESOURCE).read_bytes()
    payload = json.loads(gzip.decompress(raw).decode("utf-8"))
    places = payload["places"]
    index = {}
    for position, place in enumerate(places):
        for alias in set(place["a"]) | {place["n"]}:
            if alias:
                index.setdefault(alias, []).append(position)
    return places, index, payload.get("counties") or []


def _load():
    places, index, _ = _payload()
    return places, index


def available():
    try:
        _load()
        return True
    except (OSError, ValueError, KeyError):
        return False


def size():
    try:
        return len(_load()[0])
    except (OSError, ValueError, KeyError):
        return 0


def _match_score(place, match_type, province, city):
    return (
        match_type,
        0 if province and province in (place["p"], place["c"]) else 1,
        0 if city and city in (place["c"],) else 1,
        FEATURE_RANK.get(place["f"], 9),
        -int(place["o"] or 0),
    )


def search(name, limit=8, province="", city=""):
    """按中文名/别名检索，返回 Location 列表（source=local）。"""
    if not name:
        return []
    places, index = _load()

    # place 下标 -> (匹配类型, 命中的别名)
    hits = {}

    def collect(alias, match_type):
        for position in index.get(alias, []):
            current = hits.get(position)
            if current is None or match_type < current[0]:
                hits[position] = (match_type, alias)

    collect(name, 0)
    if len(name) >= 2:
        if len(hits) < limit:
            for alias in index:
                if alias != name and alias.startswith(name):
                    collect(alias, 1)
        if len(hits) < limit:
            for alias in index:
                if name in alias and not alias.startswith(name):
                    collect(alias, 2)

    ranked = sorted(
        hits.items(),
        key=lambda item: _match_score(places[item[0]], item[1][0], province, city),
    )

    results = []
    for position, (match_type, alias) in ranked:
        place = places[position]
        results.append(
            Location(
                name=alias,
                latitude=place["y"],
                longitude=place["x"],
                country="中国",
                admin1=place["p"],
                admin2=place["c"],
                feature=place["f"],
                population=int(place["o"] or 0),
                source="local",
                match=match_type,
            )
        )
        if len(results) >= limit:
            break
    return results


def _to_location(place):
    return Location(
        name=place["n"],
        latitude=place["y"],
        longitude=place["x"],
        country="中国",
        admin1=place["p"],
        admin2=place["c"],
        feature=place["f"],
        population=int(place["o"] or 0),
        source="local",
    )


def nearest_places(latitude, longitude, limit=3, max_km=None):
    """按直线（大圆）距离返回最近的地点，元素为 (距离 km, Location)。"""
    if not latitude and not longitude:
        return []
    places, _ = _load()
    scored = [
        (geo.haversine_km(latitude, longitude, place["y"], place["x"]), place)
        for place in places
    ]
    nearest = heapq.nsmallest(limit, scored, key=lambda item: item[0])
    results = []
    for distance, place in nearest:
        if max_km is not None and distance > max_km:
            continue
        results.append((distance, _to_location(place)))
    return results


def nearest_label(latitude, longitude, radius=LABEL_RADIUS_KM):
    """给坐标挑一个地名：级别越高，容忍的距离越远。

    ERA5 的网格中心可能落在街道办旁边，直接取最近点会得到“宣武区”而非
    “北京”，因此按 ``距离 - 级别加成`` 取最小。返回 (距离 km, Location)。
    """
    if latitude is None or longitude is None:
        return None
    places, _ = _load()
    best = None
    best_score = None
    for place in places:
        distance = geo.haversine_km(latitude, longitude, place["y"], place["x"])
        if distance > radius:
            continue
        score = distance - LEVEL_BONUS_KM.get(place["f"], 0.0)
        if best_score is None or score < best_score:
            best = (distance, place)
            best_score = score
    if best is None:
        return None
    return best[0], _to_location(best[1])


def nearest_county(latitude, longitude, radius=COUNTY_RADIUS_KM, province=""):
    """找坐标所属的县/区（县级行政区中心点），返回 (距离 km, dict) 或 None。"""
    if latitude is None or longitude is None:
        return None
    _, _, counties = _payload()
    best = None
    best_distance = None
    for county in counties:
        if province and county["p"] and county["p"] != province:
            continue
        distance = geo.haversine_km(latitude, longitude, county["y"], county["x"])
        if distance > radius:
            continue
        if best_distance is None or distance < best_distance:
            best = county
            best_distance = distance
    return None if best is None else (best_distance, best)


def county_size():
    try:
        return len(_payload()[2])
    except (OSError, ValueError, KeyError):
        return 0
