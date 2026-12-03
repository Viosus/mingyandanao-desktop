"""表单定义与草稿：会话里那些可填写的表单（用户反馈第 4 条）。

「合同如果不能自动生成，在会话界面需要直出可填写的文本框，并提示用户要往文本框
里输入哪些东西，当然，这些信息也是需要可以重复写的、保存的」。

三条口径：

1. **字段定义在 `config/forms.yaml`**，不写死在代码里——合同格式各厂各客户不同，
   改字段不该改代码。
2. **预填只填库里真有的**。取不到就留空并显示「未提供」，绝不编数、绝不用占位
   数字放行（铁律 3）。哪些字段是预填来的、哪些是手敲的，界面上分得开。
3. **可重复写、可保存**：草稿按 (form_key, order_id) 存进 `form_drafts`，
   随时存随时改；提交生成正式单据之后**不删草稿**——下次开同一张表还能载入上次
   填的，不用从头敲。

纯 bll 零 Qt（铁律 9）。界面部分在 `ui/widgets/chat_form.py`。

2026-10-04（卡顿与瘦身第五波）：`FormField.hint` 删了。`config/forms.yaml` 每一格的 `hint:`（「客户公司全称」
「从客户资料带出」这类怎么填的说明）2026-09-28 铁律 12 起就不上屏了（在 `chat_form` 里停，不靠改模板），
这里却还照读、照存、没人看；送给模型的也从来不是它。模板里那几行留着不碍事，代码不再读。
同一波（合并那一笔）：`_num` 改成转调 `bll/numfmt.fmt_num(值, 4)`（与报价 `engine._num` 同一份写法、同样 4 位）；
`apply_draft` 删了——载草稿走的是 `ui/widgets/chat_form.FormCard.set_values`（`activity/form_flow`），它只剩用例在调。

2026-10-23 只用订单号（用户「把合同号和任务单号都弃用，只用订单号」）：合同上「合同号 / 合同编号」那一格印的是
这一单的订单号（`orders.order_no`），由程序填，表单上那一格只读、叫「订单号」（`_ORDER_NO_FIELD`，装机时抄出去的老
forms.yaml 写着「合同编号」「order.contract_no」也照这里改），草稿里存过的那一格不再载回来。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from bll.config import load_company_config, load_forms_config

#: 字段类型（choice：从 options 里选，也可以自己敲——2026-09-05 下单信息表的选项题）
FIELD_KINDS = ("text", "multiline", "number", "date", "readonly", "choice")

#: 模板上「合同号 / 合同编号」那一格的键（`{{contract_no}}`）。2026-10-23 起印这一单的订单号、程序填：
#: 不管 forms.yaml 怎么写，这一格一律叫「订单号」、只读、取 `order.order_no`（老机器的 forms.yaml 不随升级更新）
_ORDER_NO_FIELD = "contract_no"
#: 草稿里不载回来的格（程序填的，存过的旧值会盖住这一单现在的订单号）；只对这两种表单
_NOT_FROM_DRAFT = {"contract": (_ORDER_NO_FIELD,), "order": (_ORDER_NO_FIELD,)}

#: 合同表单「合同版式」的选项 → 出哪几种版式（2026-09-14 用户「必须按照那两个格式来」）。
#: 认不得的写法（选项改过、老草稿载回来）一律**两份都出**——少出一份比多出一份糟：
#: 人拿不到那份就得回来重出，而多出来的那份不用就是了。
#: 2026-10-26 网页版第 2 期从 `activity/form_flow.FormFlowMixin._FORMATS` 挪来（那边转引），网页版同一份
CONTRACT_FORMATS = {"加工承揽合同（Excel，逐片明细）": ("xlsx",),
                    "大合同（Word，按配置汇总）": ("docx",),
                    "两份都出": ("xlsx", "docx")}
#: 认不得的版式写法出哪几种
CONTRACT_FORMATS_DEFAULT = ("xlsx", "docx")


@dataclass
class FormField:
    key: str
    label: str
    kind: str = "text"
    required: bool = False
    source: str = ""
    #: 建议填但**不拦**：缺了只在提交时如实列出来，照样能生成（2026-09-08 用户拍板，
    #: 见 FormSpec.missing_advised）。与 required 互斥：required 才拦。
    advise: bool = False
    #: kind=choice 时的候选项
    options: list[str] = field(default_factory=list)
    #: 预填不出来时的缺省值（config/forms.yaml 的 `default`）。**只用于「选哪种版式」
    #: 这类纯操作选项**，不许拿来给业务数据兜底——那就成了编数（铁律 3）。
    #: 有 source 且库里取到了值时，库里的值优先。
    default: str = ""
    #: 预填出来的值（None = 填不出来，界面显示「未提供」）
    value: str = ""
    #: 这个值是不是预填来的（界面上跟手敲的区分开）
    prefilled: bool = False
    #: 预填失败的原因，中文人话
    missing_reason: str = ""


@dataclass
class FormGroup:
    name: str
    fields: list[FormField] = field(default_factory=list)


@dataclass
class FormSpec:
    key: str
    title: str
    groups: list[FormGroup] = field(default_factory=list)
    template: str = ""
    order_id: int | None = None

    def all_fields(self) -> list[FormField]:
        return [f for g in self.groups for f in g.fields]

    def values(self) -> dict:
        return {f.key: f.value for f in self.all_fields()}

    def missing_required(self) -> list[FormField]:
        """必填但还空着的字段（**会拦住生成**）。"""
        return [f for f in self.all_fields()
                if f.required and not str(f.value or "").strip()]

    def missing_advised(self) -> list[FormField]:
        """建议填但还空着的字段（如实列出来，但**不拦**）。

        2026-09-08 用户拍板：「导出订单的时候硬约束只有产品本身的参数，交期之类的无所谓的」。
        产品参数（有没有明细、面积/数量齐不齐、价格算不算得出来）的闸门在
        `bll/exports_order.price_status` 与接单页「导出订单」那一层，缺了照旧拦；
        表单这一层的合同项（客户、项目、签订日期、交期…）一律是**建议填**：
        缺了在提交前的确认卡上如实列出来（`activity/form_flow._confirm_form`），但不拦住生成
        ——它们不是产品参数，客户还没定交期照样要先把订单文书发出去。文书本身空着，
        绝不编数（铁律 3）。缺必填时那句话只在 `ui/widgets/chat_form._on_submit` 一处
        （原先这里的 `check_text` / `advice_text` 各抄过一份措辞、只有测试读，2026-10-04 删）。
        """
        return [f for f in self.all_fields()
                if f.advise and not f.required and not str(f.value or "").strip()]


# ---------------------------------------------------------------- 读定义

def load_form_spec(form_key: str, *, conn: sqlite3.Connection | None = None,
                   order_id: int | None = None) -> FormSpec | None:
    """读表单定义并按库里的数据预填。定义不存在返回 None（如实说没有）。"""
    cfg = (load_forms_config() or {}).get(form_key)
    if not cfg:
        return None

    spec = FormSpec(key=form_key, title=str(cfg.get("title") or form_key),
                    template=str(cfg.get("template") or ""), order_id=order_id)
    context = _prefill_context(conn, order_id) if conn is not None else {}

    for group_cfg in cfg.get("groups") or []:
        group = FormGroup(name=str(group_cfg.get("name") or ""))
        for f in group_cfg.get("fields") or []:
            fld = FormField(
                key=str(f.get("key") or ""),
                label=str(f.get("label") or f.get("key") or ""),
                kind=str(f.get("kind") or "text"),
                required=bool(f.get("required")),
                advise=bool(f.get("advise")),
                source=str(f.get("source") or ""),
                default=str(f.get("default") or ""),
                options=[str(o) for o in (f.get("options") or []) if str(o).strip()])
            if fld.kind not in FIELD_KINDS:
                fld.kind = "text"
            if fld.key == _ORDER_NO_FIELD:
                fld.label, fld.kind, fld.source = "订单号", "readonly", "order.order_no"
                fld.required = fld.advise = False
                fld.default = ""
            _apply_source(fld, context)
            _apply_inbox(fld, context)
            if not fld.value and fld.default:
                # 缺省值不算「预填来的」：界面上它跟手敲的一样是可改的普通值，
                # 也不该显示「未提供」的追问（它本来就有值）。
                fld.value = fld.default
            group.fields.append(fld)
        spec.groups.append(group)
    return spec


#: 表单那一格 → 审单详情那一项（2026-12-02 用户怀疑「审单详情和几个导出功能和格式转化功能根本就没有接通」：资源页表单预填
#: 原先一处都不读审单详情，人在那里补的业务员、交货日期、送货地址、提货方式，出单时表单上照样「未提供」）。
#: **只补库里、合同、客户资料都没预填出来的格**；写在代码里不写进 forms.yaml——老机器那份 forms.yaml 不更新
_FROM_INBOX = (("salesman", "salesman"), ("delivery_address", "delivery_address"),
               ("customer_tel", "contact_phone"), ("delivery_date", "delivery_date"),
               ("delivery_mode", "transport"))


def _apply_inbox(fld: FormField, ctx: dict) -> None:
    """预填不出来的格用审单详情补（`_FROM_INBOX`）；补上了就是预填来的，不再说「未提供」的原因。"""
    if fld.value:
        return
    key = dict(_FROM_INBOX).get(fld.key)
    text = str(ctx.get(f"inbox.{key}") or "").strip() if key else ""
    if not text:
        return
    if key == "transport":
        from bll.inbox.doc_preview import transport_mode

        text = transport_mode(text)
        if not text or (fld.options and text not in fld.options):
            return
    elif key == "contact_phone":
        from bll.erp_api.from_contract import phone_parts

        text = phone_parts(text)[1] or text
    fld.value, fld.prefilled, fld.missing_reason = text, True, ""


def _prefill_context(conn: sqlite3.Connection, order_id: int | None) -> dict:
    """从库里取预填用的数据。取不到的键**不放进字典**（而不是放个空串）——
    这样 `_apply_source` 才分得清「库里没有」与「库里是空的」。"""
    ctx: dict = {}

    company = load_company_config() or {}
    for key, value in company.items():
        text = str(value or "").strip()
        if text and not text.startswith("TODO"):
            ctx[f"company.{key}"] = text

    if order_id is None:
        return ctx

    row = conn.execute(
        "SELECT order_no, customer, project_name, order_date, delivery_date"
        " FROM orders WHERE id = ?", (order_id,)).fetchone()
    if row is not None:
        for key in ("order_no", "customer", "project_name",
                    "order_date", "delivery_date"):
            text = str(row[key] or "").strip()
            if text:
                ctx[f"order.{key}"] = text
        if "order.order_no" in ctx:
            # 老 forms.yaml 里写的来源名（2026-10-23 之前是合同号那一列）：同样取订单号
            ctx["order.contract_no"] = ctx["order.order_no"]
        # 加工要求：合同 → 料单表尾 → 任务单备注（与导出订单同一份口径）
        try:
            from bll.exports_order import requirements_text

            req = requirements_text(conn, order_id)
        except Exception:  # noqa: BLE001 - 取不到就当没有，不拦表单
            req = ""
        if req:
            ctx["order.requirements"] = req
        # 甲方落款信息：客户资料（2026-09-05 用户第 4 条）
        customer = str(row["customer"] or "").strip()
        if customer:
            from bll.store.customers import profile_for_form

            ctx.update(profile_for_form(conn, customer))
    # 审单详情里有着落的、人工补答的那几项（`_FROM_INBOX`）
    try:
        from bll.inbox.order_values import order_values

        for key, (text, _src) in order_values(conn, order_id, [k for _f, k in _FROM_INBOX]).items():
            if str(text or "").strip():
                ctx[f"inbox.{key}"] = str(text).strip()
    except Exception:  # noqa: BLE001 - 审单详情读不出就当没有，不拦表单
        pass

    # 合同上读出来的值（2026-09-08 用户「导出订单的时候有很多信息没有读出来」的第二个根因）：
    # 提货方式、定金、余款、合计面积/金额，合同 PDF 里明明都读出来了，但表单能引用的来源
    # 只有 company / order / customer / quote 四类，`contract.*` 压根不存在——读出来的数
    # 走不到表单里，界面上就是一片「未提供」。取数在 bll/readout.contract_values。
    try:
        from bll import readout

        for key, value in readout.contract_values(conn, order_id).items():
            # 数字按 _num 出串（**不许用 %g**，见 _num）；文本原样
            ctx[key] = _num(value) if isinstance(value, (int, float)) else value
    except Exception:  # noqa: BLE001 - 合同取不到就当没有，不拦表单
        pass

    quote = conn.execute(
        "SELECT total_area_m2, total_amount, needs_input_count FROM quotes"
        " WHERE order_id = ? ORDER BY version DESC LIMIT 1", (order_id,)).fetchone()
    if quote is not None:
        # 报价里有算不出的行时 total_amount 是 NULL——**不预填**，
        # 让用户看到「未提供」并去把那几行补齐（铁律 3）
        if quote["total_area_m2"] is not None:
            ctx["quote.total_area_m2"] = _num(quote["total_area_m2"])
        if quote["total_amount"] is not None:
            ctx["quote.total_amount"] = _num(quote["total_amount"])
        elif quote["needs_input_count"]:
            ctx["_quote_blocked"] = (
                f"最新一版报价里有 {quote['needs_input_count']} 行算不出价，"
                f"合计还没出来")
    return ctx


def _apply_source(fld: FormField, ctx: dict) -> None:
    if not fld.source:
        return
    if fld.source in ctx:
        fld.value = str(ctx[fld.source])
        fld.prefilled = True
        return
    # 取不到就留空并说清为什么，**不填占位值**
    if fld.source.startswith("quote.") and ctx.get("_quote_blocked"):
        fld.missing_reason = str(ctx["_quote_blocked"])
    elif fld.source.startswith("company."):
        fld.missing_reason = "config/company.yaml 里还没填这一项"
    elif fld.source.startswith("order."):
        # 2026-09-28 铁律 12：只说原因；原先接的「展开上面的「从文件读出来的信息」可以核对…」
        # 是指路，删（那个面板本来就摆在表单上）
        fld.missing_reason = ("这一单还没有订单号" if fld.source == "order.order_no"
                              else "库里这个订单没有这项信息")
    elif fld.source.startswith("contract."):
        # 提货方式读到了、但不是表单认得的写法：**把合同上的原词说出来**，别只说「没读到」
        # ——合同上明明写着，用户会以为系统瞎了（2026-09-08）。翻译表在 config/forms.yaml。
        if fld.source == "contract.pickup_method" and ctx.get("_pickup_raw"):
            # 2026-09-28 铁律 12：把原词与对不上这件事说出来就停；
            # 「请自己选一项（或在 config/forms.yaml …补一行对照）」是下一步，删
            fld.missing_reason = (
                f"合同上的提货方式写的是「{ctx['_pickup_raw']}」，对不上这里的选项")
            return
        # 合同上没写、或者这一单还没导合同。展开表单上的「从文件读出来的信息」
        # 就能看出是哪一种——那个面板列的是解析器读到的原值（2026-09-08 用户第 2 条）。
        fld.missing_reason = "合同上没读到这一项"
    elif fld.source.startswith("quote."):
        fld.missing_reason = "这个订单还没有报价"
    elif fld.source.startswith("customer."):
        fld.missing_reason = "客户资料里还没录这一项"


def _num(value) -> str:
    """同 bll/pricing/engine._num：**不许用 %g**，它只保留 6 位有效数字，
    会把 622384.45 显示成 622384（2026-08-28 踩过）。

    2026-10-04 起写法收进 `bll/numfmt.fmt_num`（4 位、去尾零、整数不拖 .0）。三个调用点只交 int / float /
    库里的数，结果与原先逐字相同；原先 nan / inf 在 `int(f)` 那一步抛异常，现在回空串。"""
    from bll.numfmt import fmt_num

    return fmt_num(value, 4)


# ---------------------------------------------------------------- 草稿

def save_draft(conn: sqlite3.Connection, form_key: str, values: dict, *,
               order_id: int | None = None, title: str = "") -> int:
    """存草稿（同一 (form_key, order_id) 覆盖）。返回草稿 id。"""
    payload = json.dumps(values, ensure_ascii=False)
    row = conn.execute(
        "SELECT id FROM form_drafts WHERE form_key = ?"
        " AND COALESCE(order_id, -1) = COALESCE(?, -1)",
        (form_key, order_id)).fetchone()
    if row is not None:
        conn.execute(
            "UPDATE form_drafts SET values_json = ?, title = ?,"
            " updated_at = datetime('now', '+8 hours') WHERE id = ?",
            (payload, title, int(row["id"])))
        conn.commit()
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO form_drafts(form_key, order_id, title, values_json)"
        " VALUES(?,?,?,?)", (form_key, order_id, title, payload))
    conn.commit()
    return int(cur.lastrowid)


def load_draft(conn: sqlite3.Connection, form_key: str, *,
               order_id: int | None = None) -> tuple[dict, str]:
    """读草稿。返回 (值, 上次保存时间)；没有草稿返回 ({}, "")。"""
    row = conn.execute(
        "SELECT values_json, updated_at FROM form_drafts WHERE form_key = ?"
        " AND COALESCE(order_id, -1) = COALESCE(?, -1)",
        (form_key, order_id)).fetchone()
    if row is None:
        return {}, ""
    try:
        values = json.loads(row["values_json"] or "{}")
    except ValueError:
        return {}, ""
    values = values if isinstance(values, dict) else {}
    for key in _NOT_FROM_DRAFT.get(form_key, ()):
        values.pop(key, None)
    return values, str(row["updated_at"] or "")


# ---------------------------------------------------------------- 表单上摆什么、说什么（2026-10-26 网页版第 2 期挪来）
#
# 为什么挪：网页版的表单页要**同一套**分组标题、同一个「这一格挂不挂月历」、同一句「这一项带不出来」「还有 N 项必填没写」
# 与确认卡上同样的那几行（铁律 2 的原值回显）。原先它们在 `ui/widgets/chat_form.py`（FormCard）与
# `activity/form_flow.py`（打开表单那句、确认卡那几行）里，网页版服务端 import 不了 Qt；两边各抄一份迟早对不上，
# 所以收进这里，电脑版两处转调，字一个没改。

#: 括号里有这些，就是一句用法说明而不是名字的一部分（「（选填；答了的印进…）」）
_CLAUSE_MARKS = "，；。,;"
#: 括号里超过这么多字也当说明——名字里的括号是单位这一类（「（天）」「（万元）」）
_NAME_PAREN_MAX = 6


def group_caption(name: str) -> str:
    """分组标题只写名字（2026-09-28 铁律 12）：去掉末尾那段带说明的括号。

    forms.yaml 里分组名写的是「下单信息（合同上没有的项，选填；答了的印进「加工要求」栏
    与「下单信息表」附件页）」这一类——括号里那半句是用法说明。**在代码里剥**，不靠改模板：
    升级上来的机器留着自己那份 forms.yaml（同字段 `hint:` 不再渲染那条）。

    只剥**末尾**那一段、只剥带句读或偏长的：短括号多半是单位（「（天）」），留着。
    只用在分组标题上——字段名的括号是单位，选项的括号是存进单据的值（`CONTRACT_FORMATS` /
    `wants_detail` 按原文认），两样都不许动。
    """
    text = (name or "").strip()
    if not text or text[-1] not in "）)":
        return text
    depth = 0
    for i in range(len(text) - 1, -1, -1):
        ch = text[i]
        if ch in "）)":
            depth += 1
        elif ch in "（(":
            depth -= 1
            if depth == 0:
                inner = text[i + 1:-1]
                head = text[:i].rstrip()
                if head and (any(m in inner for m in _CLAUSE_MARKS)
                             or len(inner) > _NAME_PAREN_MAX):
                    return head
                return text
    return text


def editor_kind(fld: FormField) -> str:
    """这一格用什么编辑器（电脑版 `FormCard._make_editor` 与网页版表单页同一份判据）：choice 能选也能自己敲 /
    multiline 多行 / date 只能点月历 / date_text 能手敲、框尾有月历（合同「交期」：可以是日子也可以是一句约定）/
    readonly 只读 / text 单行。

    哪一格算日期只认 `bll/widgets/date_kind.looks_like_date`（2026-10-25 日期一律能点选）：
    `kind: date` 的只能点月历（空着就是空着，不会被「今天」顶替，铁律 3）；名字像日期、又可能写一句约定的
    （`kind: text` 的「交期」「交货日期」）能手敲、框尾有月历；只读的不挂月历。
    """
    from bll.widgets.date_kind import looks_like_date

    if fld.kind == "choice":
        return "choice"
    if fld.kind == "multiline":
        return "multiline"
    if fld.kind == "date":
        return "date"
    if fld.kind != "readonly" and looks_like_date(fld.key, fld.label):
        return "date_text"
    if fld.kind == "readonly":
        return "readonly"
    return "text"


def missing_line(fld: FormField) -> str:
    """格子底下那一行：**这一项为什么带不出来**（铁律 3：缺值如实说，那是这一格的状态）。带出来了就是空串。

    原先还渲染 forms.yaml 里每一格的 `hint:` 与「（已按库里的数据带出来，可以改）」——2026-09-28 铁律 12 删，
    在代码里删（升级上来的机器留着自己那份 forms.yaml）。"""
    if fld.missing_reason and not fld.prefilled:
        return f"（这一项带不出来：{fld.missing_reason}）"
    return ""


def draft_said(when: str) -> str:
    """有上次存的草稿时那一行（数据：什么时候存的）；没有草稿是空串。
    原先接的「点「载入上次」接着填」2026-09-28 铁律 12 删。"""
    return f"上次保存于 {when}" if when else ""


def no_form_said(form_key: str) -> str:
    """forms.yaml 里没有这张表单（如实说没有）。"""
    return f"没有叫「{form_key}」的表单。"


#: 「保存草稿」之后那一行（电脑版写「刚刚」，不再回库里读一遍时间）
DRAFT_JUST_NOW = "刚刚"


def draft_failed(reason: str) -> str:
    """草稿没存下来那一句（原因是 `errtext.said` 给的中文）。"""
    return f"草稿存不下来：{reason}"


def required_problem(spec: FormSpec, values: dict) -> str:
    """按「生成」时的自检：缺了哪几项必填就**逐项列出**，不含糊地说「信息不全」；都写了是空串。

    判「缺了哪几项」只在 `FormSpec.missing_required` 一处；这里只管措辞：结果一句话说完就停
    （2026-09-28 铁律 12，原先末尾那句「补齐之后才能生成。」是下一步，不接）。会把 `values` 写进 spec 的各格。
    """
    for fld in spec.all_fields():
        fld.value = (values or {}).get(fld.key, "")
    missing = spec.missing_required()
    if not missing:
        return ""
    names = "、".join(f.label for f in missing)
    return f"还有 {len(missing)} 项必填没写：{names}，没生成。"


def values_from(spec: FormSpec, raw: dict | None) -> dict:
    """一张填好的表单交出来的值：按表单上的先后、每一格都在、去首尾空白；只读的格照程序填的那个值
    （同电脑版只读框：人改不了它）。电脑版 `FormCard.values()` 是从控件上读的同一份东西。"""
    raw = raw if isinstance(raw, dict) else {}
    out: dict = {}
    for fld in spec.all_fields():
        if fld.kind == "readonly":
            out[fld.key] = str(fld.value or "").strip()
        else:
            value = raw.get(fld.key)
            out[fld.key] = "" if value is None else str(value).strip()
    return out


def contract_kinds(values: dict) -> tuple:
    """合同表单这一次出哪几种版式（`CONTRACT_FORMATS`，认不得的一律两份都出）。"""
    return CONTRACT_FORMATS.get(str((values or {}).get("doc_format") or "").strip(),
                                CONTRACT_FORMATS_DEFAULT)


def confirm_name(spec: FormSpec) -> str:
    """确认卡那一问里的动作名：「生成工程玻璃定作加工合同」。电脑版交给 ConfirmCard 拼成「确认…？」。"""
    return f"生成{spec.title}"


def confirm_title(spec: FormSpec) -> str:
    """确认卡那一问（网页版直接摆这一句；电脑版 ConfirmCard 照同一个动作名拼出来的就是它）。"""
    return f"确认{confirm_name(spec)}？"


def confirm_lines(spec: FormSpec, values: dict) -> list[str]:
    """**提交仍过确认闸门**（铁律 2）：确认卡上原样回显的那几行。

    选填项没答的不回显「未提供」刷屏，只列答了的与必填项（2026-09-05 合同表单）；合同 / 订单另接一行
    「会生成：…」。「建议填」的缺项原先在这里列一行「空着的：…」（2026-09-08），2026-10-15 用户「检查所有页面上的
    提醒文字，全删」之后不摆了；产品表、合计「按料单明细与最新报价自动填入」那句说明同样删了。
    """
    fields = {f.key: f for f in spec.all_fields()}
    lines = []
    for k, v in (values or {}).items():
        fld = fields.get(k)
        label = fld.label if fld is not None else k
        if not str(v or "").strip() and fld is not None and not fld.required:
            continue
        lines.append(f"{label}：{v or '未提供'}")
    if spec.key == "contract" and spec.order_id is not None:
        from bll.exports_contract_xls import wants_detail

        names = {"xlsx": "加工承揽合同（Excel）" + ("+明细" if wants_detail(values) else ""),
                 "docx": "大合同（Word）"}
        lines.append("会生成：" + "、".join(names[k] for k in contract_kinds(values)))
    elif spec.key == "order" and spec.order_id is not None:
        lines.append("会生成：订单（Excel）")
    return lines


def newest_order_id(conn: sqlite3.Connection) -> int | None:
    """没点名哪一单时表单按哪一单预填：库里最新录入的那一单（只从这个账号看得见的单里挑，2026-10-20）。"""
    from bll.auth import limits

    row = conn.execute(
        "SELECT id FROM orders WHERE 1 = 1" + limits.order_clause()
        + " ORDER BY id DESC LIMIT 1").fetchone()
    return int(row["id"]) if row else None


def open_said(spec: FormSpec, *, where: str = "", picked_newest: bool = False) -> str:
    """打开一张表单那一句（2026-10-15：只说开了哪张、按哪一单、哪几项带不出来）。
    `where` 是电脑版「在哪里打开」的说法（工作区 / 会话）；网页版不给，说「已打开」。"""
    said = (f"已在{where}里打开「{spec.title}」表单。" if where
            else f"已打开「{spec.title}」表单。")
    if picked_newest:
        said += " 没有指定哪一单，按最新录入的那一单预填。"
    blank = spec.missing_required()
    if blank:
        return (said + f" 其中 {len(blank)} 项必填还带不出来"
                f"（{'、'.join(f.label for f in blank)}）。")
    advised = spec.missing_advised()
    if advised:
        # 建议填的缺项**不拦**生成（2026-09-08 用户：硬约束只有产品参数）
        return (said + f" 有 {len(advised)} 项合同上的信息还带不出来"
                f"（{'、'.join(f.label for f in advised)}）。")
    return said
