"""把浏览器版打包成单个自包含 HTML 文件（web/standalone.html）。

单文件版把三样东西内嵌进 HTML：
  - climate_clock 核心包（zip → base64）
  - bridge.py 源码
  - app.js 源码

Pyodide 运行时仍然从外部加载（约 13 MB，不便内嵌）：http(s) 页面先试同目录
./vendor/pyodide/，然后依次试 npmmirror / unpkg / jsDelivr 镜像；用文件管理器打开的
content:// 或 file:// 页面没有同源目录，只走这几个镜像。
这样它既能放在 web/ 里跟着本地服务器跑，也能单独发给别人、丢到任意静态托管。

用法：
    python scripts/build_standalone.py
"""

from __future__ import annotations

import base64
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
OUT = WEB / "standalone.html"

MARKER = '<script type="module" src="app.js"></script>'


def main() -> int:
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    bridge = (WEB / "bridge.py").read_text(encoding="utf-8")
    zip_path = WEB / "pkg" / "climate_clock.zip"

    if MARKER not in index:
        print(f"错误：index.html 里找不到 {MARKER}", file=sys.stderr)
        return 1
    if not zip_path.is_file():
        print(f"错误：缺少 {zip_path}，请先运行 python scripts/build_web_bundle.py", file=sys.stderr)
        return 1

    payload = base64.b64encode(zip_path.read_bytes()).decode("ascii")

    # json.dumps 负责转义引号与换行；再把 </ 打断，避免提前闭合 script 标签
    bridge_json = json.dumps(bridge, ensure_ascii=False).replace("</", "<\\/")
    app_js = app.replace("</script", "<\\/script")

    inline = (
        "<script>window.__CC_EMBEDDED__ = {zip: \"%s\", bridge: %s};</script>\n"
        "<script type=\"module\">\n%s\n</script>" % (payload, bridge_json, app_js)
    )

    html = index.replace(MARKER, inline)
    OUT.write_text(html, encoding="utf-8")

    size = OUT.stat().st_size
    print(f"已生成 {OUT.relative_to(ROOT)}")
    print(f"  核心包 {zip_path.stat().st_size / 1024:.0f} KB → base64 {len(payload) / 1024:.0f} KB")
    print(f"  单文件总计 {size / 1024 / 1024:.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
