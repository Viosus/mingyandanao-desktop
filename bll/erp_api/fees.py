"""合同上的附加计费录进 ERP（2026-11-18，第 5 期）。零 Qt。

ERP（锦绣前程那套 LKD）里附加费分两类，2026-11-18 用 2026017 在测试单 JX261118008 上各录过一遍、回读、删掉：

1. **明细加工费**（数据字典 `ddFeeType`：M01 打孔、M12 开夹、M04 挖缺…，各厂自己起名）：每一行明细上记「每片几个」，
   先 POST `/SellOrder/DtlFeeCfg` {djno, qtype: load}（明细费用表里才有这几行），再 POST `/SellOrder/DtlFeeCtrlV`
   {djno, lines: [{CalcType, CalcName, SoDtlID, SzM01…SzM60}]}；ERP 自己乘成品数得 M01，附加费表里自动出一行
   「打孔（明细合计）」（FeeNo M01、IsFT 1），单价用 `/SellOrder/EditFJFee` {field: Price} 改上。真订单上打孔就是这么记的
   （「1#7孔」那一行 M01 = 7，附加费表「打孔 13 个 10 元」）。
2. **手填附加费**（数据字典 `sdOtherFee`：运费、粘附框、木箱费用、调弧费…）：POST `/SellOrder/AddFJFee` {djno} 加一空行，
   再 `/SellOrder/EditFJFee` 依次改名称、数量、单价（每次交整行、`field` 写改的是哪一格）。删是 `/SellOrder/DelFJFee` {djno, fids: ",1,2,"}。

**怎么对**（一个数不编，铁律 3）：
- 合同附加计费的名字里含本厂资料 `erp.line_fees` 的某个键（打孔、开夹…），而明细的编号里写着那个记号（「3孔2夹」里的「孔」「夹」）→
  明细加工费：每行的个数**只从编号原文里读**，乘片数加起来要等于合同上那一行的数量（合同没写数量就不核）；对不上、编号里一个都没写，
  就不替人分，那一行要人在窗里改挑成手填的或「不录进 ERP」。
- 否则 → 手填附加费：ERP 附加费名称去掉「费 / 费用」之后与合同上的名字（去掉「成品」「共计…」）互相包含、恰好一个，就预选它；
  本厂资料 `erp.fee_names`（合同上的名字 → ERP 名称）先认。认不出的空着让人挑。
- 人挑了「不录进 ERP」的不录，结果那句话里说出来。
- ERP 其他费用里没有合同上这个名字的（启用、停用的都不算，见 `datadict`）：下拉里多一项「新建「名字」」（2026-12-04 用户「所有在erp里
  可以新建的都需要能新建」），挑了录的时候先在 ERP 其他费用里加这个名字（停用着的同名的启用它，`order_push._ensure_dicts`），
  再照手填附加费录。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from bll.numfmt import fmt_num, parse_num

SKIP = "-"
#: 下拉里「新建「名字」」那一项的值的开头（挑了之后 target 记成 "fee:名字"、`create` 为真）
NEW_FEE = "fee+:"
_TAIL_DROP = re.compile(r"(共计|合计).*$")
_CORE_DROP = re.compile(r"^成品|共计.*$|合计.*$|费用$|费$")


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def core(name: str) -> str:
    """名字的核心字：去掉「成品」「共计 N 米」「费用 / 费」、空白。"""
    text = re.sub(r"\s+", "", _s(name))
    for _ in range(3):
        text = _CORE_DROP.sub("", text)
    return text


@dataclass
class FeeLine:
    """合同上的一行附加计费，与它录成 ERP 的哪一项。target：""（还没挑）/ SKIP（不录）/ "line:M01" / "fee:木箱费用"。"""
    name: str
    qty: float | None
    unit: str
    price: float | None
    amount: float | None
    target: str = ""
    counts: dict = field(default_factory=dict)       # 明细加工费：{第几行（从 0 数）: 每片几个}
    options: list = field(default_factory=list)      # [(target, 给人看的名字)]
    #: 人挑了「新建」：录之前先在 ERP 其他费用里加 target 那个名字
    create: bool = False
    why_not_line: str = ""                           # 名字像明细加工费、却分不到各行的原因（窗里不摆，回给结果）
    #: 数量是人在录单窗里填的（合同上只写了「200元/个」没写几个，2026-12-07 第 5 条；`order_push.set_fee_qty`）
    qty_by_hand: bool = False
    #: 一份合同分几单录时这一项录进第几单（2026-12-07 第 2 条，从 1 数；明细加工费跟着各行走，不看它）
    part: int = 1

    def label(self) -> str:
        return dict(self.options).get(self.pick(), "")

    def pick(self) -> str:
        """下拉里该选中的那一项的值（挑了「新建」的是 `NEW_FEE` 那一项）。"""
        return NEW_FEE + self.target[4:] if self.create and self.target.startswith("fee:") else self.target


def new_name(fee: "FeeLine") -> str:
    """「新建」那一项用的名字：合同上的名字去掉「共计…」「合计…」那一截。"""
    return _TAIL_DROP.sub("", re.sub(r"\s+", "", _s(fee.name))).strip()


def choose(fee: "FeeLine", target: str) -> None:
    """人挑了这一行录成 ERP 的哪一项（`options` 里的那几个值）。"""
    if target not in dict(fee.options):
        return
    if target.startswith(NEW_FEE):
        fee.target, fee.create = "fee:" + target[len(NEW_FEE):], True
    else:
        fee.target, fee.create = target, False


def created_name(fee: "FeeLine") -> str:
    """这一行要在 ERP 其他费用里新加的名字（没挑「新建」回空串）。"""
    return fee.target[4:] if fee.create and fee.target.startswith("fee:") else ""


def norm_name(text) -> str:
    """名字比较用（全半角、大小写、空白不分，同 `match.norm`）。"""
    from bll.erp_api.match import norm

    return norm(text)


def options_from(session) -> dict:
    """ERP 两本附加费字典：{"line": [(编码, 名称)…], "manual": [名称…]}。"""
    from bll.erp_api import catalog

    def rows(dicttype):
        return catalog.records(session.get_json("/DataDict/List", {"dicttype": dicttype}))

    line = [(_s(r.get("Code")), _s(r.get("Name"))) for r in rows("ddFeeType")
            if _s(r.get("Code")) and _s(r.get("Name")) and _s(r.get("Placed") or "T") == "T"]
    manual = [_s(r.get("Name")) for r in rows("sdOtherFee") if _s(r.get("Name")) and _s(r.get("Placed") or "T") == "T"]
    return {"line": line, "manual": manual}


def _line_counts(lines: list, mark: str) -> dict:
    pattern = re.compile(r"(\d+(?:\.\d+)?)\s*" + re.escape(mark))
    out = {}
    for i, ln in enumerate(lines):
        found = pattern.findall(_s(ln.get("glass_no")))
        if found:
            out[i] = sum(float(x) for x in found)
    return out


def plan_fees(extras: list, lines: list, settings: dict, options: dict) -> list[FeeLine]:
    """合同附加计费 → 每一行录成 ERP 的哪一项（纯函数）。`lines` 是 order_push.Plan.lines（编号、数量）。"""
    line_fees = settings.get("line_fees") or {}
    fee_names = {core(k): _s(v) for k, v in (settings.get("fee_names") or {}).items() if _s(v)}
    by_code = dict(options.get("line") or [])
    manual = list(options.get("manual") or [])
    out = []
    for raw in extras or []:
        if not isinstance(raw, dict) or not (_s(raw.get("name")) or _s(raw.get("amount"))):
            continue
        fee = FeeLine(name=_s(raw.get("name")), qty=parse_num(raw.get("qty")), unit=_s(raw.get("unit")),
                      price=parse_num(raw.get("unit_price")), amount=parse_num(raw.get("amount")),
                      qty_by_hand=bool(raw.get("qty_by_hand")), part=_part(raw.get("part")))
        want = core(fee.name)
        for key in sorted(line_fees, key=len, reverse=True):
            spec = line_fees[key] if isinstance(line_fees[key], dict) else {}
            code, mark = _s(spec.get("code")), _s(spec.get("mark"))
            if not key or key not in fee.name or not code or not mark:
                continue
            counts = _line_counts(lines, mark)
            total = sum(c * float(lines[i].get("qty") or 0) for i, c in counts.items())
            if not counts:
                fee.why_not_line = f"编号里没写「{mark}」"
            elif fee.qty is not None and abs(total - float(fee.qty)) > 1e-6:
                fee.why_not_line = f"编号里写着的加起来是 {fmt_num(total)} 个，合同上是 {fmt_num(fee.qty)} 个"
            else:
                target = f"line:{code}"
                fee.counts = counts
                fee.options.append((target, f"{by_code.get(code) or key}（明细）"))
                fee.target = target
            break
        for name in manual:
            fee.options.append((f"fee:{name}", name))
        fresh = new_name(fee)
        if fresh and not any(norm_name(n) == norm_name(fresh) for n in manual):
            fee.options.append((NEW_FEE + fresh, f"新建「{fresh}」"))
        if not fee.target:
            mapped = fee_names.get(want)
            if mapped and mapped in manual:
                fee.target = f"fee:{mapped}"
            else:
                hits = [n for n in manual if core(n) and want and (core(n) in want or want in core(n))]
                if len(hits) == 1:
                    fee.target = f"fee:{hits[0]}"
        fee.options.append((SKIP, "不录进 ERP"))
        out.append(fee)
    return out


def _part(value) -> int:
    try:
        got = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return 1
    return got if got >= 1 else 1


def qty_price(fee) -> tuple:
    """录成手填附加费时交 ERP 的 (数量, 单价)（2026-12-04 复核）：合同上只写了一笔总价（「运费 500 元」）的，数量 1、单价 = 总价；
    写了数量和总价、没写单价的，单价 = 总价 ÷ 数量（乘回去正好等于总价才算）。凑不出回 (原来的数量, 原来的单价)。"""
    qty, price, amount = fee.qty, fee.price, fee.amount
    if qty is not None and price is not None or amount is None:
        return qty, price
    if qty is None and price is None:
        return 1.0, round(float(amount), 2)
    if price is None and qty:
        each = round(float(amount) / float(qty), 2)
        return (qty, each) if abs(each * float(qty) - float(amount)) < 0.005 else (qty, price)
    return qty, price


def problems(fees: list) -> list[str]:
    out = []
    for fee in fees:
        if not fee.target:
            out.append(f"附加计费「{fee.name or '未提供'}」还没挑录成 ERP 的哪一项")
        elif fee.target.startswith("fee:") and None in qty_price(fee):
            out.append(f"附加计费「{fee.name}」没写数量或单价")
        elif fee.target.startswith("line:") and fee.price is None:
            out.append(f"附加计费「{fee.name}」没写单价")
    return out


# ---------------------------------------------------------------- 录

def _rows(session, djno: str) -> list[dict]:
    from bll.erp_api import catalog

    return catalog.records(session.get_json("/SellOrder/FJFee", {"djno": djno}))


def _edit(session, djno: str, row: dict, field_name: str, **values) -> None:
    param = {"djno": djno, "fid": row.get("FID"), "feename": row.get("FeeName") or "", "Num": row.get("Num") or 0,
             "price": row.get("Price") or 0, "fmemo": row.get("FMemo") or "", "ctfkind": row.get("CTFKind") or "",
             "tax": row.get("Tax") or 0, "field": field_name, "wipno": "", "wipname": "", "notaxprice": 0}
    param.update(values)
    session.post_form("/SellOrder/EditFJFee", param)


def clear(session, djno: str) -> None:
    """这一单（我们自己录的）已有的附加费全删（断了再录、明细整份重录之前）。"""
    rows = _rows(session, djno)
    if rows:
        session.post_form("/SellOrder/DelFJFee", {"djno": djno, "fids": "," + ",".join(str(r.get("FID")) for r in rows) + ","})


def enter(session, djno: str, fees: list, line_ids: dict) -> None:
    """把挑好的附加计费录进这一单。`line_ids`：{第几行（从 0 数）: ERP 明细 ID}。"""
    from bll.erp_api.session import ErpError

    by_code: dict = {}
    for fee in fees:
        if fee.target.startswith("line:"):
            by_code.setdefault(fee.target[5:], []).append(fee)
    if by_code:
        cfg = session.post_form("/SellOrder/DtlFeeCfg", {"djno": djno, "qtype": "load"}) or {}
        recs = {int(r.get("SoDtlID") or 0): r for r in (cfg.get("records") or []) if isinstance(r, dict)}
        rows = []
        for index, sid in sorted(line_ids.items()):
            rec = recs.get(int(sid or 0))
            if rec is None:
                raise ErpError("ERP 明细费用表里少了这一单的明细，附加计费没有录。", code="verify")
            row = {"CalcType": _s(rec.get("CalcType")) or "num", "CalcName": _s(rec.get("CalcName")) or "成品数",
                   "SoDtlID": int(sid)}
            for n in range(1, 61):
                row[f"SzM{n:02d}"] = fmt_num(rec.get(f"SzM{n:02d}")) or "0"
            for code, group in by_code.items():
                row[f"Sz{code}"] = fmt_num(sum(f.counts.get(index, 0) for f in group)) or "0"
            rows.append(row)
        import json as _json

        session.post_form("/SellOrder/DtlFeeCtrlV", {"djno": djno, "lines": _json.dumps(rows, ensure_ascii=False)})
        have = {_s(r.get("FeeNo")): r for r in _rows(session, djno) if int(r.get("IsFT") or 0) == 1}
        for code, group in by_code.items():
            row = have.get(code)
            if row is None:
                raise ErpError(f"ERP 没有按明细算出附加费 {code}，附加计费没有录。", code="verify")
            _edit(session, djno, row, "Price", price=fmt_num(group[0].price))
    for fee in fees:
        if not fee.target.startswith("fee:"):
            continue
        name = fee.target[4:]
        before = {r.get("FID") for r in _rows(session, djno)}
        session.post_form("/SellOrder/AddFJFee", {"djno": djno})
        fresh = [r for r in _rows(session, djno) if r.get("FID") not in before]
        if not fresh:
            raise ErpError(f"ERP 没加上附加费那一行（{fee.name}），没有录。", code="verify")
        row = dict(fresh[-1])
        _edit(session, djno, row, "FeeName", feename=name)
        row["FeeName"] = name
        qty, price = qty_price(fee)
        _edit(session, djno, row, "Num", Num=fmt_num(qty))
        row["Num"] = qty
        _edit(session, djno, row, "Price", price=fmt_num(price))


def verify(session, djno: str, fees: list) -> list[str]:
    """回读附加费表，与要录的一项一项比（名称、数量、单价）。返回对不上的（空 = 都对）。"""
    rows = _rows(session, djno)
    out = []
    lines = {_s(r.get("FeeNo")): r for r in rows if int(r.get("IsFT") or 0) == 1}
    manual = [r for r in rows if int(r.get("IsFT") or 0) != 1]
    for fee in fees:
        if fee.target.startswith("line:"):
            row = lines.get(fee.target[5:])
            if row is None or abs(float(row.get("Price") or 0) - float(fee.price or 0)) > 0.005:
                out.append(f"附加费「{fee.name}」")
        elif fee.target.startswith("fee:"):
            name = fee.target[4:]
            qty, price = qty_price(fee)
            hit = next((r for r in manual if _s(r.get("FeeName")) == name
                        and abs(float(r.get("Num") or 0) - float(qty or 0)) < 0.005
                        and abs(float(r.get("Price") or 0) - float(price or 0)) < 0.005), None)
            if hit is None:
                out.append(f"附加费「{fee.name}」")
            else:
                manual.remove(hit)
    return out


def routes(fees: list, line_ids: dict, settings: dict) -> dict:
    """录成明细加工费的那几样，本厂资料 `line_fees` 里写了 `wip` / `after` 的：{明细 ID（字）: [[工序, 排在哪道后面]…]}。
    审核时工艺确认之前改上（`approve.edit_processes`）。"""
    specs = {_s(v.get("code")): v for v in (settings.get("line_fees") or {}).values() if isinstance(v, dict)}
    out: dict = {}
    for fee in fees:
        if not fee.target.startswith("line:"):
            continue
        spec = specs.get(fee.target[5:]) or {}
        wip, after = _s(spec.get("wip")), _s(spec.get("after"))
        if not wip or not after:
            continue
        for index, count in fee.counts.items():
            sid = line_ids.get(index)
            if count and sid:
                pair = [wip, after]
                if pair not in out.setdefault(str(sid), []):
                    out[str(sid)].append(pair)
    return out


def skipped(fees: list) -> list[str]:
    """人挑了「不录进 ERP」的那几行的名字。"""
    return [f.name for f in fees if f.target == SKIP]
