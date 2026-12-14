"""地点结果排序：匹配精确度、省市匹配、行政级别、人口与数据来源。"""

FEATURE_SCORE = {
    "PPLC": 100,
    "PPLA": 90,
    "PPLA2": 80,
    "PPLA3": 70,
    "PPLA4": 60,
    "PPLA5": 55,
    "PPL": 50,
}


def _sort_key(location, province="", city=""):
    return (
        location.match,  # 0=精确，1=前缀，2=包含
        0 if province and province in (location.admin1, location.admin2) else 1,
        0 if city and city in (location.admin1, location.admin2) else 1,
        -FEATURE_SCORE.get(location.feature, 40),
        -int(location.population or 0),
        0 if location.source == "local" else 1,
    )


def score(location, province="", city=""):
    """兼容旧接口的数值分（仅用于展示/调试）。"""
    key = _sort_key(location, province, city)
    return -(key[0] * 10**9 + key[1] * 10**8 + key[2] * 10**7 + key[3] * 10**5 + key[4])


def rank(locations, province="", city="", limit=None):
    seen = set()
    result = []
    for location in sorted(locations, key=lambda item: _sort_key(item, province, city)):
        key = (location.name, round(location.latitude, 2), round(location.longitude, 2))
        if key in seen:
            continue
        seen.add(key)
        result.append(location)
    return result[:limit] if limit else result
