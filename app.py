"""Streamlit 入口（薄壳）。

运行：streamlit run app.py
依赖：pip install -r requirements.txt
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from climate_clock.webapp import main
except ModuleNotFoundError as exc:  # 缺依赖时给出明确指引
    if exc.name in ("streamlit", "pandas"):
        raise SystemExit(
            f"缺少 {exc.name}。请先安装依赖：pip install -r requirements.txt"
        ) from exc
    raise

main()
