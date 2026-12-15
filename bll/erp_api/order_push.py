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

加工要求能在窗里改（2026-11-23 用户：「一般来讲合同上的信息是不全的，所以很多营运人员会在erp的编辑加工要求界面补全信息。
可以给营运人员在明言大脑上直接给出这个选项，填写完之后连着编辑的加工要求一起录入。」）
-----------------------------------------------------------------------------------------
ERP 的「编辑加工要求」就是表头 `QltyMem` 那一格的多行框（`&` 当换行）。窗里那个框改了就调 `set_requirements`：
`plan.draft["requirements"]` 换成人改的那几行（合同上原来的那几行留在 `requirements_source`，「还原」与下次再开窗用），
照新的几行重推包装方式 / 运输方式 / 送货地址、工序（彩釉、均质做在哪几片）、胶深（同名产品按胶深挑、照胶深拼的「新建」草稿）。
录的时候 `header_payload` 交的就是改过的这几行。**接着录同一张时表头不重交**（改一张已有订单的表头没在真 ERP 上验过）：
ERP 里那张的加工要求和这次要录的不一样，结果里照实说一句（`header_kept`），不悄悄当成录上了。

工艺流程能在窗里勾（2026-12-07 第 7 条，用户：「需要把 ERP 的工艺流程打勾界面直接搬进录单窗里」）
-----------------------------------------------------------------------------------------
ERP 的「工艺流程」窗是一排勾选框（`/BaseItem/ProDict` 的 BaseWip 全部工序），挑几片、勾上要做的、保存（`SopWipsEdit`）。
录单窗里照它摆一张表（`flow_table`）：每种产品一行、ERP 工序字典全部工序一列，缺省勾着这一种产品原本要做的（ERP 产品各层的
工艺流程 + 打孔开夹、彩釉均质这几样要逐片加的）。人勾的记在 `draft["step_picks"]`（{归一的产品名: {on: [新勾上的], off: [勾掉的]}}，
`set_step`），工序（`step_routes`）跟着改，加工要求照勾上的补齐（勾掉的只拿掉光写着工序名的那一行，`steps.drop_bare`）；
审核时工艺确认之前新勾上的每一片加上、ERP 产品自带而勾掉的去掉（`erp_routes` → `approve.edit_processes`），ERP 不让去就停下说原因
（用户拍板，取代原先「只加不删」）。中空、夹层那几道是产品结构定的、字典里没有先后的排不进去，这两种不能新勾上（`steps.lock_reason`）。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from bll.erp_api import catalog, datadict, fees as erp_fees, masterdata, match, new_product, sales_contract
from bll.erp_api import processes as erp_processes
from bll.erp_api import steps as erp_steps
from bll.erp_api.session import ErpError
from bll.erp_api.settings import NO_DEFAULTS, order_settings
from bll.numfmt import fmt_num, parse_num

MODEL_PATH = "/app/model/SellOrder.js"
#: 录成了的那一句的开头（`push_for_order` 交回的「已录进 ERP：JX…」「已录进 ERP，分成 N 单：…」）。认「录成了没有」只用 `pushed`
PUSHED = "已录进 ERP"


def pushed(said) -> bool:
    """录进 ERP 那一串说的这一句是不是「录成了」（2026-12-15：订单助手据此扔掉点过的那一笔、把 JX 号记进对话）。"""
    return str(said or "").strip().startswith(PUSHED)


_FIELD_SPLIT = re.compile(r"\}\s*,\s*\{")
_NAME = re.compile(r"name\s*:\s*'([A-Za-z0-9_]+)'")
_TYPE = re.compile(r"type\s*:\s*'([a-z]+)'")
_DEFAULT = re.compile(r"defaultValue\s*:\s*('([^']*)'|-?[0-9.]+)")
_FUNC_DEFAULT = re.compile(r"defaultValue\s*:\s*\(")
_EPS = 1e-6
#: 回读核对时宽、高、数量、单价差多少算一样（2026-12-04 复核）：ERP 存数可能只留两位小数（宽 1654.33、弧长 1570.8 这种），
#: 按 1e-6 比，ERP 一舍入每一次重录都报「对不上」、怎么录都录不完
VERIFY_TOL = 0.005
#: 一单里最多给几种没对上的产品预备「新建」（每一种要读几个现成产品的层，几次请求）
MAX_NEW_PRODUCTS = 10
NEW_PRODUCT_MEMO = "明言大脑按合同新建"
NEW_ITEM_PREFIX = "new:"


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _num(value):
    return parse_num(value)


def _date(value) -> str:
    from bll import dates

    return dates.iso(dates.parse(value)) if _s(value) else ""


def _delivery(value, order_date: str) -> str:
    """交货日期写成 ERP 收的日子（2026-12-13 用户：「所有的信息都要整理成可以直接进入erp的格式」）：本来就是日子的照它；
    写的是天数（「工期 20 天」「7天」，`inbox.delivery_days.days_in`：恰好一个数才算）的照订单日期往后数；都不是回空串。"""
    got = _date(value)
    if got or not _s(value) or not order_date:
        return got
    from datetime import date, timedelta

    from bll.inbox.delivery_days import days_in

    days = days_in(value)
    if days is None:
        return ""
    try:
        return (date.fromisoformat(order_date) + timedelta(days=days)).isoformat()
    except ValueError:
        return ""


def pick_option(text, options) -> str:
    """单据上的一句话（包装「木箱」、运输「客户自提」）对上 ERP 下拉里的一项（2026-12-13）：归一之后一模一样的；不然恰好一项
    与它互相包含（「木箱」与「木箱包装」，两个字以上才算）；几项都写在这句话里、其中一项把别的都包住（「珍珠棉+木箱包装」里的
    「木箱」与「珍珠棉+木箱」）取包住的那一项。对不上、沾边的不止一项又分不出回空串（不猜，问人）。"""
    want = match.norm(text).replace("+", "")
    if not want:
        return ""
    opts = [_s(o) for o in options or () if _s(o)]
    same = [o for o in opts if match.norm(o).replace("+", "") == want]
    if len(same) == 1:
        return same[0]
    near = {}
    for o in opts:
        key = match.norm(o).replace("+", "")
        parts = [match.norm(p) for p in o.split("+") if match.norm(p)]
        if len(parts) > 1 and not all(p in want for p in parts):
            continue        # 「珍珠棉+木箱」要两样都写了才算：只写「珍珠棉」不替人添一个木箱
        if len(key) >= 2 and len(want) >= 2 and (key in want or want in key):
            near[o] = key
    if len(near) == 1:
        return next(iter(near))
    if near and all(k in want for k in near.values()):
        wide = [o for o, k in near.items() if all(other in k for other in near.values())]
        if len(wide) == 1:
            return wide[0]
    return ""


@dataclass
class Plan:
    draft: dict
    settings: dict
    customer: dict | None = None
    customer_candidates: list = field(default_factory=list)
    #: 人点了「新建客户」、在窗里填的那几格（`masterdata.NewCustomer`）；录的时候先建客户、第一个项目、启用
    new_customer: "masterdata.NewCustomer | None" = None
    project: dict | None = None
    project_candidates: list = field(default_factory=list)
    #: 这个客户名下全部启用着的项目（2026-11-26：对上了一个、或记住过一个时 `project_candidates` 是空的，窗里原先就只摆
    #: 那一个加「不挂项目」——对错了换不了；窗里把这几个都摆上。不摆进 `problems`、不存）
    all_projects: list = field(default_factory=list, repr=False)
    #: 人点了「新建项目」：录的时候先在 ERP 里建这个名字的项目（`masterdata.create_project`）；"" = 不新建
    new_project: str = ""
    #: 人点了「新建项目」、名字还没填（2026-12-13 用户「在录入erp界面的项目里面无法新建项目」：原先下拉里只在合同上写了项目名、
    #: 客户名下又没有这个名字时才有「新建项目」，名字也改不了）。`choose_new_project` 置上，挑了别的项目、换了客户清掉
    new_project_wanted: bool = False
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
    #: 联系人、联系电话（ERP 订单表头 LinkMan / Linktel；合同上、审单详情「联系人电话」里来的，窗里能改；2026-12-02）。
    #: 都没写时照 ERP 订单窗口自己带的那样：先项目的、再客户档案的（2026-12-07 第 1 条，`contact_options`）
    link_man: str = ""
    link_tel: str = ""
    #: 项目地区（ERP 订单表头 `ProjectArea`，名字连起来「河北省沧州市青县」）：缺省照 ERP 订单窗口自己带的那样 = 客户档案的省 + 市，
    #: 新客户照窗里挑的省市区县；人在窗里挑过的不盖（2026-12-07 第 3 条）
    project_area: str = ""
    #: ERP 订单表头「编号」（`CNo`）：客户合同号 / 客户订单号（2026-12-07 第 4 条）；挂了写着合同号的销售合同时 ERP 自己写那张的
    cno: str = ""
    #: ERP 包装方式 / 运输方式能挑的（ERP 数据字典 sdPackType / sdTranType，同 ERP 订单窗口那两格的下拉；读不出是空的）
    pack_options: list = field(default_factory=list, repr=False)
    fh_options: list = field(default_factory=list, repr=False)
    #: 销售合同（`sales_contract.py`）：要不要挂、挂哪一张（existing）还是新建一张（new）；"" = 还没定
    contract_required: bool = False
    contract_mode: str = ""
    contract: sales_contract.Choice | None = None
    contract_candidates: list = field(default_factory=list)
    new_contract: list = field(default_factory=list)      # [sales_contract.NewLine]
    #: 合同上的附加计费，各录成 ERP 的哪一项（`fees.py`）
    fees: list = field(default_factory=list)              # [fees.FeeLine]
    #: 没对上的产品，照 ERP 现成的产品拼好的「新建」草稿（`new_product.ProductDraft`），按归一的产品名
    product_drafts: dict = field(default_factory=dict)
    #: 加工要求里要做的工序（彩釉、均质…），每一种玻璃做在哪几片（`processes.py`）
    processes: list = field(default_factory=list)         # [processes.ProcessNeed]
    approve_until: str = "T"
    #: ERP 产品清单（`processes.apply_variants` 按工序重挑产品时用；不摆、不存）与合同上写的胶深
    catalog: list = field(default_factory=list, repr=False)
    glue: str = ""
    #: ERP 客户清单（2026-11-24 用户拍板「能搜全部客户」：窗里客户那一格能打字搜，候选不止相近的那几家；不摆、不存）
    all_customers: list = field(default_factory=list, repr=False)
    #: 表头里人在窗里改过的几格（2026-12-02 录单窗照 ERP 新建订单窗口排、表头能改）：{salesman / order_date / delivery_date /
    #: pack_type / fh_type / dly_addr: 值}；`_derive` 不再盖掉，存待录入单时记进 `draft["header_manual"]`
    manual: dict = field(default_factory=dict)
    #: ERP 业务员名单 [(名字, 编号)…]（`/ReportForm/CombData?code=88`；读不出是空的，空着就不核对业务员；不存）
    salesmen: list = field(default_factory=list, repr=False)
    #: 每一行明细这一片的工序（ERP 产品各层的工艺流程 + 审核时要逐片加的，`steps.py`）：{第几行: [工序…]}；不存
    step_routes: dict = field(default_factory=dict, repr=False)
    #: ERP 工序字典的先后 {工序: FLine}（`processes.wip_order`；读不出是空的）
    wip_order: dict = field(default_factory=dict, repr=False)
    #: ERP 工序字典全部工序名（「工艺流程」那张勾选表的列，照字典的先后；读不出是空的，表的列就用这一单各行的工序）
    wip_names: list = field(default_factory=list, repr=False)
    #: 每一行人勾之前的工序（ERP 产品各层的 + 审核时要逐片加的）与 ERP 产品自己的（只有各层那一份）：{第几行: [工序…]}；不存
    base_routes: dict = field(default_factory=dict, repr=False)
    layer_routes: dict = field(default_factory=dict, repr=False)
    #: 读过的 ERP 产品各层 {ItemID: [层…]}（同一个产品只读一次；不存）
    layer_cache: dict = field(default_factory=dict, repr=False)
    #: 加工要求框里的字是人改过的（改过之后产品换了只插新冒出来的工序名，不整份重排）
    req_manual: bool = False
    #: 上一次录到一半记下的 ERP 单号（录单窗「订单单号」那一格摆它；再录是接着这一张，`execute` 认它）
    resume_djno: str = ""
    #: 人挑了「新建」、录的时候要先在 ERP 数据字典里备好的：{glue: 胶深「18mm」 / pack: 包装方式 / tran: 运输方式}（`datadict`，
    #: 2026-12-04 用户「所有在erp里可以新建的都需要能新建」）；附加费名称挂在各行 `FeeLine.create` 上。存待录入单时记进 `draft["dict_new"]`
    new_entries: dict = field(default_factory=dict)
    #: 新客户那几格能挑的（`masterdata.customer_options`：统计分类、物流区域、省份、业务员；点了「新建客户」才读，`begin_new_customer`）
    #: 与读过的地区表下一级 {上一级: [下一级…]}（`region_children`）。录单窗与订单助手（`bll/order_assist/erp_ask.py`）共用，不存
    customer_options: dict | None = field(default=None, repr=False)
    region_kids: dict = field(default_factory=dict, repr=False)

    def problems(self) -> list[str]:
        """不录的理由（一条一句，不带句号）；空 = 能录。"""
        out = []
        if not self.settings.get("order_defaults"):
            out.append(NO_DEFAULTS.rstrip("。"))
        if self.customer is None and self.new_customer is None:
            out.append(f"客户「{_s(self.draft.get('customer')) or '未提供'}」在 ERP 里没对上")
        else:
            if self.new_customer is not None and self.customer is None:
                out.extend(self.new_customer.problems())
                if not self.settings.get("customer_defaults"):
                    out.append("本厂资料里没配 ERP 新客户的缺省值（erp.customer_defaults）")
            if not self.salesman:
                out.append("单据和审单详情上都没写业务员，ERP 客户档案上也没有")
            elif self.salesmen and self.salesman not in {n for n, _i in self.salesmen}:
                out.append(f"业务员「{self.salesman}」在 ERP 业务员里没有")
            if self.new_project_wanted and not self.new_project and self.project is None:
                out.append("新建项目没填名称")
            elif self.customer is not None and _s(self.customer.get("IsCountAR")) == "T" \
                    and self.project is None and not self.new_project:
                # ERP 客户档案「账款区分项目」：不挂项目的单录得进去、审不了（「客户账款区分项目，项目不能为空」，
                # 2026-11-18 真 ERP 测试单上撞到；锦绣前程 1889 家客户全是 T、审过的单全挂着项目）
                out.append(f"客户「{self.customer.get('CTName', '')}」在 ERP 里账款按项目分，这一单还没挑项目")
            out.extend(self.contract_problems())
        if self.pack_text and not self.pack_type:
            out.append(f"包装「{self.pack_text}」在 ERP 的包装方式里没对上")
        for key, name in self.new_entries.items():
            why = datadict.name_problem(key, name)
            if why:
                out.append(why)
        if not self.lines:
            out.append("没有明细")
        out.extend(part_problems(self))
        if not self.delivery_date:
            out.append("没有交货日期")
        out.extend(erp_fees.problems(self.fees))
        out.extend(erp_processes.problems(self.processes))
        unmatched = [i for i, line in enumerate(self.lines) if line["item"] is None]
        for rows, product in group_rows(self.lines, unmatched):
            draft = self.product_drafts.get(match.norm(product))
            why = f"（没法照现成的产品新建：{draft.problems[0]}）" if draft is not None and draft.problems else ""
            out.append(f"{rows}的产品「{product or '未提供'}」在 ERP 里没对上{why}")
        # 选了「新建产品」、之后草稿又拼不成了的（例：「新建胶深」又去掉了）：录的时候才报就晚了，先说
        broken = [i for i, line in enumerate(self.lines) if is_new_item(line["item"])
                  and getattr(self.product_drafts.get(match.norm(line["product"])), "problems", None)]
        for rows, product in group_rows(self.lines, broken):
            draft = self.product_drafts.get(match.norm(product))
            out.append(f"{rows}的产品「{product or '未提供'}」新建不了：{draft.problems[0]}")
        blank: dict = {}
        for i, line in enumerate(self.lines):
            missing = tuple(n for n, k in (("宽", "width"), ("高", "height"), ("数量", "qty")) if not line[k])
            if missing:
                blank.setdefault(missing, []).append(i)
        for missing, idx in blank.items():
            out.append(f"{row_text(idx)}没写{'、'.join(missing)}")
        # 单价（2026-12-07 第 5 条）：单子上没写、合同与约定价也补不上的，或单子与合同对不上的，人在录单窗里填了才放行
        differ = [i for i, line in enumerate(self.lines) if line.get("price") is None and line.get("price_note")]
        noprice = [i for i, line in enumerate(self.lines) if line.get("price") is None and not line.get("price_note")]
        if differ:
            out.append(f"{row_text(differ)}的单价单子和合同对不上，要人填")
        if noprice:
            out.append(f"{row_text(noprice)}没写单价")
        return out

    def contract_problems(self) -> list[str]:
        """销售合同那一块不录的理由（客户已对上才问）。"""
        if not self.contract_required:
            return []
        name = self.customer.get("CTName", "") if self.customer else ""
        if self.contract_mode == "existing" and self.contract is not None:
            sno = self.contract.djno
            has = sales_contract.product_names(self.contract.lines, catalog_names(self))
            tail = f"（这张合同里是：{'、'.join(has[:3])}{'等' if len(has) > 3 else ''}）" if has else ""
            out = [f"{rows}的产品「{product or '未提供'}」不在销售合同 {sno} 里{tail}"
                   for rows, product in group_rows(self.lines, self.contract.missing)]
            if self.contract.ambiguous:
                out.append(f"{row_text(sorted(self.contract.ambiguous))}的产品在销售合同 {sno} 里有几行，没挑是哪一行")
            return out
        if self.contract_mode == "new":
            out = []
            if not _s(self.settings.get("contract_prefix")):
                out.append("本厂资料里没配 ERP 销售合同的单号前缀（erp.contract_prefix）")
            if not self.settings.get("contract_defaults"):
                out.append("本厂资料里没配 ERP 新销售合同的缺省值（erp.contract_defaults）")
            if not self.new_contract:
                out.append("新建销售合同没有一行")
            return out + sales_contract.new_line_problems(self.new_contract)
        if self.customer and _s(self.customer.get("IsHT")) == "T":
            return [f"客户「{name}」在 ERP 里是合同户，还没挑销售合同"]
        return ["还没挑销售合同"]


def make_plan(session, draft: dict, *, conn=None, prof: dict | None = None, refresh: bool = False) -> Plan:
    """取清单、逐格对上。网络 / ERP 出错抛 ErpError；对不上的不抛，留在 `plan.problems()` 里。"""
    settings = order_settings(prof)
    hours = settings["catalog_hours"]
    products = catalog.products(session, refresh=refresh, max_hours=hours)
    customers = catalog.customers(session, refresh=refresh, max_hours=hours)
    if not refresh and _stale_and_unmatched(session, draft, products, customers, conn, settings):
        # 这一单有对不上的客户 / 产品、本机的清单又是一阵子之前取的：多半是今天才在 ERP 里建的，重取一次再对
        # （2026-12-04 复核：原先清单缓存 24 小时、窗里没有重取，ERP 里今天建的客户 / 产品看不见，只好「新建」出重复的）
        products = catalog.products(session, refresh=True, max_hours=hours)
        customers = catalog.customers(session, refresh=True, max_hours=hours)
    order_date = _date(draft.get("order_date"))
    plan = Plan(draft=dict(draft or {}), settings=settings,
                order_date=order_date, delivery_date=_delivery(draft.get("delivery_date"), order_date))
    # 合同上原来那几行（「还原」与下次再开窗认合同换没换用）；接着上一次改过的那一份时 `carry_requirements` 已经带着
    if not isinstance(plan.draft.get("requirements_source"), list):
        plan.draft["requirements_source"] = requirement_lines(plan.draft.get("requirements"))
    plan.manual = {k: _s(v) for k, v in (plan.draft.get("header_manual") or {}).items() if k in HEADER_KEYS}
    plan.new_entries = {k: datadict.clean(k, v) for k, v in (plan.draft.get("dict_new") or {}).items()
                        if k in NEW_ENTRY_KEYS and not datadict.name_problem(k, v)}
    number = _s(draft.get("customer_no"))
    if number and not any(c.get("CTNo") == number for c in customers):
        fresh = catalog.customer_by_no(session, number)       # 缓存之后才建的客户：按编号现查这一家
        customers = [*customers, fresh] if fresh else customers
    got = match.match_customer(draft.get("customer"), number, customers, conn=conn)
    plan.customer, plan.customer_candidates = got["item"], got["candidates"]
    plan.all_customers = list(customers)
    if plan.customer is not None:
        _fill_projects(session, plan, conn)
        _keep_customer(conn, plan.customer)
    _derive(plan)
    glue = new_product.glue_depth(content_requirements(plan))
    plan.catalog, plan.glue = products, glue
    namer = _Namer(draft, products)
    for row in draft.get("items") or []:
        if not isinstance(row, dict):
            continue
        raw = _s(row.get("product_config"))
        product, code, own_glue, hit, notes = namer.line(raw, conn=conn, glue=glue)
        qty = _num(row.get("qty"))
        plan.lines.append({"glass_no": _s(row.get("glass_no")), "product": product,
                           "code": code, "glue": own_glue, "spelled": notes,
                           "item": hit["item"], "candidates": hit["candidates"], "how": hit["how"],
                           "width": _num(row.get("width_mm")), "height": _num(row.get("height_mm")),
                           "qty": int(qty) if qty and float(qty).is_integer() else qty,
                           "price": _num(row.get("unit_price")), "area": _num(row.get("area_m2")),
                           "amount": _num(row.get("amount")),
                           # 单价的出处（单子上写的空着；「合同」「约定价」「人填」）与单子、合同对不上时两边的说法、
                           # 照单据格式读的那一份是哪一张加工单、客户图号（2026-12-07 第 4、5 条）
                           "price_from": _s(row.get("price_from")), "price_note": _s(row.get("price_note")),
                           "group": _s(row.get("sheet")), "drawing_no": _s(row.get("drawing_no")),
                           # 一份合同分几单录时这一行录进第几单（2026-12-07 第 2 条，从 1 数；窗里改，记回待录入单）
                           "part": part_of(row.get("part"))})
    plan.processes = erp_processes.plan_needs(content_requirements(plan), [ln["product"] for ln in plan.lines], settings)
    erp_processes.apply_variants(plan)
    _plan_new_products(session, plan, products)
    plan.approve_until = _s(settings.get("approve_until")) or "T"
    extras = [e for e in (draft.get("contract_extras") or []) if isinstance(e, dict)]
    if extras:
        plan.fees = erp_fees.plan_fees(extras, plan.lines, settings, erp_fees.options_from(session))
    if plan.customer is not None:
        _prepare_contract(session, plan)
    plan.salesmen = _salesmen(session)
    plan.pack_options = _dict_names(session, "sdPackType")
    plan.fh_options = _dict_names(session, "sdTranType")
    _derive(plan)               # 包装、运输方式再照 ERP 自己那两份下拉认一遍（2026-12-13，`pick_option`）
    refresh_steps(session, plan, first=True)
    return plan


def _stale_and_unmatched(session, draft: dict, products: list, customers: list, conn, settings: dict) -> bool:
    """这一单的客户或哪一行的产品按本机清单对不上，而清单取回来已经超过 `catalog_recheck_minutes`（0 = 不重取）。"""
    minutes = float(settings.get("catalog_recheck_minutes") or 0)
    if minutes <= 0:
        return False
    ages = [catalog.cache_age(session.host, name) for name in ("products.json", "customers.json")]
    if all(a is None or a < minutes * 60 for a in ages):
        return False
    number = _s(draft.get("customer_no"))
    known_no = number and any(c.get("CTNo") == number for c in customers)
    if not known_no and match.match_customer(draft.get("customer"), number, customers, conn=conn)["item"] is None             and _s(draft.get("customer")):
        return True
    glue = new_product.glue_depth(requirement_lines(draft.get("requirements")))
    namer = _Namer(draft, products)
    for row in draft.get("items") or []:
        if isinstance(row, dict) and _s(row.get("product_config")) and namer.line(
                _s(row.get("product_config")), conn=conn, glue=glue)[3]["item"] is None:
            return True
    return False


class _Namer:
    """这一单每一行拿什么名字去对 ERP 产品（`make_plan` 与「清单要不要重取」同一份，2026-12-13）：

    1. 上游大厂自己的产品结构代号（旗滨「10(C)WM(KNG178W)#2+12E(国结)+…-YK》18.0」，2026-12-08）：单据认得出是那家的，
       照那家的写法规则写成 ERP 产品名（`terms.erp_name`），代号里的胶深是这一行自己的；
    2. 原写法在 ERP 产品清单里一字对得上（归一之后）、或人挑过记住了：照旧用原写法；
    3. 都不是：照转合同那一份写成 ERP 的写法再去对（`product_name.spelled`，用户 2026-12-13「系统并没有把产品名称自动翻译成
       正确录入格式」）——对上了用对上的，对不上照旧摆候选，「新建产品」拿改写过的那一串去拼。
    改写过的（1、3）原来的写法留在 `code`（录单窗「合同上的产品」那一列摆它、返利照它记）。本厂规则只取一次（几行共用）。"""

    def __init__(self, draft: dict, products: list) -> None:
        self.products = products
        self.terms_context = " ".join(_s(draft.get(k)) for k in ("format_title", "customer", "source_file"))
        self.context = "\n".join(requirement_lines(draft.get("requirements")))
        self._known = None
        self._rules = None

    def _in_catalog(self, name: str) -> bool:
        if self._known is None:
            self._known = {match.product_key(p.get("ItemName")) for p in self.products if isinstance(p, dict)}
        return match.product_key(name) in self._known

    def line(self, raw: str, *, conn=None, glue: str = "") -> tuple[str, str, str, dict, list]:
        """(拿去对的名字, 原写法（没改写是空串）, 这一行自己的胶深, `match_product` 的结果, 按本厂缺省补了什么)。"""
        from bll.terms import library as terms

        alias = terms.erp_name(raw, self.terms_context) if raw else None
        if alias is not None:
            hit = match.match_product(alias.name, self.products, conn=conn, glue_depth=alias.glue or glue)
            return alias.name, raw, alias.glue, hit, []
        hit = match.match_product(raw, self.products, conn=conn, glue_depth=glue)
        if not raw or hit["item"] is not None or self._in_catalog(raw):
            return raw, "", "", hit, []
        from bll.erp_api import product_name

        if self._rules is None:
            self._rules = product_name.program_rules()
        got = product_name.spelled(raw, self.context, self._rules)
        # 先认 ERP 里一字有的（添了「(结)」「暖边」的那一份在前：合同加工要求说了，ERP 里又正好有这个产品）
        for name in dict.fromkeys((got.marked, got.plain)):
            if name and match.product_key(name) != match.product_key(raw) and self._in_catalog(name):
                return name, raw, "", match.match_product(name, self.products, conn=conn, glue_depth=glue), got.notes
        # ERP 里都没有：每一层都认得出才换成只换写法的那一份（「新建产品」拿它去拼）；有一层认不出照原样
        if got.readable and got.plain and match.product_key(got.plain) != match.product_key(raw):
            return got.plain, raw, "", match.match_product(got.plain, self.products, conn=conn, glue_depth=glue), got.notes
        return raw, "", "", hit, []


def _dict_names(session, dicttype: str) -> list[str]:
    """ERP 数据字典里启用着的那几项的名字（同 ERP 订单窗口下拉那一份）；读不出回 []（按了停止照抛）。"""
    try:
        rows = catalog.records(session.get_json("/DataDict/List", {"dicttype": dicttype}))
    except ErpError as exc:
        if exc.code == "stopped":
            raise
        return []
    return list(dict.fromkeys(_s(r.get("Name")) for r in rows if _s(r.get("Name")) and _s(r.get("Placed") or "T") == "T"))


def _salesmen(session) -> list:
    """ERP 业务员名单 [(名字, 编号)…]；读不出回 []（按了停止照抛）。"""
    try:
        return masterdata.salesmen(session)
    except ErpError as exc:
        if exc.code == "stopped":
            raise
        return []


def line_glue(plan: Plan, line: dict) -> str:
    """这一行的胶深：产品代号里写着的（旗滨「…-YK》18.0」，2026-12-08）优先，不然是合同加工要求里写的那一个（`plan.glue`）。"""
    return _s(line.get("glue")) or plan.glue


def _plan_new_products(session, plan: Plan, products: list[dict]) -> None:
    """没对上的产品，各照 ERP 现成的产品拼一个「新建」草稿（只读 ERP；拼不成的理由留在草稿里，`problems()` 说出来）。"""
    names = []
    for line in plan.lines:
        key = match.norm(line["product"])
        same = any(match.same_product(c, line["product"], line_glue(plan, line)) for c in line["candidates"])
        if line["item"] is None and key and key not in names and not same:     # ERP 里已经有同名（同胶深）的：人在候选里挑，不另建
            names.append(key)
    if not names:
        return
    hj = _hj(session, plan)
    dicts = None                                    # 读过的 ERP 字典：同一个产品类别的几份草稿接着用（拼缺的那一层要它）
    for key in names[:MAX_NEW_PRODUCTS]:
        line = next(ln for ln in plan.lines if match.norm(ln["product"]) == key)
        draft = plan.product_drafts[key] = _draft_for(session, plan, line["product"], products, hj, dicts=dicts,
                                                      glue=line_glue(plan, line))
        dicts = draft.dicts or dicts


def _hj(session, plan: Plan) -> list | None:
    """ERP 胶深字典里有的几档（`new_product.hj_options`）；人挑了「新建胶深」的那一档也算有（录的时候先加，`_ensure_dicts`）。"""
    hj = new_product.hj_options(session)
    glue = plan.new_entries.get("glue")
    if hj is not None and glue and glue not in hj:
        hj = [*hj, glue]
    return hj


def _draft_for(session, plan: Plan, name: str, products: list[dict], hj, picks: dict | None = None,
               dicts=None, dead: dict | None = None, glue: str = "") -> "new_product.ProductDraft":
    """照 ERP 现成的产品拼一份「新建」草稿；读 ERP 没成也交回一份（理由在 `problems` 里）。按了停止照抛。
    `picks`：人在「新建产品」那一窗里逐层挑的 {层号: ERP 层名}（2026-12-02）；`dead`：上一份记下的读不到的层名（接着不摆）；
    `glue`：这一行自己的胶深（产品代号里写着的，`line_glue`），和合同加工要求里的不一样时照它拼。"""
    requirements = content_requirements(plan)
    if glue and glue != plan.glue:
        requirements = [f"胶深{glue}mm", *requirements]     # `new_product.glue_depth` 认第一个
    try:
        return new_product.plan_product(session, name, products, requirements=requirements,
                                        hj_values=hj, picks=picks, dicts=dicts, dead=dead)
    except ErpError as exc:
        if exc.code == "stopped":
            raise
        failed = new_product.ProductDraft(name=name)
        failed.problems.append(f"读 ERP 现成产品的层时没成（{exc.said.rstrip('。')}）")
        return failed


def may_create_product(plan: Plan, index: int) -> bool:
    """第 index 行（从 0 数）的下拉里摆不摆「新建产品」（2026-11-24 用户「产品也要能新建」）：合同上写了产品名、
    ERP 里没有启用着的同名产品（同名的在下拉里挑，不另建）、这一行还没选新建。草稿算不算得成，点了才知道（`plan_new_product`）。"""
    line = plan.lines[index]
    if not match.product_key(line["product"]) or is_new_item(line["item"]):
        return False
    # 同名同胶深的（中空产品认名字 + 胶深，2026-12-04 用户「胶深也需要能新建啊」）已经有了就在候选里挑，没有就能新建
    return not any(match.same_product(p, line["product"], line_glue(plan, line)) and _s(p.get("Placed") or "T") != "F"
                   for p in plan.catalog)


def plan_new_product(session, plan: Plan, index: int, picks: dict | None = None, *,
                     force: bool = False) -> "new_product.ProductDraft":
    """第 index 行要「新建产品」：草稿开窗时算过（挑的层也一样）就用它，没算过（这一行原先对上了 / 超过开窗时算的份数 /
    人换了某一层）就现在照 ERP 现成的产品拼。`force`：照旧的挑法重拼（「新建胶深」勾上 / 去掉之后）。
    只读 ERP；读不成的理由在草稿的 `problems` 里。"""
    name = plan.lines[index]["product"]
    key = match.norm(name)
    draft = plan.product_drafts.get(key)
    if picks is None and force and draft is not None:
        picks = dict(draft.picks)
    wanted = new_product.norm_picks(picks, len(new_product.split_layers(name) or []))
    if session is not None and (draft is None or force or (picks is not None and draft.picks != wanted)):
        draft = _draft_for(session, plan, name, plan.catalog, _hj(session, plan), picks=wanted,
                           dicts=draft.dicts if draft is not None else None,
                           dead=draft.dead if draft is not None else None, glue=line_glue(plan, plan.lines[index]))
        plan.product_drafts[key] = draft
    return draft if draft is not None else new_product.ProductDraft(name=name, problems=["读不了 ERP"])


def layer_choices(plan: Plan, index: int) -> list[dict]:
    """「新建产品」那一窗一层一行：[{"part": 合同上这一层, "pick": 现在用的 ERP 层名（没找到是空串）, "options": [能挑的…],
    "new": 这一层是不是新拼的（ERP 里原先没有，2026-12-04）, "spec": 新拼那一层的挑法（不是新拼的是 None）}]。
    零请求（能挑的取产品清单里同一种位置上用过的层名，`new_product.layer_options`）。"""
    line = plan.lines[index]
    draft = plan.product_drafts.get(match.norm(line["product"]))
    parts = list(draft.parts) if draft is not None and draft.parts else (new_product.split_layers(line["product"]) or [])
    out = []
    for i, part in enumerate(parts):
        pick, spec = "", None
        if draft is not None:
            got = draft.picks.get(i)
            if isinstance(got, dict):
                spec = got
                pick = "" if i in draft.missing else draft.chosen.get(i, "")
            else:
                pick = got or ("" if i in draft.missing else draft.chosen.get(i, ""))
        dead = draft.dead.get(i, ()) if draft is not None else ()
        out.append({"part": part, "pick": pick, "options": new_product.layer_options(plan.catalog, parts, i, dead),
                    "new": draft is not None and i in draft.created, "spec": spec})
    return out


def new_layer_form(session, plan: Plan, index: int, layer: int) -> dict | str:
    """第 index 行要新建的产品、第 layer 层（从 0 数）点了「新建这一层」：窗里要的东西——{"kind": 层的种类,
    "dicts": 字典（`new_layer.Dicts`）, "prefill": 预填的挑法（照合同上这一层的写法认、认不出的那一格照样板同一位置那一层，
    `new_layer.from_text`；挑过的照挑过的）, "combos": 这家 ERP 的拼法参数（`new_layer.rules`）, "names": 产品清单里各层的名字
    （拼法分不出时的旁证）}。样板都没找到、这一种层不会新建、字典读不出：回一句原因（不带句号）。
    读 ERP 的字典与 ProDict（每一份草稿只读一次）；按了停止照抛。"""
    from bll.erp_api import new_layer

    draft = plan_new_product(session, plan, index)
    base = draft.bases.get(layer) if draft is not None else None
    if base is None:
        return (draft.problems[0] if draft is not None and draft.problems else "ERP 里没有能照着建的现成产品")
    kind = _s(base.get("LayType"))
    if kind not in new_layer.FIELDS:
        return f"「{kind}」这种层不会新建"
    try:
        dicts = new_product.layer_dicts(session, draft)
    except ErpError as exc:
        if exc.code == "stopped":
            raise
        return f"读 ERP 字典时没成（{exc.said.rstrip('。')}）"
    gone = new_layer.missing_dicts(dicts, kind)
    if gone:
        return f"ERP 字典「{gone[0]}」读不出来"
    got = draft.picks.get(layer)
    part = draft.parts[layer] if 0 <= layer < len(draft.parts) else ""
    prefill = dict(got) if isinstance(got, dict) else new_layer.from_text(kind, part, dicts, new_layer.decode(base, dicts))
    return {"kind": kind, "dicts": dicts, "prefill": prefill, "combos": new_product.layer_rules(draft, dicts),
            "names": new_product.catalog_layer_names(plan.catalog)}


def same_name_item(plan: Plan, draft: "new_product.ProductDraft") -> dict | None:
    """照挑的各层拼出来的名字 ERP 里已有启用着的产品：交回那一个（就用它，不另建）；没有回 None。"""
    name = _s(draft.form.get("itemname")) if draft is not None else ""
    if not name:
        return None
    want, glue = match.product_key(name), match.glue_of(draft.form.get("itemno"))   # 照合同胶深拼的：同名同胶深才算
    hits = [p for p in plan.catalog if match.product_key(p.get("ItemName")) == want and _s(p.get("Placed") or "T") != "F"
            and (not glue or match.glue_of(p.get("ItemNo")) == glue)]
    return hits[0] if len(hits) == 1 else None


def new_product_item(draft: "new_product.ProductDraft") -> dict:
    """还没建的产品在这一份里先用的占位（ItemID 是「new:名字」，录的时候换成 ERP 给的）。"""
    return {"ItemID": NEW_ITEM_PREFIX + match.norm(draft.name), "ItemNo": draft.form.get("itemno", ""),
            "ItemName": draft.form.get("itemname", draft.name), "KindName": draft.kind, "new": True}


def is_new_item(item: dict | None) -> bool:
    return isinstance(item, dict) and str(item.get("ItemID") or "").startswith(NEW_ITEM_PREFIX)


def row_text(indexes) -> str:
    """几行明细（从 0 数的下标）说成「第 1 行」「第 1、2、5 行」「第 1～8 行」（连着三行以上写成一段）。"""
    nums = sorted({int(i) + 1 for i in indexes})
    parts, start = [], None
    for k, n in enumerate(nums):
        if start is None:
            start = n
        if k + 1 < len(nums) and nums[k + 1] == n + 1:
            continue
        parts.append(f"{start}～{n}" if n - start >= 2 else ("、".join(str(x) for x in range(start, n + 1))))
        start = None
    return f"第 {'、'.join(parts)} 行"


def group_rows(lines: list[dict], indexes) -> list[tuple[str, str]]:
    """同一个产品的几行并成一句（2026-12-04：三行同一个产品原先说三遍）：[(「第 1～3 行」, 产品名称)…]，照第一次出现的先后。"""
    groups: dict = {}
    for i in sorted(indexes):
        product = lines[i]["product"]
        groups.setdefault(match.norm(product), (product, []))[1].append(i)
    return [(row_text(idx), product) for product, idx in groups.values()]


def catalog_names(plan: "Plan") -> dict:
    """{ItemID: ERP 产品清单里那一条}（认合同里是哪个产品用：合同行回填的名字可能带着工艺；编号末尾的胶深也认这里的）。"""
    return {p.get("ItemID"): p for p in (plan.catalog or []) if isinstance(p, dict)}


def _chosen_rows(plan: "Plan") -> set:
    """人在窗里刚挑过产品的那几行：认合同时不替人换掉。"""
    return {i for i, line in enumerate(plan.lines) if line.get("how") == "chosen"}


def take_aligned(plan: "Plan", choice) -> bool:
    """挑着的合同里按名字对上的那几行（`Choice.aligned`）换成合同里那个 ERP 产品（how = contract）：ERP 里「转合同」时明细的产品
    本来就跟着合同走。产品清单里有就用清单那一条（停用的不在清单里：照合同行带的编号、名字）。换了回真。"""
    if choice is None or not choice.aligned:
        return False
    by_id = {p.get("ItemID"): p for p in (plan.catalog or []) if isinstance(p, dict)}
    changed = False
    for i, cline in choice.aligned.items():
        line = plan.lines[i]
        want = cline.get("ItemID")
        if isinstance(line.get("item"), dict) and line["item"].get("ItemID") == want:
            continue
        item = by_id.get(want) or {"ItemID": want, "ItemNo": _s(cline.get("ItemNo")),
                                   "ItemName": _s(cline.get("ItemName"))}
        line.update(item=dict(item), candidates=[], how="contract")
        line.pop("plain", None)
        line.pop("variant", None)
        changed = True
    return changed


def can_create_product(plan: Plan, index: int) -> "new_product.ProductDraft | None":
    """第 index 行（从 0 数）的产品能不能「新建」：能就交回那一份草稿。"""
    draft = plan.product_drafts.get(match.norm(plan.lines[index]["product"]))
    return draft if draft is not None and not draft.problems and draft.layers else None


def choose_new_product(plan: Plan, index: int, *, session=None, picks: dict | None = None, conn=None) -> bool:
    """人给第 index 行（从 0 数）点了「新建产品」：同名的几行一起先用占位，录的时候在 ERP 里照草稿建好再换上。
    草稿还没算过、给了 `session` 就现在算（`plan_new_product`，`picks` = 人在那一窗里逐层挑的）；算不成回 False（理由在
    `plan.product_drafts` 那一份里）。照挑的各层拼出来的名字 ERP 里已经有了：直接用那一个（`choose_product`），不另建。
    要挂合同、还没定挂哪一张、明细都有产品和单价了：新建一张（新产品不在任何一张现成合同里）。"""
    if session is not None:
        plan_new_product(session, plan, index, picks)
    draft = can_create_product(plan, index)
    if draft is None:
        return False
    existing = same_name_item(plan, draft)
    if existing is not None:
        choose_product(plan, index, existing, conn=conn)
        return True
    name = plan.lines[index]["product"]
    for line in plan.lines:
        if match.norm(line["product"]) == match.norm(name):
            line["item"], line["candidates"], line["how"] = new_product_item(draft), [], "new"
    refresh_contract(plan)
    if plan.contract_required and plan.contract_mode == "" and plan.lines \
            and all(ln["item"] is not None and ln["price"] is not None for ln in plan.lines):
        choose_contract(plan, None)
    return True


def choose_fee(plan: Plan, index: int, target: str) -> None:
    """人给第 index 行附加计费（从 0 数）挑了录成 ERP 的哪一项（`fees.SKIP` = 不录；`fees.NEW_FEE` 开头 = 在 ERP 其他费用里新加
    这个名字，录的时候先加）。"""
    erp_fees.choose(plan.fees[index], target)


#: 能在录单窗里「新建」、录的时候先在 ERP 数据字典里备好的几样（附加费名称在 `fees` 那一块）
NEW_ENTRY_KEYS = ("glue", "pack", "tran")


def _replan_glue(session, plan: Plan) -> None:
    """「新建胶深」勾上 / 去掉了：用到合同胶深的那几份新建产品草稿照旧的挑法重拼。"""
    value = f"{plan.glue}mm" if plan.glue else ""
    if not value:
        return
    hj = _hj(session, plan)
    for key, draft in list(plan.product_drafts.items()):
        uses = draft.glue_missing or any(_s(r.get("LayType")) == "中空" and _s(r.get("ItemHJPly")) == value
                                         for r in draft.layers)
        if uses:
            plan.product_drafts[key] = _draft_for(session, plan, draft.name, plan.catalog, hj,
                                                  picks=dict(draft.picks) or None, dicts=draft.dicts,
                                                  dead=draft.dead)


def choose_new_entry(plan: Plan, key: str, name, *, session=None) -> str:
    """人在录单窗里点了「新建」（胶深 / 包装方式 / 运输方式）：记下来，录的时候先在 ERP 字典里备好（`_ensure_dicts`）。
    回不能新建的原因（空串 = 记下了）。包装、运输方式的名字 ERP 里已经启用着（下拉里有）就直接挑那一个、不记新建；
    胶深给了 `session` 就把用到它的新建产品草稿重拼。"""
    if key not in NEW_ENTRY_KEYS:
        return "认不出要新建的是哪一样"
    why = datadict.name_problem(key, name)
    if why:
        return why
    name = datadict.clean(key, name)
    if key in ("pack", "tran"):
        options = plan.pack_options if key == "pack" else plan.fh_options
        hit = next((o for o in options if match.norm(o) == match.norm(name)), None)
        if hit is not None:
            plan.new_entries.pop(key, None)
            plan.draft["dict_new"] = dict(plan.new_entries)
            set_header(plan, "pack_type" if key == "pack" else "fh_type", hit)
            return ""
    if key == "glue" and session is not None:
        conflict = datadict.glue_conflict(datadict.entries(session, "glue"), name)
        if conflict:
            return conflict
    plan.new_entries[key] = name
    plan.draft["dict_new"] = dict(plan.new_entries)
    if key == "pack":
        set_header(plan, "pack_type", name)
    elif key == "tran":
        set_header(plan, "fh_type", name)
    elif session is not None:
        _replan_glue(session, plan)
    return ""


def clear_new_entry(plan: Plan, key: str, *, session=None) -> None:
    """「新建」那一样不要了（胶深给了 `session` 就把草稿重拼回去）。"""
    if plan.new_entries.pop(key, None) is None:
        return
    plan.draft["dict_new"] = dict(plan.new_entries)
    if key == "glue" and session is not None:
        _replan_glue(session, plan)


def glue_choice(plan: Plan, index: int) -> tuple[str, bool]:
    """第 index 行的新建产品要不要「新建胶深」：(那一档「18mm」, 勾没勾)；用不着（没有中空、胶深 ERP 里有）回 ("", False)。"""
    draft = plan.product_drafts.get(match.norm(plan.lines[index]["product"]))
    if draft is None:
        return "", False
    new = plan.new_entries.get("glue", "")
    if draft.glue_missing:
        return draft.glue_missing, draft.glue_missing == new
    if new and any(_s(r.get("LayType")) == "中空" and _s(r.get("ItemHJPly")) == new for r in draft.layers):
        return new, True
    return "", False


def dict_needs(plan: Plan) -> list[tuple[str, str]]:
    """这一趟录之前要在 ERP 字典里备好的（种类, 名字）：人挑了「新建」、而且真用上了的（产品用到的胶深、表头那两格、附加费）。"""
    out: list = []
    glue = plan.new_entries.get("glue")
    if glue:
        for line in plan.lines:
            draft = plan.product_drafts.get(match.norm(line["product"])) if is_new_item(line["item"]) else None
            if draft is not None and any(_s(r.get("ItemHJPly")) == glue for r in draft.layers):
                out.append(("glue", glue))
                break
    for key, attr in (("pack", "pack_type"), ("tran", "fh_type")):
        name = plan.new_entries.get(key)
        if name and getattr(plan, attr) == name:
            out.append((key, name))
    for fee in plan.fees:
        name = erp_fees.created_name(fee)
        if name and ("fee", name) not in out:
            out.append(("fee", name))
    return out


def _prepare_contract(session, plan: Plan) -> None:
    """要不要挂销售合同、自动挑得出哪一张（见 `sales_contract` 文件头「怎么挑」）。"""
    settings = plan.settings
    plan.contract_required = _s(plan.customer.get("IsHT")) == "T" or bool(settings.get("contract_required"))
    plan.contract_mode, plan.contract, plan.contract_candidates = ("" if plan.contract_required else "none"), None, []
    plan.new_contract = sales_contract.new_lines(plan.lines, rebate=_s(plan.draft.get("rebate")))
    if not plan.contract_required:
        return
    heads = sales_contract.candidates(session, plan.customer, days=settings["contract_days"])
    names = catalog_names(plan)
    for n, head in enumerate(heads):
        if n < settings["contract_scan"]:
            plan.contract_candidates.append(sales_contract.evaluate(
                head, sales_contract.contract_lines(session, head["DJNo"]), plan.lines, names=names, glue=plan.glue))
        else:
            # 更早的几张也摆出来、挑了再读明细（2026-12-04 复核：原先只列最新的 contract_scan 张，一个客户几十张合同时
            # 这一单其实属于的那张老合同挑不到，只好新建一张重复的）
            plan.contract_candidates.append(sales_contract.Choice(head=head, loaded=False))
    exact = [c for c in plan.contract_candidates if c.loaded and c.covers and c.same_prices]
    if len(exact) == 1:
        choose_contract(plan, exact[0])
    elif plan.lines and all(ln["item"] is not None and ln["price"] is not None for ln in plan.lines):
        choose_contract(plan, None)


def choose_contract(plan: Plan, choice: "sales_contract.Choice | None") -> bool:
    """人挑了一张已有的销售合同（choice），或者要新建一张（None）。挑了已有的：这一单的项目跟合同走（ERP「转合同」也这样）；
    明细的 ERP 产品和合同里的编号不一样、名字对得上的（`sales_contract.by_name`）换成合同里那个——人挑合同是后一步，
    窗里先前挑过的产品也换。换了产品回真（工序、加工要求要跟着重算）。"""
    changed = False
    if choice is None:
        plan.contract_mode, plan.contract = "new", None
    elif not choice.loaded:
        raise ValueError("这张销售合同的明细还没读，先 load_contract")
    else:
        names = catalog_names(plan)
        choice = sales_contract.evaluate(choice.head, choice.lines, plan.lines, names=names, glue=plan.glue)
        changed = take_aligned(plan, choice)
        if changed:
            choice = sales_contract.evaluate(choice.head, choice.lines, plan.lines, names=names, glue=plan.glue)
            _renew_new_contract(plan)
            _recount_contracts(plan, names, keep=())
        plan.contract_mode, plan.contract = "existing", choice
        code = _s(choice.head.get("ProjectCode"))
        if code:
            plan.project = {"ProjectCode": code, "ProjectName": _s(choice.head.get("ProjectName"))}
            plan.new_project, plan.new_project_wanted = "", False
    _derive(plan)
    return changed


def load_contract(session, plan: Plan, choice: "sales_contract.Choice") -> "sales_contract.Choice":
    """候选里还没读明细的那一张（`Choice.loaded` 为假）：读它的明细、按这一单对一遍，换进候选里。读过的原样交回。"""
    if choice is None or choice.loaded:
        return choice
    fresh = sales_contract.evaluate(choice.head, sales_contract.contract_lines(session, choice.djno), plan.lines,
                                    names=catalog_names(plan), glue=plan.glue, keep=_chosen_rows(plan))
    plan.contract_candidates = [fresh if c.djno == choice.djno else c for c in plan.contract_candidates]
    return fresh


def choose_contract_line(plan: Plan, index: int, lid) -> bool:
    """人给第 index 行（从 0 数）挑了挂合同的哪一行：同一种产品在合同里有几行时挑一行；这一行的产品不在合同里时（2026-12-04）
    挑了哪一行就用那一行的 ERP 产品（同一个产品名称的几行一起换）。换了产品回真（工序要跟着重算）。"""
    choice = plan.contract
    if choice is None:
        return False
    cline = next((c for c in choice.lines if c.get("LID") == lid), None)
    if cline is None:
        return False
    item = plan.lines[index].get("item")
    if isinstance(item, dict) and item.get("ItemID") == cline.get("ItemID"):
        choice.links[index] = lid
        choice.ambiguous.pop(index, None)
        return False
    name = match.norm(plan.lines[index]["product"])
    by_id = {p.get("ItemID"): p for p in (plan.catalog or []) if isinstance(p, dict)}
    new = by_id.get(cline.get("ItemID")) or {"ItemID": cline.get("ItemID"), "ItemNo": _s(cline.get("ItemNo")),
                                             "ItemName": _s(cline.get("ItemName"))}
    for line in plan.lines:
        if match.norm(line["product"]) == name:
            line.update(item=dict(new), candidates=[], how="contract")
            line.pop("plain", None)
            line.pop("variant", None)
    refresh_contract(plan)
    if plan.contract is not None:
        plan.contract.links[index] = lid
        plan.contract.ambiguous.pop(index, None)
        if index in plan.contract.missing:
            plan.contract.missing.remove(index)
    return True
    plan.contract.ambiguous.pop(index, None)


def set_new_contract_line(plan: Plan, row: int, *, commission=None, rebate=None) -> None:
    """新建销售合同的第 row 行（从 0 数）：人填的核定提成点 / 返利平方单价（原样存字，空串 = 没填）。"""
    target = plan.new_contract[row]
    if commission is not None:
        target.commission = _s(commission)
    if rebate is not None:
        target.rebate = _s(rebate)


#: 人在录单窗里能填单价的那几行：单子上没写（空着）、照约定价 / 合同补的、人填过的（单子上写着的不改，同铁律 2）
PRICE_EDITABLE_FROM = ("", "约定价", "合同", "人填")


def price_editable(line: dict) -> bool:
    """第几行的单价录单窗里能不能填（2026-12-07 第 5 条）：空着的、单子和合同对不上的、照约定价 / 合同补的、人填过的。"""
    if line.get("price") is None or line.get("price_note"):
        return True
    return bool(line.get("price_from")) and line.get("price_from") in PRICE_EDITABLE_FROM


def _dict_items(plan: Plan) -> list:
    """待录入单里与 `plan.lines` 一一对应的那几行（`make_plan` 照先后、跳过不是字典的）。"""
    return [r for r in plan.draft.get("items") or [] if isinstance(r, dict)]


def set_price(plan: Plan, index: int, value) -> str:
    """人在录单窗里给第 index 行（从 0 数）填单价（2026-12-07 第 5 条，用户拍板「先按照约定价，填不出的人来」）。
    同一张加工单（照单据格式读的那一份记着）里产品一样、原来的单价也一样（或都空着、都对不上）的几行一起换——
    大厂的单子同一种玻璃不同加工单单价常常不一样，不跨加工单换。回空串 = 填上了，否则一句为什么没填（不改）。
    改过的写回待录入单（存的时候跟着存），销售合同那几行跟着重算。"""
    if not 0 <= index < len(plan.lines) or not price_editable(plan.lines[index]):
        return "这一行的单价是单子上写的，不在这儿改"
    price = _num(value)
    if price is None or price <= 0:
        return "单价要是大于 0 的数"
    base = plan.lines[index]
    key = (match.norm(base["product"]), base.get("group") or "", base.get("price"), bool(base.get("price_note")))
    items = _dict_items(plan)
    for i, line in enumerate(plan.lines):
        if (match.norm(line["product"]), line.get("group") or "", line.get("price"), bool(line.get("price_note"))) != key:
            continue
        if not price_editable(line):
            continue
        line["price"], line["price_from"], line["price_note"] = float(price), "人填", ""
        if i < len(items):
            items[i]["unit_price"] = fmt_num(price)
            items[i]["price_from"] = "人填"
            items[i].pop("price_note", None)
    refresh_contract(plan)
    return ""


def fee_qty_editable(fee) -> bool:
    """这一行附加计费的数量录单窗里能不能填：合同上写了单价、没写几个的（「调弧费 200元/个」），或人填过的。"""
    return (fee.qty is None and fee.price is not None) or bool(getattr(fee, "qty_by_hand", False))


def set_fee_qty(plan: Plan, index: int, value) -> str:
    """人在录单窗里给第 index 行附加计费（从 0 数）填数量（2026-12-07 第 5 条：委托加工合同上「调弧费 200元/个」没写几个）。
    只给 `fee_qty_editable` 的那几行填；写回待录入单的附加计费（同名、数量空着或人填过的那一条）。回空串 = 填上了。"""
    if not 0 <= index < len(plan.fees) or not fee_qty_editable(plan.fees[index]):
        return "这一行的数量是合同上写的，不在这儿改"
    qty = _num(value)
    if qty is None or qty <= 0:
        return "数量要是大于 0 的数"
    fee = plan.fees[index]
    fee.qty, fee.qty_by_hand = float(qty), True
    for extra in plan.draft.get("contract_extras") or []:
        if isinstance(extra, dict) and _s(extra.get("name")) == fee.name \
                and (not _s(extra.get("qty")) or extra.get("qty_by_hand")):
            extra["qty"] = fmt_num(qty)
            extra["qty_by_hand"] = True
            break
    return ""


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


#: 表头里人在窗里能改的几格（2026-12-02）
HEADER_KEYS = ("salesman", "order_date", "delivery_date", "pack_type", "fh_type", "dly_addr", "link_man", "link_tel",
               "project_area", "cno")


def _fh_of(text: str, fh: dict) -> str:
    """一句话里写着的提货说法 → ERP 运输方式（`delivery_fh` 的键按长到短认，「客户自提」认「自提」）。"""
    text = _s(text)
    if not text:
        return ""
    if _s(fh.get(text)):
        return _s(fh[text])
    for key in sorted(fh, key=len, reverse=True):
        if _s(key) and _s(key) in text and _s(fh[key]):
            return _s(fh[key])
    return ""


def _pack_of(text: str, settings: dict, options=()) -> str:
    """审单详情里写的包装（「标准木箱」「铁架裸片」）→ ERP 包装方式：`pack_types` 的键或值（去掉「+」再比）对上就用它；
    再照 ERP 包装方式那一份下拉认（`pick_option`，2026-12-13）；都对不上用 `pack_type_other`（同合同上那一行对不上时）。"""
    table = {k: _s(v) for k, v in (settings.get("pack_types") or {}).items() if _s(v)}
    want = match.norm(text).replace("+", "")
    for key, value in table.items():
        if want in (match.norm(key).replace("+", ""), match.norm(value).replace("+", "")):
            return value
    return pick_option(text, options) or _s(settings.get("pack_type_other"))


def _derive(plan: Plan) -> None:
    """业务员、包装方式、运输方式、送货地址（纯函数；配置在 `order_settings`）。

    业务员先后（2026-12-02 用户：「已经在审单详情里写过的业务员姓名根本没有自动写上」）：窗里人改的 → 单据 / 审单详情
    （`from_contract.enrich` 补进 `draft["salesman"]`）→ ERP 销售合同 → ERP 客户档案 → 新建客户。包装、运输方式、送货地址先认
    加工要求里包装那一行，没有那一行再用审单详情补的（`draft["packaging"]` / `draft["transport"]` / `draft["delivery_address"]`）。
    人在窗里改过的那几格（`plan.manual`）不盖。"""
    settings, draft = plan.settings, plan.draft
    inbox = set(draft.get("from_inbox") or [])
    own = _s(draft.get("salesman"))
    signed = _s(plan.contract.head.get("BizOpName")) if plan.contract is not None else ""
    keeper = _s((plan.customer or {}).get("BPName"))
    fresh = _s(plan.new_customer.salesman) if plan.new_customer is not None and plan.customer is None else ""
    plan.salesman, plan.salesman_from = next(((v, f) for v, f in ((own, "审单详情" if "salesman" in inbox else "单据"),
                                                                   (signed, "ERP 销售合同"),
                                                                   (keeper, "ERP 客户档案"), (fresh, "新建客户"))
                                              if v), ("", ""))
    plan.pack_text, tail = pack_parts(content_requirements(plan))
    table = {match.norm(k): _s(v) for k, v in (settings.get("pack_types") or {}).items() if _s(v)}
    plan.pack_type = (table.get(match.norm(plan.pack_text)) or pick_option(plan.pack_text, plan.pack_options)
                      or _s(settings.get("pack_type_other"))) if plan.pack_text else ""
    if not plan.pack_text and _s(draft.get("packaging")):
        plan.pack_text = _s(draft.get("packaging"))
        plan.pack_type = _pack_of(plan.pack_text, settings, plan.pack_options)
    fh = settings.get("delivery_fh") or {}
    plan.fh_type = _s(fh.get(_s(draft.get("delivery_mode"))))
    if not plan.fh_type and tail:
        plan.fh_type = _fh_of(tail, fh)
    if not plan.fh_type and _s(draft.get("transport")):
        plan.fh_type = _fh_of(draft.get("transport"), fh)
    # 本厂资料的对照表对不上：照 ERP 运输方式那一份下拉认（「送货」「自提」原样就是 ERP 的一项，2026-12-13）
    for text in (_s(draft.get("delivery_mode")), tail, _s(draft.get("transport"))):
        if plan.fh_type:
            break
        plan.fh_type = pick_option(text, plan.fh_options)
    place = _SHIP_TO.search(tail)
    plan.dly_addr = place.group(1).strip() if place else _s(draft.get("delivery_address"))
    plan.link_man, plan.link_tel = _s(draft.get("customer_rep")), _s(draft.get("customer_tel"))
    if not plan.link_man and not plan.link_tel:
        options = contact_options(plan)
        if options:
            plan.link_man, plan.link_tel = options[0]
    plan.project_area = default_project_area(plan)
    plan.cno = _s(draft.get("customer_contract_no")) or _s(draft.get("customer_order_no"))
    for key, value in plan.manual.items():
        if key == "salesman":
            plan.salesman, plan.salesman_from = value, ("窗里改的" if value else "")
        elif key in ("order_date", "delivery_date"):
            setattr(plan, key, _date(value))
        elif key == "pack_type":
            plan.pack_type = value
            plan.pack_text = plan.pack_text or value
        elif key in ("fh_type", "dly_addr", "link_man", "link_tel", "project_area", "cno"):
            setattr(plan, key, value)


def _phone(*parts) -> str:
    """几个号码接成一格（ERP 订单窗口：联系电话 = FTel-Fax，头尾的「-」去掉）；0、1、-、无 这种占位的不当真。"""
    got = [p for p in (_s(x) for x in parts) if p and p not in ("0", "1", "-", "无")]
    return "-".join(got).strip("-")


def contact_options(plan: Plan) -> list[tuple[str, str]]:
    """这一家能挑的联系人 [(姓名, 电话)…]（2026-12-07 第 1 条，照 ERP 订单窗口：挑了项目先照项目的、再客户档案的；
    别的项目写着的联系人接在后面）。同名同号的只留一个；姓名、电话都空的不要。"""
    out: list[tuple[str, str]] = []

    def add(name, tel) -> None:
        item = (_s(name), _s(tel))
        if (item[0] or item[1]) and item not in out:
            out.append(item)

    if plan.project:
        add(plan.project.get("LinkMan"), _phone(plan.project.get("LinkTel")))
    customer = plan.customer or {}
    add(customer.get("Linkman"), _phone(customer.get("FTel"), customer.get("Fax")))
    for project in plan.all_projects or []:
        add(project.get("LinkMan"), _phone(project.get("LinkTel")))
    return out


def default_project_area(plan: Plan) -> str:
    """项目地区的缺省（ERP 订单窗口挑了客户就写「省 + 市」，系统设置 SoProjectAreaLoad 缺省开；2026-12-08 读的 ERP 前端）：
    客户档案的 FProvince + FCITY；新客户照窗里填的省、市、区县。"""
    if plan.customer is not None:
        return _s(plan.customer.get("FProvince")) + _s(plan.customer.get("FCITY"))
    if plan.new_customer is not None:
        new = plan.new_customer
        return _s(new.province) + _s(new.city) + _s(getattr(new, "district", ""))
    return ""


def choose_contact(plan: Plan, name: str, tel: str) -> None:
    """人在联系人下拉里挑了一个（ERP 档案上的）：联系人、联系电话一起换上、记下（之后不再被推出来的盖掉）。"""
    plan.manual["link_man"], plan.manual["link_tel"] = _s(name), _s(tel)
    plan.draft["header_manual"] = dict(plan.manual)
    _derive(plan)


def set_header(plan: Plan, key: str, value) -> None:
    """人在窗里改了表头一格（业务员 / 订单日期 / 交货日期 / 包装方式 / 运输方式 / 送货地址）：记下来、之后不再被推出来的盖掉，
    存待录入单时一并存（`draft["header_manual"]`，没录完再开窗接着用）。认不出的键不收。"""
    if key not in HEADER_KEYS:
        return
    text = _s(value)
    if key == "delivery_date":                      # 写天数（「20天」）的照订单日期往后数（2026-12-13）
        plan.manual[key] = _delivery(text, plan.order_date)
    else:
        plan.manual[key] = _date(text) if key == "order_date" else text
    plan.draft["header_manual"] = dict(plan.manual)
    _derive(plan)


def _keep_customer(conn, customer: dict) -> None:
    """挑中的 ERP 客户顺手补进本机客户资料（只补空格，`customer_sync`；2026-12-07 第 1 条）。写不进去不拦录单（只进日志）。"""
    if conn is None or not customer:
        return
    from bll.erp_api import customer_sync

    try:
        customer_sync.sync(conn, [customer], said_name=_s(customer.get("CTName")))
    except Exception as exc:  # noqa: BLE001 - 本机客户资料补不上不影响录单
        import logging

        logging.getLogger(__name__).warning("ERP 客户资料没补进本机：%s", exc)


def _fill_projects(session, plan: Plan, conn) -> None:
    ct_no = plan.customer["CTNo"]
    plan.new_project, plan.new_project_wanted = "", False
    projects = catalog.projects(session, ct_no)
    found = match.match_project(plan.draft.get("project_name"), ct_no, projects, conn=conn)
    plan.project, plan.project_candidates = found["item"], found["candidates"]
    plan.all_projects = list(projects)


def choose_customer(session, plan: Plan, customer: dict, *, conn=None) -> None:
    """人挑了客户：记下（下次同名直接对上）、重取这个客户的项目，销售合同重挑一遍。"""
    plan.customer, plan.new_customer = customer, None
    if conn is not None and _s(plan.draft.get("customer")):
        match.remember(conn, "c", plan.draft["customer"], customer["CTNo"], customer.get("CTName", ""))
    _fill_projects(session, plan, conn)
    _keep_customer(conn, customer)
    _derive(plan)
    _prepare_contract(session, plan)


def choose_project(plan: Plan, project: dict | None, *, conn=None) -> None:
    """人挑了项目（None = 这一单不挂项目）。"""
    plan.project, plan.new_project, plan.new_project_wanted = project, "", False
    name = _s(plan.draft.get("project_name"))
    if conn is not None and project is not None and name and plan.customer is not None:
        match.remember(conn, "j", name, project["ProjectCode"], project.get("ProjectName", ""),
                       scope=plan.customer["CTNo"])


def choose_new_customer(plan: Plan, new: "masterdata.NewCustomer") -> None:
    """人点了「新建客户」（或改了窗里那几格）：录的时候先在 ERP 里建客户、第一个项目（名字是这一单的项目名，没有就用客户名）、
    启用；这一单挂那个项目。新客户没有已有的销售合同：要挂合同的就新建一张。"""
    was = plan.customer is None and plan.new_customer is not None
    plan.customer, plan.new_customer = None, new
    plan.project, plan.project_candidates, plan.new_project = None, [], ""
    plan.new_project_wanted = False
    plan.all_projects = []
    if not _s(new.project):
        new.project = _s(plan.draft.get("project_name"))
    _derive(plan)
    required = bool(new.contract) or bool(plan.settings.get("contract_required"))
    if was and required == plan.contract_required:
        return                                      # 只是改了那几格：人在新建合同那几行填的提成点、返利不丢
    plan.contract_required = required
    plan.contract, plan.contract_candidates = None, []
    plan.new_contract = sales_contract.new_lines(plan.lines, rebate=_s(plan.draft.get("rebate")))
    plan.contract_mode = ("new" if plan.lines and all(ln["item"] is not None and ln["price"] is not None
                                                      for ln in plan.lines) else "") if plan.contract_required else "none"


def begin_new_customer(session, plan: Plan, name: str) -> "masterdata.NewCustomer":
    """点了「新建客户」：取 ERP 里新客户那几格能挑的（第一次，记在 `plan.customer_options`）、照 ERP 已有客户档案预填省市与物流区域，
    业务员是这一单那一个（ERP 业务员里有才用）、联系人电话照单据，交给 `choose_new_customer`。录单窗与订单助手同一份（2026-12-13，
    原先在录单窗里）。读 ERP 出错抛 ErpError。"""
    if plan.customer_options is None:
        plan.customer_options = masterdata.customer_options(session)
    known = catalog.customers(session, max_hours=plan.settings.get("catalog_hours") or 24)
    name = _s(name)
    province, city = masterdata.guess_place(name, known)
    salesmen = plan.customer_options.get("salesmen") or []
    new = masterdata.NewCustomer(
        name=name, province=province, city=city, region=masterdata.region_of(province, known),
        salesman=plan.salesman if any(n == plan.salesman for n, _i in salesmen) else "",
        linkman=_s(plan.draft.get("customer_rep")), tel=_s(plan.draft.get("customer_tel")))
    new.salesman_id = dict(salesmen).get(new.salesman, "")
    choose_new_customer(plan, new)
    return new


def region_children(session, plan: Plan, parent: str) -> list:
    """ERP 地区表里 `parent` 下面那一级（新客户的市、区县）；读过的记在 `plan.region_kids`。读不出抛 ErpError。"""
    from bll.erp_api import regions

    parent = _s(parent)
    if not parent:
        return []
    if parent not in plan.region_kids:
        plan.region_kids[parent] = list(regions.children(session, parent))
    return list(plan.region_kids[parent])


def salesman_suggestions(plan: Plan, text: str = "", names=None) -> tuple[list[str], str]:
    """业务员那一问摆哪几个、推荐哪一个（2026-12-13 订单助手）：([ERP 业务员名字…], 推荐的那一个或空串)。
    先摆名字与这一单写的那一个互相包含的（「翟某」与「翟某某」），再摆 ERP 销售合同、客户档案上的；名单不长（十二个以内）就全摆。
    推荐只在这一单写的那一个恰好对上一个 ERP 业务员时给；这一单没写、客户档案上那一个在名单里时推荐它。
    `names`：拿哪一份名单（新客户那一问用 `customer_options` 里那一份；不给 = `plan.salesmen`）。"""
    names = [_s(n) for n in names if _s(n)] if names is not None else [n for n, _i in plan.salesmen or [] if _s(n)]
    want = match.norm(text or plan.salesman)
    near = [n for n in names if want and len(want) >= 2 and (want in match.norm(n) or match.norm(n) in want)]
    signed = _s(plan.contract.head.get("BizOpName")) if plan.contract is not None else ""
    keeper = _s((plan.customer or {}).get("BPName"))
    out = list(dict.fromkeys([*near, *(n for n in (signed, keeper) if n in names)]))
    if len(names) <= 12:
        out = list(dict.fromkeys([*out, *names]))
    pick = near[0] if len(near) == 1 else (keeper if not want and keeper in names else "")
    return out, pick


def choose_new_project(plan: Plan, name: str) -> None:
    """人点了「新建项目」（或改了新项目的名字）：录的时候在 ERP 里给这个客户建这个名字的项目（同名的已经有了就用它）。
    名字空着照样记下「要新建」（`new_project_wanted`），不录的理由里说「新建项目没填名称」。"""
    plan.project, plan.new_project, plan.new_project_wanted = None, _s(name), True


def choose_product(plan: Plan, index: int, item: dict, *, conn=None) -> None:
    """人给第 index 行（从 0 数）挑了 ERP 产品：同名（胶深也一样）的几行一起换上、记下。"""
    name = plan.lines[index]["product"]
    glue = line_glue(plan, plan.lines[index])
    for line in plan.lines:
        if match.norm(line["product"]) == match.norm(name) and line_glue(plan, line) == glue:
            line["item"], line["candidates"], line["how"] = item, [], "chosen"
            line.pop("plain", None)
            line.pop("variant", None)
    if conn is not None and name:
        match.remember(conn, "p", name, item["ItemID"], item.get("ItemName", ""),
                       scope=match.product_scope(name, glue))     # 中空产品按胶深分开记
    refresh_contract(plan)


def choose_process(plan: Plan, index: int, target: str) -> None:
    """人给第 index 道工序（从 0 数，`plan.processes`）挑了做在哪几片（`processes.ALL` / "0" / `processes.SKIP`）：
    按新的那几片重挑 ERP 产品（带这道工序的现成产品有就用它），销售合同那几行跟着重算。"""
    if erp_processes.choose(plan.processes[index], str(target)):
        erp_processes.apply_variants(plan)
        refresh_contract(plan)


def refresh_contract(plan: Plan) -> None:
    """明细的 ERP 产品换了之后：新建合同那几行重算（人已经填的提成点、返利按「产品 + 单价」带过去），
    挑着的、候选的已有合同按新的明细重新对一遍（纯函数，不连 ERP）。"""
    names = catalog_names(plan)
    keep = _chosen_rows(plan)
    if plan.contract is not None and plan.contract_mode == "existing":
        # 挑着的那张合同里按名字对得上的行跟着它换（人在窗里刚挑的那几行不替人换）
        take_aligned(plan, sales_contract.evaluate(plan.contract.head, plan.contract.lines, plan.lines,
                                                   names=names, glue=plan.glue, keep=keep))
    _renew_new_contract(plan)
    _recount_contracts(plan, names, keep=keep)


def _renew_new_contract(plan: Plan) -> None:
    """新建合同那几行照现在的明细重算（人已经填的提成点、返利按「产品 + 单价」带过去）。"""
    kept = {(r.item.get("ItemID"), r.price): (r.commission, r.rebate) for r in plan.new_contract}
    plan.new_contract = sales_contract.new_lines(plan.lines, rebate=_s(plan.draft.get("rebate")))
    for row in plan.new_contract:
        if (row.item.get("ItemID"), row.price) in kept:
            row.commission, row.rebate = kept[(row.item.get("ItemID"), row.price)]


def _recount_contracts(plan: Plan, names: dict, *, keep) -> None:
    """候选合同与挑着的那张按现在的明细重新对一遍（纯函数，不连 ERP）。"""
    plan.contract_candidates = [sales_contract.evaluate(c.head, c.lines, plan.lines, names=names, glue=plan.glue, keep=keep)
                                if c.loaded else c for c in plan.contract_candidates]
    if plan.contract is not None:
        same = next((c for c in plan.contract_candidates if c.djno == plan.contract.djno), None)
        plan.contract = same or sales_contract.evaluate(plan.contract.head, plan.contract.lines, plan.lines,
                                                        names=names, glue=plan.glue, keep=keep)


# ---- 人在窗里改加工要求 ----
def requirement_lines(value, join: str = "") -> list[str]:
    """加工要求 → 一行一条（去掉空行与两头的空白）。`join`：ERP 那一格里当换行的字（`&`），写在一行里的照它拆开。"""
    raw = value if isinstance(value, (list, tuple)) else str(value or "").replace("\r", "\n").split("\n")
    out = []
    for line in raw:
        parts = str(line or "").split(join) if str(join or "").strip() else [line]
        out.extend(_s(x) for x in parts if _s(x))
    return out


def requirements_source(plan: Plan) -> list[str]:
    """合同上原来的那几行加工要求（没排过、没改过的那一份）。"""
    source = plan.draft.get("requirements_source")
    return requirement_lines(source if isinstance(source, list) else plan.draft.get("requirements"))


def step_names(plan: Plan) -> set:
    """这一单认得的 ERP 工序名（工序字典 + 各行的工艺流程；读不出字典时用 `steps.KNOWN_STEPS`）。"""
    return erp_steps.known_steps(plan.wip_order, plan.step_routes)


def content_requirements(plan: Plan) -> list[str]:
    """加工要求去掉只写了工序名的那几行（程序补的「切割」「夹层下架」）：认工序、包装、胶深只看合同上真写了的话。"""
    return erp_steps.content_lines(requirement_lines(plan.draft.get("requirements")), step_names(plan))


def requirements_default(plan: Plan) -> list[str]:
    """程序排好的那一份（合同上那几行按 ERP 工序一道一行、没写的工序补上工序名，`steps.arrange`）——「还原」回到它。"""
    products = {i: ln["product"] for i, ln in enumerate(plan.lines)}
    return erp_steps.arrange(requirements_source(plan), plan.step_routes, products, plan.wip_order)


def _layer_rows(session, plan: Plan, line: dict) -> list | None:
    """这一行 ERP 产品的各层（要新建的用草稿里拿来的那几层）；产品没对上、读不出回 None（按了停止照抛）。"""
    item = line.get("item")
    if not item:
        return None
    if is_new_item(item):
        draft = plan.product_drafts.get(match.norm(line["product"]))
        return list(draft.layers) if draft is not None and draft.layers else None
    item_id = item.get("ItemID")
    if item_id in plan.layer_cache:
        return plan.layer_cache[item_id]
    if session is None:
        return None
    try:
        rows = catalog.records(session.get_json("/BaseItem/Line", {"itemid": item_id}))
    except ErpError as exc:
        if exc.code == "stopped":
            raise
        return None
    plan.layer_cache[item_id] = rows
    return rows


def refresh_steps(session, plan: Plan, *, first: bool = False) -> None:
    """重算每一行的工序（ERP 产品各层的工艺流程 + 审核时要逐片加的），再把加工要求按工序排好（2026-12-02 用户：「加工要求需要
    按顺序包含所有的工艺步骤，包括打孔、夹层合片、夹层下架等等在合同上不会写的步骤」）。框里的字人没改过就整份重排；
    改过就只把新冒出来的工序名插到该在的位置、原来的字不动。产品换了、工序做在哪几片改了、附加计费改了都调它。

    `first`：开窗前那一次——接着上一次改过的那一份（`carry_requirements` 带来的）时，和程序排的不一样才算人改过。"""
    if session is not None and not plan.wip_names:
        try:
            plan.wip_order, plan.wip_names = erp_processes.wip_dict(session)
        except ErpError as exc:
            if exc.code == "stopped":
                raise
            plan.wip_order, plan.wip_names = {}, []
    ids = {i: i + 1 for i in range(len(plan.lines))}
    extra = merge_routes(erp_fees.routes(plan.fees, ids, plan.settings),
                         erp_processes.routes(plan.processes, plan.lines, ids))
    picks = step_picks(plan)
    routes: dict = {}
    bases: dict = {}
    layers: dict = {}
    for i, line in enumerate(plan.lines):
        rows = _layer_rows(session, plan, line)
        base = erp_steps.layer_route(rows) if rows else []
        if base:
            layers[i] = base
            bases[i] = erp_steps.with_extras(base, extra.get(str(i + 1), []), plan.wip_order)
            routes[i] = erp_steps.picked_route(bases[i], picks.get(match.norm(line["product"])), plan.wip_order)
    plan.step_routes, plan.base_routes, plan.layer_routes = routes, bases, layers
    current = requirement_lines(plan.draft.get("requirements"))
    default = requirements_default(plan)
    if first:
        plan.req_manual = current not in (requirements_source(plan), default)
    if not plan.req_manual:
        plan.draft["requirements"] = default
    else:
        products = {i: ln["product"] for i, ln in enumerate(plan.lines)}
        doing = {w for r in routes.values() for w in r}
        removed = {w for p in picks.values() for w in p.get("off") or [] if w not in doing}
        current = erp_steps.drop_bare(current, removed)
        plan.draft["requirements"] = erp_steps.insert_missing(current, routes, products, plan.wip_order)


def carry_requirements(draft: dict, saved: dict | None) -> dict:
    """上一次在窗里改过的加工要求、表头几格接着用：存着的那份待录入单（没录完）记着的「合同上原来那几行」正是这一次合同上
    读出来的那几行，就带上上次的那一份（加工要求与人改过的表头 `header_manual`、「工艺流程」勾的、分过的单）；合同换过就不带。
    回一份新的，不改传进来的。"""
    if not isinstance(draft, dict) or not isinstance(saved, dict) or not isinstance(saved.get("requirements_source"), list):
        return draft
    source = requirement_lines(saved["requirements_source"])
    if source != requirement_lines(draft.get("requirements")):
        return draft
    edited = requirement_lines(saved.get("requirements"))
    out = dict(draft)
    if edited != source:
        out.update(requirements=edited, requirements_source=source)
    manual = saved.get("header_manual")
    if isinstance(manual, dict) and manual:
        out["header_manual"] = dict(manual)
    picks = saved.get("step_picks")
    if isinstance(picks, dict) and picks and "step_picks" not in draft:
        out["step_picks"] = {k: {"on": list(v.get("on") or []), "off": list(v.get("off") or [])}
                             for k, v in picks.items() if isinstance(v, dict)}
    # 分过的单（2026-12-07 第 2 条）：明细逐行对得上（编号、产品、宽高数量一样）才照上次分，附加计费按名称、单价、金额认
    for key, cols in (("items", ("glass_no", "product_config", "width_mm", "height_mm", "qty")),
                      ("contract_extras", ("name", "unit_price", "amount"))):
        old = [r for r in saved.get(key) or [] if isinstance(r, dict)]
        new = draft.get(key) or []
        rows = [r for r in new if isinstance(r, dict)]
        if not old or len(old) != len(rows) or all(part_of(r.get("part")) == 1 for r in old)                 or any(tuple(_s(a.get(c)) for c in cols) != tuple(_s(b.get(c)) for c in cols) for a, b in zip(old, rows)):
            continue
        took = iter(old)
        out[key] = [dict(r, part=part_of(next(took).get("part"))) if isinstance(r, dict) else r for r in new]
    return out if out != draft else draft


_QUOTE_HEAD = re.compile(r"^[^\s：:，,；;。（(]{1,10}(?:[（(][^）)]{1,40}[）)])?\s*[：:]\s*")


def _quote_core(text: str) -> str:
    """工序那一句去掉行首「工序：」（排过之后前缀换成了 ERP 工序名，人挑过的那几片按这一句认）。"""
    return re.sub(r"\s+", "", _QUOTE_HEAD.sub("", _s(text)))


def set_requirements(plan: Plan, lines, *, session=None) -> bool:
    """人在窗里改了「加工要求」（营运在 ERP「编辑加工要求」里补的那些，直接在这儿补）。没变回 False。

    跟着重推的：包装方式 / 运输方式 / 送货地址（`_derive`）、工序（哪一句没动、人挑过做在哪几片的照留）、带工序字样的
    现成产品、销售合同那几行。胶深那个数换了：同名按胶深各建一个的产品重挑（人挑过的、记住的不动），照旧胶深拼的
    「新建」草稿作废、有 `session` 就重拼（只读 ERP；读不成抛 ErpError，别的已经按新的几行改好了）。"""
    new = requirement_lines(lines, str(plan.settings.get("requirements_join") or ""))
    old = requirement_lines(plan.draft.get("requirements"))
    if new == old:
        return False
    plan.draft["requirements_source"] = requirements_source(plan)
    plan.draft["requirements"] = new
    plan.req_manual = new != requirements_default(plan)
    _derive(plan)
    content = content_requirements(plan)
    glue = new_product.glue_depth(content)
    redo_drafts = False
    if glue != plan.glue:
        plan.glue = glue
        for line in plan.lines:
            if line.get("how", "") in ("chosen", "remembered", "contract"):
                continue
            hit = match.match_product(line["product"], plan.catalog, glue_depth=glue)
            line.update(item=hit["item"], candidates=hit["candidates"], how=hit["how"])
            line.pop("plain", None)
            line.pop("variant", None)
        redo_drafts = bool(plan.product_drafts) or any(ln["item"] is None for ln in plan.lines)
        plan.product_drafts = {}
    kept = {(n.key, match.norm(n.product)): (_quote_core(n.quote), n.target) for n in plan.processes if n.target}
    plan.processes = erp_processes.plan_needs(content, [ln["product"] for ln in plan.lines], plan.settings)
    for need in plan.processes:
        quote, target = kept.get((need.key, match.norm(need.product)), ("", ""))
        if target and quote == _quote_core(need.quote) and target in dict(need.options):
            need.target = target
    erp_processes.apply_variants(plan)
    refresh_contract(plan)
    if redo_drafts and session is not None:
        _plan_new_products(session, plan, plan.catalog)
    return True


# ---- 表头 ----
def _drop_js_comments(js: str) -> str:
    """去掉脚本里的 `//` 与 `/* */` 注释（引号里的照留）。

    2026-12-15 排查：ERP 订单模型里被注释掉的 `// defaultValue: '现金'`（结算方式）、`'001'`（订单类型）、
    `//defaultValue:'产品'`（统计分类）原先都被当成缺省值交上去——本厂资料没配结算方式，录进去的每一单都成了「现金」，
    ERP 自己的窗口这一格是空着或照客户档案带；`//calculate:` 那一行又让 `IsQrcode` 整个字段被当成算出来的丢掉。"""
    out: list[str] = []
    i, n, quote = 0, len(js), ""
    while i < n:
        ch = js[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(js[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue
        if ch in "'\"`":
            quote = ch
        elif js.startswith("//", i):
            end = js.find("\n", i)
            i = n if end < 0 else end
            continue
        elif js.startswith("/*", i):
            end = js.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def model_fields(js: str) -> dict:
    """从 ERP 前端模型脚本读出 {字段: 缺省值}（calculate 字段不要）。读不出回 {}。
    没有 proxy 的模型（产品的层 BaseItemDtl）读到 identityField 为止。注释掉的写法不算（`_drop_js_comments`）。"""
    js = _drop_js_comments(js or "")
    start = js.find("fields")
    end = js.find("proxy", start) if start >= 0 else -1
    if end < 0 and start >= 0:
        end = js.find("identityField", start)
    if start < 0 or end < 0:
        return {}
    part = js[start:end]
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


def qlty_mem(plan: Plan) -> str:
    """ERP 表头「加工要求」那一格（`QltyMem`）：这一单的几行用本厂资料的 `requirements_join` 连起来。"""
    return str(plan.settings.get("requirements_join", "&")).join(requirement_lines(plan.draft.get("requirements")))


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
    rec.update({
        "CTNo": plan.customer["CTNo"], "CTName": plan.customer.get("CTName", ""),
        "ProjectCode": plan.project["ProjectCode"] if plan.project else "",
        "ProjectName": plan.project.get("ProjectName", "") if plan.project else "",
        "JHDate": plan.delivery_date,
        "BizOpName": plan.salesman,
        "QltyMem": qlty_mem(plan),
        # 运输方式认不出就空着（ERP 前端模型的缺省是「自提」，不让它替人选）
        "FHType": plan.fh_type or _s(defaults.get("FHType")),
    })
    if "BizOpId" in rec:                          # ERP 窗口按编号认业务员（销售合同、项目都交编号；2026-12-04 复核补上）
        rec["BizOpId"] = next((i for n, i in plan.salesmen if n == plan.salesman), "") or rec.get("BizOpId") or ""
    if plan.pack_type:
        rec["PackType"] = plan.pack_type
    if plan.dly_addr:
        rec["DlyAddr"] = plan.dly_addr
    # 联系人、联系电话、项目地区（ERP 订单窗口那几格）：ERP 这一版的字段表里有才交
    for key, value in (("LinkMan", plan.link_man), ("Linktel", plan.link_tel), ("ProjectArea", plan.project_area)):
        if value and key in rec:
            rec[key] = value
    # 「编号」（CNo）是订单窗口上的一格，**不在订单模型的字段表里**：ERP 自己的窗口保存时把表单的值整份 set 进记录再交
    # （`rec.set(form.getValues())`），CNo 跟着交上去。只照字段表交就一直丢了（2026-12-09 真 ERP 测试单：录成之后表头「编号」是空的）
    if plan.cno:
        rec["CNo"] = plan.cno
    if plan.contract is not None:                 # 挂销售合同：表头同 ERP「转合同」带过来的那几格
        head = plan.contract.head
        rec["TransNo"] = plan.contract.djno
        if _s(head.get("InsNo")):                 # 同 ERP「转合同」：编号写那张合同的合同号；那张没写就留这一单自己的
            rec["CNo"] = _s(head.get("InsNo"))
        if _s(head.get("ProjectCode")):
            rec["ProjectCode"], rec["ProjectName"] = _s(head["ProjectCode"]), _s(head.get("ProjectName"))
    return rec


#: 客户图号写进 ERP 明细「加工要求」（`WorkCnt`）时前面那几个字（2026-12-07 第 4 条：ERP 打的生产任务单「加工要求」那一列
#: 从前就这么写「图号：XXX」；「图纸号」`DrawingNo` 绑着 ERP 的图纸文件、没传图纸时那一格标红，不写它——2026-12-08 读的 ERP 前端）
DRAWING_PREFIX = "图号："


def line_drawing(line: dict) -> str:
    """这一行客户给的图号：单子上图号那一列的；没有取编号后面的「/图N」（`glass_no_marks`，写成「N」）。"""
    got = _s(line.get("drawing_no"))
    if got:
        return got
    from bll.formats import glass_no_marks

    mark = next((v for k, v in glass_no_marks.split(line.get("glass_no"))[1] if k == "drawing"), "")
    return re.sub(r"^图\s*", "", mark)


def _existing(session, djno: str) -> dict | None:
    rows = catalog.records(session.get_json("/SellOrder/List", {"DJNo": djno, "page": 1, "start": 0, "limit": 5}))
    return next((r for r in rows if _s(r.get("DJNo")) == djno), None)


def _lines(session, djno: str) -> list[dict]:
    return catalog.records(session.get_json("/SellOrder/Line", {"djno": djno}))


def _check_stop(should_stop) -> None:
    if should_stop is not None and should_stop():
        raise ErpError("已停下来了。", code="stopped")


def execute(session, plan: Plan, *, state: dict | None = None, on_state=None, progress=None, should_stop=None,
            prepared: bool = False) -> dict:
    """录进 ERP 并回读核对。返回 {"djno", "djid", "header", "lines", …}；没成抛 ErpError。
    `header_kept`：接着录上一次那一张时，ERP 表头里没跟着这一次改的几样（现在只有「加工要求」）。

    `state`：上一次记下的 {"djno", "djid"}（接着录同一张）；`on_state(dict)`：每到一步把要记的交给调用方存；
    `progress(一句)`：给底栏；`should_stop()`：人按了停止。`prepared`：新建的客户、项目、产品、字典、销售合同已经备好
    （分几单录时 `execute_split` 先备一次，每一单不再备）。"""
    problems = plan.problems()
    if problems:
        raise ErpError("没有录：" + "；".join(problems) + "。", code="plan")

    def say(text: str) -> None:
        if progress is not None:
            progress(text)

    settings = plan.settings
    state = dict(state or {})
    head = _existing(session, state["djno"]) if state.get("djno") else None
    if head is not None and not _ours(head, state):
        # ERP 会把删掉的单号再发给下一张新单（2026-11-18 实见：删掉的测试单号 JX261118007 第二天是别人的一张真单）。
        # 上一次录的那一张已经不在了，这个号现在是别的单：一个字不碰它，另取号重录
        state = {k: v for k, v in state.items() if k not in ("djno", "djid", "step", "fees", "routes")}
        state["reissued"] = _s(head.get("DJNo"))
        head = None
    if head is not None and _s(head.get("Placed")) not in ("", "F"):
        raise ErpError(f"ERP 里的 {state['djno']} 已经审核过，没有再动。", code="refused")

    def keep(**more) -> None:
        state.update(more)
        if on_state is not None:
            on_state(dict(state))

    if not prepared:
        _ensure_dicts(session, plan, state, keep, say, should_stop)
        _ensure_customer(session, plan, state, keep, say, should_stop)
        _ensure_project(session, plan, state, keep, say, should_stop)
        _ensure_products(session, plan, state, keep, say, should_stop)
        _ensure_contract(session, plan, state, keep, say, should_stop)
    if head is not None and plan.contract is not None and _s(head.get("TransNo")) not in ("", plan.contract.djno):
        raise ErpError(f"ERP 里的 {state['djno']} 已经挂着销售合同 {head.get('TransNo')}，没有改挂。", code="refused")
    # 接着录上一次那一张：表头不重交（改已有订单的表头没在真 ERP 上验过）。客户、项目两次之间换了：照旧的表头录就是把明细录进
    # 别人的单，停下（2026-12-04 复核）；别的几格不一样的记下来、结果里说
    header_kept = resumed_header_changes(plan, head) if head is not None else []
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
        keep(djno=djno, djid=djid, step="header", ctno=_s(plan.customer.get("CTNo")))
        _check_stop(should_stop)
        say(f"正在建 ERP 订单 {djno}")
        session.post_json("/SellOrder/Edit", header_payload(plan, issued, fields, sample[0] if sample else {}))
        head = _existing(session, djno)
        if head is None:
            raise ErpError(f"ERP 说存好了，但查不到 {djno}。", code="verify")
    djno, djid = _s(head.get("DJNo")), int(head.get("DJID") or state.get("djid") or 0)
    keep(djno=djno, djid=djid, step="lines")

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
        drawing = line_drawing(ln)
        if drawing and DRAWING_PREFIX + drawing not in _s(row.get("WorkCnt")):
            have = _s(row.get("WorkCnt"))
            edits.append((row.get("ID"), "WorkCnt", f"{have}；{DRAWING_PREFIX}{drawing}" if have
                          else DRAWING_PREFIX + drawing))
    for n, (fid, column, value) in enumerate(edits, 1):
        _check_stop(should_stop)
        if n % 20 == 1:
            say(f"正在填编号与单价（{n}/{len(edits)}）")
        session.post_form("/SellOrder/QuickEditLine", {
            "djno": djno, "column": column, "val": value, "fid": fid, "acad": "", "ucad": "", "drawingThumbnail": "",
            "base64dxf": "", "preventDJCalc": 0 if n == len(edits) else 1, "isBillChange": 0})

    if plan.contract is not None:
        _check_stop(should_stop)
        say(f"正在挂销售合同 {plan.contract.djno}")
        groups: dict = {}
        for i, lid in sorted(plan.contract.links.items()):
            row = by_line.get(str(i + 1))
            if row is not None:
                groups.setdefault(lid, []).append(row.get("ID"))
        sales_contract.link(session, djno, plan.contract.djno, groups)

    line_ids = {i: by_line[str(i + 1)].get("ID") for i in range(len(plan.lines)) if str(i + 1) in by_line}
    if plan.fees or state.get("fees"):
        _check_stop(should_stop)
        say("正在录附加计费")
        erp_fees.clear(session, djno)
        erp_fees.enter(session, djno, plan.fees, line_ids)
        keep(fees=True)
    keep(routes=erp_routes(plan, merge_routes(erp_fees.routes(plan.fees, line_ids, plan.settings),
                                              erp_processes.routes(plan.processes, plan.lines, line_ids)), line_ids))

    say("正在回读核对")
    got = verify(plan, _lines(session, djno)) + erp_fees.verify(session, djno, plan.fees)
    if got:
        raise ErpError(f"ERP 里的 {djno} 和合同对不上：" + "；".join(got[:5]) + "。", code="verify")
    head = _existing(session, djno) or head
    keep(djno=djno, djid=djid, step="verified")
    return {"djno": djno, "djid": djid, "header": head, "lines": len(plan.lines),
            "contract": plan.contract.djno if plan.contract is not None else "",
            "contract_new": bool(state.get("contract_new")),
            "project_new": _s(state.get("project_new")),
            "customer_new": _s(state.get("customer_new")), "customer_new_name": _s(state.get("customer_new_name")),
            "products_new": list(state.get("products_new") or []),
            "dicts_new": list(state.get("dicts_new") or []),
            "routes": dict(state.get("routes") or {}), "reissued": _s(state.get("reissued")),
            "header_kept": header_kept, "contract_left": _s(state.get("contract_left"))}


#: 接着录上一次那一张时比的几格（ERP 表头的格子 → 给人看的名字）；客户、项目不一样不录，别的不一样结果里说
_RESUME_LABELS = (("BizOpName", "业务员"), ("JHDate", "交货日期"), ("PackType", "包装方式"), ("FHType", "运输方式"),
                  ("DlyAddr", "送货地址"), ("QltyMem", "加工要求"))


def resumed_header_changes(plan: Plan, head: dict) -> list[str]:
    """接着录上一次建的那一张：表头里和这一次要录的不一样、又没重交的那几格的名字（纯函数）。
    客户或项目不一样抛 ErpError——表头不重交，照旧录就是把这一单的明细录进那一家 / 那个项目的单里。"""
    djno = _s(head.get("DJNo"))
    if _s(head.get("CTNo")) != _s(plan.customer.get("CTNo")):
        raise ErpError(f"ERP 里没录完的 {djno} 是按客户「{_s(head.get('CTName')) or _s(head.get('CTNo'))}」建的，"
                       f"这一次是「{_s(plan.customer.get('CTName'))}」，没有录。", code="refused")
    project = plan.project or {}
    code = _s(project.get("ProjectCode"))
    if plan.contract is not None and _s(plan.contract.head.get("ProjectCode")):
        code, project = _s(plan.contract.head["ProjectCode"]), plan.contract.head
    if code and _s(head.get("ProjectCode")) and code != _s(head.get("ProjectCode")):
        raise ErpError(f"ERP 里没录完的 {djno} 是按项目「{_s(head.get('ProjectName')) or _s(head.get('ProjectCode'))}」建的，"
                       f"这一次是「{_s(project.get('ProjectName')) or code}」，没有录。", code="refused")
    want = {"BizOpName": plan.salesman, "JHDate": plan.delivery_date, "PackType": plan.pack_type,
            "FHType": plan.fh_type, "DlyAddr": plan.dly_addr, "QltyMem": qlty_mem(plan)}
    out = []
    for key, label in _RESUME_LABELS:
        mine, theirs = "".join(_s(want[key]).split()), "".join(_s(head.get(key)).split())
        if key == "JHDate":
            mine, theirs = mine[:10], theirs[:10]
        if mine and mine != theirs:
            out.append(label)
    return out


def _ours(head: dict, state: dict) -> bool:
    """ERP 里这个号的单是不是上一次录的那一张：取号时 ERP 给的单据 ID（DJID）一样才算（号会被重新发出去，ID 不会）。
    记账里没有 ID 的（取号那一步之前断的不会有号；只有手造的记账才这样），客户对得上才算。"""
    want = int(state.get("djid") or 0)
    if want:
        return int(head.get("DJID") or 0) == want
    return bool(_s(state.get("ctno"))) and _s(head.get("CTNo")) == _s(state.get("ctno"))


# ---- 一份合同分几单录（2026-12-07 第 2 条，用户：「一份合同要能分几单录进 ERP」；拍板「一个文件夹记几个 JX 号，
# 第一个当订单号，其余挂在这个文件夹上，按任何一个号都搜得到」）----
#: 录单窗那几颗一键分的键：按工作表分、按楼层编号分、按产品分、合成一单（2026-12-12 第 6 条：原「按加工单分」认的其实是
#: 工作表名 `group`——一张工作表里摞着的几张加工单同名、皇派 / 派雅这种是工作表名——改叫「按工作表分」，键还是 "sheet"；
#: 多一颗「按楼层编号分」= "floor"，`floor_prefix`）。「勾选的分成一单」不在这一串里（`pick_into_part`）
SPLIT_MODES = ("sheet", "floor", "product", "one")
#: 记账里每一单自己的那几格；别的（新建的客户、项目、产品、字典、销售合同）几单共用、只备一次
_PART_KEYS = ("djno", "djid", "step", "ctno", "fees", "routes", "reissued")


def part_of(value) -> int:
    """「第几单」那一格认成数（从 1 数；认不出、小于 1 的当第 1 单）。"""
    try:
        got = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return 1
    return got if got >= 1 else 1


def parts(plan: Plan) -> list[int]:
    """这一份要录成几单（各行写着的第几单，从小到大）；没有明细回 [1]。"""
    return sorted({part_of(ln.get("part")) for ln in plan.lines}) or [1]


def part_problems(plan: Plan) -> list[str]:
    """分单之后不录的理由：手填附加费录进的那一单没有明细（明细加工费跟着各行走，不看它）。"""
    have = set(parts(plan))
    return [f"附加计费「{fee.name}」录进第 {part_of(fee.part)} 单，那一单没有明细" for fee in plan.fees
            if fee.target.startswith("fee:") and part_of(fee.part) not in have]


def _fee_extras(plan: Plan) -> list:
    """待录入单里与 `plan.fees` 一一对应的那几项附加计费（`fees.plan_fees` 照先后、跳过空的那几项）。"""
    return [e for e in plan.draft.get("contract_extras") or []
            if isinstance(e, dict) and (_s(e.get("name")) or _s(e.get("amount")))]


def _save_parts(plan: Plan) -> None:
    """各行、各项附加费录进第几单记回待录入单（存待录入单时跟着存，没录完再开窗接着用）。"""
    for line, row in zip(plan.lines, _dict_items(plan)):
        row["part"] = part_of(line.get("part"))
    for fee, raw in zip(plan.fees, _fee_extras(plan)):
        raw["part"] = part_of(fee.part)


def set_part(plan: Plan, index: int, value) -> str:
    """明细第 index 行（从 0 数）录进第几单。不是 1 到明细行数的整数回一句原因（不改）。"""
    if not 0 <= index < len(plan.lines):
        return ""
    text = _s(value)
    if not text.isdigit() or not 1 <= int(text) <= len(plan.lines):
        return f"第几单要写 1 到 {len(plan.lines)} 的整数。"
    plan.lines[index]["part"] = int(text)
    _save_parts(plan)
    return ""


def set_fee_part(plan: Plan, index: int, value) -> str:
    """附加计费第 index 行（从 0 数）录进第几单（只管手填附加费；明细加工费跟着各行走）。"""
    if not 0 <= index < len(plan.fees):
        return ""
    text = _s(value)
    if not text.isdigit() or int(text) < 1:
        return "第几单要写 1 起的整数。"
    plan.fees[index].part = int(text)
    _save_parts(plan)
    return ""


#: 楼层编号末尾那一段号：一串数，后面可以带一两个字母（「01」「01A」）
_FLOOR_TAIL_RE = re.compile(r"\d+[A-Z]{0,2}$")


def floor_prefix(glass_no, seps=None) -> str:
    """「按楼层编号分」一组一单的键（2026-12-12 第 6 条，纯函数）：先去掉编号后面的记号（`glass_no_marks.base_of`：
    「BL-01/异形/3孔2夹」→「BL-01」、下一行的弯钢半径也不要），全半角、大小写拉平，再去掉末尾那一段号与紧挨着它的分隔符
    （`seps`，本厂资料 `erp.floor_split_seps`，不给用 `settings.DEFAULTS`）：「BL-01/异形」→「BL」、「1F-A-01」→「1F-A」、
    「HP01」→「HP」、「Z2-FF-OC-GL01-040」→「Z2-FF-OC-GL01」。编号空着、只写了数的回空串（这几行合成一组）。"""
    import unicodedata

    from bll.formats.glass_no_marks import base_of

    if seps is None:
        from bll.erp_api.settings import DEFAULTS

        seps = DEFAULTS["floor_split_seps"]
    base = unicodedata.normalize("NFKC", base_of(_s(glass_no))).strip().upper()
    stem = _FLOOR_TAIL_RE.sub("", base)
    marks = "".join(unicodedata.normalize("NFKC", str(s)) for s in seps if isinstance(s, str))
    return (stem.rstrip(marks) if marks else stem).strip()


def _split_key(plan: Plan, line: dict, mode: str) -> str:
    """一键分时这一行归哪一组（键一样的合成一单）：sheet = 工作表名（照单据格式读出来的 `group`），floor = 楼层编号的前缀
    （`floor_prefix`），product = 对上的 ERP 产品（没对上的按合同上的产品名），别的（one）都是同一组。"""
    if mode == "sheet":
        return _s(line.get("group"))
    if mode == "floor":
        return floor_prefix(line.get("glass_no"), (plan.settings or {}).get("floor_split_seps"))
    if mode == "product":
        item = line.get("item")
        return f"i{item.get('ItemID')}" if isinstance(item, dict) and item.get("ItemID") is not None \
            else "p" + match.norm(line.get("product"))
    return ""


def split_groups(plan: Plan, mode: str) -> int:
    """照 `mode` 一键分能分成几组（录单窗照它定那颗键摆不摆：分不出两组的不摆）；没有明细回 0。"""
    return len({_split_key(plan, line, mode) for line in plan.lines})


def split_lines(plan: Plan, mode: str) -> str:
    """一键分：sheet = 按工作表（照单据格式读出来的工作表名 `group`，一张工作表一单；2026-12-12 起叫「按工作表分」），
    floor = 按楼层编号的前缀（`floor_prefix`），product = 按产品（对上的 ERP 产品，没对上的按合同上的产品名），one = 合成一单。
    组照第一行出现的先后编 1、2、3…。手填附加费都落第 1 单（要挪人在表里改）。返回一句结果。"""
    keys: list = []
    for line in plan.lines:
        key = _split_key(plan, line, mode)
        if key not in keys:
            keys.append(key)
        line["part"] = keys.index(key) + 1
    for fee in plan.fees:
        fee.part = 1
    _save_parts(plan)
    n = len(parts(plan))
    return "合成一单。" if n == 1 else f"分成 {n} 单。"


def _renumber(plan: Plan) -> str:
    """各行录进的几单照第一次出现的先后重编成 1、2、3…（不留空号）；手填附加费跟着它那一单换号，
    那一单已经没有明细的编到最后一单之后（`part_problems` 照旧拦着、说出来，不悄悄挪进别的单）。记回待录入单，回一句结果。"""
    order: list = []
    for line in plan.lines:
        p = part_of(line.get("part"))
        if p not in order:
            order.append(p)
    mapping = {old: new for new, old in enumerate(order, 1)}
    for line in plan.lines:
        line["part"] = mapping[part_of(line.get("part"))]
    for fee in plan.fees:
        fee.part = mapping.get(part_of(fee.part), len(order) + 1)
    _save_parts(plan)
    n = len(parts(plan))
    return "合成一单。" if n == 1 else f"分成 {n} 单。"


def pick_into_part(plan: Plan, indexes) -> str:
    """勾选的那几行（下标从 0 数）合成新的一单（2026-12-12 第 6 条「勾选的分成一单」）：先放进现在最大的那一单之后，
    再照先后重编号（`_renumber`）。一单的明细全被勾走时，录进那一单的手填附加费跟着去新的那一单。
    一行都没勾回一句、不改。勾着哪几行不存（窗里勾的只管这一下）。"""
    picked = {i for i in (indexes or []) if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(plan.lines)}
    if not picked:
        return "没有勾选明细。"
    before = {i: part_of(line.get("part")) for i, line in enumerate(plan.lines)}
    new = max(before.values()) + 1
    for i in picked:
        plan.lines[i]["part"] = new
    gone = {p for p in set(before.values()) if all(i in picked for i, q in before.items() if q == p)}
    for fee in plan.fees:
        if part_of(fee.part) in gone:
            fee.part = new
    return _renumber(plan)


def parts_count(plan: Plan) -> list[tuple[int, int]]:
    """各单几行明细：[(第几单, 几行), …]，第几单从小到大（录单窗明细上面那一行摆它，`erp_text.parts_line`）。"""
    counts: dict = {}
    for line in plan.lines:
        p = part_of(line.get("part"))
        counts[p] = counts.get(p, 0) + 1
    return sorted(counts.items())


def fee_parts(plan: Plan, fee) -> list[int]:
    """明细加工费数到的那几行录进的几单（跟着各行走；窗里「第几单」那一格摆它）。"""
    return sorted({part_of(plan.lines[i].get("part")) for i in fee.counts if 0 <= i < len(plan.lines)})


def sub_plan(plan: Plan, part: int) -> Plan:
    """第 part 单那一份：只有这一单的明细（下标重排）、明细加工费只数这几行、手填附加费只有录进这一单的；
    销售合同挂法、工序跟着下标重排。客户、项目、新建的产品、销售合同在拆之前已经备好（`execute_split`）。"""
    import copy
    import dataclasses

    keep = [i for i, ln in enumerate(plan.lines) if part_of(ln.get("part")) == part]
    back = {old: new for new, old in enumerate(keep)}
    sub = copy.copy(plan)
    sub.lines = [plan.lines[i] for i in keep]
    fees = []
    for fee in plan.fees:
        if fee.target.startswith("line:"):
            counts = {back[i]: c for i, c in fee.counts.items() if i in back}
            if counts:
                fees.append(dataclasses.replace(fee, counts=counts))
        elif part_of(fee.part) == part:
            fees.append(fee)
    sub.fees = fees
    if plan.contract is not None:
        con = plan.contract
        sub.contract = dataclasses.replace(
            con, links={back[i]: v for i, v in con.links.items() if i in back},
            missing=[back[i] for i in con.missing if i in back],
            ambiguous={back[i]: v for i, v in con.ambiguous.items() if i in back},
            aligned={back[i]: v for i, v in con.aligned.items() if i in back})
    for name in ("step_routes", "base_routes", "layer_routes"):
        setattr(sub, name, {back[i]: r for i, r in getattr(plan, name).items() if i in back})
    sub.draft = dict(plan.draft)
    sub.draft["items"] = [r for i, r in enumerate(_dict_items(plan)) if i in back]
    return sub


def _split_state(state: dict | None) -> tuple[dict, dict]:
    """记账拆成 (几单共用的, {第几单: 那一单自己的})。老的只有一单的记账（JX 号在最外层）当第 1 单。"""
    shared = dict(state or {})
    per = {str(k): dict(v) for k, v in (shared.pop("parts", None) or {}).items() if isinstance(v, dict)}
    if shared.get("djno") and "1" not in per:
        per["1"] = {k: shared[k] for k in _PART_KEYS if k in shared}
    for k in _PART_KEYS:
        shared.pop(k, None)
    return shared, per


def resume_numbers(state: dict | None) -> list[str]:
    """记账里已经拿到的 JX 号（几单照先后），录单窗「ERP 单号」那一格摆。"""
    _shared, per = _split_state(state)
    return [_s(per[k].get("djno")) for k in sorted(per, key=part_of) if _s(per[k].get("djno"))]


def half_entered(state: dict | None) -> list[str]:
    """没录成的那一下之后 ERP 里留着的没录完的单（表头建好之后那几步的才算）。"""
    _shared, per = _split_state(state)
    return [_s(v.get("djno")) for k, v in sorted(per.items(), key=lambda kv: part_of(kv[0]))
            if v.get("step") in ("lines", "verified") and _s(v.get("djno"))]


def execute_split(session, plan: Plan, *, state: dict | None = None, on_state=None, progress=None,
                  should_stop=None) -> list[dict]:
    """录进 ERP：先把几单共用的客户、项目、新建的产品、字典、销售合同备好（一份合同一张销售合同），再一单一单录
    （各自取号、建表头、录明细、挂同一张销售合同、录附加费、回读）。返回每一单的结果（第几单的先后，`part` 是第几单）。
    记账：几单共用的那几格在最外层，每一单自己的在 `parts`（{第几单: {djno, djid, step…}}），断了再录各认各的 JX 号接着录；
    上一次分的单这一次没有了（合成一单、少分了），那几张 JX 号记进第一单结果的 `parts_left`（不动它们）。"""
    problems = plan.problems()
    if problems:
        raise ErpError("没有录：" + "；".join(problems) + "。", code="plan")

    def say(text: str) -> None:
        if progress is not None:
            progress(text)

    shared, per = _split_state(state)
    plist = parts(plan)

    def publish() -> None:
        if on_state is None:
            return
        out = dict(shared)
        if per:                       # 最外层照旧是第一单的 JX 号（插件侧栏、老版本只认这一格）
            out.update(per[min(per, key=part_of)])
        if len(per) > 1 or len(plist) > 1:
            out["parts"] = dict(per)
        on_state(out)

    def keep(**more) -> None:
        shared.update(more)
        publish()

    _ensure_dicts(session, plan, shared, keep, say, should_stop)
    _ensure_customer(session, plan, shared, keep, say, should_stop)
    _ensure_project(session, plan, shared, keep, say, should_stop)
    _ensure_products(session, plan, shared, keep, say, should_stop)
    _ensure_contract(session, plan, shared, keep, say, should_stop)
    results = []
    for n in plist:
        _check_stop(should_stop)

        def save(st, n=n) -> None:
            per[str(n)] = {k: v for k, v in st.items() if k in _PART_KEYS}
            publish()

        if len(plist) > 1:
            say(f"正在录第 {n} 单（共 {len(plist)} 单）")
        got = execute(session, sub_plan(plan, n) if len(plist) > 1 else plan, state=per.get(str(n)) or {},
                      on_state=save, progress=progress, should_stop=should_stop, prepared=True)
        got.update({"part": n, "contract_new": bool(shared.get("contract_new")),
                    "project_new": _s(shared.get("project_new")),
                    "customer_new": _s(shared.get("customer_new")),
                    "customer_new_name": _s(shared.get("customer_new_name")),
                    "products_new": list(shared.get("products_new") or []),
                    "dicts_new": list(shared.get("dicts_new") or []),
                    "contract_left": _s(shared.get("contract_left"))})
        results.append(got)
    results[0]["parts_left"] = [_s(v.get("djno")) for k, v in sorted(per.items(), key=lambda kv: part_of(kv[0]))
                                if part_of(k) not in plist and _s(v.get("djno"))]
    return results


def merge_routes(*parts: dict) -> dict:
    """几处算出来的要改的工艺流程并成一份（{明细 ID: [[工序, 排在哪道后面, 第几片]…]}，同一条不重复；
    勾掉的那一格 `approve.DROP_KEY` 照 {明细 ID: [工序…]} 并）。"""
    from bll.erp_api.approve import DROP_KEY

    out: dict = {}
    for part in parts:
        for sid, entries in (part or {}).items():
            if sid == DROP_KEY:
                drops = out.setdefault(DROP_KEY, {})
                for key, wips in (entries or {}).items():
                    for wip in wips or []:
                        if wip not in drops.setdefault(str(key), []):
                            drops[str(key)].append(wip)
                continue
            for entry in entries:
                if entry not in out.setdefault(str(sid), []):
                    out[str(sid)].append(entry)
    return out


# ---- 工艺流程勾选表（2026-12-07 第 7 条，见文件头）----
@dataclass
class FlowRow:
    """「工艺流程」表的一行：一种产品。"""
    key: str              # 归一的产品名（人勾的记在这一格下）
    product: str          # 摆出来的产品名
    rows: list            # 这一种产品在明细里是哪几行（下标）
    base: list            # 人勾之前要做的（几行并起来）
    route: list           # 现在要做的（几行并起来）


def step_picks(plan: Plan) -> dict:
    """人在「工艺流程」表里勾的：{归一的产品名: {"on": [新勾上的], "off": [勾掉的]}}（`draft["step_picks"]`；坏的格子当没有）。"""
    raw = plan.draft.get("step_picks")
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key, value in raw.items():
        if isinstance(value, dict):
            on = [_s(w) for w in value.get("on") or [] if _s(w)]
            off = [_s(w) for w in value.get("off") or [] if _s(w)]
            if on or off:
                out[_s(key)] = {"on": on, "off": off}
    return out


def flow_table(plan: Plan) -> tuple[list[str], list[FlowRow]]:
    """「工艺流程」那张勾选表（纯函数）：(列：工序名, 行：每种产品一行)。列 = ERP 工序字典全部工序（读不出用这一单各行的工序），
    这一单产品上有、字典里没有的接在后面；工序一道都没读出来（产品没对上、ERP 读不出）的产品不摆。"""
    groups: dict = {}
    for i, line in enumerate(plan.lines):
        if i not in plan.base_routes:
            continue
        key = match.norm(line["product"])
        row = groups.get(key)
        if row is None:
            row = groups[key] = FlowRow(key, line["product"], [], [], [])
        row.rows.append(i)
        for w in plan.base_routes[i]:
            if w not in row.base:
                row.base.append(w)
        for w in plan.step_routes.get(i) or []:
            if w not in row.route:
                row.route.append(w)
    names = list(plan.wip_names) or erp_steps.merge_routes([r.base + r.route for r in groups.values()], plan.wip_order)
    extra = [w for r in groups.values() for w in r.base + r.route if w not in names]
    return names + list(dict.fromkeys(extra)), list(groups.values())


def step_cell(plan: Plan, row: FlowRow, wip: str) -> tuple[bool, str]:
    """表里一格：(勾着没有, 不能改的原因；能改是 "")。这一种产品原本就做的能勾掉、能勾回；原本不做的照 `steps.lock_reason`。"""
    if wip in row.base:
        return wip in row.route, ""
    return wip in row.route, erp_steps.lock_reason(wip, plan.wip_order)


def set_step(plan: Plan, key: str, wip: str, on: bool) -> str:
    """「工艺流程」表里勾 / 不勾一道工序（`key` 是那一行的归一产品名）。不让改回一句原因；改了重算工序与加工要求、回 ""。"""
    row = next((r for r in flow_table(plan)[1] if r.key == key), None)
    if row is None:
        return "这一种产品没有读出工序。"
    checked, why = step_cell(plan, row, wip)
    if checked == bool(on):
        return ""
    if why:
        return why + "。"
    picks = step_picks(plan)
    mine = picks.get(key) or {"on": [], "off": []}
    in_base = wip in row.base
    if on:
        mine["off"] = [w for w in mine["off"] if w != wip]
        if not in_base and wip not in mine["on"]:
            mine["on"].append(wip)
    else:
        mine["on"] = [w for w in mine["on"] if w != wip]
        if in_base and wip not in mine["off"]:
            mine["off"].append(wip)
    if mine["on"] or mine["off"]:
        picks[key] = mine
    else:
        picks.pop(key, None)
    if picks:
        plan.draft["step_picks"] = picks
    else:
        plan.draft.pop("step_picks", None)
    refresh_steps(None, plan)
    return ""


def erp_routes(plan: Plan, adds: dict, line_ids: dict) -> dict:
    """审核时要改的工艺流程（`approve.edit_processes` 认的那份）：附加计费、彩釉均质这几样要加的（`adds`）去掉人勾掉的、
    补上新勾上的（每一片都加）；ERP 产品自带而人勾掉的记在 `approve.DROP_KEY` 下（{明细 ID: [工序…]}）。`line_ids`：{第几行: 明细 ID}。"""
    from bll.erp_api.approve import DROP_KEY

    picks = step_picks(plan)
    out = {k: [list(e) for e in v] for k, v in (adds or {}).items() if k != DROP_KEY}
    drops: dict = {}
    for i, line in enumerate(plan.lines):
        sid = line_ids.get(i)
        mine = picks.get(match.norm(line["product"]))
        if sid is None or not mine:
            continue
        key, off = str(sid), set(mine["off"])
        if off and key in out:
            out[key] = [e for e in out[key] if _s(e[0] if e else "") not in off]
            if not out[key]:
                out.pop(key)
        for wip in mine["on"]:
            if not any(_s(e[0] if e else "") == wip for e in out.get(key, [])):
                out.setdefault(key, []).append([wip, "", None])
        own = [w for w in plan.layer_routes.get(i) or [] if w in off]
        if own:
            drops[key] = own
    if drops:
        out[DROP_KEY] = drops
    return out


def _ensure_dicts(session, plan: Plan, state: dict, keep, say, should_stop) -> None:
    """人挑了「新建」的胶深、包装方式、运输方式、附加费名称，建客户、产品、订单之前先在 ERP 字典里备好（同名停用着的启用它，
    都没有才加；`datadict.ensure`）。加了 / 启用了的记账（结果那句话说出来；断了再录时同名的已经启用着、不再加）。"""
    for key, name in dict_needs(plan):
        _check_stop(should_stop)
        say(f"正在 ERP {datadict.kind(key).label}里备好「{name}」")
        _row, how = datadict.ensure(session, key, name)
        text = datadict.said(key, name, how)
        if text and text not in (state.get("dicts_new") or []):
            keep(dicts_new=[*(state.get("dicts_new") or []), text])


def _ensure_customer(session, plan: Plan, state: dict, keep, say, should_stop) -> None:
    """人点了「新建客户」的，先在 ERP 里建客户、第一个项目、启用（客户编号一拿到就记账：断了再录接着用这一家，不另建）。"""
    if plan.customer is not None or plan.new_customer is None:
        return
    new = plan.new_customer
    _check_stop(should_stop)
    say(f"正在 ERP 里新建客户「{new.name}」")
    customer, project, created = masterdata.set_up_customer(
        session, new, plan.settings, known=_s(state.get("customer_new")),
        on_created=lambda no: keep(customer_new=no, customer_new_name=new.name))
    if not created:
        # ERP 里已经有这一家（多半是今天才建的、本机的清单里还没有）：照它录就没有项目、没对它的合同户 / 账款按项目分，
        # 审核时才拦（2026-12-04 复核）。一个字都还没写，停下；补进本机清单，下次开窗就对上它、照它挑项目和合同
        catalog.remember_customer(session.host, customer)
        raise ErpError(f"ERP 里已经有客户「{_s(customer.get('CTName')) or new.name}」（{_s(customer.get('CTNo'))}），"
                       "这一单没有录。", code="refused")
    plan.customer = customer
    if project is not None:
        plan.project, plan.new_project, plan.new_project_wanted = project, "", False
    _derive(plan)


def _ensure_project(session, plan: Plan, state: dict, keep, say, should_stop) -> None:
    """人点了「新建项目」的，建合同、建订单之前先在 ERP 里建好（同名已经有了就用它；建成的名字记账，结果那句话说出来）。"""
    if not plan.new_project or plan.project is not None:
        return
    from bll.erp_api import masterdata

    _check_stop(should_stop)
    say(f"正在 ERP 里新建项目「{plan.new_project}」")
    project, created = masterdata.create_project(session, plan.new_project, plan.customer,
                                                 salesman_id=sales_contract.salesman_id(session, plan.salesman))
    plan.project = project
    if created:
        keep(project_new=project.get("ProjectName") or plan.new_project)


def _ensure_products(session, plan: Plan, state: dict, keep, say, should_stop) -> None:
    """人点了「新建产品」的，建合同、建订单之前先在 ERP 里照草稿建好（同名的已经有了就用它），把占位换成 ERP 给的产品。
    建成的名字记账（结果那句话说出来；断了再录时 `create_product` 按名字认出上一次建的那一个，不另建）。"""
    swap: dict = {}
    for line in plan.lines:
        item = line["item"]
        if not is_new_item(item) or item["ItemID"] in swap:
            continue
        draft = plan.product_drafts.get(match.norm(line["product"]))
        if draft is None:
            raise ErpError(f"产品「{line['product']}」要新建，但没有拼好的草稿，订单没有录。", code="plan")
        _check_stop(should_stop)
        say(f"正在 ERP 里新建产品「{draft.form.get('itemname') or draft.name}」")
        real, created = new_product.create_product(session, draft, memo=NEW_PRODUCT_MEMO)
        swap[item["ItemID"]] = {k: real.get(k) for k in catalog.PRODUCT_KEYS}
        if created:
            keep(products_new=[*(state.get("products_new") or []), real.get("ItemName") or draft.name])
    if not swap:
        return
    for line in plan.lines:
        if is_new_item(line["item"]) and line["item"]["ItemID"] in swap:
            line["item"] = swap[line["item"]["ItemID"]]
    for row in plan.new_contract:
        if is_new_item(row.item) and row.item["ItemID"] in swap:
            row.item = swap[row.item["ItemID"]]


def _ensure_contract(session, plan: Plan, state: dict, keep, say, should_stop) -> None:
    """要新建销售合同的，录订单之前先建好、审好（S 号一拿到就记账：断了再录接着用这一张，不另建）。"""
    if plan.contract_mode != "new":
        return
    sno = _s(state.get("contract"))
    head = sales_contract.contract_head(session, sno) if sno else None
    if head is not None and _s(head.get("CTNo")) != _s(plan.customer.get("CTNo")):
        head = None                      # 上一次建的那一张不在了、S 号给了别家的合同（号会被重新发出去）：另建一张，不碰它
    names = catalog_names(plan)
    if head is not None and _s(head.get("Placed")) == "T":
        # 上一次新建、审过的那一张：这一单的产品或单价两次之间改过，它就盖不住了——原先每一次重录都停在「对不上」、
        # 怎么改都录不进去（2026-12-04 复核）。审过的合同不替人改，留着不动、另建一张，结果里说出来
        old = sales_contract.evaluate({k: head.get(k) for k in sales_contract.HEAD_KEYS},
                                      sales_contract.contract_lines_of(session, sno), plan.lines, names=names, glue=plan.glue)
        if not (old.covers and old.same_prices):
            keep(contract_left=sno)
            head = None
    _check_stop(should_stop)
    if head is None:
        sno = sales_contract.create(session, plan, say=say,
                                    on_created=lambda new: keep(contract=new, contract_new=True))
        head = sales_contract.contract_head(session, sno) or {"DJNo": sno}
    elif _s(head.get("Placed")) != "T":                    # 上一次建到一半：明细重来、再审
        sales_contract.fill_lines(session, sno, plan)
        sales_contract.approve_contract(session, plan.settings, sno)
        head = sales_contract.contract_head(session, sno) or head
    clines = sales_contract.contract_lines_of(session, sno)
    head_keys = {k: head.get(k) for k in sales_contract.HEAD_KEYS}
    choice = sales_contract.evaluate(head_keys, clines, plan.lines, names=names, glue=plan.glue)
    if choice.covers and take_aligned(plan, choice):     # 接着用上一次建的那一张：名字对得上的跟着它的产品
        choice = sales_contract.evaluate(head_keys, clines, plan.lines, names=names, glue=plan.glue)
    if not choice.covers:
        raise ErpError(f"新建的销售合同 {sno} 和这一单的明细对不上，订单没有录。", code="verify")
    plan.contract = choice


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
            if want is not None and (have is None or abs(float(have) - float(want)) > VERIFY_TOL):
                out.append(f"第 {i} 行{label}合同上是 {want}，ERP 里是 {row.get(key)}")
        if ln["glass_no"] and _s(row.get("Item")) != ln["glass_no"]:
            out.append(f"第 {i} 行楼层编号合同上是「{ln['glass_no']}」，ERP 里是「{_s(row.get('Item'))}」")
        drawing = line_drawing(ln)
        if drawing and DRAWING_PREFIX + drawing not in _s(row.get("WorkCnt")):
            out.append(f"第 {i} 行图号「{drawing}」没写进 ERP 的加工要求")
        if ln["item"] is not None and _s(row.get("ItemID")) != _s(ln["item"]["ItemID"]):
            out.append(f"第 {i} 行产品不是「{ln['item'].get('ItemName')}」")
        lid = plan.contract.links.get(i - 1) if plan.contract is not None else None
        if lid is not None and (_s(row.get("TransNo")) != plan.contract.djno or _s(row.get("TransID")) != _s(lid)):
            out.append(f"第 {i} 行没挂上销售合同 {plan.contract.djno}")
    return out


def _money(value) -> float | None:
    got = _num(value)
    return round(float(got), 2) if got is not None else None


def rebates_of(plan: Plan) -> list[dict]:
    """新建销售合同那几行里人填过的返利平方单价，按合同上的产品名称记：[{product, price, rebate}]（同一种产品同一个价只记一条）。
    产品名称取这一行管着的那几行订单明细在合同上写的（不取 ERP 产品名：返利审批表是照已制合同带出来的）。"""
    out: list[dict] = []
    seen: set = set()
    for row in plan.new_contract or ():
        rebate = _s(getattr(row, "rebate", ""))
        if not rebate:
            continue
        names = [_s(plan.lines[i].get("code") or plan.lines[i].get("product")) for i in (row.rows or ())
                 if 0 <= i < len(plan.lines)] or [_s(row.product)]
        for name in dict.fromkeys(n for n in names if n):
            key = (name, row.price)
            if key in seen:
                continue
            seen.add(key)
            out.append({"product": name, "price": row.price, "rebate": rebate})
    return out


#: 录完记进待录入单的 ERP 表头那几格合计（每一单的、几单加起来的）
_SUM_KEYS = ("SumNum", "SumMJ", "ZJSMJ", "ZTaxAmt")


def _sum_of(values) -> float | None:
    got = [_num(v) for v in values]
    return None if not got or any(v is None for v in got) else round(sum(float(v) for v in got), 4)


def _file_kw(file_id) -> dict:
    """录的是哪一份已制合同（2026-12-12）交给 `erp_entry` 那几个函数的那一格：没给就一格都不交（老口径，老的调用写法照用）。"""
    return {} if file_id is None else {"file_id": file_id}


def push_for_order(conn, order_id, session, plan: Plan, *, progress=None, should_stop=None,
                   approve: bool = True, file_id=None) -> tuple[dict, str]:
    """录这一单的待录入单（`bll/erp_entry`）：接着上一次记下的 JX 号录、每一步记账、回读对上之后写回订单号，再审到
    `plan.approve_until`（`approve=False` 不审）。分了几单的（2026-12-07 第 2 条）一单一单录、一单一单审：第一单的 JX 号写进
    订单号，其余挂在这个文件夹上（`order_ops.add_order_no`，按任何一个号都搜得到）。
    `file_id`（2026-12-12）：录的是这个文件夹里哪一份已制合同——记账、写回、审核都记在那一份的待录入单上（`erp_entry` 一份一行）；
    文件夹已经有订单号（别的已制合同录过）时这一份录出来的号另记在这个文件夹上（`erp_entry.mark_done`）。不给是老口径（整个文件夹一份）。
    返回 (结果, 一句给人看的话)；结果是第一单的，`parts` 是每一单的，`approval` 是审核那一步合起来交回的（`approve_entry`：
    有提醒没审时 `warnings` 不空、`waiting` 是那几张 JX 号，人点「照样审核」再调 `approve_entry`）。
    没成抛 ErpError（录到一半的号照样记在待录入单里，下次接着录）。"""
    from bll import erp_entry
    from bll.store import order_ops

    which = _file_kw(file_id)
    state = (erp_entry.load(conn, order_id, **which) or {}).get("erp_state") or {}
    results = execute_split(session, plan, state=state, progress=progress, should_stop=should_stop,
                            on_state=lambda st: erp_entry.set_erp_state(conn, order_id, st, **which))
    result = results[0]
    multi = len(results) > 1
    heads = [r.get("header") or {} for r in results]
    erp = {"djno": result["djno"], "djid": result["djid"], "lines": sum(r["lines"] for r in results),
           "contract": result["contract"], **{k: _sum_of(h.get(k) for h in heads) for k in _SUM_KEYS},
           # 审核这一步没走完时下次接着审要用（2026-12-04 复核：原先审核出错之后哪儿都审不了，逐片加的工序也丢了）
           "routes": dict(result.get("routes") or {}), "approve_until": plan.approve_until,
           # 新建销售合同那一窗里人填的返利平方单价（2026-12-07）：「返利明细」页签那张返利审批表照它带（`bll/rebate_form.py`）
           "rebates": rebates_of(plan) if result.get("contract_new") else []}
    if multi:
        erp["parts"] = [{"part": r["part"], "djno": r["djno"], "djid": r["djid"], "lines": r["lines"],
                         "routes": dict(r.get("routes") or {}),
                         **{k: (r.get("header") or {}).get(k) for k in _SUM_KEYS}} for r in results]
    back = erp_entry.mark_done(conn, order_id, result["djno"], erp, **which)
    if multi:
        said = f"{PUSHED}，分成 {len(results)} 单：" + "、".join(f"{r['djno']}（{r['lines']} 行）" for r in results)
        lost = [r["djno"] for r in results[1:]
                if not order_ops.add_order_no(conn, order_id, r["djno"], note="明言大脑直连 ERP 录入（一份合同分几单）")]
        kept = [r["djno"] for r in results[1:] if r["djno"] not in lost]
        if kept:
            back += f"{'、'.join(kept)} 也记在这一单上。"
        if lost:
            back += f"{'、'.join(lost)} 没记上这一单：这个号在别的单上。"
    else:
        said = f"{PUSHED}：{result['djno']}，{result['lines']} 行"
    for r in results:
        if r.get("reissued"):
            said += f"，上一次录的 {r['reissued']} 在 ERP 里已经不在了（这个号现在是别的单），这次另录成 {r['djno']}"
    if result.get("customer_new"):
        said += f"，新建了客户「{result['customer_new_name'] or result['customer_new']}」"
        if _s(plan.draft.get("customer")):
            match.remember(conn, "c", plan.draft["customer"], result["customer_new"],
                           result["customer_new_name"] or plan.draft["customer"])
    if result.get("project_new"):
        said += f"，新建了项目「{result['project_new']}」"
    if result.get("products_new"):
        said += "，新建了产品" + "、".join(f"「{n}」" for n in result["products_new"])
    for text in result.get("dicts_new") or []:
        said += f"，{text}"
    if result["contract"]:
        said += f"，{'新建并' if result['contract_new'] else ''}挂上销售合同 {result['contract']}"
    said += "。"
    left = result.get("contract_left")
    if left and left != result["contract"]:
        said += f"上一次新建的销售合同 {left} 和这一单对不上了，没有动它。"
    if result.get("parts_left"):
        said += f"上一次分单录的 {'、'.join(result['parts_left'])} 这次没有用上，留在 ERP 里没有动。"
    left = erp_fees.skipped(plan.fees)
    if left:
        said += f"附加计费没录进 ERP：{'、'.join(left)}。"
    left = erp_processes.skipped(plan.processes)
    if left:
        said += f"工序没录进 ERP：{'、'.join(left)}。"
    for r in results:
        if r.get("header_kept"):
            said += f"{r['djno']} 的表头是上一次建的，这次改的{'、'.join(r['header_kept'])}没有写进 ERP。"
    ours, theirs = _money(plan.draft.get("total_amount")), _money(erp.get("ZTaxAmt"))
    if ours is not None and theirs is not None and abs(ours - theirs) > 0.005:
        said += f"ERP 算的金额{'（几单加起来）' if multi else ''} {fmt_num(theirs)} 元，合同上 {fmt_num(ours)} 元。"
    said += back
    result = dict(result, parts=[{k: r.get(k) for k in ("part", "djno", "djid", "lines", "routes")} for r in results])
    if approve:
        approval = approve_entry(conn, order_id, session, plan.settings, djnos=[r["djno"] for r in results],
                                 until=plan.approve_until, routes=result.get("routes"), progress=progress,
                                 should_stop=should_stop, **which)
        result["approval"] = approval
        if approval.get("said"):
            said += approval["said"]
    return result, said


def approve_entry(conn, order_id, session, settings: dict, *, djnos, until: str | None = None,
                  routes: dict | None = None, accept_warnings: bool = False, progress=None, should_stop=None,
                  file_id=None) -> dict:
    """审核这一单录进 ERP 的那几张（`djnos`，分几单录的照先后一张一张审，2026-12-07 第 2 条）：每一张照记下的逐片工序
    （待录入单 `erp.parts` 里那一张的 `routes`；只有一张时用 `routes`）审到 `until`；`accept_warnings`：有提醒也照样审
    （人点了「照样审核」）。每一张审到哪儿记进待录入单（`erp_entry.note_approval` / `note_tasks`；`order_id` 是 None 不记）。
    `file_id`（2026-12-12）：那几张是这个文件夹里哪一份已制合同录出来的，读、记都在那一份的待录入单上；不给是老那一行。
    返回合起来的 {"done": 都审到了, "placed", "warnings": [提醒…], "waiting": [有提醒没审的 JX 号], "said", "tasks"}；
    只有一张时就是 `approve_only` 交回的（多一格 `waiting`）。"""
    from bll import erp_entry

    which = _file_kw(file_id)
    numbers = [_s(n) for n in djnos or [] if _s(n)]
    parts_routes: dict = {}
    if conn is not None and order_id is not None:
        erp = (erp_entry.load(conn, order_id, **which) or {}).get("erp") or {}
        parts_routes = {_s(p.get("djno")): dict(p.get("routes") or {}) for p in erp.get("parts") or []
                        if isinstance(p, dict)}
    multi = len(numbers) > 1
    out = {"done": True, "placed": "", "warnings": [], "waiting": [], "said": "", "tasks": []}
    for no in numbers:
        _check_stop(should_stop)
        if multi and progress is not None:
            progress(f"正在审核 {no}")
        got = approve_only(session, no, settings, until=until, accept_warnings=accept_warnings, progress=progress,
                           should_stop=should_stop, routes=parts_routes.get(no, routes if not multi else None))
        if conn is not None and order_id is not None:
            erp_entry.note_approval(conn, order_id, got, djno=no, **which)
            if got.get("tasks"):
                erp_entry.note_tasks(conn, order_id, got["tasks"], **which)
        if not multi:
            return {**got, "waiting": [no] if got.get("warnings") and not got.get("done") else []}
        out["done"] = out["done"] and bool(got.get("done"))
        out["placed"] = _s(got.get("placed"))
        out["tasks"] += [t for t in got.get("tasks") or [] if isinstance(t, dict)]
        if got.get("warnings") and not got.get("done"):
            out["waiting"].append(no)
            out["warnings"] += [f"{no}：{w}" for w in got["warnings"]]
        if got.get("said"):
            out["said"] += f"{no}：{got['said']}"
    return out


def approve_only(session, djno: str, settings: dict, *, until: str | None = None, accept_warnings: bool = False,
                 progress=None, should_stop=None, routes: dict | None = None) -> dict:
    """只审核（录完之后有提醒没审、人点了「照样审核」）。审核这一步出错不抛：订单已经在 ERP 里了，原因放进 `said`。"""
    from bll.erp_api import approve as erp_approve

    try:
        return erp_approve.approve(session, djno, until=until or _s(settings.get("approve_until")) or "T",
                                   item_title=_s(settings.get("approve_item")), accept_warnings=accept_warnings,
                                   progress=progress, should_stop=should_stop, routes=routes)
    except ErpError as exc:
        if exc.code == "stopped":
            raise
        return {"done": False, "placed": "", "warnings": [], "said": f"没有审核：{exc.said.rstrip('。')}。"}
