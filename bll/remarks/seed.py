"""话术库种子入库核心：任务单备注 → 拆条 → 去重计数 → 槽位抽取 → remark_templates。

status 口径：种子来自真实生产任务单（ERP 已放行过的话术），入库标 'seed'（可直接用于
检索与生成参考）；对话/新文件进来的新话术标 'pending'（待运营部在词典页确认）。
"""

from __future__ import annotations

import json
import sqlite3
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


def seed_templates(conn: sqlite3.Connection, sheets: list[TaskSheet]) -> dict:
    """种子入库（幂等：已存在的 (process, text) 只更新 seen_count 取大值）。返回统计。"""
    counter, first_ref = collect_entries(sheets)
    inserted = updated = 0
    for (process, text), count in counter.items():
        slots = extract_slots(process, text)
        row = conn.execute(
            "SELECT id, seen_count FROM remark_templates WHERE process = ? AND text = ?",
            (process, text),
        ).fetchone()
        if row is not None:
            if count > row["seen_count"]:
                conn.execute(
                    "UPDATE remark_templates SET seen_count = ?,"
                    " updated_at = datetime('now', 'localtime') WHERE id = ?",
                    (count, row["id"]),
                )
                updated += 1
            continue
        conn.execute(
            "INSERT INTO remark_templates(process, text, slots_json, status, seen_count,"
            " source_ref) VALUES(?,?,?,?,?,?)",
            (process, text, json.dumps(slots, ensure_ascii=False), "seed", count,
             first_ref[(process, text)]),
        )
        inserted += 1
    conn.commit()
    by_process = Counter(p for (p, _t) in counter)
    return {
        "unique": len(counter),
        "inserted": inserted,
        "updated": updated,
        "by_process": dict(by_process.most_common()),
    }
