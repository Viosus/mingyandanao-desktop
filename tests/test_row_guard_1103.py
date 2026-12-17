# -*- coding: utf-8 -*-
"""填表的模型漏了原件上的逐片行、抄字把红字抄成「划掉」（2026-11-03，`bll/formats/row_guard.py`）。

井字峪S8 那一单：料单截图 8 行，B02 那一行是红字、一道线都没有；看图抄字抄成「1727（划掉）|4263（划掉）|…」，
填表的模型三次都把它整行丢了（7 行、7 行、5 行），玻璃少 11 片、副框米数 153 → 115 / 108。用户：「你接着修」。
"""
from __future__ import annotations

import copy
import json
import threading

import pytest

from bll.formats import row_guard
from bll.formats.content import Content

CFG = "TP15(Low-E)+12Ar+TP19+12Ar+TP19三玻两腔中空超白玻璃（暖边）"
#: 井字峪S8 料单截图抄出来的那张表（编号 / 宽 / 高 / 面积 / 数量）
ROWS = [("S8-19-B01", 2110, 4163, "105.41", 12), ("S8-19-B02", 1727, 4263, "80.98", 11),
        ("S8-19-B03", 1803, 4263, "76.86", 10), ("S8-19-B04", 1803, 1270, "4.58", 2),
        ("S8-19-B05", 1803, 575, "2.07", 2), ("S8-19-B06", 1803, 1320, "4.76", 2),
        ("S8-19-B09", 1727, 1790, "3.09", 1), ("S8-19-B10", 1727, 1255, "2.17", 1)]


def _table(crossed=(), *, head="玻璃编号|配置|宽度|高度|总面积|数量|加工图") -> str:
    lines = [head]
    for no, w, h, area, q in ROWS:
        mark = "（划掉）" if no in crossed else ""
        lines.append(f"{no}|{CFG}|{w}{mark}|{h}{mark}|{area}{mark}|{q}{mark}|粘附框见图BL-Z101")
    lines.append("合计||||279.924966|41|")
    return "\n".join(lines)


def _items(skip=(), *, config="15mm(Low-E)钢化+12Ar+19mm钢化+12Ar+19mm钢化", price=700):
    return [{"glass_no": f"{no}/粘附框", "height_mm": h, "width_mm": w, "qty": q, "product_config": config,
             "unit_price": price} for no, w, h, _a, q in ROWS if no not in skip]


def _content(text: str) -> Content:
    return Content(path="料单.png", kind="image", fmt="image", text=text, ok=True)


# ---------------------------------------------------------------- 两遍抄字对一对「划掉」

def test_a_crossing_only_one_reading_saw_is_dropped() -> None:
    a, b, n = row_guard.reconcile_marks(_table(crossed=("S8-19-B02",)), _table())
    assert n == 1 and "划掉" not in a and a == _table()
    assert b == _table()


def test_a_crossing_both_readings_saw_stays() -> None:
    both = _table(crossed=("S8-19-B02",))
    a, b, n = row_guard.reconcile_marks(both, both)
    assert n == 0 and a == both and b == both


def test_other_marks_are_left_alone() -> None:
    """三角、改过只有一遍看见也不动（组4 的分组靠它们）；只对会让整行消失的「划掉」。"""
    a = "A-01|2684（画了三角）|1200|1\nA-02|1500（改过）|900|2"
    b = "A-01|2684|1200|1\nA-02|1500|900|2"
    assert row_guard.reconcile_marks(a, b)[0] == a


def test_lines_are_matched_by_their_number_when_the_rest_differs() -> None:
    a = "S8-19-B02|TP15(Low-E)+12Ar三玻|1727（划掉）|4263（划掉）|11（划掉）"
    b = "S8-19-B02|TP15 Low-E+12Ar 三玻两腔|1727|4263|11"
    assert row_guard.reconcile_marks(a, b)[0] == "S8-19-B02|TP15(Low-E)+12Ar三玻|1727|4263|11"


# ---------------------------------------------------------------- 对着原件的表补行

def test_a_row_the_model_dropped_comes_back_from_the_table() -> None:
    obj = {"items": _items(skip=("S8-19-B02",))}
    said = row_guard.restore_rows(obj, _content(_table()))
    assert [it["glass_no"] for it in obj["items"]][:3] == ["S8-19-B01/粘附框", "S8-19-B02/粘附框", "S8-19-B03/粘附框"]
    back = obj["items"][1]
    assert (back["height_mm"], back["width_mm"], back["qty"]) == (4263, 1727, 11), "宽高照表头摆"
    assert back["product_config"] == obj["items"][0]["product_config"], "配置照紧挨着它的那一行（已改写过的写法）"
    assert back["unit_price"] == 700 and back["amount"] is None
    assert said == ["照原件补上了 1 行逐片：S8-19-B02。"]


def test_several_dropped_rows_keep_the_table_order() -> None:
    obj = {"items": _items(skip=("S8-19-B02", "S8-19-B09", "S8-19-B10"))}
    row_guard.restore_rows(obj, _content(_table()))
    assert [row_guard.norm_no(it["glass_no"]) for it in obj["items"]] == [r[0] for r in ROWS]


def test_a_row_crossed_out_in_the_source_is_not_brought_back_but_said() -> None:
    obj = {"items": _items(skip=("S8-19-B02",))}
    said = row_guard.restore_rows(obj, _content(_table(crossed=("S8-19-B02",))))
    assert len(obj["items"]) == 7
    # 说法改了（2026-12-17 B4a：认行那一问判的，划掉、作废、写明不做了都在内）；行为没变：不补、说一句
    assert said == ["S8-19-B02 原件上那一行划掉了或写明不做了，没列。"]


def test_a_row_marked_void_in_the_source_is_not_brought_back_either() -> None:
    """表上写着「作废」的那一行：原先按词认的那一串不全，现在认行那一问判（替身认「作废」）。"""
    text = _table().replace("S8-19-B02|", "S8-19-B02（作废）|", 1)
    obj = {"items": _items(skip=("S8-19-B02",))}
    said = row_guard.restore_rows(obj, _content(text))
    assert len(obj["items"]) == 7 and said and "没列" in said[0] and "S8-19-B02" in said[0]


def test_a_row_the_chat_cancels_is_not_brought_back() -> None:
    """聊天里说不做了的由填表那一问交回、程序核过再交进来（2026-12-17 B4b，`skip`）；restore_rows 不再自己按词认。"""
    from bll.formats.cancelled_pieces import Cancel

    text = _table() + "\n客户说S8-19-B02那块不做了"
    obj = {"items": _items(skip=("S8-19-B02",))}
    assert row_guard.restore_rows(obj, _content(text), skip=[Cancel(no="S8-19-B02", raw_no="S8-19-B02")]) == []
    assert len(obj["items"]) == 7
    bare = {"items": _items(skip=("S8-19-B02",))}
    row_guard.restore_rows(bare, _content(text))
    assert len(bare["items"]) == 8


def test_rows_the_model_changed_are_left_as_they_are() -> None:
    """交回的逐片里有这个编号（尺寸照聊天改过）：不替它改回来、也不再补一行。"""
    items = _items()
    items[1]["qty"] = 9
    obj = {"items": items}
    assert row_guard.restore_rows(obj, _content(_table())) == [] and len(obj["items"]) == 8


def test_nothing_is_done_when_the_numbers_do_not_line_up() -> None:
    """模型取的是另一列编号（对上不到一半）：比不出哪几行缺，一行不补。"""
    obj = {"items": [{"glass_no": f"No.{k}", "height_mm": 1, "width_mm": 1, "qty": 1} for k in range(8)]}
    assert row_guard.restore_rows(obj, _content(_table())) == [] and len(obj["items"]) == 8


def test_a_table_without_height_width_or_quantity_is_not_used() -> None:
    obj = {"items": _items(skip=("S8-19-B02",))}
    text = "\n".join(f"{no}|{CFG}|粘附框" for no, *_r in ROWS)
    assert row_guard.restore_rows(obj, _content("玻璃编号|配置|加工图\n" + text)) == []


def test_a_table_the_program_read_works_too() -> None:
    grid = [["玻璃编号", "配置", "宽度", "高度", "数量", "单价"]] + [[no, CFG, str(w), str(h), str(q), "700"]
                                                         for no, w, h, _a, q in ROWS]
    c = Content(path="料单.pdf", kind="pdf", fmt="pdf_text", text="料单", ok=True, grids=[("第 1 页", grid)])
    obj = {"items": _items(skip=("S8-19-B05",), price=None)}
    row_guard.restore_rows(obj, c)
    assert row_guard.norm_no(obj["items"][4]["glass_no"]) == "S8-19-B05" and obj["items"][4]["unit_price"] == 700


# ---------------------------------------------------------------- 整条路走一遍（假模型）

def _fill_json(text: str) -> str:
    """假的填表模型：照提示词里那张表填，抄着「划掉」的那一行整行不要（真模型就是这么做的）。"""
    items = []
    for line in text.splitlines():
        cells = line.split("|")
        if len(cells) >= 6 and cells[0].startswith("S8-19-B") and "划掉" not in line:
            items.append({"glass_no": cells[0] + "/粘附框", "product_config": cells[1], "width_mm": cells[2],
                          "height_mm": cells[3], "qty": cells[5], "unit_price": 700})
    return json.dumps({"customer": "山东友玻节能玻璃有限公司", "requirements": "精磨四边。", "items": items,
                       "extras": [], "texts": []}, ensure_ascii=False)


@pytest.mark.twice_pass
def test_jing_zi_yu_keeps_all_eight_rows(monkeypatch):
    """一遍抄字把 B02 抄成划掉、另一遍没有：两遍对过之后填表看到的是干净的那一行，8 行都在。"""
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult
    from bll.formats import ai_form

    def fake_transcribe(content, **_kw):
        got = copy.copy(content)
        got.images = []
        got.text = _table() if threading.current_thread().name.startswith("twice") else _table(crossed=("S8-19-B02",))
        return got, ""

    def fake_chat(messages, **_kw):
        return ChatResult(content=_fill_json(messages[0]["content"]), finish_reason="stop")

    monkeypatch.setattr(ai_form, "transcribe_first", fake_transcribe)
    monkeypatch.setattr(client, "chat", fake_chat)
    pic = Content(path="料单.png", kind="image", fmt="image", text="", ok=True, images=[b"png"])
    form = ai_form.fill_doc_form(pic, "contract_flat")
    assert [row_guard.norm_no(it["glass_no"]) for it in form.data["items"]] == [r[0] for r in ROWS]


def test_one_reading_only_still_gets_the_dropped_row_back(monkeypatch):
    """不跑两遍、抄字也没写划掉、模型照样漏了一行：填完对着表补回。"""
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult
    from bll.formats import ai_form

    def fake_chat(messages, **_kw):
        got = json.loads(_fill_json(messages[0]["content"]))
        got["items"] = [it for it in got["items"] if not it["glass_no"].startswith("S8-19-B09")]
        return ChatResult(content=json.dumps(got, ensure_ascii=False), finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    form = ai_form.fill_doc_form(Content(path="料单.txt", kind="text", fmt="txt", text=_table(), ok=True),
                                 "contract_flat")
    assert [row_guard.norm_no(it["glass_no"]) for it in form.data["items"]] == [r[0] for r in ROWS]
    assert any("S8-19-B09" in f and "补上" in f for f in form.flags)
