# -*- coding: utf-8 -*-
"""武清那一单的合同（2026-11-14）：天津盛泽建筑工程有限公司「武清区示范区第一批东立面，下沉庭院」——员工照尺寸表、加工图、
单价图开出来的加工承揽合同（`docs/比对组/天津武清区示范区/`，不进 git），拿千问把两种输入各转一遍对照着查出来的几处程序口径：

- 只给加工图时，交给模型的清单（`drawing_sheets.digest_lines`）没有每片的配置，模型照图上散着的字猜，下沉电梯那批夹胶玻璃配成了中空；
  现在「玻璃尺寸表（加工图）」那一份认法认出的配置写进清单（`tag_detail_configs`、`Figure.config`），程序再按编号核一遍（`_drawing_configs`），
  同一种玻璃排在一起（`_group_drawing_rows`）；
- 原件只在配置里写了 Low-E、没写膜面，加工要求里一句膜面都没有（三份有 Low-E 的员工合同都写了「膜面在室外看第二面」）；
- 单价表写「12lowe」，模型写成全称「Low-E」被配置名那道闸当成改了字母；
- 合同那一张的汇总行照没取整的面积加、明细小计照印出来的四位小数加，同一组两张表上差一两个万分位；
- 两种中空 Low-E 各写了一句一模一样的膜系膜面，叫法撞了、退成整串产品名称，印成一行两串产品名称。
"""
from __future__ import annotations

from types import SimpleNamespace

from bll.dwg.features import FeatureIndex, Figure
from bll.formats import ai_form, sheet_facts
from bll.formats.ai_form import FormResult

LOWE = "12钢化Low-e+12Ar+12钢化+12Ar+12钢化（双中空全超白玻璃)"
LOWE_CURVED = "12弯钢化Low-e+12Ar+12弯钢化+12Ar+12弯钢化（双中空全超白玻璃)"
SGP = "12钢化+2.28SGP+12钢化+2.28SGP+12钢化全超白玻璃"
SGP_CURVED = "12弯钢化+2.28SGP+12弯钢化+2.28SGP+12弯钢化全超白玻璃"


def _detail(no: str, curved: bool = False) -> SimpleNamespace:
    return SimpleNamespace(glass_no=no, curved=curved, radius_text="R400" if curved else "", thickness=[])


def _fig(no: str, config: str = "", curved: bool = False) -> Figure:
    return Figure(glass_no=no, qty=1, width=500.0, height=5000.0, detail=_detail(no, curved), curved=curved,
                  config=config, counted=False)


# ---------------------------------------------------------------- 清单里带上每片的配置

def test_the_detail_digest_carries_the_config_column_only_when_one_was_recognised() -> None:
    fx = FeatureIndex(figures=[_fig("下沉电梯玻璃-01", SGP), _fig("下沉电梯玻璃-02", "", curved=True)])
    lines = fx.digest_lines()
    head = next(ln for ln in lines if ln.startswith("玻璃编号"))
    assert head.split(" | ")[5] == "玻璃配置"
    rows = [ln for ln in lines if ln.startswith("下沉电梯玻璃")]
    assert rows[0].split(" | ")[5] == SGP
    assert rows[1].split(" | ")[5] == "-"            # 认不出的那一片写「-」
    # 一片都没认出的图逐字照旧：没有这一列
    plain = FeatureIndex(figures=[_fig("下沉电梯玻璃-01")]).digest_lines()
    assert "玻璃配置" not in next(ln for ln in plain if ln.startswith("玻璃编号"))


def test_detail_configs_are_tagged_with_the_takeoff_reading(monkeypatch) -> None:
    from bll.formats import detail_takeoff, drawing_sheets

    flat, bent = _fig("下沉电梯玻璃-01"), _fig("下沉电梯玻璃-02", curved=True)
    read = SimpleNamespace(features=FeatureIndex(figures=[flat, bent]), details=None, doc=None, pieces=None, sheets=None)
    calls = []

    def fake(r, params=None):
        calls.append(r)
        return {id(flat.detail): (SGP, ""), id(bent.detail): (SGP, "")}

    monkeypatch.setattr(detail_takeoff, "assign_configs", fake)
    lines = drawing_sheets.digest_lines(read)
    assert flat.config == SGP
    assert bent.config == "12弯钢化+2.28SGP+12弯钢化+2.28SGP+12弯钢化全超白玻璃"     # 弯的照「玻璃尺寸表」写成弯钢化
    assert any(SGP in ln for ln in lines)
    drawing_sheets.digest_lines(read)
    assert len(calls) == 1, "同一份 read 只认一次"


# ---------------------------------------------------------------- 程序按编号核产品名称

def _content(*figs: Figure) -> SimpleNamespace:
    return SimpleNamespace(features=FeatureIndex(figures=list(figs)), parts=[])


def test_a_wrongly_guessed_config_is_set_back_to_the_drawing() -> None:
    content = _content(_fig("下沉电梯玻璃-01", SGP), _fig("玻璃-04", LOWE), _fig("玻璃-05", LOWE))
    obj = {"items": [
        {"glass_no": "下沉电梯玻璃-01", "product_config": "12lowe+12AR+12+12AR+12全超白钢化中空"},   # 夹胶配成了中空
        {"glass_no": "玻璃-04", "product_config": "12mm超白Low-E钢化+12Ar(结)+12mm超白钢化+12Ar(结)+12mm超白钢化"},
        {"glass_no": "玻璃-05", "product_config": ""},                                                  # 空着的照图上那一套写
    ]}
    changed = ai_form._drawing_configs(obj, content)  # noqa: SLF001
    by_no = {r["glass_no"]: r["product_config"] for r in obj["items"]}
    assert by_no["下沉电梯玻璃-01"] == SGP
    assert by_no["玻璃-04"].startswith("12mm超白Low-E钢化"), "同一种玻璃、只是写法不同（全称）的不动"
    assert by_no["玻璃-05"] == LOWE
    assert sorted(changed) == ["下沉电梯玻璃-01", "玻璃-05"]


def test_curved_and_flat_of_the_same_thicknesses_are_different_glass() -> None:
    content = _content(_fig("下沉电梯玻璃-02", "12弯钢化+2.28SGP+12弯钢化+2.28SGP+12弯钢化全超白玻璃", curved=True))
    obj = {"items": [{"glass_no": "下沉电梯玻璃-02\nR400",
                      "product_config": "12mm超白钢化+2.28SGP(透明)+12mm超白钢化+2.28SGP(透明)+12mm超白钢化"}]}
    assert ai_form._drawing_configs(obj, content) == ["下沉电梯玻璃-02"]  # noqa: SLF001
    assert "弯" in obj["items"][0]["product_config"]


def test_a_number_with_two_configs_on_the_drawing_is_left_alone() -> None:
    content = _content(_fig("玻璃-04", LOWE), _fig("玻璃-04", SGP))
    obj = {"items": [{"glass_no": "玻璃-04", "product_config": "随便写的"}]}
    assert ai_form._drawing_configs(obj, content) == []  # noqa: SLF001
    assert obj["items"][0]["product_config"] == "随便写的"


def test_rows_all_from_the_drawing_are_grouped_by_glass_kind() -> None:
    content = _content(_fig("下沉电梯玻璃-01", SGP), _fig("下沉电梯玻璃-02", SGP_CURVED, curved=True),
                       _fig("下沉电梯玻璃-03", SGP), _fig("下沉电梯玻璃-04", SGP_CURVED, curved=True))
    obj = {"items": [{"glass_no": f"下沉电梯玻璃-0{i}", "product_config": ""} for i in range(1, 5)]}
    ai_form._drawing_configs(obj, content)  # noqa: SLF001
    assert [r["glass_no"] for r in obj["items"]] == ["下沉电梯玻璃-01", "下沉电梯玻璃-03", "下沉电梯玻璃-02", "下沉电梯玻璃-04"]
    # 有一行不是图上的（料单、聊天来的）：照原件的先后，一行不挪
    obj2 = {"items": [{"glass_no": "下沉电梯玻璃-01", "product_config": SGP},
                      {"glass_no": "下沉电梯玻璃-02", "product_config": SGP_CURVED},
                      {"glass_no": "C1", "product_config": SGP}]}
    ai_form._drawing_configs(obj2, content)  # noqa: SLF001
    assert [r["glass_no"] for r in obj2["items"]] == ["下沉电梯玻璃-01", "下沉电梯玻璃-02", "C1"]


# ---------------------------------------------------------------- 膜面那一行

ITEMS = [{"product_config": "12mm超白Low-E钢化+12Ar(结)+12mm超白钢化+12Ar(结)+12mm超白钢化"},
         {"product_config": "12mm超白Low-E弯钢化+12Ar(结)+12mm超白弯钢化+12Ar(结)+12mm超白弯钢化"},
         {"product_config": "12mm超白钢化+2.28SGP(透明)+12mm超白钢化+2.28SGP(透明)+12mm超白钢化"}]


def test_a_missing_face_line_is_added_from_the_coated_products_only() -> None:
    out = FormResult()
    req = "精磨四边。\n夹层：SGP透明胶片；\n中空：折弯铝条，黑色结构胶，充氩气；"
    got = ai_form._lowe_face_line(out, ITEMS, req, "以上价格含税含运费到武清")  # noqa: SLF001
    assert got.split("\n")[0] == "膜面在室外看第二面；", "夹胶那一种没有镀膜，不算进来"
    assert got.split("\n")[1:] == req.split("\n")
    assert any("第二面" in f for f in out.flags)


def test_the_face_joins_an_existing_film_line() -> None:
    got = ai_form._lowe_face_line(FormResult(), ITEMS, "项目名称：武清区示范区\n膜系安彩单银80；\n精磨四边。", "")  # noqa: SLF001
    assert got == "项目名称：武清区示范区\n膜系安彩单银80，膜面在室外看第二面；\n精磨四边。"


def test_no_face_is_added_when_the_source_says_one_or_it_cannot_be_worked_out() -> None:
    req = "精磨四边。"
    assert ai_form._lowe_face_line(FormResult(), ITEMS, req, "镀膜在外视第4面") == req  # noqa: SLF001
    two = [{"product_config": "12mmL0W-E钢化+12Ar+12mmL0W-E钢化+12Ar+12mm钢化"}]       # 两片镀膜：算不出一面
    assert ai_form._lowe_face_line(FormResult(), two, req, "") == req  # noqa: SLF001
    plain = [{"product_config": "12mm超白钢化+2.28SGP(透明)+12mm超白钢化"}]              # 没有镀膜
    assert ai_form._lowe_face_line(FormResult(), plain, req, "") == req  # noqa: SLF001


# ---------------------------------------------------------------- lowe 就是 Low-E

def test_lowe_written_as_low_e_passes_the_name_gate() -> None:
    src = "12lowe+12AR+12+12AR+12全超白钢化中空"
    ok = "12mm超白Low-E钢化+12Ar+12mm超白钢化+12Ar+12mm超白钢化"
    assert sheet_facts._config_safe(src, ok, src) == ""  # noqa: SLF001
    # 镀膜拿掉照拦
    assert sheet_facts._config_safe(src, "12mm超白钢化+12Ar+12mm超白钢化+12Ar+12mm超白钢化", src) != ""  # noqa: SLF001


# ---------------------------------------------------------------- 原件没提暖边就不写暖边条

def test_a_warm_edge_spacer_the_source_never_mentions_is_taken_out() -> None:
    from bll.formats import wording_pass

    got, said = wording_pass._vet_line("中空：暖边条，黑色结构胶，充氩气；", "以上价格含税含运费到武清", set())  # noqa: SLF001
    assert got == "中空：黑色结构胶，充氩气；"
    assert "暖边" in said
    # 原件写了暖边的照留（组8「12Ar+12L0W-E(暖边)」、订单组1「暖边条」）
    kept, _ = wording_pass._vet_line("中空：暖边条，黑色结构胶，充氩气；", "12+12Ar+12L0W-E(暖边)", set())  # noqa: SLF001
    assert kept == "中空：暖边条，黑色结构胶，充氩气；"


# ---------------------------------------------------------------- 汇总与小计一个口径

def test_subtotals_and_the_contract_summary_add_the_same_unrounded_areas() -> None:
    from bll import exports_piece_sheet as sheet

    items = [{"product_config": "A", "glass_no": f"P{i}", "qty": 1, "area_m2": a, "_area_exact": e,
              "unit_price": 100, "amount": round(e * 100, 2), "_amount_exact": e * 100}
             for i, (a, e) in enumerate([(1.0000, 1.00004), (1.0000, 1.00004), (1.0000, 1.00004)])]
    summary = [r for r in sheet.build_summary_rows({"items": items}) if r["kind"] == "piece"][0]
    body = sheet.build_body_rows({"items": items})
    sub = next(r for r in sheet.with_subtotals(body, SimpleNamespace()) if r["kind"] == "subtotal")
    assert summary["area"] == sub["area"] == 3.0001
    assert sub["amount"] == summary["amount"] == 300.01
    # 没有没取整的那一格（库里的行、模型抄的）照印出来的加，同原先
    plain = [{"product_config": "A", "qty": 1, "area_m2": 1.5, "amount": 150.0}] * 2
    sub2 = next(r for r in sheet.with_subtotals(sheet.build_body_rows({"items": plain}), SimpleNamespace())
                if r["kind"] == "subtotal")
    assert sub2["area"] == 3 and sub2["amount"] == 300


# ---------------------------------------------------------------- 价目表：落进哪档填哪档，落不进的空着问人

#: 武清那张单价图看图抄出来的样子（表名接在表头前面）
PRICE_TABLE = ("报价单：配置|规格|单价\n"
               "8lowe+12AR+8+12AR+8全超白钢化中空|常规|330\n"
               "12lowe+12AR+12+12AR+12全超白钢化中空|4-5米|450\n"
               "12lowe+12AR+12+12AR+12全超白弯钢化中空|4-5米|1450\n"
               "15lowe+12AR+15+12AR+15全超白钢化中空|6-7米|750\n"
               "12+2.28sgp+12+2.28sgp+12全超白钢化夹胶|10-11米|1780\n"
               "12+2.28sgp+12全超白钢化夹胶|4米内|1020\n"
               "以上价格含税含运费到武清")
FLAT = "12mm超白Low-E钢化+12Ar(结)+12mm超白钢化+12Ar(结)+12mm超白钢化"
BENT = "12mm超白Low-E弯钢化+12Ar(结)+12mm超白弯钢化+12Ar(结)+12mm超白弯钢化"
LAM = "12mm超白钢化+2.28SGP(透明)+12mm超白钢化+2.28SGP(透明)+12mm超白钢化"
LAM_BENT = "12mm超白弯钢化+2.28SGP(透明)+12mm超白弯钢化+2.28SGP(透明)+12mm超白弯钢化"


def test_a_price_table_is_read_into_tiers_that_tell_flat_from_curved() -> None:
    tiers = ai_form.table_tier_quotes(PRICE_TABLE)
    by = {(t[3], t[4]): (t[0], t[1], t[2]) for t in tiers}
    five = (12.0, 12.0, 12.0, 12.0, 12.0)
    assert by[(five, False)] == (4000.0, 5000.0, 450.0)
    assert by[(five, True)] == (4000.0, 5000.0, 1450.0)
    assert by[((8.0, 12.0, 8.0, 12.0, 8.0), False)] == (0.0, float("inf"), 330.0)   # 「常规」不分尺寸
    assert ai_form.tier_quotes(PRICE_TABLE) == [], "档与价不挨着写，老的认法一档都认不出"
    assert ai_form.table_tier_quotes("配置|规格|单价\n12+12A+12|4-5米|450") == [], "一行价不算价目表"


def _row(no: str, cfg: str, h: float, w: float, price=None) -> dict:
    return {"glass_no": no, "product_config": cfg, "height_mm": h, "width_mm": w, "qty": 1, "unit_price": price}


def test_rows_take_the_tier_they_fall_in_and_the_rest_are_asked() -> None:
    obj = {"items": [_row("玻璃-04", FLAT, 4665, 2968), _row("玻璃-01", BENT, 4665, 2022),
                     _row("立面玻璃1", FLAT, 3592, 1381.3, 450),         # 比最低一档还短，模型照表填了 450
                     _row("下沉电梯玻璃-01", LAM, 5844, 300, 1780),      # 只报了 10-11 米那一档
                     _row("下沉电梯玻璃-02", LAM_BENT, 5844, 298, 1780),  # 表上没有弯的三层夹胶
                     _row("下沉电梯玻璃-03", LAM, 5844, 501, 1600)]}      # 别处谈的价（不是表上的）照留
    out = FormResult()
    ai_form._fill_tier_prices(out, obj, SimpleNamespace(text=PRICE_TABLE))  # noqa: SLF001
    price = {r["glass_no"]: r["unit_price"] for r in obj["items"]}
    assert price["玻璃-04"] == 450 and price["玻璃-01"] == 1450
    assert price["立面玻璃1"] is None and price["下沉电梯玻璃-01"] is None and price["下沉电梯玻璃-02"] is None
    assert price["下沉电梯玻璃-03"] == 1600
    labels = [lab for _k, lab, _c in out.price_asks]
    assert labels == [f"单价（{FLAT}）", f"单价（{LAM}）", f"单价（{LAM_BENT}）"]
    assert all(k.startswith(ai_form.PRICE_ASK) and k.startswith(ai_form.EXTRA_ASK) for k, _l, _c in out.price_asks)
    assert any("落不进价目表" in f and "清掉" in f for f in out.flags)


def test_a_price_answered_in_the_window_rebuilds_the_money() -> None:
    obj = {"items": [_row("下沉电梯玻璃-01", LAM, 5844, 300), _row("下沉电梯玻璃-03", LAM, 5844, 501)],
           "requirements": "精磨四边。"}
    out = FormResult()
    ai_form._fill_tier_prices(out, obj, SimpleNamespace(text=PRICE_TABLE))  # noqa: SLF001
    key = out.price_asks[0][0]
    out.prebuild = {"obj": obj, "kwargs": {"layout_key": "contract", "source_text": PRICE_TABLE}}
    values, data = ai_form.rebuild(out, {key: "1600"})
    rows = data["items"]
    assert [r["unit_price"] for r in rows] == [1600, 1600]
    assert rows[0]["amount"] is not None and data["total_amount"] is not None
    # 确认窗那一头：借 extra_asks 进去、答了不当模板上的格子并进来
    from bll.formats.any_export import _plan_asks

    form = SimpleNamespace(values={}, extra_asks=list(out.price_asks))
    assert (key, out.price_asks[0][1], "") in _plan_asks(form, SimpleNamespace(template=""))


def test_the_price_question_names_the_product_as_it_is_printed() -> None:
    out = FormResult()
    raw = "12钢化+2.28SGP+12钢化+2.28SGP+12钢化全超白玻璃"
    out.price_asks = [(f"{ai_form.PRICE_ASK}0", f"单价（{raw}）", [])]
    out.price_ask_sources = {f"{ai_form.PRICE_ASK}0": [raw]}
    out.prebuild = {"obj": {"items": [{"product_config": raw}]}}
    out.data = {"items": [{"product_config": LAM}]}
    assert ai_form._price_ask_labels(out) == [(f"{ai_form.PRICE_ASK}0", f"单价（{LAM}）", [])]  # noqa: SLF001
    out.data = {"items": []}                      # 两份行数对不上：照问的时候那一份
    assert ai_form._price_ask_labels(out)[0][1] == f"单价（{raw}）"  # noqa: SLF001


# ---------------------------------------------------------------- 几种玻璃一模一样的膜系膜面只写一句

def test_the_same_film_line_from_every_coated_kind_is_written_once_without_labels() -> None:
    from bll.formats.req_assemble import assemble, labels_for

    a = "12mm超白Low-E钢化+12Ar(结)+12mm超白钢化+12Ar(结)+12mm超白钢化"
    b = "12mm超白Low-E弯钢化+12Ar(结)+12mm超白弯钢化+12Ar(结)+12mm超白弯钢化"
    c = "12mm超白钢化+2.28SGP(透明)+12mm超白钢化+2.28SGP(透明)+12mm超白钢化"
    labels = labels_for([a, b, c])
    film = "膜系Low-e，膜面在室外看第二面；"
    got = assemble(["精磨四边。"], [(a, labels[a], [film]), (b, labels[b], [film]), (c, labels[c], [])])
    assert film in got
    assert not any(a in ln or b in ln for ln in got), got
