# -*- coding: utf-8 -*-
"""设备参数：调研之后补的判法、问卷答案那一页（2026-11-15）。

用户对调研报告的拍板：问卷答案存知识页；估计值照常判；软上限每台设备都有；超出 3C 证书范围判要确认；订单上不记外协。

锁的：
- 骨架里原先程序一次都不比的五格（弯钢最小半径、弯 Low-E、最小孔径、高压釜长度、四边精磨）这次都比；
- 新加的次要格（软上限、厚度、薄玻璃、镀膜玻璃、半钢化、几银 Low-E、成品最厚、整片 / 单片最重、3C 证书范围）
  **没填就不查**、填了才比；超出 3C 证书范围判要确认、不判外协；订单写了不打标 / 打客户自带标不查 3C；
- 知识页上的写法认得出（「整片重量不超过 10 吨」「单片最大重量 3800 公斤」「夹胶总厚度不限」「宽超过 N 要确认」「三银不能」）
  并过得了闸门；
- 问卷那一页「写出去什么读回来什么」（每一格往返）；回答带单位（米、吨、公分）换成表上的单位；
- 答案盖在知识库读出的参数表上、不进模型复核、不让知识库那一截版本变（答一题零模型）；模型用不上时只有答案也能判；
- 存那一页走公司知识的权限：第一次新建、之后改，有「审核确认」的当场生效。
模型全是假的（或者根本不叫），库是临时 SQLite。
"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.inbox import capability, plant_answers as pa, plant_parse  # noqa: E402
from bll.inbox import process_review as pr  # noqa: E402
from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN, judge_line  # noqa: E402
from bll.inbox.config import inbox_settings  # noqa: E402
from bll.inbox.glass_spec import read  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.inbox_builders import new_db  # noqa: E402


def _plant(**cells) -> dict:
    """骨架上把判尺寸要用的几格填上（各设备 6000 × 3000 以内、最小 200），开关都能；`cells`：「设备.参数=值」另外填。
    新加的次要格一律留 TODO（= 不查），用例自己填要测的那一格。"""
    plant = copy.deepcopy(pr.template_plant())
    for eq_key, eq in plant["equipment"].items():
        eq["present"] = True
        for key, cell in (eq.get("params") or {}).items():
            if key == "max_long":
                cell["value"] = 6000
            elif key == "max_short":
                cell["value"] = 3000
            elif key in ("min_long", "min_short"):
                cell["value"] = 200
            elif key == "max_plies":
                cell["value"] = 5
            elif key in ("sgp_ok", "bent_ok", "three_pane", "argon", "lowe_ok", "wooden_case", "a_frame"):
                cell["value"] = True
    for path, value in cells.items():
        section, key = path.split(".", 1)
        if section in ("ccc", "handling"):
            plant[section][key] = value
        else:
            plant["equipment"][section]["params"][key]["value"] = value
    return plant


def _j(config, w, h, plant, **kw):
    return judge_line(read(config), w, h, plant, **kw)


# ---------------------------------------------------------------- 判

def test_new_secondary_cells_are_not_checked_until_filled() -> None:
    plant = _plant()
    for config in ("6钢", "4钢", "8半钢", "6双银Low-E钢+12A+6钢", "8+1.52PVB+8", "10钢+12A+10钢+12A+10钢"):
        line = _j(config, 2000, 1000, plant, fine_edge=True, mark="打CCC", holes=[3])
        assert line.status == OK, (config, line.reasons)


def test_soft_limits_apply_to_every_device_and_both_edges() -> None:
    plant = _plant(**{"temper_flat.confirm_short": 2400, "insulating_line.confirm_long": 5000})
    line = _j("6钢", 3000, 2600, plant)
    assert line.status == CONFIRM and "平钢化炉：短边 2600 超过 2400，要跟车间确认" in line.reasons
    line = _j("6钢+12A+6钢", 5500, 2000, plant)
    assert line.status == CONFIRM and any("中空生产线：长边 5500 超过 5000" in r for r in line.reasons)
    # 超过最大值的照旧外协，不再另说要确认
    line = _j("6钢", 3200, 3100, plant)
    assert line.status == OUTSOURCE and not any("要跟车间确认" in r for r in line.reasons)


def test_tempering_thickness_thin_glass_coated_half_and_lowe() -> None:
    plant = _plant(**{"temper_flat.thickness_min": 4, "temper_flat.thickness_max": 19,
                      "temper_flat.thin_below_mm": 5, "temper_flat.thin_max_long": 2400,
                      "temper_flat.thin_max_short": 1200, "temper_flat.coated_max_long": 4500,
                      "temper_flat.hs_ok": False, "temper_flat.lowe_triple": "不能", "temper_flat.lowe_double": True})
    assert _j("22钢", 2000, 1000, plant).status == OUTSOURCE
    line = _j("3钢", 1000, 800, plant)
    assert line.status == CONFIRM and any("比能钢化的最薄 4mm 还薄" in r for r in line.reasons)
    line = _j("5钢", 2600, 1000, plant)
    assert line.status == OUTSOURCE and any("薄玻璃长边最大 2400" in r for r in line.reasons)
    assert _j("6钢", 2600, 1000, plant).status == OK, "6mm 不算薄玻璃"
    line = _j("8单银Low-E钢", 5000, 2000, plant)
    assert line.status == OUTSOURCE and any("镀膜玻璃长边最大 4500" in r for r in line.reasons)
    line = _j("8半钢", 2000, 1000, plant)
    assert line.status == OUTSOURCE and "平钢化炉：半钢化做不了" in line.reasons
    line = _j("6三银Low-E钢+12A+6钢", 2000, 1000, plant)
    assert line.status == OUTSOURCE and "平钢化炉：钢化三银 Low-E做不了" in line.reasons
    assert _j("6双银Low-E钢+12A+6钢", 2000, 1000, plant).status == OK
    # 写了 Low-E 没写几银：按原片那一格的缺省（单银），单银没填 = 不查
    assert _j("6Low-E钢+12A+6钢", 2000, 1000, plant).status == OK


def test_the_five_never_compared_cells_now_count() -> None:
    plant = _plant(**{"temper_bent.radius_min": 2300, "temper_bent.radius_max": 100000,
                      "drilling.hole_min": 6, "laminating.autoclave_long": 5000, "laminating.autoclave_short": 2500,
                      "edging.four_edge_fine": False})
    line = _j("10钢正弯", 2000, 1000, plant, radius=1500)
    assert line.status == OUTSOURCE and "弯钢化炉：半径 R1500 小于最小半径 2300" in line.reasons
    assert _j("10钢正弯", 2000, 1000, plant, radius=3000).status == OK
    assert _j("10钢正弯", 2000, 1000, plant, radius=200000).status == CONFIRM
    line = _j("8钢", 1000, 800, plant, drill=True, holes=[5, 12])
    assert line.status == CONFIRM and "钻孔：孔径 5 小于最小孔径 6，要跟车间确认" in line.reasons
    line = _j("8+1.52PVB+8", 5500, 2000, plant)
    assert line.status == OUTSOURCE and any("超过高压釜最大长度 5000" in r for r in line.reasons)
    line = _j("8+1.52PVB+8", 3000, 2600, plant)
    assert line.status == OUTSOURCE and any("超过高压釜最大宽度 2500" in r for r in line.reasons)
    line = _j("8钢", 2000, 1000, plant, fine_edge=True)
    assert line.status == OUTSOURCE and "双边磨连线：四边精磨做不了" in line.reasons
    assert _j("8钢", 2000, 1000, plant).status == OK, "单子没要精磨就不查"


def test_bent_lowe_unfilled_is_unknown_like_the_other_bent_switches() -> None:
    plant = _plant(**{"temper_bent.lowe_ok": "TODO(plant)"})
    line = _j("8单银Low-E钢正弯", 2000, 1000, plant)
    assert line.status == UNKNOWN and any(n.key == "lowe_ok" for n in line.needs)
    plant = _plant(**{"temper_bent.lowe_ok": False})
    assert _j("8单银Low-E钢正弯", 2000, 1000, plant).status == OUTSOURCE


def test_total_thickness_and_weight() -> None:
    plant = _plant(**{"laminating.max_total_mm": 30, "insulating_line.unit_max_mm": 50,
                      "insulating_line.max_weight_kg": 500, "handling.max_weight_kg": 800})
    line = _j("19+1.52PVB+19", 2000, 1000, plant)
    assert line.status == OUTSOURCE and any("成品总厚 39.52mm 超过最厚 30mm" in r for r in line.reasons)
    line = _j("10钢+16A+10钢+16A+10钢", 2000, 1000, plant)
    assert line.status == OUTSOURCE and any("中空生产线：成品总厚 62mm" in r for r in line.reasons)
    # 5000×2500 的 8+12A+8：12.5㎡ × 16mm × 2.5 = 500 公斤，正好不超
    assert _j("8钢+12A+8钢", 5000, 2500, plant).status == OK
    line = _j("10钢+12A+10钢", 5000, 2500, plant)
    assert line.status == OUTSOURCE and any("约 625 公斤，超过最重 500 公斤" in r for r in line.reasons)
    assert _j("19钢", 5500, 3000, plant).status == OK, "约 784 公斤，没超过全厂单片最重 800"
    assert capability.weight_kg(read("19钢"), 5500, 3000, plant) == pytest.approx(783.75)
    plant["handling"]["max_weight_kg"] = 700
    line = _j("19钢", 5500, 3000, plant)
    assert line.status == OUTSOURCE and any(r.startswith("单片：这一片约 784 公斤") for r in line.reasons)


def test_ccc_scope_is_confirm_not_outsource() -> None:
    plant = _plant(**{"ccc.has_cert": True, "ccc.tempered_t6_max_area_m2": 3, "ccc.tempered_t12_max_area_m2": 8,
                      "ccc.tempered_over12_max_area_m2": 12, "ccc.laminated_min_total_mm": 6.38})
    line = _j("6钢", 2000, 2000, plant)
    assert line.status == CONFIRM and any("6 毫米及以下那一档的最大展开面积 3㎡" in r for r in line.reasons)
    assert _j("8钢", 2000, 2000, plant).status == OK
    assert _j("10钢", 3000, 3000, plant).status == CONFIRM, "9㎡ 超过 6 到 12 毫米那一档的 8㎡"
    assert _j("10钢", 3000, 2500, plant).status == OK
    line = _j("3+0.38PVB+2", 1000, 1000, plant)
    assert line.status == CONFIRM and any("夹层总厚 5.38mm 小于证书最小总厚 6.38mm" in r for r in line.reasons)
    # 订单写了不打标 / 打客户自带标：不查本厂 3C 证书
    assert _j("6钢", 2000, 2000, plant, mark="不打任何钢化标").status == OK
    assert _j("6钢", 2000, 2000, plant, mark="打客户自带标").status == OK
    # 没有 3C 证书：要打 3C 标的要确认，没提打标的不拦
    plant["ccc"]["has_cert"] = "没有"
    line = _j("6钢", 1000, 1000, plant, mark="打CCC+代码")
    assert line.status == CONFIRM and "3C：厂里没有 3C 证书，订单要打 3C 标，要确认" in line.reasons
    assert _j("6钢", 1000, 1000, plant).status == OK
    assert _j("6", 1000, 1000, plant, mark="打CCC").status == OK, "不钢化、不夹层的不归 3C 管"


# ---------------------------------------------------------------- 知识页上的写法

PAGE = """尺寸单位毫米。
- 平钢化炉：长 400～22000，宽 400～3660；超过 18000 的单子要跟车间确认；宽超过 3300 的要跟车间确认；玻璃厚度 4～19；能做半钢化；能钢化单银、双银 Low-E，三银不能。
- 夹胶线：合片长 400～22000，宽 400～3660，高压釜 21000×3660；夹胶总厚度不限；整片重量不超过 10 吨。
- 中空线：长 400～22000，宽 400～3660；中空总厚度不超过 80。
- 单片最大重量 3800 公斤。
"""


def test_knowledge_page_phrases_are_read_and_pass_the_gate() -> None:
    slots = pr.catalog()
    parsed = plant_parse.parse(PAGE, [s.path for s in slots], slots=slots)
    raw = {"values": [{"path": p, "value": v, "quote": parsed.quotes[p]} for p, v in parsed.values.items()]}
    values, _quotes, dropped = pr.gate(raw, slots, PAGE)
    assert dropped == []
    tf = "equipment.temper_flat.params."
    assert values[tf + "confirm_long"] == 18000 and values[tf + "confirm_short"] == 3300
    assert values[tf + "thickness_min"] == 4 and values[tf + "thickness_max"] == 19
    assert values[tf + "hs_ok"] is True and values[tf + "lowe_single"] is True and values[tf + "lowe_double"] is True
    assert values[tf + "lowe_triple"] is False, "「三银不能」：否定写在词后面"
    lam = "equipment.laminating.params."
    assert values[lam + "autoclave_long"] == 21000 and values[lam + "autoclave_short"] == 3660
    assert values[lam + "max_total_mm"] == "不限" and values[lam + "max_weight_kg"] == 10000
    assert values["equipment.insulating_line.params.unit_max_mm"] == 80
    assert values["handling.max_weight_kg"] == 3800


# ---------------------------------------------------------------- 问卷那一页

def _sample_value(slot):
    if slot.kind == "flag":
        return slot.path.endswith(("three_pane", "own_line")) or slot.path.endswith(".present")
    if slot.kind == "list":
        return [4, 6.5, 12]
    if slot.path.endswith("max_plies"):
        return "不限"
    return 1234 if slot.unit != "㎡" else 4.5


def test_every_cell_round_trips_through_the_page() -> None:
    table = pr.catalog()
    values = {s.path: _sample_value(s) for s in table}
    values["equipment.waterjet.present"] = False                 # 没有的设备并成一行
    for path in [p for p in values if p.startswith("equipment.waterjet.params.")]:
        values.pop(path)
    body = pa.render(values, table)
    assert body.splitlines()[0] == pa.HEAD and "- 厂里没有：水刀" in body
    assert "- 平钢化炉：有；最大长边：1234；" in body and "- 单片最大重量：1234 公斤" in body
    got, quotes = pa.read(body, table)
    assert got == values
    assert all(pr._squash(quotes[p]) in pr._squash(body) for p in got)  # noqa: SLF001 - 闸门同一种比法


def test_answers_with_units_are_converted_and_nonsense_is_refused() -> None:
    by = {s.path: s for s in pr.catalog()}
    assert pa.coerce(by["equipment.temper_flat.params.max_long"], "22米") == (22000, "")
    assert pa.coerce(by["equipment.temper_flat.params.max_short"], "366 公分") == (3660, "")
    assert pa.coerce(by["equipment.laminating.params.max_weight_kg"], "10吨") == (10000, "")
    assert pa.coerce(by["handling.max_weight_kg"], 3800) == (3800, "")
    assert pa.coerce(by["equipment.temper_flat.params.hs_ok"], "可以") == (True, "")
    assert pa.coerce(by["ccc.has_cert"], "没有") == (False, "")
    assert pa.coerce(by["raw_glass.thicknesses_mm"], "4、6、8，10") == ([4, 6, 8, 10], "")
    assert pa.coerce(by["equipment.laminating.params.max_total_mm"], "不限") == ("不限", "")
    assert pa.coerce(by["equipment.temper_flat.params.max_long"], "不确定")[0] is pa.REMOVE
    assert pa.coerce(by["equipment.temper_flat.params.max_long"], "22吨")[1], "单位对不上不收"
    assert pa.coerce(by["equipment.temper_flat.params.max_long"], -3)[1]
    assert pa.coerce(by["equipment.temper_flat.params.hs_ok"], "看情况")[1]


def test_estimates_are_taken_at_face_value() -> None:
    """2026-11-16 真跑：「大概 15 平方米」被当成「要一个数」拒掉，模型去掉「大概」重交、人多点一张卡。估计值照收那个数。"""
    by = {s.path: s for s in pr.catalog()}
    area = by["ccc.tempered_t12_max_area_m2"]
    assert pa.coerce(area, "大概 15 平方米") == (15, "")
    assert pa.coerce(area, "约15㎡") == (15, "")
    assert pa.coerce(by["equipment.insulating_line.params.max_weight_kg"], "2吨左右") == (2000, "")
    assert pa.coerce(by["equipment.temper_flat.params.thickness_max"], "19 毫米吧") == (19, "")
    assert pa.coerce(by["equipment.temper_flat.params.thickness_max"], "大概十九")[1], "汉字数照旧不认"
    assert pa.coerce(area, "大概")[1]
    # 照着问法答的界限说法（第二遍真跑：「5毫米及以下」被当成单位对不上）
    assert pa.coerce(by["equipment.temper_flat.params.thin_below_mm"], "5毫米及以下") == (5, "")
    assert pa.coerce(by["equipment.laminating.params.confirm_long"], "18米以上") == (18000, "")
    assert pa.coerce(by["equipment.laminating.params.confirm_long"], "大概18米以上吧") == (18000, "")


def test_clearing_a_cell_the_questionnaire_never_recorded_says_so() -> None:
    """人说知识库里那个数不对、模型交「清掉」：问卷里本来没有这一格，原先回「和已经记下的一样，没有改动」。"""
    out, changes, problems = pa.merge({}, [{"path": "equipment.temper_flat.params.confirm_long", "value": "清掉"}])
    assert out == {} and changes == []
    assert problems == ["平钢化炉长边超过多少要跟车间确认问卷里本来就没记，没有清"]
    _out, _changes, quiet = pa.merge({}, [{"path": "equipment.temper_flat.params.confirm_long", "value": "不知道"}])
    assert quiet == [], "「不知道」问卷里本来就没有，不用说什么"


def test_merge_absent_device_drops_its_params_and_a_param_implies_present() -> None:
    table = pr.catalog()
    cur = {"equipment.waterjet.params.max_long": 3000, "equipment.waterjet.present": True}
    out, changes, problems = pa.merge(cur, [{"path": "equipment.waterjet.present", "value": "没有"},
                                            {"path": "equipment.temper_flat.params.max_long", "value": "22米"},
                                            {"path": "no.such", "value": 1}], table)
    assert out == {"equipment.waterjet.present": False, "equipment.temper_flat.params.max_long": 22000,
                   "equipment.temper_flat.present": True}
    assert problems == ["「no.such」不在设备参数表里"]
    lines = pa.change_lines(changes)
    assert "水刀：有没有这台设备：有 改成 没有" in lines and "平钢化炉最大长边：22000" in lines


def test_save_creates_then_edits_the_page_and_a_reviewer_makes_it_live(tmp_path) -> None:
    conn = new_db(tmp_path)                                    # 单机模式：全部权限都有
    ok, said = pa.save(conn, [{"path": "equipment.temper_flat.params.max_long", "value": 22000},
                              {"path": "ccc.has_cert", "value": "有"}], updated_by="张三（zs）")
    assert ok and said.startswith("已记进公司知识「本厂设备参数（问卷记下的）」：") and said.endswith("已生效。")
    page, values = pa.latest(conn)
    assert page.status == "confirmed" and page.owner == "" and values["equipment.temper_flat.params.max_long"] == 22000
    ok, said = pa.save(conn, [{"path": "equipment.temper_flat.params.max_long", "value": 20000}])
    assert ok and "平钢化炉最大长边：22000 改成 20000" in said
    page2, values2 = pa.latest(conn)
    assert page2.db_id == page.db_id and page2.status == "confirmed"
    assert values2 == {"equipment.temper_flat.params.max_long": 20000, "equipment.temper_flat.present": True,
                       "ccc.has_cert": True}
    ok, said = pa.save(conn, [{"path": "equipment.temper_flat.params.max_long", "value": "20米"}])
    assert not ok and "没有改动" in said


def _answer_page(body: str, *, updated: str = "2026-11-15 10:00:00", status: str = "confirmed") -> Page:
    return Page(slug=pa.SLUG, title=pa.TITLE, body=body, id="db:9", kind="doc", feature="any", owner="",
                status=status, updated_at=updated, db_id=9)


def _knowledge_page() -> Page:
    return Page(slug="plant-能力", title="设备与加工能力", body="- 平钢化炉：长 400～6000，宽 400～3000。",
                id="db:1", kind="doc", feature="any", owner="", status="confirmed", updated_at="2026-11-01", db_id=1)


def test_answers_overlay_the_table_without_asking_the_model_again(tmp_path, monkeypatch) -> None:
    conn = new_db(tmp_path)
    settings = inbox_settings()
    calls = []

    def fake_extract(text, settings, **kw):
        calls.append(text)
        assert "本厂设备参数" not in text and "问卷" not in text, "问卷那一页不交给模型复核"
        return {"ok": True, "plant": pr.fill(pr.template_plant(), {"equipment.temper_flat.params.max_long": 6000}),
                "values": {"equipment.temper_flat.params.max_long": 6000}}, "", False

    monkeypatch.setattr(pr, "extract", fake_extract)
    table = pr.catalog()
    body = pa.render({"equipment.temper_flat.params.max_long": 22000, "equipment.temper_flat.present": True}, table)
    pages = [_knowledge_page(), _answer_page(body)]
    rec, _ = pr.ensure(conn, settings, pages, True)
    assert len(calls) == 1
    assert rec["values"] == {"equipment.temper_flat.params.max_long": 6000}, "知识库读出的那一份照留"
    assert rec["answers"]["equipment.temper_flat.params.max_long"] == 22000
    assert rec["plant"]["equipment"]["temper_flat"]["params"]["max_long"]["value"] == 22000, "以问卷为准"
    # 再答一题：知识库那一截没变，不再问模型，换上新答案
    body2 = pa.render({"equipment.temper_flat.params.max_long": 20000, "equipment.temper_flat.present": True}, table)
    rec2, _ = pr.ensure(conn, settings, [_knowledge_page(), _answer_page(body2, updated="2026-11-15 11:00:00")], True)
    assert len(calls) == 1 and rec2["plant"]["equipment"]["temper_flat"]["params"]["max_long"]["value"] == 20000
    assert pr.record_tag(rec2) != pr.record_tag(rec)
    # 还没确认的答案不生效
    rec3, _ = pr.ensure(conn, settings, [_knowledge_page(), _answer_page(body2, status="pending",
                                                                        updated="2026-11-15 12:00:00")], True)
    assert len(calls) == 1 and rec3["plant"]["equipment"]["temper_flat"]["params"]["max_long"]["value"] == 6000


def test_answers_alone_make_a_usable_table_when_the_model_is_unavailable(tmp_path, monkeypatch) -> None:
    conn = new_db(tmp_path)
    monkeypatch.setattr(pr, "extract", lambda *a, **k: pytest.fail("模型用不上时不读知识库"))
    body = pa.render({"equipment.temper_flat.present": True, "equipment.temper_flat.params.max_long": 6000,
                      "equipment.temper_flat.params.max_short": 3000}, pr.catalog())
    rec, _ = pr.ensure(conn, inbox_settings(), [_knowledge_page(), _answer_page(body)], False)
    assert rec["ok"] and rec["plant"]["equipment"]["temper_flat"]["params"]["max_short"]["value"] == 3000


def test_review_reads_radius_holes_mark_and_edge_from_the_order() -> None:
    assert pr.radius_of("B-3 R1200", "") == 1200.0
    assert pr.radius_of("12AR 125R") is None, "Ar / 125R 不是半径"
    assert pr.radius_of("R1200", "R1500") is None, "两处写的不一样不猜"
    assert pr.hole_dias(["孔径 6，另有 Φ12 孔", "φ 8mm"]) == [6.0, 12.0, 8.0]
