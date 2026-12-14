"""生成实测站索引：GHCN-Daily 站点清单 -> climate_clock/data/ghcn_stations.json.gz

只保留同时具备 TMAX / TMIN / PRCP 三个要素、且近年仍有观测的站点，
供“最近实测站”查询使用。原始文件较大（合计约 48 MB），只在重建时需要。

用法::

    python scripts/build_station_index.py [--stations PATH] [--inventory PATH]
"""

import argparse
import gzip
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from climate_clock import world_index  # noqa: E402

STATIONS_URL = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-stations.txt"
INVENTORY_URL = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-inventory.txt"
COUNTRIES_URL = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/ghcnd-countries.txt"
OUT_PATH = ROOT / "climate_clock/data/ghcn_stations.json.gz"
CACHE_DIR = ROOT / ".tmp"

ELEMENTS = ("TMAX", "TMIN", "PRCP")
# 索引保留条件：近十年仍在观测，且三个要素合起来至少跨 5 年
MIN_LAST_YEAR = 2015
MIN_SPAN = 5


def _download(url, path):
    if path.exists() and path.stat().st_size > 1_000_000:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    print(f"下载 {url}")
    with urllib.request.urlopen(url, timeout=180) as resp:
        data = resp.read()
    path.write_bytes(data)
    return path


def parse_stations(path):
    """固定宽度格式：ID 1-11, LAT 12-20, LON 21-30, ELEV 31-37, NAME 41-71。"""
    stations = {}
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if len(line) < 71:
                continue
            sid = line[0:11].strip()
            try:
                lat = float(line[12:20])
                lon = float(line[21:30])
            except ValueError:
                continue
            try:
                elev = float(line[31:37])
            except ValueError:
                elev = None
            name = line[41:71].strip()
            stations[sid] = (lat, lon, elev, name)
    return stations


def parse_inventory(path):
    """ID 1-11, LAT, LON, ELEMENT 31-35, FIRST 36-40, LAST 41-45。"""
    inventory = {}
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if len(line) < 45:
                continue
            sid = line[0:11].strip()
            element = line[31:35].strip()
            if element not in ELEMENTS:
                continue
            try:
                first = int(line[36:40])
                last = int(line[41:45])
            except ValueError:
                continue
            slots = inventory.setdefault(sid, {})
            old = slots.get(element)
            if old is None:
                slots[element] = [first, last]
            else:
                old[0] = min(old[0], first)
                old[1] = max(old[1], last)
    return inventory


def clean_name(name):
    """去掉 “, CH” 这类国别后缀，全大写英文名转词首大写。"""
    name = name.strip()
    if "," in name:
        head, _, tail = name.rpartition(",")
        if len(tail.strip()) <= 3 and head.strip():
            name = head.strip()
    if name.isascii() and name.isupper():
        name = name.title()
    return name or "Unknown"


def parse_countries(path):
    """ghcnd-countries.txt：前两位是 FIPS 代码，其后是英文国名。"""
    table = {}
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            code = line[:2].strip()
            name = line[3:].strip()
            if len(code) == 2 and name:
                table[code] = name
    return table


_ALIASES = {
    "united states": "US",
    "russia": "RU",
    "china": "CN",
    "korea, south": "KR",
    "korea, north": "KP",
    "burma": "MM",
    "czech republic": "CZ",
    "ivory coast": "CI",
    "cape verde": "CV",
    "swaziland": "SZ",
    "macedonia": "MK",
    "vatican city": "VA",
    "east timor": "TL",
}


def _norm(text):
    """国名归一：小写、去标点、压缩空格。"""
    text = (text or "").casefold().replace("&", " and ")
    text = "".join(ch if ch.isalnum() or ch == " " else " " for ch in text)
    return " ".join(text.split())


def country_resolver(fips_names):
    """FIPS 代码 -> (ISO2, (中文名, 英文名))；优先用 Natural Earth 的中英文名。"""
    payload = world_index._country_payload()
    by_english = {_norm(row["e"]): row["iso"] for row in payload["countries"]}
    names = payload["names"]

    def resolve(code):
        english = fips_names.get(code) or ""
        iso = _ALIASES.get(_norm(english)) or by_english.get(_norm(english))
        if iso:
            info = names.get(iso) or {}
            return iso, (info.get("z") or english, info.get("e") or english)
        return code, (english or code, english or code)

    return resolve


def build(stations_path, inventory_path, countries_path):
    stations = parse_stations(stations_path)
    inventory = parse_inventory(inventory_path)
    fips_names = parse_countries(countries_path)
    print(f"站点 {len(stations)} 个，含要素记录 {len(inventory)} 个，"
          f"国别代码 {len(fips_names)} 个")
    resolve = country_resolver(fips_names)

    countries = {}   # iso -> index
    country_rows = []
    rows = []
    for sid, elements in inventory.items():
        if any(name not in elements for name in ELEMENTS):
            continue
        meta = stations.get(sid)
        if meta is None:
            continue
        lat, lon, elev, name = meta
        first = max(elements[e][0] for e in ELEMENTS)
        last = min(elements[e][1] for e in ELEMENTS)
        if last < MIN_LAST_YEAR or first > last - MIN_SPAN:
            continue

        iso, label = resolve(sid[:2])
        if iso not in countries:
            countries[iso] = len(country_rows)
            country_rows.append([label[0], label[1]])
        rows.append([
            sid,
            clean_name(name),
            round(lat, 4),
            round(lon, 4),
            None if elev is None else round(elev, 1),
            countries[iso],
            first,
            last,
        ])

    rows.sort(key=lambda r: r[0])
    payload = {"version": 1, "countries": country_rows, "stations": rows}
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT_PATH, "wt", encoding="utf-8", compresslevel=9) as handle:
        json.dump(payload, handle, ensure_ascii=False, separators=(",", ":"))
    size = OUT_PATH.stat().st_size / 1024
    print(f"写入 {OUT_PATH.relative_to(ROOT)}：{len(rows)} 站 / "
          f"{len(country_rows)} 国 / {size:.0f} KB")
    return payload


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stations", default=str(CACHE_DIR / "ghcnd-stations.txt"))
    parser.add_argument("--inventory", default=str(CACHE_DIR / "ghcnd-inventory.txt"))
    parser.add_argument("--countries", default=str(CACHE_DIR / "ghcnd-countries.txt"))
    args = parser.parse_args()
    stations = Path(args.stations)
    inventory = Path(args.inventory)
    countries = Path(args.countries)
    if not stations.exists():
        stations = _download(STATIONS_URL, stations)
    if not inventory.exists():
        inventory = _download(INVENTORY_URL, inventory)
    if not countries.exists():
        countries = _download(COUNTRIES_URL, countries)
    build(stations, inventory, countries)


if __name__ == "__main__":
    main()
