"""matplotlib 图表（可选依赖）：双轴图与 Walter-Lieth 标准图。"""

import io
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from ..models import ClimateNormals
from ..walter import precip_to_tcoord

BLUE = "#4C9BE8"
DEEP_BLUE = "#1B4F8C"
RED = "#E45756"
WET_BG = "#E8F3FF"
DRY_BG = "#FFF2CC"
DARK = "#2D3748"

CJK_NAMES = ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC",
             "PingFang SC", "WenQuanYi Zen Hei", "Arial Unicode MS")
CJK_FILES = (
    Path(r"C:\Windows\Fonts\msyh.ttc"),
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path("/System/Library/Fonts/PingFang.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
)


def setup_chinese_font():
    """配置中文字体，返回字体名或 None。"""
    names = {font.name for font in font_manager.fontManager.ttflist}
    for name in CJK_NAMES:
        if name in names:
            plt.rcParams["font.sans-serif"] = [name] + list(plt.rcParams.get("font.sans-serif", []))
            plt.rcParams["axes.unicode_minus"] = False
            return name
    for path in CJK_FILES:
        if path.exists():
            try:
                font_manager.fontManager.addfont(str(path))
                name = font_manager.FontProperties(fname=str(path)).get_name()
                plt.rcParams["font.sans-serif"] = [name] + list(plt.rcParams.get("font.sans-serif", []))
                plt.rcParams["axes.unicode_minus"] = False
                return name
            except (OSError, RuntimeError):
                continue
    plt.rcParams["axes.unicode_minus"] = False
    return None


def _meta_line(normals: ClimateNormals, meta):
    parts = [normals.period]
    if meta.get("subtitle"):
        parts.append(str(meta["subtitle"]))
    if meta.get("elevation") is not None:
        parts.append(f"海拔 {meta['elevation']:.0f} m")
    return " · ".join(parts)


def _setup_axes(ax, x, normals):
    ax.set_xticks(x)
    ax.set_xticklabels([f"{m.month}月" for m in normals.months])


def plot_dual_axis(normals: ClimateNormals, title="城市气候图", meta=None):
    meta = meta or {}
    setup_chinese_font()
    x = list(range(1, 13))
    temps = [m.tmean for m in normals.months]
    precips = [m.precip for m in normals.months]

    fig, ax = plt.subplots(figsize=(10, 5.6), dpi=130)
    bars = ax.bar(x, precips, color=BLUE, width=0.62, label="降水 (mm)")
    ax.set_ylabel("降水量 (mm)", color=BLUE)
    ax.tick_params(axis="y", labelcolor=BLUE)
    ax.grid(axis="y", color="#E5E9F0", linewidth=0.8)
    ax.set_axisbelow(True)

    ax2 = ax.twinx()
    line, = ax2.plot(x, temps, color=RED, marker="o", linewidth=2.4, label="气温 (℃)")
    ax2.set_ylabel("气温 (℃)", color=RED)
    ax2.tick_params(axis="y", labelcolor=RED)

    _setup_axes(ax, x, normals)
    ax.set_title(f"{title}\n{_meta_line(normals, meta)}", fontsize=13)
    ax.legend([bars, line], ["降水 (mm)", "气温 (℃)"], loc="upper right", frameon=False)
    fig.tight_layout()
    return fig


def plot_walter_lieth(normals: ClimateNormals, title="城市气候图", meta=None):
    meta = meta or {}
    setup_chinese_font()
    x = list(range(1, 13))
    temps = [m.tmean for m in normals.months]
    precips = [m.precip for m in normals.months]

    valid = [t for t in temps if t is not None]
    coords = [precip_to_tcoord(p) for p in precips if p is not None]
    t_lo = int(min(valid + [0]) // 5 * 5) - 5
    t_hi = int(max(valid + coords + [30]) // 5 * 5) + 5
    if t_lo >= 0:
        t_lo = -5
    ticks = list(range(t_lo, t_hi + 1, 5))

    fig, ax = plt.subplots(figsize=(10, 5.6), dpi=130)
    ax.set_xlim(0.4, 12.6)
    ax.set_ylim(t_lo, t_hi)
    ax.set_yticks(ticks)

    for i, month in enumerate(normals.months, start=1):
        if month.tmean is None or month.precip is None:
            continue
        ax.axvspan(i - 0.5, i + 0.5, color=WET_BG if month.wet else DRY_BG, zorder=0)
        if month.tmean < 0:
            ax.bar(i, 1.0, bottom=t_lo + 0.3, color=DARK, width=0.9, zorder=4)

    for i, precip in enumerate(precips, start=1):
        coord = precip_to_tcoord(precip)
        if coord is None:
            continue
        ax.bar(i, coord - t_lo, bottom=t_lo, color=BLUE, width=0.58, alpha=0.88, zorder=2)
        if precip > 100:
            ax.bar(i, 4, bottom=coord - 4, color=DEEP_BLUE, width=0.58, zorder=3)

    ax.plot(x, temps, color=RED, marker="o", linewidth=2.6, zorder=5)
    ax.set_ylabel("气温 (℃)", color=RED)
    ax.tick_params(axis="y", labelcolor=RED)
    _setup_axes(ax, x, normals)
    ax.grid(axis="y", color="#D8DEE9", linewidth=0.7, alpha=0.7)
    ax.set_axisbelow(True)
    ax.set_title(f"{title}\n{_meta_line(normals, meta)}", fontsize=13)

    # 右轴按降水整值取刻度（0–100 每 20mm，100 以上每 50mm），避免压缩段标签拥挤
    right_ticks = []
    for precip_value in list(range(0, 101, 20)) + list(range(150, 1000, 50)):
        coord = precip_to_tcoord(precip_value)
        if t_lo - 0.01 <= coord <= t_hi + 0.01:
            right_ticks.append((coord, precip_value))

    ax_right = ax.twinx()
    ax_right.set_ylim(t_lo, t_hi)
    ax_right.set_yticks([coord for coord, _ in right_ticks])
    ax_right.set_yticklabels([str(value) for _, value in right_ticks])
    ax_right.set_ylabel("降水 (mm)", color=BLUE)
    ax_right.tick_params(axis="y", labelcolor=BLUE)

    ax.legend(
        handles=[
            Patch(facecolor=BLUE, label="降水"),
            Line2D([0], [0], color=RED, marker="o", linewidth=2.4, label="气温"),
            Patch(facecolor=WET_BG, edgecolor="#C9D8EA", label="湿润月 P≥2T"),
            Patch(facecolor=DRY_BG, edgecolor="#E6D3A3", label="干旱月 P<2T"),
        ],
        loc="upper right", frameon=False, fontsize=9,
    )
    fig.tight_layout()
    return fig


def fig_to_png(fig, dpi=180):
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", bbox_inches="tight", dpi=dpi)
    return buffer.getvalue()
