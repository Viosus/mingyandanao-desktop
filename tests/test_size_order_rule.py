# -*- coding: utf-8 -*-
"""没标宽高、只写了两个数的尺寸照书写先后摆——「AI 规矩」里一条程序执行的规则（2026-11-24 用户拍板「程序规则：前高后宽」）。

比对组组1：手写清单「1620×6810=7块」没标哪个是高。「按书写先后前高后宽」原先只是发给模型的一条规则，11 遍里 2 遍模型写反
（整张，或只有「1855×3880（改过）=3块」那一行）。现在每家厂在「AI 规矩」里定一条 `size_order`（前高后宽 / 前宽后高），
程序照它摆、这一格不再看模型；没有这一条照旧由模型填。
库是临时 SQLite、快照落在 conftest 的沙箱里，模型是假的。
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.formats import size_orient  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from bll.rules import program, program_more  # noqa: E402

HAND = ("19超白钢化\n精磨边\n6810\n玻璃 1620×6810=7块\n1855×3880（改过）=3块\n1644×6810=11块\n"
        "玻璃肋\n300×6765=16块\n300×3820=4块\n")
HEIGHT_FIRST = [("rule:900", "size_order", {"first": "height"})]


def _rows(*pairs):
    return {"items": [{"glass_no": "", "height_mm": h, "width_mm": w, "qty": 1} for h, w in pairs]}


def _sizes(obj):
    return [(r["height_mm"], r["width_mm"]) for r in obj["items"]]


# ---------------------------------------------------------------- 规则这一种

def test_the_rule_type_validates_renders_and_is_picked() -> None:
    assert program.TYPES["size_order"] == "没标宽高的尺寸照书写先后"
    assert program.validate("size_order", {"first": "height"}) == []
    assert program.validate("size_order", {"first": "width"}) == []
    assert program.validate("size_order", {"first": "long"}) and program.validate("size_order", {})
    title, body = program.render("size_order", {"first": "height"})
    assert title == "没标宽高的尺寸：前一个数是高，后一个是宽"
    assert "前一个数填高度，后一个填宽度" in body and "〈A〉×〈B〉=〈N〉块" in body
    assert program.render("size_order", {"first": "width"})[0] == "没标宽高的尺寸：前一个数是宽，后一个是高"
    assert program.summary("size_order", {"first": "width"}) == "没标宽高的尺寸 前一个数是宽，后一个是高"
    assert program_more.size_order(HEIGHT_FIRST) == "height"
    assert program_more.size_order([("r", "size_order", {"first": "width"})]) == "width"
    assert program_more.size_order([]) == "" and program_more.size_order([("r", "size_order", {"first": "x"})]) == ""
    # 两条说法相反：程序不在两条规则里替人挑一条
    assert program_more.size_order(HEIGHT_FIRST + [("r", "size_order", {"first": "width"})]) == ""
    # 老的执行入口照旧跳过它（不是「原件没写时」那一种）
    assert program.apply(HEIGHT_FIRST, "精磨四边。", "", [], "contract").requirements == "精磨四边。"


# ---------------------------------------------------------------- 原文里哪几处算「没标宽高的两个数」

def test_only_unlabelled_pairs_of_two_numbers_count() -> None:
    assert size_orient.writing_pairs(HAND) == [(1620.0, 6810.0), (1855.0, 3880.0), (1644.0, 6810.0), (300.0, 6765.0),
                                                (300.0, 3820.0)]
    # 带着第三个数（厚度）的是另一种写法；旁边标了宽高的不归这一条；两位数的不是玻璃尺寸
    assert size_orient.writing_pairs("FX-39:2447*3334*15mm=1件\n926*3332*15mm=2件\n15mm*2447*3334") == []
    assert size_orient.writing_pairs("宽×高：1200×800\n规格（W×H）900*700\n高2400 x 1200宽\n16×9 2×3") == []
    assert size_orient.writing_pairs("尺寸 2558*858=1，精磨四边") == [(2558.0, 858.0)]


def test_pairs_inside_a_table_whose_header_names_the_sides_are_left_to_the_header() -> None:
    combo = "序号 | 楼层编号 | 宽(弧长)*高 | 数量\n1 | 一层客厅南 | 2957*2655 | 1\n"
    assert size_orient.writing_pairs(combo) == []
    plain = "序号 | 规格 | 数量\n1 | 2957*2655 | 1\n"
    assert size_orient.writing_pairs(plain) == [(2957.0, 2655.0)], "表头没说哪个是宽哪个是高：照书写先后"


# ---------------------------------------------------------------- 摆正

def test_rows_written_the_other_way_round_are_swapped() -> None:
    obj = _rows((6810, 1620), (1855, 3880), (6810, 1644), (300, 6765), (3820, 300))
    sure, flipped = size_orient.orient_by_writing(obj, HAND, first="height")
    assert _sizes(obj) == [(1620, 6810), (1855, 3880), (1644, 6810), (300, 6765), (300, 3820)]
    assert sure == {0, 1, 2, 3, 4} and flipped == 3


def test_a_factory_that_writes_width_first_gets_the_opposite() -> None:
    obj = _rows((1620, 6810), (3880, 1855))
    sure, flipped = size_orient.orient_by_writing(obj, HAND, first="width")
    assert _sizes(obj) == [(6810, 1620), (3880, 1855)] and flipped == 1 and sure == {0, 1}


def test_nothing_moves_when_the_writing_cannot_tell() -> None:
    # 原文里没这一对数、两种先后都写过、高宽一样、表头已经认准的那一行、没给先后：都不动
    obj = _rows((5000, 1000), (800, 1200), (900, 900), (6810, 1620))
    text = HAND + "1200×800=1块\n800×1200=2块\n900×900=1块\n"
    sure, flipped = size_orient.orient_by_writing(obj, text, first="height", skip={3})
    assert _sizes(obj) == [(5000, 1000), (800, 1200), (900, 900), (6810, 1620)] and not sure and not flipped
    obj = _rows((6810, 1620))
    assert size_orient.orient_by_writing(obj, HAND, first="") == (set(), 0) and _sizes(obj) == [(6810, 1620)]
    assert size_orient.orient_by_writing(obj, HAND, first="height", cfg={"size_orient": {"enabled": False}}) == (set(), 0)


# ---------------------------------------------------------------- 回放照出来的两种不归它的情形（2026-11-24）

# 组7：同一批玻璃手写单写「宽×高」、下料单的表上标着宽高，表中间还隔着几行图上的数（DBL-04 那一行没有自己的表头）
G7 = ("【第 3 页】\nNO. Date： /\n10402×3230=1 1450元/m²\n7984×3230=1 1300元/m²\n4050×3230=1 1300元/m²\n含税含运费\n"
      "【第 4 页】\n梅花酒店首层大玻璃下料单\n玻璃编号|玻璃宽|玻璃高|数量|面积|备注\nDBL-01|10402|3230|1|33.60|\n"
      "DBL-02|7984|3230|1|25.79|右侧竖向单边飞边加涂黑（精磨边）|80.56\n15\n15\n16\n15\n15\n15\n涂黑\n52|30\n"
      "DBL-04|4050|3230|1|13.08|左侧竖向单边飞边加涂黑（精磨边）|15\n15\n16\n合计||||102.38|\n")


def test_numbers_the_source_labels_elsewhere_are_not_touched() -> None:
    assert size_orient.labelled_pairs(G7) == [(3230.0, 10402.0), (3230.0, 7984.0), (3230.0, 4050.0)], \
        "隔了几行又接着写的那一行（DBL-04）照上一张表的表头认"
    obj = _rows((3230, 10402), (3230, 7984), (3230, 4050))
    sure, flipped = size_orient.orient_by_writing(obj, G7, first="height")
    assert _sizes(obj) == [(3230, 10402), (3230, 7984), (3230, 4050)] and not sure and not flipped, \
        "下料单的表上标着宽 10402 高 3230：标了的照标的，书写先后只管哪儿都没标的"
    # 表上没有的那一片照旧照书写先后
    extra = G7 + "【第 5 页】\n1620×6810=7块\n"
    obj = _rows((3230, 10402), (6810, 1620))
    sure, flipped = size_orient.orient_by_writing(obj, extra, first="height")
    assert _sizes(obj) == [(3230, 10402), (1620, 6810)] and sure == {1} and flipped == 1
    # 换了一页就不沿用上一张的表头
    other_page = "编号|宽|高|数量\nA|1000|2000|1\n【第 2 页】\n别的话\nB|3000|4000|1|x\n"
    assert size_orient.labelled_pairs(other_page) == [(2000.0, 1000.0)]


def test_labelled_pairs_also_reads_program_grids_and_one_cell_headers() -> None:
    grid = [["编号", "成品宽度(mm)", "成品高度(mm)"], ["A-1", "1200", "2400"]]
    assert size_orient.labelled_pairs("", [("表1", grid)]) == [(2400.0, 1200.0)]
    combo = "序号 | 楼层编号 | 宽(弧长)*高 | 数量\n1 | 一层客厅南 | 2957*2655 | 1\n"
    assert size_orient.labelled_pairs(combo) == [(2655.0, 2957.0)]
    obj = _rows((2400, 1200))
    assert size_orient.orient_by_writing(obj, "1200×2400=1块\n", first="height", grids=[("表1", grid)]) == (set(), 0)
    assert _sizes(obj) == [(2400, 1200)]


def test_pairs_inside_the_drawing_parts_are_not_handwriting() -> None:
    # 组4：图纸那一层整理出来的「图纸信息」里写着「3183.42×2489.02」（宽×高，程序量的），不是谁手写的清单
    brief = ("【第 1 份 / 共 2 份：订货明细.pdf】\n2000×900=2块\n"
             "【图纸信息（图纸已先按图纸规矩单独整理，以下是整理结果）】\n要注意的：\n"
             "- JG-BL-001 与 B-XY-01 的宽高完全相同（3183.42×2489.02，平行四边形）\n【图纸信息到此为止】\n"
             "【第 2 份 / 共 2 份：临时信息】\n700×1500=1块\n")
    assert size_orient.writing_pairs(brief) == [(2000.0, 900.0), (700.0, 1500.0)]
    dwg = "【第 1 份 / 共 2 份：北立面.dwg】\nB-1 3183×2489\n【第 2 份 / 共 2 份：聊天.png】\n1620×6810=7块\n"
    assert size_orient.writing_pairs(dwg) == [(1620.0, 6810.0)]
    obj = _rows((2489, 3183), (6810, 1620))
    sure, flipped = size_orient.orient_by_writing(obj, dwg, first="height")
    assert _sizes(obj) == [(2489, 3183), (1620, 6810)] and sure == {1} and flipped == 1


# ---------------------------------------------------------------- 接进转格式

@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll.store import db

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("rev", "admin", "cloud", "jxqc"))
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "rev")
    c = db.connect(tmp_path / "conv.db")
    yield c
    c.close()


def _rule(conn, first: str) -> None:
    from bll.knowledge import sources
    from bll.rules import store

    page = Page(slug="", title="x", body="y", kind="rule", feature="format", layout="contract,order")
    page.extra = {"enforce": "program", "type_code": "size_order", "params": {"first": first}}
    ok, said, ref = store.propose(conn, page)
    assert ok, said
    assert store.confirm(conn, [ref]).startswith("已确认 1 条")
    ok, said = sources.refresh_snapshot(conn, "rev")
    assert ok, said


def _fill(monkeypatch, pairs):
    from bll.formats import ai_form
    from bll.formats.content import Content

    reply = {"customer": "某某玻璃有限公司", "requirements": "精磨四边。",
             "items": [{"product_config": "19mm超白钢化", "height_mm": str(h), "width_mm": str(w), "qty": "1",
                        "unit_price": "180"} for h, w in pairs]}
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: (dict(reply), ""))
    content = Content(path="手写清单.txt", kind="text", fmt="text", text=HAND + "19mm超白钢化，180/平方米\n", ok=True)
    return ai_form.fill_doc_form(content, "contract")


def test_with_the_rule_the_form_follows_the_writing_whatever_the_model_filled(conn, monkeypatch) -> None:
    _rule(conn, "height")
    form = _fill(monkeypatch, [(6810, 1620), (3880, 1855), (1644, 6810)])
    assert [(r["height_mm"], r["width_mm"]) for r in form.data["items"]] == [(1620, 6810), (1855, 3880), (1644, 6810)]
    assert any("2 行的高和宽照书写先后对调了" in f and "前一个是高" in f for f in form.flags)


def test_without_the_rule_the_model_still_decides(conn, monkeypatch) -> None:
    form = _fill(monkeypatch, [(6810, 1620)])
    assert [(r["height_mm"], r["width_mm"]) for r in form.data["items"]] == [(6810, 1620)]
    assert not any("照书写先后" in f for f in form.flags)


def test_the_rule_page_shows_what_the_program_wrote(conn) -> None:
    """交上来的这一条，标题正文由程序按参数写（人看到的就是这一句）。"""
    from bll.knowledge.assemble import Context, assemble

    _rule(conn, "height")
    got = assemble(Context(feature="format", layout="contract", owner="rev"))
    assert [(t, p) for _ref, t, p in got.program_rules] == [("size_order", {"first": "height"})]
    assert "前一个数是高" not in (got.text or ""), "程序执行的规则不进提示词"


# ---------------------------------------------------------------- 写进公司库的那一份工具（缺省只读）

def test_the_one_off_tool_carries_a_valid_rule_and_patches_a_snapshot_once() -> None:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import rules_size_order_20261124 as tool

    page = tool.page()
    assert page.extra == {"enforce": "program", "type_code": "size_order", "params": {"first": "height"}}
    assert page.layout == "contract,order,statement" and page.feature == "format" and page.owner == ""
    assert page.title == "没标宽高的尺寸：前一个数是高，后一个是宽"
    before = [{"slug": "别的", "id": "rule:1"}]
    once = tool.patch_snapshot(before)
    assert len(once) == 2 and before == [{"slug": "别的", "id": "rule:1"}], "不改交进来的那一份"
    assert once[-1]["extra"]["type_code"] == "size_order" and once[-1]["status"] == "confirmed"
    assert len(tool.patch_snapshot(once)) == 2, "已经有了就不再加"
