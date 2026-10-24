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
            if not fld.value and fld.default:
                # 缺省值不算「预填来的」：界面上它跟手敲的一样是可改的普通值，
                # 也不该显示「未提供」的追问（它本来就有值）。
                fld.value = fld.default
            group.fields.append(fld)
        spec.groups.append(group)
    return spec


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
