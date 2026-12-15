# -*- coding: utf-8 -*-
"""图纸上的孔与门夹由程序按几何数（2026-10-20 电动门那一单：员工合同写「py-7A/3孔2夹/图4」、「成品打孔共计36个」，
模型只拿到散文字一个都数不出）。真实样本在客户的数据盘上、不进仓库，这里合成一份同样画法的 DXF：
LINE 画的矩形轮廓、角上两条小圆弧 + 一个圆是门夹、边上的圆是孔、轮廓里写编号 / 块数 / 图号、外形标注。"""
from __future__ import annotations

import ezdxf
import pytest

from bll.dwg import features
from tests.every_row import every_row


def _dim(msp, base, p1, p2, *, angle=0):
    """像 AutoCAD 存盘那样带组码 42：ezdxf 的 render() 只画块、不写 actual_measurement，
    读图那边又只认 42（2026-09-14：全仓禁用 get_measurement()），不写的话标注一条都读不到。"""
    d = msp.add_linear_dim(base=base, p1=p1, p2=p2, angle=angle)
    d.render()
    m = abs(p2[1] - p1[1]) if angle == 90 else abs(p2[0] - p1[0])
    d.dimension.dxf.actual_measurement = float(m)
    return d.dimension


def _piece(msp, x: float, y: float, w: float, h: float, *, label: str, qty: str = "", fig: str = "",
           clamps: tuple[str, ...] = (), holes: tuple[tuple[float, float], ...] = (), hole_r: float = 6.0,
           extra_text: str = "开孔直径12mm", dims: bool = True) -> None:
    """一片玻璃：矩形 (x, y)-(x+w, y+h)，`clamps` 是要开门夹的角（tl / bl / tr / br），每个角一条 R80 弧 + 一条 R55 弧 + 缺口里一个圆。"""
    r = 80.0
    corners = {"bl": (x, y), "br": (x + w, y), "tl": (x, y + h), "tr": (x + w, y + h)}
    # 每条边分别画，角上有门夹的那一头让出 r
    cut = {k: (k in clamps) for k in corners}
    msp.add_line((x + (r if cut["bl"] else 0), y), (x + w - (r if cut["br"] else 0), y))
    msp.add_line((x + w, y + (r if cut["br"] else 0)), (x + w, y + h - (r if cut["tr"] else 0)))
    msp.add_line((x + w - (r if cut["tr"] else 0), y + h), (x + (r if cut["tl"] else 0), y + h))
    msp.add_line((x, y + h - (r if cut["tl"] else 0)), (x, y + (r if cut["bl"] else 0)))
    angles = {"bl": (0, 90), "br": (90, 180), "tl": (270, 360), "tr": (180, 270)}
    for k in clamps:
        cx, cy = corners[k]
        a0, a1 = angles[k]
        msp.add_arc((cx, cy), r, a0, a1)                   # 缺口的大弧（接在轮廓上）
        sx = 1 if k in ("bl", "tl") else -1
        sy = 1 if k in ("bl", "br") else -1
        msp.add_arc((cx + sx * 30, cy + sy * 30), 55.0, 0, 90)   # 缺口里的小弧（不接轮廓，只是画法）
        msp.add_circle((cx + sx * 45, cy + sy * 45), 10.0)       # 门夹里那个孔，不算孔
    for hx, hy in holes:
        msp.add_circle((x + hx, y + hy), hole_r)
    msp.add_mtext(label).set_location((x + w / 2, y + h / 2))
    if qty:
        msp.add_text(qty, dxfattribs={"height": 60}).set_placement((x + w / 2, y + h / 2 - 150))
    if fig:
        msp.add_mtext(fig).set_location((x + w / 2 + 200, y + h / 2))
    if extra_text:
        msp.add_text(extra_text, dxfattribs={"height": 50}).set_placement((x + w / 2, y + h / 2 - 300))
    if dims:
        _dim(msp, (x, y - 300), (x, y), (x + w, y))
        _dim(msp, (x - 300, y), (x, y), (x, y + h), angle=90)


def _door_doc():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    _piece(msp, 0, 0, 1230, 3430, label="py-7A", qty="1块", fig="图4", clamps=("tl", "bl"),
           holes=((1180, 500), (1180, 1715), (1180, 2930)))
    _piece(msp, 1530, 0, 1330, 3800, label="py-1", qty="2块", extra_text="")          # 挨着的一片，中间隔 300
    _piece(msp, 3200, 0, 1300, 3815, label="py-2", qty="2块", fig="图1",
           holes=((120, 3780), (240, 3780), (1060, 3780), (1180, 3780)), hole_r=10.0, extra_text="开孔直径20mm")
    # 轮廓画成 3590 高、外形标注却量的是 3553（定义点一头在顶边、一头在底边上方 37）：按标注（电动门 py-8A 的真样子）
    _piece(msp, 4800, 0, 840, 3590, label="py-8A", qty="1块", extra_text="", dims=False)
    _dim(msp, (4800, -300), (4800, 0), (4800 + 840, 0))
    _dim(msp, (4800 - 450, 0), (4800, 37), (4800, 3590), angle=90)
    # 链式标注（不到边长八成）挂在 py-8A 上也不当外形
    _dim(msp, (4800 + 840 + 200, 0), (4800 + 760, 500), (4800 + 760, 1795), angle=90)
    # 一截没闭合的折线（像玻璃那么大）：不算轮廓
    msp.add_line((6000, 0), (7000, 0))
    msp.add_line((7000, 0), (7000, 2000))
    msp.add_line((7000, 2000), (6000, 2000))
    # 一个小符号矩形：太小不算
    for a, b in (((9000, 0), (9050, 0)), ((9050, 0), (9050, 50)), ((9050, 50), (9000, 50)), ((9000, 50), (9000, 0))):
        msp.add_line(a, b)
    return doc


def test_holes_clamps_and_sizes_are_counted_per_outline():
    fx = features.read_features(_door_doc())
    assert fx.ok and [f.glass_no for f in fx.figures] == ["py-1", "py-2", "py-7A", "py-8A"]
    a = {f.glass_no: f for f in fx.figures}
    seven = a["py-7A"]
    assert (seven.width, seven.height) == (1230, 3430) and seven.qty == 1 and seven.drawing_no == "4"
    assert seven.holes == 3 and seven.clamps == 2 and seven.hole_dias == [12.0], "门夹里那个圆不算孔"
    assert seven.feature_tag == "3孔2夹" and "开孔直径12mm" in seven.texts and not seven.flags
    one = a["py-1"]
    assert (one.width, one.height, one.qty, one.holes, one.clamps) == (1330, 3800, 2, 0, 0) and one.feature_tag == ""
    two = a["py-2"]
    assert (two.holes, two.clamps, two.hole_dias, two.drawing_no) == (4, 0, [20.0], "1")
    assert fx.skipped_open == 1 and fx.totals() == (3 + 4 * 2, 2, True)
    eight = a["py-8A"]
    assert (eight.width, eight.height) == (840, 3553) and eight.flags == ["高按标注 3553（轮廓量出来 3590）"]


def test_the_digest_lines_say_what_was_counted_and_how():
    fx = features.read_features(_door_doc())
    lines = fx.digest_lines()
    assert lines[0].startswith(features.FEATURES_TITLE) and "未经核对" in lines[0]
    assert "py-7A | 图4 | 1 | 1230 | 3430 | 矩形 | 3 | Ø12 | 2 | 开孔直径12mm | -" in lines
    assert "py-2 | 图1 | 2 | 1300 | 3815 | 矩形 | 4 | Ø20 | 0 | 开孔直径20mm | -" in lines
    assert "py-8A | - | 1 | 840 | 3553 | 矩形 | 0 | - | 0 | - | 高按标注 3553（轮廓量出来 3590）" in lines
    total = [l for l in lines if l.startswith("合计：")][0]
    assert total.startswith("合计：孔 11 个、门夹 2 个") and "按 1 片算" not in total
    assert lines[-1] == "要注意：1 个像玻璃大小的轮廓闭合不上（折断线或没画完），没数"


def test_a_rounded_corner_bigger_than_a_clamp_arc_is_not_a_clamp_and_an_off_corner_notch_is_flagged():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    r = 600.0                                              # 大圆角（弯弧 / 圆角玻璃），不是门夹
    msp.add_line((r, 0), (2000, 0)); msp.add_line((2000, 0), (2000, 3000))
    msp.add_line((2000, 3000), (0, 3000)); msp.add_line((0, 3000), (0, r))
    msp.add_arc((r, r), r, 180, 270)
    msp.add_mtext("BL-101").set_location((1000, 1500))
    fx = features.read_features(doc)
    assert len(fx.figures) == 1 and fx.figures[0].clamps == 0 and fx.figures[0].glass_no == "BL-101"
    # 边中间的缺口：照数、但说一句
    doc2 = ezdxf.new(setup=True)
    m2 = doc2.modelspace()
    m2.add_line((0, 0), (2000, 0)); m2.add_line((2000, 0), (2000, 1400)); m2.add_line((2000, 1600), (2000, 3000))
    m2.add_line((2000, 3000), (0, 3000)); m2.add_line((0, 3000), (0, 0))
    m2.add_arc((2000, 1500), 100, 90, 270)
    m2.add_mtext("BL-102").set_location((1000, 1500))
    fx2 = features.read_features(doc2)
    assert fx2.figures[0].clamps == 1 and any("不在角上" in s for s in fx2.figures[0].flags)


def test_labels_outside_the_outline_are_taken_only_when_close_and_params_come_from_dwg_yaml():
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    for a, b in (((0, 0), (1000, 0)), ((1000, 0), (1000, 2000)), ((1000, 2000), (0, 2000)), ((0, 2000), (0, 0))):
        msp.add_line(a, b)
    msp.add_text("C001", dxfattribs={"height": 60}).set_placement((300, 2100))      # 轮廓上方 100
    msp.add_text("JT02", dxfattribs={"height": 60}).set_placement((500, 1000))      # 节点代号，不像编号
    fx = features.read_features(doc)
    assert fx.figures[0].glass_no == "C001" and "JT02" in fx.figures[0].texts
    p = features.load_params()
    assert p["clamp_arc_max_r"] == 200.0 and p["label_reach_frac"] == 0.5
    far = features.read_features(doc, params={"label_reach_frac": 0.01})
    assert far.figures[0].glass_no == ""


@every_row("a, b", [("py-7A", "PY-7A"), ("py－1", "py-1"), ("BL 101", "BL101")])
def test_norm_no_matches_the_same_label_written_differently(a, b):
    assert features.norm_no(a) == features.norm_no(b)



# ---------------------------------------------------------------- 并进合同的逐片行

def _content_with_features():
    from bll.formats.content import Content

    fx = features.read_features(_door_doc())
    # 料单备注照电动门那一单写着「图4-图7不清楚看cad图纸尺寸」：原文说了看图纸，差得少的几片才照图纸改尺寸
    c = Content(path="图纸汇总.dwg", kind="drawing", fmt="drawing",
                text="165元，孔5元一个，门夹10元一个，税金运费\n图4-图7不清楚看cad图纸尺寸", ok=True)
    c.features = fx
    return c


def _obj():
    return {"items": [
        {"glass_no": "py-1", "height_mm": 3800, "width_mm": 1330, "qty": 2, "area_m2": 10.108, "unit_price": 165, "amount": None},
        {"glass_no": "py-2", "height_mm": 3800, "width_mm": 1300, "qty": 2, "area_m2": 9.88, "unit_price": 165, "amount": None},
        {"glass_no": "PY-7A", "height_mm": 3430, "width_mm": 1230, "qty": 1, "area_m2": 4.2189, "unit_price": 165, "amount": None},
        {"glass_no": "py-9", "height_mm": 1000, "width_mm": 500, "qty": 1, "area_m2": 0.5, "unit_price": 165, "amount": None},
    ], "extras": [], "total_area": 83.2049, "total_amount": 13988.88}


def test_drawing_features_go_into_the_rows_and_the_extra_charge_lines():
    from bll.formats import ai_form

    out = ai_form.FormResult()
    obj = _obj()
    ai_form._apply_drawing_features(out, obj, _content_with_features())          # noqa: SLF001
    nos = [r["glass_no"] for r in obj["items"]]
    assert nos == ["py-1", "py-2/4孔/图1", "PY-7A/3孔2夹/图4", "py-9"]
    two = obj["items"][1]
    assert (two["height_mm"], two["width_mm"], two["area_m2"], two["amount"]) == (3815, 1300, None, None), "尺寸照图纸、面积金额重算"
    assert obj["items"][2]["height_mm"] == 3430 and obj["items"][2]["area_m2"] == 4.2189, "对得上的一格不动"
    assert obj["total_area"] is None and obj["total_amount"] is None, "料单上按旧尺寸写的合计不再采信"
    assert "合计面积、合计金额按图纸尺寸重算" in "；".join(out.flags)
    assert obj["extras"] == [{"name": "成品打孔", "qty": 3 + 4 * 2, "unit": "个", "unit_price": 5.0, "amount": None},
                             {"name": "成品开夹", "qty": 2, "unit": "个", "unit_price": 10.0, "amount": None}]
    joined = "；".join(out.flags)
    assert "py-2 按图纸 3815×1300（料单写 3800×1300）" in joined and "2 行编号后面带上了" in joined
    assert "打孔共 11 个按图纸数的，单价 5 元/个取自原文" in joined and "开夹共 2 个" in joined
    # 渲染那一步把它写成员工合同的样子：「成品打孔共计11个 | 5元/个」，金额由 price_fill 乘出来
    from bll import exports_piece_sheet
    from bll.formats import price_fill

    price_fill.fill_items(obj["items"], obj["extras"])
    rows = exports_piece_sheet._extra_rows({"contract_extras": obj["extras"]})   # noqa: SLF001
    assert [(r["glass_no"], r["price_text"], r["amount"]) for r in rows] == [("成品打孔共计11个", "5元/个", 55.0),
                                                                            ("成品开夹共计2个", "10元/个", 20.0)]


def test_a_model_written_extra_line_keeps_its_name_but_takes_the_counted_quantity_and_prices_stay_blank_without_source():
    from bll.formats import ai_form

    c = _content_with_features()
    c.text = "165元一平方"                                     # 原文没写孔与夹的单价
    out = ai_form.FormResult()
    obj = _obj()
    obj["extras"] = [{"name": "开孔（Ø20）", "qty": 99, "unit": "处", "unit_price": None, "amount": 1}]
    ai_form._apply_drawing_features(out, obj, c)                                   # noqa: SLF001
    assert obj["extras"][0] == {"name": "开孔（Ø20）", "qty": 11, "unit": "个", "unit_price": None, "amount": None}
    assert obj["extras"][1]["name"] == "成品开夹" and obj["extras"][1]["unit_price"] is None
    assert "原文没写单价、金额空着" in "；".join(out.flags)


def test_no_extras_are_added_when_the_signed_contract_is_the_money_source_and_nothing_happens_without_a_drawing():
    from bll.formats import ai_form
    from bll.formats.content import Content
    from bll.formats.sheet_facts import SheetFacts

    facts = SheetFacts(money={"total_amount": 1.0})
    out = ai_form.FormResult()
    obj = _obj()
    ai_form._apply_drawing_features(out, obj, _content_with_features(), facts=facts)   # noqa: SLF001
    assert obj["extras"] == [] and obj["items"][2]["glass_no"] == "PY-7A/3孔2夹/图4"
    plain = Content(path="a.xlsx", kind="xlsx", fmt="sheet", text="x", ok=True)
    obj2 = _obj()
    ai_form._apply_drawing_features(ai_form.FormResult(), obj2, plain)             # noqa: SLF001
    assert obj2 == _obj()
    # 尺寸都对得上时合计照旧采信（只有真改了尺寸才清）
    out3 = ai_form.FormResult()
    obj3 = _obj()
    obj3["items"][1]["height_mm"] = 3815
    ai_form._apply_drawing_features(out3, obj3, _content_with_features())           # noqa: SLF001
    assert obj3["total_area"] == 83.2049 and "重算" not in "；".join(out3.flags)



def test_a_short_model_written_extra_name_becomes_the_factory_wording():
    from bll.formats import ai_form

    out = ai_form.FormResult()
    obj = _obj()
    obj["extras"] = [{"name": "孔", "qty": "36", "unit": "个", "unit_price": "5", "amount": None},
                     {"name": "门夹", "qty": "8", "unit": "个", "unit_price": "10", "amount": None}]
    ai_form._apply_drawing_features(out, obj, _content_with_features())            # noqa: SLF001
    assert [e["name"] for e in obj["extras"]] == ["成品打孔", "成品开夹"], "第二次真跑模型写的「孔」「门夹」改成本厂写法"
    assert [(e["qty"], e["unit_price"]) for e in obj["extras"]] == [(11, "5"), (2, "10")]


@every_row("text, want", [
    ("165元，孔5元一个，门夹10元一个，税金运费", (165.0, "165元，孔5元一个，门夹10元一个，税金运费")),
    ("19mm超白钢化，180/平方米，含税含运送至天津", (180.0, "19mm超白钢化，180/平方米，含税含运送至天津")),
    ("350元一平方出厂。保定代丽", (350.0, "350元一平方出厂。保定代丽")),
    ("165元一平，大片 200元", (None, "")),            # 两个价，不替哪一行挑
    ("孔5元一个，门夹10元一个", (None, "")),           # 只有按个计的附加费
    ("合计 13973 元，定金 5000 元", (None, "")),        # 合计与定金不是单价
    ("", (None, "")),
])
def test_flat_glass_price_only_when_the_source_quotes_exactly_one(text, want):
    from bll.formats import ai_form

    assert ai_form.flat_glass_price(text) == want


def test_the_single_quoted_price_fills_every_row_only_when_the_model_filled_none():
    from bll.formats import ai_form
    from bll.formats.content import Content
    from bll.formats.sheet_facts import SheetFacts

    c = Content(path="聊天.png", kind="image", fmt="image", text="165元，孔5元一个，门夹10元一个，税金运费", ok=True)
    out = ai_form.FormResult()
    obj = _obj()
    for it in obj["items"]:
        it["unit_price"] = None
        it["product_config"] = "19mm厚钢化超白玻"
    ai_form._fill_flat_unit_price(out, obj, c)                                       # noqa: SLF001
    assert [it["unit_price"] for it in obj["items"]] == [165.0] * 4
    assert any(f.startswith("单价 165 元/㎡按原文「165元，孔5元一个") for f in out.flags)
    # 模型填了哪怕一行就不动；两种配置不动；合同原件的钱加得平那条路不动；原文报了两个价不动
    for obj2, c2, facts in (
        ({"items": [{"unit_price": 165}, {"unit_price": None}]}, c, None),
        ({"items": [{"unit_price": None, "product_config": "甲"}, {"unit_price": None, "product_config": "乙"}]}, c, None),
        ({"items": [{"unit_price": None}]}, c, SheetFacts(money={"total_amount": 1.0})),
        ({"items": [{"unit_price": None}]}, Content(path="a.txt", kind="text", fmt="txt", text="165元一平，大片 200元", ok=True), None),
    ):
        out2 = ai_form.FormResult()
        before = [dict(it) for it in obj2["items"]]
        ai_form._fill_flat_unit_price(out2, obj2, c2, facts=facts)                   # noqa: SLF001
        assert obj2["items"] == before and not out2.flags


def test_an_l_shaped_piece_lists_every_side_touching_its_box_and_a_rectangle_does_not():
    """异形玻璃的宽1、宽2…、高1、高2…（2026-11-24 用户：「异形玻璃的宽高不能只显示一个」，拍板「贴外框的边」）：
    上沿先、下沿后，左沿先、右沿后；比对组3 FX-40 那块右下角开了个 115×5 的缺口。矩形照旧一个宽一个高。
    给模型看的清单只在审单读图纸时（`listing_sides`）多两列，转合同、提取文字逐字照旧。"""
    doc = ezdxf.new(setup=True)
    msp = doc.modelspace()
    pts = [(0, 0), (811, 0), (811, 5), (926, 5), (926, 3332), (0, 3332)]
    for k in range(len(pts)):
        msp.add_line(pts[k], pts[(k + 1) % len(pts)])
    msp.add_mtext("FX-40").set_location((463, 1666))
    msp.add_text("2块", dxfattribs={"height": 60}).set_placement((463, 1500))
    _dim(msp, (0, 3632), (0, 3332), (926, 3332))
    _dim(msp, (-300, 0), (0, 0), (0, 3332), angle=90)
    _piece(msp, 1500, 0, 1200, 2000, label="FX-41", qty="1块", extra_text="")
    fx = features.read_features(doc)
    a = {f.glass_no: f for f in fx.figures}
    odd, rect = a["FX-40"], a["FX-41"]
    # 横平竖直的 L 形照旧判成矩形（`_component_shape`，2026-10-28 组9 的口径），宽高照样分几列
    assert (odd.width, odd.height) == (926, 3332)
    assert (odd.box_widths, odd.box_heights) == ([926, 811], [3332, 3327])
    assert features.side_lists(odd) == ([926, 811], [3332, 3327])
    assert (rect.box_widths, rect.box_heights) == ([], []) and features.side_lists(rect) == ([1200], [2000])
    assert features.has_sides([odd]) and not features.has_sides([rect])
    plain = fx.digest_lines()
    assert not any("各边宽" in line for line in plain), "转合同、提取文字交给模型的清单逐字照旧"
    with features.listing_sides():
        sided = fx.digest_lines()
    assert not features.sides_on()
    assert any("| 各边宽 | 各边高 | 要注意的" in line for line in sided)
    assert any(line.startswith("FX-40 |") and "| 926 / 811 | 3332 / 3327 |" in line for line in sided)
