"""客户档案的读写层（建档、按名字或别名找客户）。

资料源（链接客户文件夹）那一半 2026-10-04 删了（用户「全部按建议删」，D6）：
2026-09-15 用户「把整个应用里面所有链接本地盘的接口全都弃用」之后，设置页「数据源」与
对话页横幅都已撤掉，`DataSource` 与增删改查、`mark_scanned`、`sources_banner_text`
从那天起一处调用都没有。当时 `data_sources` 表与 `customer_overview` 按客户名筛文件时那条子查询还留着
（老机器上 2026-09-05～09-15 之间链接过的文件夹，`files.source_id` 可能还指着它）。
2026-10-05 只读实测公司库：`erpf_data_sources` 0 行、`files.source_id` 有值的 0 行——子查询拿掉、表从建表与核对
名单里退役（`bll/store/db.py` 文件头「退役的五张表」），共库上那张由用户自己删。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field


@dataclass
class Customer:
    id: int
    name: str
    short_name: str = ""
    aliases: list[str] = field(default_factory=list)
    note: str = ""


# ---------------------------------------------------------------- 客户

def upsert_customer(conn: sqlite3.Connection, name: str, *,
                    short_name: str = "", aliases: list[str] | None = None,
                    note: str = "") -> int:
    """按客户名建档（已存在则补齐别名，不覆盖已有信息）。"""
    name = (name or "").strip()
    if not name:
        raise ValueError("客户名不能为空")
    row = conn.execute("SELECT id, aliases_json FROM customers WHERE name = ?",
                       (name,)).fetchone()
    if row is not None:
        cid = int(row["id"])
        if aliases:
            old = set(json.loads(row["aliases_json"] or "[]"))
            merged = sorted(old | {a.strip() for a in aliases if a.strip()})
            conn.execute("UPDATE customers SET aliases_json = ? WHERE id = ?",
                         (json.dumps(merged, ensure_ascii=False), cid))
            conn.commit()
        return cid
    cur = conn.execute(
        "INSERT INTO customers(name, short_name, aliases_json, note) VALUES(?,?,?,?)",
        (name, short_name,
         json.dumps(sorted({a.strip() for a in (aliases or []) if a.strip()}),
                    ensure_ascii=False),
         note))
    conn.commit()
    return int(cur.lastrowid)


def load_customers(conn: sqlite3.Connection) -> list[Customer]:
    rows = conn.execute(
        "SELECT id, name, short_name, aliases_json, note FROM customers ORDER BY name"
    ).fetchall()
    return [
        Customer(id=int(r["id"]), name=r["name"], short_name=r["short_name"],
                 aliases=json.loads(r["aliases_json"] or "[]"), note=r["note"])
        for r in rows
    ]


def find_customer(conn: sqlite3.Connection, text: str) -> Customer | None:
    """按名字或别名找客户（用于把料单里的客户写法折到标准客户）。"""
    text = (text or "").strip()
    if not text:
        return None
    for c in load_customers(conn):
        if text == c.name or text == c.short_name or text in c.aliases:
            return c
    # 退一步做包含匹配（料单里常写简称）
    for c in load_customers(conn):
        if c.name and (c.name in text or text in c.name):
            return c
    return None
