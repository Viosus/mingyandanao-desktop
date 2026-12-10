"""大厂发来的委托加工合同：拿它核生产加工单上的单价、补合同号与附加计费（2026-12-07 用户第 5 条）。

由来
----
用户：「从南玻信义等大公司来的合同……旗滨的单子要能直入 ERP」；拍板「单子上写了价照单子；没写的照这家客户的约定价；
还填不出的在录单窗里人填」。旗滨那一单（`docs/大公司/旗滨/`，不进 git）一个文件夹里放着三样：十六张加工单 + 汇总的工作簿、
一份 Word 委托加工合同（甲方旗滨、合同编号、一行一张加工单各有单价，另有「调弧费 200元/个」）、一份加工要求 txt。
工作簿照知识库「单据格式」读成待录入单（`from_contract._format_draft`），这一份合同只拿来核：

- **单价**：按加工单（一张工作表）一组，产品名称一样、面积加起来与合同那一行的数量（平米）对得上（差 0.01 平米或千分之一以内）、
  而且合同里恰好一行对得上，才拿它核。单子上没写单价的照合同填（出处「合同」）；写了而和合同不一样的**清空、两边都摆出来**，
  录单窗里人填（2026-12-03 用户「所有对不上的不确定的都要问人」）。对不上合同哪一行的那几组不核、照单子。
- **合同号**：「合同编号：」后面那一串记进 `customer_contract_no`（录单窗摆出来；写进 ERP 哪一格要等只读探查）。
- **附加计费**：单价写成「N元/个」、没写数量的那几行（调弧费）记成待录入单的附加计费，数量空着——录单窗里人填数量，
  或挑「不录进 ERP」（`fees.problems` 那一条拦着）。合计那一行之后的几行（「去料膜玻」这种，单子上没说清算法）不录。
- **甲方**：合同的甲方要和待录入单的需方是同一家（或待录入单的需方空着）才用这一份；不是同一家的不碰。

只读：读文件、算一份新的待录入单交回去，不写库、不连 ERP。纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from bll.numfmt import fmt_num, parse_num

#: 面积对得上算一样：差多少平米以内（再按千分之一放宽，大面积的那几张合同常是四舍五入到四位）
_AREA_TOL = 0.01
_AREA_REL = 0.001

_PARTY_A_RE = re.compile(r"甲\s*方\s*[:：]\s*([^\s:：|，,；;]{2,60})")
_NO_RE = re.compile(r"合同\s*编号\s*[:：]\s*([A-Za-z0-9][A-Za-z0-9\-_/．.]{2,40})")
_PER_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*元\s*/\s*(个|块|片|米|延米|平米|㎡|次|处|套)")
_PRODUCT_HEADS = ("货品名称", "产品名称", "型号")


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def fold(text) -> str:
    """比字用：全角转半角、大小写不分、去掉空白。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", _s(text)).casefold())


@dataclass
class Row:
    product: str
    area: float | None
    price: float
    total: float | None


@dataclass
class Fee:
    name: str
    unit: str
    price: float


@dataclass
class ClientContract:
    party_a: str = ""
    contract_no: str = ""
    rows: list = field(default_factory=list)
    fees: list = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return bool(self.rows)


def _header(rows: list) -> tuple[int, dict] | None:
    for i, row in enumerate(rows[:12]):
        cells = [fold(c) for c in row]

        def first(*words):
            return next((j for j, c in enumerate(cells) if any(w in c for w in words)), None)

        product, price = first(*_PRODUCT_HEADS), first("单价")
        if product is None or price is None:
            continue
        return i, {"product": product, "price": price, "area": first("数量", "面积"), "total": first("总价", "金额")}
    return None


def _cell(row: list, col) -> str:
    return _s(row[col]) if col is not None and 0 <= col < len(row) else ""


def parse(text: str, grids) -> ClientContract:
    """正文 + 表格（`content.Content.grids`：[(表名, 行…)]）→ 合同里核得上的那几样。认不出表格回一份 `usable` 为假的。"""
    out = ClientContract()
    m = _PARTY_A_RE.search(text or "")
    out.party_a = m.group(1).strip() if m else ""
    m = _NO_RE.search(text or "")
    out.contract_no = m.group(1).strip() if m else ""
    for _name, rows in grids or []:
        rows = [list(r) for r in rows or [] if isinstance(r, (list, tuple))]
        found = _header(rows)
        if found is None:
            continue
        start, cols = found
        for row in rows[start + 1:]:
            product = _cell(row, cols["product"])
            if not product:
                continue
            if any(_s(c) == "合计" for c in row[:2]) or product == "合计":
                break                               # 合计那一行之后的几行（去料膜玻这种）不录
            price_text = _cell(row, cols["price"])
            per = _PER_UNIT_RE.search(price_text)
            area = parse_num(_cell(row, cols["area"]))
            if per and area is None:
                out.fees.append(Fee(name=product, unit=per.group(2), price=float(per.group(1))))
                continue
            price = parse_num(price_text)
            if price is None:
                continue
            out.rows.append(Row(product=product, area=area, price=float(price),
                                total=parse_num(_cell(row, cols["total"]))))
        if out.rows:
            break
    return out


def read(path) -> ClientContract | None:
    """读一份合同文件（Word / PDF / 别的 `content.read_content` 读得出字与表的）。读不出回 None。"""
    try:
        from bll.formats.content import read_content

        got = read_content(path)
    except Exception:  # noqa: BLE001 - 读不出只是没得核
        return None
    if not getattr(got, "ok", False):
        return None
    cc = parse(getattr(got, "text", "") or "", getattr(got, "grids", None) or [])
    return cc if cc.usable else None


def same_party(cc: ClientContract, customer: str) -> bool:
    """合同的甲方与待录入单的需方是不是同一家（需方空着算是：由合同补）。"""
    want = fold(customer)
    return not want or (bool(cc.party_a) and fold(cc.party_a) == want)


def _n(value) -> str:
    return str(fmt_num(value)) if value is not None else ""


def apply(draft: dict, cc: ClientContract) -> tuple[dict, dict]:
    """拿合同核一份照单据格式读出来的待录入单（见文件头）。回 (新的待录入单, 核了几组的账 {checked, filled, differ, unmatched})。
    不改传进来的那一份。"""
    out = dict(draft or {})
    items = [dict(r) if isinstance(r, dict) else r for r in out.get("items") or []]
    tally = {"checked": 0, "filled": 0, "differ": 0, "unmatched": 0}
    if not _s(out.get("customer")) and cc.party_a:
        out["customer"] = cc.party_a
    if cc.contract_no and not _s(out.get("customer_contract_no")):
        out["customer_contract_no"] = cc.contract_no
    groups: dict = {}
    for i, it in enumerate(items):
        if isinstance(it, dict):
            groups.setdefault((_s(it.get("sheet")), fold(it.get("product_config"))), []).append(i)
    used: set = set()
    for (_sheet, product), idx in groups.items():
        areas = [parse_num(items[i].get("area_m2")) for i in idx]
        if not product or any(a is None for a in areas):
            tally["unmatched"] += 1
            continue
        total = sum(areas)
        tol = max(_AREA_TOL, total * _AREA_REL)
        hits = [k for k, row in enumerate(cc.rows) if k not in used and fold(row.product) == product
                and row.area is not None and abs(row.area - total) <= tol]
        if len(hits) != 1:
            tally["unmatched"] += 1
            continue
        used.add(hits[0])
        row = cc.rows[hits[0]]
        tally["checked"] += 1
        for i in idx:
            mine = parse_num(items[i].get("unit_price"))
            if mine is None:
                items[i]["unit_price"] = _n(row.price)
                items[i]["price_from"] = "合同"
                tally["filled"] += 1
            elif abs(float(mine) - row.price) > 0.005:
                items[i]["price_note"] = f"单子上写 {_n(mine)}，合同上写 {_n(row.price)}"
                items[i]["unit_price"] = ""
                items[i]["price_from"] = ""
                tally["differ"] += 1
    out["items"] = items
    extras = [dict(e) for e in out.get("contract_extras") or [] if isinstance(e, dict)]
    have = {fold(e.get("name")) for e in extras}
    for fee in cc.fees:
        if fold(fee.name) in have:
            continue
        extras.append({"name": fee.name, "qty": "", "unit": fee.unit, "unit_price": _n(fee.price), "amount": ""})
        have.add(fold(fee.name))
    out["contract_extras"] = extras
    return out, tally


__all__ = ["ClientContract", "Row", "Fee", "parse", "read", "same_party", "apply", "fold"]
