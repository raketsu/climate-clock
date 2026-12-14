"""SQLite 缓存层：按条目 TTL，支持注入时钟便于测试（零依赖）。"""

import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from .config import Settings

TABLE = "cache_entries"
_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS {TABLE} (
    kind TEXT NOT NULL,
    key TEXT NOT NULL,
    value TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    PRIMARY KEY (kind, key)
)
"""


def db_path(settings=None) -> Path:
    settings = settings or Settings()
    directory = Path(settings.cache_dir)
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "cache.sqlite3"


def _connect(settings=None):
    conn = sqlite3.connect(str(db_path(settings)), timeout=10)
    conn.execute(_SCHEMA)
    return conn


def get(kind, key, settings=None, now=None):
    """命中且未过期时返回反序列化对象，否则返回 None。"""
    current = time.time() if now is None else now
    with closing(_connect(settings)) as conn:
        row = conn.execute(
            f"SELECT value, expires_at FROM {TABLE} WHERE kind = ? AND key = ?",
            (kind, key),
        ).fetchone()
    if row is None:
        return None
    value, expires_at = row
    if current >= expires_at:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def put(kind, key, value, ttl=None, settings=None, now=None):
    """写入缓存，TTL 优先取参数，其次 settings.cache_ttl。"""
    settings = settings or Settings()
    ttl = settings.cache_ttl if ttl is None else ttl
    current = time.time() if now is None else now
    payload = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    with closing(_connect(settings)) as conn:
        conn.execute(
            f"INSERT OR REPLACE INTO {TABLE} "
            "(kind, key, value, created_at, expires_at) VALUES (?, ?, ?, ?, ?)",
            (kind, key, payload, current, current + max(0, ttl)),
        )
        conn.commit()


def clear(kind=None, settings=None):
    """清除指定类型或全部缓存，返回删除条数。"""
    with closing(_connect(settings)) as conn:
        if kind is None:
            cursor = conn.execute(f"DELETE FROM {TABLE}")
        else:
            cursor = conn.execute(f"DELETE FROM {TABLE} WHERE kind = ?", (kind,))
        conn.commit()
        return cursor.rowcount


def stats(settings=None):
    """返回缓存路径、各类型条目数与最早/最晚过期时间。"""
    with closing(_connect(settings)) as conn:
        rows = conn.execute(
            f"SELECT kind, COUNT(*), MIN(expires_at), MAX(expires_at) "
            f"FROM {TABLE} GROUP BY kind"
        ).fetchall()
    return {
        "path": str(db_path(settings)),
        "counts": {kind: count for kind, count, _, _ in rows},
        "expires_at": {kind: (lo, hi) for kind, _, lo, hi in rows},
    }
