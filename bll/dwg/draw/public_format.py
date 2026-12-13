"""公共格式：对外绘图那一份标准的起点（2026-12-13）。

用户：「公共格式（对外）设想的是拿一个市面上最受欢迎的模板去做。」
挑的是：AutoCAD 公制缺省模板 acadiso.dwt 的 ISO-25 标注样式（实心箭头 2.5、字 2.5、界线离被标点 0.625、伸出 1.25、
字离尺寸线 0.625）——用 AutoCAD、中望、浩辰的人新建一张图就是它；国标那一半：GB/T 14689 图幅与图框（A4、留装订边）、
GB/T 14690 比例、GB/T 14691 长仿宋字（3.5 号）、GB/T 17450 粗细线 2:1（0.50 / 0.25）。标题栏放右下角、宽 180
（同 GB/T 10609.1 的宽），格子是自己排的；线的颜色一律 7（黑白）。
这一份里的长度都是**纸上的毫米**（长度基准比例 1:1），出图时按挑出来的比例放大（`frame.py`）。

只有通用的东西。一家厂自己的说法（朝向说明、A/B 片标签、标、彩釉说明……）和五金开口的尺寸（同一片玻璃对内对外开口一样大）
由 `public_standard(company_std=那一家的对内标准)` 带过来，单位名称由 `company` 给。
设置页「绘图标准」切到对外标准点「新建」从这里起（`standard_form.new_standard(which="out")`），`tools/make_public_drawing_standard.py`
出文件也调它。
"""

from __future__ import annotations

from bll.dwg.draw import standard

#: 粗线、细线（百分之一毫米）：GB/T 17450 粗细 2:1
THICK, THIN = 50, 25

PUBLIC: dict = {
    "name": "公共格式",
    "dxf": {"version": "R2010", "lwdisplay": True},
    "lines": {
        "glass": {"layer": "粗实线", "color": 7, "lw": THICK},
        "waterjet": {"layer": "虚线", "color": 7, "lw": THIN},
        "dim": {"layer": "尺寸线", "color": 7, "lw": THIN},
        "text": {"layer": "文字", "color": 7, "lw": THIN},
        "hatch": {"layer": "剖面线", "color": 7, "lw": THIN},
        "detail": {"layer": "细实线", "color": 7, "lw": THIN},
        "section": {"layer": "细实线", "color": 7, "lw": THIN},
        "frame": {"layer": "图框", "color": 7, "lw": THICK},
    },
    "hidden": {"dash": 3.0, "gap": 1.5},
    "text": {"font": "simfang.ttf", "note_h": 3.5, "label_h": 3.5, "mark_h": 3.5, "spec_h": 3.5},
    "dim": {
        "arrow": "closed", "tick": 2.5, "ext_offset": 0.625, "ext_beyond": 1.25, "text_gap": 0.625, "text_color": 7,
        "h_overall": 3.5, "h_detail": 2.5, "h_min": 1.8,
        "first_offset": 8.0, "row_gap": 9.0, "overall_min_offset": 15.0,
        "hole_spacing": "outside", "overall_w": "bottom", "overall_h": "left", "diagonals": True,
        "countersink_angle": 90.0,
    },
    "leader": {"out": 2.0, "landing": 4.0, "dia_prefix": "φ", "radius_prefix": "R"},
    "arc": {"offset": 6.0},
    "notes": {"below": 8.0},
    "layout": {"pair_gap": 0.8, "view_gap": 20.0, "detail_side": "left"},
    "opening": {"rect": "finished", "polygon": "finished"},
    "hatch": {"frit_angle": 45.0, "frit_step": 1.5, "slot_angle": 45.0, "slot_step": 0.5},
    "frame": {"on": True, "paper": "A4", "binding": True, "ref_scale": 1, "company": ""},
}

#: 从一家的对内标准里带过来的：那一家的说法与五金开口的尺寸（样式一格不带）
CARRY_NOTES = ("orientation", "label_a", "label_b", "mark_text", "mark_corner", "frit", "align_edge", "blacken",
               "square_legs", "countersink", "waterjet", "finished", "detail", "inner", "outer", "arc_len",
               "section_title")


def public_standard(company_std: dict | None = None, company: str = "") -> dict:
    """公共格式那一份（并过基线）。给了一家的对内标准就带上它的说法与五金预设。"""
    out = standard.merged(PUBLIC)
    if isinstance(company_std, dict):
        theirs = standard.merged(company_std)
        for key in CARRY_NOTES:
            out = standard.put(out, f"notes.{key}", theirs["notes"].get(key))
        out = standard.put(out, "hardware", dict(theirs.get("hardware") or {}))
    if company:
        out = standard.put(out, "frame.company", company.strip())
    return out
