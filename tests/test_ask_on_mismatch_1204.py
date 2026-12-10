# -*- coding: utf-8 -*-
"""对不上就问人，第二批（2026-12-04 用户：「1-6都可以改，7应该是要给临时信息更高权重，8暂且可以不用动。」）。

1-6 都是整理那条路上「两边对不上、程序自己挑了一边或只说一句」的地方，改成缺漏确认窗里问、一个都不预选、人留空照原样：
1. 原件里写着两个不一样的定金：原先两个都不用、渲染那边接着按本厂缺省 30% 印上去；
2. 两遍里只在一遍有的行：原先只记个数，第一遍多读的照印、第二遍多读的丢掉；
3. 宽 / 高 / 数量 / 单价在原文里找不到、落地前核对清掉了：原先只在提示条上说一句，逐行的格子不进确认窗；
4. 订货明细两遍行数不一样：原先不比、照第一遍（`test_format_workflow_parity_1113` 锁着）；
5. 原件写的合计和逐行加出来的对不上：原先两个都不印就完了；
6. 按尺寸报价，落在两档中间、比最高一档长一点：原先取上面那一档 / 最高那一档（`test_mark_regroup` 锁着落档）。
7. 临时信息压过程序照 Excel 读的逐片与合同原件的钱：原先只说一句「没按临时信息改」。
模型全是假的。
"""

from __future__ import annotations

import copy

from bll.formats import ai_form, twice
from bll.formats.content import Content

_SOURCE = "下单资料\n产品名称：15超白钢+18Ar暖边(结)+15超白钢\nC001  6451  1782  2片  单价700元/㎡\n"
_ITEM = {"product_config": "15超白钢+18Ar暖边(结)+15超白钢", "glass_no": "C001",
         "height_mm": 6451, "width_mm": 1782, "qty": 2, "area_m2": None, "unit_price": 700, "amount": None}


def _fill(monkeypatch, reply: dict, text: str = _SOURCE, layout: str = "contract"):
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: (copy.deepcopy(reply), ""))
    return ai_form.fill_doc_form(Content(path="下单资料.txt", kind="text", fmt="text", text=text, ok=True), layout)


def _asks(form) -> dict:
    return {k: (label, choices) for k, label, choices in form.extra_asks}


# ---------------------------------------------------------------- 1 定金两处说法不一样

def test_two_different_deposits_are_asked_and_the_factory_default_is_not_used(monkeypatch) -> None:
    from bll.exports_contract_xls import default_deposit

    text = _SOURCE + "聊天：定金10000\n合同备注：定金 20000 元\n"
    form = _fill(monkeypatch, {"items": [dict(_ITEM)], "deposit": "10000", "texts": []}, text=text)
    asked = _asks(form)[ai_form.DEPOSIT_ASK]
    assert asked[0] == "预付定金" and [c.split("（")[0] for c in asked[1]] == ["10000", "20000"]
    assert form.data["deposit"] is None and form.data["balance"] is None, "模型挑了一个也不采用"
    assert default_deposit(form.data["total_amount"], form.data) == (None, ""), "问过人的不按本厂缺省补"
    _values, data = ai_form.rebuild(form, {ai_form.DEPOSIT_ASK: asked[1][1]})
    assert data["deposit"] == 20000 and data["balance"] == round(16093.95 - 20000, 2)


def test_a_single_deposit_is_still_taken_without_asking(monkeypatch) -> None:
    form = _fill(monkeypatch, {"items": [dict(_ITEM)], "texts": []}, text=_SOURCE + "定金10000\n")
    assert ai_form.DEPOSIT_ASK not in _asks(form) and form.data["deposit"] == 10000


def test_a_deposit_in_the_notes_wins_without_asking(monkeypatch) -> None:
    text = ("【第 1 份 / 共 2 份：下单资料.txt】\n" + _SOURCE + "定金10000\n"
            "【第 2 份 / 共 2 份：临时信息】\n定金改成15000\n")
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: ({"items": [dict(_ITEM)], "texts": []}, ""))
    from bll.formats import content as content_mod

    monkeypatch.setattr(content_mod, "split_notes", lambda c: (_SOURCE + "定金10000\n", "定金改成15000\n"))
    monkeypatch.setattr(content_mod, "notes_beside_files", lambda c: True)
    form = ai_form.fill_doc_form(Content(path="下单资料.txt", kind="text", fmt="text", text=text, ok=True), "contract")
    assert ai_form.DEPOSIT_ASK not in _asks(form)
    assert form.data["deposit"] == 15000
    assert any("预付定金按临时信息" in f for f in form.flags), form.flags


# ---------------------------------------------------------------- 2 两遍里只在一遍有的行

def _row(no: str, h=1000, w=2000, q=1) -> dict:
    return {"product_config": "6mm钢化", "glass_no": no, "height_mm": h, "width_mm": w, "qty": q,
            "area_m2": None, "unit_price": 100, "amount": None}


def test_rows_only_one_run_read_are_asked_keep_or_skip() -> None:
    a = {"items": [_row("BL-01"), _row("BL-02"), _row("BL-02", 1500)]}
    b = {"items": [_row("BL-01"), _row("BL-02"), _row("BL-03", 800)]}
    res = twice.compare(a, b, header={})
    assert [(i, occ) for i, _no, occ, _l in res.only_a] == [(2, 1)], "BL-02 两行里第二行（1500）只在第一遍有"
    assert len(res.add_rows) == 1 and res.add_rows[0]["glass_no"] == "BL-03"
    data = {"items": [_row("BL-01"), _row("BL-02"), _row("BL-02", 1500)]}
    twice.asks_after_build(res, data, {}, [])
    keys = dict(res.asks)
    assert "twice:rows.drop.2" in keys and "BL-02（1500×2000，1 片）这一行" == keys["twice:rows.drop.2"]
    assert "twice:rows.add.0" in keys and res.choices["twice:rows.add.0"] == [twice.ROW_KEEP, twice.ROW_SKIP]


def test_the_answers_drop_and_add_rows_and_blank_keeps_things_as_they_were() -> None:
    a = {"items": [_row("BL-01"), _row("BL-02")]}
    b = {"items": [_row("BL-01"), _row("BL-03", 800)]}
    res = twice.compare(a, b, header={})
    out = ai_form.FormResult()
    ai_form._build(out, copy.deepcopy(a), "order")                              # noqa: SLF001
    out.twice = res
    out.prebuild = {"obj": copy.deepcopy(a), "kwargs": {"layout_key": "order"}}
    twice.asks_after_build(res, out.data, out.values, [])
    keys = dict(res.asks)
    assert "twice:rows.drop.1" in keys and "twice:rows.add.0" in keys
    _values, data = ai_form.rebuild(out, {"twice:rows.drop.1": twice.ROW_SKIP, "twice:rows.add.0": twice.ROW_KEEP})
    assert [r["glass_no"] for r in data["items"]] == ["BL-01", "BL-03"]
    assert ai_form.rebuild(out, {"twice:rows.drop.1": twice.ROW_KEEP, "twice:rows.add.0": twice.ROW_SKIP}) is None, \
        "选的是照原样的那一项：什么都不改"


def test_the_same_piece_in_a_group_of_different_length_is_not_asked() -> None:
    a = {"items": [_row("BL-01"), _row("BL-01", 1500)]}
    b = {"items": [_row("BL-01")]}
    res = twice.compare(a, b, header={})
    assert len(res.only_a) == 1 and res.only_a[0][2] == 1, "一样的那一片先配掉，只问多出来的那一行"
    assert res.add_rows == []


# ---------------------------------------------------------------- 3 原文里找不到、清掉了的格

def test_a_width_not_in_the_source_is_asked_with_the_models_value_as_a_choice(monkeypatch) -> None:
    form = _fill(monkeypatch, {"items": [dict(_ITEM, width_mm=1800)], "texts": []})
    key = f"{ai_form.CELL_ASK}0.width_mm"
    assert _asks(form)[key] == ("C001 宽", ["1800（原件里没找到）"])
    assert form.data["items"][0]["width_mm"] is None
    _values, data = ai_form.rebuild(form, {key: "1782"})
    assert data["items"][0]["width_mm"] == 1782 and data["items"][0]["amount"] == 16093.95


def test_a_cell_the_two_runs_already_ask_about_is_not_asked_twice(monkeypatch) -> None:
    form = _fill(monkeypatch, {"items": [dict(_ITEM, width_mm=1800)], "texts": []})
    form.twice = twice.Result(asks=[("twice:items.0.size", "C001 高×宽（mm）")])
    form.extra_asks = [a for a in form.extra_asks if not a[0].startswith(ai_form.CELL_ASK)]
    ai_form._cleared_asks(form)                                                  # noqa: SLF001
    assert not [k for k, _l, _c in form.extra_asks if k.startswith(ai_form.CELL_ASK)]


# ---------------------------------------------------------------- 5 合计对不上

def test_a_total_that_disagrees_is_asked_with_both_numbers(monkeypatch) -> None:
    form = _fill(monkeypatch, {"items": [dict(_ITEM)], "total_amount": 16000, "texts": []},
                 text=_SOURCE + "合计金额：16000 元\n")
    key = ai_form.TOTAL_ASK + "total_amount"
    assert _asks(form)[key] == ("合计金额", ["16000（原件写的）", "16093.95（逐行加的）"])
    assert form.data["total_amount"] is None
    _values, data = ai_form.rebuild(form, {key: "16000（原件写的）"})
    assert data["total_amount"] == 16000
    _values, data = ai_form.rebuild(form, {key: "16093.95（逐行加的）"})
    assert data["total_amount"] == 16093.95


# ---------------------------------------------------------------- 6 落在两档中间

def test_a_piece_in_a_gap_between_two_tiers_gets_its_price_asked(monkeypatch) -> None:
    text = "产品名称：10mm超白钢化\nA-01 2000 3000 1片\nA-02 2000 5000 1片\n10mm超白钢化 4米以内80元，6-7米130元\n"
    rows = [dict(_row("A-01", 2000, 3000), product_config="10mm超白钢化", unit_price=None),
            dict(_row("A-02", 2000, 5000), product_config="10mm超白钢化", unit_price=130)]
    form = _fill(monkeypatch, {"items": rows, "texts": []}, text=text, layout="order")
    prices = [(r["glass_no"], r["unit_price"]) for r in form.data["items"]]
    assert prices == [("A-01", 80.0), ("A-02", None)], "5 米落在「4米以内」与「6-7米」中间：不取上面那一档"
    assert [k for k in _asks(form) if k.startswith(ai_form.PRICE_ASK)], form.extra_asks


# ---------------------------------------------------------------- 7 临时信息压过程序照 Excel 读的

def test_notes_change_the_rows_the_program_read_when_the_numbers_are_in_the_notes() -> None:
    rows = [dict(_row("BL-01"), area_m2=2.0), dict(_row("BL-02"), area_m2=2.0)]
    model = [dict(_row("BL-01", 1000, 2000, 5)), dict(_row("BL-02", 1000, 2600, 1))]
    said, edited = ai_form._apply_notes_edits(model, rows, "BL-01 数量改成 5 片")   # noqa: SLF001
    assert edited == ["BL-01"] and rows[0]["qty"] == 5 and rows[0]["area_m2"] is None
    assert rows[1]["width_mm"] == 2000, "临时信息没点名 BL-02：模型写的数改不动 Excel"
    assert said == ["这几片照临时信息改了：BL-01数量改成 5。"]
    _said, edited = ai_form._apply_notes_edits([dict(_row("BL-01", 1000, 2000, 7))], rows, "BL-01 改一下")  # noqa: SLF001
    assert edited == [] and rows[0]["qty"] == 5, "改成的数临时信息里没有：不改"
    said, edited = ai_form._apply_notes_edits([dict(_row("BL-09", 900, 1200, 2))], rows,  # noqa: SLF001
                                              "加一片 BL-09 900×1200 2片")
    assert edited == ["BL-09"] and rows[-1]["glass_no"] == "BL-09" and "照临时信息加了" in said[0]


def test_notes_editing_rows_switch_off_the_signed_contract_money() -> None:
    from bll.formats.sheet_facts import SheetFacts

    facts = SheetFacts(rows=[{"product_config": "A", "glass_no": "BL-1", "height_mm": 2000, "width_mm": 1000,
                              "qty": 1, "area_m2": 2.0, "unit_price": 370, "amount": None}],
                       configs=["A"], row_files=["料单.xlsx"],
                       tiers=[{"config": "A", "size_tier": "6米以内", "area_m2": 2.0, "unit_price": 370, "amount": 740.0}],
                       money={"total_amount": 740.0, "deposit": 100.0, "total_area": 2.0}, contract_file="合同.xls")
    out = ai_form.FormResult()
    obj = {"items": [{"glass_no": "BL-1", "product_config": "A", "height_mm": 2000, "width_mm": 1000, "qty": 2}]}
    edited = ai_form._use_program_rows(out, obj, facts, notes_text="BL-1 改成 2 片")   # noqa: SLF001
    assert edited == ["BL-1"] and obj.get(ai_form._NOTES_EDITED)                     # noqa: SLF001
    ai_form._build(out, obj, "contract", facts=facts, notes_text="BL-1 改成 2 片")    # noqa: SLF001
    assert out.data["items"][0]["qty"] == 2 and out.data["total_amount"] == 1480.0, "照改过的明细算，不照合同原件 740"
