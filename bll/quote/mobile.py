"""手机报价：手机 App 交来的明细 / 规格 → 报价单 → 交回手机看的样子（2026-12-04 报价改版第 8 条「手机版的功能也要跟上」）。

手机 App → 手机服务端（销售仓）→ 本机网页版进程的桥（`web/server/routers/quote_bridge.py`）→ 这里。手机服务端从此不自己算价
（它原来那一套 `server/quote.py` + 本地 `price_list` 不再用）：App 的报价页、录音时的实时报价卡、导出合同三处都调同一条
`compute`，算价判据全在 `bll/quote_core`（电脑版、网页版同一份）。

**无状态**：一次请求建一份 `QuoteSession`、算完就丢（手机端自己记着交过什么）；存成报价文件那一下照电脑版 `service.save`。

交给手机的样子（`view_of`，契约 `quote_view`）：
```
{ok, said, doc_id|null, title, customer, profit, brands: [brand_choice], total_yuan|null, total_text, missing, warnings,
 lines: [{key, seq|null, no, config, width_mm, height_mm, qty, area_m2|null, unit_price|null, base|null, extras|null,
          amount|null, reason, brands: {类别键: 品牌名}, profit}],
 view: 计算明细（按账号等级裁过的销售版，`quote_text.annotate` 过）}
```
- 数一律是字符串（保留原样的小数位）或 null；算不出的那一行 `amount` 为 null、`reason` 是缺什么（从计算明细里往下找第一格写着缺什么的）。
- `brands` 只有名字没有价（看不到成本价的人也能选品牌）；`profit` 是这一单的利润系数那一格（没填是本厂缺省）。
- `total_yuan` 有一行算不出就是 null（铁律 3，合计不给）。

明细从哪来（`items_from_order_items`，在 `bll/quote/inputs.py`）：手机的 `order_item`（编号、规格原文、宽高、数量、备注与工艺说明），
或一段规格文字（`inputs.parse_pasted`，同报价页「规格」那一格）。纯 bll、零 Qt。
"""

from __future__ import annotations

from bll.quote import service
from bll.quote.session import QuoteSession
from bll.widgets import quote_text as qt

#: 交上来的明细最多几行（量级保护，不是厂方限值）
MAX_LINES = 500
NO_LINES = "没有要报价的明细。"
TOO_MANY = f"一次最多报 {MAX_LINES} 行。"
#: 手机上没起名的报价单叫什么
DEFAULT_TITLE = "手机报价"


def _s(value) -> str | None:
    return None if value is None else str(value)


def _reason(ledger, key: str) -> str:
    """这一行为什么算不出：从它往下找第一格写着缺什么的（深的优先，那才是原因）。"""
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


def _value(ledger, key: str) -> str | None:
    node = ledger.nodes.get(key)
    if node is None or node.value is None:
        return None
    return str(node.display())


def session_for(conn, *, items, customer: str = "", title: str = "", brands: dict | None = None,
                item_brands: dict | None = None, profit: str = "", item_profit: dict | None = None,
                role: str = "basic", doc_id: int | None = None) -> tuple[QuoteSession, str]:
    """建一份报价、算好。回 (那一份, 一句：品牌 / 利润系数核不过的原因，空 = 都好)。

    `doc_id` 给了就是在存过的那一份上换明细（再存是它的新一版）；`brands` / `item_brands` 是 {类别键: 品牌名}，
    `profit` / `item_profit` 是利润系数（空 = 本厂缺省 / 跟这一单）。"""
    s = QuoteSession()
    s.set_role(role)
    items = list(items or [])
    if doc_id is not None:
        ok, said, _files = s.open_doc(conn, int(doc_id), exists=lambda _p: False, where="手机上")
        if not ok:
            return s, said
        service.replace_items(s.doc, items)
        if customer:
            s.doc.customer = customer.strip()
        if title:
            s.doc.title = title.strip()
    else:
        s.doc = service.new_from_items(items, source="paste", title=(title or "").strip() or DEFAULT_TITLE,
                                       customer=(customer or "").strip())
    s.from_box = False
    s.compute(conn, reload_tables=True)
    why = ""
    if brands:
        _c, why = s.set_brands(conn, dict(brands))
    for key, picks in (item_brands or {}).items():
        if why:
            break
        if picks:
            _c, why = s.set_brands(conn, dict(picks), item_key=str(key))
    if not why and str(profit or "").strip():
        _c, why = s.set_profit(conn, str(profit))
    for key, text in (item_profit or {}).items():
        if why:
            break
        if str(text or "").strip():
            _c, why = s.set_item_profit(conn, str(key), str(text))
    return s, why


def view_of(s: QuoteSession, *, said: str = "", ok: bool = True) -> dict:
    """交给手机看的样子（见模块文件头）。"""
    doc = s.doc
    if doc is None or s.computed is None:
        return {"ok": False, "said": said or NO_LINES, "doc_id": None, "title": "", "customer": "", "profit": "",
                "brands": [], "total_yuan": None, "total_text": "", "missing": 0, "warnings": "", "lines": [], "view": {}}
    ledger = s.computed.ledger
    lines = []
    for item, key in zip(doc.items, ledger.items):
        node = ledger.nodes.get(key)
        k = f"item:{item.key}"
        amount = None if node is None or node.value is None else str(node.display())
        seq = None
        if item.source is not None and str(item.source.ref or "").startswith("mobile#"):
            try:
                seq = int(str(item.source.ref).split("#", 1)[1])
            except ValueError:
                seq = None
        lines.append({
            "key": item.key, "seq": seq, "no": item.glass_no, "config": item.config,
            "width_mm": _s(item.width_mm), "height_mm": _s(item.height_mm), "qty": item.qty,
            "area_m2": _value(ledger, f"{k}:area"), "unit_price": _value(ledger, f"{k}:unit_price"),
            "base": _value(ledger, f"{k}:base"), "extras": _value(ledger, f"{k}:extras"),
            "amount": amount, "reason": "" if amount is not None else _reason(ledger, key),
            "brands": dict(doc.item_brands.get(item.key) or {}),
            "profit": s.item_profit_text(item.key),
        })
    total = ledger.total
    return {
        "ok": bool(ok), "said": said, "doc_id": doc.id, "title": doc.title, "customer": doc.customer,
        "profit": s.profit_text(), "brands": s.brand_rows(),
        "total_yuan": None if total is None else str(total), "total_text": s.total_text(),
        "missing": s.missing_count(), "warnings": s.warnings_line(), "lines": lines,
        "view": qt.annotate(s.view()),
    }


__all__ = ["MAX_LINES", "NO_LINES", "TOO_MANY", "session_for", "view_of"]
