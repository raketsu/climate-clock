"""离线世界地图（等距圆柱投影 + 纯 JS 缩放）。

陆地轮廓来自内置的 Natural Earth 110m 数据（公有领域），
不依赖任何在线瓦片，因此报告可以完全离线打开。
"""

import gzip
import html
import json
from functools import lru_cache
from importlib import resources

FONT = "Microsoft YaHei, SimHei, Noto Sans CJK SC, sans-serif"

WIDTH = 720
VIEW_Y, VIEW_H = 8, 344        # 裁掉极区，避免等距圆柱的极端拉伸
SCALE = 2.0                    # 每度 2 px
LAT_LIMIT = 86.0

OCEAN = "#EAF2FB"
LAND = "#D9E2EC"
BORDER = "#B7C3D1"
GRAT = "#D3DEEA"
TEXT = "#2D3748"
MUTED = "#718096"
QUERY_COLOR = "#4C9BE8"
DATA_COLOR = "#E45756"

_RESOURCE = "data/world_land_110m.json.gz"


@lru_cache(maxsize=1)
def _rings():
    raw = resources.files("climate_clock").joinpath(_RESOURCE).read_bytes()
    payload = json.loads(gzip.decompress(raw).decode("utf-8"))
    return payload["rings"]


@lru_cache(maxsize=1)
def _land_path():
    parts = []
    for ring in _rings():
        points = []
        for lon, lat in ring:
            x = (lon + 180.0) * SCALE
            y = (90.0 - max(-LAT_LIMIT, min(LAT_LIMIT, lat))) * SCALE
            points.append(f"{x:.1f},{y:.1f}")
        if len(points) < 3:
            continue
        parts.append("M" + "L".join(points) + "Z")
    return "".join(parts)


def available():
    try:
        _rings()
        return True
    except (OSError, ValueError, KeyError):
        return False


def project(latitude, longitude):
    """经纬度 -> SVG 坐标（等距圆柱）。"""
    x = (longitude + 180.0) * SCALE
    y = (90.0 - max(-LAT_LIMIT, min(LAT_LIMIT, latitude))) * SCALE
    return x, y


def _esc(value):
    return html.escape("" if value is None else str(value))


def _graticule():
    parts = []
    for lon in range(-180, 181, 30):
        x = (lon + 180.0) * SCALE
        parts.append(f'<line x1="{x:.0f}" y1="{VIEW_Y}" x2="{x:.0f}" '
                     f'y2="{VIEW_Y + VIEW_H}" stroke="{GRAT}" stroke-width="0.6"/>')
    for lat in range(-60, 61, 30):
        _, y = project(lat, 0)
        dash = ' stroke-dasharray="4 4"' if lat == 0 else ""
        parts.append(f'<line x1="0" y1="{y:.0f}" x2="{WIDTH}" y2="{y:.0f}" '
                     f'stroke="{GRAT}" stroke-width="0.6"{dash}/>')
    return "".join(parts)


def _label(text, x, y, color=None, size=15):
    """贴着图上的文字：靠近右边界时改到点的左边，避免被画布裁掉。"""
    if not text:
        return ""
    anchor, dx = ("end", -7.0) if x > WIDTH - 170 else ("start", 7.0)
    return (
        f'<text x="{x + dx:.1f}" y="{y:.1f}" text-anchor="{anchor}" '
        f'font-size="{size}" fill="{color or TEXT}" '
        f'stroke="#FFFFFF" stroke-width="3" paint-order="stroke" '
        f'data-fs="{size}">{_esc(text)}</text>'
    )


def _marker_layer(query_lat, query_lon, data_lat, data_lon, data_label, distance_text):
    qx, qy = project(query_lat, query_lon)
    dx, dy = project(data_lat, data_lon)
    same = abs(qx - dx) < 1.2 and abs(qy - dy) < 1.2

    if same:
        # 世界尺度下两点几乎重合：画一个“蓝圈套红点”，把距离写进标签
        label = " · ".join(part for part in (data_label, distance_text) if part)
        return (
            f'<circle cx="{qx:.1f}" cy="{qy:.1f}" r="3.6" fill="{DATA_COLOR}" '
            f'stroke="{QUERY_COLOR}" stroke-width="1.8" data-r="3.6" data-sw="1.8">'
            f"<title>查询点与数据点 {query_lat:.4f}, {query_lon:.4f}</title></circle>"
            + _label(label, qx, qy + 4)
        )

    parts = [
        f'<line x1="{qx:.1f}" y1="{qy:.1f}" x2="{dx:.1f}" y2="{dy:.1f}" '
        f'stroke="{DATA_COLOR}" stroke-width="1" stroke-dasharray="3 3" data-sw="1"/>',
        # 查询点：空心蓝圈
        f'<circle cx="{qx:.1f}" cy="{qy:.1f}" r="5" fill="none" '
        f'stroke="{QUERY_COLOR}" stroke-width="2" data-r="5" data-sw="2">'
        f"<title>查询点 {query_lat:.4f}, {query_lon:.4f}</title></circle>",
        # 数据点：实心红点
        f'<circle cx="{dx:.1f}" cy="{dy:.1f}" r="3.4" fill="{DATA_COLOR}" '
        f'stroke="#FFFFFF" stroke-width="1" data-r="3.4" data-sw="1">'
        f"<title>数据点 {data_lat:.4f}, {data_lon:.4f}</title></circle>",
        _label(data_label, dx, dy - 10),
    ]
    if distance_text:
        mid_x, mid_y = (qx + dx) / 2, (qy + dy) / 2
        parts.append(_label(distance_text, mid_x, mid_y - 4, DATA_COLOR, 14))
    parts.append(_label("查询点", qx, qy + 14, QUERY_COLOR, 14))
    return "".join(parts)


_SCRIPT = """
(function(){
  var root = document.getElementById('cc-map');
  if (!root) return;
  var svg = root.querySelector('svg');
  if (!svg) return;
  var INIT = {x: %(vx)s, y: %(vy)s, w: %(vw)s, h: %(vh)s};
  var cur = {x: INIT.x, y: INIT.y, w: INIT.w, h: INIT.h};
  var MIN_W = INIT.w / 24;

  function apply() {
    svg.setAttribute('viewBox', cur.x.toFixed(2) + ' ' + cur.y.toFixed(2) + ' ' +
                                cur.w.toFixed(2) + ' ' + cur.h.toFixed(2));
    var k = cur.w / INIT.w;
    root.querySelectorAll('[data-r]').forEach(function(el){
      el.setAttribute('r', (parseFloat(el.dataset.r) * k).toFixed(2));
    });
    root.querySelectorAll('[data-sw]').forEach(function(el){
      el.setAttribute('stroke-width', (parseFloat(el.dataset.sw) * k).toFixed(2));
    });
    root.querySelectorAll('[data-fs]').forEach(function(el){
      el.setAttribute('font-size', (parseFloat(el.dataset.fs) * k).toFixed(2));
    });
  }

  function clamp() {
    cur.w = Math.min(INIT.w, Math.max(MIN_W, cur.w));
    cur.h = cur.w * INIT.h / INIT.w;
    cur.x = Math.min(INIT.x + INIT.w - cur.w, Math.max(INIT.x, cur.x));
    cur.y = Math.min(INIT.y + INIT.h - cur.h, Math.max(INIT.y, cur.y));
  }

  function zoomAt(factor, fx, fy) {
    var w = Math.min(INIT.w, Math.max(MIN_W, cur.w * factor));
    cur.x += (cur.w - w) * fx;
    cur.y += (cur.h - w * INIT.h / INIT.w) * fy;
    cur.w = w;
    clamp();
    apply();
  }

  svg.addEventListener('wheel', function(event){
    event.preventDefault();
    var rect = svg.getBoundingClientRect();
    var fx = (event.clientX - rect.left) / rect.width;
    var fy = (event.clientY - rect.top) / rect.height;
    zoomAt(event.deltaY < 0 ? 0.82 : 1.22, fx, fy);
  }, {passive: false});

  var dragging = false, last = null;
  svg.addEventListener('mousedown', function(event){
    dragging = true; last = {x: event.clientX, y: event.clientY};
    svg.style.cursor = 'grabbing';
  });
  window.addEventListener('mouseup', function(){
    dragging = false; last = null; svg.style.cursor = 'grab';
  });
  svg.addEventListener('mousemove', function(event){
    if (!dragging || !last) return;
    var rect = svg.getBoundingClientRect();
    var sx = cur.w / rect.width, sy = cur.h / rect.height;
    cur.x -= (event.clientX - last.x) * sx;
    cur.y -= (event.clientY - last.y) * sy;
    last = {x: event.clientX, y: event.clientY};
    clamp();
    apply();
  });
  svg.addEventListener('dblclick', function(){ reset(); });

  function reset(){ cur = {x: INIT.x, y: INIT.y, w: INIT.w, h: INIT.h}; apply(); }

  var zin = root.querySelector('[data-zoom="in"]');
  var zout = root.querySelector('[data-zoom="out"]');
  var zreset = root.querySelector('[data-zoom="reset"]');
  if (zin) zin.addEventListener('click', function(){ zoomAt(0.7, 0.5, 0.5); });
  if (zout) zout.addEventListener('click', function(){ zoomAt(1.4, 0.5, 0.5); });
  if (zreset) zreset.addEventListener('click', function(){ reset(); });
  svg.style.cursor = 'grab';
  apply();
})();
""" % {"vx": 0, "vy": VIEW_Y, "vw": WIDTH, "vh": VIEW_H}


def render_map(query_lat, query_lon, data_lat, data_lon, data_label="",
               distance_text="", title="位置示意"):
    """返回可缩放世界地图的 HTML 片段（自带脚本），数据文件缺失时返回空串。"""
    if not available():
        return ""

    markers = _marker_layer(query_lat, query_lon, data_lat, data_lon,
                            data_label, distance_text)
    return (
        '<div id="cc-map" class="map-wrap">'
        "<style>#cc-map svg{display:block;width:100%;height:auto}"
        "#cc-map .map-ctrl{position:absolute;right:10px;bottom:10px;display:flex;gap:6px}"
        "#cc-map .map-ctrl button{margin:0;padding:0;width:30px;height:30px;line-height:1;"
        "font-size:15px;color:#2D3748;background:#fff;border:1px solid #DDE3EC;"
        "border-radius:8px;box-shadow:0 1px 4px rgba(0,0,0,.08);cursor:pointer}</style>"
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 {VIEW_Y} {WIDTH} {VIEW_H}" '
        f'width="100%" font-family="{FONT}" role="img" '
        f'preserveAspectRatio="xMidYMid meet">'
        f"<title>{_esc(title)}</title>"
        f'<rect x="0" y="{VIEW_Y}" width="{WIDTH}" height="{VIEW_H}" fill="{OCEAN}"/>'
        f"{_graticule()}"
        f'<path d="{_land_path()}" fill="{LAND}" stroke="{BORDER}" '
        f'stroke-width="0.5" fill-rule="evenodd"/>'
        f"{markers}"
        "</svg>"
        '<div class="map-ctrl">'
        '<button type="button" data-zoom="in" title="放大">＋</button>'
        '<button type="button" data-zoom="out" title="缩小">－</button>'
        '<button type="button" data-zoom="reset" title="复位">⌂</button>'
        "</div>"
        f"<script>{_SCRIPT}</script>"
        "</div>"
    )
