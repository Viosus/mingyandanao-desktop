"""客户与资料源的读写层。

口径（写进 docstring 免得下次又混）：
- `app.yaml` 的 **data_root** = 系统自己的数据盘（erpf.db、cache、exports、
  archive、templates）。**单值**，系统会往里写。
- **data_sources** = 客户资料所在的文件夹（`D:\\客户\\山东冠鲁\\` 之类）。
  **可以挂很多个**，系统**只读扫描，永不写入**。

两者别混：把客户共享盘设成 data_root，系统就会往人家目录里写库和缓存。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Customer:
    id: int
    name: str
    short_name: str = ""
    aliases: list[str] = field(default_factory=list)
    note: str = ""


@dataclass
class DataSource:
    id: int
    label: str
    root_path: str
    customer_id: int | None = None
    customer_name: str = ""
    enabled: bool = True
    scan_mode: str = "manual"
    last_scan_at: str = ""
    last_scan_note: str = ""

    @property
    def exists(self) -> bool:
        """目录当下能不能打开（共享盘断线时为 False）。"""
        try:
            return Path(self.root_path).is_dir()
        except OSError:
            return False

    def status_text(self) -> str:
        """一句中文状态。断线要如实说，不装作正常。"""
        if not self.enabled:
            return "已停用"
        if not self.exists:
            return "连不上——检查网络或盘符是否还在"
        if not self.last_scan_at:
            return "已链接，还没扫描过"
        return f"上次扫描 {self.last_scan_at}"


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


# ---------------------------------------------------------------- 资料源

def add_data_source(conn: sqlite3.Connection, root_path: str | Path, *,
                    label: str = "", customer_name: str = "",
                    scan_mode: str = "manual") -> int:
    """链接一个客户资料文件夹。

    同一个路径重复链接直接返回旧 id（幂等）。**不检查目录是否存在**——共享盘
    此刻可能断着，但链接关系仍该留住，扫描时再如实报连不上。
    """
    root = str(Path(root_path))
    row = conn.execute("SELECT id FROM data_sources WHERE root_path = ?",
                       (root,)).fetchone()
    if row is not None:
        return int(row["id"])

    customer_id = None
    if customer_name.strip():
        customer_id = upsert_customer(conn, customer_name.strip())

    cur = conn.execute(
        "INSERT INTO data_sources(label, root_path, customer_id, enabled, scan_mode)"
        " VALUES(?,?,?,1,?)",
        (label.strip() or Path(root).name, root, customer_id, scan_mode))
    conn.commit()
    return int(cur.lastrowid)


def load_data_sources(conn: sqlite3.Connection, *,
                      only_enabled: bool = False) -> list[DataSource]:
    sql = ("SELECT s.id, s.label, s.root_path, s.customer_id, s.enabled, s.scan_mode,"
           " s.last_scan_at, s.last_scan_note, COALESCE(c.name, '') AS customer_name"
           " FROM data_sources s LEFT JOIN customers c ON c.id = s.customer_id")
    if only_enabled:
        sql += " WHERE s.enabled = 1"
    sql += " ORDER BY s.id"
    return [
        DataSource(
            id=int(r["id"]), label=r["label"], root_path=r["root_path"],
            customer_id=r["customer_id"], customer_name=r["customer_name"],
            enabled=bool(r["enabled"]), scan_mode=r["scan_mode"],
            last_scan_at=r["last_scan_at"], last_scan_note=r["last_scan_note"])
        for r in conn.execute(sql).fetchall()
    ]


def set_source_enabled(conn: sqlite3.Connection, source_id: int, enabled: bool) -> None:
    conn.execute("UPDATE data_sources SET enabled = ? WHERE id = ?",
                 (1 if enabled else 0, source_id))
    conn.commit()


def remove_data_source(conn: sqlite3.Connection, source_id: int) -> str:
    """取消链接。

    **只解除链接，不删任何文件、也不删已入库的单据**——客户目录是只读的，
    已经核对过的数据更不能因为「取消链接」就消失。返回一句中文说明。
    """
    row = conn.execute("SELECT label, root_path FROM data_sources WHERE id = ?",
                       (source_id,)).fetchone()
    if row is None:
        return "这个资料源已经不在了。"
    n = conn.execute("SELECT COUNT(*) FROM files WHERE source_id = ?",
                     (source_id,)).fetchone()[0]
    conn.execute("UPDATE files SET source_id = NULL WHERE source_id = ?", (source_id,))
    conn.execute("DELETE FROM data_sources WHERE id = ?", (source_id,))
    conn.commit()
    tail = f"已入库的 {n} 份单据仍在库里，不受影响。" if n else ""
    return f"已取消链接「{row['label']}」。原文件夹一个字没动，{tail}".rstrip("，") + ""


def mark_scanned(conn: sqlite3.Connection, source_id: int, note: str) -> None:
    conn.execute(
        "UPDATE data_sources SET last_scan_at = datetime('now','localtime'),"
        " last_scan_note = ? WHERE id = ?", (note[:500], source_id))
    conn.commit()


def sources_banner_text(conn: sqlite3.Connection) -> str:
    """对话页那行常驻小字（用户反馈第 10 条）。全都好好的就返回空串。"""
    sources = load_data_sources(conn)
    if not sources:
        return "还没有链接客户资料文件夹——链接之后，料单和合同可以直接从文件夹里拖进来。"
    broken = [s for s in sources if s.enabled and not s.exists]
    if broken:
        names = "、".join(s.label for s in broken[:3])
        more = f"等 {len(broken)} 个" if len(broken) > 3 else ""
        return f"有资料源连不上：{names}{more}。检查网络或盘符是否还在。"
    return ""
