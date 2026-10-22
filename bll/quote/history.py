"""上次报价：这家客户、这种玻璃上一次报的价（2026-10-21，独立报价功能 P1；claude-fd 转来的黑湖「工厂记忆」那一条）。

只摆出来、**不套用、不填进本次**（铁律 1 / 3）：本次照旧按价目表与成本模型算；这里给的只是当时那一份存下来的原值
——哪天、哪一份报价、当时的尺寸与片数、计费面积、单价、小计，让人自己比。

从哪儿取（只读，两处都是「存一版、版本号 + 1 不覆盖历史」存下来的）：
- 报价单的版本（`quote_versions` + `quote_docs`，2026-10-21 起）：按报价单的客户名认；每一版的计算明细里，
  一行小计节点的 `note` 是那一行的玻璃配置，宽、高、片数、计费面积、单价都是它下面的节点；
- 挂在订单上的老报价（`quotes` + `quote_lines`）：按订单的客户名认；只取当时算得出价的行。

怎么认「同一种玻璃」：厚度序列一样、彩釉与夹层这两个硬特征一样（`quote_core.layers.same_product`，
与价目表按指纹匹配同一份判据）——「6厚钢化」与「6钢」是同一种，「6+12A+6」与「6+9A+6」不是。
读不出厚度序列的配置不认（不猜）。客户名去掉首尾空白后逐字相同才算同一家。

不算「上次」的：眼前这一份报价单自己存过的版本（版本下拉里看得到）、眼前这一单挂着的老报价。
新表没建（管理员还没执行 DDL）时只看老报价，不报错。
"""

from __future__ import annotations

import json
import sqlite3
import sys
from dataclasses import dataclass
from decimal import Decimal

from bll.quote_core.layers import same_product, thickness_sequence
from bll.quote_core.model import Ledger
from bll.quote_core.num import D, text

#: 每一处最多往回看几份（报价单版本要解析计算明细，不能无限读）
LOOK_BACK = 30


def _log(msg: str) -> None:
    print(f"[quote.history] {msg}", file=sys.stderr, flush=True)


@dataclass
class LastPrice:
    """上一次报这种玻璃时存下来的原值（缺的格子就是 None，不填 0）。"""

    when: str                     # 存的那一天（北京时间，YYYY-MM-DD）
    where: str                    # 「报价单「X」第 N 版」/「合同号 X 第 N 版」
    config: str
    width_mm: Decimal | None = None
    height_mm: Decimal | None = None
    qty: int | None = None
    area_m2: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None

    def line(self) -> str:
        """一行给人看的字：上次（日期，出处）：配置 宽×高×片，计费面积 N ㎡，单价 N 元/㎡，小计 N 元。"""
        bits = [self.config]
        if self.width_mm is not None and self.height_mm is not None:
            size = f"{text(self.width_mm)}×{text(self.height_mm)}"
            bits.append(size + (f"×{self.qty}" if self.qty else ""))
        if self.area_m2 is not None:
            bits.append(f"计费面积 {text(self.area_m2, 4)} ㎡")
        if self.unit_price is not None:
            bits.append(f"单价 {text(self.unit_price, 2, group=True)} 元/㎡")
        if self.amount is not None:
            bits.append(f"小计 {text(self.amount, 2, group=True)} 元")
        return f"上次（{self.when}，{self.where}）：" + "，".join(bits)


def _day(stamp) -> str:
    return str(stamp or "")[:10]


def _from_versions(conn: sqlite3.Connection, customer: str, exclude_doc_id,
                   exclude_order_id) -> list[tuple[str, LastPrice]]:
    """报价单版本里的每一行（新的在前）。表没建回空。"""
    try:
        rows = conn.execute(
            "SELECT v.ledger_json, v.version, v.created_at, d.id AS doc_id, d.title"
            " FROM quote_versions v JOIN quote_docs d ON d.id = v.doc_id"
            " WHERE TRIM(d.customer) = ? AND d.id <> ? AND COALESCE(d.order_id, 0) <> ?"
            " ORDER BY v.id DESC LIMIT ?",
            (customer, int(exclude_doc_id or 0), int(exclude_order_id or 0), LOOK_BACK)).fetchall()
    except Exception as exc:  # noqa: BLE001 - 新表没建 / 没授权：只看老报价
        _log(f"读报价单版本失败（按没有处理）：{type(exc).__name__}: {exc}")
        return []
    out: list[tuple[str, LastPrice]] = []
    for r in rows:
        try:
            ledger = Ledger.from_dict(json.loads(r["ledger_json"] or "{}"))
        except (ValueError, TypeError, KeyError) as exc:
            _log(f"报价单 {r['doc_id']} 第 {r['version']} 版的计算明细读不出：{exc!r}")
            continue
        where = f"报价单「{r['title'] or '报价单'}」第 {r['version']} 版"
        for key in ledger.items:
            sub = ledger.nodes.get(key)
            if sub is None or sub.value is None or not sub.note:
                continue

            def val(seg, _k=key, _l=ledger):
                node = _l.nodes.get(f"{_k}:{seg}")
                return None if node is None or node.value is None else node.display()

            qty = val("qty")
            out.append((str(r["created_at"] or ""), LastPrice(
                when=_day(r["created_at"]), where=where, config=sub.note,
                width_mm=val("width"), height_mm=val("height"),
                qty=None if qty is None else int(qty), area_m2=val("area"),
                unit_price=val("unit_price"), amount=sub.display())))
    return out


def _from_order_quotes(conn: sqlite3.Connection, customer: str, exclude_order_id) -> list[tuple[str, LastPrice]]:
    """挂在订单上的老报价里算得出价的行（新的在前）。"""
    try:
        quotes = conn.execute(
            "SELECT q.id, q.version, q.created_at, o.contract_no FROM quotes q JOIN orders o ON o.id = q.order_id"
            " WHERE TRIM(o.customer) = ? AND q.order_id <> ? ORDER BY q.id DESC LIMIT ?",
            (customer, int(exclude_order_id or 0), LOOK_BACK)).fetchall()
    except Exception as exc:  # noqa: BLE001
        _log(f"读老报价失败（按没有处理）：{type(exc).__name__}: {exc}")
        return []
    if not quotes:
        return []
    head = {int(q["id"]): q for q in quotes}
    marks = ",".join("?" for _ in head)
    lines = conn.execute(
        "SELECT quote_id, product_config, width_mm, height_mm, qty, charge_area_m2, base_unit_price, amount"
        f" FROM quote_lines WHERE needs_input = 0 AND quote_id IN ({marks}) ORDER BY quote_id DESC, id",
        tuple(head)).fetchall()
    out: list[tuple[str, LastPrice]] = []
    for ln in lines:
        q = head[int(ln["quote_id"])]
        where = f"合同号 {q['contract_no'] or '（没有号）'} 第 {q['version']} 版"
        qty = ln["qty"]
        out.append((str(q["created_at"] or ""), LastPrice(
            when=_day(q["created_at"]), where=where, config=str(ln["product_config"] or ""),
            width_mm=D(ln["width_mm"]), height_mm=D(ln["height_mm"]),
            qty=None if qty is None else int(qty), area_m2=D(ln["charge_area_m2"]),
            unit_price=D(ln["base_unit_price"]), amount=D(ln["amount"]))))
    return out


def last_prices(conn: sqlite3.Connection, customer: str, configs, *, exclude_doc_id=None,
                exclude_order_id=None) -> dict[str, LastPrice]:
    """`configs` 里每一种配置 → 这家客户上一次报这种玻璃的那一行；没有的不在结果里。

    一次读完（打开一份报价单时调一次），界面选中哪一行就从结果里取，不每点一次连一次库。"""
    name = str(customer or "").strip()
    wanted = [c for c in dict.fromkeys(str(c or "") for c in configs) if thickness_sequence(c)]
    if not name or not wanted:
        return {}
    seen = (_from_versions(conn, name, exclude_doc_id, exclude_order_id)
            + _from_order_quotes(conn, name, exclude_order_id))
    seen.sort(key=lambda p: p[0], reverse=True)          # 两处并起来按存的时刻排，新的在前
    out: dict[str, LastPrice] = {}
    for config in wanted:
        for _stamp, lp in seen:
            if same_product(config, lp.config):
                out[config] = lp
                break
    return out
