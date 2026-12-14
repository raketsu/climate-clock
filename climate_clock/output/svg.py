"""纯 SVG 气候图渲染（零依赖）。

支持两种样式：
- normal：降水柱 + 气温折线，双轴；
- walter：Walter-Lieth 1℃:2mm 耦合刻度（>100mm 压缩），干湿月底色。
"""

import html
import math
from dataclasses import dataclass
from typing import Optional

from ..models import ClimateNormals
from ..walter import precip_to_tcoord, tcoord_to_precip

FONT = "Microsoft YaHei, SimHei, Noto Sans CJK SC, sans-serif"
BLUE = "#4C9BE8"

# 画布 960×540 与 16:9 幻灯片（13.33×7.5 英寸 = 960×540 磅）1:1 对应：
# 把这张图铺满整页时，1 个 SVG 单位 = 1 磅，于是 font-size="20" 就是 PPT 的
# 20 号字。改这些常量时必须同步改 rule.md §2.5 的字号表。
WIDTH_DEFAULT = 960
HEIGHT_DEFAULT = 540
FS_TITLE = 30
FS_SUBTITLE = 18
FS_TICK = 20        # 左右轴刻度数字
FS_AXIS = 20        # 轴标题「气温 ℃」「降水 mm」「月份」
FS_MONTH = 20       # 月份数字
FS_LEGEND = 18
FS_NOTE = 15
DEEP_BLUE = "#1B4F8C"
RED = "#E45756"
GRID = "#E5E9F0"
TEXT = "#2D3748"
MUTED = "#718096"
WET_BG = "#E8F3FF"
DRY_BG = "#FFF2CC"

# 坐标轴规则（改这里必须同步改 rule.md §4.7）：
# 1) **格数由降水决定**。降水刻度步长按阶梯取（1、2、5、10、20、50、100，之后按
#    100 递增），挑最小的那个使格数 ≤ MAX_P_GAPS，于是上限必为步长的整数倍。
#    最细到 1 mm、2 mm 是给极干地区留的（开罗峰值 5 mm，用 5 mm 步长只有 0/5/10,
#    半张图空着）。
# 2) **每条网格线左右各有一个数字**：右侧写降水 i×p_step，左侧写气温
#    t_lo + i×t_step，两轴刻度条数严格相等。
# 3) 气温步长受格数约束，从 5 起逐档往上试，直到「装得下极值」且「0 ℃ 正好
#    落在某条刻度上」；负温需要几格就往上扩几格，0 不会跑到图框外。
# 4) 气温与降水对不上时**以降水为准**（用户 2026-12-13 明确）。
P_STEPS = (1, 2, 5, 10, 20, 50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 1000)
MIN_P_GAPS = 3      # 至少 4 条网格线：2 段太粗，读数全靠猜
MAX_P_GAPS = 6      # 至多 7 条网格线（296 px 高，间距 42 px，20 号字不挤）

# 气温步长候选：全为 5 的倍数，刻度数字才落在 5、10、15 这类整数上。15 排在 10
# 之后：哈尔滨实测站 5 条网格线时，10 装不下 −17~23 ℃，15 正好给到 −30~30，
# 比步长 20 的 −20~60 少浪费 20 ℃ 的空档。
T_STEPS = (5, 10, 15, 20, 25, 30, 40, 50, 60, 80, 100, 150, 200)
MAX_T_GAPS = 7


@dataclass(frozen=True)
class Axis:
    """一张气候图的坐标范围。

    主图与实测站图要能逐格对比，必须拿**同一个** ``Axis`` 渲染；只要一方
    取值范围变大，两张都按新的算，否则两图刻度不同、上下并置就没法比。
    """

    t_lo: float
    t_hi: float
    t_step: float
    p_hi: Optional[float] = None    # 仅 normal 样式用；walter 由 1℃:2mm 换算
    p_step: Optional[float] = None  # 降水每格多少 mm

    @property
    def t_ticks(self) -> list[float]:
        gaps = max(1, int(round((self.t_hi - self.t_lo) / self.t_step)))
        return [self.t_lo + i * self.t_step for i in range(gaps + 1)]

    @property
    def p_ticks(self) -> list[float]:
        """与 ``t_ticks`` 一一对应的降水刻度（条数必然相同）。"""
        if not self.p_step:
            return []
        return [i * self.p_step for i in range(len(self.t_ticks))]


def _esc(value):
    return html.escape("" if value is None else str(value))


def _fmt(value, digits=1):
    return "—" if value is None else f"{value:.{digits}f}"


def _values(items):
    return [v for v in items if v is not None]


def _temp_axis(low, high):
    """Walter 用：把气温范围扩到「含 0 ℃、步长为 5 的整数倍」的整齐刻度上。

    刻度条数不受限制（Walter 的右轴本来就跟气温刻度绑定），只保证不超过
    ``MAX_T_GAPS`` 格。上界多给 0.5 ℃ 余量：免得最热那个月的圆点正好压在
    绘图区顶边上。
    """
    low = min(0.0, low)
    high = max(0.0, high)
    if high - low < 1e-9:
        high = low + 5.0
    for step in T_STEPS:
        lo = math.floor(low / step) * step
        hi = math.ceil((high + 0.5) / step) * step
        if hi <= lo:
            hi = lo + step
        if (hi - lo) / step <= MAX_T_GAPS:
            return float(lo), float(hi), float(step)
    step = float(T_STEPS[-1])
    return (float(math.floor(low / step) * step),
            float(math.ceil((high + 0.5) / step) * step), step)


def _temp_axis_fixed(gaps, low, high):
    """格数已由降水定死（``gaps`` 段），求气温步长与上下界。

    约束：0 ℃ 必须是某条刻度（0 = lo + k·step ⇒ lo = −k·step），且范围要装下
    [low, high]。负温需要几格就把 0 往上挪几格——0 以下只有 1 格时绝不会出现
    −20,−10,0 这种把 0 挤到中间、白扔半张图的轴。
    """
    gaps = max(1, int(gaps))
    low = min(0.0, low)
    high = max(0.0, high)
    for step in T_STEPS:
        k = 0 if low >= 0 else math.ceil(-low / step)
        if k >= gaps:
            continue
        if (gaps - k) * step >= high + 0.5:
            return -k * step, (gaps - k) * step, float(step)
    # 兜底：格数太少而温差极大，用最大步长并尽量贴住 0
    step = float(T_STEPS[-1])
    k = 0 if low >= 0 else math.ceil(-low / step)
    k = min(k, gaps - 1) if gaps > 1 else 0
    return -k * step, (gaps - k) * step, step


def _precip_axis(high):
    """按阶梯定降水轴：(上限, 每格 mm, 格数)。格数决定全图网格线条数。"""
    high = max(0.0, high)
    for step in P_STEPS:
        gaps = min(MAX_P_GAPS, max(MIN_P_GAPS, math.ceil(high / step)))
        if math.ceil(high / step) <= MAX_P_GAPS:
            return float(gaps * step), float(step), gaps
    step = float(P_STEPS[-1])
    gaps = min(MAX_P_GAPS, max(MIN_P_GAPS, math.ceil(high / step)))
    return float(gaps * step), step, gaps


def axis_bounds(normals: ClimateNormals, style="normal", share=()) -> Axis:
    """返回两轴的取值范围；``share`` 是另一张图的气候态（实测站对照）。

    两个数据源并置对比时，把两者的极值并在一起算一次，两张图共用同一个
    ``Axis``：刻度、网格、降水上限完全一致，谁的取值范围大都不再各画各的。

    normal 样式下**先定降水轴**（步长走台阶、格数 ≤ 5），气温再按同样的格数
    配步长，因此每条网格线左右都有数字。
    """
    sources = (normals,) + tuple(share)
    temps, precips = [], []
    for source in sources:
        temps += _values([m.tmean for m in source.months])
        precips += _values([m.precip for m in source.months])

    if style == "walter":
        # 轴范围需同时容纳气温与降水换算后的温度坐标，否则高降水柱会被裁剪
        coords = [precip_to_tcoord(p) for p in precips if p is not None]
        t_lo, t_hi, t_step = _temp_axis(min(temps + coords + [0.0]),
                                       max(temps + coords + [30.0]))
        return Axis(t_lo, t_hi, t_step, None, None)

    p_hi, p_step, p_gaps = _precip_axis(max(precips + [0.0]))
    t_lo, t_hi, t_step = _temp_axis_fixed(p_gaps, min(temps + [0.0]),
                                          max(temps + [0.0]))
    return Axis(t_lo, t_hi, t_step, p_hi, p_step)


def render_svg(normals: ClimateNormals, title="城市气候图", style="normal",
               meta=None, width=WIDTH_DEFAULT, height=HEIGHT_DEFAULT, axis=None):
    meta = meta or {}
    left, right, top, bottom = 96, 96, 148, 96
    plot_w = width - left - right
    plot_h = height - top - bottom
    plot_bottom = top + plot_h
    axis = axis or axis_bounds(normals, style)
    t_lo, t_hi = axis.t_lo, axis.t_hi
    p_hi = axis.p_hi if axis.p_hi is not None else 100.0

    def y_of_tcoord(value):
        return top + plot_h - (value - t_lo) / (t_hi - t_lo) * plot_h

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="{FONT}" role="img">',
        f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>',
        f'<text x="{width / 2:.0f}" y="40" text-anchor="middle" font-size="{FS_TITLE}" '
        f'font-weight="700" fill="{TEXT}">{_esc(title)}</text>',
    ]

    subtitle = " · ".join(
        part for part in (
            meta.get("period"),
            meta.get("subtitle"),
            f"海拔 {_fmt(meta['elevation'], 0)} m" if meta.get("elevation") is not None else None,
        ) if part
    )
    if subtitle:
        parts.append(
            f'<text x="{width / 2:.0f}" y="72" text-anchor="middle" font-size="{FS_SUBTITLE}" '
            f'fill="{MUTED}">{_esc(subtitle)}</text>'
        )

    # 网格与两侧刻度：一条网格线左右各标一个数字，两轴刻度条数严格相等
    # （normal：气温 i·step / 降水 i·p_step；walter：右轴 1℃:2mm 换算）。
    t_ticks = axis.t_ticks
    p_ticks = axis.p_ticks
    for index, tick in enumerate(t_ticks):
        y = y_of_tcoord(tick)
        parts.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{left + plot_w}" y2="{y:.1f}" '
            f'stroke="{GRID}" stroke-width="1"/>'
        )
        parts.append(
            f'<text x="{left - 12}" y="{y + 7:.1f}" text-anchor="end" font-size="{FS_TICK}" '
            f'fill="{TEXT}">{_fmt(tick, 0)}</text>'
        )
        if style == "walter":
            if tick < 0:
                continue  # 0 ℃ 以下没有降水，右轴留白
            p_value = tcoord_to_precip(tick)
        else:
            p_value = p_ticks[index] if index < len(p_ticks) else None
        if p_value is None:
            continue
        parts.append(
            f'<text x="{left + plot_w + 12}" y="{y + 7:.1f}" text-anchor="start" '
            f'font-size="{FS_TICK}" fill="{TEXT}">{_fmt(p_value, 0)}</text>'
        )

    # 轴标题抬到最顶刻度上方 33 px：20 号字行高约 23 px，贴太近会和刻度数字叠字
    parts.append(
        f'<text x="{left - 12}" y="{top - 26}" text-anchor="end" font-size="{FS_AXIS}" '
        f'fill="{MUTED}">气温 ℃</text>'
    )
    parts.append(
        f'<text x="{width - 10}" y="{top - 26}" text-anchor="end" '
        f'font-size="{FS_AXIS}" fill="{MUTED}">降水 mm</text>'
    )

    month_w = plot_w / 12.0
    bar_w = month_w * 0.56

    if style == "walter":
        for i, month in enumerate(normals.months):
            x = left + i * month_w
            fill = WET_BG if month.wet is True else DRY_BG if month.wet is False else "#FFFFFF"
            parts.append(
                f'<rect x="{x:.1f}" y="{top}" width="{month_w:.1f}" height="{plot_h}" fill="{fill}"/>'
            )
            if month.tmean is not None and month.tmean < 0:
                parts.append(
                    f'<rect x="{x + 2:.1f}" y="{top + plot_h - 6}" '
                    f'width="{month_w - 4:.1f}" height="5" fill="{TEXT}"/>'
                )

    # 降水柱
    for i, month in enumerate(normals.months):
        if month.precip is None:
            continue
        if style == "walter":
            y_top = y_of_tcoord(precip_to_tcoord(month.precip))
            y_base = y_of_tcoord(t_lo)
        else:
            y_top = top + plot_h - month.precip / p_hi * plot_h
            y_base = top + plot_h
        x = left + i * month_w + (month_w - bar_w) / 2
        parts.append(
            f'<rect x="{x:.1f}" y="{y_top:.1f}" width="{bar_w:.1f}" '
            f'height="{max(0.0, y_base - y_top):.1f}" fill="{BLUE}" opacity="0.86" rx="1"/>'
        )
        if style == "walter" and month.precip > 100:
            parts.append(
                f'<rect x="{x:.1f}" y="{y_top:.1f}" width="{bar_w:.1f}" height="14" '
                f'fill="{DEEP_BLUE}" opacity="0.92" rx="1"/>'
            )

    # 气温折线
    points = []
    for i, month in enumerate(normals.months):
        if month.tmean is None:
            continue
        points.append((left + i * month_w + month_w / 2, y_of_tcoord(month.tmean)))
    if points:
        parts.append(
            '<polyline points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in points) +
            f'" fill="none" stroke="{RED}" stroke-width="2.8" stroke-linejoin="round"/>'
        )
        for x, y in points:
            parts.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="#FFFFFF" '
                f'stroke="{RED}" stroke-width="2.2"/>'
            )

    for i in range(12):
        x = left + i * month_w + month_w / 2
        parts.append(
            f'<text x="{x:.1f}" y="{plot_bottom + 34}" text-anchor="middle" '
            f'font-size="{FS_MONTH}" fill="{TEXT}">{i + 1}</text>'
        )
    parts.append(
        f'<text x="{left + plot_w / 2:.0f}" y="{plot_bottom + 60}" text-anchor="middle" '
        f'font-size="{FS_AXIS}" fill="{MUTED}">月份</text>'
    )

    # 图例：放在绘图区**上方**的独立横带里（字号变大后画在图内会压住柱子）
    legend = [("降水 mm", BLUE, "bar"), ("气温 ℃", RED, "line")]
    if style == "walter":
        legend += [("湿润月 P≥2T", WET_BG, "box"), ("干旱月 P<2T", DRY_BG, "box")]
    columns = max(1, int((plot_w - 24) // 180))
    for index, (label, color, kind) in enumerate(legend):
        row, col = divmod(index, columns)
        lx = left + 12 + col * 180
        ly = 106 + row * 26
        if kind == "bar":
            parts.append(f'<rect x="{lx}" y="{ly - 13}" width="20" height="12" fill="{color}" rx="1"/>')
        elif kind == "line":
            parts.append(f'<line x1="{lx}" y1="{ly - 7}" x2="{lx + 20}" y2="{ly - 7}" stroke="{color}" stroke-width="3.4"/>')
        else:
            parts.append(f'<rect x="{lx}" y="{ly - 13}" width="20" height="12" fill="{color}" stroke="{GRID}"/>')
        parts.append(f'<text x="{lx + 26}" y="{ly}" font-size="{FS_LEGEND}" fill="{TEXT}">{_esc(label)}</text>')

    if style == "walter":
        parts.append(
            f'<text x="{width - 12}" y="{height - 10}" text-anchor="end" font-size="{FS_NOTE}" '
            f'fill="{MUTED}">刻度 1℃:2mm（&gt;100mm 压缩）· Gaussen P&lt;2T 判干旱月</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts)
