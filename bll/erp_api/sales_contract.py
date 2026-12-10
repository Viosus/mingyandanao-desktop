"""ERP 的「加工销售合同」（S 号）：订单挂哪一张、没有合适的就按合同的价档新建一张（2026-11-18）。

为什么要挂
----------
LKD 里订单（JX）要「转合同」挂到一张销售合同上。锦绣前程 35 张真单里 31 张普通订单**全挂了**（客户是不是合同户都挂），
只有 4 张内部试制不挂；客户档案 IsHT = T（合同户）的，ERP 在尺寸确认那一步直接拦（「此客户为合同户，必须关联销售合同」）。
一张销售合同 = 客户 + 项目 + 业务员 + 一行一种产品（单价、预计面积、金额、核定提成点、返利平方单价），就是我们合同上的价档表；
一个客户有很多张（三河兴耀飞两年 70 张），有的一张挂十几张订单、有的一张合同一张单。

2026-11-18 在真 ERP 上建过一张测试合同（样品 / 一行 6mm白玻 / 0.01 元）、审核、建测试订单挂上、反审、全删掉：
- 取号 `/CodeFormat/MaxCode` {code: 2500, FPrefix: S}，表头 `/SaleSoCtrl/Edit` 整条 JSON（前端模型 `XZ.model.SaleSoCtrl`）；
- 明细先 `/SaleSoCtrl/AddDtl` {djno, Needinv, CTNo} 加一空行，再 `/SaleSoCtrl/EditDtl` 整条 JSON（`EditField` 写改的是哪一格；
  先改 ItemID，ERP 回填产品全名与工艺；再改单价、面积、金额、核定提成点、返利）；
- **审核要每行都填了「核定提成点」和「返利平方单价」**（ERP 原话「核定提成点和返利平方单价不能为空」）；合同上没有这两个数，
  所以新建时这两格要人填（0 也是一个答案，空着不审）；审核只有「免批」一项（`/BillOperate/SHItem` 菜单 2500）；
- 「转合同」的候选列表只列**审核过**的合同：`/SellOrder/SaleSoTurn?xtype=1`（CTName 按名称包含筛），一张的明细
  `/SellOrder/SaleSoTurn?xtype=2&djno=`（每行 LID）；
- 挂法有两种：`/SellOrder/SaleSoTurnAdd` xtype=add 按合同行**往订单里新加**几行（产品、合同价，尺寸空着）；
  xtype=loadsale {DJNo: S 号, Lids: 一个合同行, Ids: 订单里已录的几行, SoNo: JX 号} 把**已录好的明细**挂到合同那一行上——
  我们用后一种：明细照合同逐片录好，再按产品挂；挂上之后明细带 TransNo / TransID、ERP 把合同价写进 PFPrice，**我们填的单价不动**；
- 删合同：先反审（`BillPass` 用 SHItem 给的「反审」那一项）→ `/SaleSoCtrl/DeleteDtl` {djno, ids} → `/SaleSoCtrl/Delete`（整条 JSON）。

怎么挑（`prepare`，铁律 1：程序只认确定的，拿不准交给人挑）
----------------------------------------------------------
- 候选 = 这个客户（客户编号逐字相等）`contract_days` 天内审核过的合同，新的在前；看最新的 `contract_scan` 张的明细；
- 一张合同**盖得住**这一单 = 每一行的产品在它里面恰好有一行（几行同产品时按单价认出恰好一行）；按 ERP 产品编号没对上的，
  合同里恰好一种产品**名字**（归一后）和它对得上也算（`by_name`，2026-12-04：ERP 里同名产品常有几个），挑了这张合同那几行
  就换成合同里那个产品（`order_push.take_aligned`）；
- 盖得住、而且每一行的单价都等于合同那一行的单价的，恰好一张 → 自动挑它（多半就是同一份合同的又一批单）；
- 否则：每一行都有单价 → 缺省「新建一张」（我们这份合同就是新合同）；有行没单价 → 空着，等人挑；
- 合同户、或本厂资料 `contract_required` 开着的，不挂合同不录；别的客户可以选「不挂合同」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from bll.erp_api import catalog
from bll.erp_api.session import ErpError
from bll.numfmt import fmt_num, parse_num

MODEL_PATH = "/app/model/SaleSoCtrl.js"
#: 合同头里从候选列表带过来的几格
HEAD_KEYS = ("DJNo", "DJDate", "DJType", "CTNo", "CTName", "ProjectCode", "ProjectName", "InsNo", "BizOpId",
             "BizOpName", "DQDate", "FMemo", "DeptName", "FCtry", "Curcy", "ExRate", "PayType", "FKType", "LinkMan",
             "LinkTel", "DiscdRate", "ProjectArea", "Needinv")
LINE_KEYS = ("LID", "DJNo", "ItemID", "ItemNo", "ItemName", "Price", "MJ", "ZAmt", "Commission1", "FLPrice", "SoNum")
_EPS = 1e-6


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _num(value):
    return parse_num(value)


def item_id(value):
    """ERP 产品编号统一成数（产品清单里是数；合同明细那几个接口交回的可能是字，2026-12-04 复核：字对数一行都对不上）。"""
    text = _s(value)
    return int(text) if text.isdigit() else value


def _same_price(a, b) -> bool:
    x, y = _num(a), _num(b)
    return x is not None and y is not None and abs(float(x) - float(y)) <= _EPS


@dataclass
class Choice:
    """一张候选合同：表头、明细、按这一单的明细对上的结果。"""
    head: dict
    lines: list = field(default_factory=list)
    links: dict = field(default_factory=dict)      # {明细下标: LID}
    missing: list = field(default_factory=list)    # 产品不在这张合同里的明细下标
    ambiguous: dict = field(default_factory=dict)  # {明细下标: [LID…]}（同一种产品几行、单价也认不出）
    same_prices: bool = False                      # 对上的每一行单价都和合同那一行一样
    #: {明细下标: 合同那一行}：这一行的 ERP 产品和合同里的不是同一个编号、名字却对得上（`by_name`），挑了这张合同就换成合同里那个
    aligned: dict = field(default_factory=dict)
    #: 明细读过没有（2026-12-04：这家客户的合同全列出来，只有最新的 `contract_scan` 张先读明细，别的挑了再读，`order_push.load_contract`）
    loaded: bool = True

    @property
    def covers(self) -> bool:
        return not self.missing and not self.ambiguous

    @property
    def djno(self) -> str:
        return _s(self.head.get("DJNo"))


def candidates(session, customer: dict, *, days: int = 365, today: date | None = None) -> list[dict]:
    """这个客户审核过的销售合同（新的在前）。客户编号逐字相等才算（列表按名称包含筛，会带出名字相近的别家）。"""
    if today is None:
        from bll import clock

        today = clock.now().date()
    name, number = _s(customer.get("CTName")), _s(customer.get("CTNo"))
    if not name or not number:
        return []
    rows = catalog.records(session.get_json("/SellOrder/SaleSoTurn", {
        "xtype": "1", "CTName": name, "DJNo": "", "start": (today - timedelta(days=max(1, int(days)))).isoformat(),
        "end": today.isoformat()}))
    keep = [{k: r.get(k) for k in HEAD_KEYS} for r in rows if _s(r.get("CTNo")) == number and _s(r.get("DJNo"))]
    keep.sort(key=_newest_first, reverse=True)
    return keep


def _newest_first(head: dict) -> tuple:
    """排新旧：日期按日子认（ERP 交回的可能是「2026/9/5」，按字排会排错），再按单号。"""
    from bll import dates

    return (dates.iso(dates.parse(_s(head.get("DJDate"))[:10])) or _s(head.get("DJDate")), _s(head.get("DJNo")))


def contract_lines(session, djno: str) -> list[dict]:
    """一张合同的明细（转合同时的那份，带 LID）。"""
    rows = catalog.records(session.get_json("/SellOrder/SaleSoTurn", {"xtype": "2", "djno": _s(djno)}))
    return [_line(r) for r in rows if r.get("LID") not in (None, "")]


def _line(row: dict) -> dict:
    out = {k: row.get(k) for k in LINE_KEYS}
    out["ItemID"] = item_id(out.get("ItemID"))
    return out


def assign(lines: list[dict], clines: list[dict]) -> tuple[dict, list, dict]:
    """订单明细（`Plan.lines`）对合同明细：({下标: LID}, [缺的下标], {下标: [几个 LID]})（纯函数）。
    产品按 ERP 产品的 ItemID 认；同一种产品合同里有几行时按单价认出恰好一行，认不出算拿不准。"""
    links, missing, ambiguous = {}, [], {}
    for i, line in enumerate(lines):
        item = line.get("item")
        if item is None:
            continue
        same = [c for c in clines if _s(c.get("ItemID")) == _s(item.get("ItemID"))]
        if len(same) > 1 and line.get("price") is not None:
            narrowed = [c for c in same if _same_price(c.get("Price"), line.get("price"))]
            same = narrowed or same
        if len(same) == 1:
            links[i] = same[0]["LID"]
        elif not same:
            missing.append(i)
        else:
            ambiguous[i] = [c["LID"] for c in same]
    return links, missing, ambiguous


def name_keys(line: dict) -> set:
    """一行明细认合同用的名字（`match.product_key` 归一）：合同上写的产品名称、它现在对上的 ERP 产品名、
    换成带工序的产品之前那一个（`processes.apply_variants` 留在 `plain` 里）。"""
    from bll.erp_api import match

    names = [line.get("product")]
    item = line.get("item")
    if isinstance(item, dict):
        names.append(item.get("ItemName"))
    plain = line.get("plain")
    if isinstance(plain, (list, tuple)) and plain and isinstance(plain[0], dict):
        names.append(plain[0].get("ItemName"))
    return {k for k in (match.product_key(n) for n in names) if k}


def _known(names: dict, item, key: str) -> str:
    """产品清单里这个编号的那一格（`names` 的值是那一条产品，或只是名字）。"""
    got = names.get(item)
    if isinstance(got, dict):
        return _s(got.get(key))
    return _s(got) if key == "ItemName" else ""


def by_name(lines: list[dict], clines: list[dict], indexes, names: dict | None = None, keep=(), glue: str = "") -> dict:
    """{明细下标: [合同行…]}：按编号没对上（或还没对上 ERP 产品）的那几行，合同里**恰好一种产品**名字和它对得上（纯函数）。

    2026-12-04 第一次真录撞到的：挑了这家客户的销售合同，三行明细全报「不在销售合同里」——ERP 里同一个名字常有几个产品
    （按胶深各建一个、停用了又建一个），合同里用的是其中一个，我们这边对上的（或人挑过记住的、换成带工序的、要新建的）是另一个，
    按编号比就一行都挂不上。人在 ERP 里「转合同」时明细的产品本来就跟着合同走，所以名字（归一后）对得上、合同里只有这一种的，
    换成合同里那个产品；对得上两种以上的不猜、照旧算不在。`names`：{ItemID: ERP 产品名}（合同行回填的名字可能带工艺，先认产品清单里的名字）；
    `keep`：这几行不换（人在窗里刚挑的产品）；`glue`：合同上写的胶深——中空产品的胶深（编号末尾「-18」）也要一样，
    不一样的不换（合同里那个是别的胶深，换过去就录错了胶深；人在下拉里挑或新建）。"""
    from bll.erp_api import match

    names = names or {}
    out: dict = {}
    for i in indexes:
        if i in keep:
            continue
        want = name_keys(lines[i])
        if not want:
            continue
        hits = [c for c in clines
                if {match.product_key(_known(names, c.get("ItemID"), "ItemName")), match.product_key(c.get("ItemName"))} & want]
        if match.glue_applies(lines[i].get("product"), glue):
            hits = [c for c in hits
                    if match.glue_of(_known(names, c.get("ItemID"), "ItemNo") or c.get("ItemNo")) == str(glue).strip()]
        if len({c.get("ItemID") for c in hits}) == 1:
            out[i] = hits
    return out


def evaluate(head: dict, clines: list[dict], lines: list[dict], *, names: dict | None = None, keep=(),
             glue: str = "") -> Choice:
    """一张合同对这一单：先按 ERP 产品编号（`assign`），没对上的再按名字（`by_name`）。按名字对上的记在 `aligned`
    （挑了这张合同就换成合同里那个产品，`order_push.take_aligned`），算作挂得上。"""
    links, missing, ambiguous = assign(lines, clines)
    loose = [i for i in missing] + [i for i, ln in enumerate(lines) if ln.get("item") is None]
    aligned: dict = {}
    for i, hits in by_name(lines, clines, loose, names, keep, glue).items():
        price = lines[i].get("price")
        same = [c for c in hits if price is not None and _same_price(c.get("Price"), price)] if len(hits) > 1 else hits
        same = same or hits
        aligned[i] = same[0]
        if i in missing:
            missing.remove(i)
        if len(same) == 1:
            links[i] = same[0]["LID"]
        else:
            ambiguous[i] = [c["LID"] for c in same]
    by_lid = {c["LID"]: c for c in clines}
    same = bool(links) and all(_same_price(by_lid[lid].get("Price"), lines[i].get("price"))
                               for i, lid in links.items())
    return Choice(head=head, lines=clines, links=links, missing=missing, ambiguous=ambiguous, same_prices=same,
                  aligned=aligned)


@dataclass
class NewLine:
    """新建合同的一行：一种产品（ERP 产品）+ 单价，面积 / 金额是这一单合起来的；提成点、返利要人填。"""
    product: str
    item: dict
    price: float | None
    area: float = 0.0
    amount: float | None = None
    commission: str = ""
    rebate: str = ""
    rows: list = field(default_factory=list)       # 这一行管着订单明细的哪几行（下标）


def new_lines(lines: list[dict], *, rebate: str = "") -> list[NewLine]:
    """按「ERP 产品 + 单价」把订单明细收成新合同的几行（纯函数）。面积取合同上每一行印着的面积加起来（有一行没印就按
    宽 × 高 × 片数算那一行），四位；金额取合同上每一行印着的金额加起来，有一行没印就整行按 面积 × 单价（两位）。
    `rebate`：合同上写了返利（下单信息表那一格）就预填进每一行，没写空着。"""
    out: dict = {}
    sums: dict = {}
    for i, line in enumerate(lines):
        item = line.get("item")
        if item is None:
            continue
        price = _num(line.get("price"))
        key = (item.get("ItemID"), None if price is None else round(float(price), 6))
        got = out.get(key)
        if got is None:
            got = out[key] = NewLine(product=line.get("product") or item.get("ItemName", ""), item=item,
                                     price=None if price is None else float(price), rebate=_s(rebate))
        width, height, qty = _num(line.get("width")), _num(line.get("height")), _num(line.get("qty"))
        area = _num(line.get("area"))
        if area is not None:
            got.area += float(area)
        elif width and height and qty:
            got.area += float(width) * float(height) / 1e6 * float(qty)
        amount = _num(line.get("amount"))
        total = sums.setdefault(key, [0.0, True])
        if amount is None:
            total[1] = False
        else:
            total[0] += float(amount)
        got.rows.append(i)
    for key, got in out.items():
        got.area = round(got.area, 4)
        total, whole = sums[key]
        if whole:
            got.amount = round(total, 2)
        else:
            got.amount = round(got.area * got.price, 2) if got.price is not None else None
    return list(out.values())


def new_line_problems(rows: list[NewLine]) -> list[str]:
    out = []
    for n, row in enumerate(rows, 1):
        missing = [label for label, value in (("单价", row.price), ("核定提成点", _s(row.commission)),
                                              ("返利平方单价", _s(row.rebate))) if value in (None, "")]
        if missing:
            out.append(f"新建销售合同的第 {n} 行（{row.item.get('ItemName') or row.product}）没填{'、'.join(missing)}")
    return out


# ---- 新建 ----
def _blank_like(value):
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return 0
    return ""


def header_payload(plan, issued: dict, fields: dict, extra_keys: dict, defaults: dict, salesman_id: str) -> dict:
    """新合同表头整条记录（纯函数）：模型缺省 → 取号回来的 → 本厂缺省 → 这一单的值。"""
    rec = {k: _blank_like(v) for k, v in extra_keys.items() if k not in fields}
    rec.update(fields)
    shortdate = _s(issued.get("shortdate"))
    day = plan.order_date or shortdate
    rec.update({
        "ID": int(issued.get("Id") or 0), "DJNo": _s(issued.get("maxcode")), "DJDate": day, "DQDate": day,
        "OPID": _s(issued.get("usercode")), "OPName": _s(issued.get("username")),
        "Curcy": _s(issued.get("Currency")), "Currency": _s(issued.get("Currency")),
        "ExRate": float(_num(issued.get("ExRate")) or 1.0), "AttachCode": _s(issued.get("attachcode")), "Placed": "F",
    })
    rec.update(defaults or {})
    category = _s(plan.customer.get("FCat"))
    if category:
        rec["StatisticsType"] = category
        if "FCat" in rec:
            rec["FCat"] = category
        rec.update({k: v for k, v in ((plan.settings.get("by_category") or {}).get(category) or {}).items()
                    if k in rec or k in ("Needinv", "MinMJ")})
    deposit = _num(plan.draft.get("deposit"))
    rec.update({
        "CTNo": plan.customer["CTNo"], "CTName": plan.customer.get("CTName", ""),
        "ProjectCode": plan.project["ProjectCode"] if plan.project else "",
        "ProjectName": plan.project.get("ProjectName", "") if plan.project else "",
        "BizOpName": plan.salesman, "BizOpId": salesman_id,
        "ZAmt": round(sum(r.amount or 0 for r in plan.new_contract), 2),
    })
    if deposit is not None:
        rec["Deposit"] = float(deposit)
    if "Needinv" in rec:
        rec["Needinv"] = _s(rec["Needinv"])
    # 合同号（ERP 销售合同的 InsNo，挂上它的订单「编号」照它写）：客户合同号 / 订单号（2026-12-07 第 4 条）；项目地区同订单
    if "InsNo" in rec and _s(getattr(plan, "cno", "")):
        rec["InsNo"] = _s(plan.cno)
    if "ProjectArea" in rec and _s(getattr(plan, "project_area", "")):
        rec["ProjectArea"] = _s(plan.project_area)
    return rec


def _approve_once(session, menu_code, djno: str, title: str) -> str:
    """按一次审核（菜单里叫 `title` 的那一项；只有一项时就是它）。返回审完的 Placed。"""
    got = session.post_form("/BillOperate/SHItem", {"menucode": menu_code, "djno": djno}) or {}
    items = [i for i in (got.get("items") or []) if int(i.get("shbtn") or 0) == 0]
    pick = [i for i in items if not title or _s(i.get("shtitle")) == title]
    if len(pick) != 1:
        names = "、".join(_s(i.get("shtitle")) for i in items) or "（没有）"
        raise ErpError(f"ERP 里这张销售合同的审核项是 {names}，没有审核。", code="refused")
    param = {"djno": djno, "placed": "T"}
    param.update(pick[0])
    result = session.post_form("/BillOperate/BillPass", param) or {}
    errs = [_s(r.get("errmsg")) for r in (result.get("result") or []) if isinstance(r, dict) and _s(r.get("errmsg"))]
    if errs:
        raise ErpError("ERP 说：" + "；".join(errs), code="refused")
    head = contract_head(session, djno) or {}
    return _s(head.get("Placed"))


def contract_head(session, djno: str) -> dict | None:
    rows = catalog.records(session.get_json("/SaleSoCtrl/List", {"DJNo": djno, "page": 1, "start": 0, "limit": 5}))
    return next((r for r in rows if _s(r.get("DJNo")) == djno), None)


def create(session, plan, *, say=None, on_created=None) -> str:
    """按 `plan.new_contract` 在 ERP 里建一张销售合同并审核。返回 S 号；没成抛 ErpError。
    S 号一拿到就交给 `on_created`（调用方记进待录入单：中途断了再录接着用这一张，不另建）。"""
    settings = plan.settings
    prefix = _s(settings.get("contract_prefix"))
    if not prefix:
        raise ErpError("本厂资料里没配 ERP 销售合同的单号前缀（erp.contract_prefix），没有建合同。", code="config")
    issued = session.post_form("/CodeFormat/MaxCode", {"code": settings["contract_menu_code"], "parentcode": "",
                                                        "FPrefix": prefix}) or {}
    sno, sid = _s(issued.get("maxcode")), int(issued.get("Id") or 0)
    if not sno or not sid:
        raise ErpError("ERP 没给新的销售合同号。", code="data")
    taken = session.post_form("/CodeFormat/ExistCode", {"id": sid, "code": sno, "parentcode": "",
                                                        "menucode": settings["contract_menu_code"]})
    if isinstance(taken, dict) and taken.get("result"):
        raise ErpError(f"ERP 说新的销售合同号 {sno} 已经有了，没有建。", code="refused")
    from bll.erp_api.order_push import model_fields

    fields = model_fields(session.get_text(MODEL_PATH))
    if "DJNo" not in fields or "CTNo" not in fields:
        raise ErpError("读不出 ERP 销售合同的字段表，没有建合同。", code="data")
    sample = catalog.records(session.get_json("/SaleSoCtrl/List", {"page": 1, "start": 0, "limit": 1}))
    sid_of = salesman_id(session, plan.salesman)
    if on_created is not None:
        on_created(sno)
    if say:
        say(f"正在建 ERP 销售合同 {sno}")
    session.post_json("/SaleSoCtrl/Edit", header_payload(plan, issued, fields, sample[0] if sample else {},
                                                         settings.get("contract_defaults") or {}, sid_of))
    if contract_head(session, sno) is None:
        raise ErpError(f"ERP 说存好了，但查不到销售合同 {sno}。", code="verify")
    fill_lines(session, sno, plan)
    if say:
        say(f"正在审核销售合同 {sno}")
    approve_contract(session, settings, sno)
    return sno


def approve_contract(session, settings: dict, sno: str) -> None:
    """审核销售合同（「转合同」只列审过的）。审完不是「已审」抛 ErpError。"""
    placed = _approve_once(session, settings["contract_menu_code"], sno, _s(settings.get("contract_approve_item")))
    if placed != "T":
        raise ErpError(f"销售合同 {sno} 审完还不是「已审」（{placed or '制单'}），订单挂不上去。", code="refused")


def fill_lines(session, sno: str, plan) -> None:
    """合同明细：现有的删掉，按 `plan.new_contract` 一行一行加（AddDtl → 改产品 → 改单价等几格），回读核对。"""
    old = catalog.records(session.get_json("/SaleSoCtrl/Line", {"djno": sno}))
    if old:
        session.post_form("/SaleSoCtrl/DeleteDtl", {"djno": sno, "ids": ",".join(_s(r.get("LID")) for r in old)})
    needinv = _s((plan.settings.get("contract_defaults") or {}).get("Needinv"))
    for row in plan.new_contract:
        before = {r.get("LID") for r in catalog.records(session.get_json("/SaleSoCtrl/Line", {"djno": sno}))}
        session.post_form("/SaleSoCtrl/AddDtl", {"djno": sno, "Needinv": needinv, "CTNo": plan.customer["CTNo"]})
        fresh = [r for r in catalog.records(session.get_json("/SaleSoCtrl/Line", {"djno": sno})) if r.get("LID") not in before]
        if len(fresh) != 1:
            raise ErpError(f"销售合同 {sno} 加明细时 ERP 没给出新的一行。", code="verify")
        rec = dict(fresh[0])
        rec.update({"ItemID": row.item["ItemID"], "ItemNo": row.item.get("ItemNo", ""),
                    "ItemName": row.item.get("ItemName", ""), "ItemFName": row.item.get("ItemName", ""),
                    "EditField": "ItemID"})
        got = catalog.records(session.post_json("/SaleSoCtrl/EditDtl", rec))
        rec = dict(got[0]) if got else rec
        want = {"Price": row.price, "MJ": row.area, "ZAmt": row.amount, "Commission1": _s(row.commission),
                "FLPrice": _s(row.rebate)}
        rec.update(want)
        rec["EditField"] = "Price"
        got = catalog.records(session.post_json("/SaleSoCtrl/EditDtl", rec))
        rec = dict(got[0]) if got else rec
        for key in ("Commission1", "FLPrice", "MJ"):           # 只认 EditField 那一格的 ERP：没跟上的那几格再各改一次
            if not _matches(rec.get(key), want[key]):
                rec.update({key: want[key], "EditField": key})
                got = catalog.records(session.post_json("/SaleSoCtrl/EditDtl", rec))
                rec = dict(got[0]) if got else rec
    back = contract_lines_of(session, sno)
    if len(back) != len(plan.new_contract):
        raise ErpError(f"销售合同 {sno} 的明细合同上 {len(plan.new_contract)} 行，ERP 里 {len(back)} 行。", code="verify")


def _matches(have, want) -> bool:
    if isinstance(want, str):
        return _s(have) == want or (_num(have) is not None and _num(want) is not None
                                     and abs(float(_num(have)) - float(_num(want))) <= _EPS)
    return want is None or _same_price(have, want)


def contract_lines_of(session, sno: str) -> list[dict]:
    """合同自己的明细（`/SaleSoCtrl/Line`，没审核也读得到）。"""
    return [_line(r) for r in catalog.records(session.get_json("/SaleSoCtrl/Line", {"djno": sno}))]


def salesman_id(session, name: str) -> str:
    """业务员在 ERP 业务员名单（`/ReportForm/CombData?code=88`）里的编号；对不上回空串。"""
    target = _s(name)
    if not target:
        return ""
    for row in catalog.records(session.get_json("/ReportForm/CombData", {"code": 88})):
        if _s(row.get("OpName")) == target:
            return _s(row.get("OpID"))
    return ""


# ---- 挂上 ----
def link(session, djno: str, sno: str, groups: dict) -> None:
    """订单明细挂到合同行上：{LID: [订单明细 ID…]} 一组一次 `SaleSoTurnAdd`（xtype=loadsale）。"""
    for lid, ids in groups.items():
        if not ids:
            continue
        session.post_form("/SellOrder/SaleSoTurnAdd", {"DJNo": sno, "Lids": lid, "Ids": ",".join(str(i) for i in ids),
                                                       "xtype": "loadsale", "SoNo": djno})


def describe(choice: Choice) -> str:
    """一张候选给人看的一行：号、日期、项目、几种产品。"""
    head = choice.head
    bits = [choice.djno, _s(head.get("DJDate"))[:10], _s(head.get("ProjectName")) or "没有项目",
            f"{len(choice.lines)} 种产品" if choice.loaded else ""]
    return "　".join(x for x in bits if x)


def product_names(clines: list[dict], names: dict | None = None) -> list[str]:
    """一张合同里有哪几种产品（名字先认产品清单里的，照合同行的先后、不重复）——说「不在这张合同里」时摆出来。"""
    names = names or {}
    out: list[str] = []
    for c in clines:
        name = _known(names, c.get("ItemID"), "ItemName") or _s(c.get("ItemName"))
        if name and name not in out:
            out.append(name)
    return out


def line_text(cline: dict) -> str:
    price = _num(cline.get("Price"))
    return f"{_s(cline.get('ItemName'))}　{fmt_num(price) if price is not None else '未提供'} 元"
