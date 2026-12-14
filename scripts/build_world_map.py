"""从 Natural Earth 110m 陆地边界生成内置世界地图数据（公有领域）。

用法：
    python scripts/build_world_map.py --out climate_clock/data/world_land_110m.json.gz
    python scripts/build_world_map.py --input .tmp/ne_110m_land.geojson --out ...

数据源：https://github.com/nvkelso/natural-earth-vector (ne_110m_land.geojson)
Natural Earth 数据为公有领域（public domain），可自由分发。
"""

import argparse
import gzip
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

SOURCE_URL = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
              "master/geojson/ne_110m_land.geojson")
PRECISION = 1          # 坐标保留 1 位小数（约 11 km），110m 数据足够
MIN_POINTS = 4


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "climate-clock/2.1"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))


def simplify_ring(ring, precision=PRECISION):
    """按精度取整并去掉相邻重复点。"""
    result = []
    for point in ring:
        lon = round(float(point[0]), precision)
        lat = round(float(point[1]), precision)
        if result and result[-1] == [lon, lat]:
            continue
        result.append([lon, lat])
    if len(result) > 1 and result[0] != result[-1]:
        result.append(list(result[0]))
    return result


def extract_rings(payload):
    rings = []
    for feature in payload.get("features") or []:
        geometry = feature.get("geometry") or {}
        kind = geometry.get("type")
        coordinates = geometry.get("coordinates") or []
        polygons = [coordinates] if kind == "Polygon" else coordinates
        for polygon in polygons:
            for ring in polygon:
                simplified = simplify_ring(ring)
                if len(simplified) >= MIN_POINTS:
                    rings.append(simplified)
    return rings


def main(argv=None):
    parser = argparse.ArgumentParser(description="生成内置世界地图数据")
    parser.add_argument("--url", default=SOURCE_URL, help="GeoJSON 地址")
    parser.add_argument("--input", help="本地 GeoJSON 文件（优先于 --url）")
    parser.add_argument("--out", default="climate_clock/data/world_land_110m.json.gz")
    args = parser.parse_args(argv)

    if args.input:
        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    else:
        print(f"下载 {args.url} …")
        payload = fetch(args.url)

    rings = extract_rings(payload)
    points = sum(len(ring) for ring in rings)
    output = {
        "meta": {
            "source": "Natural Earth 110m land (ne_110m_land.geojson)",
            "license": "public domain",
            "generated": date.today().isoformat(),
            "polygons": len(rings),
            "points": points,
            "precision": PRECISION,
        },
        "rings": rings,
    }

    data = json.dumps(output, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(data, 9))
    print(f"已写入 {path}：{len(rings)} 个环 / {points} 个点 / "
          f"{path.stat().st_size / 1024:.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
