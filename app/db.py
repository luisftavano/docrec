import json
import re
import sqlite3
import time
from contextlib import contextmanager
from typing import Any

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  size INTEGER NOT NULL,
  status TEXT NOT NULL,          -- uploading | queued | processing | done | error
  step TEXT NOT NULL DEFAULT '',
  progress REAL NOT NULL DEFAULT 0,
  error TEXT NOT NULL DEFAULT '',
  warning TEXT NOT NULL DEFAULT '',
  options TEXT NOT NULL DEFAULT '{}',
  meta TEXT NOT NULL DEFAULT '{}',
  language TEXT NOT NULL DEFAULT '',
  summary TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL,
  finished_at REAL
);
CREATE TABLE IF NOT EXISTS chunks (
  video_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  PRIMARY KEY (video_id, idx)
);
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(
  video_id UNINDEXED, name, content,
  tokenize = 'unicode61 remove_diacritics 2'
);
"""


@contextmanager
def conn():
    c = sqlite3.connect(config.DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def init() -> None:
    config.ensure_dirs()
    with conn() as c:
        c.executescript(SCHEMA)
        # Jobs que estavam rodando quando o servidor caiu voltam para a fila.
        c.execute("UPDATE videos SET status='queued', step='', progress=0 WHERE status='processing'")


def one(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    with conn() as c:
        return c.execute(sql, params).fetchone()


def many(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    with conn() as c:
        return c.execute(sql, params).fetchall()


def run(sql: str, params: tuple = ()) -> None:
    with conn() as c:
        c.execute(sql, params)


def update(video_id: str, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    vals = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in fields.values()]
    run(f"UPDATE videos SET {cols} WHERE id=?", (*vals, video_id))


def index_for_search(video_id: str, name: str, content: str) -> None:
    with conn() as c:
        c.execute("DELETE FROM search WHERE video_id=?", (video_id,))
        c.execute("INSERT INTO search(video_id, name, content) VALUES (?,?,?)", (video_id, name, content))


def remove_from_search(video_id: str) -> None:
    run("DELETE FROM search WHERE video_id=?", (video_id,))


def fts_query(text: str) -> str:
    words = re.findall(r"\w+", text, flags=re.UNICODE)
    return " ".join(f'"{w}"*' for w in words)


def now() -> float:
    return time.time()
