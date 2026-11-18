# -*- coding: utf-8 -*-
"""客户的营业执照与开票申请单（明言大脑手机版服务器契约 v0.31）在电脑版 / 网页版这一头的名字与表单口径。

纯 bll、零 Qt（铁律 9）：电脑版客户页（`ui/widgets/brain/customer_editor.py`、`invoice_dialogs.py`）与
网页版客户页（`web/server/routers/brain_pages.py`）摆同一套名字、把明细表同一个办法翻成请求体。

数字纪律（照服务器那一头）：金额、总金额一律由服务器按「数量 × 含税单价」算好写进表里，这里**不算**，
只把人填的字认成数（认不出说是哪一格），原样交上去；税率人写百分数（13 / 13% / 0.13 都认成 0.13）。
界面上只摆名字、数据与结果（铁律 12）：没有「金额由系统算」这类说明。
"""

from __future__ import annotations

import math
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set, Tuple

# ── 名字（编辑区那一组、几颗键、两扇窗） ──
LICENSE_GROUP = "营业执照"
LICENSE_NONE = "还没传营业执照"
LICENSE_UPLOAD = "传营业执照"
LICENSE_REPLACE = "换一张"
LICENSE_OPEN = "打开"
LICENSE_READ = "从执照读"
LICENSE_DELETE = "删除执照"
INVOICE_BUTTON = "出开票申请"
INVOICE_TITLE = "开票申请"
INVOICE_MAKE = "出 Excel"
INVOICE_ADD_ROW = "加一行"
INVOICE_DROP_ROW = "删掉这行"
READ_TITLE = "从执照读出来的"
READ_APPLY = "填进表单"
#: 选执照那扇系统窗的过滤（图片与 PDF，同服务器收的三种）
LICENSE_FILE_FILTER = "营业执照 (*.jpg *.jpeg *.png *.pdf)"

#: 从执照读出来的三格（契约 license_read.fields）与它们在核对窗里的名字
READ_KEYS = ("invoice_title", "tax_no", "invoice_address")
READ_LABELS = {"invoice_title": "名称", "tax_no": "统一社会信用代码", "invoice_address": "住所"}

#: 购买方五格（契约 invoice_request_draft.buyer）与名字（照样表）
BUYER_ROWS = (("title", "名称"), ("tax_no", "纳税人识别号"), ("address", "地址"), ("phone", "电话"),
              ("bank_account", "开户行及账号"))
#: 明细表的列（键 = 请求体里那一格；税率人写百分数）
ITEM_COLUMNS = (("name", "商品名称"), ("spec", "规格"), ("unit", "单位"), ("qty", "数量"),
                ("unit_price_yuan", "含税单价"), ("tax_rate", "税率%"), ("thickness", "玻璃厚度"),
                ("project", "项目"))
FIELD_PROJECT = "客户项目名称"
FIELD_REMARK = "备注"
FIELD_FEE = "加工费"
#: 没填的格在核对那一块写什么（数据：那一格就是空的）
EMPTY_CELL = "没填"

_TEXT_KEYS = ("name", "spec", "unit", "thickness", "project")


def license_meta_line(meta: Optional[Mapping[str, Any]]) -> str:
    """「执照.jpg · 2026-11-18 09:00 · zhangsan」（缺什么略什么；没传过 → LICENSE_NONE）。"""
    if not meta:
        return LICENSE_NONE
    at = str(meta.get("uploaded_at") or "")
    return " · ".join(x for x in (str(meta.get("file_name") or "").strip(), at[:16],
                                   str(meta.get("uploaded_by") or "").strip()) if x)


def read_values(result: Mapping[str, Any]) -> Dict[str, str]:
    """license_read → 读出来的那几格（空的不要）。"""
    fields = result.get("fields") if isinstance(result, Mapping) else None
    fields = fields if isinstance(fields, Mapping) else {}
    return {k: str(fields[k]).strip() for k in READ_KEYS if str(fields.get(k) or "").strip()}


def default_checked(result: Mapping[str, Any], current: Mapping[str, str]) -> Set[str]:
    """核对窗里缺省勾上哪几格：读出来了、和表单里不一样；校验位对不上的信用代码不勾。"""
    bad = isinstance(result, Mapping) and result.get("tax_no_check") == "bad"
    got = read_values(result)
    return {k for k, v in got.items()
            if v != str(current.get(k) or "").strip() and not (k == "tax_no" and bad)}


def parse_tax_rate(raw: Any) -> Optional[float]:
    """「13」「13%」「0.13」都认成 0.13（≥1 的按百分数）；空 → None；认不出抛 ValueError。"""
    s = str(raw or "").strip().replace("%", "").replace("％", "")
    if not s:
        return None
    v = float(s)                      # 认不出就是 ValueError
    if not math.isfinite(v) or v < 0:
        raise ValueError(s)
    rate = v / 100 if v >= 1 else v
    if rate >= 1:
        raise ValueError(s)
    return round(rate, 4)


def parse_amount(raw: Any) -> Optional[float]:
    """数字格：去千分位逗号与空白；空 → None；认不出 / 负数抛 ValueError。"""
    s = str(raw or "").strip().replace(",", "").replace("，", "").replace(" ", "")
    if not s:
        return None
    v = float(s)
    if not math.isfinite(v) or v < 0:
        raise ValueError(s)
    return v


def _clean(v: Any) -> Optional[str]:
    text = str(v or "").strip()
    return text or None


def build_body(rows: Iterable[Mapping[str, Any]], *, project: Any = "", remark: Any = "",
               fee: Any = "") -> Tuple[Optional[Dict[str, Any]], str]:
    """明细表（每行是 {列键: 人填的字}）+ 项目 / 备注 / 加工费 → (请求体, "")；有一格认不出 → (None, 哪一格)。

    整行全空的丢掉（税率那一格不算内容——它有缺省值）；行号按留下来的那几行数。"""
    items: List[Dict[str, Any]] = []
    for raw in rows:
        row = {k: raw.get(k, "") for k, _n in ITEM_COLUMNS}
        if all(not str(row[k] or "").strip() for k in _TEXT_KEYS + ("qty", "unit_price_yuan")):
            continue
        n = len(items) + 1
        out: Dict[str, Any] = {k: _clean(row[k]) for k in _TEXT_KEYS}
        for key, label in (("qty", "数量"), ("unit_price_yuan", "含税单价")):
            try:
                out[key] = parse_amount(row[key])
            except ValueError:
                return None, f"第 {n} 行的{label}不是数字"
        try:
            out["tax_rate"] = parse_tax_rate(row["tax_rate"])
        except ValueError:
            return None, f"第 {n} 行的税率不是 0 到 100 之间的数"
        items.append(out)
    try:
        fee_v = parse_amount(fee)
    except ValueError:
        return None, "加工费不是数字"
    return {"project_name": _clean(project), "remark": _clean(remark), "items": items,
            "processing_fee_yuan": fee_v}, ""


def percent_text(rate: Any) -> str:
    """0.13 → 「13」（税率那一格的缺省字）；认不出 → 空串。"""
    if isinstance(rate, bool) or not isinstance(rate, (int, float)):
        return ""
    p = float(rate) * 100
    return str(int(round(p))) if abs(p - round(p)) < 1e-9 else f"{p:.2f}".rstrip("0").rstrip(".")
