# -*- coding: utf-8 -*-
"""两框金额对账（2026-11-24，`box-money-diff`）：两个框各自那一份带钱的单据，钱对不对得上。

由来：用户「核对功能里面对于价格的理解有很大问题，只算了玻璃本身的价格，没有把包装、运输、额外加工费算进去」。
查实框与框之间从来不比钱：`cross_box._total_diff` 只比合计片数、合计面积，员工开的合同 × 我们转出的合同、
合同 × 订单 / 对账单，差的那 900 元运费核对页一个字都不说。

口径（零模型、纯函数、不连库）：
1. **每个框只认一份带钱的单据**：合同（合计、价档金额、附加计费、定金、余款），或者厂里开的订单 / 对账单那种
   逐片表体（`MaterialSheet.total_amount` / `extras` / 每行金额，`bll/parsers/xls_material` 只在核对框里这么读）。
   合同的逐片明细同一份文件做成的那份料单不另算；合计与附加计费都一样的两份算一份；还有几份不一样的，
   这一框照实说「一次只认一份」、不比（不替人挑哪一份）。客户料单没有金额、一个数都不带的不算带钱的单据。
2. **编号小的那框当范本**（同逐片、合计那几条）。**合计说了算**：两边合计都写着而且对得上（`amount_tol`），
   分项（玻璃款、附加计费、定金、余款）写法不同只进计数说明，不出发现；合计对不上就出一条，把差在哪摊开
   （「合计 19392.07 对 18492.07，差 900：木箱 900 元只在核对框 1 有」）。合计有一边没写才逐项比。
3. **附加计费按名目对**（`extra_rows.fee_key` + `synonyms`：运费 / 运输 / 送货、木箱 / 木箱包装、粘附框 / 副框 / 附框、
   打孔 / 开孔、开夹 / 门夹…），同一个名目几行加在一起比；没写金额的那几行照实说没写，不当 0。
4. **只给看得到价的人跑**：调用方（`from_files.run_box_check`）看 `money_ok`，看不到价的这条规则不跑、不算跑过。
5. 只有一个框有带钱的单据：这一项不跑、不报（客户料单本来就不带钱，「合同 × 料单」这最常见的一组不刷一句没得比）。

参数在 `config/check_rules.yaml` 的 `rules.box-money-diff`，代码层 `MONEY_DEFAULTS` 同值（升级上来的机器读不到新增的段）。
"""
from __future__ import annotations

from dataclasses import dataclass, field

from bll.numfmt import fmt_num
from bll.parsers.extra_rows import fee_key
from schemas.order import CheckFinding

RULE_ID = "box-money-diff"
#: 计数单位（报告叫「金额 N 项」）
UNIT = "项金额"

#: 读不到配置时的缺省（`config/check_rules.example.yaml` 的 `rules.box-money-diff` 逐项同值，测试钉着）
MONEY_DEFAULTS: dict = {
    "enabled": True,
    "severity": "warning",
    "amount_tol": 1.0,
    "max_names": 6,
    "synonyms": {
        "运费": ["运输", "送货", "配送", "运"],
        "木箱": ["木箱包装", "包装箱", "装箱", "箱"],
        "粘附框": ["副框", "附框", "付框"],
        "打孔": ["开孔", "钻孔", "成品孔", "孔"],
        "开夹": ["门夹", "成品夹", "夹"],
        "调弧": ["弯弧"],
        "安装": ["安装费"],
    },
    #: 只写了「附费」「附加费」这种不说是什么费的名目（委外单总计行）：两边有一边是它，附加计费按总数比、不按名目比
    "generic_fees": ["附费", "附加费", "附加费用", "其他费用", "杂费"],
}


def params_of(cfg: dict | None) -> dict:
    """`rules.box-money-diff` 那一段，缺的格按 `MONEY_DEFAULTS`。"""
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in MONEY_DEFAULTS.items()}
    raw = ((cfg or {}).get("rules") or {}).get(RULE_ID) if isinstance(cfg, dict) else None
    if not isinstance(raw, dict):
        return out
    if isinstance(raw.get("enabled"), bool):
        out["enabled"] = raw["enabled"]
    if raw.get("severity") in ("error", "warning", "info"):
        out["severity"] = raw["severity"]
    tol = raw.get("amount_tol")
    if isinstance(tol, (int, float)) and not isinstance(tol, bool) and 0 <= float(tol) < 1e6:
        out["amount_tol"] = float(tol)
    cap = raw.get("max_names")
    if isinstance(cap, int) and not isinstance(cap, bool) and 1 <= cap <= 50:
        out["max_names"] = cap
    syn = raw.get("synonyms")
    if isinstance(syn, dict):
        out["synonyms"] = {str(k): [str(a) for a in (v or []) if str(a).strip()]
                           for k, v in syn.items() if str(k).strip() and isinstance(v, (list, tuple))}
    generic = raw.get("generic_fees")
    if isinstance(generic, (list, tuple)):
        out["generic_fees"] = [str(x).strip() for x in generic if str(x).strip()]
    return out


@dataclass
class MoneyDoc:
    """一个框里那一份带钱的单据摊开来的账。缺的格是 None（铁律 3：不当 0）。"""

    name: str = ""
    path: str = ""
    kind: str = ""                     # contract / material_list（双击跳转用）
    total: float | None = None
    glass: float | None = None         # 玻璃款：价档或逐片金额相加；缺一行就是 None
    fees: dict = field(default_factory=dict)       # 名目键 → 金额（没写金额的是 None）
    fee_names: dict = field(default_factory=dict)  # 名目键 → 原样的名目（头一个）
    deposit: float | None = None
    balance: float | None = None

    def has_money(self) -> bool:
        return (self.total is not None or self.glass is not None
                or any(v is not None for v in self.fees.values()))

    def same_as(self, other: "MoneyDoc", tol: float) -> bool:
        """合计与附加计费都一样：同一笔账的两种写法（合同与它自己做成的订单），算一份。"""
        if not _close(self.total, other.total, tol):
            return False
        if set(self.fees) != set(other.fees):
            return False
        return all(_close(self.fees[k], other.fees[k], tol) for k in self.fees)


def _close(a, b, tol: float) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) <= tol + 1e-9


def _add_fee(doc: MoneyDoc, name: str, amount, synonyms: dict) -> None:
    key = fee_key(name, synonyms) or str(name or "").strip()
    if not key:
        return
    doc.fee_names.setdefault(key, str(name or "").strip())
    if key not in doc.fees:
        doc.fees[key] = None if amount is None else float(amount)
    elif amount is not None:
        doc.fees[key] = (doc.fees[key] or 0.0) + float(amount)


def _sum_all(values) -> float | None:
    vals = list(values)
    if not vals or any(v is None for v in vals):
        return None
    return float(sum(vals))


def _name(path) -> str:
    text = str(path or "").replace("\\", "/").strip()
    return text.rsplit("/", 1)[-1] if text else ""


def doc_of_contract(c, synonyms: dict) -> MoneyDoc:
    doc = MoneyDoc(name=_name(c.source_file), path=str(c.source_file or ""), kind="contract",
                   total=c.total_amount, deposit=c.deposit, balance=c.balance_due)
    doc.glass = _sum_all(r.amount for r in c.price_rows)
    for e in list(c.extra_rows) + list(getattr(c, "unpriced_extras", []) or []):
        _add_fee(doc, e.name, e.amount, synonyms)
    return doc


def doc_of_material(ml, synonyms: dict) -> MoneyDoc:
    doc = MoneyDoc(name=_name(ml.source_file), path=str(ml.source_file or ""), kind="material_list")
    sheets = [s for s in ml.sheets if s.lines]
    totals = [s.total_amount for s in sheets]
    doc.total = _sum_all(totals) if sheets else None
    doc.glass = _sum_all(ln.amount for s in sheets for ln in s.lines)
    for s in ml.sheets:
        for e in getattr(s, "extras", []) or []:
            _add_fee(doc, e.name, e.amount, synonyms)
    deps = [s.deposit for s in ml.sheets if getattr(s, "deposit", None) is not None]
    bals = [s.balance_due for s in ml.sheets if getattr(s, "balance_due", None) is not None]
    doc.deposit = deps[0] if len(deps) == 1 else None
    doc.balance = bals[0] if len(bals) == 1 else None
    return doc


def box_docs(box, synonyms: dict, tol: float) -> list[MoneyDoc]:
    """这一框里带钱的单据（合同的逐片明细做成的那份料单不另算；一样的两份并成一份）。"""
    contract_paths = {str(c.source_file or "") for c in box.contracts}
    docs = [doc_of_contract(c, synonyms) for c in box.contracts]
    docs += [doc_of_material(ml, synonyms) for ml in box.material_lists
             if str(ml.source_file or "") not in contract_paths]
    out: list[MoneyDoc] = []
    for d in docs:
        if not d.has_money():
            continue
        if any(d.same_as(o, tol) for o in out):
            continue
        out.append(d)
    return out


def _yuan(v) -> str:
    return f"{fmt_num(v, 2)} 元"


def _fees_said(doc: MoneyDoc) -> str:
    return "、".join(f"{doc.fee_names.get(k) or k}{'（没写金额）' if v is None else ' ' + fmt_num(v, 2)}"
                    for k, v in doc.fees.items())


def _diffs(a: MoneyDoc, b: MoneyDoc, la: str, lb: str, tol: float,
           generic: tuple = ()) -> tuple[list[str], int]:
    """分项差在哪（一句一项）与比过几项。没写的那一格不比。
    `generic`：不说是什么费的名目（「附费」）：两边有一边写的是它，附加计费按总数比。"""
    out: list[str] = []
    n = 0
    if a.glass is not None and b.glass is not None:
        n += 1
        if not _close(a.glass, b.glass, tol):
            out.append(f"玻璃款 {fmt_num(a.glass, 2)} 对 {fmt_num(b.glass, 2)}")
    if any(k in generic for k in list(a.fees) + list(b.fees)):
        sa, sb = _sum_all(a.fees.values()), _sum_all(b.fees.values())
        if a.fees and b.fees and sa is not None and sb is not None:
            n += 1
            if not _close(sa, sb, tol):
                out.append(f"附加计费 {fmt_num(sa, 2)} 对 {fmt_num(sb, 2)}"
                           f"（「{la}」：{_fees_said(a)}；「{lb}」：{_fees_said(b)}）")
        elif a.fees or b.fees:
            out.append(f"附加计费「{la}」：{_fees_said(a) or '没有'}；「{lb}」：{_fees_said(b) or '没有'}")
        keys: list = []
    else:
        keys = list(dict.fromkeys(list(a.fees) + list(b.fees)))
    for key in keys:
        name = a.fee_names.get(key) or b.fee_names.get(key) or key
        if key not in b.fees:
            amt = a.fees[key]
            out.append(f"{name}{'（没写金额）' if amt is None else ' ' + _yuan(amt)}只在「{la}」有")
            continue
        if key not in a.fees:
            amt = b.fees[key]
            out.append(f"{name}{'（没写金额）' if amt is None else ' ' + _yuan(amt)}只在「{lb}」有")
            continue
        x, y = a.fees[key], b.fees[key]
        if x is None or y is None:
            if x is not None or y is not None:
                out.append(f"{name}「{la}」{'没写金额' if x is None else _yuan(x)}、"
                           f"「{lb}」{'没写金额' if y is None else _yuan(y)}")
            continue
        n += 1
        if not _close(x, y, tol):
            out.append(f"{name} {fmt_num(x, 2)} 对 {fmt_num(y, 2)}")
    for label, x, y in (("定金", a.deposit, b.deposit), ("余款", a.balance, b.balance)):
        if x is None or y is None:
            continue
        n += 1
        if not _close(x, y, tol):
            out.append(f"{label} {fmt_num(x, 2)} 对 {fmt_num(y, 2)}")
    return out, n


def _spot(doc: MoneyDoc) -> tuple:
    return (doc.path, doc.kind, "") if doc.path else ()


def _finding(params: dict, message: str, *, expected: str, actual: str, where: str, spot: tuple) -> CheckFinding:
    return CheckFinding(rule_id=RULE_ID, severity=str(params.get("severity") or "warning"), message=message,
                        expected=expected, actual=actual, where=where,
                        source_file=str(spot[0]) if spot else "", source_kind=str(spot[1]) if spot else "",
                        at_where=str(spot[2]) if len(spot) > 2 else "", aspects=["price", "total"])


def _info(message: str, *, where: str) -> CheckFinding:
    from bll.check.cross_box import NOCOMPARE_ID

    return CheckFinding(rule_id=NOCOMPARE_ID, severity="info", message=message, expected="", actual="未提供",
                        where=where, aspects=["price", "total"])


def _note(tally, *, compared: int, note: str) -> None:
    from bll.check.cross_box import _note as note_of  # noqa: PLC2701 - 跨框规则记账同一份

    note_of(tally, RULE_ID, compared=compared, unit=UNIT, note=note)


def compare_money(boxes, cfg: dict | None = None, *, tally: dict | None = None,
                  money_ok: bool = True) -> tuple[list[CheckFinding], list[str]]:
    """两两比各框那一份带钱的单据。返回 (发现, 这一趟真比过的规则 id)。"""
    params = params_of(cfg)
    if not params["enabled"] or not money_ok:
        return [], []
    tol = float(params["amount_tol"])
    synonyms = params["synonyms"]
    found: list[CheckFinding] = []
    picked: list[tuple[object, MoneyDoc]] = []
    for box in boxes:
        docs = box_docs(box, synonyms, tol)
        if len(docs) > 1:
            names = "、".join(d.name or "（没有文件名）" for d in docs[: int(params["max_names"])])
            found.append(_info(f"「{box.label}」里有 {len(docs)} 份带金额的单据（{names}），"
                               "金额对账一次只认一份，这一框的金额没核。", where=box.label))
            continue
        if docs:
            picked.append((box, docs[0]))
    ran: list[str] = []
    cap = int(params["max_names"])
    for i in range(len(picked)):
        for j in range(i + 1, len(picked)):
            (ba, a), (bb, b) = picked[i], picked[j]
            la, lb = ba.label, bb.label
            pair = f"{la} × {lb}"
            parts, n_items = _diffs(a, b, la, lb, tol, tuple(params["generic_fees"]))
            shown = parts[:cap] + ([f"另有 {len(parts) - cap} 项"] if len(parts) > cap else [])
            if a.total is not None and b.total is not None:
                if _close(a.total, b.total, tol):
                    _note(tally, compared=1, note=f"{pair}：合计都是 {_yuan(a.total)}"
                          + (f"（分项写法不同：{'；'.join(shown)}）" if parts else ""))
                    ran.append(RULE_ID)
                    continue
                gap = float(b.total) - float(a.total)
                _note(tally, compared=1, note=f"{pair}：合计 {fmt_num(a.total, 2)} 对 {fmt_num(b.total, 2)}")
                ran.append(RULE_ID)
                found.append(_finding(
                    params,
                    f"合计金额对不上：「{la}」{_yuan(a.total)}，「{lb}」{_yuan(b.total)}，"
                    f"「{lb}」{'多' if gap > 0 else '少'} {fmt_num(abs(gap), 2)} 元"
                    + (f"：{'；'.join(shown)}" if shown else "") + "。",
                    expected=_yuan(a.total), actual=_yuan(b.total), where=pair, spot=_spot(b)))
                continue
            if not n_items and not parts:
                found.append(_info(f"{pair}：两边没有都写着的金额，金额对账这一项没得比。", where=pair))
                continue
            missing = "、".join(f"「{lbl}」" for lbl, d in ((la, a), (lb, b)) if d.total is None)
            _note(tally, compared=n_items, note=f"{pair}：{missing}没写合计，逐项比了 {n_items} 项")
            ran.append(RULE_ID)
            if parts:
                found.append(_finding(
                    params,
                    f"金额对不上（{missing}没写合计）：{'；'.join(shown)}。",
                    expected=la, actual=lb, where=pair, spot=_spot(b)))
    return found, list(dict.fromkeys(ran))
