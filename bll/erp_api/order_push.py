"""把一份待录入单（`bll/erp_entry` 那条）录成 ERP 里的加工销售订单（2026-11-17）。

两步
----
1. `make_plan(session, draft)`：取 ERP 的产品 / 客户清单、这个客户的项目，逐格对上（`match.py`）；对不上的、合同上缺的
   （宽、高、数量、交货日期）都列进 `problems`，**有一条就不录**，交给人在窗里挑 / 补（`choose_*`）。
2. `execute(session, plan, state=…)`：取号 → 查重 → 表头 → 明细 → 逐格 → 回读核对。

照 ERP 前端做的几件事（2026-11-18 在真 ERP 上建过一张测试单、核对完删掉）
--------------------------------------------------------------------
- 表头是整条记录的 JSON：ERP 前端模型 `XZ.model.SellOrder` 每个字段的缺省值（int/float 0、string ''、boolean false、
  写了 defaultValue 的照它；calculate 字段不写），盖上取号回来的几格（DJID、DJNo、日期、币种、汇率、制单人、AttachCode、
  add_VersionNo），再盖上本厂资料的 `order_defaults` 与这一单的值。字段表**每次现读** ERP 的 `/app/model/SellOrder.js`
  （ERP 升级加了字段也跟得上），表单上有、模型里没有的格从一张现成订单的键里补空。读不出字段表就不录。
- 明细先 `/SellOrder/RapidInput` 一次加完（产品、宽、高、数量），再逐格 `/SellOrder/QuickEditLine` 填楼层编号与单价
  （中间几格 `preventDJCalc=1`，最后一格让 ERP 重算整单）。**`Length` 是宽、`Width` 是高；`ItemID` 是产品表的 ItemID**。
  面积、结算面积（不足最小面积按最小面积）、金额由 ERP 算。
- 回读 `/SellOrder/List` 与 `/SellOrder/Line`：行数、每行楼层编号 / 宽 / 高 / 数量 / 单价都对上才算录成；对不上抛 verify，
  单子留在 ERP 里（未审核），下一次接着录同一张：先删掉这张单上已有的明细，再整份重录。

一张合同只建一张：`state`（调用方存进待录入单）里一记上 JX 号，后面再点就先看 ERP 里有没有这张单——有就接着录，
没有（表头那一步没成）才另取号。已经审核过的单不动。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from bll.erp_api import catalog, match
from bll.erp_api.session import ErpError
from bll.erp_api.settings import NO_DEFAULTS, order_settings
from bll.numfmt import fmt_num, parse_num

MODEL_PATH = "/app/model/SellOrder.js"
_FIELD_SPLIT = re.compile(r"\}\s*,\s*\{")
_NAME = re.compile(r"name\s*:\s*'([A-Za-z0-9_]+)'")
_TYPE = re.compile(r"type\s*:\s*'([a-z]+)'")
_DEFAULT = re.compile(r"defaultValue\s*:\s*('([^']*)'|-?[0-9.]+)")
_FUNC_DEFAULT = re.compile(r"defaultValue\s*:\s*\(")
_EPS = 1e-6


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _num(value):
    return parse_num(value)


def _date(value) -> str:
    from bll import dates

    return dates.iso(dates.parse(value)) if _s(value) else ""


@dataclass
class Plan:
    draft: dict
    settings: dict
    customer: dict | None = None
    customer_candidates: list = field(default_factory=list)
    project: dict | None = None
    project_candidates: list = field(default_factory=list)
    lines: list = field(default_factory=list)       # [{glass_no, product, item, candidates, width, height, qty, price}]
    order_date: str = ""
    delivery_date: str = ""
    #: 表头里由单据 / ERP 客户档案推出来的几格（`_derive`；客户换了重推）
    salesman: str = ""
    salesman_from: str = ""     # 「单据」/「ERP 客户档案」
    pack_text: str = ""         # 加工要求里包装那一行逗号前面那一截（没有这一行是空串）
    pack_type: str = ""         # 对成的 ERP 包装方式；有那一行却对不上、又没配「见任务单」那一项时空着
    fh_type: str = ""
    dly_addr: str = ""

    def problems(self) -> list[str]:
        """不录的理由（一条一句，不带句号）；空 = 能录。"""
        out = []
        if not self.settings.get("order_defaults"):
            out.append(NO_DEFAULTS.rstrip("。"))
        if self.customer is None:
            out.append(f"客户「{_s(self.draft.get('customer')) or '未提供'}」在 ERP 里没对上")
        else:
            if _s(self.customer.get("IsHT")) == "T":
                out.append(f"客户「{self.customer.get('CTName', '')}」在 ERP 里是合同户，订单要先关联它在 ERP 里的销售合同，"
                           "程序还建不了销售合同")
            if not self.salesman:
                out.append("单据上没写业务员，ERP 客户档案上也没有")
        if self.pack_text and not self.pack_type:
            out.append(f"包装「{self.pack_text}」在 ERP 的包装方式里没对上")
        if not self.lines:
            out.append("没有明细")
        if not self.delivery_date:
            out.append("没有交货日期")
        for i, line in enumerate(self.lines, 1):
            if line["item"] is None:
                out.append(f"第 {i} 行的产品「{line['product'] or '未提供'}」在 ERP 里没对上")
            missing = [n for n, k in (("宽", "width"), ("高", "height"), ("数量", "qty")) if not line[k]]
            if missing:
                out.append(f"第 {i} 行没写{'、'.join(missing)}")
        return out


def make_plan(session, draft: dict, *, conn=None, prof: dict | None = None, refresh: bool = False) -> Plan:
    """取清单、逐格对上。网络 / ERP 出错抛 ErpError；对不上的不抛，留在 `plan.problems()` 里。"""
    settings = order_settings(prof)
    hours = settings["catalog_hours"]
    products = catalog.products(session, refresh=refresh, max_hours=hours)
    customers = catalog.customers(session, refresh=refresh, max_hours=hours)
    plan = Plan(draft=dict(draft or {}), settings=settings,
                order_date=_date(draft.get("order_date")), delivery_date=_date(draft.get("delivery_date")))
    number = _s(draft.get("customer_no"))
    if number and not any(c.get("CTNo") == number for c in customers):
        fresh = catalog.customer_by_no(session, number)       # 缓存之后才建的客户：按编号现查这一家
        customers = [*customers, fresh] if fresh else customers
    got = match.match_customer(draft.get("customer"), number, customers, conn=conn)
    plan.customer, plan.customer_candidates = got["item"], got["candidates"]
    if plan.customer is not None:
        _fill_projects(session, plan, conn)
    _derive(plan)
    for row in draft.get("items") or []:
        if not isinstance(row, dict):
            continue
        hit = match.match_product(row.get("product_config"), products, conn=conn)
        qty = _num(row.get("qty"))
        plan.lines.append({"glass_no": _s(row.get("glass_no")), "product": _s(row.get("product_config")),
                           "item": hit["item"], "candidates": hit["candidates"],
                           "width": _num(row.get("width_mm")), "height": _num(row.get("height_mm")),
                           "qty": int(qty) if qty and float(qty).is_integer() else qty,
                           "price": _num(row.get("unit_price"))})
    return plan


_PACK_TOKEN = re.compile(r"^(?:(?:双面|单面|室内面|室外面)?贴膜(?:（[^）]*）)?|珍珠棉|铁架|裸片|裸包|.{1,12}包装)$")
_SHIP_TO = re.compile(r"送(?:至|到)([^，,。；;]+)")


def pack_parts(requirements) -> tuple[str, str]:
    """加工要求里包装与提货那一行（程序定型的「双面贴膜+木箱包装，送至济南。」）拆成 (包装那一截, 逗号后面那一截)。
    几截都得是包装的说法才算这一行（膜系、钢化那几行里顺带提的不算）；有几行取最后一行；没有回 ("", "")。"""
    lines = requirements if isinstance(requirements, list) else str(requirements or "").splitlines()
    found = ("", "")
    for raw in lines:
        line = re.sub(r"\s+", "", _s(raw)).rstrip("。；;")
        if not line:
            continue
        head, _, tail = line.partition("，")
        head = re.sub(r"^包装[:：]", "", head).replace("、", "+")
        parts = [x for x in head.split("+") if x]
        if parts and all(_PACK_TOKEN.match(x) for x in parts):
            found = ("+".join(parts), tail)
    return found


def _derive(plan: Plan) -> None:
    """业务员、包装方式、运输方式、送货地址（纯函数；配置在 `order_settings`）。"""
    settings, draft = plan.settings, plan.draft
    own = _s(draft.get("salesman"))
    keeper = _s((plan.customer or {}).get("BPName"))
    plan.salesman, plan.salesman_from = (own, "单据") if own else ((keeper, "ERP 客户档案") if keeper else ("", ""))
    plan.pack_text, tail = pack_parts(draft.get("requirements"))
    table = {match.norm(k): _s(v) for k, v in (settings.get("pack_types") or {}).items() if _s(v)}
    plan.pack_type = (table.get(match.norm(plan.pack_text)) or _s(settings.get("pack_type_other"))) if plan.pack_text else ""
    fh = settings.get("delivery_fh") or {}
    plan.fh_type = _s(fh.get(_s(draft.get("delivery_mode"))))
    if not plan.fh_type and tail:
        for key in sorted(fh, key=len, reverse=True):
            if _s(key) and _s(key) in tail and _s(fh[key]):
                plan.fh_type = _s(fh[key])
                break
    place = _SHIP_TO.search(tail)
    plan.dly_addr = place.group(1).strip() if place else ""


def _fill_projects(session, plan: Plan, conn) -> None:
    ct_no = plan.customer["CTNo"]
    found = match.match_project(plan.draft.get("project_name"), ct_no, catalog.projects(session, ct_no), conn=conn)
    plan.project, plan.project_candidates = found["item"], found["candidates"]


def choose_customer(session, plan: Plan, customer: dict, *, conn=None) -> None:
    """人挑了客户：记下（下次同名直接对上）、重取这个客户的项目。"""
    plan.customer = customer
    if conn is not None and _s(plan.draft.get("customer")):
        match.remember(conn, "c", plan.draft["customer"], customer["CTNo"], customer.get("CTName", ""))
    _fill_projects(session, plan, conn)
    _derive(plan)


def choose_project(plan: Plan, project: dict | None, *, conn=None) -> None:
    """人挑了项目（None = 这一单不挂项目）。"""
    plan.project = project
    name = _s(plan.draft.get("project_name"))
    if conn is not None and project is not None and name and plan.customer is not None:
        match.remember(conn, "j", name, project["ProjectCode"], project.get("ProjectName", ""),
                       scope=plan.customer["CTNo"])


def choose_product(plan: Plan, index: int, item: dict, *, conn=None) -> None:
    """人给第 index 行（从 0 数）挑了 ERP 产品：同名的几行一起换上、记下。"""
    name = plan.lines[index]["product"]
    for line in plan.lines:
        if match.norm(line["product"]) == match.norm(name):
            line["item"], line["candidates"] = item, []
    if conn is not None and name:
        match.remember(conn, "p", name, item["ItemID"], item.get("ItemName", ""))


# ---- 表头 ----
def model_fields(js: str) -> dict:
    """从 ERP 前端模型脚本读出 {字段: 缺省值}（calculate 字段不要）。读不出回 {}。"""
    try:
        part = js[js.index("fields"):js.index("proxy")]
    except ValueError:
        return {}
    out: dict = {}
    for block in _FIELD_SPLIT.split(part):
        name = _NAME.search(block)
        if not name or "calculate" in block:
            continue
        typ = (_TYPE.search(block).group(1) if _TYPE.search(block) else "string")
        blank = {"int": 0, "float": 0.0, "boolean": False}.get(typ, "")
        found = _DEFAULT.search(block)
        value = blank
        if found and not _FUNC_DEFAULT.search(block):
            raw = found.group(2) if found.group(2) is not None else found.group(1)
            number = parse_num(raw)
            if typ == "int":
                value = int(number) if number is not None else blank
            elif typ == "float":
                value = float(number) if number is not None else blank
            else:
                value = raw
        out[name.group(1)] = value
    return out


def _blank_like(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return 0
    return ""


def header_payload(plan: Plan, issued: dict, fields: dict, extra_keys: dict) -> dict:
    """新单表头整条记录（纯函数）：模型缺省 → 取号回来的 → 本厂缺省 → 这一单的值。"""
    rec = {k: _blank_like(v) for k, v in extra_keys.items() if k not in fields}
    rec.update(fields)
    shortdate = _s(issued.get("shortdate"))
    rec.update({
        "DJID": int(issued.get("Id") or 0), "DJNo": _s(issued.get("maxcode")), "DJDate": plan.order_date or shortdate,
        "OPID": _s(issued.get("usercode")), "OPName": _s(issued.get("username")),
        "Currency": _s(issued.get("Currency")), "Curcy": _s(issued.get("Currency")),
        "ExRate": float(_num(issued.get("ExRate")) or 1.0), "AttachCode": _s(issued.get("attachcode")),
        "add_VersionNo": issued.get("versionno") or 0, "Placed": "F",
    })
    defaults = plan.settings.get("order_defaults") or {}
    rec.update(defaults)
    category = _s(plan.customer.get("FCat"))
    if category:                     # 统计分类随客户档案（真单 33 / 35 一样）；按分类改的那几格压过缺省
        rec["StatisticsType"] = category
        rec.update((plan.settings.get("by_category") or {}).get(category) or {})
    draft = plan.draft
    req = draft.get("requirements") or []
    req = [_s(x) for x in (req if isinstance(req, list) else str(req).splitlines()) if _s(x)]
    rec.update({
        "CTNo": plan.customer["CTNo"], "CTName": plan.customer.get("CTName", ""),
        "ProjectCode": plan.project["ProjectCode"] if plan.project else "",
        "ProjectName": plan.project.get("ProjectName", "") if plan.project else "",
        "JHDate": plan.delivery_date,
        "BizOpName": plan.salesman,
        "QltyMem": plan.settings.get("requirements_join", "&").join(req),
        # 运输方式认不出就空着（ERP 前端模型的缺省是「自提」，不让它替人选）
        "FHType": plan.fh_type or _s(defaults.get("FHType")),
    })
    if plan.pack_type:
        rec["PackType"] = plan.pack_type
    if plan.dly_addr:
        rec["DlyAddr"] = plan.dly_addr
    return rec


def _existing(session, djno: str) -> dict | None:
    rows = catalog.records(session.get_json("/SellOrder/List", {"DJNo": djno, "page": 1, "start": 0, "limit": 5}))
    return next((r for r in rows if _s(r.get("DJNo")) == djno), None)


def _lines(session, djno: str) -> list[dict]:
    return catalog.records(session.get_json("/SellOrder/Line", {"djno": djno}))


def _check_stop(should_stop) -> None:
    if should_stop is not None and should_stop():
        raise ErpError("已停下来了。", code="stopped")


def execute(session, plan: Plan, *, state: dict | None = None, on_state=None, progress=None, should_stop=None) -> dict:
    """录进 ERP 并回读核对。返回 {"djno", "djid", "header", "lines"}；没成抛 ErpError。

    `state`：上一次记下的 {"djno", "djid"}（接着录同一张）；`on_state(dict)`：每到一步把要记的交给调用方存；
    `progress(一句)`：给底栏；`should_stop()`：人按了停止。"""
    problems = plan.problems()
    if problems:
        raise ErpError("没有录：" + "；".join(problems) + "。", code="plan")

    def say(text: str) -> None:
        if progress is not None:
            progress(text)

    settings = plan.settings
    state = dict(state or {})
    head = _existing(session, state["djno"]) if state.get("djno") else None
    if head is not None and _s(head.get("Placed")) not in ("", "F"):
        raise ErpError(f"ERP 里的 {state['djno']} 已经审核过，没有再动。", code="refused")
    if head is None:
        _check_stop(should_stop)
        say("正在取 ERP 新单号")
        issued = session.post_form("/CodeFormat/MaxCode", {"code": settings["menu_code"], "parentcode": "",
                                                           "FPrefix": settings["order_prefix"]})
        djno, djid = _s((issued or {}).get("maxcode")), int((issued or {}).get("Id") or 0)
        if not djno or not djid:
            raise ErpError("ERP 没给新单号。", code="data")
        taken = session.post_form("/CodeFormat/ExistCode", {"id": djid, "code": djno, "parentcode": "",
                                                            "menucode": settings["menu_code"]})
        if isinstance(taken, dict) and taken.get("result"):
            raise ErpError(f"ERP 说新单号 {djno} 已经有了，没有录。", code="refused")
        fields = model_fields(session.get_text(MODEL_PATH))
        if "DJNo" not in fields or "CTNo" not in fields:
            raise ErpError("读不出 ERP 订单的字段表，没有录。", code="data")
        sample = catalog.records(session.get_json("/SellOrder/List", {"page": 1, "start": 0, "limit": 1}))
        state = {"djno": djno, "djid": djid, "step": "header"}
        if on_state is not None:
            on_state(dict(state))
        _check_stop(should_stop)
        say(f"正在建 ERP 订单 {djno}")
        session.post_json("/SellOrder/Edit", header_payload(plan, issued, fields, sample[0] if sample else {}))
        head = _existing(session, djno)
        if head is None:
            raise ErpError(f"ERP 说存好了，但查不到 {djno}。", code="verify")
    djno, djid = _s(head.get("DJNo")), int(head.get("DJID") or state.get("djid") or 0)
    state = {"djno": djno, "djid": djid, "step": "lines"}
    if on_state is not None:
        on_state(dict(state))

    old = _lines(session, djno)
    if old:
        session.post_form("/SellOrder/DelLine", {"djno": djno, "ids": ",".join(str(r.get("ID")) for r in old)})
    _check_stop(should_stop)
    say(f"正在录明细（{len(plan.lines)} 行）")
    rapid = [{"FLine": i, "ItemID": ln["item"]["ItemID"], "ItemName": ln["item"].get("ItemName", ""),
              "Width": ln["height"], "Length": ln["width"], "Num": ln["qty"], "FromOrder": ""}
             for i, ln in enumerate(plan.lines, 1)]
    session.post_form("/SellOrder/RapidInput", {"DJNo": djno, "lines": json.dumps(rapid, ensure_ascii=False),
                                                "SoType": _s((settings.get("order_defaults") or {}).get("SoTypeName")),
                                                "EditSzMFee": ""})
    by_line = {str(r.get("FLine")): r for r in _lines(session, djno)}
    edits = []
    for i, ln in enumerate(plan.lines, 1):
        row = by_line.get(str(i))
        if row is None:
            raise ErpError(f"ERP 里少了第 {i} 行明细。", code="verify")
        if ln["glass_no"]:
            edits.append((row.get("ID"), "Item", ln["glass_no"]))
        if ln["price"] is not None:
            edits.append((row.get("ID"), "Price", fmt_num(ln["price"])))
    for n, (fid, column, value) in enumerate(edits, 1):
        _check_stop(should_stop)
        if n % 20 == 1:
            say(f"正在填编号与单价（{n}/{len(edits)}）")
        session.post_form("/SellOrder/QuickEditLine", {
            "djno": djno, "column": column, "val": value, "fid": fid, "acad": "", "ucad": "", "drawingThumbnail": "",
            "base64dxf": "", "preventDJCalc": 0 if n == len(edits) else 1, "isBillChange": 0})

    say("正在回读核对")
    got = verify(plan, _lines(session, djno))
    if got:
        raise ErpError(f"ERP 里的 {djno} 和合同对不上：" + "；".join(got[:5]) + "。", code="verify")
    head = _existing(session, djno) or head
    state = {"djno": djno, "djid": djid, "step": "verified"}
    if on_state is not None:
        on_state(dict(state))
    return {"djno": djno, "djid": djid, "header": head, "lines": len(plan.lines)}


def verify(plan: Plan, rows: list[dict]) -> list[str]:
    """回读出来的明细和这一份对不对得上（纯函数）：不一样的一条一句，空 = 都对上。"""
    out = []
    if len(rows) != len(plan.lines):
        out.append(f"明细合同上 {len(plan.lines)} 行，ERP 里 {len(rows)} 行")
    by_line = {str(r.get("FLine")): r for r in rows}
    for i, ln in enumerate(plan.lines, 1):
        row = by_line.get(str(i))
        if row is None:
            continue
        for label, key, want in (("宽", "Length", ln["width"]), ("高", "Width", ln["height"]),
                                 ("数量", "Num", ln["qty"]), ("单价", "Price", ln["price"])):
            have = _num(row.get(key))
            if want is not None and (have is None or abs(float(have) - float(want)) > _EPS):
                out.append(f"第 {i} 行{label}合同上是 {want}，ERP 里是 {row.get(key)}")
        if ln["glass_no"] and _s(row.get("Item")) != ln["glass_no"]:
            out.append(f"第 {i} 行楼层编号合同上是「{ln['glass_no']}」，ERP 里是「{_s(row.get('Item'))}」")
        if ln["item"] is not None and row.get("ItemID") != ln["item"]["ItemID"]:
            out.append(f"第 {i} 行产品不是「{ln['item'].get('ItemName')}」")
    return out


def _money(value) -> float | None:
    got = _num(value)
    return round(float(got), 2) if got is not None else None


def push_for_order(conn, order_id, session, plan: Plan, *, progress=None, should_stop=None) -> tuple[dict, str]:
    """录这一单的待录入单（`bll/erp_entry`）：接着上一次记下的 JX 号录、每一步记账、回读对上之后写回订单号。
    返回 (结果, 一句给人看的话)。没成抛 ErpError（录到一半的号照样记在待录入单里，下次接着录）。"""
    from bll import erp_entry

    state = (erp_entry.load(conn, order_id) or {}).get("erp_state") or {}
    result = execute(session, plan, state=state, progress=progress, should_stop=should_stop,
                     on_state=lambda st: erp_entry.set_erp_state(conn, order_id, st))
    head = result.get("header") or {}
    erp = {"djno": result["djno"], "djid": result["djid"], "lines": result["lines"],
           **{k: head.get(k) for k in ("SumNum", "SumMJ", "ZJSMJ", "ZTaxAmt")}}
    back = erp_entry.mark_done(conn, order_id, result["djno"], erp)
    said = f"已录进 ERP：{result['djno']}，{result['lines']} 行。"
    ours, theirs = _money(plan.draft.get("total_amount")), _money(head.get("ZTaxAmt"))
    if ours is not None and theirs is not None and abs(ours - theirs) > 0.005:
        said += f"ERP 算的金额 {fmt_num(theirs)} 元，合同上 {fmt_num(ours)} 元。"
    return result, said + back
