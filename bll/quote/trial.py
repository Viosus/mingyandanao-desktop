"""约定价那一页的「试算」：拿一个规格照这一本价目表算一遍，说清对上了哪条单价、另加了哪几笔（零 Qt、不落库）。

2026-12-06 用户：「基价与加价规则的界面太过于抽象，人类无法理解使用逻辑。」光把每一条读成一句话还不够——
「这几条凑在一起到底怎么算」得能当场试：输入「8超白钢化 1000×2000 2片 打孔2」，回几行：
读到的规格与计费面积 → 单价照编号几（或这一本里没有对上的、按成本模型算）→ 另加了哪几笔 → 小计 → 整单另加 → 合计。

算法不另写：`inputs.parse_pasted`（同报价页「规格」那一格）→ `service.new_from_items` → 指定这一本 → `service.compute`
（同报价页、同明言AI 的照规格试算），这里只是把计算明细里的那几个节点读成话。

**成本层明细对谁都不印**（成本模型的元/吨、取材率、利润系数是内部成本价）：只印过得了 `quote_core.views.visible(node, "sales")`
的节点的名字与值，从不印公式、代入的式子与成本模型的逐步——走成本模型算出的那个单价本身是给客户看的数，照印，下面各层一概不印。
看价闸门在这里再判一次（`books.can_see_price`）。

试的是**这一本**，不管它现在在不在用（停用的、被顶掉的照样照它算）；不在用的那一本，几行的最前面先说一句
「这一本现在没在用：停用。」——报价时挑不到它（判据同 `engine.book_standings`）。**不在有效期的那一本算钱时本来就不用**
（`quote_core.build_ledger` 把它整本放下、全走成本模型），这里照实说「这一本不在有效期，试算没有用它。」，
单价那一行不说成「这一本里没有对上的单价」。

只有数据与结果（铁律 12）；算不出照实说缺什么、合计不给（铁律 3）。
"""

from __future__ import annotations

from bll.pricing import agreed, books, engine
from bll.quote import inputs, service
from bll.quote_core.match import book_in_force
from bll.quote_core.num import text
from bll.quote_core.views import visible

#: 试算那一格看的是哪一种看法（销售版：看得到底价与来源，看不到成本层）
_VIEW = "sales"

NO_SPEC = "没给规格。"
NO_ITEMS = "规格里没读出一条玻璃。"
COST_BOOK = "成本模型价表不在这里试算。"


def _empty(said: str) -> dict:
    return {"ok": False, "said": said, "lines": [], "item_ids": [], "rule_ids": []}


def _money(node) -> str:
    return text(node.display(), 2, group=True)


def _seen(ledger, key: str):
    """这个节点（看得到的才交）。"""
    node = ledger.nodes.get(key)
    if node is None or not visible(node, _VIEW):
        return None
    return node


def _ref_id(node, kind: str) -> int | None:
    """节点出处里的编号：`price_items#12` → 12。"""
    src = node.source
    if src is None or src.kind != kind:
        return None
    try:
        return int(str(src.ref).split("#", 1)[1])
    except (IndexError, ValueError):
        return None


def _dim(value) -> str:
    return "未提供" if value is None else text(value)


def _spec_line(item, ledger, key: str) -> str:
    area = _seen(ledger, f"{key}:area")
    size = f"{_dim(item.width_mm)}×{_dim(item.height_mm)}"
    qty = "片数未提供" if item.qty is None else f"{item.qty} 片"
    head = f"{item.config or '配置未提供'} {size} {qty}"
    if area is None or area.value is None:
        return f"{head}：计费面积算不出"
    return f"{head}：计费面积 {text(area.display())} ㎡"


def _read_something(item) -> bool:
    """这一行读出了东西没有（配置、尺寸、片数、面积一样都没有 = 这一行不是玻璃）。"""
    return bool(item.config or item.qty is not None or item.width_mm is not None or item.height_mm is not None
                or item.piece_area_m2 is not None or item.total_area_m2 is not None)


def book_trial(conn, book_id, text_in: str) -> dict:
    """照这一本价目表试算一个规格（可以几行，一行一种）。不写库。

    回 {"ok": 读没读出玻璃, "said": 一句结果, "lines": [几行], "item_ids": [对上的单价编号], "rule_ids": [加上的费用编号]}。"""
    if not books.can_see_price():
        return _empty(books.price_denied_text())
    spec = str(text_in or "").strip()
    if not spec:
        return _empty(NO_SPEC)
    if book_id is None:
        return _empty(books.NO_BOOK)
    try:
        bid = int(book_id)
    except (TypeError, ValueError):
        return _empty(books.BOOK_GONE)
    standings = engine.book_standings(conn)
    standing = next((b for b in standings if b["id"] == bid), None)
    if standing is None:      # 不在了，或者是成本模型那一本（`book_standings` 不列它）
        return _empty(COST_BOOK if books.is_cost_book(conn, bid) else books.BOOK_GONE)
    items, problems = inputs.parse_pasted(spec)
    if not any(_read_something(i) for i in items):
        return _empty(NO_ITEMS)
    doc = service.new_from_items(items, source="paste")
    doc.price_book_id = bid
    computed = service.compute(conn, doc)
    ledger = computed.ledger
    tables = computed.meta.get("tables")
    item_rows = {int(r["id"]): r for r in (getattr(tables, "items", None) or []) if r.get("id") is not None}
    rule_rows = {int(r["id"]): r for r in (getattr(tables, "rules", None) or []) if r.get("id") is not None}

    today = engine._today()
    skipped = today is not None and not book_in_force(standing, today)    # 同 build_ledger：不在有效期的整本不用
    lines: list = []
    if skipped:
        lines.append("这一本不在有效期，试算没有用它。")
    elif standing["state"] != "used":     # 试算照这一本算，可报价时挑不到它：这件事要说在最前面
        names = {b["id"]: b["name"] for b in standings}
        lines.append(f"这一本现在没在用：{agreed.state_text(standing, names)}。")
    item_ids: list = []
    rule_ids: list = []
    for item, key in zip(doc.items, ledger.items):
        lines.append(_spec_line(item, ledger, key))
        unit_key = f"{key}:unit_price"
        unit = _seen(ledger, unit_key)
        told: set = set()       # 这一条已经说过的原因（单价算不出，小计跟着算不出：同一句不说两遍）
        if unit is None or unit.value is None:
            why = service.why_missing(ledger, unit_key)
            told.add(why)
            lines.append(f"单价算不出：{why}")
        else:
            iid = _ref_id(unit, "price_item")
            if iid is not None:
                item_ids.append(iid)
                row = item_rows.get(iid)
                said = agreed.item_sentence(row) if row else f"{text(unit.display(), 2)} 元/㎡"
                line = f"单价照编号 {iid}：{said}"
                if unit.note:
                    line += f"（{unit.note}）"
                lines.append(line)
            else:
                head = "按成本模型算" if skipped else "这一本里没有对上的单价，按成本模型算"
                line = f"{head}：{text(unit.display(), 2)} 元/㎡"
                if unit.note:
                    line += f"（{unit.note}）"
                lines.append(line)
        extras = ledger.nodes.get(f"{key}:extras")
        for arg in (extras.args if extras is not None else []):
            node = _seen(ledger, arg)
            if node is None:
                continue
            mark = f"{key}:rule:"
            if arg.startswith(mark):
                try:
                    rid = int(arg[len(mark):])
                except ValueError:
                    rid = None
                row = rule_rows.get(rid) if rid is not None else None
                name = str((row or {}).get("name") or node.name)
                if node.value is None:
                    lines.append(f"另加「{name}」算不出：{service.why_missing(ledger, arg)}")
                    continue
                if rid is not None:
                    rule_ids.append(rid)
                tail = f"（编号 {rid}：{agreed.rule_sentence(row)}）" if row else ""
                lines.append(f"另加「{name}」{_money(node)} 元{tail}")
            elif node.value is None:
                lines.append(f"加工费「{node.name}」算不出：{service.why_missing(ledger, arg)}")
            else:
                lines.append(f"加工费「{node.name}」{_money(node)} 元")
        sub = ledger.nodes.get(key)
        if sub is None or sub.value is None:
            why = service.why_missing(ledger, key)
            lines.append("这一条没有小计。" if why in told else f"这一条算不出：{why}")
        else:
            lines.append(f"小计 {_money(sub)} 元")

    for key in ledger.whole:
        node = _seen(ledger, key)
        if node is None or node.value is None:
            continue
        once = ""
        if key.startswith("rule:"):
            try:
                rule_ids.append(int(key.split(":")[1]))
            except (IndexError, ValueError):
                pass
            once = "（只收一次）"
        lines.append(f"整单另加「{node.name}」{_money(node)} 元{once}")

    pre, start = ledger.nodes.get("pre_total"), _seen(ledger, "co:start_price")
    if (pre is not None and start is not None and pre.value is not None and start.value is not None
            and pre.value < start.value):
        lines.append(f"不足整单起步价 {text(start.display(), None, group=True)} 元，按起步价算")
    for warn in ledger.warnings:
        said_w = str(warn).strip()
        if not said_w or (skipped and said_w.endswith("不在有效期内，没有用")):    # 最前面那一句说过了
            continue
        lines.append(said_w)
    lines.extend(f"规格：{p}" for p in problems)

    missing = len(ledger.missing_items())
    total = ledger.total
    if missing or total is None:
        said = f"有 {missing} 条算不出，合计不给。" if missing else "合计算不出。"
    else:
        said = f"合计 {text(total, 2, group=True)} 元。"
    return {"ok": True, "said": said, "lines": lines, "item_ids": list(dict.fromkeys(item_ids)),
            "rule_ids": list(dict.fromkeys(rule_ids))}


__all__ = ["book_trial", "NO_SPEC", "NO_ITEMS", "COST_BOOK"]
