"""风向玫瑰图（零依赖 SVG）。

16 个扇区按“风的来向”绘制，扇区长度表示该方向的天数占比，
同一扇区内按风速分档堆叠上色。
"""

import html
import math

from ..wind import SPEED_LABELS, sector_label

FONT = "Microsoft YaHei, SimHei, Noto Sans CJK SC, sans-serif"
TEXT = "#2D3748"
MUTED = "#718096"
GRID = "#DDE3EC"
# 风速由低到高的 5 档配色
BIN_COLORS = ("#D7E8FA", "#A6C8EC", "#74A6DC", "#4A80C4", "#2A5A96")
MAIN_DIRS = ("北", "东北", "东", "东南", "南", "西南", "西", "西北")


def _esc(value):
    return html.escape("" if value is None else str(value))


def _polar(cx, cy, radius, angle):
    rad = math.radians(angle - 90.0)
    return cx + radius * math.cos(rad), cy + radius * math.sin(rad)


def _point(cx, cy, radius, angle):
    x, y = _polar(cx, cy, radius, angle)
    return f"{x:.2f},{y:.2f}"


def _segment(cx, cy, r0, r1, a0, a1):
    """环形扇区路径；r0=0 时退化为三角。"""
    large = 1 if a1 - a0 > 180 else 0
    if r0 <= 0.01:
        return (f"M{cx:.2f},{cy:.2f} L{_point(cx, cy, r1, a0)} "
                f"A{r1:.2f},{r1:.2f} 0 {large} 1 {_point(cx, cy, r1, a1)} Z")
    return (f"M{_point(cx, cy, r1, a0)} "
            f"A{r1:.2f},{r1:.2f} 0 {large} 1 {_point(cx, cy, r1, a1)} "
            f"L{_point(cx, cy, r0, a1)} "
            f"A{r0:.2f},{r0:.2f} 0 {large} 0 {_point(cx, cy, r0, a0)} Z")


def _ring_step(max_share):
    """让参考环保持 2–4 圈，避免只有一圈或挤在一起。"""
    percent = max_share * 100
    for step in (10, 5, 2):
        if percent / step >= 2:
            return step
    return 1


def render_windrose(stats, title="风向玫瑰图", width=560, height=400):
    """返回 SVG 字符串；stats 为 None 时返回空串。

    字号按「插满 16:9 幻灯片」定标：560×400 铺到 960×540 时放大约 1.35 倍，
    所以正文用 15 单位 ≈ 幻灯片上的 20 磅（PPT 20 号字）。
    """
    if stats is None or stats.total == 0:
        return ""

    cx, cy = 196.0, 208.0
    radius = 132.0
    max_share = stats.max_share() or 1.0
    step = _ring_step(max_share)
    wedge_width = 22.5 * 0.86  # 留 14% 间隙，扇区之间不粘连

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="{FONT}" role="img">',
        f"<title>{_esc(title)}</title>",
        f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>',
    ]

    # 频率参考环
    ring = step
    while ring * 0.01 <= max_share + 1e-9:
        r = radius * (ring * 0.01) / max_share
        parts.append(
            f'<circle cx="{cx}" cy="{cy}" r="{r:.2f}" fill="none" '
            f'stroke="{GRID}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{cx + 3:.1f}" y="{cy - r - 3:.1f}" font-size="14" '
            f'fill="{MUTED}">{ring}%</text>'
        )
        ring += step

    # 十字基线
    for angle in (0, 90, 180, 270):
        x2, y2 = _polar(cx, cy, radius, angle)
        parts.append(
            f'<line x1="{cx}" y1="{cy}" x2="{x2:.2f}" y2="{y2:.2f}" '
            f'stroke="{GRID}" stroke-width="1"/>'
        )

    # 扇区：按风速档从内到外堆叠
    for sector in range(len(stats.sectors)):
        if stats.sectors[sector] == 0:
            continue
        start = sector * 22.5 - wedge_width / 2
        end = start + wedge_width
        base = 0.0
        for index, count in enumerate(stats.speeds[sector]):
            if count == 0:
                continue
            r0 = radius * base / max_share
            base += count / stats.total
            r1 = radius * base / max_share
            parts.append(
                f'<path d="{_segment(cx, cy, r0, r1, start, end)}" '
                f'fill="{BIN_COLORS[min(index, len(BIN_COLORS) - 1)]}" '
                f'stroke="#FFFFFF" stroke-width="0.6">'
                f"<title>{_esc(sector_label(sector))}风 · "
                f"{SPEED_LABELS[index]} m/s · {count} 天</title></path>"
            )

    # 八个主方向标签
    for index, label in enumerate(MAIN_DIRS):
        x, y = _polar(cx, cy, radius + 18, index * 45)
        parts.append(
            f'<text x="{x:.1f}" y="{y + 5:.1f}" font-size="15" fill="{TEXT}" '
            f'text-anchor="middle">{_esc(label)}</text>'
        )

    # 中心：天数
    parts.append(f'<circle cx="{cx}" cy="{cy}" r="30" fill="#FFFFFF" '
                 f'stroke="{GRID}" stroke-width="1"/>')
    parts.append(f'<text x="{cx}" y="{cy - 2}" font-size="16" font-weight="700" '
                 f'fill="{TEXT}" text-anchor="middle">{stats.total}</text>')
    parts.append(f'<text x="{cx}" y="{cy + 13}" font-size="12" fill="{MUTED}" '
                 f'text-anchor="middle">天</text>')

    # 右侧图例与摘要
    legend_x = 372
    parts.append(f'<text x="{legend_x}" y="86" font-size="16" font-weight="700" '
                 f'fill="{TEXT}">风速分档 (m/s)</text>')
    for index, label in enumerate(SPEED_LABELS):
        y = 108 + index * 24
        parts.append(f'<rect x="{legend_x}" y="{y - 10}" width="14" height="14" '
                     f'rx="3" fill="{BIN_COLORS[min(index, len(BIN_COLORS) - 1)]}"/>')
        parts.append(f'<text x="{legend_x + 22}" y="{y + 1}" font-size="15" '
                     f'fill="{TEXT}">{_esc(label)}</text>')
    summary_y = 108 + len(SPEED_LABELS) * 24 + 28
    parts.append(f'<text x="{legend_x}" y="{summary_y}" font-size="15" fill="{TEXT}">'
                 f'平均风速 {stats.mean_speed if stats.mean_speed is not None else "—"} m/s</text>')
    parts.append(f'<text x="{legend_x}" y="{summary_y + 26}" font-size="15" fill="{TEXT}">'
                 f'主导风向 {_esc(stats.dominant_label)} '
                 f'({stats.share(stats.dominant_sector) * 100:.0f}%)</text>')
    parts.append(f'<text x="{legend_x}" y="{summary_y + 52}" font-size="13" fill="{MUTED}">'
                 f'扇区长度 = 出现天数占比</text>')
    parts.append(f'<text x="{legend_x}" y="{summary_y + 72}" font-size="13" fill="{MUTED}">'
                 f'方向为风的来向</text>')
    parts.append("</svg>")
    return "".join(parts)
