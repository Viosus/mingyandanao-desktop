"""订单助手：挂在项目里的一批（2026-12-14）。

用户 2026-12-14（看了正奇那几批在订单助手里的样子之后）：「按照A改，助手需要能帮助用户在项目的时间线里新加子项目并且
进行文件加工。」文件加工那一步用户挑了三样：加工图转本厂格式、提料单转本厂订单、加工图另出对外格式。

A 是同一轮里摆给用户的那一种：挂进项目的批次文件夹，框架合同定了的那几样（价格、交货、包装、运输、磨边……）不算缺，
三十一项清单一项都不问；下单日期、项目名称照项目；步骤换成 核这一批 → 定待定事项 → 文件加工 → 记发货 → 对账，
没有出合同、没有录 ERP（框架合同下面一批一批发，按月对账）。原先那一路问出来的是「要向客户要的 11 项」「项目名称按哪一种」
「膜系默认单银」——合同里都定了，问了是添乱。

- `load(conn, 单)`：读这一批（`bll/projects/ledger.build` 把整个项目算一遍再挑这一批：重发要跨批并）→ `BatchFacts`；
  后台线程上调（控制器 `_load_batch`），界面线程上不连库。不在任何项目里回 None（照原先那一路问）。
- `processing(files, ...)`：这个文件夹里有哪几份加工图、各画过对内 / 对外没有，有没有提料单、存没存过本厂订单、
  合同预览此刻是不是填好的那一份本厂订单（资源页手里现成的文件行与预览，不连库）。
- `build(...)`：拼成一张卡（`card.Card`，阶段条换成五格）；`questions(bf, proc, state)`：五步各几题、最后一题
  「在项目里新建一批」；一次问一题、跳过、「其他」都走 `flow` 那一套（`flow.view` / `skip` / `mark_done`）。
- `answer_plan(q, key, text)`：人点了哪一个 → 怎么办。改一批、改几行、出对账单走 `bll/ai/project_tools` 的
  `apply_batch` / `apply_lines` / `statement_file`（与明言AI 的「改一批」「改一批的行」「出对账单」同一份判据；
  人点的那一下就是确认，铁律 2）；画图、填订单、存进本单、新建一批、打开项目交给资源页现成的那几条路
  （控制器 `_project_answer`）。

判据不另写一份：待定事项照 `pricing.BatchPrice` 那几类（`P_*`），发货照 `ledger.delivered`，出过对账单照
`store.issued_months`，能不能新建一批照 `timeline.can_add`，画过没有照产物名里的 `redraw.DRAWN_MARK / OUT_MARK`。
零 Qt；界面上的字只在 `text.py`。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from bll.order_assist import flow
from bll.order_assist import text as T

#: 卡的阶段（`card.Card.stage`）
STAGE = "project"

#: 五步（键, 名字）：与阶段条 `text.PROJECT_STEPS` 一一对应；最后那一题（新建一批）不在阶段条上
STEP_CHECK = "p_check"
STEP_PENDING = "p_pending"
STEP_FILES = "p_files"
STEP_DELIVER = "p_deliver"
STEP_STATEMENT = "p_statement"
STEP_NEW = "p_new"
STEPS = ((STEP_CHECK, T.PROJECT_STEPS[0]), (STEP_PENDING, T.PROJECT_STEPS[1]), (STEP_FILES, T.PROJECT_STEPS[2]),
         (STEP_DELIVER, T.PROJECT_STEPS[3]), (STEP_STATEMENT, T.PROJECT_STEPS[4]), (STEP_NEW, T.P_NEW))
_BAR = [s for s, _n in STEPS[:len(T.PROJECT_STEPS)]]

#: 选项做什么
DO_CHECKED = "p_checked"        # 这一批核过了（记进这个对话的状态，这一批的数变了再问）
DO_OPEN = "p_open"              # 打开项目（资源页 `enter_project`）
DO_BATCH = "p_batch"            # 改一批（`project_tools.apply_batch`：收不收钱、下单日期、备料、记发货）
DO_LINES = "p_lines"            # 改几行（`project_tools.apply_lines`：按哪个规格算、不算钱）
DO_DRAW = "p_draw"              # 对内 / 对外绘图（资源页「自动制图」那一条，`RedrawFolder.start`）
DO_ORDER_FILL = "p_order_fill"  # 提料单转本厂订单（合同预览换到「订单」那一种再填）
DO_ORDER_SAVE = "p_order_save"  # 存进本单（合同预览那颗「存进本单」）
DO_STATEMENT = "p_statement"    # 出某个月的对账单（`project_tools.statement_file`）
DO_NEW = "p_new"                # 在项目里新建一批（资源页 `add_project_batch`，时间线最后那张「+」）
DO_BAD = "p_bad"                # 「其他」写的对不上（只说一句、不写）

#: 写库那几种（控制器放到后台去做）
WRITES = (DO_BATCH, DO_LINES, DO_STATEMENT)

#: 一题标题里最多摆几个玻璃编号
NOS_SHOWN = 4
#: 合同预览「订单」那一种版式的键（`doc_preview.LAYOUTS`）
ORDER_LAYOUT = "order"
_CAD = (".dwg", ".dxf")


@dataclass
class LineGroup:
    """这一批里要人定的几行（同一类、同一样几个候选的归一组）。"""

    kind: str                   # pricing.P_MANY / P_SPEC / P_SPARE
    keys: tuple = ()            # 行键（交给 `apply_lines`）
    nos: tuple = ()             # 玻璃编号（摆在题上）
    config: str = ""            # 第一行的配置原样
    candidates: tuple = ()      # 对上台账里的哪几个规格（要挑规格时）


@dataclass
class BatchFacts:
    """这一批此刻的样子（`load` 读的，后台线程上）。数都是 `bll/projects` 算好的；给人看的字已经写好。"""

    order_id: int
    project: str = ""           # 项目编号
    project_name: str = ""
    customer: str = ""
    label: str = ""             # 这一批叫什么（提料单编号 / 文件夹名）
    order_date: str = ""        # YYYY-MM-DD；空 = 读不出
    date_from: str = ""         # 包名 / 人填 / 导入
    category: str = ""          # 常规 / 补单 / 送检
    charge: str = ""            # 收 / 不收 / 待定
    lines: int = 0
    area: str = ""
    amount: str = ""            # 给人看的那一句（看不了价是空，收不收钱没定照说）
    versions: str = ""          # 取的台账第几版
    groups: tuple = ()          # LineGroup：要人定的那几组行
    checks: tuple = ()          # 只看的（问题、程序办了的事、算不出的行）
    undelivered: int = 0        # 还有几行没记发货
    delivered: tuple = ()       # 记过发货的日子（先后排好）
    months: tuple = ()          # 这一批发货的月份
    issued: tuple = ()          # 这个项目出过对账单的月份
    money: bool = False         # 这个人看得了价（出对账单要）
    can_add: bool = False       # 能在项目里新建一批（`timeline.can_add`）
    why: str = ""               # 没读出来的原因


@dataclass
class Drawing:
    file_id: int
    name: str
    made: tuple = ()            # 照它画过的：in / out


@dataclass
class Processing:
    """这个文件夹的文件加工到了哪儿（资源页手里现成的文件行与预览，不连库）。"""

    drawings: tuple = ()        # Drawing
    can_in: bool = False        # 画得了对内（配了对内标准、岗位用得了自动制图）
    can_out: bool = False       # 画得了对外（配了对外标准）
    takeoff: bool = False       # 文件夹里有玻璃提料单
    order_title: str = ""       # 「订单」那一种版式叫什么；空 = 转不了（停用了、看不了价、用不了预览）
    order_saved: bool = False   # 文件夹里已经存过一份本厂订单
    order_ready: bool = False   # 合同预览此刻摆着填好的那一份本厂订单（能存）
    order_name: str = ""        # 存进去叫什么
    order_draft: str = ""       # 填订单那一件：queued / running / failed / ready
    order_why: str = ""


def _digest(*parts) -> str:
    text = "\x1f".join(str(p or "") for p in parts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


def _clean(text) -> str:
    return " ".join(str(text or "").split())


def _money(value) -> str:
    from bll.numfmt import fmt_num
    from bll.projects.pricing import money

    return T.NOT_PROVIDED if value is None else f"{fmt_num(money(value), 2)} 元"


def _nos(nos) -> str:
    nos = [str(n) for n in nos or () if str(n or "").strip()]
    shown = "、".join(nos[:NOS_SHOWN])
    return f"{shown} 等 {len(nos)} 行" if len(nos) > NOS_SHOWN else shown


# ---------------------------------------------------------------- 读这一批（后台线程上）


def _amount(bp, money: bool) -> str:
    if bp.charge == "待定":
        return T.P_AMOUNT_PENDING
    if bp.charge == "不收":
        return T.P_NO_CHARGE
    if not money:
        return ""
    if bp.amount is None:
        return T.P_AMOUNT_PART.format(amount=_money(bp.partial_amount))
    return T.P_AMOUNT.format(amount=_money(bp.amount))


def _groups(bp) -> tuple[list[LineGroup], list[str]]:
    """要人定的几组行 + 只看的几句（算不出单价、没读出面积、附加计费算不出：卡上改不了，摆着给人看）。"""
    from bll.projects import pricing as pr

    groups: dict[tuple, LineGroup] = {}
    seen_only: dict[str, list[str]] = {}
    for ln in bp.counted_lines():
        no = ln.glass_no or str(ln.seq or "")
        for kind in ln.pending:
            if kind == pr.P_MANY:
                gk = (kind, tuple(ln.candidates))
            elif kind == pr.P_SPEC:
                gk = (kind, ln.sig_said or ln.config)
            elif kind == pr.P_SPARE:
                gk = (kind,)
            elif kind == pr.P_DATE:
                continue                    # 整批的下单日期那一题问
            else:
                seen_only.setdefault(kind, []).append(no)
                continue
            g = groups.get(gk)
            if g is None:
                g = groups[gk] = LineGroup(kind=kind, config=ln.config.replace("\n", " ")[:60],
                                           candidates=tuple(ln.candidates) if kind == pr.P_MANY else ())
            g.keys += (ln.key,)
            g.nos += (no,)
    checks = [f"{kind}：{_nos(nos)}" for kind, nos in seen_only.items()]
    return list(groups.values()), checks


def load(conn, order_id: int) -> BatchFacts | None:
    """读这一批。不在任何项目里回 None；项目读不出、这个人看不到这一批回带着原因的那一份。"""
    from bll.ai.tools import price_allowed
    from bll.numfmt import fmt_num
    from bll.projects import ledger, store, timeline

    oid = int(order_id)
    state, _old = store.batch_of(conn, oid)
    if state is None:
        return None
    bf = BatchFacts(order_id=oid, project=state.project, can_add=timeline.can_add())
    view, why = ledger.build(conn, state.project)
    if view is None:
        bf.why = why or T.NOT_PROVIDED
        return bf
    bf.project_name = str(view.project.name or "")
    bf.customer = str(view.project.customer or "")
    bp = view.batch_of(oid)
    if bp is None:
        bf.why = "这个账号看不到这一批。"
        return bf
    b = bp.batch
    bf.label = str(b.label or "")
    bf.order_date = b.order_date.isoformat() if b.order_date else ""
    bf.date_from = str(b.date_from or "")
    bf.category = str(bp.category or "")
    bf.charge = str(bp.charge or "")
    counted = bp.counted_lines()
    bf.lines = len(counted)
    bf.area = fmt_num(bp.area, 2) or "0"
    bf.money = not price_allowed()
    bf.amount = _amount(bp, bf.money)
    bf.versions = "、".join(sorted({ln.version for ln in counted if ln.version}))
    groups, checks = _groups(bp)
    bf.groups = tuple(groups)
    checks += [str(x) for x in b.problems] + [str(x) for x in bp.problems if str(x) not in b.problems]
    checks += [str(x) for x in b.notes]
    if b.pdf_only and not b.takeoffs and not b.merged_out:
        checks.append(f"玻璃提料单只有 PDF 版，没读明细：{'、'.join(b.pdf_only[:3])}")
    checks += [str(c) for c in view.conflicts if bf.label and bf.label in str(c)]
    bf.checks = tuple(dict.fromkeys(c for c in checks if c))
    when = ledger.delivered(bp)
    days = sorted({d for d, _ln in when if d is not None})
    bf.undelivered = sum(1 for d, _ln in when if d is None)
    bf.delivered = tuple(d.isoformat() for d in days)
    bf.months = tuple(sorted({d.strftime("%Y-%m") for d in days}))
    bf.issued = tuple(sorted(store.issued_months(conn, state.project)))
    return bf


# ---------------------------------------------------------------- 文件加工到了哪儿（不连库）


def processing(files, *, can_in: bool = False, can_out: bool = False, order_title: str = "", facts=None) -> Processing:
    """这个文件夹的文件加工到了哪儿。`files` = 资源页那一份文件行（还没读出来给 None）；`facts` = `stage.FolderFacts`
    （合同预览此刻摆的是哪一种、填好没有）。加工图：CAD（DWG / DXF）有就只认 CAD，没有才认 PDF 的加工图；
    名字里带「_转绘_」「_对外_」的是画出来的产物、不算加工图。内容一样的几份（项目包里每个子目录各放一份同一张图）
    只问一次；同名不同内容的照 `redraw_detect.source_name` 接上一级目录分开（产物也照它起名，两头同一份）。"""
    from bll.formats import redraw
    from bll.formats.redraw_detect import name_of as _name, source_name
    from bll.order_assist import stage as st

    rows = [f for f in (files or ()) if isinstance(f, dict) and f.get("id") is not None]
    names = [_name(f) for f in rows]

    def product(name: str) -> bool:
        return redraw.DRAWN_MARK in name or redraw.OUT_MARK in name

    def made_of(stems) -> tuple:
        got = []
        for which, mark in (("in", redraw.DRAWN_MARK), ("out", redraw.OUT_MARK)):
            if any(n.startswith(s + mark) for s in stems for n in names):
                got.append(which)
        return tuple(got)

    cad = [f for f in rows if Path(_name(f)).suffix.lower() in _CAD and not product(_name(f))]
    pdf = [f for f in rows if str(f.get("doc_kind") or "") == "drawing" and Path(_name(f)).suffix.lower() == ".pdf"
           and not product(_name(f))]
    same: dict = {}                     # 内容指纹 -> 这一张图的几份（没有指纹的各算一张）
    for f in (cad or pdf):
        same.setdefault(str(f.get("sha256") or "").strip() or f"id:{f['id']}", []).append(f)
    drawings = tuple(Drawing(file_id=int(group[0]["id"]), name=source_name(group[0], rows),
                             made=made_of({Path(source_name(g, rows)).stem for g in group}))
                     for group in same.values())
    proc = Processing(drawings=drawings, can_in=bool(can_in), can_out=bool(can_out),
                      takeoff=any(str(f.get("doc_kind") or "") == "glass_takeoff" for f in rows),
                      order_title=str(order_title or ""))
    if proc.order_title:
        mark = f"_{proc.order_title}"
        proc.order_saved = any(str(f.get("doc_kind") or "") in ("converted", "export") and mark in Path(_name(f)).stem
                               for f in rows)
    if facts is not None and getattr(facts, "preview_layout", "") == ORDER_LAYOUT:
        proc.order_ready = bool(getattr(facts, "preview_ready", False))
        proc.order_name = str(getattr(facts, "final_name", "") or "")
        proc.order_draft = st.DRAFT_READY if proc.order_ready else str(getattr(facts, "draft", "") or "")
        proc.order_why = str(getattr(facts, "draft_why", "") or "")
    return proc


# ---------------------------------------------------------------- 拼卡、排题


def summary(bf: BatchFacts) -> str:
    """这一批此刻的样子（数据）：几行几平方 · 金额 · 台账第几版 · 下单日期（从哪来）· 类别。"""
    bits = [T.P_LINES.format(lines=bf.lines, area=bf.area or "0")]
    if bf.amount:
        bits.append(bf.amount)
    if bf.versions:
        bits.append(T.P_VERSIONS.format(versions=bf.versions))
    if bf.order_date:
        bits.append(T.P_ORDER_DATE_FROM.format(date=bf.order_date, source=bf.date_from) if bf.date_from
                    else T.P_ORDER_DATE.format(date=bf.order_date))
    else:
        bits.append(T.P_NO_DATE)
    if bf.category and bf.category != "常规":
        bits.append(bf.category)
    return " · ".join(bits)


def _opt(key: str, label: str, do: str, args: dict | None = None, note: str = "") -> flow.Option:
    value = json.dumps(args, ensure_ascii=False, sort_keys=True) if args is not None else ""
    return flow.Option(key=key, label=label, note=note, do=do, value=value)


def _check_question(bf: BatchFacts) -> flow.Question:
    head = summary(bf)
    return flow.Question(qid=f"{STEP_CHECK}:{_digest(head, *bf.checks)}", step=STEP_CHECK, title=T.Q_P_CHECK,
                         head=head, item_key="check", item_label=T.PROJECT_STEPS[0],
                         options=[_opt("checked", T.P_CHECKED, DO_CHECKED),
                                  _opt("open", T.P_OPEN_PROJECT, DO_OPEN, {"project": bf.project})])


def _pending_questions(bf: BatchFacts) -> list[flow.Question]:
    from bll.projects import pricing as pr

    oid = bf.order_id
    out: list[flow.Question] = []
    if bf.charge == "待定":
        out.append(flow.Question(
            qid=f"{STEP_PENDING}:charge:{_digest(bf.category)}", step=STEP_PENDING,
            title=T.Q_P_CHARGE.format(category=bf.category), head=bf.label, item_key="charge", item_label="收不收钱",
            options=[_opt("yes", T.P_CHARGE_YES, DO_BATCH, {"order_id": oid, "charge": "收"}),
                     _opt("no", T.P_CHARGE_NO, DO_BATCH, {"order_id": oid, "charge": "不收"})]))
    if not bf.order_date:
        out.append(flow.Question(
            qid=f"{STEP_PENDING}:date", step=STEP_PENDING, title=T.Q_P_DATE, head=T.P_NO_DATE,
            item_key="order_date", item_label="下单日期", item_kind="date", other=True,
            data={"order_id": oid, "field": "order_date"}))
    for g in bf.groups:
        sig = _digest(*g.keys, *g.candidates)
        if g.kind == pr.P_SPARE:
            out.append(flow.Question(
                qid=f"{STEP_PENDING}:spare:{sig}", step=STEP_PENDING, title=T.Q_P_SPARE.format(nos=_nos(g.nos)),
                head=g.config, item_key=f"spare:{sig}", item_label="备料算不算钱",
                options=[_opt("yes", T.P_SPARE_YES, DO_BATCH, {"order_id": oid, "bill_spare": True}),
                         _opt("no", T.P_SPARE_NO, DO_BATCH, {"order_id": oid, "bill_spare": False})]))
            continue
        lines = {"order_id": oid, "glass_nos": list(g.keys)}
        title = (T.Q_P_SPEC_MANY if g.kind == pr.P_MANY else T.Q_P_SPEC_NONE).format(nos=_nos(g.nos))
        opts = [_opt(f"s{i}", c, DO_LINES, {**lines, "spec": c}) for i, c in enumerate(g.candidates)]
        opts.append(_opt("skip", T.P_SKIP_LINES, DO_LINES, {**lines, "skip": True}))
        out.append(flow.Question(
            qid=f"{STEP_PENDING}:spec:{sig}", step=STEP_PENDING, title=title, head=g.config,
            item_key=f"spec:{sig}", item_label="规格", item_kind="spec", options=opts, other=True, data=lines))
    return out


def _file_questions(bf: BatchFacts, proc: Processing) -> list[flow.Question]:
    from bll.order_assist import stage as st

    out: list[flow.Question] = []
    names = {"in": T.P_DRAW_IN, "out": T.P_DRAW_OUT}
    for d in proc.drawings:
        wants = [w for w, ok in (("in", proc.can_in), ("out", proc.can_out)) if ok and w not in d.made]
        if not wants:
            continue
        head = T.P_DRAW_DONE.format(names="、".join(names[w] for w in d.made)) if d.made else ""
        out.append(flow.Question(
            qid=f"{STEP_FILES}:draw:{d.file_id}:{_digest(*d.made)}", step=STEP_FILES,
            title=T.Q_P_DRAW.format(name=d.name), head=head, data={"name": d.name},
            options=[_opt(w, names[w], DO_DRAW, {"file_id": d.file_id, "which": w}) for w in wants]))
    if proc.order_title and proc.takeoff and not proc.order_saved:
        if proc.order_ready:
            name = proc.order_name or proc.order_title
            out.append(flow.Question(
                qid=f"{STEP_FILES}:order_save:{_digest(name)}", step=STEP_FILES,
                title=T.Q_P_ORDER_SAVE.format(name=name),
                options=[_opt("save", T.P_ORDER_SAVE, DO_ORDER_SAVE), _opt("refill", T.P_ORDER_REFILL, DO_ORDER_FILL)]))
        else:
            head = ""
            if proc.order_draft in (st.DRAFT_QUEUED, st.DRAFT_RUNNING):
                head = T.P_FILLING
            elif proc.order_draft == st.DRAFT_FAILED:
                head = T.P_FILL_FAILED.format(why=proc.order_why or T.NOT_PROVIDED)
            out.append(flow.Question(
                qid=f"{STEP_FILES}:order:{_digest(proc.order_draft, proc.order_why)}", step=STEP_FILES,
                title=T.Q_P_ORDER, head=head, options=[_opt("fill", T.P_ORDER_FILL, DO_ORDER_FILL)]))
    return out


def _deliver_questions(bf: BatchFacts) -> list[flow.Question]:
    from bll import clock

    if not bf.lines or not bf.undelivered:
        return []
    head = T.P_LEFT.format(n=bf.undelivered)
    if bf.delivered:
        head += " · " + T.P_DELIVERED.format(days="、".join(bf.delivered))
    return [flow.Question(
        qid=f"{STEP_DELIVER}:{_digest(bf.undelivered, *bf.delivered)}", step=STEP_DELIVER, title=T.Q_P_DELIVER,
        head=head, item_key="delivered_on", item_label="发货", item_kind="date", other=True,
        data={"order_id": bf.order_id, "field": "delivered_on"},
        options=[_opt("today", T.P_DELIVER_TODAY, DO_BATCH,
                      {"order_id": bf.order_id, "delivered_on": clock.today_str()})])]


def _statement_questions(bf: BatchFacts) -> list[flow.Question]:
    if not bf.money:
        return []
    return [flow.Question(qid=f"{STEP_STATEMENT}:{m}", step=STEP_STATEMENT, title=T.Q_P_STATEMENT.format(month=m),
                          options=[_opt("statement", T.P_STATEMENT, DO_STATEMENT,
                                        {"project": bf.project, "month": m})])
            for m in bf.months if m not in bf.issued]


def questions(bf: BatchFacts | None, proc: Processing | None = None, state: dict | None = None) -> list[flow.Question]:
    """这一批眼下要问的全部题（按五步先后；最后一题「在项目里新建一批」）。还在读、没读出来回空表；
    做过的（`state["done"]`，「核过了」）不交，跳过的照交（`flow.view` 里不摆）。"""
    if bf is None or bf.why:
        return []
    proc = proc or Processing()
    out = [_check_question(bf)]
    out += _pending_questions(bf)
    out += _file_questions(bf, proc)
    out += _deliver_questions(bf)
    out += _statement_questions(bf)
    if bf.can_add and bf.project:
        out.append(flow.Question(qid=f"{STEP_NEW}:{bf.project}", step=STEP_NEW,
                                 title=T.Q_P_NEW.format(project=bf.project_name or bf.project),
                                 options=[_opt("new", T.P_NEW, DO_NEW, {"project": bf.project})]))
    done = (state or {}).get("done")
    done = done if isinstance(done, dict) else {}
    return [q for q in out if q.qid not in done]


def step_index(qs) -> int:
    """阶段条上亮第几格：眼前第一题在哪一步；只剩「新建一批」或一题都没有 = 五格都做了。"""
    for q in qs or ():
        if q.step in _BAR:
            return _BAR.index(q.step)
    return len(_BAR)


def build(bf: BatchFacts | None, *, order_id: int, project: str, head: str = "", proc: Processing | None = None):
    """一张项目批次的卡（`card.Card`）：还在读摆「正在读这一批」，没读出来照说原因。"""
    from bll.order_assist import card as card_mod
    from bll.order_assist import stage as st

    card = card_mod.Card(order_id=int(order_id), head=head or T.NOT_PROVIDED, stage=STAGE,
                         steps=T.PROJECT_STEPS, project=str(project or ""))
    if bf is None:
        card.stage = st.READING
        card.state_line = T.P_LOADING
        return card
    if bf.why:
        card.state_line = T.P_LOAD_FAILED.format(why=bf.why.rstrip("。"))
        return card
    card.head = " · ".join(x for x in (bf.customer, bf.project_name, bf.label) if x) or card.head
    card.state_line = summary(bf)
    card.checks = list(bf.checks)
    qs = questions(bf, proc)
    card.step = step_index(qs)
    card.attention = any(q.step in (STEP_PENDING, STEP_FILES) for q in qs)
    return card


# ---------------------------------------------------------------- 人点了哪一个


def _args(opt) -> dict:
    try:
        got = json.loads(opt.value) if opt.value else {}
    except ValueError:
        got = {}
    return got if isinstance(got, dict) else {}


def answer_plan(q: flow.Question | None, key: str, text: str = "") -> dict | None:
    """人在这一题上点了哪一个 → {"do", "args", "shown"}（`DO_BAD` 带 "said"）。点的不是这一题的、「其他」没写字回 None。
    「其他」：日子那几题（下单日期、发货）读成 YYYY-MM-DD 交 `apply_batch`；规格那几题照写的规格键交 `apply_lines`
    （台账里有没有由它核，没有照实说）。"""
    if q is None:
        return None
    if key == flow.OTHER:
        text = _clean(text)
        if not text or not q.other:
            return None
        if q.item_kind == "date":
            from bll import dates

            day = dates.parse(text)
            if day is None:
                return {"do": DO_BAD, "said": T.P_NOT_DATE.format(value=text), "shown": text}
            field = str(q.data.get("field") or "order_date")
            return {"do": DO_BATCH, "args": {"order_id": q.data.get("order_id"), field: day.isoformat()},
                    "shown": day.isoformat()}
        if q.item_kind == "spec":
            return {"do": DO_LINES, "args": {**q.data, "spec": text}, "shown": text}
        return None
    opt = q.option(key)
    if opt is None:
        return None
    shown = opt.label
    if opt.do == DO_DRAW and q.data.get("name"):
        shown = f"{opt.label}「{q.data['name']}」"
    return {"do": opt.do, "args": _args(opt), "shown": shown}


def env_part(bf: BatchFacts | None) -> dict:
    """给环境快照的那一份（只交名字与给人看的那几句，不交逐行）。"""
    if bf is None or bf.why:
        return {}
    return {"project": bf.project, "project_name": bf.project_name, "batch": bf.label, "summary": summary(bf),
            "pending": [f"{g.kind}：{_nos(g.nos)}" for g in bf.groups]
            + ([T.P_AMOUNT_PENDING] if bf.charge == "待定" else []) + ([T.P_NO_DATE] if not bf.order_date else []),
            "undelivered": bf.undelivered, "months": list(bf.months)}
