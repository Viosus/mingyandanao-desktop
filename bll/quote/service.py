"""报价单的业务流程（2026-10-21 独立报价功能 P1）：建单、算、本单改、确认、存版、转订单。

电脑上的报价页、明言AI 的报价工具都走这里（销售服务端用同一份 `quote_core`，自己的这一层在服务端）。

口径（计划第四、五节，2026-10-21 用户批）：
- **算**：本厂资料 + 价目表 + 成本模型 + 这份报价单的输入快照 + 本单改动 → `quote_core.build_ledger`。
- **本单改**：只许改计算明细里 `editable` 的那几格（`quote_core.views.can_edit`：销售改单价、让价、整单项；
  起算面积、附加单价、成本参数只有管理员）。改的值存进报价单的 `overrides`，下次一开照样在。
- **底价**：单价低于底价的那一行标红；存版要管理员（销售存不下，说清是哪几行）。不自动改价。
- **确认**：每一条（一片 / 一种玻璃）要人点「已确认」；图纸、扫描件读出来的数恒要人看（铁律 1）。
  没全部确认、有算不出的行、有低于底价的行 → 不能转订单（`release_problems`）。
  2026-10-22 起**没全部确认也存不下**（用户：「逐条已确认才能存」）；每一格都写在原件上的条目
  （Excel 料单、规格文字、订单料单）一建就勾上（`auto_confirm`），要人勾的只剩图纸上程序数出来的。
- **存版**：报价单挂着订单时，`quotes` / `quote_lines` 那边也存一版（出合同、出订单、阶段角标还读那边）。
  报价单那两张表没建时，挂订单的照旧存进老表并说清，不挂订单的存不了、说清是哪两张表。
- **更改记录不记价钱**（谁都看得到）：只记谁、哪一版、哪一格。

纯 bll、零 Qt（铁律 9）。
"""

from __future__ import annotations

import sqlite3
import sys
from dataclasses import dataclass, field

from bll.pricing import engine
from bll.quote import store
from bll.quote.store import QuoteDoc, QuoteStoreUnavailable
from bll.quote_core import Ledger, QuoteItem, Tables, build_ledger, can_edit, diff_ledgers
from bll.quote_core.num import D


def _log(msg: str) -> None:
    print(f"[quote] {msg}", file=sys.stderr, flush=True)


def current_role() -> str:
    """当前账号在报价里的等级：admin / pro / basic。判不出一律 basic（只给最少的）。"""
    try:
        from bll.auth.service import can_admin, can_see_price
        if can_admin():
            return "admin"
        if can_see_price():
            return "pro"
    except Exception as exc:  # noqa: BLE001 - 判不出按最低
        _log(f"判账号等级失败：{exc!r}")
    return "basic"


def actor() -> str:
    try:
        from bll.store.changelog import actor_name
        return actor_name()
    except Exception:  # noqa: BLE001
        return ""


# ---------------------------------------------------------------- 建单

def new_from_order(conn: sqlite3.Connection, order_id: int, *, owner: str = "") -> QuoteDoc:
    """从一单的料单建一份报价单（全部料单，同一批的两种写法只留一份）。不落库。"""
    row = conn.execute("SELECT order_no, customer, project_name FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        raise ValueError("没有这个订单。")
    _ids, _dropped, lines = engine.material_lists_for_quote(conn, int(order_id))
    params = engine.load_quote_params(conn=conn)
    items = engine.items_from_lines(lines, prefer_given_area=params.rounding == "area_first")
    for it in items:
        # 编号、备注里读出的孔夹、半径那几格的出处照留（2026-12-03；原先整个换掉，「门夹种类程序推、要人勾」丢了）
        it.status = {**it.status, **{k: "原件" for k in ("qty", "width", "height", "area")}}
    no = str(row["order_no"] or "")
    title = (" ".join(p for p in (str(row["project_name"] or ""), no) if p)
             or str(row["customer"] or "").strip() or "订单（订单号未提供）")
    doc = QuoteDoc(title=title, customer=str(row["customer"] or ""), order_id=int(order_id), source="order",
                   owner=owner or actor(), items=items)
    auto_confirm(doc)
    return doc


def new_from_items(items: list[QuoteItem], *, source: str, title: str = "", customer: str = "",
                   owner: str = "", order_id: int | None = None) -> QuoteDoc:
    """从粘贴的规格 / 图纸 / 对话交来的输入建一份报价单。不落库。每一格都写在原件上的条目直接勾上（`auto_confirm`）。"""
    doc = QuoteDoc(title=title or "新报价单", customer=customer, source=source, owner=owner or actor(),
                   items=list(items), order_id=order_id)
    auto_confirm(doc)
    return doc


def replace_items(doc: QuoteDoc, items: list[QuoteItem]) -> None:
    """换条目（报价页框里的文件、规格变了，2026-10-22）：客户、名称、整单项、让价照留；
    本单改过的数、已确认的勾**只留内容没变的那几条**（`QuoteItem.to_dict` 逐条比）——一条的尺寸变了，
    原先在它上面改的单价、点的「已确认」都不该还算数。每一格都写在原件上的新条目照样直接勾上。"""
    old = {i.key: i.to_dict() for i in doc.items}
    keep = {i.key for i in items if old.get(i.key) == i.to_dict()}
    doc.items = list(items)
    doc.confirmed = [k for k in doc.confirmed if k in keep]
    doc.overrides = {k: v for k, v in doc.overrides.items()
                     if not k.startswith("item:") or k.split(":")[1] in keep}
    doc.item_brands = {k: v for k, v in doc.item_brands.items() if k in keep}
    auto_confirm(doc)


# ---------------------------------------------------------------- 算

@dataclass
class Computed:
    ledger: Ledger
    steps: dict
    meta: dict
    params: object = None
    warnings: list[str] = field(default_factory=list)


def _customer_id(conn: sqlite3.Connection, name: str) -> int | None:
    name = (name or "").strip()
    if not name:
        return None
    row = conn.execute("SELECT id FROM customers WHERE name = ?", (name,)).fetchone()
    return int(row["id"]) if row else None


def compute(conn: sqlite3.Connection, doc: QuoteDoc, *, extra_overrides: dict | None = None,
            tables: Tables | None = None) -> Computed:
    """按这份报价单现在的输入与本单改动搭计算明细（不落库）。`extra_overrides`：「如果……」副本用，不进报价单。"""
    params = engine.load_quote_params(discount=doc.discount, whole_items=doc.whole_items,
                                      raw_supplier=doc.raw_supplier, conn=conn, brands=doc.brands,
                                      item_brands=doc.item_brands)
    if tables is None:
        tables = engine.load_tables(conn, order_id=doc.order_id, price_book_id=doc.price_book_id,
                                    customer_id=_customer_id(conn, doc.customer))
    overrides = dict(doc.overrides)
    overrides.update(extra_overrides or {})
    ledger, steps = build_ledger(doc.items, tables, params, overrides=overrides, today=engine._today())
    meta = {"book": tables.book, "items": doc.items, "tables": tables, "material_list_ids": [], "dropped": 0}
    return Computed(ledger=ledger, steps=steps, meta=meta, params=params, warnings=list(ledger.warnings))


def params_snapshot(c: Computed) -> dict:
    """存进那一版的口径快照（价目表后来改了，旧版照样摊得开、说得清当时按什么算的）。"""
    p = c.params
    book = c.meta.get("book") or {}
    from bll.quote_core import CORE_VERSION
    return {
        "core_version": CORE_VERSION, "rounding": getattr(p, "rounding", ""),
        "area_decimals": getattr(p, "area_decimals", None), "amount_decimals": getattr(p, "amount_decimals", None),
        "area_step_m2": _s(getattr(p, "area_step_m2", None)), "min_area_m2": _s(getattr(p, "min_area_m2", None)),
        "start_price": _s(getattr(p, "start_price", None)),
        "max_discount_percent": _s(getattr(p, "max_discount_percent", None)),
        "book_id": book.get("id"), "book_name": book.get("name"),
        "whole_items": list(getattr(p, "whole_items", []) or []), "discount": _s(getattr(p, "discount", None)),
        "raw_supplier": str(getattr(p, "raw_supplier", "") or ""),
        # 2026-12-04：这一版选的品牌与利润系数（价表后来改了，旧版照样说得清当时按哪家、按多少系数算的）
        "brands": dict(getattr(p, "brands", {}) or {}), "item_brands": dict(getattr(p, "item_brands", {}) or {}),
        "profit": _s(_profit_used(c)),
    }


def _profit_used(c: Computed):
    """这一版用的利润系数（框里填的，没填是本厂缺省）。没有走成本模型的行就没有。"""
    node = c.ledger.nodes.get("coef:profit")
    return None if node is None else node.value


def _s(value):
    return None if value is None else str(value)


def why_missing(ledger: Ledger, key: str) -> str:
    """这一行（或哪一个节点）为什么算不出：从它往下找第一格写着缺什么的（深的优先，那才是原因）。

    手机报价（`bll/quote/mobile.py`，2026-12-04）与约定价页的试算（`bll/quote/trial.py`，2026-12-06）同用这一份；
    原先是 `mobile._reason`。找不到写着原因的就回「算不出」。"""
    seen: set = set()

    def walk(k: str) -> str:
        if k in seen:
            return ""
        seen.add(k)
        node = ledger.nodes.get(k)
        if node is None or node.value is not None:
            return ""
        for a in node.args:
            got = walk(a[1:] if a.startswith("-") else a)
            if got:
                return got
        return node.missing or ""

    return walk(key) or "算不出"


# ---------------------------------------------------------------- 本单改

def set_value(doc: QuoteDoc, ledger: Ledger, key: str, text: str, *, role: str) -> str:
    """本单改一格。成了回空串，改不了回原因（中文）。调用方改完重算。"""
    node = ledger.nodes.get(key)
    if node is None:
        return "计算明细里没有这一格。"
    if not node.edit:
        return f"「{node.name}」不能在报价里改。"
    if not can_edit(node, role):
        return f"「{node.name}」只有管理员能改。"
    value = D(text)
    if value is None:
        return f"「{str(text).strip()}」不是数。"
    if value < 0:
        return f"「{node.name}」不能是负数。"
    if node.kind == "input" and node.unit in ("片", "个") and value != value.to_integral_value():
        return f"「{node.name}」要是整数。"
    doc.overrides[key] = str(value)
    return ""


def reset_value(doc: QuoteDoc, key: str) -> bool:
    return doc.overrides.pop(key, None) is not None


def set_whole_item(doc: QuoteDoc, name: str, amount, *, key: str = "") -> str:
    """加 / 改一项整单项（包装、运费、一次性费用）。金额空 = 删掉这一项。"""
    name = (name or "").strip()
    if not name:
        return "整单项要有名字。"
    key = key or name
    doc.whole_items = [w for w in doc.whole_items if str(w.get("key") or w.get("name")) != key]
    value = D(amount)
    if amount in (None, ""):
        doc.overrides.pop(f"whole:{key}", None)
        return ""
    if value is None or value < 0:
        return f"「{amount}」不是能用的金额。"
    doc.whole_items.append({"key": key, "name": name, "amount": str(value)})
    doc.overrides.pop(f"whole:{key}", None)
    return ""


def set_discount(doc: QuoteDoc, amount) -> str:
    if amount in (None, ""):
        doc.discount = None
        doc.overrides.pop("discount", None)
        return ""
    value = D(amount)
    if value is None or value < 0:
        return f"「{amount}」不是能用的金额。"
    doc.discount = str(value)
    doc.overrides.pop("discount", None)
    return ""


# ---------------------------------------------------------------- 确认与闸门

def confirm_item(doc: QuoteDoc, key: str, yes: bool = True) -> None:
    """人点「已确认」。key 是计算明细里那一行小计的 key（item:…）或输入的 key（…）。"""
    k = key[5:] if key.startswith("item:") else key
    have = set(doc.confirmed)
    if yes:
        have.add(k)
    else:
        have.discard(k)
    doc.confirmed = [i.key for i in doc.items if i.key in have]


#: 要人看过才算数的出处：图纸上程序数的、程序推的（`QuoteItem.status` 里的值）。2026-12-07 多四样：
#: 扫描件 / 图片上抄出来的（`box_items`）、审单读到的、整理功能填的（按订单文件夹报价，`from_folder`）——都不是原件上一个字一个字照抄的
NEEDS_LOOK = ("图纸", "程序推", "扫描件", "图片", "审单", "整理")


def needs_look(item: QuoteItem) -> bool:
    """这一条有没有哪一格不是原件上写着的（图纸上程序数的 / 程序推的），要人勾过才算数。"""
    return any(str(v) in NEEDS_LOOK for v in (item.status or {}).values())


def auto_confirm(doc: QuoteDoc) -> int:
    """每一格都写在原件上的条目直接勾上（2026-10-22 用户：要人点过的是「图纸、扫描件读出来的」）。
    已经勾着的不动；返回这一次勾上了几条。"""
    have = set(doc.confirmed)
    add = [i.key for i in doc.items if i.key not in have and not needs_look(i)]
    if add:
        have.update(add)
        doc.confirmed = [i.key for i in doc.items if i.key in have]
    return len(add)


def confirmed_count(doc: QuoteDoc) -> tuple[int, int]:
    keys = {i.key for i in doc.items}
    return len(keys & set(doc.confirmed)), len(keys)


def below_floor(ledger: Ledger) -> list[str]:
    """单价低于底价的那几行（名字）。"""
    out = []
    for k in ledger.items:
        unit = ledger.nodes.get(f"{k}:unit_price")
        if unit is not None and "below_floor" in unit.flags:
            out.append(ledger.nodes[k].name.replace(" 小计", ""))
    return out


def release_problems(doc: QuoteDoc, ledger: Ledger, *, role: str) -> list[str]:
    """转订单 / 发客户版之前还差什么（空 = 可以）。"""
    out = []
    done, total = confirmed_count(doc)
    if total == 0:
        out.append("没有可报价的明细")
    elif done < total:
        out.append(f"还有 {total - done} 条没确认")
    bad = len(ledger.missing_items())
    if bad:
        out.append(f"{bad} 行算不出价")
    low = below_floor(ledger)
    if low and role != "admin":
        out.append(f"{'、'.join(low[:5])} 单价低于底价")
    return out


# ---------------------------------------------------------------- 存

def _previous_ledger(conn: sqlite3.Connection, doc_id: int) -> Ledger | None:
    try:
        versions = store.list_versions(conn, doc_id)
        if not versions:
            return None
        got = store.load_version(conn, int(versions[0]["id"]))
        return got[0] if got else None
    except Exception as exc:  # noqa: BLE001 - 比不出上一版就不记改了哪几格，照样存
        _log(f"读上一版失败：{exc!r}")
        return None


def save(conn: sqlite3.Connection, doc: QuoteDoc, c: Computed, *, role: str, note: str = "") -> tuple[int | None, str]:
    """存一版。返回 (版本号, 一句结果)。版本号 None = 没存成（结果里是原因）。"""
    from bll.store import changelog

    done, total = confirmed_count(doc)
    if done < total:
        return None, f"还有 {total - done} 条没确认，没存。"
    low = below_floor(c.ledger)
    if low and role != "admin":
        return None, f"{'、'.join(low[:5])} 单价低于底价，要管理员才存得下。"
    who = actor()
    version = None
    store_note = ""
    try:
        if doc.id is None:
            store.create_doc(conn, doc)
            changelog.record(conn, action="quote_create", entity_kind="quote_doc", entity_id=doc.id,
                             order_id=doc.order_id, field=store.SOURCE_ZH.get(doc.source, doc.source),
                             new=doc.title)
        else:
            store.update_doc(conn, doc)
        prev = _previous_ledger(conn, int(doc.id))
        _vid, version = store.save_version(conn, int(doc.id), c.ledger, params_snapshot(c), created_by=who, note=note)
        changelog.record(conn, action="quote_version_save", entity_kind="quote_doc", entity_id=doc.id,
                         order_id=doc.order_id, field=doc.title, note=f"第 {version} 版")
        if prev is not None:
            for row in diff_ledgers(prev, c.ledger):
                if row.get("what") in ("param", "input"):
                    changelog.record(conn, action="quote_param_change", entity_kind="quote_doc", entity_id=doc.id,
                                     order_id=doc.order_id, field=row["name"], note=f"第 {version} 版")
    except QuoteStoreUnavailable as exc:
        if doc.order_id is None:
            return None, f"没存成：{exc}"
        store_note = f"报价单存不进公司库：{exc}"

    if doc.order_id is not None:
        legacy = engine.quote_from_ledger(c.ledger, c.steps, c.meta, order_id=int(doc.order_id))
        _qid, legacy_version = engine.save_quote_versioned(
            conn, legacy, note=f"报价单 {doc.id} 第 {version} 版" if version else "报价单")
        if version is None:
            return legacy_version, f"{store_note}这一版只存进了这一单的报价记录（第 {legacy_version} 版）。"
    return version, f"已存为第 {version} 版。"


def delete(conn: sqlite3.Connection, doc: QuoteDoc) -> str:
    from bll.store import changelog

    if doc.id is None:
        return "这份报价单还没存过。"
    if store.delete_doc(conn, int(doc.id)):
        changelog.record(conn, action="quote_delete", entity_kind="quote_doc", entity_id=doc.id,
                         order_id=doc.order_id, field=doc.title)
        return f"已删除报价单「{doc.title}」。"
    return "这份报价单已经不在了。"


# ---------------------------------------------------------------- 转订单

def to_order(conn: sqlite3.Connection, doc: QuoteDoc, c: Computed, *, role: str) -> tuple[int | None, str]:
    """报价单转成订单：新建一单（2026-10-23 起不出临时号，订单号空着，界面写「未提供」）、把每一行写成一份料单
    （单价与金额取计算明细）。返回 (订单 id, 一句结果)。"""
    from bll.store import changelog, order_ops

    problems = release_problems(doc, c.ledger, role=role)
    if problems:
        return None, "没有转：" + "；".join(problems) + "。"
    if doc.order_id is not None:
        return int(doc.order_id), "这份报价单本来就挂在一个订单上。"
    customer = (doc.customer or "").strip()
    if not customer:
        return None, "没有转：报价单上没写客户。"
    try:
        order_id, no = order_ops.create_order(conn, customer=customer, project_name=doc.title)
    except ValueError as exc:
        return None, f"没有转：{exc}"
    cur = conn.execute("INSERT INTO material_lists(order_id, project_name, has_price, sheet_count) VALUES(?,?,1,1)",
                       (int(order_id), doc.title))
    ml = int(cur.lastrowid)
    nodes = c.ledger.nodes
    rows = []
    for seq, (item, key) in enumerate(zip(doc.items, c.ledger.items), 1):
        unit = nodes.get(f"{key}:unit_price")
        area = nodes.get(f"{key}:area")
        piece = nodes.get(f"{key}:piece_area")
        sub = nodes[key]
        rows.append((ml, "报价单", seq, item.glass_no, item.config, _f(item.width_mm), _f(item.height_mm), item.qty,
                     _f(piece.display()) if piece is not None and piece.value is not None else None,
                     _f(area.display()) if area is not None and area.value is not None else None,
                     _f(unit.value) if unit is not None else None, _f(sub.display()), item.remark))
    conn.executemany(
        "INSERT INTO material_lines(material_list_id, sheet_name, seq, glass_no, product_config, width_mm, height_mm,"
        " qty, piece_area_m2, total_area_m2, unit_price, amount, remark) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    doc.order_id = int(order_id)
    doc.status = "ordered"
    conn.commit()
    try:
        store.update_doc(conn, doc)
    except QuoteStoreUnavailable as exc:
        _log(f"转订单后回写报价单失败：{exc}")
    changelog.record(conn, action="quote_to_order", entity_kind="quote_doc", entity_id=doc.id, order_id=order_id,
                     field=doc.title, new=no)
    return int(order_id), f"已转成订单（订单号 {no or '未提供'}），{len(rows)} 行料单。"


def _f(value):
    return None if value is None else float(value)
