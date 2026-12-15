"""测试里替模型回答「哪一列是什么」（`bll/formats/column_map.ask_model` 的替身，2026-12-15）。

全套测试零联网：`tests/conftest.py` 的 `_never_call_the_real_model` 把 `column_map.ask_model` 换成这里的 `answer`。
它照提示词里摆出来的每张工作表前几行，粗认表头那一行（或上下两行合起来）里编号、宽、高、数量……各在哪一列，
交回与真模型同一个形状的 `{"tables": [...]}`。**只给测试用**：认法是几个粗词，产品里哪一列是什么只问模型。
要测别的回答（认错、没认出、问不成）的用例自己再打桩。
"""

from __future__ import annotations

import re

_SHEET_RE = re.compile(r"^【工作表 (.*)】$")
_ROW_RE = re.compile(r"^(\d+) \| ?(.*)$")
_WS_RE = re.compile(r"[\s　]+")


def _sheets(prompt: str) -> list[tuple[str, list[list[str]]]]:
    out: list[tuple[str, list[list[str]]]] = []
    for line in prompt.splitlines():
        m = _SHEET_RE.match(line.strip())
        if m:
            out.append((m.group(1), []))
            continue
        r = _ROW_RE.match(line)
        if r and out:
            out[-1][1].append(r.group(2).split(" | ") if r.group(2) else [])
    return out


def _compact(text: str) -> str:
    return _WS_RE.sub("", text or "")


def _role(cell: str) -> str:
    c = _compact(cell)
    if not c:
        return ""
    if "副框" in c:
        return "frame_drawing_no"
    if "图号" in c or "加工图" in c or "图纸编号" in c:
        return "drawing_no"
    if "面积" in c:
        return "piece_area_m2" if any(w in c for w in ("单件", "单片", "单块", "单个", "单樘")) else "total_area_m2"
    if "单价" in c:
        return "unit_price"
    if "备注" in c or "加工要求" in c or "工艺要求" in c:
        return "remark"
    if any(w in c for w in ("配置", "产品名称", "玻璃名称", "规格型号", "品名", "玻璃种类", "玻璃类型")):
        return "product_config"
    if "宽" in c and "高" in c:
        return ""                        # 「宽*高」写在一格里：不是单独一列
    if "宽" in c:
        return "width_mm"
    if "高" in c:
        return "height_mm"
    if re.search(r"数量|片数|块数|件数|樘数", c) or c == "数":
        return "qty"
    if "编号" in c or c in ("位置", "标签", "部位", "使用部位", "窗号", "门窗号"):
        return "glass_no"
    return ""


def _columns(cells: list[str]) -> dict[str, str]:
    cols: dict[str, str] = {}
    for cell in cells:
        role = _role(cell)
        if not role:
            continue
        if role == "total_area_m2" and role in cols and ("总" in cell or "合计" in cell):
            cols[role] = cell.strip()     # 「面积」「总面积」都有：认写明了总的那一列
        cols.setdefault(role, cell.strip())
    if "height_mm" not in cols:
        long = next((c.strip() for c in cells if "长" in _compact(c) and not _role(c)), "")
        if long:
            cols["height_mm"] = long      # 只写「长」没写高的，长就是高
    return cols


def _merged(top: list[str], bottom: list[str]) -> list[str]:
    n = max(len(top), len(bottom))
    return [(bottom[i] if i < len(bottom) and bottom[i].strip() else (top[i] if i < len(top) else ""))
            for i in range(n)]


def _table(name: str, rows: list[list[str]]) -> dict | None:
    need = ("glass_no", "width_mm", "height_mm")
    for i, row in enumerate(rows):
        cols = _columns(row)
        if all(k in cols for k in need):
            return {"sheet": name, "header_row": i + 1, "columns": cols}
        if i + 1 < len(rows):
            cols = _columns(_merged(row, rows[i + 1]))
            if all(k in cols for k in need):
                return {"sheet": name, "header_row": i + 1, "columns": cols}
    return None


def answer(prompt: str) -> dict:
    """照提示词里摆的表交回 `{"tables": [...]}`；没有像逐片明细的表交 `{"tables": []}`。"""
    tables = [t for name, rows in _sheets(prompt) if (t := _table(name, rows)) is not None]
    return {"tables": tables}


def read(path, **kw):
    """测试里照产品那条路读一份 Excel 料单（`column_map.read_material`，表头由上面的替身认），交 MaterialList；
    没读成交一份空的（同原先 `parse_material_list` 读不出时的形状）。`kw` 照传（`with_unsized`、`all_fees`、`conn`……）。
    问法缺省就是这里的 `answer`（模块级 fixture 比 conftest 换替身那一步先跑，不能指望那一步）。"""
    from bll.formats import column_map
    from schemas.order import MaterialList

    kw.setdefault("ask", answer)
    got = column_map.read_material(path, **kw)
    return got.ml if got.ml is not None else MaterialList(source_file=str(path))
