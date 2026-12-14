"""缓存层测试：TTL、类型隔离、清理与统计。"""

import tempfile
import unittest

from climate_clock import cache
from tests.support import temp_settings


class TestCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = temp_settings(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_put_get(self):
        self.assertIsNone(cache.get("geo", "beijing", self.settings))
        cache.put("geo", "beijing", [{"name": "北京"}], settings=self.settings)
        self.assertEqual(cache.get("geo", "beijing", self.settings), [{"name": "北京"}])

    def test_expiry(self):
        cache.put("geo", "old", {"a": 1}, ttl=10, settings=self.settings, now=1000)
        self.assertEqual(cache.get("geo", "old", self.settings, now=1005), {"a": 1})
        self.assertIsNone(cache.get("geo", "old", self.settings, now=1010))
        self.assertIsNone(cache.get("geo", "old", self.settings, now=2000))

    def test_kind_isolation(self):
        cache.put("geo", "x", 1, settings=self.settings)
        cache.put("daily", "x", 2, settings=self.settings)
        self.assertEqual(cache.get("geo", "x", self.settings), 1)
        self.assertEqual(cache.get("daily", "x", self.settings), 2)

    def test_clear_by_kind(self):
        cache.put("geo", "a", 1, settings=self.settings)
        cache.put("geo", "b", 2, settings=self.settings)
        cache.put("daily", "c", 3, settings=self.settings)
        self.assertEqual(cache.clear("geo", settings=self.settings), 2)
        self.assertEqual(cache.stats(self.settings)["counts"], {"daily": 1})
        self.assertEqual(cache.clear(settings=self.settings), 1)

    def test_stats(self):
        cache.put("geo", "a", 1, ttl=60, settings=self.settings, now=1000)
        info = cache.stats(self.settings)
        self.assertIn("geo", info["counts"])
        self.assertEqual(info["counts"]["geo"], 1)
        self.assertTrue(info["path"].endswith("cache.sqlite3"))

    def test_corrupt_value_returns_none(self):
        cache.put("geo", "bad", "ok", settings=self.settings)
        # 直接写入非法 JSON 模拟损坏
        import sqlite3
        conn = sqlite3.connect(cache.db_path(self.settings))
        conn.execute("UPDATE cache_entries SET value = 'not-json' WHERE key = 'bad'")
        conn.commit()
        conn.close()
        self.assertIsNone(cache.get("geo", "bad", self.settings))


if __name__ == "__main__":
    unittest.main()
