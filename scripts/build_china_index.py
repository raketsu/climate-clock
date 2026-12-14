"""从 GeoNames 中国数据构建本地中文地名索引。

用法：
    python scripts/build_china_index.py \
        --cn-zip .tmp/CN.zip \
        --admin2 .tmp/admin2Codes.txt \
        --out climate_clock/data/china_places.json.gz

数据来源：https://download.geonames.org/export/dump/CN.zip（CC BY 4.0）
索引只保留行政驻地（PPLA*）以及有人口或带“镇/乡/街道”别名的居民点；
另外单独输出县级行政区（ADM3）中心点表，用于给任意坐标补上“县/区”这一级。
"""

import argparse
import gzip
import json
import re
import zipfile
from datetime import date
from pathlib import Path

CJK = re.compile(r"[\u4e00-\u9fff]")
KANA = re.compile(r"[\u3040-\u30ff]")  # 日文假名别名（如“ウルムチ市”）不参与命名

PROVINCES = {
    "01": "安徽", "02": "浙江", "03": "江西", "04": "江苏", "05": "吉林",
    "06": "青海", "07": "福建", "08": "黑龙江", "09": "河南", "10": "河北",
    "11": "湖南", "12": "湖北", "13": "新疆", "14": "西藏", "15": "甘肃",
    "16": "广西", "18": "贵州", "19": "辽宁", "20": "内蒙古", "21": "宁夏",
    "22": "北京", "23": "上海", "24": "山西", "25": "山东", "26": "陕西",
    "28": "天津", "29": "云南", "30": "广东", "31": "海南", "32": "四川",
    "33": "重庆",
}

ADMIN_FEATURES = {"PPLC", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLA5"}
ADMIN_WORDS = ("镇", "乡", "街道")
COUNTY_WORDS = ("县", "区", "市", "旗", "盟", "州")
# 直辖市没有地级市一级，GeoNames 给的 admin2 编码是城区，直接舍弃
MUNICIPALITIES = {"北京", "上海", "天津", "重庆"}


def has_cjk(text):
    return bool(CJK.search(text or ""))


def cjk_aliases(name, alternates):
    aliases = []
    if has_cjk(name) and not KANA.search(name):
        aliases.append(name.strip())
    for item in (alternates or "").split(","):
        item = item.strip()
        if item and has_cjk(item) and not KANA.search(item):
            aliases.append(item)
    cleaned = []
    for alias in aliases:
        if 2 <= len(alias) <= 12 and alias not in cleaned:
            cleaned.append(alias)
    return cleaned


def load_admin2(path):
    mapping = {}
    text = Path(path).read_text(encoding="utf-8", errors="ignore")
    for line in text.splitlines():
        cols = line.split("\t")
        if len(cols) < 2 or not cols[0].startswith("CN."):
            continue
        parts = cols[0].split(".")
        if len(parts) >= 3:
            mapping[(parts[1], parts[2])] = cols[1].strip()
    return mapping


def pick_name(aliases, preferred_words=()):
    for word in preferred_words:
        candidates = [alias for alias in aliases if alias.endswith(word) and len(alias) > len(word)]
        if candidates:
            return min(candidates, key=len)
    return min(aliases, key=len)


def pick_place_name(feature, aliases):
    """按行政级别挑名字：市级去掉“市”后缀，县级保留“县/区”。"""
    if feature in {"PPLC", "PPLA", "PPLA2"}:
        name = pick_name(aliases, preferred_words=("市", "州", "盟", "地区"))
        return name[:-1] if name.endswith("市") and len(name) > 2 else name
    if feature == "PPLA3":
        return pick_name(aliases, preferred_words=("县", "区", "市", "旗", "州"))
    return min(aliases, key=len)


def scan(cn_zip, admin2_en):
    """两遍扫描：先建 admin2 中文名与县级表，再收集目标地点。"""
    admin2_zh = {}
    admin2_fallback = {}
    adm2_direct = {}
    county_rows = {}

    with zipfile.ZipFile(cn_zip) as archive, archive.open("CN.txt") as handle:
        for raw in handle:
            cols = raw.decode("utf-8").rstrip("\n").split("\t")
            if len(cols) < 15:
                continue
            feature = cols[7]
            if cols[6] == "A" and feature == "ADM2":
                # 地级行政区本体记录，中文名最可靠（如“乌鲁木齐市”）
                aliases = cjk_aliases(cols[1], cols[3])
                if aliases:
                    adm2_direct.setdefault(
                        (cols[10], cols[11]),
                        pick_name(aliases, preferred_words=("市", "州", "盟", "地区")),
                    )
                continue
            if cols[6] == "A" and feature == "ADM3":
                # 县级行政区（县/区/县级市/旗）：单独留一张中心点表
                aliases = cjk_aliases(cols[1], cols[3])
                if aliases:
                    key = (cols[10], cols[11], cols[12])
                    county_rows.setdefault(
                        key,
                        {
                            "n": pick_name(aliases, preferred_words=COUNTY_WORDS),
                            "y": round(float(cols[4]), 5),
                            "x": round(float(cols[5]), 5),
                        },
                    )
                continue
            if cols[6] != "P":
                continue
            if feature not in {"PPLA2", "PPLA3"}:
                continue
            aliases = cjk_aliases(cols[1], cols[3])
            if not aliases:
                continue
            key = (cols[10], cols[11])
            name = pick_name(aliases, preferred_words=("市", "州", "盟", "地区"))
            # PPLA2 是地级驻地，优先采用；PPLA3 仅作兜底，避免乡镇名覆盖市名
            target = admin2_zh if feature == "PPLA2" else admin2_fallback
            target.setdefault(key, name)

    for key, name in admin2_fallback.items():
        admin2_zh.setdefault(key, name)
    for key, name in adm2_direct.items():  # ADM2 本体优先，覆盖 PPLA2 推出的名字
        admin2_zh[key] = name

    counties = []
    seen_county = set()
    for (admin1_code, admin2_code, _admin3), row in county_rows.items():
        name = row["n"]
        dedupe = (name, round(row["y"], 2), round(row["x"], 2))
        if dedupe in seen_county:
            continue
        seen_county.add(dedupe)
        prefecture = admin2_zh.get((admin1_code, admin2_code), "")
        if prefecture and (not has_cjk(prefecture)
                           or prefecture == name
                           or name.startswith(prefecture)
                           or prefecture.startswith(name)):
            prefecture = ""
        province = PROVINCES.get(admin1_code, "")
        if province in MUNICIPALITIES:
            prefecture = ""
        counties.append(
            {
                "n": name,
                "y": row["y"],
                "x": row["x"],
                "c": prefecture,
                "p": province,
            }
        )

    places = []
    seen = set()

    with zipfile.ZipFile(cn_zip) as archive, archive.open("CN.txt") as handle:
        for raw in handle:
            cols = raw.decode("utf-8").rstrip("\n").split("\t")
            if len(cols) < 15 or cols[6] != "P":
                continue
            feature = cols[7]
            try:
                population = int(cols[14] or 0)
            except ValueError:
                population = 0
            aliases = cjk_aliases(cols[1], cols[3])
            if not aliases:
                continue

            if feature in ADMIN_FEATURES:
                keep = True
            elif feature == "PPL":
                keep = population > 0 or any(w in alias for alias in aliases for w in ADMIN_WORDS)
            else:
                keep = False
            if not keep:
                continue

            name = pick_place_name(feature, aliases)
            latitude = round(float(cols[4]), 5)
            longitude = round(float(cols[5]), 5)
            admin1 = PROVINCES.get(cols[10], "")
            admin2 = admin2_zh.get((cols[10], cols[11])) or admin2_en.get((cols[10], cols[11]), "")
            if feature in {"PPLC", "PPLA"} or admin1 in MUNICIPALITIES:
                # 直辖市/省会不再显示下级区县，避免“杭州 / 建德市”这类错位
                admin2 = ""
            if admin2 and (not has_cjk(admin2) or admin2 in aliases):
                # 无中文名或与自身重名（如“台州 / 台州市”）时不重复显示
                admin2 = ""

            dedupe = (name, round(latitude, 3), round(longitude, 3))
            if dedupe in seen:
                continue
            seen.add(dedupe)

            places.append(
                {
                    "n": name,
                    "a": aliases[:8],
                    "y": latitude,
                    "x": longitude,
                    "p": admin1,
                    "c": admin2,
                    "f": feature,
                    "o": population,
                }
            )

    return places, counties


def main():
    parser = argparse.ArgumentParser(description="构建中国中文地名索引（GeoNames）")
    parser.add_argument("--cn-zip", required=True, help="GeoNames CN.zip 路径")
    parser.add_argument("--admin2", required=True, help="GeoNames admin2Codes.txt 路径")
    parser.add_argument("--out", default="climate_clock/data/china_places.json.gz")
    parser.add_argument("--limit", type=int, default=30000, help="最多保留地点数")
    args = parser.parse_args()

    admin2_en = load_admin2(args.admin2)
    places, counties = scan(args.cn_zip, admin2_en)

    # 行政级别优先、人口次之，截断到 limit
    rank = {"PPLC": 0, "PPLA": 1, "PPLA2": 2, "PPLA3": 3, "PPLA4": 4, "PPLA5": 5, "PPL": 6}
    places.sort(key=lambda p: (rank.get(p["f"], 9), -p["o"], p["n"]))
    places = places[: args.limit]
    counties.sort(key=lambda c: (c["p"], c["c"], c["n"]))

    payload = {
        "meta": {
            "source": "GeoNames CN dump",
            "license": "CC BY 4.0",
            "generated": date.today().isoformat(),
            "count": len(places),
            "county_count": len(counties),
        },
        "places": places,
        "counties": counties,
    }

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with gzip.open(out, "wb", compresslevel=9) as handle:
        handle.write(raw)

    print(f"地点数: {len(places)}")
    print(f"县级行政区数: {len(counties)}")
    print(f"原始 JSON: {len(raw) / 1024 / 1024:.2f} MB")
    print(f"压缩索引: {out} ({out.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
