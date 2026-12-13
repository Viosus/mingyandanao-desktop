"""「从文件读出来的信息」：解析产物原样存一份，再取回来给人逐项核对。

为什么要有这个模块（2026-09-08 用户两条）
----------------------------------------
1. 「导出订单的时候有很多信息没有读出来，格式是 pdf，为什么 AI 没有读？」
   查明**大部分其实读出来了**，只是掉在落库这一环：解析器读出的 `pickup_method`
   （提货方式，合同上「自提（√）」）、`terms_text`（标准条款）在 `contracts` 表里
   **根本没有列**，`save_contract` 存不下去，入库即永久丢失——和 2026-08-28
   `material_lists.notes_json` 那次是同一种坑。
   共库（RDS）上 `erpf_app` 只有 SELECT/INSERT/UPDATE/DELETE，**没有 ALTER**
   （2026-09-08 实查 SHOW GRANTS），加列会让所有客户端在管理员补列前直接连不上库
   （`db.verify_schema` 缺列即抛 DbUnavailable）。故不加列，改存进 `files.parsed_json`
   ——它本来就是「这份文件解析出了什么」的位置，两个引擎上都早已存在。
2. 「导出订单界面需要有一个可折叠的小扩展，核对从文件中读出的信息。」
   同一份快照正好就是那个面板要显示的东西：读出来的**原值**逐项摆出来，人一眼能看出
   是没读出来、还是读出来了没走到表单里。

口径
----
- 存的是**解析器读出来的原值**，一个字符不动：不补默认值、不换算、不四舍五入。
- 没读出来的字段照样列出来，值为 None，界面显示「未读出」——缺值如实说（铁律 3）。
- 只登记档案没解析的文件（扫描件、图纸、认不出的格式）也要进面板，并说清**为什么没读**
  ——这正是用户那句「为什么 AI 没有读」要的答案。这份说辞与导入时的提示共用一份
  （`skip_reason`），免得两处说法不一致。
- 纯 bll 零 Qt（铁律 9）。界面在 `ui/widgets/chat_form.py` 的「从文件读出来的信息」面板。
"""

from __future__ import annotations

import json
import sqlite3

# 字段中文名册（面板上的行标签）。键与 schemas/order.py 的字段名一致。
_LABELS: dict[str, str] = {
    "supplier": "供方",
    "customer": "需方（客户）",
    "project_name": "项目名称",
    "order_date": "订货时间",
    "delivery_date": "交货时间",
    "pickup_method": "提货方式",
    "total_area_m2": "合计面积（㎡）",
    "total_amount": "合计金额（元）",
    "deposit": "预付定金（元）",
    "balance_due": "应结算货款（元）",
    "requirements_text": "加工要求（原文）",
    "terms_text": "合同条款（原文）",
    "sheet_names": "分表",
    "has_price": "带不带单价",
    "line_count": "明细行数",
    "price_row_count": "价档行数",
    "extra_row_count": "附加计费行数",
    "notes": "表尾备注",
    "warnings": "解析器的提醒",
    "order_nos": "订单号",
    "page_count": "页数",
    # 总包订单包快照（2026-12，`bll/sources/importer._wl_snapshot`；与解析器字段同名）
    "form_no": "表格编号",
    "delivery_address": "送货地址",
    "receiver": "收货人",
    "receiver_phone": "收货人电话",
    "supplier_contact": "供方联系人",
    "supplier_phone": "供方电话",
    "material_name": "材料名称",
    "spec_text": "规格型号",
    "total_demand": "总需用量",
    "cum_supplied": "累计供货量",
    "plan_qty": "本次计划量",
    "unit_price": "单价（元）",
    "amount": "金额（元）",
    "requirements": "材料加工及技术参数要求",
    "arrival_date": "计划到货时间",
    "note": "备注",
    "usage_position": "使用位置",
    "takeoff_no": "提料单编号",
    "application": "应用部位",
    "page_info": "页码",
    "dispatch": "发运地",
    "total_qty": "合计块数",            # 2026-12-12 补：原先面板上原样摆着「total_qty」
}

#: 2026-10-23 起不再摆的老快照字段：合同上的合同号（用户「只用订单号」，合同号彻底不读）
_RETIRED_KEYS = frozenset({"contract_no"})

#: 合同快照里「附加计费读全了」那一段的键与版本（2026-11-24；`contract_snapshot` 写、`stores.load_contract` 读）
FEES_KEY = "fees"
FEES_REV = 1

#: 合同快照里要留的字段（顺序即面板上的顺序）
_CONTRACT_KEYS = ("supplier", "customer", "project_name",
                  "order_date", "delivery_date", "pickup_method",
                  "total_area_m2", "total_amount", "deposit", "balance_due",
                  "price_row_count", "extra_row_count",
                  "requirements_text", "terms_text")


# ---------------------------------------------------------------- 存

def contract_snapshot(contract, *, piece_lines: int = 0) -> dict:
    """把一份解析好的 Contract 收成快照。`piece_lines` = 同一份文件另存的逐片明细行数。"""
    fields = {k: getattr(contract, k, None) for k in _CONTRACT_KEYS}
    fields["price_row_count"] = len(getattr(contract, "price_rows", []) or [])
    fields["extra_row_count"] = len(getattr(contract, "extra_rows", []) or [])
    if piece_lines:
        fields["line_count"] = piece_lines
    out = {"kind": "contract", "fields": _clean(fields)}
    if getattr(contract, "fees_complete", None):
        # 附加计费照新认法读过（2026-11-24，`Contract.fees_complete`）：记一笔，没写金额的那几行也留在这儿——
        # `contracts` 表里只有写着金额的（`extra_rows_json`），按库里那一单核对时合计自洽要靠这一段分清
        # 「差的是没写金额的附加计费」和「导进来时还读不出附加计费」（`stores.load_contract(with_fees=True)`）。
        # 放在 `fields` 外面：面板、收件箱只读 `fields`，老版本照样只看到原来那几格
        out[FEES_KEY] = {"rev": FEES_REV,
                         "unpriced": [r.model_dump() for r in (getattr(contract, "unpriced_extras", None) or [])]}
    return out


def material_snapshot(ml) -> dict:
    """把一份解析好的 MaterialList 收成快照。"""
    sheets = list(getattr(ml, "sheets", []) or [])
    notes: list[str] = []
    for s in sheets:
        for t in getattr(s, "notes", []) or []:
            if t and t not in notes:
                notes.append(t)
    fields = {
        "project_name": getattr(ml, "project_name", "") or None,
        "sheet_names": [getattr(s, "sheet_name", "") for s in sheets] or None,
        "line_count": sum(len(getattr(s, "lines", []) or []) for s in sheets),
        "has_price": "带单价" if getattr(ml, "has_price", False) else "不带单价（下车间版）",
        "notes": notes or None,
        "warnings": list(getattr(ml, "warnings", []) or []) or None,
    }
    return {"kind": "material_list", "fields": _clean(fields)}


def _order_nos(task_nos) -> list[str]:
    """一串任务单号 → 去重的订单号（`JX…​.1` 去掉分单序；2026-10-23 只用订单号）。认不出订单号形态的原样留。"""
    from bll.store.order_ops import normalize_order_no

    out: list[str] = []
    for t in task_nos or ():
        no = normalize_order_no(t)
        if no and no not in out:
            out.append(no)
    return out


def task_sheet_snapshot(sheets) -> dict:
    """把一叠解析好的 TaskSheet 收成快照。任务单号只留订单号（去掉分单序）。"""
    sheets = list(sheets or [])
    fields = {
        "page_count": len(sheets),
        "order_nos": _order_nos(getattr(s, "task_no", "") for s in sheets) or None,
        "customer": next((str(getattr(s, "customer", "") or "").strip()
                          for s in sheets if getattr(s, "customer", "")), None),
        "line_count": sum(len(getattr(s, "lines", []) or []) for s in sheets),
    }
    return {"kind": "task_sheet", "fields": _clean(fields)}


def _clean(fields: dict) -> dict:
    """空串归 None（= 没读出来），其余原样留。**不做任何换算与舍入**。"""
    out: dict = {}
    for k, v in fields.items():
        if isinstance(v, str):
            v = v.strip() or None
        out[k] = v
    return out


def save_readout(conn: sqlite3.Connection, file_id: int | None, payload: dict) -> None:
    """把快照写进 `files.parsed_json`（覆盖：重解析后以最新一次为准）。

    写不进去不该拖黄整次导入——数据本身已经入库了，快照是给人核对用的锦上添花。
    """
    if not file_id or not payload:
        return
    try:
        conn.execute("UPDATE files SET parsed_json = ? WHERE id = ?",
                     (json.dumps(payload, ensure_ascii=False), int(file_id)))
    except Exception:  # noqa: BLE001 - 见 docstring
        pass


# ---------------------------------------------------------------- 没解析的说辞

def skip_reason(fmt: str, *, registered: bool = True, doc_kind: str = "") -> str:
    """只登记档案、没有解析的文件是**为什么**没解析。中文人话（铁律 6）。

    导入时的提示与核对面板共用这一份，免得同一件事两处说法不一致。
    `doc_kind`：认出了是哪种单据、只是这种格式不读的（玻璃提料单的 PDF 版，2026-12-12：面板上原先写
    「「pdf_text」这种格式还不能自动解析」——代码词，而且文字版 PDF 别的单据是读的）。

    `registered=False` 是给核对框那条路用的（`bll/check/from_files.py`）：那条路
    **只读文件、一个字节都不写**，跟人说「只登记了档案」是假话。差别只在这半句，
    「为什么读不了」那半句两处必须一模一样——所以不另写一份说辞（2026-09-11）。
    """
    # 2026-09-28 铁律 12：这几句上屏（导入回执、「从文件读出来的信息」面板、核对框），
    # 只说为什么没解析；「要录入请人工逐项核对」「在资源页的「文件」里可以预览…」
    # 「请在 Excel 或 WPS 里打开它另存为 .xlsx 再导一次」都是下一步，删
    kept = "只登记了档案" if registered else "这一次没有读它的内容"
    if doc_kind == "glass_takeoff" and fmt not in ("xls", "xlsx", "glass_takeoff_xls"):
        return f"玻璃提料单的 PDF 版不读明细，{kept}。"
    # pdf_vector / pdf_scan_marked / doc / csv / text 是 2026-10-04（W09）导入换成按内容判档
    # （`registry.detect_format` → sniff）之后才会出现的档名：没有这几条，界面上就会摆出
    # 「「pdf_vector」这种格式还不能自动解析」这种代码词（铁律 6）
    # 2026-10-15：「识别结果不可靠（会认错公司名、把数字读串）」那半句删了（用户：不讲 AI 靠不靠得住）；
    # 扫描件与图片照旧不自动入库（`scanner.can_auto_parse`），这里只说事实
    if fmt in ("pdf_scan", "pdf_scan_marked", "image"):
        return f"扫描件与图片不能自动入库，{kept}。"
    if fmt in ("dwg", "dxf"):
        return f"图纸不在这里解析，{kept}。"
    if fmt == "pdf_vector":
        return f"这是矢量图纸 PDF，图纸不在这里解析，{kept}。"
    if fmt == "doc":
        # 2026-10-25 起读得了全文（对话、整理页、核对框、知识库），只是导入这里不解析
        return f"老版 Word（.doc）不在这里解析，{kept}。"
    if fmt == "rtf":
        return f"RTF 文档不在这里解析，{kept}。"
    if fmt == "xml_sheet":
        return f"Excel 2003 XML 表格不在这里解析，{kept}。"
    if fmt == "csv":
        return f"CSV 表格不在这里解析，{kept}。"
    if fmt == "text":
        return f"纯文本文件不在这里解析，{kept}。"
    if fmt == "xls_html":
        # 不说「名字叫 .xls」：核对框从云端取回的文件按对象键命名、没有后缀（2026-10-04 复核）
        return f"这份文件内容其实是网页表格，不是真的 Excel，{kept}。"
    if fmt == "unknown":
        return f"认不出这是什么格式，{kept}，没有解析。"
    if fmt == "archive":
        # 2026-11-18：整包登记的压缩包（只登记档案那几条路）。读的时候拆开读（`content.read_content`）
        return f"这是一个压缩包，{kept}。"
    if fmt == "docx":
        return ("Word 里的表格结构读不出来（能力边界），只登记了全文供检索。"
                if registered else "Word 里的表格结构读不出来（能力边界），只读到了全文。")
    return f"「{fmt}」这种格式还不能自动解析，{kept}。"


_KIND_ZH = {"contract": "加工承揽合同", "material_list": "料单",
            "task_sheet": "生产任务单", "base_sheet": "底单",
            "customer_list": "客户资料表",
            "drawing": "图纸", "export": "本系统导出的文书"}

_FMT_ZH = {"pdf_text": "PDF（文字版）", "pdf_scan": "PDF（扫描件）", "xls": "Excel（xls）",
           "xlsx": "Excel（xlsx）", "docx": "Word", "dwg": "CAD 图纸（dwg）",
           "dxf": "CAD 图纸（dxf）", "image": "图片", "xls_html": "网页表格改名的假 xls",
           "unknown": "认不出的格式", "contract_pdf": "PDF（文字版）",
           "contract_xls": "Excel", "material_xls": "Excel", "task_pdf": "PDF（文字版）",
           # 2026-10-04 W09：导入按内容判档之后多出来的几档
           "pdf_vector": "PDF（矢量图纸）", "pdf_scan_marked": "PDF（扫描件，上面描过线）",
           "doc": "老版 Word（doc）", "csv": "CSV 表格", "text": "文本",
           "rtf": "RTF 文档", "xml_sheet": "Excel 2003 XML 表格",
           "archive": "压缩包",
           # 2026-12-12 补：总包订单包的表头 / 提料单（`importer._import_wl_doc`），原先面板上原样摆着代码
           "procure_plan_xls": "Excel", "glass_takeoff_xls": "Excel"}



# ---------------------------------------------------------------- 取

def order_readout(conn: sqlite3.Connection, order_id: int) -> list[dict]:
    """这一单名下每份文件**读出了什么**。返回逐份文件的条目，给核对面板用。

    每条：{"name": 文件名, "kind": 单据中文名, "fmt": 格式中文名, "parsed": 有没有解析,
          "reason": 没解析的原因, "rows": [(标签, 值文本), …]}

    「这一单有哪几份」只认 `customer_overview.order_file_rows`（2026-10-04 第五波 W21）：原先这里只认
    files.order_id，经任务单 / 料单 / 合同才挂上这一单的那份文件（一份任务单 PDF 采用了几单时
    files.order_id 是空的）面板上看不到，而资源页文件夹里列着它。本系统导出的文书照旧有意列出来
    （`include_outputs=True`，`_KIND_ZH` 里那句「本系统导出的文书」就是给它的）。
    单据中文名：`_KIND_ZH` 里有的用面板自己那几句，其余一律走 `doc_kind_zh`——台账、图纸文字清单、
    转格式产物、插件写进来的码原先都把英文码原样摆在面板上（铁律 6）；空码写「未分类」，与资源页一致。
    文件名走 `bll/ai/tools.name_of`（取法只此一份）。
    **快照是整份文件的，不是这一单的**（2026-10-04 复核记下）：一份 ERP 任务单 PDF 采用了几单时，
    它在每一单的面板上都列着，快照里「需方（客户）」取的是第一张有客户名的任务单、「任务单号」列的是
    整份 PDF 的全部——放在另一家客户那一单的面板上，需方可能是别家。这是有意的（资源页这一单的文件夹里
    列的就是这同一份文件），没有按单拆快照。
    """
    from bll.ai.tools import name_of
    from bll.store.customer_overview import doc_kind_zh, order_file_rows

    rows = order_file_rows(
        conn, int(order_id), include_outputs=True,
        columns="id, src_path, archive_path, oss_key, kind, doc_kind, parse_status, parsed_json")
    out: list[dict] = []
    for r in rows:
        name = name_of(r) or "（无文件名）"
        fmt = str(r["kind"] or "")
        doc_kind = str(r["doc_kind"] or "")
        parsed = str(r["parse_status"] or "") == "parsed"
        entry = {
            "file_id": int(r["id"]), "name": name,
            "kind": _KIND_ZH.get(doc_kind) or doc_kind_zh(doc_kind),
            "fmt": _FMT_ZH.get(fmt, fmt or "未知"),
            "parsed": parsed,
            "reason": "" if parsed else skip_reason(fmt, doc_kind=doc_kind),
            "rows": [],
        }
        snap = _load_snapshot(r["parsed_json"])
        if snap:
            entry["rows"] = [(_LABELS.get(k, k), _text(v))
                             for k, v in _shown_fields(snap.get("fields") or {}).items()]
        elif parsed:
            # 快照是 2026-09-08 才开始存的，之前导进来的文件没有。如实说，别装作读不出。
            entry["reason"] = "这份文件是本次改动之前导入的，没有留下逐项读数。"
        out.append(entry)
    return out


def _shown_fields(fields: dict) -> dict:
    """快照里要摆的那几格：老快照里的合同号不摆、老的「任务单号」摆成订单号（2026-10-23 只用订单号）。"""
    out: dict = {}
    for k, v in fields.items():
        if k in _RETIRED_KEYS:
            continue
        if k == "task_nos":
            k, v = "order_nos", (_order_nos(v if isinstance(v, list) else [v]) or None)
        out[k] = v
    return out


def contract_values(conn: sqlite3.Connection, order_id: int) -> dict:
    """合同上读出来的值，键形如 `contract.<字段>`，给表单预填用（`bll/forms._prefill_context`）。

    先取 `contracts` 表（那是入了库的正本），表里没有列的字段（提货方式、条款原文）
    再从这一单合同文件的 `files.parsed_json` 快照里补。
    **读不出来的键不放进字典**——这样表单才分得清「合同上没有」与「合同上是空的」。
    """
    out: dict = {}
    row = conn.execute(
        "SELECT file_id, supplier, order_date, delivery_date, total_area_m2,"
        " total_amount, deposit, balance_due FROM contracts WHERE order_id = ?"
        " ORDER BY id DESC LIMIT 1", (int(order_id),)).fetchone()
    if row is None:
        return out
    for key in ("supplier", "order_date", "delivery_date"):
        text = str(row[key] or "").strip()
        if text:
            out[f"contract.{key}"] = text
    for key in ("total_area_m2", "total_amount", "balance_due"):
        if row[key] is not None:
            out[f"contract.{key}"] = row[key]
    # 定金 0 = 这一单不收定金。合同表单那格的口径是「不收定金就都留空，别填 0」
    # （config/forms.yaml 的 hint），所以 0 不预填——填个 0 进去，文书上就成了
    # 「甲方应在合同签定后 0 天内支付定金 0 万元」，比空着更容易被当成真事。
    if row["deposit"] is not None and float(row["deposit"]) != 0:
        out["contract.deposit"] = row["deposit"]

    snap = _load_snapshot(_parsed_json_of(conn, row["file_id"]))
    for key in ("pickup_method", "terms_text", "project_name"):
        value = (snap.get("fields") or {}).get(key) if snap else None
        if isinstance(value, str) and value.strip():
            out[f"contract.{key}"] = value.strip()
    # 提货方式要**翻成表单认得的词**再给出去，翻不出来的就不给（宁可让人自己选）。
    # 合同上写的是「自提」「代办运输」，合同模板里只有方式1（甲方自提）/ 方式2（乙方送货），
    # 原词直接填进去，下游 `exports_contract._apply_delivery_mode` 只能二选一——
    # 「代办运输」本该是乙方送货，却会被印成「甲方自提，乙方负责装货」。
    # 正式合同上印错运输责任，比空着严重得多（铁律 1 / 3）。词表在 config/forms.yaml。
    raw = out.pop("contract.pickup_method", "")
    mapped = _delivery_mode_of(raw)
    if mapped:
        out["contract.pickup_method"] = mapped
    elif raw:
        # 翻不出来也别把它藏了：留给界面在「带不出来的原因」里说清合同上写的是什么
        out["_pickup_raw"] = raw
    return out


def _delivery_mode_of(raw: str) -> str:
    """合同上「提货方式」打的钩 → 表单「交货方式」的选项。翻不出来返回空串，**不猜**。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    try:
        from bll.config import load_forms_config

        table = ((load_forms_config() or {}).get("contract") or {}).get(
            "delivery_mode_from_contract") or {}
    except Exception:  # noqa: BLE001 - 读不到词表就当翻不出来，不猜
        return ""
    return str(table.get(text) or "").strip()


def _parsed_json_of(conn: sqlite3.Connection, file_id) -> str:
    if not file_id:
        return ""
    row = conn.execute("SELECT parsed_json FROM files WHERE id = ?",
                       (int(file_id),)).fetchone()
    return str(row["parsed_json"] or "") if row is not None else ""


def _load_snapshot(raw) -> dict:
    """脏 JSON / 空 '{}' 一律当没有快照——一条坏记录不该让整个面板打不开。"""
    try:
        data = json.loads(str(raw or "") or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) and data.get("fields") else {}


def _text(value) -> str:
    """快照里的原值 → 面板上的一行字。None = 没读出来。**不补默认值、不换算**。"""
    if value is None:
        return "未读出"
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, list):
        return "、".join(str(v) for v in value) if value else "未读出"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


# ---------------------------------------------------------------- 面板上那几行字（2026-10-26 网页版第 2 期挪来）
#
# 原先拼在 `ui/widgets/chat_form.ReadoutPanel` 里；网页版表单页摆同一个面板、说同一句，服务端 import 不了 Qt，
# 所以收进这里，电脑版面板转调，字一个没改。

#: 没读出来的那一格的值（`_text` 给 None 的写法；面板上那一行按它标灰）
NOT_READ = "未读出"


def readout_caption(entries: list[dict]) -> str:
    """面板头那一句：「从文件读出来的信息（N 份文件，其中 M 份没解析）」；一份文件都没有时照实说。"""
    if not entries:
        return "从文件读出来的信息（没有文件）"
    n_skip = sum(1 for e in entries if not e.get("parsed"))
    summary = f"从文件读出来的信息（{len(entries)} 份文件"
    return summary + (f"，其中 {n_skip} 份没解析）" if n_skip else "）")


def readout_title(entry: dict) -> str:
    """一份文件那一行：文件名　单据类型　格式　已解析 / 没有解析。"""
    state = "已解析" if entry.get("parsed") else "没有解析"
    return (f"{entry.get('name', '')}　{entry.get('kind', '')}　"
            f"{entry.get('fmt', '')}　{state}")


def readout_row(label: str, value: str) -> str:
    """一格读数那一行：「标签：值」（没读出来的值就是 `NOT_READ`）。"""
    return f"{label}：{value}"
