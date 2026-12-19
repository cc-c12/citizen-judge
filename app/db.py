"""SQLite：存每一位玩家的判決，給「大家怎麼判」統計與報告的實驗數據使用。"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS verdicts (
    id TEXT PRIMARY KEY,
    ts REAL,
    case_id TEXT,
    mode TEXT,
    initial_verdict TEXT,   -- 反問前
    initial_months INTEGER,
    verdict TEXT,           -- 最後
    months INTEGER,
    jishou INTEGER,
    art59 INTEGER,
    changed INTEGER,        -- 審判長反問後有沒有改判
    reason TEXT,
    evidence TEXT,          -- JSON list
    covered TEXT,           -- JSON list
    questions INTEGER,      -- 提問了幾題
    same_as_real INTEGER,
    llm_calls INTEGER,
    q_coverage INTEGER,     -- 判斷品質：證據涵蓋（1～3）
    q_balance INTEGER,      -- 判斷品質：正反兼顧（1～3）
    q_specific INTEGER,     -- 判斷品質：理由具體（1～3）
    q_reply INTEGER,        -- 判斷品質：有沒有回應到審判長的反問（1～3）
    reply TEXT,             -- 對審判長反問的回應
    found TEXT              -- JSON list：問出了哪些關鍵證詞（證人編號-第幾條）
);
CREATE TABLE IF NOT EXISTS asks (
    ts REAL,
    session TEXT,
    case_id TEXT,
    target TEXT,
    question TEXT,
    answer TEXT,
    cites TEXT,
    retrieved TEXT,
    attempts INTEGER,      -- AI 回答了幾次才通過（含重答）
    fallback INTEGER,      -- 全部沒通過，改為直接指出卷證
    not_in_file INTEGER,   -- 回答「卷內沒有相關資料」
    topic TEXT             -- 點話題提問時的話題（自由提問是空的）
);
CREATE TABLE IF NOT EXISTS topic_cache (
    key TEXT PRIMARY KEY,  -- 案件、證人、話題與那幾句證詞的雜湊；證詞改了就自動失效
    answer TEXT,
    cites TEXT,
    ts REAL
);
CREATE TABLE IF NOT EXISTS flags (
    ts REAL,
    session TEXT,
    case_id TEXT,
    target TEXT,
    topic TEXT,
    question TEXT,
    answer TEXT,
    note TEXT
);
"""


def _conn():
    c = sqlite3.connect(config.DB_PATH)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    # 舊版資料庫沒有這些欄位：補上（已經有就略過）
    have = {r[1] for r in c.execute("PRAGMA table_info(verdicts)")}
    for col, typ in (("q_coverage", "INTEGER"), ("q_balance", "INTEGER"), ("q_specific", "INTEGER"),
                     ("q_reply", "INTEGER"), ("reply", "TEXT"), ("found", "TEXT")):
        if col not in have:
            c.execute(f"ALTER TABLE verdicts ADD COLUMN {col} {typ}")
    if "topic" not in {r[1] for r in c.execute("PRAGMA table_info(asks)")}:
        c.execute("ALTER TABLE asks ADD COLUMN topic TEXT")
    return c


def save(row: dict):
    row = dict(row)
    for k in ("evidence", "covered", "found"):
        row[k] = json.dumps(row.get(k) or [], ensure_ascii=False)
    row.setdefault("ts", time.time())
    cols = ",".join(row)
    with closing(_conn()) as c, c:
        c.execute(f"INSERT OR REPLACE INTO verdicts ({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))


def rows(case_id: str | None = None) -> list[dict]:
    with closing(_conn()) as c:
        q = "SELECT * FROM verdicts" + (" WHERE case_id=?" if case_id else "") + " ORDER BY ts"
        out = [dict(r) for r in c.execute(q, (case_id,) if case_id else ())]
    for r in out:
        for k in ("evidence", "covered", "found"):
            r[k] = json.loads(r.get(k) or "[]")
    return out


def save_ask(row: dict):
    row = dict(row, ts=time.time())
    for k in ("cites", "retrieved"):
        row[k] = json.dumps(row.get(k) or [], ensure_ascii=False)
    cols = ",".join(row)
    with closing(_conn()) as c, c:
        c.execute(f"INSERT INTO asks ({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))


def asks(case_id: str | None = None) -> list[dict]:
    with closing(_conn()) as c:
        q = "SELECT * FROM asks" + (" WHERE case_id=?" if case_id else "") + " ORDER BY ts"
        return [dict(r) for r in c.execute(q, (case_id,) if case_id else ())]


def save_flag(row: dict):
    row = dict(row, ts=time.time())
    cols = ",".join(row)
    with closing(_conn()) as c, c:
        c.execute(f"INSERT INTO flags ({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))


def flags(case_id: str | None = None) -> list[dict]:
    with closing(_conn()) as c:
        q = "SELECT * FROM flags" + (" WHERE case_id=?" if case_id else "") + " ORDER BY ts"
        return [dict(r) for r in c.execute(q, (case_id,) if case_id else ())]


def cache_get(key: str) -> dict | None:
    with closing(_conn()) as c:
        r = c.execute("SELECT answer, cites FROM topic_cache WHERE key=?", (key,)).fetchone()
    return {"answer": r["answer"], "cites": json.loads(r["cites"] or "[]")} if r else None


def cache_put(key: str, answer: str, cites: list):
    with closing(_conn()) as c, c:
        c.execute("INSERT OR REPLACE INTO topic_cache (key, answer, cites, ts) VALUES (?,?,?,?)",
                  (key, answer, json.dumps(cites, ensure_ascii=False), time.time()))


def cache_all() -> list[dict]:
    with closing(_conn()) as c:
        return [dict(r) for r in c.execute("SELECT * FROM topic_cache ORDER BY ts")]


def cache_drop(key: str):
    with closing(_conn()) as c, c:
        c.execute("DELETE FROM topic_cache WHERE key=?", (key,))


def import_seed(path) -> int:
    """資料庫是空的時候，匯入打包好的歷史紀錄（例如交作業前大家玩出來的結果）。

    格式就是 /api/export 下載的 JSON。回傳匯入的判決筆數。
    """
    from pathlib import Path

    p = Path(path)
    if not p.exists() or rows():
        return 0
    data = json.loads(p.read_text(encoding="utf-8"))
    n = 0
    for r in data.get("verdicts", []):
        save(r)
        n += 1
    with closing(_conn()) as c, c:
        for a in data.get("asks", []):
            a = dict(a)
            cols = ",".join(a)
            c.execute(f"INSERT INTO asks ({cols}) VALUES ({','.join('?' * len(a))})", list(a.values()))
        for k in data.get("topic_cache", []):
            c.execute("INSERT OR REPLACE INTO topic_cache (key, answer, cites, ts) VALUES (?,?,?,?)",
                      (k["key"], k["answer"], k["cites"], k.get("ts")))
        for f in data.get("flags", []):
            f = dict(f)
            cols = ",".join(f)
            c.execute(f"INSERT INTO flags ({cols}) VALUES ({','.join('?' * len(f))})", list(f.values()))
    return n
