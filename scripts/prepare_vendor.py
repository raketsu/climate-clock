"""为静态托管生成 `.js` 版 Pyodide 运行时（`.mjs` 会被当成二进制下发）。

为什么需要：EdgeOne Pages / 部分静态托管按扩展名猜 Content-Type，`.mjs` 落进
`application/octet-stream`，浏览器会直接拒绝动态 `import()`（报 "Failed to fetch
dynamically imported module"）。同一份内容存成 `.js` 则是 `application/javascript`。

做法（幂等，每次从 `.mjs` 重新生成，不手改产物）：
  pyodide.mjs       → pyodide.js      内部对 asm 模块的引用改成 pyodide.asm.js
  pyodide.asm.mjs   → pyodide.asm.js  栈帧过滤里自引用的文件名同步改（只影响报错可读性）

两份 `.mjs` 原文件**保留**：CDN 源（gcore / unpkg / jsDelivr）下发 `.mjs` 是正确的，
不需要改；本地 `./vendor/pyodide/` 才用 `.js`。

用法：
    python scripts/prepare_vendor.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "web" / "vendor" / "pyodide"

# (源文件, 生成文件, 需要替换的字符串对)
COPIES = (
    ("pyodide.mjs", "pyodide.js", (("pyodide.asm.mjs", "pyodide.asm.js"),)),
    ("pyodide.asm.mjs", "pyodide.asm.js",
     (('"pyodide.asm.mjs"', '"pyodide.asm.js"'),)),
)


def build(vendor: Path = VENDOR) -> list[Path]:
    written = []
    for source_name, target_name, replacements in COPIES:
        source = vendor / source_name
        if not source.exists():
            raise SystemExit(f"缺少 {source}，请先把 Pyodide 运行时放进 web/vendor/pyodide/")
        text = source.read_text(encoding="utf-8", errors="ignore")
        for old, new in replacements:
            text = text.replace(old, new)
        target = vendor / target_name
        target.write_text(text, encoding="utf-8")
        written.append(target)
    return written


def main() -> int:
    for path in build():
        size = path.stat().st_size
        print(f"  {path.relative_to(ROOT)}  {size / 1024:.0f} KB")
    print("已生成 .js 版运行时（供静态托管按 application/javascript 下发）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
