"""同源转发（直连优先、失败走 /api/om/*）的测试。"""

import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from climate_clock.config import Settings, set_proxy
from climate_clock.errors import ApiError, NetworkError
from climate_clock.http import get_json

ROOT = Path(__file__).resolve().parents[1]
EDGE_FN = ROOT / "web" / "edge-functions" / "api" / "om" / "[target].js"
GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
PROXY = "http://127.0.0.1:8765/api/om"


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body.encode("utf-8")


def http_error(code):
    return HTTPError("https://example.test", code, "err", {}, None)


def called_urls(mocked):
    return [call.args[0].full_url for call in mocked.call_args_list]


class TestProxyFallback(unittest.TestCase):
    def setUp(self):
        self.sleeps = []
        set_proxy("", False)

    def tearDown(self):
        set_proxy("", False)

    def sleeper(self, seconds):
        self.sleeps.append(seconds)

    def test_direct_success_no_proxy_call(self):
        settings = Settings(retries=0, proxy_base=PROXY)
        with patch("climate_clock.http.urlopen", return_value=FakeResponse('{"ok": 1}')) as mocked:
            data = get_json(ARCHIVE, {"latitude": 30.5, "longitude": 114.2},
                            settings, sleep=self.sleeper)
        self.assertEqual(data, {"ok": 1})
        urls = called_urls(mocked)
        self.assertEqual(len(urls), 1)
        self.assertTrue(urls[0].startswith(ARCHIVE + "?"))
        self.assertEqual(self.sleeps, [])

    def test_direct_fails_then_proxy_succeeds(self):
        settings = Settings(retries=0, proxy_base=PROXY)
        side_effect = [URLError("timed out"), FakeResponse('{"ok": 2}')]
        with patch("climate_clock.http.urlopen", side_effect=side_effect) as mocked:
            data = get_json(ARCHIVE, {"latitude": 30.5, "longitude": 114.2},
                            settings, sleep=self.sleeper)
        self.assertEqual(data, {"ok": 2})
        urls = called_urls(mocked)
        self.assertEqual(len(urls), 2)
        self.assertTrue(urls[0].startswith(ARCHIVE + "?"), "应先试直连")
        self.assertTrue(urls[1].startswith(f"{PROXY}/archive?"), "直连失败后应改走同源转发")
        self.assertIn("latitude=30.5", urls[1], "转发要原样带上参数")

    def test_proxy_first_when_direct_unreachable(self):
        settings = Settings(retries=0, proxy_base=PROXY, proxy_first=True)
        side_effect = [http_error(502), FakeResponse('{"ok": 3}')]
        with patch("climate_clock.http.urlopen", side_effect=side_effect) as mocked:
            data = get_json(GEOCODE, {"name": "武汉", "count": 8},
                            settings, sleep=self.sleeper)
        self.assertEqual(data, {"ok": 3})
        urls = called_urls(mocked)
        self.assertEqual(urls[0], f"{PROXY}/geocode?name=%E6%AD%A6%E6%B1%89&count=8")
        self.assertTrue(urls[1].startswith(GEOCODE + "?"))

    def test_both_fail_message_mentions_both_channels(self):
        settings = Settings(retries=0, proxy_base=PROXY)
        side_effect = [URLError("timed out"), URLError("proxy down")]
        with patch("climate_clock.http.urlopen", side_effect=side_effect):
            with self.assertRaises(NetworkError) as ctx:
                get_json(ARCHIVE, {}, settings, sleep=self.sleeper)
        message = str(ctx.exception)
        self.assertIn("网络请求失败", message)
        self.assertIn("同源转发同样失败", message)

    def test_missing_proxy_route_falls_back_to_direct(self):
        """本地 serve_web.py 没有 /api/om：404 应当被当成"此路不通"，继续试直连。"""
        settings = Settings(retries=0, proxy_base=PROXY, proxy_first=True)
        side_effect = [http_error(404), FakeResponse('{"ok": 4}')]
        with patch("climate_clock.http.urlopen", side_effect=side_effect) as mocked:
            data = get_json(ARCHIVE, {}, settings, sleep=self.sleeper)
        self.assertEqual(data, {"ok": 4})
        urls = called_urls(mocked)
        self.assertEqual(urls[0], f"{PROXY}/archive?")
        self.assertTrue(urls[1].startswith(ARCHIVE + "?"))

    def test_proxy_400_is_api_error_and_not_retried(self):
        settings = Settings(retries=2, proxy_base=PROXY, proxy_first=True)
        with patch("climate_clock.http.urlopen", side_effect=http_error(400)) as mocked:
            with self.assertRaises(ApiError):
                get_json(ARCHIVE, {}, settings, sleep=self.sleeper)
        self.assertEqual(mocked.call_count, 1, "上游 400 说明链路是通的，不该再试直连")
        self.assertEqual(self.sleeps, [])

    def test_hijacked_non_json_falls_back_to_proxy(self):
        """直连返回 200 但内容是校园网认证页（非 JSON）时，也应改走转发。"""
        settings = Settings(retries=0, proxy_base=PROXY)
        side_effect = [FakeResponse("<html>请先登录</html>"), FakeResponse('{"ok": 5}')]
        with patch("climate_clock.http.urlopen", side_effect=side_effect) as mocked:
            data = get_json(ARCHIVE, {}, settings, sleep=self.sleeper)
        self.assertEqual(data, {"ok": 5})
        self.assertEqual(len(called_urls(mocked)), 2)

    def test_without_proxy_only_direct(self):
        settings = Settings(retries=0, proxy_base="")
        with patch("climate_clock.http.urlopen", side_effect=URLError("boom")) as mocked:
            with self.assertRaises(NetworkError):
                get_json(ARCHIVE, {}, settings, sleep=self.sleeper)
        self.assertEqual(len(called_urls(mocked)), 1)
        self.assertTrue(called_urls(mocked)[0].startswith(ARCHIVE + "?"))

    def test_unknown_url_not_proxied(self):
        """不认识的地址（如 NOAA 站点）不走 /api/om 转发。"""
        settings = Settings(retries=0, proxy_base=PROXY)
        with patch("climate_clock.http.urlopen", side_effect=URLError("boom")) as mocked:
            with self.assertRaises(NetworkError):
                get_json("https://www.ncei.noaa.gov/access/services/data/v1", {},
                         settings, sleep=self.sleeper)
        self.assertEqual(called_urls(mocked),
                         ["https://www.ncei.noaa.gov/access/services/data/v1?"])


class TestRuntimeProxyDefaults(unittest.TestCase):
    def tearDown(self):
        set_proxy("", False)

    def test_set_proxy_affects_new_settings(self):
        set_proxy("/api/om/", True)
        settings = Settings()
        self.assertEqual(settings.proxy_base, "/api/om")
        self.assertTrue(settings.proxy_first)

    def test_empty_base_disables_first(self):
        set_proxy("", True)
        settings = Settings()
        self.assertEqual(settings.proxy_base, "")
        self.assertFalse(settings.proxy_first)

    def test_from_env_reads_proxy(self):
        with patch.dict(os.environ, {"CLIMATE_OM_PROXY": "https://site.test/api/om/",
                                     "CLIMATE_OM_PROXY_FIRST": "1"}):
            settings = Settings.from_env()
        self.assertEqual(settings.proxy_base, "https://site.test/api/om")
        self.assertTrue(settings.proxy_first)

    def test_from_env_defaults_to_no_proxy(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLIMATE_OM_PROXY")}
        with patch.dict(os.environ, env, clear=True):
            settings = Settings.from_env()
        self.assertEqual(settings.proxy_base, "")
        self.assertFalse(settings.proxy_first)


class TestBridgeTransport(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._prev_cache = os.environ.get("CLIMATE_CACHE_DIR")
        os.environ["CLIMATE_CACHE_DIR"] = self._tmp.name
        spec = importlib.util.spec_from_file_location("web_bridge_proxy", ROOT / "web" / "bridge.py")
        self.bridge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.bridge)
        set_proxy("", False)

    def tearDown(self):
        set_proxy("", False)
        if self._prev_cache is None:
            os.environ.pop("CLIMATE_CACHE_DIR", None)
        else:
            os.environ["CLIMATE_CACHE_DIR"] = self._prev_cache
        self._tmp.cleanup()

    def test_set_transport_enables_proxy_first(self):
        out = json.loads(self.bridge.set_transport("/api/om", "1"))
        self.assertTrue(out["ok"])
        settings = Settings()
        self.assertEqual(settings.proxy_base, "/api/om")
        self.assertTrue(settings.proxy_first)

    def test_set_transport_empty_disables(self):
        self.bridge.set_transport("", "1")
        settings = Settings()
        self.assertEqual(settings.proxy_base, "")
        self.assertFalse(settings.proxy_first)


class TestEdgeFunction(unittest.TestCase):
    """同源转发函数（web/edge-functions/api/om/[target].js）的静态检查。"""

    @classmethod
    def setUpClass(cls):
        cls.src = EDGE_FN.read_text(encoding="utf-8")

    def test_file_exists_and_maps_two_targets(self):
        self.assertTrue(EDGE_FN.is_file())
        self.assertIn("archive-api.open-meteo.com/v1/archive", self.src)
        self.assertIn("geocoding-api.open-meteo.com/v1/search", self.src)

    def test_v8_runtime_constraints(self):
        """V8 边缘函数没有 Node API，也没有 Response.json()。"""
        self.assertNotIn("Response.json(", self.src)
        self.assertNotIn("new Headers(", self.src)
        self.assertNotIn("process.env", self.src)
        self.assertNotIn("require(", self.src)

    def test_allowlist_and_required_params(self):
        self.assertIn("required: ['latitude', 'longitude', 'start_date', 'end_date', 'daily']",
                      self.src)
        self.assertIn("required: ['name']", self.src)
        self.assertIn("只允许本站页面调用同源转发", self.src)
        self.assertIn("if (!target)", self.src)

    def test_only_get_and_cache(self):
        self.assertIn("export async function onRequest", self.src)
        self.assertIn("同源转发只支持 GET", self.src)
        self.assertIn("caches.open(", self.src)
        self.assertIn("Cache-Control", self.src)
        self.assertIn("X-Data-Source", self.src)


class TestWebTransportWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")

    def test_proxy_base_and_probe(self):
        self.assertIn("const PROXY_BASE = HTTP_PAGE ? '/api/om' : '';", self.js)
        self.assertIn("async function probeDirect", self.js)
        self.assertIn("async function setupTransport", self.js)

    def test_file_pages_have_no_proxy(self):
        """file:// / content:// 页面没有同源后端，不能挂 /api/om。"""
        self.assertIn("HTTP_PAGE ? '/api/om' : ''", self.js)

    def test_handshake_with_bridge(self):
        self.assertIn("pyodide.globals.get('set_transport')", self.js)
        self.assertIn("直连 Open-Meteo", self.js)
        self.assertIn("同源转发", self.js)


class TestBrowserProxyFallback(unittest.TestCase):
    """浏览器（Pyodide）里直连被拦后改走同源相对地址 /api/om/*。"""

    def setUp(self):
        import sys
        import types

        from climate_clock import http as http_module

        self.http_module = http_module
        self.module = types.ModuleType("pyodide.http")
        self.calls = []

        def open_url(url):
            self.calls.append(url)
            if url.startswith("https://"):
                raise RuntimeError("NetworkError: Failed to execute XHR")
            body = '{"ok": 6}' if "/archive" in url else '{"results": []}'
            fake = FakeResponse(body)

            class Resp:
                def read(self_inner):
                    return body

            return Resp()

        self.module.open_url = open_url
        pyodide = types.ModuleType("pyodide")
        pyodide.http = self.module
        self.modules = {"pyodide": pyodide, "pyodide.http": self.module}

    def tearDown(self):
        set_proxy("", False)

    def test_direct_xhr_blocked_then_proxy_relative(self):
        from unittest.mock import patch as _patch

        settings = Settings(retries=0, proxy_base="/api/om")
        with _patch.object(self.http_module, "in_browser", return_value=True), \
                _patch.dict(__import__("sys").modules, self.modules):
            data = self.http_module.get_json(
                ARCHIVE, {"latitude": 1, "longitude": 2}, settings, sleep=lambda s: None)
        self.assertEqual(data, {"ok": 6})
        self.assertEqual(len(self.calls), 2)
        self.assertTrue(self.calls[0].startswith(ARCHIVE + "?"))
        self.assertTrue(self.calls[1].startswith("/api/om/archive?"),
                        "浏览器里同源转发用相对地址，由 XHR 按页面地址解析")


if __name__ == "__main__":
    unittest.main()
