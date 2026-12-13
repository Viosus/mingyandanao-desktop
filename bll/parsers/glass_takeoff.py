"""玻璃提料单解析器（总包订单包里的「…提料单.xls / .pdf」，2026-12）。

版式照 2026-12 中融驻场时拿到的一家总包 37 个订单包逐格实测（样本在 `docs/案例1-五局-正奇未来城/`）：
- 抬头三行：「玻 璃 提 料 单」标题；「工程名称/工程编号/对应图纸编号/配套表」标签行；
  「项目名称/提料单编号/应用部位/共 N 页，第 M 页」标签行（标签与值同格或右邻格）；
- 明细表头两行：主行「序号/玻璃编号/加工图/外片尺寸/数量（块）/玻璃配置/铝合金U槽/面积（m2）/发运地/备注」，
  次行「W/×/H」「理论/备料/总数」「单块玻璃数量/总数/U槽长度」「单块面积/合计面积」——**列位置按文字动态定位**；
- 明细行：序号是数字、或玻璃编号非空；行尾「玻璃需均质处理」重复折进备注列；
- 表尾：「本页合计」（数量与面积）→「技术要求」多行 → 索引/变更单号/更改签字 → 设计/校对/审核/批准；
- 同文件可能另带「Sheet1」那种 ITEM/加工图/W/H/玻璃配置/u槽数量/计数 的原始提料表——没有「发运地」表头，跳过。

铁律 3：读不出就留空，不编数；数字保源值不四舍五入。

2026-12-12 细化：提料单编号不认哪一家的前缀（原先先找那个项目的编号前缀，写死在代码里），「提料单编号」后面紧跟的
那一截就是它，后面紧跟的是别的标签（这一格空着）就留空；开表按内容（`procure_plan._open`，云端取回的文件可能没有后缀）；
pydantic 字段写 `Optional` / `List`（Win7 那套 Python 3.8 上不靠 eval_type_backport 也认得）。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Optional

from pydantic import BaseModel, Field

from bll.parsers.procure_plan import _open, _row_text, _Sheet

_HEADER_KEYS = [
    ("序号", "seq"),
    ("玻璃编号", "glass_no"),
    ("加工图", "drawing_no"),
    ("玻璃配置", "product_config"),
    ("铝合金U槽", "u_group"),
    ("发运地", "dispatch"),
    ("备注", "remark"),
]
#: 次行子表头关键词 -> 逻辑列名（W/×/H 属于「外片尺寸」组，理论/备料/总数 属于「数量」组）
_SUB_KEYS = [
    ("单块玻璃数量", "u_qty_per"),
    ("U槽长度", "u_len_mm"),
    ("单块面积", "piece_area_m2"),
    ("合计面积", "total_area_m2"),
]

_PAGE_RE = re.compile(r"共\s*(\d+)\s*页[，,、\s]*第\s*(\d*)\s*页")
#: 抬头标签行上「项目名称」值要截到下一个标签为止（同一行还有 提料单编号/应用部位 等标签值对）
_NEXT_LABEL = r"(?:提料单编号|应用部位|工程编号|工程名称|对应图纸编号|配套表|共\s*\d+\s*页)"
#: 「提料单编号」后面紧跟的那一截（不认哪一家的前缀）；紧跟的是别的标签 = 这一格空着，不拿下一个标签当编号；
#: 和下一个标签挤在一格里的截到标签前
_TAKEOFF_NO_RE = re.compile(rf"提料单编号[:：]?\s*(?!{_NEXT_LABEL})(\S+?)(?=\s|{_NEXT_LABEL}|$)")


class TakeoffLine(BaseModel):
    """提料单明细行（一块玻璃编号一行；尚未入契约名册）。"""

    seq: Optional[int] = None
    glass_no: str = ""
    drawing_no: str = ""                     # 玻璃加工图编号
    width_mm: Optional[float] = None         # 外片尺寸 W
    height_mm: Optional[float] = None        # 外片尺寸 H
    qty_theory: Optional[int] = None         # 理论数量
    qty_spare: Optional[int] = None          # 备料数量
    qty_total: Optional[int] = None          # 总数
    product_config: str = ""                 # 玻璃配置原文（含色号）
    u_qty_per: Optional[int] = None          # 单块玻璃 U 槽数量
    u_total: Optional[int] = None            # U 槽总数
    u_len_mm: Optional[float] = None         # U 槽长度
    piece_area_m2: Optional[float] = None    # 单块面积
    total_area_m2: Optional[float] = None    # 合计面积
    dispatch: str = ""                       # 发运地（原文照抄，写代号的照代号，不翻译）
    remark: str = ""                         # 备注（含「玻璃需均质处理」）


class GlassTakeoff(BaseModel):
    """一份玻璃提料单读出的内容。"""

    source_file: str = ""
    project_name: str = ""                   # 项目名称（如「1A#1F~6F」）
    takeoff_no: str = ""                     # 提料单编号
    application: str = ""                    # 应用部位
    page_info: str = ""                      # 「共 N 页，第 M 页」原文
    lines: List[TakeoffLine] = Field(default_factory=list)
    total_qty: Optional[int] = None          # 本页合计·数量
    total_area_m2: Optional[float] = None    # 本页合计·面积
    tech_notes: List[str] = Field(default_factory=list)  # 技术要求逐条
    warnings: List[str] = Field(default_factory=list)


def _find_header(sheet: _Sheet) -> tuple[int, dict[str, int], dict[str, int]] | None:
    """定位主表头行与次行子表头，回 (主表头行, 主列映射, 子列映射)；找不到返回 None。"""
    for r in range(min(sheet.nrows, 12)):
        texts = {c: re.sub(r"\s+", "", sheet.text(r, c)) for c in range(sheet.ncols)}
        joined = "".join(texts.values())
        if "玻璃编号" not in joined or "发运地" not in joined:
            continue
        cols: dict[str, int] = {}
        for c, t in texts.items():
            if not t:
                continue
            for key, name in _HEADER_KEYS:
                if key in t and name not in cols:
                    cols[name] = c
                    break
        if "glass_no" not in cols or "dispatch" not in cols:
            continue
        sub_texts = {c: re.sub(r"\s+", "", sheet.text(r + 1, c)) for c in range(sheet.ncols)}
        subs: dict[str, int] = {}
        for c, t in sub_texts.items():
            if not t:
                continue
            for key, name in _SUB_KEYS:
                if t == key and name not in subs:
                    subs[name] = c
                    break
        # 外片尺寸组：次行 W / × / H
        w_c = next((c for c, t in sub_texts.items() if t == "W"), None)
        h_c = next((c for c, t in sub_texts.items() if t == "H"), None)
        if w_c is not None and h_c is not None:
            subs["width_mm"], subs["height_mm"] = w_c, h_c
        # 数量组：次行 理论 / 备料 / 总数（U 槽组的「总数」更靠右，取备料之后第一列）
        th = next((c for c, t in sub_texts.items() if t == "理论"), None)
        sp = next((c for c, t in sub_texts.items() if t == "备料"), None)
        if th is not None and sp is not None:
            subs["qty_theory"], subs["qty_spare"] = th, sp
            tot = next((c for c, t in sub_texts.items() if t == "总数" and c > sp), None)
            if tot is not None:
                subs["qty_total"] = tot
        # U 槽组的「总数」：单块玻璃数量之后第一列
        u_per = subs.get("u_qty_per")
        if u_per is not None:
            u_tot = next((c for c, t in sub_texts.items() if t == "总数" and c > u_per), None)
            if u_tot is not None:
                subs["u_total"] = u_tot
        return r, cols, subs
    return None


def _num(sheet: _Sheet, r: int, c: int | None) -> float | None:
    return sheet.num(r, c) if c is not None else None


def _int(sheet: _Sheet, r: int, c: int | None) -> int | None:
    v = _num(sheet, r, c)
    if v is None:
        return None
    iv = int(v)
    return iv if abs(v - iv) < 1e-9 else None


def parse_glass_takeoff(path: str, fmt: str = "") -> GlassTakeoff:
    """读一份玻璃提料单（.xls/.xlsx，按内容认；`fmt` = 调用方判过的 xls / xlsx）。
    找不到表头时返回 warnings 里有说明的空表。"""
    result = GlassTakeoff(source_file=str(Path(path).name))
    sheets, close = _open(path, fmt)
    try:
        target: _Sheet | None = None
        header_row = 0
        cols: dict[str, int] = {}
        subs: dict[str, int] = {}
        for name, sheet in sheets:
            found = _find_header(sheet)
            if found is not None:
                target, (header_row, cols, subs) = sheet, found
                break
        if target is None:
            result.warnings.append("没找到提料单表头（玻璃编号/发运地）。")
            return result

        # 抬头标签（表头上方）
        for r in range(header_row):
            row = _row_text(target, r)
            if "项目名称" in row:
                m = re.search(rf"项目名称[:：]?\s*(.*?)(?=\s*{_NEXT_LABEL}|$)", row)
                if m:
                    result.project_name = m.group(1).strip()
            if "提料单编号" in row and not result.takeoff_no:
                m = _TAKEOFF_NO_RE.search(row)
                if m:
                    result.takeoff_no = m.group(1)
            if "应用部位" in row:
                m = re.search(r"应用部位[:：]?\s*(.*?)(?:共\s*\d+\s*页|$)", row)
                if m:
                    result.application = m.group(1).strip()
            pm = _PAGE_RE.search(row)
            if pm:
                if pm.group(2):
                    result.page_info = f"共 {pm.group(1)} 页，第 {pm.group(2)} 页"
                else:
                    result.page_info = f"共 {pm.group(1)} 页"

        # 明细行
        for r in range(header_row + 2, target.nrows):
            joined = re.sub(r"\s+", "", _row_text(target, r))
            if joined.startswith("本页合计"):
                nums = [v for v in (target.num(r, c) for c in range(target.ncols)) if v is not None]
                if nums:
                    first = int(nums[0])
                    result.total_qty = first if abs(nums[0] - first) < 1e-9 else None
                    result.total_area_m2 = nums[-1]
                continue
            if joined.startswith("技术要求"):
                for rr in range(r, min(target.nrows, r + 12)):
                    text = _row_text(target, rr).strip()
                    if not text:
                        continue
                    if re.match(r"^索引", text) or "设计：" in text:
                        break
                    result.tech_notes.append(text)
                break
            seq_c = cols.get("seq")
            glass_c = cols.get("glass_no")
            seq_txt = target.text(r, seq_c) if seq_c is not None else ""
            glass_txt = target.text(r, glass_c) if glass_c is not None else ""
            seq_num = _int(target, r, seq_c)
            if not seq_txt and not glass_txt and seq_num is None:
                continue  # 空行/夹行
            line = TakeoffLine(seq=seq_num)
            line.glass_no = glass_txt
            line.drawing_no = target.text(r, cols.get("drawing_no"))
            line.product_config = target.text(r, cols.get("product_config"))
            line.dispatch = target.text(r, cols.get("dispatch"))
            line.remark = target.text(r, cols.get("remark"))
            line.width_mm = _num(target, r, subs.get("width_mm"))
            line.height_mm = _num(target, r, subs.get("height_mm"))
            line.qty_theory = _int(target, r, subs.get("qty_theory"))
            line.qty_spare = _int(target, r, subs.get("qty_spare"))
            line.qty_total = _int(target, r, subs.get("qty_total"))
            line.u_qty_per = _int(target, r, subs.get("u_qty_per"))
            line.u_total = _int(target, r, subs.get("u_total"))
            line.u_len_mm = _num(target, r, subs.get("u_len_mm"))
            line.piece_area_m2 = _num(target, r, subs.get("piece_area_m2"))
            line.total_area_m2 = _num(target, r, subs.get("total_area_m2"))
            result.lines.append(line)

        if not result.lines:
            result.warnings.append("没读到明细行。")
        if result.total_area_m2 is not None:
            line_sum = sum(ln.total_area_m2 for ln in result.lines if ln.total_area_m2 is not None)
            if abs(line_sum - result.total_area_m2) > 0.011:
                result.warnings.append(
                    f"本页合计面积 {result.total_area_m2} 与明细行合计 {round(line_sum, 2)} 不符（差 {round(line_sum - result.total_area_m2, 2)}）。"
                )
        return result
    finally:
        close()
