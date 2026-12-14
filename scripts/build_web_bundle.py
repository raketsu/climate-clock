"""把 climate_clock 打包成浏览器可加载的 zip（供 Pyodide 解包到虚拟文件系统）。

只收 .py 源码、data/*.json.gz 与 templates/*.html，跳过 __pycache__ 与构建产物。
输出：web/pkg/climate_clock.zip

用法：
    python scripts/build_web_bundle.py
"""

import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "climate_clock"
OUT = ROOT / "web" / "pkg" / "climate_clock.zip"

INCLUDE_SUFFIXES = {".py", ".gz", ".html", ".json"}
SKIP_DIRS = {"__pycache__"}
FIXED_TIME = (2026, 1, 1, 0, 0, 0)


def iter_files():
    for path in sorted(PACKAGE.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix == ".pyc" or path.suffix not in INCLUDE_SUFFIXES:
            continue
        yield path


def main():
    if not PACKAGE.is_dir():
        raise SystemExit(f"找不到包目录：{PACKAGE}")
    OUT.parent.mkdir(parents=True, exist_ok=True)

    count = 0
    with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in iter_files():
            rel = path.relative_to(ROOT).as_posix()
            info = zipfile.ZipInfo(rel, date_time=FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, path.read_bytes())
            count += 1

    size_kb = OUT.stat().st_size / 1024
    print(f"已写入 {OUT.relative_to(ROOT)}")
    print(f"  {count} 个文件，{size_kb:.0f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
