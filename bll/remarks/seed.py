"""话术库种子入库核心：任务单备注 → 拆条 → 去重计数 → 槽位抽取 → remark_templates。

status 口径：种子来自真实生产任务单（ERP 已放行过的话术），入库标 'seed'（可直接用于
检索与生成参考）；对话/新文件进来的新话术标 'pending'（待运营部在词典页确认）。
"""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from collections import Counter

from bll.remarks.slots import extract_slots
from bll.remarks.split import split_remark_block
from schemas.order import TaskSheet


def collect_entries(sheets: list[TaskSheet]) -> tuple[Counter, dict[tuple[str, str], str]]:
    """全部任务单备注拆条 → ((工序,正文) 计数, 首次出现的任务单号)。空正文跳过。"""
    counter: Counter = Counter()
    first_ref: dict[tuple[str, str], str] = {}
    for ts in sheets:
        for e in split_remark_block(ts.remark_raw):
            text = e.text.strip()
            if not text:
                continue
            key = (e.process, text)
            counter[key] += 1
            first_ref.setdefault(key, ts.task_no)
    return counter, first_ref


def _collation_key(text: str) -> str:
    """近似共库 utf8mb4_0900_ai_ci 的「算不算同一句」：拆开兼容字形（全角当半角）、去掉重音、不分大小写。

    结尾空白不用管：拆条时已经 strip 过，库里的也是这么存进去的。
    """
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


def _match_key(process: str, text: str, loose: bool) -> tuple:
    if loose:
        return (_collation_key(process), _collation_key(text))
    return (process, text)


#: 一条语句里最多带几行（SQLite 老版本一条语句最多 999 个参数：插入每行 6 个、改计数每行 3 个）
INSERT_CHUNK = 150
UPDATE_CHUNK = 300


def seed_templates(conn: sqlite3.Connection, sheets: list[TaskSheet]) -> dict:
    """种子入库（幂等：已存在的 (process, text) 只更新 seen_count 取大值）。返回统计。

    2026-10-04（卡顿与瘦身 W09）：原先**每一条去重话术各查一次库**（SELECT，必要时再 UPDATE /
    INSERT），而导入每一份任务单都会把全库备注重新播种一遍——话术库 1000 条时，一次导入在共库上
    就是 1000 多个来回、40 多秒。现在整张话术库一次读进来在内存里比，改计数与新增都按批写：
    无论话术库多大，播种只要「一次读 + 几条批量语句」。口径一个字没变（计数取全库最大值、只增不减）。

    **在共库（MySQL）上按它的排序规则比**：那张表是 utf8mb4_0900_ai_ci（不分大小写、不分全半角与重音），
    原先 `WHERE text = ?` 在共库上「SGP」能查到「sgp」那一行；在内存里逐字比就会多插一行。
    所以共库上按 `_collation_key` 比，SQLite 上照旧逐字比（它的 `=` 本来就是逐字的）。
    """
    from bll.store import dbapi

    counter, first_ref = collect_entries(sheets)
    if not counter:
        return {"unique": 0, "inserted": 0, "updated": 0, "by_process": {}}
    loose = dbapi.is_mysql(conn)
    existing: dict = {}
    for row in conn.execute(
            "SELECT id, process, text, seen_count FROM remark_templates ORDER BY id"):
        key = _match_key(str(row["process"] or ""), str(row["text"] or ""), loose)
        existing.setdefault(key, (int(row["id"]), int(row["seen_count"] or 0)))

    raise_to: dict = {}          # id -> 新计数
    new_rows: list = []
    pending: dict = {}           # 比对键 -> new_rows 里的下标
    for (process, text), count in counter.items():
        key = _match_key(process, text, loose)
        hit = existing.get(key)
        if hit is not None:
            rid, seen = hit
            if count > max(seen, raise_to.get(rid, 0)):
                raise_to[rid] = count
            continue
        # 同一批里按共库排序规则算同一句的：只插第一句，计数取大（原先第二句会查到刚插的那行再改计数）
        fresh = pending.get(key)
        if fresh is not None:
            row = new_rows[fresh]
            if count > row[4]:
                new_rows[fresh] = row[:4] + (count,) + row[5:]
            continue
        pending[key] = len(new_rows)
        new_rows.append((process, text, json.dumps(extract_slots(process, text), ensure_ascii=False),
                         "seed", count, first_ref[(process, text)]))

    items = sorted(raise_to.items())
    for i in range(0, len(items), UPDATE_CHUNK):
        part = items[i:i + UPDATE_CHUNK]
        whens = " ".join("WHEN ? THEN ?" for _ in part)
        marks = ",".join("?" for _ in part)
        args: list = []
        for rid, count in part:
            args += [rid, count]
        args += [rid for rid, _c in part]
        conn.execute(
            f"UPDATE remark_templates SET seen_count = CASE id {whens} END,"
            f" updated_at = datetime('now', '+8 hours') WHERE id IN ({marks})", args)
    for i in range(0, len(new_rows), INSERT_CHUNK):
        part = new_rows[i:i + INSERT_CHUNK]
        values = ",".join("(?,?,?,?,?,?)" for _ in part)
        conn.execute(
            "INSERT INTO remark_templates(process, text, slots_json, status, seen_count,"
            f" source_ref) VALUES {values}", [v for row in part for v in row])
    inserted, updated = len(new_rows), len(items)
    if inserted or updated:
        conn.commit()
    by_process = Counter(p for (p, _t) in counter)
    return {
        "unique": len(counter),
        "inserted": inserted,
        "updated": updated,
        "by_process": dict(by_process.most_common()),
    }
