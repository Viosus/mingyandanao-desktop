"""生产任务单（成品）PDF 解析器 —— samples/ReportServer.pdf 版式（ERP ReportServer 导出）。

定位：每页一张「生产任务单（成品）」，产出 schemas.order.TaskSheet / TaskLine。
入口：parse_task_sheets(path) 全量解析；parse_task_sheet_page(page, page_no) 解析单页。
备注续行合并与工艺流程拆分复用 bll.remarks.split（merge_wrapped_lines / parse_process_flow）。

版式口径（2026-08-26 对 380 页实测拍板）：
- A4 竖版 595.28×841.89pt，单字体 SimSun。页面自上而下：公司抬头 / 质量等级+标题+任务单号 /
  客户名称+项目名称+业务员 / 制单日期+交货日期+包装方式 / 产品名称（可折 1-3 行）/ 工艺流程 /
  明细表（订序…流程卡）/ 合计行 / 加工要求·备注块 / 送货地址 / 打印时间 / 分架人+打印人+页码。
- 页面画有横向框线（page.lines），是行分带的唯一可靠依据：单元格内容垂直居中，长内容
  （流程卡几十个号、楼层编号折行）同时出现在锚行上方与下方，按「最近锚行」或「锚行中点」
  分派都会错（页 206 实证：订序10 的流程卡 157-216 占 15 行、订序7 的 217 段起点离上一锚行更近），
  必须按相邻两条横线围成的带聚合成一行。
- 明细表纵向分界 x（pt）：13.5/52.5/147.8/193.5/238.5/278.2/329.2/380.2/489.8/578.2，对应
  订序/楼层编号/宽/高/数量/面积/周长/加工要求/流程卡。分列按固定 x 边带、不读表头文本，
  天然兼容表头的两种渲染变体（380 页词级签名实测一致，仅字符级渲染有别）。
- 面积/周长列是「行合计」口径（数量×单片；页 206 订序10：qty=60、面积 441.13=60×7.35 实证）；
  契约 TaskLine.area_m2/perimeter_m 为「每片」口径 → qty≥1 时除以数量、保留 2 位。合计行原文照存。
- 备注块：「加工要求/备注」为竖排标签（chars x0<41.5，竖框线 41.2 是边界），正文 x0≥42.75。
  extract_words 会把标签末字与正文黏成一词（页 1「注中空：…」x0=34.5），故备注块必须按 chars
  过滤 x0≥41.5 后按 top 聚行，再交给 merge_wrapped_lines 合并续行（约 38 全角字符硬换行）。
- 跨页任务：一张任务单可跨 2-3 页（页 35-37、205-207 等），每页均带完整单头与表头；续页可能
  只有明细（无合计），或只有备注+送货地址（无明细无合计）。本解析器按「一页一 TaskSheet」
  如实输出、不跨页合并；读不出的字段留默认值，绝不编数（铁律 3）。

踩坑（2026-08-26）：
- 标签词与值词 top 可差 1.5pt（产品名称值 118.5 vs 标签 120.0），同一明细行两半 top 差 1.5pt
  （页 4：宽高在 189.0、其余在 190.5）——按框线分带后自然归并，无需 top 容差魔法。
- 包装方式/项目名称的值会在标签行上下折行（页 206「防雨膜+标准木箱（无中文」+「）」），
  按「本标签 x0 右侧、下一标签 x0 左侧」区间收词、（行簇, x0）序拼接。
- 顶带同时含公司抬头、标题、任务单号与质量等级，须先剔除标题/抬头/JX 单号词再做标签切分。
- 打印时间的时分被渲染拆到不同 top（「12:」与「14」），不入契约，忽略。

日期（2026-10-04 第五波 W21）：制单 / 交货日期认法只认 `bll/dates.parse` 一份——原先这里的正则不许
空格，厂里自己那种「2026 年 08月 14日」原样存进库（不是 ISO，与合同比抬头时会报假的对不上）。
年份只认四位；**认不出照旧按原文如实保留**（不编）。
"""

from __future__ import annotations

import re
from bisect import bisect_right
from pathlib import Path

import pdfplumber

from bll import dates
from bll.remarks.split import merge_wrapped_lines, parse_process_flow
from schemas.order import TaskLine, TaskSheet

# ---- 版式几何口径（ReportServer 模板固定值，依据页面竖向框线实测） -------------------
# 明细表列分界 x（pt）：订序|楼层编号|宽|高|数量|面积|周长|加工要求|流程卡
_COL_BOUNDS = (13.5, 52.5, 147.8, 193.5, 238.5, 278.2, 329.2, 380.2, 489.8, 578.2)
_COL_SEQ, _COL_GLASS, _COL_W, _COL_H, _COL_QTY, _COL_AREA, _COL_PERIM, _COL_REQ, _COL_FLOW = range(9)
_REMARK_BODY_X = 41.5        # 备注正文左边界（竖框线 41.2；正文起 42.75，竖排标签末字 x0=34.5）
_TABLE_RIGHT_X = 578.2       # 表右框线
_LINE_TOL = 2.5              # 同一视觉行 top 聚类容差（同行两半实测差 ≤1.5pt）

_COLONS = "：:"
_TASK_NO_RE = re.compile(r"JX\d{9}\.\d+")
_INT_RE = re.compile(r"\d+")
_PAGE_NO_RE = re.compile(r"第\d+/\d+页")
_VERT_LABEL_CHARS = set("加工要求备注")

_HEADER_LABELS = (
    "客户名称", "项目名称", "业务员", "制单日期", "交货日期", "包装方式",
    "质量等级", "产品名称", "工艺流程", "送货地址",
)


# ---- 基础小件 ------------------------------------------------------------------------

def _to_float(text: str) -> float | None:
    text = text.replace(",", "").strip()
    try:
        return float(text)
    except ValueError:
        return None


def _to_int(text: str) -> int | None:
    val = _to_float(text)
    return int(val) if val is not None and float(val).is_integer() else None


def _iso_date(text: str) -> str:
    """日期转 ISO；认 2026-08-01 / 2026/8/1 / 2026年8月1日（带空格也认，走 `bll/dates.parse`）；
    转不出按原文如实保留。"""
    got = dates.parse(text)
    return dates.iso(got) if got is not None else text.strip()


def _order_lines(words: list[dict]) -> list[list[dict]]:
    """词按 top 聚成视觉行（容差 _LINE_TOL，锚定行首词 top），行内按 x0 排序。"""
    out: list[tuple[float, list[dict]]] = []
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if out and w["top"] - out[-1][0] <= _LINE_TOL:
            out[-1][1].append(w)
        else:
            out.append((w["top"], [w]))
    return [sorted(group, key=lambda w: w["x0"]) for _, group in out]


def _join_cell(words: list[dict], gap_space: bool = False) -> str:
    """单元格词拼文本：折行按（行簇, x0）序直拼；gap_space=同行词距>3pt 时补一个空格
    （加工要求列有 404.2 子分隔线，「层一」与「图号：…」是两个子格）。"""
    parts: list[str] = []
    for line in _order_lines(words):
        prev = None
        for w in line:
            if gap_space and prev is not None and w["x0"] - prev["x1"] > 3:
                parts.append(" ")
            parts.append(w["text"])
            prev = w
    return "".join(parts).strip()


def _find_label(text: str, labels: tuple[str, ...] | list[str]) -> tuple[str, str] | None:
    """词文本是否以「标签＋冒号」开头。返回 (标签, 冒号后内联值)；不匹配返回 None。"""
    for lab in sorted(labels, key=len, reverse=True):
        for colon in _COLONS:
            prefix = lab + colon
            if text.startswith(prefix):
                return lab, text[len(prefix):]
    return None


def _extract_fields(words: list[dict], labels: tuple[str, ...] | list[str]) -> dict[str, str]:
    """带内「标签：值」提取。同带多标签按 x0 切分区间；值折行按（行簇, x0）序拼接。"""
    occurrences: list[tuple[float, dict, str, str]] = []
    for w in words:
        hit = _find_label(w["text"], labels)
        if hit is not None:
            occurrences.append((w["x0"], w, hit[0], hit[1]))
    if not occurrences:
        return {}
    occurrences.sort(key=lambda o: o[0])
    label_ids = {id(o[1]) for o in occurrences}
    fields: dict[str, str] = {}
    for i, (x0, _w, lab, inline) in enumerate(occurrences):
        hi = occurrences[i + 1][0] - 2 if i + 1 < len(occurrences) else float("inf")
        frags = [w for w in words if id(w) not in label_ids and x0 < w["x0"] < hi]
        fields[lab] = (inline + _join_cell(frags)).strip()
    return fields


# ---- 行分带（页面横向框线） -----------------------------------------------------------

def _hrule_tops(page) -> list[float]:
    """页面横向框线 top 列表（升序、1.5pt 内去重）。细扁 rect 一并算作线。"""
    tops: list[float] = []
    for ln in page.lines:
        if abs(ln["top"] - ln["bottom"]) <= 1.0:
            tops.append(ln["top"])
    for rc in page.rects:
        if rc["bottom"] - rc["top"] <= 1.5:
            tops.append(rc["top"])
    tops.sort()
    merged: list[float] = []
    for t in tops:
        if not merged or t - merged[-1] > 1.5:
            merged.append(t)
    return merged


def _band_index(boundaries: list[float], center_y: float) -> int:
    return bisect_right(boundaries, center_y) - 1


def _split_columns(words: list[dict]) -> dict[int, list[dict]]:
    """明细带内的词按固定 x 边带分列（x0 容差 +1pt；出界的忽略）。"""
    cells: dict[int, list[dict]] = {}
    for w in words:
        idx = bisect_right(_COL_BOUNDS, w["x0"] + 1.0) - 1
        if 0 <= idx < len(_COL_BOUNDS) - 1:
            cells.setdefault(idx, []).append(w)
    return cells


def _detail_line(cells: dict[int, list[dict]]) -> TaskLine | None:
    """明细行：订序列为纯数字才算；面积/周长按 qty 归一到每片（契约口径 ㎡/片、m/片）。"""
    seq_text = _join_cell(cells.get(_COL_SEQ, []))
    if not re.fullmatch(r"\d+", seq_text):
        return None
    qty = _to_int(_join_cell(cells.get(_COL_QTY, [])))
    area = _to_float(_join_cell(cells.get(_COL_AREA, [])))
    perim = _to_float(_join_cell(cells.get(_COL_PERIM, [])))
    if qty is not None and qty > 1:
        if area is not None:
            area = round(area / qty, 2)
        if perim is not None:
            perim = round(perim / qty, 2)
    return TaskLine(
        seq=int(seq_text),
        glass_no=_join_cell(cells.get(_COL_GLASS, [])),
        width_mm=_to_float(_join_cell(cells.get(_COL_W, []))),
        height_mm=_to_float(_join_cell(cells.get(_COL_H, []))),
        qty=qty,
        area_m2=area,
        perimeter_m=perim,
        process_req=_join_cell(cells.get(_COL_REQ, []), gap_space=True),
        flow_card=_join_cell(cells.get(_COL_FLOW, [])),
    )


def _remark_lines(chars: list[dict], y0: float, y1: float) -> list[str]:
    """备注带正文逐行取出（chars 级、x0≥_REMARK_BODY_X，剔竖排标签），保持行序。"""
    sel = [
        c for c in chars
        if _REMARK_BODY_X <= c["x0"] < _TABLE_RIGHT_X
        and y0 <= (c["top"] + c["bottom"]) / 2 < y1
    ]
    lines: list[tuple[float, list[dict]]] = []
    for c in sorted(sel, key=lambda c: (c["top"], c["x0"])):
        if lines and c["top"] - lines[-1][0] <= _LINE_TOL:
            lines[-1][1].append(c)
        else:
            lines.append((c["top"], [c]))
    return [
        "".join(c["text"] for c in sorted(group, key=lambda c: c["x0"])).strip()
        for _, group in lines
    ]


# ---- 单页解析 ------------------------------------------------------------------------

def parse_task_sheet_page(page, page_no: int) -> TaskSheet:
    """解析 pdfplumber 单页为 TaskSheet。读不出的字段留默认值，不猜不编。"""
    sheet = TaskSheet(page_no=page_no)
    words = page.extract_words()
    if not words:
        return sheet
    chars = page.chars

    # 行分带：框线 + 页顶/页底哨兵
    boundaries = [0.0, *_hrule_tops(page), float(page.height)]
    band_words: dict[int, list[dict]] = {}
    for w in words:
        idx = _band_index(boundaries, (w["top"] + w["bottom"]) / 2)
        band_words.setdefault(idx, []).append(w)

    # 任务单号：全页正则扫（顶带右上）
    for w in words:
        m = _TASK_NO_RE.fullmatch(w["text"])
        if m:
            sheet.task_no = m.group(0)
            break

    # 表头带定位（含「订序」与「流程卡」的带）
    header_band = None
    for idx in sorted(band_words):
        text = "".join(w["text"] for w in band_words[idx])
        if "订序" in text and "流程卡" in text:
            header_band = idx
            break

    # 单头字段：表头带之前的各带做「标签：值」提取（顶带先剔抬头/标题/单号词）
    fields: dict[str, str] = {}
    head_range = sorted(band_words) if header_band is None else [i for i in sorted(band_words) if i < header_band]
    for idx in head_range:
        ws = [
            w for w in band_words[idx]
            if "生产任务单" not in w["text"]
            and "玻璃有限责任公司" not in w["text"]
            and not _TASK_NO_RE.fullmatch(w["text"])
        ]
        for lab, val in _extract_fields(ws, _HEADER_LABELS).items():
            fields.setdefault(lab, val)

    sheet.quality_grade = fields.get("质量等级", "")
    sheet.customer = fields.get("客户名称", "")
    sheet.project_name = fields.get("项目名称", "")
    sheet.salesman = fields.get("业务员", "")
    sheet.order_date = _iso_date(fields.get("制单日期", ""))
    sheet.delivery_date = _iso_date(fields.get("交货日期", ""))
    sheet.packaging = fields.get("包装方式", "")
    sheet.product_name = fields.get("产品名称", "")
    sheet.process_flow = parse_process_flow(fields.get("工艺流程", ""))

    # 分架人/打印人：整页词级前缀扫（值与标签渲染为同一词）
    for w in words:
        hit = _find_label(w["text"], ("分架人", "打印人"))
        if hit is None:
            continue
        lab, inline = hit
        if lab == "分架人" and not sheet.rack_person:
            sheet.rack_person = inline.strip()
        elif lab == "打印人" and not sheet.printer:
            sheet.printer = inline.strip()

    if header_band is None:
        return sheet  # 版式异常：如实只留单头

    # 竖排「加工要求/备注」标签字的纵向位置（备注带识别用）
    vlabel_centers = [
        (c["top"] + c["bottom"]) / 2
        for c in chars
        if c["x0"] < _REMARK_BODY_X and c["text"] in _VERT_LABEL_CHARS
    ]

    remark_line_texts: list[str] = []
    saw_totals = False
    saw_addr_or_footer = False
    for idx in sorted(band_words):
        if idx <= header_band:
            continue
        ws = band_words[idx]
        y0, y1 = boundaries[idx], boundaries[idx + 1] if idx + 1 < len(boundaries) else float(page.height)
        text_join = "".join(w["text"] for w in ws)

        if any(w["text"].strip() == "合计" and w["x0"] < _COL_BOUNDS[_COL_W] for w in ws):
            cells = _split_columns(ws)
            sheet.total_qty = _to_int(_join_cell(cells.get(_COL_QTY, [])))
            sheet.total_area_m2 = _to_float(_join_cell(cells.get(_COL_AREA, [])))
            sheet.total_perimeter_m = _to_float(_join_cell(cells.get(_COL_PERIM, [])))
            saw_totals = True
            continue
        if any(_find_label(w["text"], ("送货地址",)) for w in ws):
            sheet.delivery_address = _extract_fields(ws, ("送货地址",)).get("送货地址", "")
            saw_addr_or_footer = True
            continue
        if "打印时间" in text_join or _PAGE_NO_RE.search(text_join) or any(
            _find_label(w["text"], ("分架人", "打印人")) for w in ws
        ):
            saw_addr_or_footer = True
            continue
        if any(y0 <= cy < y1 for cy in vlabel_centers) or (saw_totals and not saw_addr_or_footer):
            remark_line_texts.extend(_remark_lines(chars, y0, y1))
            continue
        line = _detail_line(_split_columns(ws))
        if line is not None:
            sheet.lines.append(line)

    sheet.remark_raw = merge_wrapped_lines(remark_line_texts)
    return sheet


def parse_task_sheets(path: str | Path) -> list[TaskSheet]:
    """全量解析：每页一张 TaskSheet，页序即列表序（page_no 从 1 起）。"""
    path = Path(path)
    sheets: list[TaskSheet] = []
    with pdfplumber.open(str(path)) as pdf:
        for page_no, page in enumerate(pdf.pages, 1):
            sheet = parse_task_sheet_page(page, page_no)
            sheet.source_file = str(path)
            sheets.append(sheet)
            if hasattr(page, "flush_cache"):
                page.flush_cache()  # 380 页不清缓存会吃满内存
    return sheets
