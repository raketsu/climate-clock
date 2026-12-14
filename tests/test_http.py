"""HTTP 客户端测试：重试、退避与错误分类。"""

import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from climate_clock.config import Settings
from climate_clock.errors import ApiError, NetworkError
from climate_clock.http import get_json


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


class TestGetJson(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(retries=2, backoff=0.5, timeout=5)
        self.sleeps = []

    def sleeper(self, seconds):
        self.sleeps.append(seconds)

    def test_success_and_params(self):
        with patch("climate_clock.http.urlopen", return_value=FakeResponse('{"ok": true}')) as mocked:
            data = get_json("https://example.test/api", {"name": "北京", "count": 1},
                            self.settings, sleep=self.sleeper)
        self.assertEqual(data, {"ok": True})
        called_url = mocked.call_args.args[0].full_url
        self.assertIn("name=%E5%8C%97%E4%BA%AC", called_url)
        self.assertEqual(self.sleeps, [])

    def test_client_error_not_retried(self):
        with patch("climate_clock.http.urlopen", side_effect=http_error(400)) as mocked:
            with self.assertRaises(ApiError):
                get_json("https://example.test", {}, self.settings, sleep=self.sleeper)
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual(self.sleeps, [])

    def test_server_error_retried_then_success(self):
        side_effect = [http_error(500), http_error(502), FakeResponse('{"ok": 1}')]
        with patch("climate_clock.http.urlopen", side_effect=side_effect) as mocked:
            data = get_json("https://example.test", {}, self.settings, sleep=self.sleeper)
        self.assertEqual(data, {"ok": 1})
        self.assertEqual(mocked.call_count, 3)
        self.assertEqual(self.sleeps, [0.5, 1.0])

    def test_network_error_exhausted(self):
        with patch("climate_clock.http.urlopen", side_effect=URLError("boom")) as mocked:
            with self.assertRaises(NetworkError):
                get_json("https://example.test", {}, self.settings, sleep=self.sleeper)
        self.assertEqual(mocked.call_count, 3)
        self.assertEqual(self.sleeps, [0.5, 1.0])

    def test_invalid_json(self):
        with patch("climate_clock.http.urlopen", return_value=FakeResponse("not-json")):
            with self.assertRaises(ApiError):
                get_json("https://example.test", {}, self.settings, sleep=self.sleeper)

    def test_business_error(self):
        body = '{"error": true, "reason": "Parameter count must be between 1 and 100."}'
        with patch("climate_clock.http.urlopen", return_value=FakeResponse(body)):
            with self.assertRaises(ApiError):
                get_json("https://example.test", {}, self.settings, sleep=self.sleeper)

    def test_timeout_retried(self):
        with patch("climate_clock.http.urlopen", side_effect=TimeoutError("slow")) as mocked:
            with self.assertRaises(NetworkError):
                get_json("https://example.test", {}, Settings(retries=1, backoff=0.2),
                         sleep=self.sleeper)
        self.assertEqual(mocked.call_count, 2)
        self.assertEqual(self.sleeps, [0.2])


if __name__ == "__main__":
    unittest.main()
