"""散件审单的合同预览（2026-11-13，手机「审几个文件」审查后的「输出文件预览」页签；手机用户拍板「照电脑版合同预览」）。

几份还没建单的文件（`bll/inbox/loose.py` 的散件）也按读出来的信息现拼一张单据。电脑版 / 网页版界面上**都不摆**这一块
（散件页照旧只有文件与结论树），只给手机服务端用——它的快照跑这一份引擎，经 `server/inbox_preview.py` 调 `build` / `save_edit`。
拼法 / 标红 / 换版式 / 读回**全照 `doc_preview` 那一套**（渲染器、`read_sheets`、`_mark`、`preview_marks` 原样复用），只差三处：

1. **取数不用 `collect_order_sheet`**（那一份必查订单）：客户 / 项目 / 下单 / 交货日期照散件读出来的预填
   （`bll/inbox/loose.new_order_fields` 那一份），收件箱有着落的项照 `doc_preview` 那一条补，表体 = 收件箱从文本类原件
   读到的逐行尺寸（`doc_preview._inbox_items`，扫描件 / 图纸上要人核的不用）；
2. **人填的字按审单键存**：`form_drafts(form_key="doc-preview-loose:<审单键>")`（零 DDL；同样几份文件恒同一个审单键，
   谁打开都是同一份填过的字）。能填哪几格、数字要像数、日期压进表单值那几处判法只在 `doc_preview.save_edit` 一份
   （换 `form_key` 调）；
3. **没有「存进本单」**（散件没单可存；放进云文件夹之后那一单照常有）。

纯 bll、零 Qt、零模型；连接由调用方开、调用方关。
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from bll.inbox import doc_preview as dp

#: 表单草稿里这一份的键（`form_drafts.form_key`，零 DDL；后面接「:<审单键>」）
FORM_KEY_LOOSE = "doc-preview-loose"
DEFAULT_LAYOUT = dp.DEFAULT_LAYOUT


def draft_key(audit_key: str) -> str:
    """人填的字存在哪一行（同一审单键 = 同样几份文件共用一份）。"""
    return f"{FORM_KEY_LOOSE}:{str(audit_key or '')}"


def load_edits(conn, audit_key: str) -> dict:
    """这几份散件在预览上填过的字（判法在 `doc_preview` 那一份，只换键）。"""
    return dp.load_edits(conn, 0, form_key=draft_key(audit_key))


def save_edit(conn, audit_key: str, target: dict, text: str) -> str:
    """人在一格里填了字（先读、只合这一格、马上写；判法在 `doc_preview` 那一份，只换键）。回一句结果；改成了回空串。"""
    return dp.save_edit(conn, 0, target, text, form_key=draft_key(audit_key))


# ================================================================ 取数

def _form_values(conn, layout: str) -> dict:
    """表单定义（公司那一份 company.yaml 的预填）+ 缺省值。散件没有订单：不读订单预填、不读这一单存过的表单草稿。"""
    from bll.forms import load_form_spec

    form_key = dp._FORM_OF.get(layout, "contract")  # noqa: SLF001 - 同包，`doc_preview` 那一份的表单归属
    spec = load_form_spec(form_key, conn=conn, order_id=None)
    return dict(spec.values()) if spec is not None else {}


def _prefill_values(values: dict, prefill: dict, layout: str) -> None:
    """散件读出来的预填（客户 / 项目 / 下单 / 交货日期）压进表单值（那一格空着才压，人填的字照旧压过一切）。"""
    mapping = {"customer": "customer", "project_name": "project_name", "delivery_date": "delivery_date",
               "order_date": "order_date" if layout == "order" else "sign_date"}
    for key, form_key in mapping.items():
        text = str((prefill or {}).get(key) or "").strip()
        if text and not str(values.get(form_key) or "").strip():
            values[form_key] = text


def collect(conn, layout: str, *, inbox=None, edits: dict | None = None,
            prefill: dict | None = None, priced: bool = True) -> tuple[dict, dict, dict]:
    """拼好交给渲染器的 (取数结果, 表单值, 人填的模板键)。与 `doc_preview.collect` 同一套收尾（补收件箱项、算面积、
    去价、套人填的字），只有取数的开头不同：没有订单，客户 / 项目 / 日期照读出来的预填，表体照收件箱逐行尺寸。"""
    from bll.exports_order import _company_name, _preparer  # noqa: SLF001 - 同仓，文书取数那一份

    pre = {str(k): (str(v) if v is not None else "") for k, v in (prefill or {}).items()}
    data = {
        # 文书上「合同号」那一格印这一单的订单号：散件没有订单，空着（人能在那儿填别的？不——订单号那一格程序只认这一单，
        # 散件上没有，照旧不能填）
        "company": _company_name(), "contract_no": "",
        "customer": pre.get("customer", ""), "project_name": pre.get("project_name", ""),
        "order_date": pre.get("order_date", ""), "delivery_date": pre.get("delivery_date", ""),
        "products": [], "requirements": "", "items": [],
        "total_qty": None, "total_area": None, "total_amount": None,
        "deposit": None, "balance": None,
        "manager": "", "preparer": _preparer(), "priced_from_quote": 0,
        "contract_items": [], "contract_extras": [],
    }
    if inbox is not None:
        data["items"] = dp._inbox_items(inbox)  # noqa: SLF001 - 同包，收件箱逐行尺寸当表体那一份
        data["products"] = [str(p.get("product_config") or "") for p in data["items"] if str(p.get("product_config") or "")]
        if data["items"]:
            dp._retotal(data)  # noqa: SLF001 - 同包
    for i, it in enumerate(data["items"]):
        if not it.get("_ref"):
            it["_ref"] = f"row:{i}"
    dp._fill_derived(data)  # noqa: SLF001 - 同包
    values = _form_values(conn, layout)
    _prefill_values(values, pre, layout)
    dp._inbox_values(inbox, values, data, layout)  # noqa: SLF001 - 同包
    edits = dp._norm_edits(edits) if edits is not None else dp._empty_edits()  # noqa: SLF001 - 同包
    if not priced:
        dp.strip_prices(data, values)
    dp._apply_edits(data, values, edits, priced=priced)  # noqa: SLF001 - 同包
    keys = {k: v for k, v in (edits.get("keys") or {}).items() if k not in dp._FIXED_KEYS}  # noqa: SLF001
    date_field = {"order_date": "order_date" if layout == "order" else "sign_date",
                  "delivery_date": "delivery_date", "statement_date": "statement_date"}
    for key in [k for k in keys if k in date_field]:
        said = keys.pop(key)
        if said.strip():
            values[date_field[key]] = said
    return data, values, keys


# ================================================================ 落盘

def preview_dir(audit_key: str) -> Path:
    """拼出来的那一份落哪儿：`<data_root>/cache/doc_preview/<哪个库>/loose/<审单键>/`（网页版一人一个子目录，同 `doc_preview`）。"""
    from bll import context
    from bll.config import data_path
    from bll.store.db_identity import db_key

    key = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(db_key() or "local"))[:80] or "local"
    ak = re.sub(r"[^0-9A-Za-z_.-]+", "_", str(audit_key or ""))[:64] or "noset"
    ctx = context.current()
    if ctx is not None:
        who = context.user_slug(ctx.server_id, ctx.username)
        return Path(data_path("cache", "doc_preview", key, "loose", "web", who, ak))
    return Path(data_path("cache", "doc_preview", key, "loose", ak))


# ================================================================ 拼一张

def build(conn, audit_key: str, layout: str = DEFAULT_LAYOUT, *, inbox=None, prefill: dict | None = None,
          priced: bool | None = None, edits: dict | None = None) -> dp.Preview:
    """拼一张散件预览。`inbox` = 这几份的收件结论（调用方现算好交过来的那一份）；`prefill` = 散件读出来的
    客户 / 项目 / 日期（`loose.new_order_fields`）；`priced` 不给就照这个账号能不能看价；`edits` 不给就从库里读。
    读坏了 / 渲不出照实说原因，不抛。"""
    from bll import errtext
    from bll.exports_contract import price_free
    from bll.exports_piece_sheet import preview_marks

    layout = dp.norm_layout(layout)
    if priced is None:
        try:
            from bll.auth.service import can_see_price

            priced = bool(can_see_price())
        except Exception:  # noqa: BLE001 - 判不出看价权限按没有（同看价闸门）
            priced = False
    if edits is None:
        edits = load_edits(conn, audit_key)
    data, values, keys = collect(conn, layout, inbox=inbox, edits=edits, prefill=prefill, priced=priced)
    out_dir = preview_dir(audit_key)
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return dp.Preview(False, errtext.said(exc), order_id=None, layout=layout, priced=priced)
    tmp = out_dir / f"{layout}.{os.getpid()}.{id(data)}.tmp.xlsx"
    final = out_dir / f"{layout}.xlsx"
    render = dp._renderer(layout)  # noqa: SLF001 - 同包
    try:
        with preview_marks(keys) as marks:
            if priced:
                render(data, values, out_path=tmp, allow_empty=True)
            else:
                with price_free():
                    render(data, values, out_path=tmp, allow_empty=True)
            notes = dp._marks_by_sheet(marks)  # noqa: SLF001 - 同包
        os.replace(tmp, final)
    except (ValueError, OSError, PermissionError) as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        return dp.Preview(False, errtext.said(exc), order_id=None, layout=layout, priced=priced)
    try:
        sheets = dp.read_sheets(final, notes, data=data, values=values, keys=keys, priced=priced)
    except Exception as exc:  # noqa: BLE001 - 读不回来照实说
        dp._log(f"读不回散件预览：{exc!r}")  # noqa: SLF001 - 同包
        return dp.Preview(False, errtext.said(exc), order_id=None, layout=layout, priced=priced)
    return dp.Preview(True, "", order_id=None, layout=layout, sheets=sheets, path=str(final), priced=priced)


__all__ = ["FORM_KEY_LOOSE", "DEFAULT_LAYOUT", "draft_key", "load_edits", "save_edit", "collect", "preview_dir",
           "build"]
