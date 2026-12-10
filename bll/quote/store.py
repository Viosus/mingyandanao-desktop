"""报价单的存取（2026-10-21 独立报价功能 P1）：`quote_docs`（报价单）与 `quote_versions`（每存一版一行）。

口径：
- **建单时把每一片的输入存成快照**（`inputs_json`）：料单后来改了，已经报出去的价不该跟着变。
- **本单改动**（`overrides_json`）是参数 / 输入的 key → 新值，跟着报价单走；存一版时连同那一版完整的计算明细
  （`ledger_json`）与口径快照（`params_json`：舍入、起算面积、价目表编号与名字、算法版本）一起存，只增不改。
- **两张都是可选表**：公司库上管理员没建之前，这里抛 `QuoteStoreUnavailable`，说清是哪两张表；
  挂在订单上的报价照旧存进 `quotes` / `quote_lines`（`service.save` 两边都写）。

纯 bll、零 Qt（铁律 9）。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from bll.quote_core import Ledger, QuoteItem

TABLES = ("quote_docs", "quote_versions")
SOURCE_ZH = {"paste": "粘贴的规格", "order": "订单料单", "drawing": "图纸", "chat": "明言AI", "mobile": "手机",
             "file": "放进来的文件"}
STATUS_ZH = {"draft": "草稿", "confirmed": "已确认", "sent": "已发客户", "ordered": "已转订单"}


class QuoteStoreUnavailable(Exception):
    """报价单那两张表用不了（没建、没授权）。`str()` 是给人看的中文原因。"""


def _said(exc: Exception) -> str:
    return str(exc).lower()


def is_missing_table(exc: Exception) -> bool:
    said = _said(exc)
    return any(t in said for t in TABLES) and ("no such table" in said or "doesn't exist" in said or "1146" in said)


def is_denied(exc: Exception) -> bool:
    said = _said(exc)
    return any(t in said for t in TABLES) and ("1142" in said or "denied" in said)


def _wrap(exc: Exception):
    if is_missing_table(exc):
        return QuoteStoreUnavailable("公司库里还没有报价单的两张表（erpf_quote_docs、erpf_quote_versions），报价单存不进去。")
    if is_denied(exc):
        return QuoteStoreUnavailable("没有报价单那两张表（erpf_quote_docs、erpf_quote_versions）的权限，报价单存不进去。")
    return None


@dataclass
class QuoteDoc:
    id: int | None = None
    title: str = ""
    customer: str = ""
    order_id: int | None = None
    source: str = "paste"
    status: str = "draft"
    owner: str = ""
    price_book_id: int | None = None
    items: list[QuoteItem] = field(default_factory=list)
    overrides: dict = field(default_factory=dict)
    whole_items: list[dict] = field(default_factory=list)
    discount: str | None = None
    confirmed: list[str] = field(default_factory=list)
    note: str = ""
    #: 原件：图纸 / 图片那份文件在本机哪儿，粘贴进来的规格原文
    source_path: str = ""
    source_text: str = ""
    #: 报价页「要报价的文件」框里那几份（2026-10-22）：[{"path", "name"}]。再打开这份时放回框里（这台电脑上有的那几份）
    source_files: list = field(default_factory=list)
    #: 这一份选用哪家的原片价（2026-12-02，`quote_core.prices`；空 = 价表里没写厂家的那几格）。存在 extras_json，零 DDL
    raw_supplier: str = ""
    #: 这一份每一类材料选的品牌（2026-12-04 流动价格表）：{类别键: 品牌名}；某一条单换的：{条目 key: {类别键: 品牌名}}
    brands: dict = field(default_factory=dict)
    item_brands: dict = field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""
    #: extras_json 里认不得的键（以后的版本加的）：原样存回去，别一存就抹掉（2026-12-04）
    extras_rest: dict = field(default_factory=dict)

    def extras(self) -> dict:
        out = dict(self.extras_rest)
        out.update({"whole_items": list(self.whole_items), "discount": self.discount,
                    "source_path": self.source_path, "source_text": self.source_text,
                    "source_files": [dict(f) for f in self.source_files if isinstance(f, dict)],
                    "raw_supplier": self.raw_supplier,
                    "brands": {str(k): str(v) for k, v in self.brands.items() if str(v or "").strip()},
                    "item_brands": {str(k): {str(c): str(b) for c, b in (v or {}).items() if str(b or "").strip()}
                                    for k, v in self.item_brands.items() if isinstance(v, dict) and v}})
        return out


def _loads(text, default):
    try:
        got = json.loads(text or "")
    except (TypeError, ValueError):
        return default
    return got if isinstance(got, type(default)) else default


def _row_to_doc(r) -> QuoteDoc:
    r = dict(r)
    extras = _loads(r.get("extras_json"), {})
    return QuoteDoc(
        id=int(r["id"]), title=str(r.get("title") or ""), customer=str(r.get("customer") or ""),
        order_id=r.get("order_id"), source=str(r.get("source") or ""), status=str(r.get("status") or "draft"),
        owner=str(r.get("owner") or ""), price_book_id=r.get("price_book_id"),
        items=[QuoteItem.from_dict(d) for d in _loads(r.get("inputs_json"), []) if isinstance(d, dict)],
        overrides={str(k): str(v) for k, v in _loads(r.get("overrides_json"), {}).items()},
        whole_items=[w for w in (extras.get("whole_items") or []) if isinstance(w, dict)],
        discount=None if extras.get("discount") in (None, "") else str(extras.get("discount")),
        confirmed=[str(k) for k in _loads(r.get("confirmed_json"), [])],
        note=str(r.get("note") or ""), source_path=str(extras.get("source_path") or ""),
        source_text=str(extras.get("source_text") or ""),
        source_files=[f for f in (extras.get("source_files") or []) if isinstance(f, dict) and f.get("path")],
        raw_supplier=str(extras.get("raw_supplier") or ""),
        brands={str(k): str(v) for k, v in (extras.get("brands") or {}).items()} if isinstance(extras.get("brands"), dict)
        else {},
        item_brands={str(k): {str(c): str(b) for c, b in v.items()} for k, v in (extras.get("item_brands") or {}).items()
                     if isinstance(v, dict)} if isinstance(extras.get("item_brands"), dict) else {},
        extras_rest={k: v for k, v in extras.items() if k not in _EXTRAS_KNOWN},
        created_at=str(r.get("created_at") or ""),
        updated_at=str(r.get("updated_at") or ""))


#: extras_json 里这一版认得的键（别的原样带着）
_EXTRAS_KNOWN = frozenset({"whole_items", "discount", "source_path", "source_text", "source_files", "raw_supplier",
                           "brands", "item_brands"})


def _doc_values(doc: QuoteDoc) -> tuple:
    return (doc.title, doc.customer, doc.order_id, doc.source, doc.status, doc.owner, doc.price_book_id,
            json.dumps([i.to_dict() for i in doc.items], ensure_ascii=False),
            json.dumps(doc.overrides, ensure_ascii=False), json.dumps(doc.extras(), ensure_ascii=False),
            json.dumps(list(doc.confirmed), ensure_ascii=False), doc.note)


def create_doc(conn: sqlite3.Connection, doc: QuoteDoc) -> int:
    try:
        cur = conn.execute(
            "INSERT INTO quote_docs(title, customer, order_id, source, status, owner, price_book_id, inputs_json,"
            " overrides_json, extras_json, confirmed_json, note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", _doc_values(doc))
        conn.commit()
    except Exception as exc:  # noqa: BLE001 - 表没建 / 没权限说人话，别的原样抛
        wrapped = _wrap(exc)
        if wrapped is not None:
            raise wrapped from exc
        raise
    doc.id = int(cur.lastrowid)
    return doc.id


def update_doc(conn: sqlite3.Connection, doc: QuoteDoc) -> None:
    if doc.id is None:
        raise ValueError("这份报价单还没存过")
    try:
        conn.execute(
            "UPDATE quote_docs SET title = ?, customer = ?, order_id = ?, source = ?, status = ?, owner = ?,"
            " price_book_id = ?, inputs_json = ?, overrides_json = ?, extras_json = ?, confirmed_json = ?, note = ?,"
            " updated_at = datetime('now', '+8 hours') WHERE id = ?", _doc_values(doc) + (int(doc.id),))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        wrapped = _wrap(exc)
        if wrapped is not None:
            raise wrapped from exc
        raise


def get_doc(conn: sqlite3.Connection, doc_id: int) -> QuoteDoc | None:
    try:
        row = conn.execute("SELECT * FROM quote_docs WHERE id = ?", (int(doc_id),)).fetchone()
    except Exception as exc:  # noqa: BLE001
        wrapped = _wrap(exc)
        if wrapped is not None:
            raise wrapped from exc
        raise
    return _row_to_doc(row) if row else None


def find_doc_for_order(conn: sqlite3.Connection, order_id: int) -> int | None:
    """挂在这一单上的、最近改过的那份报价单编号；没有回 None。表没建也回 None（调用方照样能新建一份不存的）。"""
    try:
        row = conn.execute("SELECT id FROM quote_docs WHERE order_id = ? ORDER BY updated_at DESC, id DESC LIMIT 1",
                           (int(order_id),)).fetchone()
    except Exception as exc:  # noqa: BLE001
        if _wrap(exc) is not None:
            return None
        raise
    return int(row[0]) if row else None


def list_docs(conn: sqlite3.Connection, *, limit: int = 200, owner: str | None = None) -> list[dict]:
    """报价单一览（新的在前）：编号、标题、客户、来源、状态、最新版本号与合计、几条确认了。"""
    where, args = "", []
    if owner is not None:
        where, args = " WHERE d.owner = ?", [owner]
    try:
        # 一条查询带出最新那一版（公司库上一份一查就是几百个来回，2026-10-04 卡顿那一轮的教训）
        rows = [dict(r) for r in conn.execute(
            "SELECT d.id, d.title, d.customer, d.order_id, d.source, d.status, d.owner, d.inputs_json,"
            " d.confirmed_json, d.updated_at, v.version, v.total_amount, v.needs_input_count, v.below_floor"
            " FROM quote_docs d LEFT JOIN quote_versions v ON v.doc_id = d.id AND v.version ="
            " (SELECT MAX(v2.version) FROM quote_versions v2 WHERE v2.doc_id = d.id)"
            + where + " ORDER BY d.updated_at DESC, d.id DESC LIMIT ?",
            args + [max(1, min(int(limit), 1000))])]
    except Exception as exc:  # noqa: BLE001
        wrapped = _wrap(exc)
        if wrapped is not None:
            raise wrapped from exc
        raise
    out = []
    for r in rows:
        items = _loads(r.pop("inputs_json"), [])
        confirmed = {str(k) for k in _loads(r.pop("confirmed_json"), [])}
        keys = {str(i.get("key")) for i in items if isinstance(i, dict)}
        r.update(items=len(keys), confirmed=len(keys & confirmed))
        out.append(r)
    return out


def delete_doc(conn: sqlite3.Connection, doc_id: int) -> bool:
    try:
        conn.execute("DELETE FROM quote_versions WHERE doc_id = ?", (int(doc_id),))
        cur = conn.execute("DELETE FROM quote_docs WHERE id = ?", (int(doc_id),))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        wrapped = _wrap(exc)
        if wrapped is not None:
            raise wrapped from exc
        raise
    return (cur.rowcount or 0) > 0


def save_version(conn: sqlite3.Connection, doc_id: int, ledger: Ledger, params: dict, *,
                 created_by: str = "", note: str = "") -> tuple[int, int]:
    """存一版（只增不改）。返回 (这一版的 id, 版本号)。"""
    nodes = ledger.nodes
    pieces = sum(int(nodes[f"{k}:qty"].value) for k in ledger.items
                 if f"{k}:qty" in nodes and nodes[f"{k}:qty"].value is not None)
    area = sum((nodes[f"{k}:area"].display() for k in ledger.items
                if f"{k}:area" in nodes and nodes[f"{k}:area"].value is not None), start=0)
    total = ledger.total
    below = sum(1 for n in nodes.values() if "below_floor" in n.flags)
    try:
        row = conn.execute("SELECT COALESCE(MAX(version), 0) FROM quote_versions WHERE doc_id = ?",
                           (int(doc_id),)).fetchone()
        version = int(row[0]) + 1
        cur = conn.execute(
            "INSERT INTO quote_versions(doc_id, version, ledger_json, params_json, total_amount, total_area_m2,"
            " pieces, needs_input_count, below_floor, created_by, note) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (int(doc_id), version, json.dumps(ledger.to_dict(), ensure_ascii=False),
             json.dumps(params, ensure_ascii=False, default=str), None if total is None else float(total),
             float(area), pieces, len(ledger.missing_items()), below, created_by, note))
        conn.execute("UPDATE quote_docs SET updated_at = datetime('now', '+8 hours') WHERE id = ?", (int(doc_id),))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        wrapped = _wrap(exc)
        if wrapped is not None:
            raise wrapped from exc
        raise
    return int(cur.lastrowid), version


def list_versions(conn: sqlite3.Connection, doc_id: int) -> list[dict]:
    try:
        return [dict(r) for r in conn.execute(
            "SELECT id, version, total_amount, total_area_m2, pieces, needs_input_count, below_floor, created_by,"
            " note, created_at FROM quote_versions WHERE doc_id = ? ORDER BY version DESC", (int(doc_id),))]
    except Exception as exc:  # noqa: BLE001
        wrapped = _wrap(exc)
        if wrapped is not None:
            raise wrapped from exc
        raise


def load_version(conn: sqlite3.Connection, version_id: int) -> tuple[Ledger, dict, dict] | None:
    """(那一版的计算明细, 口径快照, 抬头那几格)。"""
    try:
        row = conn.execute("SELECT * FROM quote_versions WHERE id = ?", (int(version_id),)).fetchone()
    except Exception as exc:  # noqa: BLE001
        wrapped = _wrap(exc)
        if wrapped is not None:
            raise wrapped from exc
        raise
    if row is None:
        return None
    r = dict(row)
    ledger = Ledger.from_dict(_loads(r.get("ledger_json"), {}))
    params = _loads(r.get("params_json"), {})
    head = {k: r.get(k) for k in ("id", "doc_id", "version", "total_amount", "total_area_m2", "pieces",
                                  "needs_input_count", "below_floor", "created_by", "note", "created_at")}
    return ledger, params, head
