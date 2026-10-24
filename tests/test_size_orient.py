"""照原件表头摆正逐片的高和宽（2026-10-24，`bll/formats/size_orient.py`）。

表头写明了哪一列是高、哪一列是宽，程序按编号找到那一行、看两个数各在哪一列，写反了就对调；认不准就不动。
「长」算高（用户 2026-10-24：「长是指高」）。真样本：比对组电动门（长（L）/宽（w），两行表头）、组4（成品宽度 / 成品高度）。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: 组4 那张玻璃幕墙表的样子（异形片的宽写成「542+801」）
WALL = [
    ["序号", "玻璃编码", "规格配置", "厚度(mm)", "成品宽度(mm)", "成品高度(mm)", "数量（片）", "面积（㎡）"],
    ["12", "B-XY-12", "超白玻璃", "10", "542+801", "3439", "1", "2.3092885"],
    ["13", "B-XY-13", "超白玻璃", "10", "803+1320", "6879", "1", "7.3020585"],
    ["14", "B-XY-14", "超白玻璃", "10", "1009", "3439", "1", "3.469951"],
]
#: 电动门那份玻璃加工单：「规格」下面两格写长（L）、宽（w）
DOOR = [
    ["玻璃加工单", "", "", "", "", ""],
    ["名称", "编号", "规格", "", "数量（块）", "面积（m²）"],
    ["", "", "长（L）", "宽（w）", "", ""],
    ["19mm厚钢化超白玻", "py-1", "3800", "1330", "2", "10.108"],
    ["", "py-2", "3815", "1300", "2", "9.919"],
]


def _items(*rows):
    return {"items": [{"glass_no": no, "height_mm": h, "width_mm": w, "area_m2": "1.0", "amount": "10"}
                      for no, h, w in rows]}


def _sizes(obj):
    return [(r["glass_no"], r["height_mm"], r["width_mm"]) for r in obj["items"]]


def test_columns_labelled_width_and_height_put_each_number_where_it_belongs():
    from bll.formats import size_orient

    obj = _items(("B-XY-12", 801, 3439), ("B-XY-13", "6879", "1320"), ("B-XY-14", 1009, 3439))
    sure = size_orient.orient(obj, [("玻璃幕墙.xlsx·Sheet1", WALL)])
    assert sure == {0, 1, 2}
    assert _sizes(obj) == [("B-XY-12", 3439, 801), ("B-XY-13", "6879", "1320"), ("B-XY-14", 3439, 1009)]
    assert obj["items"][0]["area_m2"] == "1.0" and obj["items"][0]["amount"] == "10", "对调不动面积金额"
    assert size_orient.guard(sure) == {f"items[{i}].{k}" for i in (0, 1, 2) for k in ("height_mm", "width_mm")}


def test_length_counts_as_height_and_a_two_row_header_is_found():
    from bll.formats import size_orient

    obj = _items(("py-1", "1330", "3800"), ("py-2", 3815, 1300))
    assert size_orient.orient(obj, [("加工单", DOOR)]) == {0, 1}
    assert _sizes(obj) == [("py-1", "3800", "1330"), ("py-2", 3815, 1300)]


def test_nothing_moves_when_it_cannot_be_told_for_sure():
    from bll.formats import size_orient

    both = [["编号", "规格(W×H)", "数量"], ["A-1", "1000×2000", "1"]]
    obj = _items(("A-1", 1000, 2000))
    assert size_orient.orient(obj, [("x", both)]) == set(), "一格里高宽都写着不算表头"
    # 纯数字的编号会撞上序号、数量
    obj = _items(("1", 1330, 3800))
    assert size_orient.orient(obj, [("x", [["编号", "长", "宽"], ["1", "3800", "1330"]])]) == set()
    # 表上没有这两个数（尺寸照图纸改过）、高宽一样
    obj = _items(("py-1", 1500, 3000), ("py-2", 1300, 1300))
    door = [list(r) for r in DOOR]
    door[4] = ["", "py-2", "1300", "1300", "2", "1.69"]
    assert size_orient.orient(obj, [("x", door)]) == set()
    assert _sizes(obj) == [("py-1", 1500, 3000), ("py-2", 1300, 1300)]


def test_two_tables_that_disagree_leave_the_row_alone():
    from bll.formats import size_orient

    other = [["编号", "宽", "高"], ["py-1", "3800", "1330"]]
    obj = _items(("py-1", "1330", "3800"))
    assert size_orient.orient(obj, [("加工单", DOOR), ("另一张", other)]) == set()
    assert _sizes(obj) == [("py-1", "1330", "3800")]


def test_the_same_number_written_twice_maps_row_to_row():
    from bll.formats import size_orient

    grid = [["编号", "高", "宽"], ["C1", "2000", "1000"], ["C1", "900", "1800"]]
    obj = _items(("C1", 1000, 2000), ("C1", 900, 1800))
    assert size_orient.orient(obj, [("x", grid)]) == {0, 1}
    assert _sizes(obj) == [("C1", 2000, 1000), ("C1", 900, 1800)]


def test_size_orient_follows_formats_yaml():
    from bll.formats import size_orient

    obj = _items(("py-1", "1330", "3800"))
    assert size_orient.orient(obj, [("x", DOOR)], {"size_orient": {"enabled": False}}) == set()
    # 换一套字：不认「长」
    assert size_orient.orient(obj, [("x", DOOR)], {"size_orient": {"height_words": ["高"],
                                                                    "height_letters": ["H"]}}) == set()
    assert size_orient.DEFAULTS["height_words"] == ["高", "长"]


def test_filling_a_form_puts_the_heights_where_the_original_table_says(monkeypatch):
    """填表那一路：模型把长写成了宽，程序照原件表头对调（不跑两遍也一样）。"""
    import json

    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult
    from bll.formats.ai_form import fill_doc_form
    from bll.formats.content import Content
    from tests.test_format_ai_form import _payload

    items = [{"product_config": "19mm超白钢化", "glass_no": "py-1", "height_mm": "1330", "width_mm": "3800",
              "qty": "2", "area_m2": None, "unit_price": "165", "amount": None}]

    def fake(messages, **kw):
        text = _payload(items=items, total_qty=None, total_area=None, total_amount=None, deposit=None, balance=None)
        if kw.get("stream_cb"):
            kw["stream_cb"](text)
        return ChatResult(content=text, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake)
    text = "玻璃加工单\n名称 编号 规格 数量\n长（L） 宽（w）\n19mm厚钢化超白玻 py-1 3800 1330 2\n单价165元"
    content = Content(path="加工单.xlsx", kind="sheet", fmt="sheet", text=text, ok=True, grids=[("加工单", DOOR)])
    form = fill_doc_form(content, "contract")
    row = form.data["items"][0]
    assert (row["height_mm"], row["width_mm"]) == (3800, 1330), json.dumps(row, ensure_ascii=False)
