"""网页入口的文案与运行时源检查。

对应 rule.md §2.1（标题）与 §2.4（运行时选择顺序）。
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TITLE = "气候数据速查 网页版"


class TestWebPageTitle(unittest.TestCase):
    def setUp(self):
        self.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")

    def test_browser_tab_title(self):
        self.assertIn(f"<title>{TITLE}</title>", self.html)

    def test_page_heading(self):
        self.assertIn(f"<h1>{TITLE}</h1>", self.html)

    def test_old_name_gone(self):
        """旧名（气候时钟 · 浏览器版）不应残留在页面上。"""
        self.assertNotIn("气候时钟", self.html)


class TestCityInput(unittest.TestCase):
    """城市框初始为「未输入」状态（rule.md §2.1）。"""

    def setUp(self):
        self.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        match = re.search(r'<input id="city"[^>]*>', self.html)
        self.assertIsNotNone(match, "找不到城市输入框")
        self.tag = match.group(0)

    def test_no_prefilled_city(self):
        self.assertNotIn('value="', self.tag, "城市框不应预填任何城市")

    def test_placeholder_example(self):
        self.assertIn('placeholder="如：北京 台州 三门"', self.tag)


class TestRuntimeSources(unittest.TestCase):
    """运行时镜像顺序：本地 → Gcore → unpkg → jsDelivr（rule.md §2.4）。"""

    def setUp(self):
        self.js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        # 只看 RUNTIMES 数组本身：上面的注释也会提到 jsDelivr，按全文取下标会串位
        start = self.js.index("const RUNTIMES = [")
        self.block = self.js[start:self.js.index("];", start)]

    def test_mirrors_present_in_order(self):
        order = [
            self.block.index("'./vendor/pyodide/'"),
            self.block.index("gcore.jsdelivr.net"),
            self.block.index("unpkg.com/pyodide"),
            self.block.index("cdn.jsdelivr.net"),
        ]
        self.assertEqual(order, sorted(order), "镜像顺序必须是 本地 → Gcore → unpkg → jsDelivr")

    def test_npmmirror_not_used(self):
        """npmmirror 对 python_stdlib.zip 返回 451，会白下 9.6 MB 后失败。"""
        self.assertNotIn("registry.npmmirror.com", self.js)

    def test_version_matches_vendor(self):
        """PYODIDE_VERSION 必须等于 vendor 里那份 pyodide 的版本，升级时不被漏改。"""
        version = re.search(r"PYODIDE_VERSION\s*=\s*'([^']+)'", self.js).group(1)
        bundled = (ROOT / "web" / "vendor" / "pyodide" / "pyodide.mjs").read_text(
            encoding="utf-8", errors="ignore")
        self.assertIn(version, bundled, f"vendor 里的版本与 PYODIDE_VERSION={version} 不一致")

    def test_local_entry_uses_js_copy(self):
        """静态托管把 .mjs 当 octet-stream 下发，本地那份必须走 .js 副本（rule.md §2.4）。"""
        self.assertIn("entry: 'pyodide.js'", self.block)
        self.assertEqual(self.block.count("entry: 'pyodide.mjs'"), 3)

    def test_generated_js_runtime_exists(self):
        vendor = ROOT / "web" / "vendor" / "pyodide"
        entry = (vendor / "pyodide.js").read_text(encoding="utf-8", errors="ignore")
        asm = (vendor / "pyodide.asm.js").read_text(encoding="utf-8", errors="ignore")
        self.assertIn("pyodide.asm.js", entry)
        self.assertNotIn("pyodide.asm.mjs", entry, "生成的入口仍在引用 .mjs，浏览器会拒绝加载")
        self.assertIn('"pyodide.asm.js"', asm)

    def test_no_static_import(self):
        """顶层静态 import 一旦失败整页停摆，只允许动态 import()。"""
        for line in self.js.splitlines():
            stripped = line.strip()
            self.assertFalse(
                stripped.startswith("import ") or stripped.startswith("import{"),
                f"发现顶层静态 import：{stripped[:60]}",
            )


class TestEmbeddedRuntime(unittest.TestCase):
    """单文件版默认内嵌 Pyodide 运行时（rule.md §2.4）。

    背景：直连 jsDelivr / unpkg 都不通的网络里三个镜像全超时，从文件管理器双击
    standalone.html 会卡 65 秒再报「无法加载 Pyodide 运行时」。内嵌后离线可启动。
    """

    def setUp(self):
        self.js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        self.build = (ROOT / "scripts" / "build_standalone.py").read_text(encoding="utf-8")
        self.vendor = ROOT / "web" / "vendor" / "pyodide"

    @staticmethod
    def _load_build_module():
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "build_standalone", ROOT / "scripts" / "build_standalone.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_app_reads_embedded_runtime(self):
        self.assertIn("window.__CC_EMBEDDED_RUNTIME__", self.js)
        # 伪造源的两个钩子：fetch（取二进制/lock）与动态 import（取 asm 模块）
        self.assertIn("window.fetch = async", self.js)
        self.assertIn("globalThis.__ccLoadModule", self.js)

    def test_vendor_is_untouched_by_patch(self):
        """vendor 必须与 npm 包一致；补丁只打在打包时读进内存的文本上。"""
        raw = (self.vendor / "pyodide.mjs").read_text(encoding="utf-8")
        mod = self._load_build_module()
        self.assertEqual(raw.count(mod.PATCH_FROM), 1, "补丁锚点在 vendor 里应恰好出现一次")
        self.assertNotIn(mod.PATCH_TO, raw, "vendor 里的原文件不应被改过")

    def test_patch_anchor_documented_in_build(self):
        self.assertIn("PATCH_FROM", self.build)
        self.assertIn("PATCH_TO", self.build)

    def test_runtime_files_cover_all_five(self):
        mod = self._load_build_module()
        names = [name for name, _ in mod.RUNTIME_FILES]
        self.assertEqual(
            names,
            ["pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm",
             "python_stdlib.zip", "pyodide-lock.json"],
        )
        # wasm 的 MIME 必须对，否则 instantiateStreaming 拒绝
        mime = dict(mod.RUNTIME_FILES)
        self.assertEqual(mime["pyodide.asm.wasm"], "application/wasm")

    def test_gzip_base64_roundtrip(self):
        import base64
        import gzip

        mod = self._load_build_module()
        payload = b"Pyodide" * 200
        encoded = mod._gzip_b64(payload)
        self.assertEqual(gzip.decompress(base64.b64decode(encoded)), payload)

    def test_default_build_embeds_runtime(self):
        """不带参数时应内嵌运行时；--no-runtime 才退回纯联网。"""
        self.assertIn('"--no-runtime" not in argv', self.build)


if __name__ == "__main__":
    unittest.main()
