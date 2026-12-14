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


if __name__ == "__main__":
    unittest.main()
