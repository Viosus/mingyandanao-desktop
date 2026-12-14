"""订单助手「录进 ERP」那一步：读完 ERP 之后，程序对不上的一项一题问（2026-12-13）。

由来
----
用户 2026-12-13：「其实不止是产品名称的问题，所有的信息都要整理成可以直接进入erp的格式，不然录入erp的路永远不是畅通的，用户体验
永远差。如果有很多不清楚不明白的地方直接通过ai窗口问用户就行了。」拍板两条（问过，别再问）：**一题一题答完，卡上最后一题直接录**
（摆这一单要录的摘要，点「录进 ERP」就在后台录，不再弹窗；想细看点「打开录进 ERP 窗」）；**资源页那颗「录进 ERP」遇到要问的也转到
明言AI 里问**（所有入口走同一条路）。

怎么走
------
1. 入口照旧（资源页文件夹那一行、「已制合同」右键、明言AI 的 `erp_push`、订单助手卡上那一题）：`ErpPushFlow` 读文件、读 ERP、
   `order_push.make_plan` 逐格对上；原先这时弹「录进 ERP」那一窗，现在交给发起那一页的 `erp_ask_handler`（订单助手的控制器装的，
   `activity/order_assist_controller.take_erp_ask`）：它把这一份 `ErpAsk` 记进这里（`hold`）、打开右边明言AI、换到这一单的订单助手对话。
   用不了（岗位、外协、订单助手关着、对话正忙）照旧弹窗。
2. `flow.questions` 摆题时问这里（`active(单)`）：这一单有一份等着问的，就摆 `questions(ask)` 交的那几题（排最前面），换掉原先那一题
   「录进 ERP？」。题的先后：客户 → 新客户那几格 → 业务员 → 项目 → 产品（要新建的逐层挑）→ 单价 → 销售合同 → 包装、运输方式、交货日期、
   送货地址 → 附加计费 → 工序 → 最后一题（「录进 ERP？」摆摘要；还有录不了的说为什么、只给「打开录进 ERP 窗」）。
3. 人点了一个：`apply(ask, 题, 选项, 写的字, conn=)` 照录单窗那一份 `order_push.choose_* / set_*` 改这一份 plan（要读 ERP 的——挑客户
   重取项目、新建产品拼草稿、读合同明细——用 `ask.session`），控制器放在后台线程上跑（`ask.busy` 亮着时不摆题、不读 plan）。
   挑客户、项目、产品照录单窗记住（`match.remember`），下次同样的名字自己对上。
4. 最后一题点「录进 ERP」：控制器交给 `ErpPushFlow.push_ask`（存待录入单、录、审，同窗里点「录进 ERP」那一下）。

口径
----
- **程序整理得了的不问**：产品名称写成 ERP 的写法（`product_name`）、包装 / 运输方式照 ERP 自己那两份下拉认（`order_push.pick_option`）、
  交货日期写天数的照订单日期往后数（`order_push._delivery`）——都在 `make_plan` 里做完。问的只剩真定不了的。
- **推荐最多一个、只给程序核过的**（同 2026-12-12「一次问一题」）：候选只有一个的客户 / 产品、名字与这一单写的那一个互相包含的唯一
  一个业务员、这家客户档案上的业务员（这一单没写时）、恰好一个对得上名字的项目、一张都盖不住这一单时的「新建一张」销售合同。
- **「其他」写的字要对得上 ERP 里的一项**（客户、业务员、产品、包装…）：对不上说「ERP 里没有「X」。」、什么都不改；数（单价、数量、
  提成点、返利）要是数，交货日期要是日子或天数。项目写一个客户名下没有的名字 = 新建这个名字的项目；包装写一个 ERP 里没有的 = 新建这一项。
- 新客户那几格（统计分类、省市区县、物流区域、业务员）照 ERP 的字典与地区表挑；区县、运输方式、送货地址问是问、跳过了照样能录
  （不拦，ERP 也不拦）。
- 读完 ERP 等人答的这一份放久了（`STALE_MINUTES`）作废、关掉会话：ERP 里的东西可能变了，再点一次「录进 ERP」重读。
- 纯 bll、零 Qt；界面上的字在 `text.py`（铁律 12：标题是问话、选项是 ERP 里的那一项或动作名、灰字是数据）。
"""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field, replace

from bll.order_assist import flow as F
from bll.order_assist import text as T

_log = logging.getLogger(__name__)

#: 读完 ERP 等人答的那一份多久没人动就作废（分钟）
STALE_MINUTES = 30
#: 一题最多摆几个候选（ERP 下拉那几样——统计分类、省份、包装方式——一般不长，照全摆的上限）
MAX_OPTIONS = 8
MAX_LIST = 40

_LOCK = threading.Lock()
_HELD: dict = {}            # {单: ErpAsk}
_READING: dict = {}         # 正在读 ERP / 正在录进 ERP 的那几单：{单: 卡上摆的那一句}


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _digest(*parts) -> str:
    return hashlib.sha1("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:10]


#: 「其他」写的对不上时，交回几个名字里含着它的（解决办法里摆，`Applied.fixes`）
MAX_NEAR = 6


@dataclass
class ErpAsk:
    """一单读完 ERP、等人一项一项定的那一份（`ErpPushFlow` 交来的，见文件头）。"""
    order_id: int
    draft: dict
    session: object
    plan: object
    final_id: int | None = None
    numbered_ok: bool = False
    #: 正在做的那一下（后台线程正在改 plan）：非空时卡上只摆这一句，不读 plan
    busy: str = ""
    #: 问过、人答了不再问的那几样（不拦录的：项目不挂、运输方式、区县、送货地址）
    settled: set = field(default_factory=set)
    #: 新建产品逐层挑：{产品归一名: {第几层: ERP 层名或新拼那一层的挑法}}、答过的层、点了「新建产品」要逐层挑的那几种
    picks: dict = field(default_factory=dict)
    layer_done: dict = field(default_factory=dict)
    layer_wait: set = field(default_factory=set)
    #: 新建产品没建成的那几种：{产品归一名: 原因}（2026-12-13 用户报「在产品那一题点了确定陷入轮回」：原先建不成又回到
    #: 产品那一题、照旧摆「新建产品」，点了又是逐层那几题、又建不成，一圈一圈转）。记上了那一题不再摆「新建产品」、
    #: 题目下面那一行写着为什么建不成
    no_create: dict = field(default_factory=dict)
    #: 逐层挑完了、拼出来的名字和合同上写的不一样：等人看过点「新建」的那几种（同录单窗那一窗摆出拼出来的名字）
    confirm_new: set = field(default_factory=set)
    touched: float = field(default_factory=time.monotonic)


@dataclass
class Applied:
    """一下答完：`changed` 改没改（没改不记进对话）；`said` 一句结果或没改的原因；`action` 是 go / window 时控制器接着录 / 开窗。
    没过去时（2026-12-13 用户：「会话有义务让用户知道问题在哪里，并且给出解决方案」）：`cause` 是问题出在哪一头
    （`stuck.CAUSE_*`），`fixes` 是这一题能接着点的几样 [(选项键, 名字)]（名字里含着写的字的 ERP 那几项、新建一个），
    `back` 是这一下之后会回到的那一题 (种类, 第几样)（逐层挑完新建产品没成 → 回到那一行的产品那一题）。"""
    changed: bool = False
    said: str = ""
    action: str = ""
    cause: str = ""
    fixes: list = field(default_factory=list)
    back: tuple = ()


# ---------------------------------------------------------------- 记着的那一份

def _close(ask) -> None:
    try:
        ask.session.close()
    except Exception:  # noqa: BLE001 - 关不上也就算了（进程退出时一样没了）
        pass


def hold(ask: ErpAsk) -> None:
    """记下这一单等着问的那一份；这一单原先有一份（别的已制合同、上一次读的）就关掉它的会话、换成这一份。"""
    with _LOCK:
        old = _HELD.get(int(ask.order_id))
        _HELD[int(ask.order_id)] = ask
        _READING.pop(int(ask.order_id), None)
    if old is not None and old is not ask:
        _close(old)


def active(order_id) -> ErpAsk | None:
    """这一单等着问的那一份（放过了 `STALE_MINUTES` 的作废、关掉会话）；没有回 None。"""
    try:
        oid = int(order_id)
    except (TypeError, ValueError):
        return None
    stale = None
    with _LOCK:
        ask = _HELD.get(oid)
        if ask is None:
            return None
        if ask.busy or time.monotonic() - ask.touched < STALE_MINUTES * 60:
            return ask
        stale = _HELD.pop(oid)
    _close(stale)
    return None


def drop(order_id, *, close: bool = True) -> None:
    """这一单不再问了（录了、开了窗、换了文件夹）。`close`：会话也关掉（交给录 / 开窗的那一份不关，它们用完自己关）。"""
    try:
        oid = int(order_id)
    except (TypeError, ValueError):
        return
    with _LOCK:
        ask = _HELD.pop(oid, None)
    if ask is not None and close:
        _close(ask)


def drop_all() -> None:
    """全部作废（测试收尾用）。"""
    with _LOCK:
        asks = list(_HELD.values())
        _HELD.clear()
        _READING.clear()
    for ask in asks:
        _close(ask)


def _mark(order_id, on: bool, label: str) -> None:
    try:
        oid = int(order_id)
    except (TypeError, ValueError):
        return
    with _LOCK:
        if on:
            _READING[oid] = label
        else:
            _READING.pop(oid, None)


def mark_reading(order_id, on: bool) -> None:
    """这一单正在读 ERP（`ErpPushFlow._read_erp` 起、读完收）：卡上摆「正在读 ERP」，不再摆「录进 ERP？」那一题让人再点一次。"""
    _mark(order_id, on, T.ERP_READING)


def mark_pushing(order_id, on: bool) -> None:
    """这一单正在录进 ERP（最后一题点了「录进 ERP」、后台在录，`ErpPushFlow.go` 起、录完收）：卡上摆「正在录进 ERP」。
    2026-12-13 用户报的「轮回」之一：原先点了「录进 ERP」这一份就放下了、后台还在录，卡上马上又摆回「录进 ERP？」那一题——
    看着像没点上，再点一次就是又读一遍 ERP。"""
    _mark(order_id, on, T.ERP_PUSHING)


def reading(order_id) -> bool:
    """这一单正在读 ERP 或正在录进 ERP。"""
    try:
        return int(order_id) in _READING
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------- 摆题

def _opt(key: str, label: str, *, note: str = "", recommended: bool = False) -> F.Option:
    return F.Option(key=key, label=label, note=note, do=F.DO_ERP_ANSWER, recommended=recommended)


def _q(kind: str, sub, title: str, *, head: str = "", options=(), other: bool = False, state=()) -> F.Question:
    """一题。`qid` = erp:<种类>:<第几样>:<此刻的指纹>——答了、材料变了就是一道新题（跳过的那一道不再算跳过）。"""
    options = list(options)
    sig = _digest(title, head, *state, *(o.key for o in options))
    return F.Question(qid=f"{F.STEP_ERP}:{kind}:{sub}:{sig}", step=F.STEP_ERP, title=title, head=head,
                      item_label=T.ERP_LABELS.get(kind, ""), options=options, other=other)


def parse_qid(qid: str) -> tuple[str, str]:
    """(种类, 第几样)；不是这里出的题回 ("", "")。"""
    parts = str(qid or "").split(":", 3)
    if len(parts) != 4 or parts[0] != F.STEP_ERP:
        return "", ""
    return parts[1], parts[2]


def questions(ask: ErpAsk | None) -> list[F.Question]:
    """这一份眼下要问的几题（最后一题恒是「录进 ERP？」或「还录不了」）。正在改的时候只摆那一句（不读 plan）。"""
    if ask is None:
        return []
    if ask.busy:
        return [_q("busy", "-", ask.busy)]
    out: list[F.Question] = []
    for build in (_customer, _new_customer, _salesman, _project, _products, _prices, _contract, _header, _fees,
                  _processes):
        try:
            out.extend(build(ask))
        except Exception:  # noqa: BLE001 - 一样摆不出来不拦别的几样（最后一题照样摆不录的理由）
            _log.warning("录进 ERP 那一题摆不出来：%s", build.__name__, exc_info=True)
    out.append(_final(ask))
    return out


def reading_question(order_id) -> F.Question:
    try:
        label = _READING.get(int(order_id)) or T.ERP_READING
    except (TypeError, ValueError):
        label = T.ERP_READING
    return _q("busy", "-", label, state=(order_id,))


def open_count(ask: ErpAsk) -> int:
    """要人定的几题（不算最后那一题）。"""
    return max(0, len(questions(ask)) - 1)


# ---- 客户

def _customer_note(c: dict) -> str:
    return "　".join(x for x in (_s(c.get("CTNo")), _s(c.get("FProvince")) + _s(c.get("FCITY"))) if x)


def _same_name(plan) -> bool:
    from bll.erp_api import match

    wanted = _s(plan.draft.get("customer"))
    return bool(wanted) and any(match.norm(c.get("CTName")) == match.norm(wanted)
                                or match.norm(c.get("CTFName")) == match.norm(wanted)
                                for c in [*plan.customer_candidates, *plan.all_customers] if isinstance(c, dict))


def _customer(ask: ErpAsk) -> list:
    from bll.widgets import erp_text

    plan = ask.plan
    if plan.customer is not None or plan.new_customer is not None:
        return []
    wanted = _s(plan.draft.get("customer"))
    cands = [c for c in plan.customer_candidates if isinstance(c, dict) and _s(c.get("CTNo"))][:MAX_OPTIONS]
    opts = [_opt(f"c:{c['CTNo']}", _s(c.get("CTName")) or _s(c.get("CTNo")), note=_customer_note(c),
                 recommended=len(cands) == 1) for c in cands]
    opts.append(_opt("new:", erp_text.new_customer("" if _same_name(plan) else wanted)))
    return [_q("customer", "-", T.Q_ERP_CUSTOMER, head=T.ON_CONTRACT.format(value=wanted or T.NOT_PROVIDED),
               options=opts, other=True)]


def _list_question(kind: str, title: str, values, current: str = "", *, head: str = "", other: bool = True,
                   recommended: str = "") -> F.Question:
    values = [v for v in dict.fromkeys(_s(v) for v in values or ()) if v][:MAX_LIST]
    opts = [_opt(f"v:{v}", v, recommended=v == recommended) for v in values]
    return _q(kind, "-", title, head=head, options=opts, other=other, state=(current,))


def _new_customer(ask: ErpAsk) -> list:
    plan = ask.plan
    new = plan.new_customer
    if plan.customer is not None or new is None:
        return []
    opts = plan.customer_options or {}
    out: list = []
    if not _s(new.name):
        out.append(_q("new_name", "-", T.Q_ERP_NEW_NAME, other=True))
    if not _s(new.fcat):
        out.append(_list_question("fcat", T.Q_ERP_FCAT, opts.get("fcats")))
    if not _s(new.province):
        out.append(_list_question("province", T.Q_ERP_PROVINCE, opts.get("provinces")))
    elif not _s(new.city):
        out.append(_list_question("city", T.Q_ERP_CITY, plan.region_kids.get(_s(new.province)),
                                  head=_s(new.province)))
    elif not _s(new.district) and "district" not in ask.settled:
        out.append(_list_question("district", T.Q_ERP_DISTRICT, plan.region_kids.get(_s(new.city)),
                                  head=_s(new.province) + _s(new.city)))
    if not _s(new.region):
        out.append(_list_question("region", T.Q_ERP_REGION, opts.get("regions")))
    if not _s(new.salesman):
        from bll.erp_api import order_push

        names = [n for n, _i in opts.get("salesmen") or []]
        picks, rec = order_push.salesman_suggestions(plan, names=names)
        out.append(_list_question("new_salesman", T.Q_ERP_NEW_SALESMAN, picks or names[:MAX_OPTIONS],
                                  head=T.ON_CONTRACT.format(value=plan.salesman or T.NOT_PROVIDED), recommended=rec))
    return out


# ---- 业务员、项目

def _salesman(ask: ErpAsk) -> list:
    from bll.erp_api import order_push

    plan = ask.plan
    if plan.customer is None and plan.new_customer is None:
        return []
    if plan.customer is None and plan.new_customer is not None and not _s(plan.new_customer.salesman):
        return []                                   # 新客户那一题先问（答了顺手把这一单的也换上）
    names = {n for n, _i in plan.salesmen or []}
    if plan.salesman and (not names or plan.salesman in names):
        return []
    picks, rec = order_push.salesman_suggestions(plan)
    opts = [_opt(f"v:{n}", n, recommended=n == rec) for n in picks[:12]]
    return [_q("salesman", "-", T.Q_ERP_SALESMAN, head=T.ON_CONTRACT.format(value=plan.salesman or T.NOT_PROVIDED),
               options=opts, other=True, state=(plan.salesman,))]


def _projects(plan) -> list:
    out, seen = [], set()
    for p in [plan.project, *plan.project_candidates, *plan.all_projects]:
        code = _s((p or {}).get("ProjectCode"))
        if not p or code in seen:
            continue
        seen.add(code)
        out.append(p)
    return out


def _project(ask: ErpAsk) -> list:
    from bll.erp_api import match
    from bll.widgets import erp_text

    plan = ask.plan
    if plan.customer is None or plan.project is not None or plan.new_project:
        return []
    wanted = _s(plan.draft.get("project_name"))
    head = T.ON_CONTRACT.format(value=wanted or T.NOT_PROVIDED)
    if plan.new_project_wanted:
        return [_q("project_name", "-", T.Q_ERP_PROJECT_NAME, head=head, other=True)]
    need = _s(plan.customer.get("IsCountAR")) == "T"
    if not need and (not wanted or "project" in ask.settled):
        return []
    projects = _projects(plan)
    near = [p for p in projects if wanted and (match.norm(wanted) in match.norm(p.get("ProjectName"))
                                               or match.norm(p.get("ProjectName")) in match.norm(wanted))
            and len(match.norm(p.get("ProjectName"))) >= 2]
    opts = [_opt(f"p:{_s(p.get('ProjectCode'))}", _s(p.get("ProjectName")) or _s(p.get("ProjectCode")),
                 note=_s(p.get("ProjectCode")), recommended=len(near) == 1 and p is near[0])
            for p in projects[:MAX_OPTIONS]]
    exists = any(_s(p.get("ProjectName")) == wanted for p in projects)
    opts.append(_opt("newp:", erp_text.new_project("" if exists else wanted)))
    if not need:
        opts.append(_opt("none:", T.ERP_NO_PROJECT))
    return [_q("project", "-", T.Q_ERP_PROJECT, head=head, options=opts, other=True)]


# ---- 产品

def _broken(plan, line) -> bool:
    from bll.erp_api import match, order_push

    if line["item"] is None:
        return True
    if order_push.is_new_item(line["item"]):
        draft = plan.product_drafts.get(match.norm(line["product"]))
        return bool(getattr(draft, "problems", None))
    return False


def _product_groups(plan) -> list[tuple[str, list[int]]]:
    """对不上 ERP 产品的几种（同名同胶深的几行一题）：[(归一名, [第几行…])]。"""
    from bll.erp_api import match, order_push

    groups: dict = {}
    for i, line in enumerate(plan.lines):
        if _broken(plan, line):
            key = match.norm(line["product"]) + "|" + order_push.line_glue(plan, line)
            groups.setdefault(key, []).append(i)
    return [(match.norm(plan.lines[idx[0]]["product"]), idx) for idx in groups.values()]


def _products(ask: ErpAsk) -> list:
    from bll.erp_api import order_push
    from bll.widgets import erp_text

    plan = ask.plan
    out: list = []
    for norm, idx in _product_groups(plan):
        i = idx[0]
        line = plan.lines[i]
        rows = order_push.row_text(idx)
        if norm in ask.layer_wait:
            got = _layer_questions(ask, i, norm)
            if got:
                out.extend(got)
                continue
            ask.layer_wait.discard(norm)            # 一层都不用再挑了：照拼好的那一份问「新建」（不许这一行的题凭空消失）
            ask.confirm_new.add(norm)
        if norm in ask.confirm_new and norm not in ask.no_create:
            out.append(_confirm_new_question(ask, i, norm, rows))
            continue
        cands = [c for c in line.get("candidates") or [] if isinstance(c, dict)][:MAX_OPTIONS]
        opts = [_opt(f"it:{c.get('ItemID')}", erp_text.product_text(c), recommended=len(cands) == 1) for c in cands]
        if order_push.may_create_product(plan, i) and norm not in ask.no_create:
            opts.append(_opt("newp:", T.ERP_NEW_PRODUCT.format(name=line["product"])))
        head = T.ON_CONTRACT.format(value=line.get("code") or line["product"] or T.NOT_PROVIDED)
        if norm in ask.no_create:
            head += "；" + T.ERP_NEW_FAILED.format(why=_s(ask.no_create[norm]).rstrip("。") or T.NOT_PROVIDED)
        out.append(_q("product", i, T.Q_ERP_PRODUCT.format(rows=rows, product=line["product"] or T.NOT_PROVIDED),
                      head=head, options=opts, other=True, state=(line["product"],)))
    return out


def _layer_questions(ask: ErpAsk, index: int, norm: str) -> list:
    from bll.erp_api import order_push

    plan = ask.plan
    done = ask.layer_done.get(norm, set())
    product = plan.lines[index]["product"]
    out = []
    for n, c in enumerate(order_push.layer_choices(plan, index)):
        if n in done or (c["pick"] and not c["new"]):
            continue
        opts = [_opt(f"ly:{name}", name) for name in list(c["options"] or [])[:MAX_LIST]]
        if c["new"]:
            opts.insert(0, _opt("lynew:", T.ERP_NEW_ENTRY.format(name=c["part"])))
        opts.append(_opt("window:", T.ERP_WINDOW))
        out.append(_q("layer", f"{index}-{n}", T.Q_ERP_LAYER.format(product=product, n=n + 1, part=c["part"]),
                      options=opts, other=True))
    return out


def _confirm_new_question(ask: ErpAsk, index: int, norm: str, rows: str) -> F.Question:
    """每一层都对上了 ERP、照 ERP 的规矩拼出来的名字和合同上写的不一样：摆出拼出来的名字与各层，人看过点「新建」才建
    （同录单窗「新建产品」那一窗）。原先这时逐层那几题一题都没有、产品那一题也不摆——这一行凭空没了题、最后一题却说还录不了。"""
    from bll.erp_api import order_push

    plan = ask.plan
    line = plan.lines[index]
    draft = plan.product_drafts.get(norm)
    name = _s((draft.form if draft is not None else {}).get("itemname")) or line["product"]
    layers = "+".join(c["pick"] or c["part"] for c in order_push.layer_choices(plan, index))
    head = T.ERP_NEW_SHAPE.format(name=name, layers=layers)
    return _q("newconf", index, T.Q_ERP_NEW_CONFIRM.format(rows=rows, product=line["product"] or T.NOT_PROVIDED),
              head=head, options=[_opt("mk:", T.ERP_NEW_PRODUCT.format(name=name)), _opt("window:", T.ERP_WINDOW)],
              state=(name, layers))


# ---- 单价、销售合同

def _prices(ask: ErpAsk) -> list:
    from bll.erp_api import match, order_push

    plan = ask.plan
    groups: dict = {}
    for i, line in enumerate(plan.lines):
        if line.get("price") is None and order_push.price_editable(line):
            key = (match.norm(line["product"]), line.get("group") or "", bool(line.get("price_note")))
            groups.setdefault(key, []).append(i)
    out = []
    for idx in groups.values():
        line = plan.lines[idx[0]]
        out.append(_q("price", idx[0], T.Q_ERP_PRICE.format(rows=order_push.row_text(idx),
                                                            product=line["product"] or T.NOT_PROVIDED),
                      head=line.get("price_note") or T.NO_PRICE_HEAD, other=True))
    return out


def _contract(ask: ErpAsk) -> list:
    from bll.erp_api import order_push, sales_contract

    plan = ask.plan
    if not plan.contract_required or (plan.customer is None and plan.new_customer is None):
        return []
    if plan.contract_mode == "new":
        out = []
        for r, row in enumerate(plan.new_contract):
            name = row.item.get("ItemName") or row.product
            if not _s(row.commission):
                out.append(_q("commission", r, T.Q_ERP_COMMISSION.format(product=name), other=True))
            if not _s(row.rebate):
                out.append(_q("rebate", r, T.Q_ERP_REBATE.format(product=name), other=True))
        return out
    if plan.contract_mode == "existing" and plan.contract is not None:
        c = plan.contract
        by_lid = {cl.get("LID"): cl for cl in c.lines}
        out = []
        for i, lids in sorted(c.ambiguous.items()):
            opts = [_opt(f"lid:{lid}", sales_contract.line_text(by_lid.get(lid) or {})) for lid in lids]
            out.append(_q("contract_line", i, T.Q_ERP_CONTRACT_LINE.format(
                rows=order_push.row_text([i]), product=plan.lines[i]["product"], sno=c.djno), options=opts))
        for rows, product in order_push.group_rows(plan.lines, c.missing):
            first = next(i for i in c.missing if plan.lines[i]["product"] == product)
            opts = [_opt(f"lid:{cl.get('LID')}", sales_contract.line_text(cl)) for cl in c.lines[:MAX_LIST]]
            opts.append(_opt("ctnew:", T.ERP_NEW_CONTRACT))
            out.append(_q("contract_line", first, T.Q_ERP_CONTRACT_LINE.format(rows=rows, product=product, sno=c.djno),
                          head=T.NOT_IN_CONTRACT.format(rows=rows, sno=c.djno), options=opts))
        return out
    if plan.contract_mode != "" or plan.customer is None:
        return []
    cands = list(plan.contract_candidates)
    covers = [ch for ch in cands if ch.loaded and ch.covers]
    opts = [_opt(f"ct:{ch.djno}", sales_contract.describe(ch)) for ch in cands[:MAX_LIST]]
    opts.append(_opt("ctnew:", T.ERP_NEW_CONTRACT, recommended=not covers))
    return [_q("contract", "-", T.Q_ERP_CONTRACT, options=opts, state=tuple(ch.djno for ch in cands))]


# ---- 表头那几格

def _header(ask: ErpAsk) -> list:
    from bll.erp_api import datadict

    plan = ask.plan
    out = []
    if plan.pack_text and not plan.pack_type:
        opts = [_opt(f"v:{v}", v) for v in list(plan.pack_options)[:MAX_LIST]]
        if not datadict.name_problem("pack", plan.pack_text):
            opts.append(_opt("new:", T.ERP_NEW_ENTRY.format(name=datadict.clean("pack", plan.pack_text))))
        out.append(_q("pack", "-", T.Q_ERP_PACK, head=T.ON_CONTRACT.format(value=plan.pack_text), options=opts,
                      other=True))
    if not plan.fh_type and plan.fh_options and "tran" not in ask.settled:
        said = _s(plan.draft.get("delivery_mode")) or _s(plan.draft.get("transport"))
        out.append(_list_question("tran", T.Q_ERP_TRAN, plan.fh_options,
                                  head=T.ON_CONTRACT.format(value=said or T.NOT_PROVIDED)))
    if not plan.delivery_date:
        raw = _s(plan.draft.get("delivery_date"))
        out.append(_q("delivery", "-", T.Q_ERP_DELIVERY, head=T.ON_CONTRACT.format(value=raw or T.NOT_PROVIDED),
                      other=True))
    if plan.fh_type and "送" in plan.fh_type and not plan.dly_addr and "address" not in ask.settled:
        out.append(_q("address", "-", T.Q_ERP_ADDRESS, other=True))
    return out


# ---- 附加计费、工序

def _fees(ask: ErpAsk) -> list:
    from bll.erp_api import order_push

    plan = ask.plan
    out = []
    for i, fee in enumerate(plan.fees):
        if not fee.target:
            opts = [_opt(f"fe:{target}", label) for target, label in fee.options[:MAX_LIST]]
            out.append(_q("fee", i, T.Q_ERP_FEE.format(name=fee.name or T.NOT_PROVIDED), options=opts))
        elif fee.target.startswith("fee:") and order_push.fee_qty_editable(fee) and fee.qty is None:
            out.append(_q("fee_qty", i, T.Q_ERP_FEE_QTY.format(name=fee.name, unit=fee.unit or ""), other=True))
    return out


def _processes(ask: ErpAsk) -> list:
    plan = ask.plan
    out = []
    for i, need in enumerate(plan.processes):
        if need.target:
            continue
        opts = [_opt(f"pr:{target}", label) for target, label in need.options]
        out.append(_q("process", i, T.Q_ERP_PROCESS.format(product=need.product or T.NOT_PROVIDED, wip=need.wip),
                      head=need.quote, options=opts))
    return out


# ---- 最后一题

def summary(ask: ErpAsk) -> str:
    """最后一题那一行（数据）：客户、项目、几行几片、审到哪一级。"""
    from bll.widgets import erp_text

    plan = ask.plan
    if plan.customer is not None:
        customer = _s(plan.customer.get("CTName"))
    elif plan.new_customer is not None:
        customer = erp_text.new_customer(_s(plan.new_customer.name))
    else:
        customer = T.NOT_PROVIDED
    if plan.project is not None:
        project = _s(plan.project.get("ProjectName")) or _s(plan.project.get("ProjectCode"))
    elif plan.new_project:
        project = erp_text.new_project(plan.new_project)
    elif plan.customer is None and plan.new_customer is not None:
        project = erp_text.new_project(plan.new_customer.first_project())
    else:
        project = T.ERP_NO_PROJECT
    pieces = 0
    for line in plan.lines:
        try:
            pieces += int(float(line.get("qty") or 0))
        except (TypeError, ValueError):
            pass
    until = dict(erp_text.APPROVE_LEVELS).get(plan.approve_until, plan.approve_until)
    return T.ERP_SUMMARY.format(customer=customer, project=project, rows=len(plan.lines), pieces=pieces, until=until)


def _final(ask: ErpAsk) -> F.Question:
    problems = ask.plan.problems()
    if not problems:
        return _q("go", "-", T.Q_ERP_GO, head=summary(ask),
                  options=[_opt("go:", T.ERP_GO), _opt("window:", T.ERP_WINDOW)])
    head = "；".join(problems[:3]) + ("等" if len(problems) > 3 else "")
    return _q("blocked", "-", T.Q_ERP_BLOCKED, head=head, options=[_opt("window:", T.ERP_WINDOW)])


def action_of(key: str) -> str:
    """点的是不是「录进 ERP」（go）/「打开录进 ERP 窗」（window）。"""
    head = _s(key).split(":", 1)[0]
    return head if head in ("go", "window") else ""


# ---------------------------------------------------------------- 答

def busy_said(kind: str) -> str:
    return T.ERP_APPLYING


def _value(key: str) -> tuple[str, str]:
    head, _, value = _s(key).partition(":")
    return head, value


def _find_named(values, text: str) -> str:
    """「其他」写的字对上名单里的一项：一模一样（归一之后）的；不然恰好一项与它互相包含（两个字以上）。对不上回空串。"""
    from bll.erp_api import order_push

    return order_push.pick_option(text, values)


def _find_customer(plan, text: str) -> dict | None:
    from bll.erp_api import match

    want = match.norm(text)
    if not want:
        return None
    pool = [c for c in [*plan.customer_candidates, *plan.all_customers] if isinstance(c, dict)]
    same = {c.get("CTNo"): c for c in pool if want in (match.norm(c.get("CTName")), match.norm(c.get("CTFName")))}
    if len(same) == 1:
        return next(iter(same.values()))
    near = {c.get("CTNo"): c for c in pool if len(want) >= 2 and want in match.norm(c.get("CTName"))}
    return next(iter(near.values())) if len(near) == 1 else None


#: 问题出在哪一头（`stuck.CAUSE_*` 同值；这里不 import stuck，免得两边互相 import）
_INPUT = "input"
_INFO = "info"
_PROGRAM = "program"


def _not_found(text: str, *, near=(), cause: str = _INPUT) -> Applied:
    """「其他」写的对不上 ERP 里任何一项：说一句，交回名字里含着写的字（或反过来）的那几项当办法（`near`，[(选项键, 名字)]）。"""
    return Applied(False, T.ERP_NOT_FOUND.format(value=_s(text)), cause=cause, fixes=list(near or ())[:MAX_NEAR])


def _contains_either(want: str, have: str) -> bool:
    return len(want) >= 2 and len(have) >= 2 and (want in have or have in want)


def _near_names(values, text: str, prefix: str = "v:") -> list:
    """名单里名字含着写的字（或写的字含着名字）的那几项：[(选项键, 名字)]，短的在前。"""
    from bll.erp_api import match

    want = match.norm(text)
    hits = [v for v in dict.fromkeys(_s(v) for v in values or ()) if v and _contains_either(want, match.norm(v))]
    hits.sort(key=lambda v: (abs(len(match.norm(v)) - len(want)), v))
    return [(f"{prefix}{v}", v) for v in hits[:MAX_NEAR]]


def _near_products(ask: ErpAsk, index: int, text: str) -> list:
    """ERP 产品清单里名字含着写的字的那几个（启用着的），外加这一行能新建就「新建产品」：[(选项键, 名字)]。"""
    from bll.erp_api import match, order_push
    from bll.widgets import erp_text

    plan = ask.plan
    want = match.product_key(text)
    hits = [p for p in plan.catalog or [] if isinstance(p, dict) and _s(p.get("Placed") or "T") != "F"
            and _contains_either(want, match.product_key(p.get("ItemName")))]
    hits.sort(key=lambda p: abs(len(match.product_key(p.get("ItemName"))) - len(want)))
    out = [(f"it:{p.get('ItemID')}", erp_text.product_text(p)) for p in hits[:MAX_NEAR]]
    line = plan.lines[index]
    if order_push.may_create_product(plan, index) and match.norm(line["product"]) not in ask.no_create:
        out.append(("newp:", T.ERP_NEW_PRODUCT.format(name=line["product"])))
    return out


def _near_customers(plan, text: str) -> list:
    """ERP 客户里名字含着写的字的那几家（全称、简称都看），外加「新建客户」：[(选项键, 名字)]。"""
    from bll.erp_api import match
    from bll.widgets import erp_text

    want = match.norm(text)
    seen, out = set(), []
    for c in [*plan.customer_candidates, *plan.all_customers]:
        if not isinstance(c, dict) or not _s(c.get("CTNo")) or c.get("CTNo") in seen:
            continue
        if _contains_either(want, match.norm(c.get("CTName"))) or _contains_either(want, match.norm(c.get("CTFName"))):
            seen.add(c.get("CTNo"))
            out.append((f"c:{c['CTNo']}", _s(c.get("CTName")) or _s(c.get("CTNo"))))
        if len(out) >= MAX_NEAR:
            break
    out.append(("new:", erp_text.new_customer("" if _same_name(plan) else _s(plan.draft.get("customer")))))
    return out


def apply(ask: ErpAsk, qid: str, key: str, text: str = "", *, conn=None) -> Applied:
    """人在这一题上点了 `key`（`flow.OTHER` = 自己写了 `text`）：照录单窗那一份改 `ask.plan`（见文件头 3）。
    读 ERP 出错不抛：`said` 说原因、`changed` 为假。在后台线程上跑（`ask.busy` 由控制器管）。"""
    from bll.erp_api.session import ErpError

    ask.touched = time.monotonic()
    kind, sub = parse_qid(qid)
    text = " ".join(_s(text).split())
    act = action_of(key)
    if act:
        return Applied(True, "", act)
    handler = _HANDLERS.get(kind)
    if handler is None:
        return Applied(False)
    try:
        got = handler(ask, sub, key, text, conn)
    except ErpError as exc:
        return Applied(False, exc.said, cause=_PROGRAM)
    except (ValueError, IndexError) as exc:
        _log.warning("录进 ERP 那一题没答上", exc_info=True)
        return Applied(False, str(exc) if _s(exc) else "", cause=_PROGRAM)
    ask.touched = time.monotonic()
    return got


def _steps(ask: ErpAsk) -> None:
    """明细的产品、工序换了之后：工艺流程、加工要求跟着重算（同录单窗 `_refresh_steps`）。"""
    from bll.erp_api import order_push

    order_push.refresh_steps(ask.session, ask.plan)


def _on_customer(ask, _sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    plan = ask.plan
    head, value = _value(key)
    if key == F.OTHER:
        customer = _find_customer(plan, text)
        if customer is None:
            return _not_found(text, near=_near_customers(plan, text))
    elif head == "c":
        customer = next((c for c in [*plan.customer_candidates, *plan.all_customers]
                         if isinstance(c, dict) and _s(c.get("CTNo")) == value), None)
        if customer is None:
            return _not_found(value, cause=_PROGRAM)
    elif head == "new":
        name = "" if _same_name(plan) else _s(plan.draft.get("customer"))
        new = order_push.begin_new_customer(ask.session, plan, name)
        for parent in (new.province, new.city):
            if _s(parent):
                order_push.region_children(ask.session, plan, parent)
        return Applied(True)
    else:
        return Applied(False)
    order_push.choose_customer(ask.session, plan, customer, conn=conn)
    _steps(ask)
    return Applied(True)


def _known_customers(ask) -> list:
    from bll.erp_api import catalog

    try:
        return catalog.customers(ask.session, max_hours=ask.plan.settings.get("catalog_hours") or 24)
    except Exception:  # noqa: BLE001 - 取不到就不替人改物流区域
        return []


def _on_new_customer_field(ask, _sub, key, text, conn, *, field_name: str, values) -> Applied:
    from bll.erp_api import masterdata, order_push

    plan = ask.plan
    new = plan.new_customer
    if new is None:
        return Applied(False)
    head, value = _value(key)
    if key == F.OTHER:
        value = text if field_name == "name" else _find_named(values, text)
        if not value:
            return _not_found(text, near=_near_names(values, text))
    elif head != "v":
        return Applied(False)
    changes = {field_name: value}
    if field_name == "province" and value != new.province:
        changes.update(city="", district="")
        changes["region"] = masterdata.region_of(value, _known_customers(ask)) or new.region   # 同录单窗：照同省客户重填
    elif field_name == "city" and value != new.city:
        changes["district"] = ""
    elif field_name == "salesman":
        changes["salesman_id"] = dict((plan.customer_options or {}).get("salesmen") or []).get(value, "")
    fresh = replace(new, **changes)
    order_push.choose_new_customer(plan, fresh)
    if field_name in ("province", "city"):
        order_push.region_children(ask.session, plan, value)
    if field_name == "salesman":
        names = {n for n, _i in plan.salesmen or []}
        if not plan.salesman or (names and plan.salesman not in names):
            order_push.set_header(plan, "salesman", value)        # 这一单的业务员写的不在 ERP 里：一并换上新客户这一位
    return Applied(True)


def _field(field_name: str, pick):
    def handler(ask, sub, key, text, conn):
        if field_name == "district" and key != F.OTHER and not _s(key).startswith("v:"):
            return Applied(False)
        got = _on_new_customer_field(ask, sub, key, text, conn, field_name=field_name, values=pick(ask))
        if got.changed and field_name == "district":
            ask.settled.add("district")
        return got
    return handler


def _on_salesman(ask, _sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    plan = ask.plan
    names = [n for n, _i in plan.salesmen or []]
    head, value = _value(key)
    if key == F.OTHER:
        value = _find_named(names, text) if names else text
        if not value:
            return _not_found(text, near=_near_names(names, text))
    elif head != "v":
        return Applied(False)
    order_push.set_header(plan, "salesman", value)
    return Applied(True)


def _on_project(ask, _sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    plan = ask.plan
    head, value = _value(key)
    projects = _projects(plan)
    if key == F.OTHER:
        hit = next((p for p in projects if _s(p.get("ProjectName")) == text), None)
        if hit is not None:
            order_push.choose_project(plan, hit, conn=conn)
        else:
            order_push.choose_new_project(plan, text)
        return Applied(True)
    if head == "p":
        hit = next((p for p in projects if _s(p.get("ProjectCode")) == value), None)
        if hit is None:
            return _not_found(value, cause=_PROGRAM)
        order_push.choose_project(plan, hit, conn=conn)
    elif head == "newp":
        wanted = _s(plan.draft.get("project_name"))
        exists = any(_s(p.get("ProjectName")) == wanted for p in projects)
        order_push.choose_new_project(plan, "" if exists else wanted)
    elif head == "none":
        order_push.choose_project(plan, None, conn=conn)
        ask.settled.add("project")
    else:
        return Applied(False)
    return Applied(True)


def _on_project_name(ask, _sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    if key != F.OTHER or not text:
        return Applied(False)
    order_push.choose_new_project(ask.plan, text)
    return Applied(True)


def _on_product(ask, sub, key, text, conn) -> Applied:
    from bll.erp_api import match, order_push

    plan = ask.plan
    index = int(sub)
    line = plan.lines[index]
    head, value = _value(key)
    if key == F.OTHER:
        want = match.product_key(text)
        hits = [p for p in plan.catalog if match.product_key(p.get("ItemName")) == want
                and _s(p.get("Placed") or "T") != "F"]
        if len(hits) != 1:
            return _not_found(text, near=_near_products(ask, index, text), cause=_INPUT)
        order_push.choose_product(plan, index, hits[0], conn=conn)
    elif head == "it":
        item = next((c for c in [*(line.get("candidates") or []), *plan.catalog]
                     if isinstance(c, dict) and _s(c.get("ItemID")) == value), None)
        if item is None:
            return _not_found(value, cause=_PROGRAM)
        order_push.choose_product(plan, index, item, conn=conn)
    elif head == "newp":
        return _start_new_product(ask, index, conn)
    else:
        return Applied(False)
    _steps(ask)
    return Applied(True)


def _start_new_product(ask, index: int, conn) -> Applied:
    """点了「新建产品」：照 ERP 现成的层拼一份；每一层都找到了、拼出来的名字就是合同上那一个就直接用（同录单窗），
    不然这一种逐层问（`layer_wait`）。拼不成说为什么。"""
    from bll.erp_api import match, order_push
    from bll.widgets import erp_text

    plan = ask.plan
    line = plan.lines[index]
    norm = match.norm(line["product"])
    draft = order_push.plan_new_product(ask.session, plan, index)
    ready = order_push.can_create_product(plan, index)
    if ready is not None and not ready.created \
            and match.product_key(ready.form.get("itemname")) == match.product_key(line["product"]):
        if order_push.choose_new_product(plan, index, session=ask.session, picks=dict(draft.picks), conn=conn):
            _steps(ask)
            return Applied(True)
    if draft.problems and not draft.missing:
        # 毛病不出在哪一层没找到（拆不开、ERP 里没有结构一样能照着拼的、胶深 ERP 里没有这一档）：逐层挑也挑不好，
        # 当场说、不再摆「新建产品」（2026-12-13：原先照样逐层问一遍，挑完了才说建不成，又回到这一题，一圈一圈转）
        return _new_failed(ask, norm, line["product"], draft.problems[0])
    ask.picks[norm] = {k: v for k, v in dict(draft.picks).items()}
    ask.layer_done[norm] = set()
    if ready is not None and not ready.created:
        ask.confirm_new.add(norm)                   # 每一层都对上了、拼出来的名字和合同上不一样：摆出来人看过再建
    else:
        ask.layer_wait.add(norm)
    return Applied(True)


def _new_failed(ask: ErpAsk, norm: str, product: str, why: str, *, back: tuple = ()) -> Applied:
    """新建产品没建成：记下（那一题不再摆「新建产品」、题目下面那一行写着为什么），说原因，给几样还能点的。"""
    from bll.widgets import erp_text

    ask.no_create[norm] = _s(why)
    ask.layer_wait.discard(norm)
    ask.confirm_new.discard(norm)
    return Applied(back != (), erp_text.product_not_made(product, why), cause=_INFO, back=back)


def _on_new_confirm(ask, sub, key, text, conn) -> Applied:
    """「照 ERP 的规矩拼成了〈名字〉」那一题点了「新建产品」：照挑好的那几层新建（同录单窗那一窗点「新建」）。"""
    from bll.erp_api import match, order_push

    head, _value_ = _value(key)
    if head != "mk":
        return Applied(False)
    plan = ask.plan
    index = int(sub)
    line = plan.lines[index]
    norm = match.norm(line["product"])
    picks = dict(ask.picks.get(norm) or {})
    made = order_push.choose_new_product(plan, index, session=ask.session, picks=picks or None, conn=conn)
    ask.confirm_new.discard(norm)
    if not made:
        draft = plan.product_drafts.get(norm)
        why = draft.problems[0] if draft is not None and draft.problems else ""
        return _new_failed(ask, norm, line["product"], why, back=("product", str(index)))
    _steps(ask)
    return Applied(True)


def _on_layer(ask, sub, key, text, conn) -> Applied:
    from bll.erp_api import match, order_push

    plan = ask.plan
    index, _, layer = _s(sub).partition("-")
    index, layer = int(index), int(layer)
    line = plan.lines[index]
    norm = match.norm(line["product"])
    choices = order_push.layer_choices(plan, index)
    if not 0 <= layer < len(choices):
        return Applied(False)
    head, value = _value(key)
    picks = ask.picks.setdefault(norm, {})
    if key == F.OTHER:
        value = _find_named(choices[layer]["options"], text)
        if not value:
            return _not_found(text, near=_near_names(choices[layer]["options"], text, "ly:"), cause=_INPUT)
        picks[layer] = value
    elif head == "ly":
        picks[layer] = value
    elif head == "lynew":
        if choices[layer]["spec"] is None:
            # 「新建这一层」要照 ERP 字典一格一格挑（录单窗那一窗才挑得了）：这里挑不了，不当答了（原先照样算这一层答过，
            # 挑完别的层才说建不成）
            return Applied(False, T.ERP_LAYER_NEEDS_WINDOW, cause=_INFO)
        picks[layer] = choices[layer]["spec"]
    else:
        return Applied(False)
    ask.layer_done.setdefault(norm, set()).add(layer)
    pending = [n for n, c in enumerate(choices)
               if n not in ask.layer_done[norm] and (not c["pick"] or c["new"])]
    if pending:
        return Applied(True)
    made = order_push.choose_new_product(plan, index, session=ask.session, picks=dict(picks), conn=conn)
    ask.layer_wait.discard(norm)
    if not made:
        # 挑完了还是建不成：记下、回到产品那一题（不再摆「新建产品」，题目下面写着为什么）——原先回去照样摆「新建产品」，
        # 点了又是逐层那几题、又建不成（2026-12-13 用户报的「轮回」）
        draft = plan.product_drafts.get(norm)
        why = draft.problems[0] if draft is not None and draft.problems else ""
        return _new_failed(ask, norm, line["product"], why, back=("product", str(index)))
    _steps(ask)
    return Applied(True)


def _on_price(ask, sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    if key != F.OTHER:
        return Applied(False)
    why = order_push.set_price(ask.plan, int(sub), text)
    return Applied(not why, why)


def _on_contract(ask, _sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    plan = ask.plan
    head, value = _value(key)
    if head == "ctnew":
        changed = order_push.choose_contract(plan, None)
    elif head == "ct":
        choice = next((c for c in plan.contract_candidates if c.djno == value), None)
        if choice is None:
            return _not_found(value, cause=_PROGRAM)
        choice = order_push.load_contract(ask.session, plan, choice)
        changed = order_push.choose_contract(plan, choice)
    else:
        return Applied(False)
    if changed:
        _steps(ask)
    return Applied(True)


def _on_contract_line(ask, sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    plan = ask.plan
    head, value = _value(key)
    if head == "ctnew":
        order_push.choose_contract(plan, None)
        return Applied(True)
    if head != "lid" or plan.contract is None:
        return Applied(False)
    lid = next((cl.get("LID") for cl in plan.contract.lines if _s(cl.get("LID")) == value), None)
    if lid is None:
        return _not_found(value, cause=_PROGRAM)
    if order_push.choose_contract_line(plan, int(sub), lid):
        _steps(ask)
    return Applied(True)


def _number(text: str) -> bool:
    from bll.numfmt import parse_num

    return parse_num(text) is not None


def _on_new_line(which: str):
    def handler(ask, sub, key, text, conn) -> Applied:
        from bll.erp_api import order_push

        if key != F.OTHER or not text:
            return Applied(False)
        if not _number(text):
            return Applied(False, T.ERP_NOT_NUMBER.format(value=text))
        order_push.set_new_contract_line(ask.plan, int(sub), **{which: text})
        return Applied(True)
    return handler


def _on_pack(ask, _sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    plan = ask.plan
    head, value = _value(key)
    if key == F.OTHER:
        hit = order_push.pick_option(text, plan.pack_options)
        if hit:
            order_push.set_header(plan, "pack_type", hit)
            return Applied(True)
        why = order_push.choose_new_entry(plan, "pack", text, session=ask.session)
        return Applied(not why, why)
    if head == "v":
        order_push.set_header(plan, "pack_type", value)
        return Applied(True)
    if head == "new":
        why = order_push.choose_new_entry(plan, "pack", plan.pack_text, session=ask.session)
        return Applied(not why, why)
    return Applied(False)


def _on_tran(ask, _sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    plan = ask.plan
    head, value = _value(key)
    if key == F.OTHER:
        value = order_push.pick_option(text, plan.fh_options)
        if not value:
            why = order_push.choose_new_entry(plan, "tran", text, session=ask.session)
            if why:
                return Applied(False, why)
            ask.settled.add("tran")
            return Applied(True)
    elif head != "v":
        return Applied(False)
    order_push.set_header(plan, "fh_type", value)
    ask.settled.add("tran")
    return Applied(True)


def _on_delivery(ask, _sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    if key != F.OTHER or not text:
        return Applied(False)
    order_push.set_header(ask.plan, "delivery_date", text)
    if not ask.plan.delivery_date:
        return Applied(False, T.ERP_NOT_DATE.format(value=text))
    return Applied(True)


def _on_address(ask, _sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    if key != F.OTHER or not text:
        return Applied(False)
    order_push.set_header(ask.plan, "dly_addr", text)
    ask.settled.add("address")
    return Applied(True)


def _on_fee(ask, sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    head, value = _value(key)
    if head != "fe":
        return Applied(False)
    index = int(sub)
    if value not in dict(ask.plan.fees[index].options):
        return _not_found(value, cause=_PROGRAM)
    order_push.choose_fee(ask.plan, index, value)
    _steps(ask)
    return Applied(True)


def _on_fee_qty(ask, sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    if key != F.OTHER:
        return Applied(False)
    why = order_push.set_fee_qty(ask.plan, int(sub), text)
    return Applied(not why, why)


def _on_process(ask, sub, key, text, conn) -> Applied:
    from bll.erp_api import order_push

    head, value = _value(key)
    if head != "pr":
        return Applied(False)
    index = int(sub)
    if value not in dict(ask.plan.processes[index].options):
        return _not_found(value, cause=_PROGRAM)
    order_push.choose_process(ask.plan, index, value)
    _steps(ask)
    return Applied(True)


def _opts(name: str):
    return lambda ask: (ask.plan.customer_options or {}).get(name) or []


_HANDLERS = {
    "customer": _on_customer,
    "new_name": _field("name", lambda ask: []),
    "fcat": _field("fcat", _opts("fcats")),
    "province": _field("province", _opts("provinces")),
    "city": _field("city", lambda ask: ask.plan.region_kids.get(_s(getattr(ask.plan.new_customer, "province", ""))) or []),
    "district": _field("district", lambda ask: ask.plan.region_kids.get(_s(getattr(ask.plan.new_customer, "city", ""))) or []),
    "region": _field("region", _opts("regions")),
    "new_salesman": _field("salesman", lambda ask: [n for n, _i in (ask.plan.customer_options or {}).get("salesmen") or []]),
    "salesman": _on_salesman,
    "project": _on_project,
    "project_name": _on_project_name,
    "product": _on_product,
    "layer": _on_layer,
    "newconf": _on_new_confirm,
    "price": _on_price,
    "contract": _on_contract,
    "contract_line": _on_contract_line,
    "commission": _on_new_line("commission"),
    "rebate": _on_new_line("rebate"),
    "pack": _on_pack,
    "tran": _on_tran,
    "delivery": _on_delivery,
    "address": _on_address,
    "fee": _on_fee,
    "fee_qty": _on_fee_qty,
    "process": _on_process,
}
