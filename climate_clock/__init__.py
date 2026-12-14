"""climate-clock：城市气温降水气候图生成器。

核心能力零依赖：数据获取、缓存、聚合、SVG/HTML 输出与 CLI 只用标准库。
网页界面（streamlit）与 matplotlib 图表为可选依赖。
"""

__version__ = "2.13.0"

from .models import ClimateNormals, DailySeries, Location, MonthNormal, WalterMetrics

__all__ = [
    "__version__",
    "ClimateNormals",
    "DailySeries",
    "Location",
    "MonthNormal",
    "WalterMetrics",
]
