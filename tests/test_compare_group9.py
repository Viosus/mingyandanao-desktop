# -*- coding: utf-8 -*-
"""比对组组9（2026-10-28）：长沙大板玻璃——两份矢量图纸 PDF（CAD 打出来的玻璃大样图）+ 一张聊天截图 → 加工承揽合同。

图纸那一半（轮廓、异形、描出来的尺寸数字）在 `test_pdf_figures.py`；这里是填表那一步跟着改的几处：
- 产品名称：图纸写「HS8+1.9pvb+HS8高透（Low-E双银）+16A+TP15mm厚中空夹层超白玻璃」——HS 是半钢化、TP 是钢化，
  「TP15」原先被当成膜系号去掉（于是报「改了数字」）、小写的「pvb」认不出是胶片（整串不动）、末尾「厚中空夹层超白玻璃」
  是整块玻璃的品种与颜色；
- 膜面：规则的缺省「单层 Low-E 在室外看第二面」只对镀膜在最外那一片成立，这一单 Low-E 在夹胶的里片、朝着中空层，员工写第四面；
- 「膜玻客户提供」：聊天只说「膜玻用安彩双银80」（用哪种膜玻），没说谁提供；
- 单价：聊天「5米内570元一平方 …5-7米770元一平方」，员工按每片最长边落档。
"""
from __future__ import annotations

from bll.formats import ai_form, sheet_facts, wording_pass
from bll.formats.ai_form import FormResult

SRC = "HS8+1.9pvb+HS8高透（Low-E双银）+16A+TP15mm厚中空夹层超白玻璃"
CHAT = ("8+1.9pvb+8双银高透+16A+15全超白钢化夹胶中空5米内570元一平方出厂 "
        "10+1.9pvb+10双银高透+16A+15全超白5-7米770元一平方。浩雨，做个合同，膜玻用安彩双银80，交期20天，30%定金，款清发货")


# ---------------------------------------------------------------- 产品名称

def test_temper_codes_and_the_tail_are_written_out_by_the_program() -> None:
    got, notes = sheet_facts.canonical_config(SRC, "", film_color="透明", temper="钢化", glass_color="超白")
    assert got == "8mm超白半钢化+1.9PVB(透明)+8mm超白高透（Low-E双银）半钢化+16A+15mm超白钢化"
    assert any("钢化代号" in n for n in notes)


def test_a_faithful_rewrite_of_the_drawing_config_passes_the_gate() -> None:
    ok = "8mm超白半钢化+1.9PVB+8mm超白双银Low-E半钢化+16A+15mm超白钢化"
    assert sheet_facts._config_safe(SRC, ok, SRC + CHAT) == ""
    # 「TP15」不是膜系号：原先被去掉、报「改了数字」
    assert sheet_facts._config_safe(SRC, ok, SRC + " TP15") == ""
    # 改了数、把 HS（半钢化）写成钢化的照拦
    assert sheet_facts._config_safe(SRC, ok.replace("15mm", "12mm"), SRC) == "改了数字"
    assert sheet_facts._config_safe(SRC, ok.replace("半钢化", "钢化"), SRC) == "改了钢化程度"


def test_the_factory_film_colour_written_by_the_model_is_not_rejected() -> None:
    rows = [{"product_config": SRC}]
    answer = [{"原文": SRC, "写成": "8mm超白半钢化+1.9PVB(透明)+8mm超白双银Low-E半钢化+16A+15mm超白钢化"}]
    n, _said = sheet_facts.apply_config_names(rows, answer, context=SRC + CHAT,
                                              defaults={"film_color": "透明", "temper": "钢化", "glass_color": "超白"})
    assert n == 1
    assert rows[0]["product_config"] == "8mm超白半钢化+1.9PVB(透明)+8mm超白双银Low-E半钢化+16A+15mm超白钢化"


def test_a_rejected_rewrite_still_prints_the_program_written_name() -> None:
    rows = [{"product_config": SRC}]
    answer = [{"原文": SRC, "写成": "8mm超白半钢化+1.9PVB(透明)+8mm超白双银Low-E半钢化+16Ar(结)+15mm超白钢化"}]
    sheet_facts.apply_config_names(rows, answer, context=SRC,
                                   defaults={"film_color": "透明", "temper": "钢化", "glass_color": "超白"})
    assert rows[0]["product_config"] == "8mm超白半钢化+1.9PVB(透明)+8mm超白高透（Low-E双银）半钢化+16A+15mm超白钢化"


# ---------------------------------------------------------------- 膜面

def test_the_coated_face_is_the_one_toward_the_cavity() -> None:
    assert sheet_facts.lowe_face("8mm超白钢化+1.9PVB（透明）+8mm超白双银Low-E钢化+16A（结）+15mm超白钢化") == 4
    assert sheet_facts.lowe_face(SRC) == 4
    assert sheet_facts.lowe_face("6mm双银Low-E钢化+12A+6mm钢化") == 2
    assert sheet_facts.lowe_face("6mm钢化+12A+6mmLow-E钢化") == 3
    assert sheet_facts.lowe_face("12mmL0W-E钢化+12Ar+12mmL0W-E钢化+12Ar+12mm钢化") is None     # 两片镀膜
    assert sheet_facts.lowe_face("8mm钢化+1.52PVB+8mm钢化") is None


def test_the_default_second_face_is_corrected_from_the_config() -> None:
    out = FormResult()
    items = [{"product_config": "8mm超白钢化+1.9PVB（透明）+8mm超白双银Low-E钢化+16A（结）+15mm超白钢化"}]
    req = "膜系安彩双银80，膜面在室外看第二面；\n精磨四边。"
    got = ai_form._lowe_face_line(out, items, req, CHAT)
    assert got == "膜系安彩双银80，膜面在室外看第四面；\n精磨四边。"
    assert any("第四面" in f for f in out.flags)


def test_a_face_the_source_states_is_left_alone() -> None:
    items = [{"product_config": "8mm超白钢化+1.9PVB+8mm超白双银Low-E钢化+16A+15mm超白钢化"}]
    req = "膜系安彩双银80，膜面在室外看第二面；"
    assert ai_form._lowe_face_line(FormResult(), items, req, "镀膜在外视第2面") == req
    many = "膜系X，膜面在每个单片的外视第2面；"
    assert ai_form._lowe_face_line(FormResult(), items, many, CHAT) == many


# ---------------------------------------------------------------- 膜玻谁提供

def test_naming_the_coated_glass_is_not_saying_who_supplies_it() -> None:
    line = "膜系安彩双银80，膜面在室外看第四面；膜玻客户提供；"
    got, why = wording_pass._vet_line(line, CHAT, set())
    assert "膜玻客户提供" not in got and why
    kept, _ = wording_pass._vet_line(line, "膜玻我司提供，镀膜在外视第4面", {"4"})
    assert "膜玻客户提供" in kept


# ---------------------------------------------------------------- 单价按尺寸分档

EIGHT = (8.0, 1.9, 8.0, 16.0, 15.0)


def test_tier_quotes_remember_which_glass_each_tier_is_for() -> None:
    assert ai_form.tier_quotes(CHAT) == [(0.0, 5000.0, 570.0, EIGHT), (5000.0, 7000.0, 770.0, (10.0, 1.9, 10.0, 16.0, 15.0))]
    # 组4：报价只写了 15 厘的两档，后一档跟前一档
    g4 = "邱爽~超大超厚板玻璃 2026年9月4日 20:19 15超白钢化4米以内130元一平方，4-7米170元一平方，出厂价"
    assert ai_form.tier_quotes(g4) == [(0.0, 4000.0, 130.0, (15.0,)), (4000.0, 7000.0, 170.0, (15.0,))]
    assert ai_form.tier_quotes("4米以内130元，4-7米170元") == [(0.0, 4000.0, 130.0, None), (4000.0, 7000.0, 170.0, None)]
    assert ai_form.tier_quotes("5米内570元，5米内600元，5-7米700元") == [(5000.0, 7000.0, 700.0, None)][:0]   # 同一档两个价
    assert ai_form.tier_quotes("单价570元一平方") == []


def _rows(config: str) -> dict:
    return {"items": [{"glass_no": "N-1", "height_mm": 5070, "width_mm": 1430, "qty": 4, "unit_price": 770,
                       "product_config": config},
                      {"glass_no": "B-1", "height_mm": 6890, "width_mm": 1283, "qty": 1, "unit_price": 770,
                       "product_config": config},
                      {"glass_no": "B-4", "height_mm": 2771, "width_mm": 1350, "qty": 1, "unit_price": None,
                       "product_config": config},
                      {"glass_no": "B-5", "height_mm": 3438, "width_mm": 1400, "qty": 1, "unit_price": 770,
                       "product_config": config},
                      {"glass_no": "X-1", "height_mm": 2000, "width_mm": 1000, "qty": 1, "unit_price": 888,
                       "product_config": config}]}


def test_each_row_takes_the_tier_of_its_longest_edge_for_its_own_glass() -> None:
    from bll.formats.content import Content

    obj = _rows(SRC)
    out = FormResult()
    ai_form._fill_tier_prices(out, obj, Content(text=CHAT))
    # 空着的填上、落错档的改过来、不是这一种玻璃哪一档的价不动；5～7 米那一档写的是 10 厘，8 厘超过 5 米的 B-1、N-1（5070 比
    # 「5米内」长一点，可 5 米正是另一档的起点——不给「长出 5% 以内」的宽限）报价里没有它们这一档：2026-11-24 用户拍板
    # 「空着问人」，模型填的 770 不采用（原先照模型填的），确认窗里问一句
    assert [it["unit_price"] for it in obj["items"]] == [None, None, 570.0, 570.0, 888]
    assert any("落档" in f for f in out.flags)
    assert len(out.price_asks) == 1 and out.price_asks[0][1].startswith("单价（")


def test_a_tier_quoted_for_another_thickness_is_not_used() -> None:
    """组4：「15超白钢化4米以内130元，4-7米170元」是 15 厘的报价，10 厘的那几行不许拿它落档（员工写 80）。"""
    from bll.formats.content import Content

    g4 = "邱爽 2026年9月4日 20:19 15超白钢化4米以内130元一平方，4-7米170元一平方，出厂价"
    obj = {"items": [{"glass_no": "D-XY-04", "height_mm": 2684, "width_mm": 3511, "qty": 1, "unit_price": None,
                      "product_config": "10mm超白钢化"},
                     {"glass_no": "D-XY-02", "height_mm": 2684, "width_mm": 6588, "qty": 1, "unit_price": None,
                      "product_config": "15mm超白钢化"}]}
    ai_form._fill_tier_prices(FormResult(), obj, Content(text=g4))
    assert [it["unit_price"] for it in obj["items"]] == [None, 170.0]
