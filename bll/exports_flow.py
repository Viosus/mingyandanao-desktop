"""出单据、导台账、交付页导出的那几步判据与那几句话（2026-10-26 网页版第 2 期从 `activity/` 挪来）。

为什么挪：网页版要走**同一条路**、说**同一句**——「按库里这一单出订单 / 合同」先看有没有明细、有没有价（没明细没价档
不出、只有合同价档就照价档出、有片没价转报价、价齐了开表单）；资源页「导出台账」按检索栏的条件当场查任务单；
交付页三条全库导出——而网页版服务端在 Linux 上没有 Qt，import 不了 `activity/orders_activity.py`、
`activity/deliver_activity.py`。两边各抄一份迟早对不上，所以收进这里，电脑版转调，字一个没改。

三段：
1. **出单据的前置**（`precheck`）：给了 (库, 订单 id, 表单种类) → 这一下落到哪（开表单 / 转报价 / 不出）+ 那一句。
   判据照 2026-09-05 第 2、3 条 + 2026-09-06 两条（`exports_order.price_status`）；**订单号不是前提**（2026-10-23）。
   「转报价页」那一句电脑版照说（报价页那一边有「报价完成，回去出单」）；网页版第 6 期之前没有报价页，交 `stay_said`
   ——同一个原因，结尾说「没有导出」，不说「已转到报价页」（那是一句假话，铁律 6）。
2. **台账**（`run_ledger`）：检索栏的原始文本 → 解析（`order_filter.resolve_filters`）→ 按条件查任务单
   （`filter_task_sheets`，与资源页列表同一份判据）→ `exports.export_ledger`。客户：检索栏精确命中的标准名，
   否则当前单的客户，否则全部客户（`ledger_customer`）。
3. **交付页**：导出历史（`files` 里 doc_kind='export' 的登记，只看已确认的账号只列已确认的单上的）、那三条导出的说法、
   「生成合同文书」按哪一单预填那一句。带价那条要账号能看价（`can_see_price`），由调用方先判（同 `exports` 文件头）。

纯 bll、零 Qt；连接由调用方开、调用方关。
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext

_log = logging.getLogger(__name__)

# ================================================================ 1. 出单据的前置


def doc_what(form_key: str) -> str:
    """表单种类 → 说话时的叫法：订单 / 合同。"""
    return "订单" if form_key == "order" else "合同"


#: 点名的那一单库里没有了
ORDER_GONE = "这一单已经不在了。"


def visible_order(conn: sqlite3.Connection, order_id: int) -> tuple[dict | None, str]:
    """点名的那一单：(那一行, "")；没有了 / 这个账号看不见（只看标过「信息收集完全」的文件夹，2026-10-20）回 (None, 原因)。
    看不见不等于没有：照实说不在范围里，不说「没有」。"""
    from bll.auth import limits

    row = conn.execute("SELECT id, order_no, customer, project_name, status FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        return None, ORDER_GONE
    row = dict(row)
    if not limits.order_visible(row.get("status")):
        return None, limits.HIDDEN_SAID + "。"
    return row, ""


@dataclass(frozen=True)
class ExportPlan:
    """「按库里这一单出…」这一下落到哪。

    `kind`：`form` 开表单 / `quote` 有片没价、转报价页 / `none` 什么都不出；
    `said`：电脑版那一句（转报价时说「已转到报价页」）；`stay_said`：不跳页时说的那一句（网页版没有报价页时用）；
    `page` / `params`：要去的那一页与参数（`none` 时为空）。
    """

    kind: str
    said: str
    stay_said: str = ""
    page: str = ""
    params: dict = field(default_factory=dict)


def precheck(conn: sqlite3.Connection, order_id: int, form_key: str, *, who: str | None = None) -> ExportPlan:
    """出订单 / 合同之前那几步（电脑版资源页 `_export_doc` 与网页版同一份）：

    1. 既没有料单明细、也没有合同价档 → 如实说，不出；
    2. 没有料单但有合同价档 → 表体取合同价档，直接开表单（明细在合同模板里本来就有，2026-09-06 用户点出）；
    3. 有明细但没有价、报价也补不上 → 带着这一单转报价页（那边有「报价完成，回去出单」）；
    4. 价格齐了 → 打开对应的表单。

    `who` = 说到这一单时的叫法；不给就按库里那一行说（`order_ops.order_said_of`），电脑版照它列着的那一行说、不查库。
    2026-10-15：原先「其中 N 行没有金额，单据里会空着……」「其中 N 片的价格取自最新一版报价」两句尾巴是提醒 / 附带说明，删了。
    """
    from bll.exports_order import price_status
    from bll.store.order_ops import order_said_of

    oid = int(order_id)
    what = doc_what(form_key)
    status = price_status(conn, oid)
    who = who if who is not None else order_said_of(conn, oid)
    if status["lines"] == 0 and not status["contract_rows"]:
        said = f"{who}名下既没有料单明细，也没有合同价档，{what}没有导出。"
        return ExportPlan("none", said, said)
    form_params = {"form": form_key, "order_id": oid}
    if status["lines"] == 0:
        said = (f"{who}名下还没有料单，表体取自合同里的价档"
                f"（{status['contract_rows']} 行）；已打开{what}表单。")
        return ExportPlan("form", said, said, "form", form_params)
    if status["missing"]:
        why = f"{who}有 {status['missing']} 片玻璃还没有价格（料单不带价，报价也没算出来）"
        return ExportPlan("quote", f"{why}，已转到报价页。", f"{why}，{what}没有导出。", "pricing",
                          {"order_id": oid, "focus": "quote", "return_to": "orders_export", "doc": form_key})
    said = f"{who}的价格齐了，已打开{what}表单。"
    return ExportPlan("form", said, said, "form", form_params)


# ================================================================ 2. 台账


def ledger_customer(conn: sqlite3.Connection, customer_text: str, order_customer: str = "") -> str:
    """台账导哪家客户（同电脑版资源页 `current_customer`）：检索栏客户框**精确**命中某种写法 → 它的标准名；
    否则当前单的客户；否则空（= 全部客户，半截文字不算）。"""
    from bll.store.customer_overview import customer_name_index

    text = str(customer_text or "").strip()
    if text:
        index = customer_name_index(conn)
        if text in index:
            return index[text]
    return str(order_customer or "").strip()


def ledger_db_failure(reason: str) -> str:
    """导台账连不上库的那一句（同电脑版资源页那一句）；原因本身就是「打不开数据库…」时不再叠一遍。"""
    reason = str(reason or "")
    return reason if reason.startswith("打不开数据库") else f"打不开数据库：{reason}"


def ledger_said(customer: str, shown) -> str:
    """导成了那一句。电脑版写本机路径，网页版写文件名（文件在服务器上，下载靠文件那一行）。"""
    who = f"「{customer}」的" if customer else "全部客户的"
    return f"已导出{who}订单台账：{shown}"


def run_ledger(conn: sqlite3.Connection, raw_filters: dict, *, customer: str) -> tuple[Path | None, str]:
    """按检索栏的条件当场查任务单、导台账。回 (产物路径, "") 或 (None, 没导成的原因)。

    要导哪几张任务单**按检索栏的条件当场查**（`resolve_filters` + `sheet_kwargs`，与资源页列表同一份判据）。
    （2026-09-25 到 10-04 之间曾有一张建着不挂、缺省不填的任务单明细表，照它取就是静默出一份零张任务单的台账。）
    """
    from bll.exports import export_ledger
    from bll.store import order_filter

    try:
        filters = order_filter.resolve_filters(conn, **(raw_filters or {}))
        sheets = order_filter.filter_task_sheets(conn, **filters.sheet_kwargs())
    except ValueError as exc:
        # 日期格式不对这类人为错误：说人话，不导（铁律 6）
        return None, f"检索栏的条件有误，台账没有导出：{errtext.said(exc)}"
    except OSError as exc:
        # 含 DbUnavailable：中文原因原样交出去
        return None, f"查不了任务单，台账没有导出：{errtext.said(exc)}"
    except Exception:  # noqa: BLE001 - 驱动的英文报错：原文进日志，界面说人话
        _log.exception("导出台账前按检索条件查任务单时读库出错")
        return None, "读库时出了错，台账没有导出"
    ids = [int(r["id"]) for r in sheets if r.get("id") is not None]
    try:
        path = export_ledger(conn, task_sheet_ids=ids, customer=customer)
    except ValueError as exc:
        return None, errtext.said(exc)
    except OSError as exc:
        return None, f"导出文件写不出去：{errtext.said(exc)}"
    return Path(path), ""


# ================================================================ 3. 交付页

#: 导出记录 kind → 中文（登记时 register_export 写的 kind）
EXPORT_KIND_ZH = {
    "export_xlsx": "表格", "export_csv": "表格(CSV)", "export_docx": "文书",
    "export_pdf": "PDF", "export_dxf": "图纸",
}
#: 导出历史的列
HISTORY_COLUMNS = ("时间", "类型", "文件")
#: 导出历史最多列几条
HISTORY_LIMIT = 200
#: 导出历史一条都没有时底下那一行写的事实（空着只说事实，2026-09-28 铁律 12）
NO_EXPORTS = "没有导出记录。"


def export_history(conn: sqlite3.Connection) -> list[dict]:
    """导出历史：`files` 里 doc_kind='export' 的登记，新的在前。只看标过「信息收集完全」的文件夹的账号
    （2026-10-20）只列挂在已确认的单上的导出文书。"""
    from bll.store.customer_overview import visible_files_cond

    seen, seen_params = visible_files_cond()
    return [dict(r) for r in conn.execute(
        "SELECT id, src_path, archive_path, oss_key, kind, created_at FROM files"
        " WHERE doc_kind = 'export'" + (f" AND {seen}" if seen else "")
        + f" ORDER BY id DESC LIMIT {HISTORY_LIMIT}", seen_params)]


#: 登记时 kind 一律写成 "export"（`stores.register_export`，不带格式后缀——带了会被图纸阶段当成客户图纸），
#: 所以「类型」那一格按文件名的后缀说
_EXPORT_EXT_ZH = {"xlsx": "表格", "xls": "表格", "csv": "表格(CSV)", "docx": "文书", "doc": "文书",
                  "pdf": "PDF", "dxf": "图纸", "dwg": "图纸"}
#: 认不出是什么的那一格（同资源页单据类型翻不出时那一句，不把英文码摆给人看，铁律 6）
UNKNOWN_KIND = "未知类型"


def export_kind_zh(row: dict, name: str = "") -> str:
    """导出记录「类型」那一格。老写法（export_xlsx 这一族）照对照表；`export`（2026-08-29 起登记的都是它）按文件后缀；
    都认不出写「未知类型」。2026-10-26 网页版第 2 期查出：原先 `export` 照原样摆，交付页那一列一直是英文码。"""
    kind = str(row.get("kind") or "")
    if kind in EXPORT_KIND_ZH:
        return EXPORT_KIND_ZH[kind]
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return _EXPORT_EXT_ZH.get(ext, UNKNOWN_KIND)


def history_values(row: dict) -> tuple[str, str, str]:
    """导出历史一行的三格：时间、类型、文件名（files 行显示成什么名字只此一份：`bll.ai.tools.name_of`）。"""
    from bll.ai.tools import name_of

    name = name_of(row)
    return (str(row.get("created_at") or ""), export_kind_zh(row, name), name)


def history_cloud(row: dict) -> str:
    """文件那一格的悬停：这份文件的云端状态（数据：对象键，或还没上云）。"""
    key = str(row.get("oss_key") or "").strip()
    return f"云端：{key}" if key else "还没上云"


def material_kind(with_price: bool) -> str:
    """料单导出的叫法：带单价料单 / 下车间的提料分单（按定义无价格）。"""
    return "带单价料单" if with_price else "提料分单（下车间版，不含价格）"


def material_said(with_price: bool, shown) -> str:
    return f"已导出{material_kind(with_price)}:{shown}"


def sheets_said(shown) -> str:
    return f"已导出生产任务单:{shown}"


def cloud_suffix(in_cloud: bool) -> str:
    """导成了那一句后面接的：上没上成云（在任务里按登记的那一行查）。"""
    return "（已上云）" if in_cloud else "（没上云）"


def export_failure(exc: Exception) -> str:
    """交付页那三条导出没导成的原因：数据问题说原因，写盘出错说「写不出去」。"""
    if isinstance(exc, ValueError):
        return errtext.said(exc)
    return f"导出文件写不出去:{errtext.said(exc)}"


def export_db_failure(reason: str) -> str:
    """交付页那三条导出连不上库的那一句；原因本身就是「打不开数据库…」时不再叠一遍。"""
    reason = str(reason or "")
    return reason if reason.startswith("打不开数据库") else f"打不开数据库:{reason}"


def contract_target_said(order_id: int | None, order_no: str = "") -> str:
    """交付页「生成合同文书」这一次按哪一单预填（点了之后的结果）。没有当前单时表单按库里最新建的那一单预填。"""
    if order_id is not None:
        no = str(order_no or "").strip() or "未提供"
        return f"合同表单按资源里当前那一单（订单号 {no}）预填。"
    # 「当前单」2026-09-28 起是资源里**点进去**的那个文件夹（单击只是选中），措辞跟着说「打开」
    return "资源里没有打开哪一单，合同表单按库里最新建的那一单预填。"


def exported_file(conn: sqlite3.Connection, path) -> tuple[int | None, bool]:
    """刚导出、刚登记的那份产物：(files 里的编号, 上没上成云)。按登记的那条路径找最新一行；查不出回 (None, False)。

    `stores.register_export` 登记失败、上云失败都只进日志、不抛（文件已经写到磁盘上了，导出就是成功的）。"""
    try:
        row = conn.execute("SELECT id, oss_key FROM files WHERE src_path = ? ORDER BY id DESC LIMIT 1",
                           (str(path),)).fetchone()
    except Exception as exc:  # noqa: BLE001 - 只是为了交出编号、说准一句话，查不出不该拖黄导出
        _log.warning("查导出产物的登记失败 %s: %r", path, exc)
        return None, False
    if row is None:
        return None, False
    return int(row["id"]), bool(str(row["oss_key"] or "").strip())
