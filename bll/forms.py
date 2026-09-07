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
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field

from bll.config import load_company_config, load_forms_config

#: 字段类型（choice：从 options 里选，也可以自己敲——2026-09-05 下单信息表的选项题）
FIELD_KINDS = ("text", "multiline", "number", "date", "readonly", "choice")


@dataclass
class FormField:
    key: str
    label: str
    kind: str = "text"
    hint: str = ""
    required: bool = False
    source: str = ""
    #: kind=choice 时的候选项
    options: list[str] = field(default_factory=list)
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
        """必填但还空着的字段。"""
        return [f for f in self.all_fields()
                if f.required and not str(f.value or "").strip()]

    def check_text(self) -> str:
        """提交前的自检结论。都齐了返回空串。"""
        missing = self.missing_required()
        if not missing:
            return ""
        names = "、".join(f.label for f in missing)
        return f"还有 {len(missing)} 项必填没写：{names}。补齐之后才能生成。"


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
                hint=" ".join(str(f.get("hint") or "").split()),
                required=bool(f.get("required")),
                source=str(f.get("source") or ""),
                options=[str(o) for o in (f.get("options") or []) if str(o).strip()])
            if fld.kind not in FIELD_KINDS:
                fld.kind = "text"
            _apply_source(fld, context)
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
        "SELECT contract_no, customer, project_name, order_date, delivery_date"
        " FROM orders WHERE id = ?", (order_id,)).fetchone()
    if row is not None:
        for key in ("contract_no", "customer", "project_name",
                    "order_date", "delivery_date"):
            text = str(row[key] or "").strip()
            if text:
                ctx[f"order.{key}"] = text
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
        fld.missing_reason = "库里这个订单没有这项信息"
    elif fld.source.startswith("quote."):
        fld.missing_reason = "这个订单还没有报价"
    elif fld.source.startswith("customer."):
        fld.missing_reason = "客户资料里还没录这一项（接单页「客户资料」可以录）"


def _num(value) -> str:
    """同 bll/pricing/engine._num：**不许用 %g**，它只保留 6 位有效数字，
    会把 622384.45 显示成 622384（2026-08-28 踩过）。"""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return str(value)
    if f == int(f):
        return str(int(f))
    return f"{f:.4f}".rstrip("0").rstrip(".")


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
            " updated_at = datetime('now','localtime') WHERE id = ?",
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
    return (values if isinstance(values, dict) else {}), str(row["updated_at"] or "")


def apply_draft(spec: FormSpec, values: dict) -> int:
    """把草稿值盖到表单上。返回盖了几个字段。"""
    n = 0
    for fld in spec.all_fields():
        if fld.key in values:
            text = str(values[fld.key] or "")
            if text != fld.value:
                n += 1
            fld.value = text
            fld.prefilled = False       # 草稿是人填的，不算预填
    return n
