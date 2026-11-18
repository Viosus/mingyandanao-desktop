# -*- coding: utf-8 -*-
"""换 qwen4-max 之后比对组真跑照出来的三处写法，由程序兜住（2026-11-17）。

同一批规则、只换文本模型（qwen3.8-max → qwen4-max）跑 13 组比对组，差异数几乎一样，但 qwen4-max 多出三种写法：
- 组9、武清加工图：原件没写膜面、每种产品只有一片镀膜，它照规则缺省写成「每个单片的外视第2面」（几片都镀膜时的写法），
  员工写「第四面」「第二面」——程序本来就算得出这一面（`sheet_facts.lowe_face`）；
- 武清加工图：把整串产品名称抄进了「中空：」那一行；
- 组9：多了一行光秃秃的「中空；」。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import ai_form  # noqa: E402
from bll.formats.req_assemble import merge_lines  # noqa: E402

G9 = "8mm超白半钢化+1.9PVB(透明)+8mm超白双银Low-E半钢化+16A(结)+15mm超白钢化"
WQ = "12mm超白Low-E钢化+12Ar(结)+12mm超白钢化+12Ar(结)+12mm超白钢化"


def test_the_many_pane_phrasing_is_replaced_when_only_one_pane_is_coated():
    out = ai_form.FormResult()
    req = "膜系安彩双银80，膜面在室外看每个单片的外视第2面；\n中空：折弯铝条，黑色结构胶；"
    got = ai_form._lowe_face_line(out, [{"product_config": G9}], req, "下单说明：膜玻用安彩双银80")
    assert got.splitlines()[0] == "膜系安彩双银80，膜面在室外看第四面；"
    assert any("第四面" in f for f in out.flags)
    out = ai_form.FormResult()
    got = ai_form._lowe_face_line(out, [{"product_config": WQ}], "膜面在室外看每个单片的外视第2面；", "12lowe")
    assert got == "膜面在室外看第二面；"


def test_the_many_pane_phrasing_stays_when_several_panes_are_coated_or_the_source_says_a_face():
    two = "6mm超白双银Low-E钢化+12Ar+6mm超白单银Low-E钢化+12Ar+6mm超白钢化"
    req = "膜面在室外看每个单片的外视第2面；"
    assert ai_form._lowe_face_line(ai_form.FormResult(), [{"product_config": two}], req, "") == req
    assert ai_form._lowe_face_line(ai_form.FormResult(), [{"product_config": G9}], req, "膜面第2面") == req


def test_a_product_name_glued_into_the_insulating_line_is_taken_out():
    req = ("中空：折弯铝条，黑色结构胶，12mm超白Low-e弯钢化+12Ar+12mm超白弯钢化+12Ar+12mm超白弯钢化充氩气，"
           "12mm超白Low-e钢化+12Ar+12mm超白钢化+12Ar+12mm超白钢化充氩气；飞边见图纸，飞边涂黑；")
    got = ai_form._tidy_insulating(req, [{"product_config": WQ}])
    assert got == "中空：折弯铝条，黑色结构胶，充氩气；飞边见图纸，飞边涂黑；"


def test_an_ordinary_insulating_line_is_not_touched_by_that_guard():
    req = "中空：折弯铝条，黑色结构胶，胶深14mm，充氩气；"
    assert ai_form._tidy_insulating(req, [{"product_config": WQ}]) == req


def test_a_bare_process_line_folds_into_its_own_line_or_goes():
    assert merge_lines(["夹层：PVB透明胶片；", "中空；", "中空：折弯铝条，黑色结构胶；"]) == [
        "夹层：PVB透明胶片；", "中空：折弯铝条，黑色结构胶；"]
    assert merge_lines(["精磨四边。", "中空；"]) == ["精磨四边。"]
    assert merge_lines(["1、精磨四边；", "2、中空；", "3、裸片，自提。"]) == ["1、精磨四边；", "2、裸片，自提。"]
