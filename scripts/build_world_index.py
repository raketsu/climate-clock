"""构建境外地名与国家表（GeoNames 城市点 + Natural Earth 国界）。

用法：
    python scripts/build_world_index.py \
        --cities .tmp/cities15000.zip \
        --ne-pop .tmp/ne_pop.gjson \
        --ne-countries .tmp/ne_110m_admin_0_countries.geojson \
        --admin1 .tmp/admin1CodesASCII.txt \
        --out-dir climate_clock/data

输出：
    world_places.json.gz   境外城市点（中文名优先取 Natural Earth 简体译名，其次 GeoNames 别名；
                           含一级行政区英文名 a1 与中文名 a1z）
    world_countries.json.gz 国界多边形 + 中英文国名，用于“无名点位”回退到国家一级

数据来源：GeoNames cities15000（CC BY 4.0）、Natural Earth（公有领域）。
"""

import argparse
import gzip
import json
import re
import unicodedata
import zipfile
from datetime import date
from pathlib import Path

CJK = re.compile(r"[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")

# 政策与口径修正：NE 的 NAME_ZH 不能直接照搬，港澳台统一表述
COUNTRY_NAME_OVERRIDES = {
    "CN": ("中国", "China"),
    "KR": ("韩国", "South Korea"),
    "KP": ("朝鲜", "North Korea"),
    "TW": ("中国台湾", "Taiwan, China"),
    "HK": ("中国香港", "Hong Kong, China"),
    "MO": ("中国澳门", "Macao, China"),
}
# 港澳城市点保留自身 ISO，由运行期统一表述为“中国”

PRECISION = 1
MIN_POINTS = 4

# Natural Earth 的 admin1 层级与 GeoNames 不完全一致（法国给到省、意大利给到大区），
# 这里补一张人工整理的一级行政区译名表，只覆盖常见国家常见的“州/大区/构成国”。
ADMIN1_ZH_EXTRA = {
    # 法国大区
    ("FR", "provencealpescotedazur"): "普罗旺斯-阿尔卑斯-蓝色海岸",
    ("FR", "paysdelaloire"): "卢瓦尔河地区",
    ("FR", "iledefrance"): "法兰西岛",
    ("FR", "corsica"): "科西嘉",
    ("FR", "centrevaldeloire"): "中央-卢瓦尔河谷",
    ("FR", "brittany"): "布列塔尼",
    ("FR", "bourgognefranchecomte"): "勃艮第-弗朗什-孔泰",
    ("FR", "newaquitaine"): "新阿基坦",
    ("FR", "normandy"): "诺曼底",
    ("FR", "grandest"): "大东部",
    ("FR", "occitanie"): "奥克西塔尼",
    ("FR", "hautsdefrance"): "上法兰西",
    ("FR", "auvergnerhonealpes"): "奥弗涅-罗讷-阿尔卑斯",
    # 意大利大区
    ("IT", "sicily"): "西西里",
    ("IT", "sardinia"): "撒丁",
    ("IT", "calabria"): "卡拉布里亚",
    ("IT", "veneto"): "威尼托",
    ("IT", "aostavalley"): "瓦莱达奥斯塔",
    ("IT", "umbria"): "翁布里亚",
    ("IT", "trentinoaltoadige"): "特伦蒂诺-上阿迪杰",
    ("IT", "tuscany"): "托斯卡纳",
    ("IT", "apulia"): "普利亚",
    ("IT", "piedmont"): "皮埃蒙特",
    ("IT", "molise"): "莫利塞",
    ("IT", "themarches"): "马尔凯",
    ("IT", "lombardy"): "伦巴第",
    ("IT", "liguria"): "利古里亚",
    ("IT", "lazio"): "拉齐奥",
    ("IT", "friuliveneziagiulia"): "弗留利-威尼斯朱利亚",
    ("IT", "emiliaromagna"): "艾米利亚-罗马涅",
    ("IT", "campania"): "坎帕尼亚",
    ("IT", "basilicate"): "巴西利卡塔",
    ("IT", "abruzzo"): "阿布鲁佐",
    # 英国构成国
    ("GB", "england"): "英格兰",
    ("GB", "scotland"): "苏格兰",
    ("GB", "wales"): "威尔士",
    ("GB", "northernireland"): "北爱尔兰",
    # 爱尔兰四省
    ("IE", "connacht"): "康诺特",
    ("IE", "leinster"): "伦斯特",
    ("IE", "munster"): "芒斯特",
    ("IE", "ulster"): "阿尔斯特",
    # 韩国广域市/道
    ("KR", "seoul"): "首尔",
    ("KR", "busan"): "釜山",
    ("KR", "daegu"): "大邱",
    ("KR", "incheon"): "仁川",
    ("KR", "gwangju"): "光州",
    ("KR", "daejeon"): "大田",
    ("KR", "ulsan"): "蔚山",
    ("KR", "gyeonggido"): "京畿道",
    ("KR", "gangwondo"): "江原道",
    ("KR", "northchungcheong"): "忠清北道",
    ("KR", "chungcheongnamdo"): "忠清南道",
    ("KR", "jeollabukdo"): "全罗北道",
    ("KR", "jeollanamdo"): "全罗南道",
    ("KR", "gyeongsangbukdo"): "庆尚北道",
    ("KR", "gyeongsangnamdo"): "庆尚南道",
    ("KR", "jejudo"): "济州道",
    ("KR", "sejongsi"): "世宗市",
}

_PREFIX_WORDS = re.compile(
    r"\b(state of|province of|region of|district of|prefecture of|governorate of|"
    r"department of|republic of)\b"
)
_SUFFIX_WORDS = re.compile(
    r"\b(state|province|region|district|governorate|prefecture|department|county|"
    r"republic|oblast|krai|okrug)\b"
)


def has_cjk(text):
    return bool(CJK.search(text or ""))


def cjk_name(alternates):
    """从 GeoNames 别名里挑一个中文名（跳过日文假名）。"""
    best = ""
    for item in (alternates or "").split(","):
        item = item.strip()
        if len(item) < 2 or len(item) > 12 or not has_cjk(item) or KANA.search(item):
            continue
        if not best or len(item) < len(best):
            best = item
    return best


def norm_admin1(text):
    """行政区名归一：去重音、去中缀/后缀（State of / Province / Oblast ...）。"""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    text = _PREFIX_WORDS.sub(" ", text)
    text = _SUFFIX_WORDS.sub(" ", text)
    return re.sub(r"[^0-9a-z]", "", text)


def load_admin1_zh(paths):
    """从 Natural Earth 一/二级行政区取中文名，键为 (ISO2, 归一化英文名)。"""
    mapping = {}
    for path in paths:
        file = Path(path)
        if not file.exists():
            continue
        payload = json.loads(file.read_text(encoding="utf-8"))
        for feature in payload["features"]:
            props = feature["properties"]
            iso = (props.get("iso_a2") or "").strip().upper()
            zh = (props.get("name_zh") or "").strip()
            if not zh or iso in ("", "-99"):
                continue
            for field in ("name_en", "name", "name_local"):
                key = (iso, norm_admin1(props.get(field)))
                if key[1]:
                    mapping.setdefault(key, zh)
    mapping.update(ADMIN1_ZH_EXTRA)
    return mapping


def load_admin1(path):
    mapping = {}
    for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
        cols = line.split("\t")
        if len(cols) >= 2 and "." in cols[0]:
            mapping[cols[0]] = cols[1].strip()
    return mapping


def load_ne_places(path):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    places = []
    for feature in payload["features"]:
        props = feature["properties"]
        lon, lat = feature["geometry"]["coordinates"][:2]
        places.append(
            {
                "y": round(float(lat), 4),
                "x": round(float(lon), 4),
                "z": (props.get("NAME_ZH") or "").strip(),
            }
        )
    return places


def simplify_ring(ring, precision=PRECISION):
    points = []
    for lon, lat in ring:
        key = (round(lon, precision), round(lat, precision))
        if not points or points[-1] != key:
            points.append(key)
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    return points if len(points) >= MIN_POINTS else None


def bbox_of(rings):
    xs = [point[0] for ring in rings for point in ring]
    ys = [point[1] for ring in rings for point in ring]
    return [round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3)]


def load_countries(path, only_iso=None, precision=PRECISION):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    countries = []
    names = {}
    for feature in payload["features"]:
        props = feature["properties"]
        iso = (props.get("ISO_A2_EH") or props.get("ISO_A2") or "").strip()
        if iso in ("", "-99", "CN-TW"):
            iso = (props.get("ADM0_A3") or "").strip()
        zh, en = COUNTRY_NAME_OVERRIDES.get(iso, (
            (props.get("NAME_ZH") or "").strip(),
            (props.get("NAME_EN") or props.get("NAME") or "").strip(),
        ))
        if not en or (only_iso is not None and iso not in only_iso):
            continue
        names[iso] = {"z": zh, "e": en}

        geometry = feature["geometry"]
        polygons = (
            geometry["coordinates"] if geometry["type"] == "MultiPolygon"
            else [geometry["coordinates"]]
        )
        rings = []
        for polygon in polygons:
            for part in polygon:
                simplified = simplify_ring(part, precision)
                if simplified:
                    rings.append([[x, y] for x, y in simplified])
        if not rings:
            continue
        countries.append(
            {
                "iso": iso,
                "z": zh,
                "e": en,
                "bbox": bbox_of(rings),
                "r": rings,
            }
        )
    return countries, names


def _cell(lat, lon, size=1.0):
    return (int(lat // size), int(lon // size))


def _project(lat, lon):
    return int(lat // 1.0), int(lon // 1.0)


def attach_chinese_names(places, ne_places):
    """把 Natural Earth 的简体译名贴到 GeoNames 城市上。

    以 NE 点为锚点，在 7 km 内挑人口最多的 GeoNames 点承接译名：既能让
    “New York”落到 New York City 而不是同城街区，也避免“纽约”被贴到
    Financial District、Chinatown 这类点位上。
    """
    grid = {}
    for place in places:
        grid.setdefault(_cell(place["y"], place["x"]), []).append(place)

    assigned = {}
    radius = 0.07  # 约 7 km
    for ne in ne_places:
        if not ne["z"]:
            continue
        cell = _cell(ne["y"], ne["x"])
        candidates = []
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for candidate in grid.get((cell[0] + dy, cell[1] + dx), ()):
                    distance = max(abs(candidate["y"] - ne["y"]),
                                   abs(candidate["x"] - ne["x"]) * 0.8)
                    if distance <= radius:
                        candidates.append((distance, candidate))
        if not candidates:
            continue
        distance, target = max(candidates, key=lambda item: ((item[1]["o"] or 0), -item[0]))
        key = id(target)
        current = assigned.get(key)
        if current is None or distance < current[0]:
            assigned[key] = (distance, ne["z"])

    matched = 0
    for place in places:
        item = assigned.get(id(place))
        if item is not None and place["z"] != item[1]:
            place["z"] = item[1]
            matched += 1
    return matched


def scan_cities(cities_zip, admin1_map, admin1_zh):
    places = []
    with zipfile.ZipFile(cities_zip) as archive:
        name = "cities15000.txt"
        with archive.open(name) as handle:
            for raw in handle:
                cols = raw.decode("utf-8").rstrip("\n").split("\t")
                if len(cols) < 19 or cols[6] != "P":
                    continue
                try:
                    lat = float(cols[4])
                    lon = float(cols[5])
                except ValueError:
                    continue
                try:
                    population = int(cols[14] or 0)
                except ValueError:
                    population = 0
                country = cols[8].strip().upper()
                admin1_code = cols[10].strip()
                admin1 = admin1_map.get(f"{country}.{admin1_code}", "")
                admin1_local = admin1_zh.get((country, norm_admin1(admin1)), "")
                places.append(
                    {
                        "n": cols[2].strip() or cols[1].strip(),
                        "z": cjk_name(cols[3]),
                        "a1": admin1,
                        "a1z": admin1_local,
                        "cc": country,
                        "y": round(lat, 4),
                        "x": round(lon, 4),
                        "o": population,
                        "f": cols[7].strip(),
                    }
                )
    return places


def write_gzip(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with gzip.open(path, "wb", compresslevel=9) as handle:
        handle.write(raw)
    return len(raw), path.stat().st_size


def main():
    parser = argparse.ArgumentParser(description="构建境外地名与国界数据")
    parser.add_argument("--cities", default=".tmp/cities15000.zip")
    parser.add_argument("--ne-pop", default=".tmp/ne_pop.gjson")
    parser.add_argument("--ne-countries", default=".tmp/ne_110m_admin_0_countries.geojson")
    parser.add_argument("--ne-countries-detail", default=".tmp/ne_10m_countries.gjson",
                        help="10m 国界，只用来补 110m 里缺失的港澳")
    parser.add_argument("--ne-admin1", nargs="*",
                        default=[".tmp/ne_10m_admin1.gjson", ".tmp/ne_50m_admin1.gjson"],
                        help="Natural Earth 一级行政区（取中文译名）")
    parser.add_argument("--admin1", default=".tmp/admin1CodesASCII.txt")
    parser.add_argument("--out-dir", default="climate_clock/data")
    args = parser.parse_args()

    admin1_map = load_admin1(args.admin1)
    admin1_zh = load_admin1_zh(args.ne_admin1)
    places = scan_cities(args.cities, admin1_map, admin1_zh)
    matched = attach_chinese_names(places, load_ne_places(args.ne_pop))
    countries, names = load_countries(args.ne_countries)
    detail = Path(args.ne_countries_detail)
    if detail.exists():
        # 110m 没有港澳要素，用 10m 补上；区域小，用两位小数保留海岸细节
        extra, extra_names = load_countries(detail, only_iso={"HK", "MO"}, precision=2)
        countries.extend(extra)
        names.update(extra_names)

    rank = {"PPLC": 0, "PPLA": 1, "PPLA2": 2, "PPLA3": 3, "PPLA4": 4, "PPL": 5}
    places.sort(key=lambda p: (rank.get(p["f"], 6), -p["o"], p["n"]))
    countries.sort(key=lambda c: c["iso"])

    out_dir = Path(args.out_dir)
    raw_places, gz_places = write_gzip(
        out_dir / "world_places.json.gz",
        {
            "meta": {
                "source": "GeoNames cities15000 + Natural Earth populated places",
                "license": "CC BY 4.0 / public domain",
                "generated": date.today().isoformat(),
                "count": len(places),
                "ne_matched": matched,
            },
            "places": places,
        },
    )
    raw_countries, gz_countries = write_gzip(
        out_dir / "world_countries.json.gz",
        {
            "meta": {
                "source": "Natural Earth 110m admin-0 countries",
                "license": "public domain",
                "generated": date.today().isoformat(),
                "count": len(countries),
            },
            "countries": countries,
            "names": names,
        },
    )

    with_admin1 = sum(1 for p in places if p["a1z"])
    print(f"境外城市点: {len(places)}（NE 简体译名覆盖 {matched}，一级行政区中文 {with_admin1}）")
    print(f"国家/地区: {len(countries)}")
    print(f"world_places.json.gz: {raw_places / 1024 / 1024:.2f} MB -> {gz_places / 1024:.0f} KB")
    print(f"world_countries.json.gz: {raw_countries / 1024 / 1024:.2f} MB -> {gz_countries / 1024:.0f} KB")


if __name__ == "__main__":
    main()
