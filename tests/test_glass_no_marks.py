"""编号后面的记号统一用「/」（2026-12-07）。

用户原话：「有一条规则在整理功能里面失守了：编号中要加异形、打孔等信息，用/放在编号后面」，问过之后拍板全部用「/」：
`BL-01/异形/3孔2夹/图4/飞边/粘附框`，弯钢半径照旧在下一行。判据只在 `bll/formats/glass_no_marks.py`。
"""

from __future__ import annotations

import pytest

from bll.check.rules import norm_glass_no
from bll.formats import glass_no_marks as gnm
from bll.formats.frame_text import glass_base
from bll.formats.row_guard import norm_no
from bll.inbox.outsource_doc import no_tokens


def test_marks_are_ordered_and_joined_with_slashes() -> None:
    assert gnm.tidy("BL-01", add=["粘附框", "飞边", "图4", "3孔2夹", "异形"]) == "BL-01/异形/3孔2夹/图4/飞边/粘附框"


@pytest.mark.parametrize("old,new", [
    ("B-1；异形", "B-1/异形"),
    ("DBL-03；飞边", "DBL-03/飞边"),
    ("B-BL-19；飞边；粘附框", "B-BL-19/飞边/粘附框"),
    ("py-7A/3孔2夹/图4", "py-7A/3孔2夹/图4"),
    ("S8-19-B01;副框", "S8-19-B01/粘附框"),
    ("FX-40；异形\nR1500", "FX-40/异形\nR1500"),
])
def test_old_semicolon_marks_are_rewritten_with_slashes(old, new) -> None:
    assert gnm.tidy(old) == new


def test_a_number_with_its_own_slash_is_never_split() -> None:
    # 报价单「位置」列的编号原样抄（规则「编号怎么认」）：斜杠是编号的一部分
    assert gnm.base_of("GS-03/MQ4-04") == "GS-03/MQ4-04"
    assert gnm.tidy("GS-03/MQ4-04", add=["异形"]) == "GS-03/MQ4-04/异形"
    assert gnm.base_of("GS-03/MQ4-04/异形/2孔") == "GS-03/MQ4-04"
    assert gnm.tidy("GS-03/MQ4-04") == "GS-03/MQ4-04", "没有记号的编号一个字不动"


@pytest.mark.parametrize("old,new", [
    ("粘附框；BL-02", "BL-02/粘附框"),                 # 哈尔滨华腾那单写在前面的：挪到后面
    ("粘附框;BL-04;飞边", "BL-04/飞边/粘附框"),
    ("异形/GS-03/MQ4-04/2孔", "GS-03/MQ4-04/异形/2孔"),
])
def test_marks_written_before_the_number_move_behind_it(old, new) -> None:
    assert gnm.tidy(old) == new


def test_a_drawing_or_radius_in_front_is_left_as_part_of_the_number() -> None:
    assert gnm.base_of("图4-1/A") == "图4-1/A"
    assert gnm.base_of("R1/B-2") == "R1/B-2"


def test_a_radius_written_on_the_first_line_moves_down() -> None:
    assert gnm.tidy("GS-05/R1500") == "GS-05\nR1500"
    assert gnm.tidy("GS-05/R1500\nR1500") == "GS-05\nR1500", "下一行已经有了不重复"


def test_drop_and_frame() -> None:
    assert gnm.tidy("B-1/异形/飞边", drop={"飞边"}) == "B-1/异形"
    assert gnm.tidy("B-1", frame=True) == "B-1/粘附框"
    assert gnm.has("B-1/3孔/飞边", "holes") and gnm.has("B-1/3孔/飞边", "飞边")
    assert not gnm.has("B-1/3孔", "飞边")


def test_a_cell_of_marks_only_is_left_alone() -> None:
    assert gnm.tidy("") == ""
    assert gnm.tidy("异形") == "异形"


@pytest.mark.parametrize("text,want", [
    ("异形，打孔3个", ["异形", "3孔"]),
    ("钻孔×2，门夹2个", ["2孔2夹"]),
    ("孔位见图", ["打孔"]),
    ("无异形、不带飞边、无副框", []),
    ("φ20孔，孔径20", ["打孔"]),
    ("右侧竖向单边飞边加涂黑", ["飞边"]),
    ("副框粘接加工图三", ["粘附框"]),
    ("8+1.52夹胶+8", []),
])
def test_marks_read_from_a_remark(text, want) -> None:
    assert gnm.marks_from_text(text) == want


def test_every_matcher_strips_the_new_marks() -> None:
    no = "py-7A/3孔2夹/图4/飞边"
    assert norm_glass_no(no) == "py-7A"
    assert norm_no(no) == "PY-7A"
    assert glass_base("S8-19-B01/粘附框") == "S8-19-B01"
    assert no_tokens(no) == {"py-7a"}
    # 老写法照认
    assert norm_glass_no("B-1；异形") == "B-1" and norm_no("B-1；异形") == "B-1"


def test_program_read_rows_pick_up_marks_from_the_remark_column() -> None:
    from bll.formats.sheet_facts import _row_of
    from schemas.order import MaterialLine

    row = _row_of(MaterialLine(glass_no="BL-07", width_mm=1000, height_mm=2000, qty=1, remark="异形，打孔2个，带飞边"))
    assert row["glass_no"] == "BL-07/异形/2孔/飞边"
    framed = _row_of(MaterialLine(glass_no="BL-08", width_mm=1000, height_mm=2000, qty=1, remark="粘副框"))
    assert framed["glass_no"] == "BL-08" and framed["_frame"], "粘附框交给填表那一步按 `_frame` 接"
    plain = _row_of(MaterialLine(glass_no="BL-09", width_mm=1000, height_mm=2000, qty=1, remark="见图"))
    assert plain["glass_no"] == "BL-09"


def test_model_rows_pick_up_marks_from_the_source_grid() -> None:
    from bll.formats.ai_form import _mark_rows_from_grids
    from bll.formats.content import Content

    obj = {"items": [{"glass_no": "C-01"}, {"glass_no": "C-02"}, {"glass_no": "C-03/2孔"}]}
    content = Content(text="", grids=[("料单", [["编号", "宽", "高", "备注"],
                                                ["C-01", "1000", "2000", "异形，打孔4个"],
                                                ["C-02", "800", "1200", ""],
                                                ["C-03", "800", "1200", "打孔3个"]])])
    _mark_rows_from_grids(obj, content)
    assert [it["glass_no"] for it in obj["items"]] == ["C-01/异形/4孔", "C-02", "C-03/2孔"], "已经写了孔数的不接第二份"
