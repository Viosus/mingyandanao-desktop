"""扫描件读出来的待录入单：录进 ERP 之前人逐行核对（2026-11-21）。

来历：2026-11-21 用户报「录入 ERP 时候不支持扫描件」，deepseek 那一笔（`bll/erp_api/from_contract._scan_as_doc`）让扫描件合同
借「照原样排版」认字读成待录入单；复核时问用户「视觉模型认的尺寸、数量、单价直接进 ERP（之后还会自动审到第 2 级、出生产任务单）
怎么办」，拍板 **「窗里能改、逐行勾核对」**——同 2026-08-27「扫描件识别结果仅作录入辅助，每字段恒 needs_review，必须人工逐项
核对后才入库，不要放宽」。

做法：`activity/erp_push_flow.ErpPushFlow.start` 见到 `draft["scanned"]` 先弹「核对明细」那一窗
（`ui/widgets/erp_scan_review_dialog`），人改、逐行勾「核对过」，交回改过的待录入单，**才**去读 ERP、弹「录进 ERP」那一窗。
放在读 ERP 之前、不并进「录进 ERP」那一窗：那一窗里的销售合同自动挑（按单价与尺寸盖不盖得住）、附加费（按编号里写的「3孔2夹」数）、
产品对不对得上都是照这几样算出来的，人在那一窗里改了尺寸单价，挑好的合同就不对了。

这里只放纯函数（零 Qt、不连库、不问模型）：哪几格能改、改的字认不认得、哪几格对不上（只标出来、不改数）、交回改好的待录入单。
- 一个数不编：改了尺寸 / 数量 / 单价的那一行，合同上写的面积、金额不再采用（ERP 自己按尺寸单价算），交回时那两格空着；
  没改的行照原样交。
- **对不上只标、不拦**：面积对不上宽 × 高 × 数量（实际面积，或一片不足本厂最低计费面积按它计）、金额对不上面积 × 单价的那几格标红，
  人核过了照样能勾——合同上本来就可能另有约定，替人判「错了」比标出来糟。
"""

from __future__ import annotations

from decimal import Decimal

#: 抬头那几格（键, 名字）
HEAD_FIELDS = (("customer", "需方"), ("project_name", "项目名称"), ("order_date", "订货日期"),
               ("delivery_date", "交货日期"))
#: 逐片那一张能改的几列（键, 名字）；面积、金额两列只摆、不能改（ERP 照尺寸单价自己算）
ITEM_FIELDS = (("glass_no", "编号"), ("product_config", "产品名称"), ("width_mm", "宽"), ("height_mm", "高"),
               ("qty", "数量"), ("unit_price", "单价"))
ITEM_SHOWN = (("area_m2", "面积"), ("amount", "金额"))
#: 附加计费那一张（键, 名字）
EXTRA_FIELDS = (("name", "名目"), ("qty", "数量"), ("unit", "单位"), ("unit_price", "单价"))
EXTRA_SHOWN = (("amount", "金额"),)

ITEM_NUMBERS = {"width_mm", "height_mm", "qty", "unit_price"}
EXTRA_NUMBERS = {"qty", "unit_price"}

#: 界面上的名字与那几句（铁律 12：名字 / 数据 / 结果）
TITLE = "核对明细"
CHECK_COLUMN = "核对过"
HEAD_CHECK = "抬头核对过"
FIELD_HEAD = "抬头"
FIELD_ITEMS = "逐片明细"
FIELD_EXTRAS = "附加计费"
ADD_ROW = "加一行"
DROP_ROWS = "删掉选中的行"
NO_ROW_SELECTED = "没有选中行。"
OK_TEXT = "确定"
CANCEL_TEXT = "取消"
NOT_CHECKED = "还有 {n} 行没勾核对过。"
HEAD_NOT_CHECKED = "抬头还没勾核对过。"
NOT_A_NUMBER = "第 {row} 行「{name}」写的「{text}」不是数。"
NO_PIECES = "一行逐片明细都没有，没有录进 ERP。"
CANCELLED = "没有录进 ERP。"


def needs_review(draft) -> bool:
    """这一份待录入单要不要人逐行核对：扫描件认出来的（`scanned`），或者程序替人定了宽高先后的（`guessed`，2026-12-12：
    别家模板上「1600*9000」表头没写哪个是宽、本厂也没定「没标宽高的尺寸照书写先后」那条规则，程序照前宽后高摆的）。"""
    return isinstance(draft, dict) and bool(draft.get("scanned") or draft.get("guessed"))


def _s(value) -> str:
    return "" if value is None else str(value).strip()


def _dec(text) -> Decimal | None:
    from bll.numfmt import parse_num

    got = parse_num(_s(text))
    if got is None:
        return None
    try:
        return Decimal(str(got))
    except Exception:  # noqa: BLE001
        return None


def is_number(text) -> bool:
    """空着算认得（空着就是空着）；写了字就要认得出是个数。"""
    return not _s(text) or _dec(text) is not None


def _min_area() -> float:
    try:
        from bll.company import statement_min_area

        return float(statement_min_area() or 0.0)
    except Exception:  # noqa: BLE001 - 读不出本厂资料只按实际面积比
        return 0.0


def _close(a: Decimal, b: Decimal, *, abs_tol: Decimal, rel_tol: Decimal) -> bool:
    return abs(a - b) <= max(abs_tol, abs(b) * rel_tol)


def item_flags(item: dict, *, min_area: float | None = None) -> set[str]:
    """这一行哪几格对不上（只标、不改）：`area_m2` = 面积对不上宽 × 高 × 数量；`amount` = 金额对不上面积 × 单价。
    缺一样就不比（比不了不算对不上）。"""
    from bll.formats.price_fill import billing_area, exact_area

    out: set[str] = set()
    h, w, q = _dec(item.get("height_mm")), _dec(item.get("width_mm")), _dec(item.get("qty"))
    area, price, amount = _dec(item.get("area_m2")), _dec(item.get("unit_price")), _dec(item.get("amount"))
    if area is not None and h is not None and w is not None and q is not None:
        tol = {"abs_tol": Decimal("0.005"), "rel_tol": Decimal("0.002")}
        exact = exact_area(h, w, q)
        floor = _min_area() if min_area is None else float(min_area)
        cands = [c for c in (exact, billing_area(h, w, q, 0.5), billing_area(h, w, q, floor) if floor else None)
                 if c is not None]
        if cands and not any(_close(area, c, **tol) for c in cands):
            out.add("area_m2")
    if amount is not None and area is not None and price is not None:
        if not _close(amount, area * price, abs_tol=Decimal("0.02"), rel_tol=Decimal("0.0005")):
            out.add("amount")
    return out


def extra_flags(extra: dict) -> set[str]:
    """附加计费那一行：金额对不上数量 × 单价就标 `amount`。"""
    out: set[str] = set()
    q, price, amount = _dec(extra.get("qty")), _dec(extra.get("unit_price")), _dec(extra.get("amount"))
    if q is not None and price is not None and amount is not None:
        if not _close(amount, q * price, abs_tol=Decimal("0.02"), rel_tol=Decimal("0.0005")):
            out.add("amount")
    return out


def bad_numbers(rows: list[dict], numbers: set[str], fields) -> list[str]:
    """改过的这几行里写了不是数的那几格（一句一格）。"""
    names = dict(fields)
    said = []
    for i, row in enumerate(rows, start=1):
        for key in sorted(numbers):
            if not is_number(row.get(key)):
                said.append(NOT_A_NUMBER.format(row=i, name=names.get(key, key), text=_s(row.get(key))))
    return said


def _norm(text) -> str:
    from bll.numfmt import fmt_num

    got = _dec(text)
    if got is None:
        return _s(text)
    return str(fmt_num(float(got)))


def apply(draft: dict, head: dict, items: list[dict], extras: list[dict]) -> dict:
    """人核对、改过的那一份并回待录入单。改了尺寸 / 数量 / 单价的行面积、金额空着（ERP 照尺寸单价算）；
    附加计费改了数量 / 单价的那一行金额空着。`scanned` 照留（存进待录入单、留个来历）、另记 `reviewed: True`。"""
    out = dict(draft or {})
    for key, _name in HEAD_FIELDS:
        if key in head:
            out[key] = _s(head.get(key))
    before = list(out.get("items") or [])
    got_items = []
    for row in items:
        base = dict(before[row["_index"]]) if isinstance(row.get("_index"), int) and 0 <= row["_index"] < len(before) else {}
        new = dict(base)
        changed = not base
        for key, _name in ITEM_FIELDS:
            value = _norm(row.get(key)) if key in ITEM_NUMBERS else _s(row.get(key))
            if key in ITEM_NUMBERS and _norm(base.get(key)) != value:
                changed = True
            new[key] = value
        if changed:
            new["area_m2"] = ""
            new["amount"] = ""
        got_items.append(new)
    out["items"] = got_items
    before_x = list(out.get("contract_extras") or [])
    got_x = []
    for row in extras:
        base = dict(before_x[row["_index"]]) if isinstance(row.get("_index"), int) and 0 <= row["_index"] < len(before_x) else {}
        new = dict(base)
        changed = not base
        for key, _name in EXTRA_FIELDS:
            value = _norm(row.get(key)) if key in EXTRA_NUMBERS else _s(row.get(key))
            if key in EXTRA_NUMBERS and _norm(base.get(key)) != value:
                changed = True
            new[key] = value
        if changed:
            new["amount"] = ""
        if any(_s(new.get(k)) for k, _n in EXTRA_FIELDS):
            got_x.append(new)
    out["contract_extras"] = got_x
    out["reviewed"] = True
    return out
