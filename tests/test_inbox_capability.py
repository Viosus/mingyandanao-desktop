"""工厂能不能做、哪些要外协（`bll/inbox/capability.py`，2026-09-28）。

模板里设备尺寸全是 TODO(plant)：判到它就说「判断不了」，不当成能做也不当成不能做。
填了数的那几条用例由 `_filled()` 在模板上铺一份假设备参数（只在用例里）。
"""

from __future__ import annotations

import copy

from bll.inbox import capability, service
from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN, judge, judge_line, missing_params
from bll.inbox.config import plant_settings
from bll.inbox.glass_spec import read
from tests.inbox_builders import add_contract, add_file, add_material, add_order, new_db


def _filled(**over) -> dict:
    """模板上把每个 TODO 都填成宽松的值：尺寸最大 10000、最小 1，开关都是「能」，设备都有。"""
    plant = copy.deepcopy(plant_settings())
    plant["raw_glass"]["brands"] = ["某品牌"]
    for eq in plant["equipment"].values():
        eq["present"] = True
        for key, p in (eq.get("params") or {}).items():
            if capability.is_todo(p.get("value")):
                if key.startswith("min") or key == "radius_min":
                    p["value"] = 1
                elif key.startswith("max") or key.endswith("_long") or key == "hole_max":
                    p["value"] = 10000
                elif key == "max_plies":
                    p["value"] = 5
                else:
                    p["value"] = True
    for path, value in over.items():
        eq_key, key = path.split(".")
        if key == "present":
            plant["equipment"][eq_key]["present"] = value
        else:
            plant["equipment"][eq_key]["params"][key]["value"] = value
    return plant


def _lines(*rows):
    return [{"product_config": c, "width_mm": w, "height_mm": h} for c, w, h in rows]


# ---------------------------------------------------------------- 框架：还没填的参数

def test_template_lists_every_unfilled_parameter_with_a_question():
    missing = missing_params(plant_settings())
    titles = [p.title for p in missing]
    assert "平钢化炉有没有这台设备" in titles
    assert "平钢化炉最大长边" in titles
    furnace = next(p for p in missing if p.equipment == "temper_flat" and p.key == "max_long")
    assert furnace.unit == "mm" and furnace.ask.endswith("？")
    # 文档写明了的不算没填：切割厚度 3–22mm、CNC 与水刀是有的
    assert not any(p.equipment == "cutting" and p.key.startswith("thickness") for p in missing)
    assert not any(p.equipment in ("cnc", "waterjet") and p.key == "present" for p in missing)
    assert all(p.ask for p in missing)


def test_filled_plant_has_nothing_missing():
    assert missing_params(_filled()) == []


def test_unfilled_parameters_mean_unknown_not_ok_or_outsource():
    v = judge(_lines(("6钢+12A+6钢", 1200, 2400)), plant_settings())
    assert v.status == UNKNOWN
    assert v.summary.startswith("判断不了（1 行，设备参数还没填")
    assert v.chip == ""                                     # 判断不了不上卡片
    assert any(p.title == "平钢化炉有没有这台设备" for p in v.missing)


# ---------------------------------------------------------------- 判

def test_everything_within_limits_is_doable():
    v = judge(_lines(("6钢+12A+6钢", 1200, 2400), ("8+1.52PVB+8", 900, 1800)), _filled())
    assert v.status == OK and v.summary == "工厂能做"


def test_oversize_for_the_furnace_is_outsourced_with_the_reason():
    plant = _filled(**{"temper_flat.max_long": 3600, "temper_flat.max_short": 2440})
    v = judge(_lines(("6钢", 1200, 2400), ("6钢", 2500, 4000)), plant)
    assert v.status == "partial" and v.summary == "部分外协（1 行）" and v.chip == "外协 1 行"
    out = next(g for g in v.groups if g.status == OUTSOURCE)
    assert "平钢化炉：长边 4000 超过最大 3600" in out.reasons
    assert "平钢化炉：短边 2500 超过最大 2440" in out.reasons


def test_a_missing_machine_means_outsource():
    v = judge(_lines(("12均质+12A+12", 1000, 1000)), _filled(**{"heat_soak.present": False}))
    assert v.status == OUTSOURCE and v.chip == "需外协"
    assert "均质炉（热浸炉）：厂里没有这台设备" in v.groups[0].reasons


def test_temper_after_coating_is_outsourced_per_the_standard():
    lines = _lines(("6双银Low-E钢+12A+6钢", 1000, 1000), ("6钢", 1000, 1000))
    assert capability.coat_after_temper_in(["要求先钢化后镀膜"], plant_settings())
    v = judge(lines, _filled(), coat_after_temper=True)
    out = [g for g in v.groups if g.status == OUTSOURCE]
    assert len(out) == 1 and out[0].config.startswith("6双银Low-E")     # 只有镀膜那一种
    assert "先钢化后镀膜" in out[0].reasons[0]


def test_off_list_thicknesses_are_to_confirm_not_outsourced():
    line = judge_line(read("5钢+14A+5钢"), 1000, 1000, _filled())
    assert line.status == CONFIRM
    assert any("原片厚度 5mm" in r for r in line.reasons)
    assert any("中空层 14mm" in r for r in line.reasons)


def test_film_thickness_stacking():
    assert judge_line(read("8+1.52PVB+8"), 1000, 1000, _filled()).status == OK       # 0.76 × 2
    assert judge_line(read("8+2.28SGP+8"), 1000, 1000, _filled()).status == OK
    odd = judge_line(read("8+1.0PVB+8"), 1000, 1000, _filled())
    assert odd.status == CONFIRM and any("叠不出来" in r for r in odd.reasons)


def test_capability_switches():
    no_argon = _filled(**{"insulating_line.argon": "不能"})
    assert judge_line(read("6+12Ar+6"), 1000, 1000, no_argon).status == OUTSOURCE
    assert judge_line(read("6+12A+6"), 1000, 1000, no_argon).status == OK
    triple = _filled(**{"insulating_line.three_pane": False})
    assert judge_line(read("6+12A+6+12A+6"), 1000, 1000, triple).status == OUTSOURCE


def test_missing_size_or_unreadable_config_is_unknown():
    assert judge_line(read("6钢"), None, 1000, _filled()).status == UNKNOWN
    assert judge_line(read("钢化玻璃6mm"), 1000, 1000, _filled()).status == UNKNOWN
    assert judge([], _filled()).summary == "没收到料单明细，判断不了"


def test_evaluate_puts_the_verdict_into_the_summary_and_chip(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="精磨四边")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢", 2500, 4000)])
    plant = _filled(**{"temper_flat.max_long": 3600})
    res = service.evaluate(conn, oid, plant=plant)
    assert "工厂判断：需外协" in res.summary()
    # 还缺东西时卡片先说缺几项；外协排在缺项、冲突之后
    assert res.chip()[0].startswith("缺 ")
    res2 = service.evaluate(conn, oid)                     # 模板参数：判断不了，只进页签不上卡片
    assert "判断不了" in res2.summary()
