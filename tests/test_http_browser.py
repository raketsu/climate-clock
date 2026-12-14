"""浏览器（Pyodide）传输分支的单元测试。

不依赖真实 Pyodide：注入一个假的 ``pyodide.http`` 模块，验证
``_fetch_text`` 在 emscripten 下改走 ``open_url``，且异常被归一成 NetworkError。
"""

import json
import sys
import types
import unittest
from unittest.mock import patch

from climate_clock import http as http_module
from climate_clock.errors import ApiError, NetworkError


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return self._payload


def make_fake_pyodide(payload=None, exc=None):
    module = types.ModuleType("pyodide.http")

    def open_url(url):  # noqa: ARG001
        if exc is not None:
            raise exc
        return FakeResponse(payload)

    module.open_url = open_url
    pyodide = types.ModuleType("pyodide")
    pyodide.http = module
    return {"pyodide": pyodide, "pyodide.http": module}


class TestBrowserTransport(unittest.TestCase):
    def test_in_browser_false_on_cpython(self):
        self.assertFalse(http_module.in_browser())

    def test_get_json_uses_open_url_in_browser(self):
        payload = json.dumps({"daily": {"time": ["2025-01-01"]}}).encode("utf-8")
        fake = make_fake_pyodide(payload=payload)
        with patch.object(http_module, "in_browser", return_value=True), \
                patch.dict(sys.modules, fake):
            data = http_module.get_json("https://example.test/api", {"a": 1})

        self.assertEqual(data["daily"]["time"], ["2025-01-01"])

    def test_browser_failure_becomes_network_error(self):
        fake = make_fake_pyodide(exc=RuntimeError("CORS blocked"))
        with patch.object(http_module, "in_browser", return_value=True), \
                patch.dict(sys.modules, fake):
            with self.assertRaises(NetworkError) as ctx:
                http_module.get_json("https://example.test/api", {})

        self.assertIn("浏览器请求失败", str(ctx.exception))
        self.assertIn("CORS blocked", str(ctx.exception))

    def test_browser_business_error_is_api_error(self):
        payload = json.dumps({"error": True, "reason": "bad request"}).encode("utf-8")
        fake = make_fake_pyodide(payload=payload)
        with patch.object(http_module, "in_browser", return_value=True), \
                patch.dict(sys.modules, fake):
            with self.assertRaises(ApiError):
                http_module.get_json("https://example.test/api", {})

    def test_browser_decodes_bytes_and_str(self):
        fake = make_fake_pyodide(payload='{"ok": 1}')
        with patch.object(http_module, "in_browser", return_value=True), \
                patch.dict(sys.modules, fake):
            self.assertEqual(http_module.get_json("https://x.test/a", {}), {"ok": 1})


if __name__ == "__main__":
    unittest.main()
