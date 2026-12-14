"""命令行入口测试（离线，无需联网）。"""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from climate_clock.cli import run
from climate_clock.errors import NetworkError

SAMPLE = Path(__file__).resolve().parents[1] / "sample" / "beijing_2025_daily.json"


class CliTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {"CLIMATE_CACHE_DIR": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def run_cli(self, argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = run(argv)
        return code, stdout.getvalue(), stderr.getvalue()


class TestOffline(CliTestBase):
    def test_generates_html(self):
        out = Path(self.tmp.name) / "report.html"
        code, stdout, _ = self.run_cli([
            "--offline", "--sample", str(SAMPLE), "--city", "北京",
            "--style", "walter", "--out", str(out),
        ])
        self.assertEqual(code, 0)
        self.assertTrue(out.exists())
        text = out.read_text(encoding="utf-8")
        self.assertIn("<svg", text)
        self.assertIn("北京 气温与降水气候图", text)
        self.assertIn("2025–2025", text)
        self.assertIn("已生成", stdout)

    def test_json_output(self):
        code, stdout, _ = self.run_cli(["--offline", "--sample", str(SAMPLE), "--json"])
        self.assertEqual(code, 0)
        payload = json.loads(stdout)
        self.assertEqual(payload["location"]["name"], "示例城市")
        self.assertEqual(payload["annual_precip"], 569.5)
        self.assertEqual(len(payload["months"]), 12)
        self.assertEqual(payload["source"], "离线样例")

    def test_requires_sample(self):
        with self.assertRaises(SystemExit):
            self.run_cli(["--offline"])

    def test_missing_sample_returns_error(self):
        code, _, stderr = self.run_cli([
            "--offline", "--sample", str(Path(self.tmp.name) / "missing.json"),
        ])
        self.assertEqual(code, 1)
        self.assertIn("错误", stderr)

    def test_reports_data_point_name(self):
        out = Path(self.tmp.name) / "report.html"
        code, stdout, _ = self.run_cli([
            "--offline", "--sample", str(SAMPLE), "--city", "北京", "--out", str(out),
        ])
        self.assertEqual(code, 0)
        self.assertIn("数据点: 数据取自", stdout)
        self.assertIn("北京", stdout)


class TestCacheCommands(CliTestBase):
    def test_cache_info(self):
        code, stdout, _ = self.run_cli(["--cache-info"])
        self.assertEqual(code, 0)
        self.assertIn("缓存目录", stdout)

    def test_clear_cache(self):
        code, stdout, _ = self.run_cli(["--clear-cache"])
        self.assertEqual(code, 0)
        self.assertIn("已清除", stdout)


class TestOnlineValidation(CliTestBase):
    def test_missing_city(self):
        with self.assertRaises(SystemExit):
            self.run_cli([])

    def test_search_failure_message(self):
        # 用一个本地索引没有的地名，确保会走 API 并触发网络错误
        with patch("climate_clock.api.get_json", side_effect=NetworkError("离线")):
            code, _, stderr = self.run_cli(["Atlantis", "--no-cache"])
        self.assertEqual(code, 1)
        self.assertIn("错误", stderr)


if __name__ == "__main__":
    unittest.main()
