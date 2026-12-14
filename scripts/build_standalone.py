"""把浏览器版打包成单个自包含 HTML 文件（web/standalone.html）。

单文件版把这些东西全部内嵌进 HTML：
  - climate_clock 核心包（zip → base64）
  - bridge.py 源码
  - app.js 源码
  - Pyodide 运行时 5 个文件（pyodide.mjs / pyodide.asm.mjs / pyodide.asm.wasm /
    python_stdlib.zip / pyodide-lock.json，各自 gzip 后 base64，约 8 MB，解压后 13 MB）

为什么运行时也内嵌：以前运行时留给页面联网从镜像（Gcore / unpkg / jsDelivr）下，
在直连 jsDelivr、unpkg 都不通的网络里三个源全部超时，从文件管理器双击单文件版会
卡 65 秒再报「无法加载 Pyodide 运行时」。内嵌之后双击即可离线启动，不发任何网络请求。

依赖升级时注意：vendor 里的文件保持与 npm 包一致、不改一个字节；唯一需要在打包时
动的是 pyodide.mjs 里那一句动态 import（见 PATCH_FROM → PATCH_TO）。打包脚本会
校验这句还在、且只出现一次，升级 Pyodide 后若措辞变了会直接报错提醒更新锚点
（tests/test_web_page.py 也盯着）。

用法：
    python scripts/build_standalone.py               # 默认内嵌运行时（约 11 MB）
    python scripts/build_standalone.py --no-runtime  # 不内嵌（约 2.9 MB，需联网取运行时）
"""

from __future__ import annotations

import base64
import gzip
import io
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
OUT = WEB / "standalone.html"
VENDOR = WEB / "vendor" / "pyodide"

MARKER = '<script type="module" src="app.js"></script>'

# 内嵌运行时的文件清单与 MIME（wasm 必须是 application/wasm，否则 instantiateStreaming 拒绝）
RUNTIME_FILES = (
    ("pyodide.mjs", "text/javascript"),
    ("pyodide.asm.mjs", "text/javascript"),
    ("pyodide.asm.wasm", "application/wasm"),
    ("python_stdlib.zip", "application/zip"),
    ("pyodide-lock.json", "application/json"),
)

# 伪造的源地址：页面里 fetch / 动态 import 只认这个前缀，永不发真实请求
EMBEDDED_BASE = "https://cc-embedded.invalid/pyodide/"

# pyodide.mjs（314.0.8）里唯一的动态 import；换成 app.js 装的钩子，从内嵌数据里取
PATCH_FROM = 'O=o(async e=>await import(e),"loadScript")'
PATCH_TO = 'O=o(async e=>await globalThis.__ccLoadModule(e),"loadScript")'


def _gzip_b64(data: bytes) -> str:
    """gzip（固定 mtime，产物可复现）后 base64。"""
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as f:
        f.write(data)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def build_runtime() -> tuple[str, list[str]]:
    """读 vendor 里的 5 个文件，返回（内嵌脚本, 体积说明行）。

    vendor 目录里的文件不改；只对读进内存的 pyodide.mjs 文本打补丁。
    """
    missing = [name for name, _ in RUNTIME_FILES if not (VENDOR / name).is_file()]
    if missing:
        raise SystemExit(
            f"错误：缺少运行时文件 {', '.join(missing)}，"
            "请先运行 python scripts/prepare_vendor.py（或按 README 放进 web/vendor/pyodide/）"
        )

    files = {}
    lines = []
    for name, mime in RUNTIME_FILES:
        data = (VENDOR / name).read_bytes()
        if name == "pyodide.mjs":
            text = data.decode("utf-8")
            count = text.count(PATCH_FROM)
            if count != 1:
                raise SystemExit(
                    f"错误：pyodide.mjs 里锚点应出现 1 次，实际 {count} 次。\n"
                    f"  锚点：{PATCH_FROM}\n"
                    "  Pyodide 升级后这句话可能变了，请对照新版本更新 build_standalone.py 的 PATCH_FROM/PATCH_TO，"
                    "并同步 tests/test_web_page.py。"
                )
            data = text.replace(PATCH_FROM, PATCH_TO).encode("utf-8")
        b64 = _gzip_b64(data)
        files[name] = {"type": mime, "gz": True, "data": b64}
        lines.append(f"  {name:<20s} {len(data) / 1048576:5.2f} MB → 内嵌 {len(b64) / 1048576:5.2f} MB")

    meta = {"base": EMBEDDED_BASE, "files": files}
    script = "window.__CC_EMBEDDED_RUNTIME__ = %s;" % json.dumps(
        meta, separators=(",", ":"), ensure_ascii=True)
    return script, lines


def main(argv: list[str]) -> int:
    embed_runtime = "--no-runtime" not in argv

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

    runtime_block = ""
    runtime_lines: list[str] = []
    if embed_runtime:
        runtime_script, runtime_lines = build_runtime()
        runtime_block = f"<script>{runtime_script}</script>\n"

    inline = (
        "<script>window.__CC_EMBEDDED__ = {zip: \"%s\", bridge: %s};</script>\n"
        "%s"
        "<script type=\"module\">\n%s\n</script>" % (payload, bridge_json, runtime_block, app_js)
    )

    html = index.replace(MARKER, inline)
    OUT.write_text(html, encoding="utf-8")

    size = OUT.stat().st_size
    print(f"已生成 {OUT.relative_to(ROOT)}")
    print(f"  核心包 {zip_path.stat().st_size / 1024:.0f} KB → base64 {len(payload) / 1024:.0f} KB")
    if runtime_lines:
        print("  内嵌运行时（gzip+base64）：")
        for line in runtime_lines:
            print(line)
    else:
        print("  未内嵌运行时（--no-runtime）：首次打开需联网从本地/镜像加载")
    print(f"  单文件总计 {size / 1024 / 1024:.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
