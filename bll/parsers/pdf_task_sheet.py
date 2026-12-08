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

ERP 新的两种打印版式（2026-12-07，`docs/车间/` 里王德石当天打的 19 份；原先这两种一行都读不出）
------------------------------------------------------------------------------------------
- 「任务单尺寸合并」= 成品那一张（同 ERP 直读读的 `/SellOrder/TaskLine`）：列序
  宽（弧长）|高|数量|面积|楼层编号|周长|流程卡|加工要求|备注，**没有订序**；「任务单单片明细表」= 半成品 A片 / B片
  各一页（标题「生产任务单（半成品 A片)」、号写成 JX261123009.1`A），楼层编号挪到流程卡后面。
- 列位不再写死：表头带里没有「订序」时，**照表头每个字的中心落在哪两条竖线之间定列**（只认穿过表头带的竖线，
  备注块那条短竖线不算），角色照表头的字认（`_ROLE_WORDS`）。**有「订序」的老版式照旧走 `_COL_BOUNDS`**，逐字不变。
- 没有订序：一行算明细 = 宽高里有一个是数、数量是整数；`seq` 留空。「备注」列接在加工要求后面（task_lines 不加列）；
  楼层编号、加工要求、备注三格同行词距大的补一个空格（「西邻3 C2阳光房西」原样）。
- 抬头多一个「内勤制单」（营运开单的人，不是业务员）：另存 `clerk`，**不进 `salesman`**——资源页检索栏的「业务员」
  下拉读的是 task_sheets.salesman，塞进去就把营运当成业务员列出来；原先它被吞进「项目名称」里。
- 合计行与备注正文的左边界照这一页的竖线取（尺寸合并那份备注正文从 40.5 起，老的 41.5 会切掉每行第一个字）。
- **单片页认出来、记 `semi_piece`（A / B…），号去掉「`A」**；它不是成品那张任务单：同一张单的尺寸合并与单片明细表一起导进来，
  `from_pdf` 按同号挑最新那份，单片那份就会顶掉成品那张（行数翻倍、宽高是单片的）。存库、核对框、重解析一律用
  `finished_only` 先筛掉（2026-12-07 用户拍板：单片这一轮不进车间草稿本）。
- **跨页的那一行 ERP 打两遍**：上一页末尾整行（带流程卡、图号），下一页开头再印一遍宽高编号、没有流程卡（真单 JX261205009.1
  第 1 / 2 页的 G05-036）。`parse_task_sheets` 把下一页开头那一行去掉（同一张单、同一片别、编号宽高数量一样、没有流程卡、
  没有订序才算）——不去的话这一片算两次，数量对不上合计。老版式的行都有订序，碰不到这一条。
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

import pdfplumber

from bll import dates
from bll.remarks.split import merge_wrapped_lines, parse_process_flow
from schemas.order import TaskLine, TaskSheet

# ---- 版式几何口径（ReportServer 模板固定值，依据页面竖向框线实测） -------------------
# 明细表列分界 x（pt）：订序|楼层编号|宽|高|数量|面积|周长|加工要求|流程卡
_COL_BOUNDS = (13.5, 52.5, 147.8, 193.5, 238.5, 278.2, 329.2, 380.2, 489.8, 578.2)
_REMARK_BODY_X = 41.5        # 备注正文左边界（竖框线 41.2；正文起 42.75，竖排标签末字 x0=34.5）
_TABLE_RIGHT_X = 578.2       # 表右框线
_LINE_TOL = 2.5              # 同一视觉行 top 聚类容差（同行两半实测差 ≤1.5pt）

_COLONS = "：:"
_TASK_NO_RE = re.compile(r"JX\d{9}\.\d+")
#: 单片明细表的号后面接「`A」「`B」（ERP 打印时用反引号接片别）
_TASK_NO_PIECE_RE = re.compile(r"(JX\d{9}\.\d+)[`'‘’´]([A-Za-z])")
_SEMI_TITLE_RE = re.compile(r"半成品")
_PAGE_NO_RE = re.compile(r"第\d+/\d+页")
_VERT_LABEL_CHARS = set("加工要求备注")

_HEADER_LABELS = (
    "客户名称", "项目名称", "业务员", "内勤制单", "制单日期", "交货日期", "包装方式",
    "质量等级", "产品名称", "工艺流程", "送货地址",
)

#: 单片页不当成品任务单存时，导入 / 核对框 / 重解析说的那一句
SEMI_SAID = "半成品单片明细（A片 / B片），没有当成品任务单存"

# 列的角色（新版式照表头的字认；老版式的 `_COL_BOUNDS` 顺序就是 _LEGACY_ROLES）
_SEQ, _GLASS, _W, _H, _QTY, _AREA, _PERIM, _REQ, _FLOW, _NOTE = (
    "seq", "glass", "w", "h", "qty", "area", "perim", "req", "flow", "note")
_LEGACY_ROLES = (_SEQ, _GLASS, _W, _H, _QTY, _AREA, _PERIM, _REQ, _FLOW)
#: 表头的字 → 角色（按开头认；「宽（弧长）」认作宽）
_ROLE_WORDS = (("订序", _SEQ), ("楼层", _GLASS), ("宽", _W), ("高", _H), ("数量", _QTY), ("面积", _AREA),
               ("周长", _PERIM), ("加工", _REQ), ("流程", _FLOW), ("备注", _NOTE))


@dataclass(frozen=True)
class _Layout:
    """一页明细表的列位：`bounds` 是列分界（升序），第 i 列在 bounds[i]～bounds[i+1] 之间、角色是 `roles[i]`
    （空串 = 这一列不认）。`total_x`：「合计」两个字落在它左边才算合计行；`remark_x`：备注正文的左边界。"""

    bounds: tuple
    roles: tuple
    total_x: float
    remark_x: float
    right_x: float
    legacy: bool = False

    def column(self, x0: float):
        idx = bisect_right(self.bounds, x0 + 1.0) - 1
        if 0 <= idx < len(self.bounds) - 1:
            return self.roles[idx] or None
        return None


_LEGACY = _Layout(bounds=_COL_BOUNDS, roles=_LEGACY_ROLES, total_x=_COL_BOUNDS[2],   # 「合计」落在宽那一列之前
                  remark_x=_REMARK_BODY_X, right_x=_TABLE_RIGHT_X, legacy=True)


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


def _split_columns(words: list[dict], layout: _Layout = _LEGACY) -> dict[str, list[dict]]:
    """明细带内的词按列位分列（x0 容差 +1pt；出界的、不认的列忽略），键是列的角色。"""
    cells: dict[str, list[dict]] = {}
    for w in words:
        role = layout.column(w["x0"])
        if role is not None:
            cells.setdefault(role, []).append(w)
    return cells


def _detail_line(cells: dict[str, list[dict]], layout: _Layout = _LEGACY) -> TaskLine | None:
    """明细行：老版式订序列为纯数字才算；新版式（没有订序）宽高里有一个是数、数量是整数才算。
    面积/周长按 qty 归一到每片（契约口径 ㎡/片、m/片）。"""
    seq_text = _join_cell(cells.get(_SEQ, []))
    qty = _to_int(_join_cell(cells.get(_QTY, [])))
    width = _to_float(_join_cell(cells.get(_W, [])))
    height = _to_float(_join_cell(cells.get(_H, [])))
    if layout.legacy or _SEQ in layout.roles:
        if not re.fullmatch(r"\d+", seq_text):
            return None
        seq = int(seq_text)
    else:
        if qty is None or (width is None and height is None):
            return None
        seq = None
    area = _to_float(_join_cell(cells.get(_AREA, [])))
    perim = _to_float(_join_cell(cells.get(_PERIM, [])))
    if qty is not None and qty > 1:
        if area is not None:
            area = round(area / qty, 2)
        if perim is not None:
            perim = round(perim / qty, 2)
    spaced = not layout.legacy   # 新版式：楼层编号里本来就有空格（「西邻3 C2阳光房西」）
    req = _join_cell(cells.get(_REQ, []), gap_space=True)
    note = _join_cell(cells.get(_NOTE, []), gap_space=True)
    return TaskLine(
        seq=seq,
        glass_no=_join_cell(cells.get(_GLASS, []), gap_space=spaced),
        width_mm=width,
        height_mm=height,
        qty=qty,
        area_m2=area,
        perimeter_m=perim,
        process_req=" ".join(t for t in (req, note) if t),
        flow_card=_join_cell(cells.get(_FLOW, [])),
    )


def _verticals(page, y0: float, y1: float) -> list[float]:
    """穿过 y0～y1 这一带的竖线的 x（升序、1.5pt 内去重）。细高的 rect 一并算。"""
    xs: list[float] = []
    for ln in page.lines:
        if abs(ln["x0"] - ln["x1"]) <= 1.0 and ln["top"] <= y0 + 1.0 and ln["bottom"] >= y1 - 1.0:
            xs.append((ln["x0"] + ln["x1"]) / 2)
    for rc in page.rects:
        if rc["x1"] - rc["x0"] <= 1.5 and rc["top"] <= y0 + 1.0 and rc["bottom"] >= y1 - 1.0:
            xs.append((rc["x0"] + rc["x1"]) / 2)
    xs.sort()
    merged: list[float] = []
    for x in xs:
        if not merged or x - merged[-1] > 1.5:
            merged.append(x)
    return merged


def _role_of(text: str) -> str:
    text = (text or "").strip()
    for word, role in _ROLE_WORDS:
        if text.startswith(word):
            return role
    return ""


def _derived_layout(page, header_words: list[dict], y0: float, y1: float) -> _Layout | None:
    """没有订序的新版式：照表头每个字的中心落在哪两条竖线之间定列。宽 / 高 / 数量三列认不全就交回 None。"""
    bounds = _verticals(page, y0, y1)
    if len(bounds) < 4:
        return None
    roles = [""] * (len(bounds) - 1)
    for w in header_words:
        role = _role_of(w["text"])
        if not role:
            continue
        idx = bisect_right(bounds, (w["x0"] + w["x1"]) / 2) - 1
        if 0 <= idx < len(roles) and not roles[idx]:
            roles[idx] = role
    if not {_W, _H, _QTY} <= set(roles):
        return None
    # 备注块那条短竖线（只在表下面、不穿过表头）：正文从它右边起
    left_short = [ln["x0"] for ln in page.lines
                  if abs(ln["x0"] - ln["x1"]) <= 1.0 and ln["top"] > y1 and bounds[0] + 5 < ln["x0"] < bounds[1] - 1.0]
    remark_x = (max(left_short) + 0.3) if left_short else _REMARK_BODY_X
    # 「合计」两个字印在第一列里（尺寸合并那份第一列是宽）
    return _Layout(bounds=tuple(bounds), roles=tuple(roles), total_x=bounds[1],
                   remark_x=remark_x, right_x=bounds[-1])


def finished_only(sheets) -> tuple[list, int]:
    """去掉单片页（`semi_piece` 不空）：交回 (成品那几页, 去掉了几页)。存库、核对框、重解析都先过它。"""
    kept = [s for s in sheets if not str(getattr(s, "semi_piece", "") or "")]
    return kept, len(list(sheets)) - len(kept)


def _remark_lines(chars: list[dict], y0: float, y1: float, layout: _Layout = _LEGACY) -> list[str]:
    """备注带正文逐行取出（chars 级、x0≥备注正文左边界，剔竖排标签），保持行序。"""
    sel = [
        c for c in chars
        if layout.remark_x <= c["x0"] < layout.right_x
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

    # 任务单号：全页正则扫（顶带右上）；单片明细表的号接「`A」，号照取、片别记下
    title_words: set[int] = set()
    for w in words:
        m = _TASK_NO_RE.fullmatch(w["text"])
        piece = _TASK_NO_PIECE_RE.fullmatch(w["text"])
        if m or piece:
            sheet.task_no = (m or piece).group(1 if piece else 0)
            if piece:
                sheet.semi_piece = piece.group(2).upper()
            title_words.add(id(w))
            break
    # 标题「生产任务单（半成品 A片)」被拆成两个词：带「生产任务单」的那个与同一行的「A片)」都是标题，不进抬头字段
    for w in words:
        if "生产任务单" not in w["text"]:
            continue
        title_words.add(id(w))
        piece_words = [v for v in words if abs(v["top"] - w["top"]) <= _LINE_TOL
                       and re.fullmatch(r"[A-Za-z]片[)）]?", v["text"])]
        title_words.update(id(v) for v in piece_words)
        if _SEMI_TITLE_RE.search(w["text"]) and not sheet.semi_piece:
            sheet.semi_piece = piece_words[0]["text"][0].upper() if piece_words else "?"

    # 表头带定位：老版式含「订序」与「流程卡」；新版式（ERP 尺寸合并 / 单片明细表）没有订序，认「流程卡」+「宽」
    header_band = None
    legacy = True
    for idx in sorted(band_words):
        text = "".join(w["text"] for w in band_words[idx])
        if "流程卡" in text and "订序" in text:
            header_band = idx
            break
        if "流程卡" in text and any(w["text"].startswith("宽") for w in band_words[idx]):
            header_band, legacy = idx, False
            break

    # 单头字段：表头带之前的各带做「标签：值」提取（顶带先剔抬头/标题/单号词）
    fields: dict[str, str] = {}
    head_range = sorted(band_words) if header_band is None else [i for i in sorted(band_words) if i < header_band]
    for idx in head_range:
        ws = [
            w for w in band_words[idx]
            if id(w) not in title_words
            and "生产任务单" not in w["text"]
            and "玻璃有限责任公司" not in w["text"]
            and not _TASK_NO_RE.fullmatch(w["text"])
        ]
        for lab, val in _extract_fields(ws, _HEADER_LABELS).items():
            fields.setdefault(lab, val)

    sheet.quality_grade = fields.get("质量等级", "")
    sheet.customer = fields.get("客户名称", "")
    sheet.project_name = fields.get("项目名称", "")
    sheet.salesman = fields.get("业务员", "")
    sheet.clerk = fields.get("内勤制单", "")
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

    layout = _LEGACY
    if not legacy:
        hy0 = boundaries[header_band]
        hy1 = boundaries[header_band + 1] if header_band + 1 < len(boundaries) else float(page.height)
        layout = _derived_layout(page, band_words[header_band], hy0, hy1)
        if layout is None:
            return sheet  # 表头认不全（宽 / 高 / 数量少了一列）：如实只留单头

    # 竖排「加工要求/备注」标签字的纵向位置（备注带识别用）
    vlabel_centers = [
        (c["top"] + c["bottom"]) / 2
        for c in chars
        if c["x0"] < layout.remark_x and c["text"] in _VERT_LABEL_CHARS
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

        if any(w["text"].strip() == "合计" and w["x0"] < layout.total_x for w in ws):
            cells = _split_columns([w for w in ws if w["text"].strip() != "合计"], layout)
            sheet.total_qty = _to_int(_join_cell(cells.get(_QTY, [])))
            sheet.total_area_m2 = _to_float(_join_cell(cells.get(_AREA, [])))
            sheet.total_perimeter_m = _to_float(_join_cell(cells.get(_PERIM, [])))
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
            remark_line_texts.extend(_remark_lines(chars, y0, y1, layout))
            continue
        line = _detail_line(_split_columns(ws, layout), layout)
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
    _drop_straddled_rows(sheets)
    return sheets


def _drop_straddled_rows(sheets: list[TaskSheet]) -> None:
    """跨页的那一行 ERP 在下一页开头再印一遍（没有流程卡、没有订序）：去掉下一页的那一份（见文件头）。"""
    for prev, cur in zip(sheets, sheets[1:]):
        if not prev.lines or not cur.lines or not prev.task_no:
            continue
        if (cur.task_no, cur.semi_piece) != (prev.task_no, prev.semi_piece):
            continue
        last, first = prev.lines[-1], cur.lines[0]
        if first.seq is not None or first.flow_card or not last.flow_card:
            continue
        if (first.glass_no, first.width_mm, first.height_mm, first.qty) == (
                last.glass_no, last.width_mm, last.height_mm, last.qty):
            del cur.lines[0]
