"""输出层：SVG / HTML 报告 / matplotlib 图表。"""

from .html import build_report
from .svg import render_svg

__all__ = ["render_svg", "build_report"]
