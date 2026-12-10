"""外协单：从合同那一份里挑出要外协的那几片填成《外协加工单》（2026-11-22；2026-11-23 能手工挑、先确认）。

用户：「现在有了外协单的格式，于是ai审单完成以后可以根据工艺审查的结果直接分合同和外协单各填一份。至于外协单具体怎么填，
可以蒸馏 docs/外协单 以及外协单xlsx文件里面的内容。」
2026-11-23：「需要能手工点外协的几张，起码要有调整的办法。外协单生成的时候要自动弹出让用户进行确认和内容补写，以防工艺审查
出问题。整理功能的转excel里面要加上外协单选项。」

锁的是意图：
- 模板照厂里那张空白表、上面没有哪一家厂的名字；
- 能挑的是合同上的每一行（外加审单读到、合同上没有的行）；工艺审核判「外协」的缺省勾着，**人勾上 / 去掉的说了算**；
  产品名称、编号、尺寸、数量是合同那一份的（人在合同上改过的跟着走）；
- **卖给客户的价一格不带过去**；外协厂家的单价空着标红、人填了总价与合计才出来，空着时不印 0；
- 备注取合同上说工艺的那几行（给客户看的话术、价钱、包装提货不要），钢化标写清是「我司」的；
- 外协单上人定的另存一行，不和合同串；没确认过（或确认之后工艺审核判外协的那几片变了）看得出来；
- 整理页「转 Excel」多一条外协单：照合同那一条填，落文件时照人勾的派生。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll import exports_outsource_xls as ox  # noqa: E402
from bll.inbox import doc_preview as dp  # noqa: E402
from bll.inbox import outsource_doc as od  # noqa: E402
from bll.inbox.capability import CONFIRM, OK, OUTSOURCE  # noqa: E402
from bll.inbox.process_review import Review, RowReview  # noqa: E402
from tests.inbox_builders import add_file, add_material, add_order  # noqa: E402

TEMPLATE = ROOT / "templates" / ox.TEMPLATE_NAME
FLAT = "10mm超白钢化"
BENT = "8mm超白弯钢化+12Ar(结)+8mm超白弯钢化"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    path = str(tmp_path / "outsource.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    c = real(path)
    yield c
    c.close()


def _order(conn) -> int:
    oid = add_order(conn, order_no="JX261122001", customer="北京某某幕墙", project="某某大厦")
    fid = add_file(conn, oid, "料单.xlsx", doc_kind="material_list")
    add_material(conn, oid, fid, [(FLAT, 1200, 800), (BENT, 1584, 3937), (BENT, 1584, 4067)])
    conn.execute("UPDATE material_lines SET unit_price = 260")           # 卖给客户的价
    conn.commit()
    return oid


def _row(no, w, h, status, name=BENT, qty="1") -> RowReview:
    return RowReview(no=no or "第 1 行", size=f"{w} × {h}", name=name, qty=qty, status=status,
                     glass_no=no, width=str(w), height=str(h))


def _inbox(*rows) -> SimpleNamespace:
    return SimpleNamespace(items=[], products=[], review=Review(rows=list(rows)))


def _two_bent() -> SimpleNamespace:
    return _inbox(_row("BL-1", 1200, 800, OK, name=FLAT), _row("BL-2", 1584, 3937, OUTSOURCE),
                  _row("BL-3", 1584, 4067, OUTSOURCE))


def _grid(sheet) -> list[str]:
    return ["|".join(sheet.cells[(r, c)].text if (r, c) in sheet.cells else "" for c in range(sheet.n_cols))
            for r in range(sheet.n_rows)]


def _cells(sheet, **want):
    return [c for _pos, c in sorted(sheet.cells.items()) if all(getattr(c, k) == v for k, v in want.items())]


# ================================================================ 模板与版式

def test_the_template_is_the_blank_sheet_with_placeholders() -> None:
    from openpyxl import load_workbook

    assert TEMPLATE.is_file(), "templates/外协单.xlsx 要进 git（tools/make_xls_templates.py 外协单 生成）"
    ws = load_workbook(str(TEMPLATE)).active
    text = "\n".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)
    for key in ("company_name", "outsourcer", "outsource_process", "order_date", "delivery_date", "requirements"):
        assert "{{" + key + "}}" in text, key
    layout = ox.locate(ws)
    assert layout.cols["name"] == 1 and layout.cols["remark"] == layout.ncols
    # 空白表上公式算出来的那几个 0 不许留着（留着就是「这一单不要钱」）
    numbers = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, (int, float))]
    assert numbers == []


def test_the_sheet_follows_the_factory_layout(tmp_path, jx_company) -> None:
    from openpyxl import load_workbook

    data = {"items": [
        {"glass_no": "B-A05\nR1030", "product_config": BENT, "height_mm": 3937, "width_mm": 1584, "qty": 2,
         "unit_price": 689, "_ref": "c:B-A05#0"},
        {"glass_no": "B-A08", "product_config": BENT, "height_mm": 4067, "width_mm": 1584, "qty": 2,
         "unit_price": None, "_ref": "c:B-A08#0"},
        {"glass_no": "P-1", "product_config": FLAT, "height_mm": 100, "width_mm": 100, "qty": 4,
         "unit_price": 150, "_ref": "c:P-1#0"}],
        "extras": [{"name": "调弧共计1个", "price": "300元/个", "amount": 300}]}
    values = {"outsourcer": "某某玻璃科技有限公司", "outsource_process": "外协成品", "order_date": "2026-11-22",
              "delivery_date": "", "requirements": "磨边：精磨四边；\n钢化：打我司CCC标+代码；"}
    out, missing, note = ox.render_outsource_sheet(data, values, out_path=tmp_path / "外协单.xlsx")
    ws = load_workbook(str(out)).active
    merged = {str(r) for r in ws.merged_cells.ranges}
    assert ws["A3"].value == "外协厂家：某某玻璃科技有限公司" and ws["G3"].value == "外协工序：外协成品"
    assert ws["A4"].value == "委托日期：2026 年 11 月 22 日"
    assert ws["G4"].value.strip() == "交货日期：    年    月    日".strip()
    # 同一种产品挨着的两行并成一格；第三行是另一种
    assert ws["A7"].value == BENT and "A7:A8" in merged and ws["A9"].value == FLAT
    assert ws["B7"].value == "B-A05\nR1030" and (ws["C7"].value, ws["D7"].value, ws["E7"].value) == (3937, 1584, 2)
    # 面积、总价是公式；没有单价的那一行总价照样是公式（Excel 里补上单价自己出来）
    assert ws["F7"].value == "=C7*D7*E7/1000000" and ws["H7"].value == '=IF(G7="","",F7*G7)'
    assert ws["G8"].value is None and ws["H8"].value == '=IF(G8="","",F8*G8)'
    # 附加计费：名字并到面积那一列、单价那一格是字、总价是数；后面恒留一行空的
    assert ws["A10"].value == "调弧共计1个" and "A10:F10" in merged
    assert ws["G10"].value == "300元/个" and ws["H10"].value == 300
    assert ws["A11"].value is None and "A11:F11" in merged
    # 备注从表体第一行并到最后一行；合计在编号那一列
    assert "I7:I11" in merged and ws["I7"].value == values["requirements"]
    assert ws["B12"].value == "合计" and ws["E12"].value == 8
    assert ws["F12"].value == "=SUM(F7:F9)"
    assert ws["H12"].value == '=IF(COUNTBLANK(G7:G9)>0,"",SUM(H7:H11))'
    assert "委托单位：" in ws["A13"].value and ws["A13"].value.endswith("加工单位：某某玻璃科技有限公司")
    assert any("交货日期" in m for m in missing) and any("单价" in m for m in missing)
    assert "2 种产品 / 3 行" in note
    # 实际面积、不套最低计费面积（100×100 的 4 片是 0.04 ㎡）：算好的值写进文件
    cached = load_workbook(str(out), data_only=True).active
    assert cached["F9"].value == pytest.approx(0.04) and cached["H9"].value == pytest.approx(6.0)
    assert cached["F7"].value == pytest.approx(12.472416) and cached["H7"].value == pytest.approx(8593.494624)
    assert cached["H8"].value in (None, "") and cached["H12"].value in (None, ""), "有一片没有价：合计不给"


def test_an_empty_sheet_only_comes_out_when_asked(tmp_path, jx_company) -> None:
    with pytest.raises(ValueError):
        ox.render_outsource_sheet({"items": []}, {}, out_path=tmp_path / "a.xlsx")
    out, missing, _note = ox.render_outsource_sheet({"items": []}, {}, out_path=tmp_path / "a.xlsx", allow_empty=True)
    assert out.is_file() and any("表体是空的" in m for m in missing)


# ================================================================ 挑哪几片

def test_rows_are_matched_by_number_then_size() -> None:
    items = [{"glass_no": "B-1；异形", "width_mm": 1000, "height_mm": 2000},
             {"glass_no": "B-2\nR1500", "width_mm": 1000, "height_mm": 2000},
             {"glass_no": "", "width_mm": 500, "height_mm": 600},
             {"glass_no": "B-9", "width_mm": 700, "height_mm": 700}]
    rows = [_row("B-2", 2000, 1000, OUTSOURCE),          # 编号对上（合同那格带着半径）、宽高写反了也是同一片
            _row("B-1", 1000, 2000, OK),
            _row("", 500.4, 600, OUTSOURCE),             # 没编号：按尺寸（差不到一毫米）
            _row("B-8", 700, 700, OUTSOURCE)]            # 两边都有编号、编号不一样：尺寸一样也不是同一片
    assert od.match(rows, items) == {0: 1, 1: 0, 2: 2}
    assert od.no_tokens("py-7A/3孔2夹/图4") == {"py-7a"} and od.no_tokens("BL-08；飞边；粘附框") == {"bl-08"}


def _items() -> list[dict]:
    return [{"glass_no": "A", "product_config": FLAT, "width_mm": 1, "height_mm": 2, "qty": 3, "unit_price": 99},
            {"glass_no": "B", "product_config": BENT, "width_mm": 5, "height_mm": 6, "qty": 7, "unit_price": 88}]


def _review() -> Review:
    return Review(rows=[_row("A", 1, 2, OK), _row("B", 5, 6, OUTSOURCE), _row("C", 8, 9, CONFIRM),
                        _row("Z", 30, 40, OUTSOURCE, name="19mm超白", qty="2")])


def test_the_review_gives_the_default_and_none_goes_missing() -> None:
    rows = od.candidates(_review(), _items())
    # 合同上的每一行都能挑（照合同的先后），后面接审单读到、合同上没有的行
    assert [(c.key, c.in_contract) for c in rows] == [("c:A#0", True), ("c:B#0", True), ("r:C#0", False),
                                                      ("r:Z#0", False)]
    assert [c.key for c in rows if c.default] == ["c:B#0", "r:Z#0"] == [c.key for c in rows if c.picked]
    assert rows[0].status == OK and rows[2].status == CONFIRM and rows[1].status_zh == "外协"
    assert rows[3].review_text().endswith("（合同上没有）") and rows[0].review_text() == rows[0].status_zh
    made = od.collect({"items": _items()}, {}, review=_review())
    assert made.ok and [it["glass_no"] for it in made.data["items"]] == ["B", "Z"]
    assert made.data["items"][0]["product_config"] == BENT and made.data["items"][0]["qty"] == 7
    # 合同上没有的那一片照审单读到的摆（少了一片没人发现更糟），并说一句
    z = made.data["items"][1]
    assert (z["product_config"], z["height_mm"], z["width_mm"], z["qty"]) == ("19mm超白", 40, 30, 2)
    assert made.note == "有 1 行在合同上没对上，照审单读到的摆"
    assert all(it["unit_price"] is None for it in made.data["items"]), "卖给客户的价一格不带"


def test_what_the_person_ticks_overrides_the_review() -> None:
    # 工艺审核判错了：A 其实要外协、B 本厂能做——人勾上 A、去掉 B
    edits, said = od.apply_answer({}, {"picked": ["c:A#0", "r:Z#0"], "defaults": ["c:B#0", "r:Z#0"]})
    assert said == "" and edits["picks"] == {"on": ["c:A#0"], "off": ["c:B#0"]}
    made = od.collect({"items": _items()}, {}, review=_review(), edits=edits)
    assert [it["glass_no"] for it in made.data["items"]] == ["A", "Z"]
    assert made.choice.confirmed and made.choice.picked == ["c:A#0", "r:Z#0"]
    # 之后工艺审核又多判出一片外协（C）：它照样进来、人去掉的 B 不回来；判外协的那几片变了 = 要再确认一次
    review = _review()
    review.rows[2].status = OUTSOURCE
    again = od.collect({"items": _items()}, {}, review=review, edits=edits)
    assert [it["glass_no"] for it in again.data["items"]] == ["A", "C", "Z"]
    assert not again.choice.confirmed


def test_pieces_can_be_ticked_without_any_verdict() -> None:
    # 设备参数没填全的厂：一行结论都没有，人自己勾
    none = od.collect({"items": _items()}, {}, review=None)
    assert not none.ok and none.said == od.NONE_PICKED
    assert [c.key for c in none.choice.rows] == ["c:A#0", "c:B#0"] and not none.choice.picked
    assert not none.choice.confirmed, "没确认过"
    edits, _said = od.apply_answer({}, {"picked": ["c:B#0"], "defaults": []})
    made = od.collect({"items": _items()}, {}, review=None, edits=edits)
    assert made.ok and [it["glass_no"] for it in made.data["items"]] == ["B"] and made.choice.confirmed
    assert od.collect({"items": []}, {}, review=None).said == od.NO_ROWS


def test_rows_without_a_number_are_told_apart_by_size() -> None:
    items = [{"glass_no": "", "product_config": FLAT, "height_mm": 800, "width_mm": 1200, "qty": 1},
             {"glass_no": "", "product_config": FLAT, "height_mm": 800, "width_mm": 1200, "qty": 2},
             {"glass_no": "", "product_config": FLAT, "height_mm": None, "width_mm": None, "qty": 1},
             {"glass_no": "P-1\nR1500", "product_config": BENT, "height_mm": 1, "width_mm": 2, "qty": 1},
             {"glass_no": "P-1", "product_config": BENT, "height_mm": 3, "width_mm": 4, "qty": 1}]
    assert [c.key for c in od.candidates(None, items)] == ["c:@800x1200#0", "c:@800x1200#1", "c:#2", "c:P-1#0",
                                                           "c:P-1#1"]


def test_the_answer_carries_the_head_and_one_price_per_product() -> None:
    answer = {"picked": ["c:A#0", "c:B#0"], "defaults": ["c:B#0", "r:Z#0"],
              "head": {"outsourcer": " 某某玻璃科技有限公司 ", "outsource_process": "外协钢化",
                       "order_date": "2026-11-23", "delivery_date": "2026-11-30", "requirements": "我司提供膜玻\n",
                       "contract_no": "不认的键不收"},
              "prices": {BENT: "689", FLAT: "一百"}}
    edits, said = od.apply_answer({"keys": {"extra1_name": "调弧共计1个"}}, answer, at="2026-11-23 10:00:00")
    assert said == "「一百」不是数，这一种的单价没有改。"
    assert edits["keys"] == {"extra1_name": "调弧共计1个", "outsourcer": "某某玻璃科技有限公司",
                             "outsource_process": "外协钢化", "order_date": "2026-11-23",
                             "delivery_date": "2026-11-30", "requirements": "我司提供膜玻"}
    assert edits["prices"] == {BENT: "689"} and edits["confirm"]["at"] == "2026-11-23 10:00:00"
    made = od.collect({"items": _items()}, {}, review=_review(), edits=edits)
    by_no = {it["glass_no"]: it["unit_price"] for it in made.data["items"]}
    assert by_no == {"A": None, "B": 689}, "这一种产品的价落在它的每一片上；合同上的 99 / 88 一格不带"
    assert made.values["requirements"] == "我司提供膜玻" and made.values["outsourcer"] == "某某玻璃科技有限公司"
    assert made.choice.head["order_date"] == "2026-11-23" and made.choice.prices == {BENT: "689"}
    # 某一片单改过的价盖掉这一种的价；清掉一种的价 = 空串
    edits["items"] = {"c:B#0": {"unit_price": "700"}}
    assert od.collect({"items": _items()}, {}, review=_review(), edits=edits).data["items"][1]["unit_price"] == 700
    edits, _said = od.apply_answer(edits, {"picked": ["c:B#0"], "defaults": ["c:B#0"], "prices": {BENT: ""}})
    assert edits["prices"] == {}
    # 没有看价权限的账号交来的价不收
    edits, _said = od.apply_answer({}, {"picked": [], "defaults": [], "prices": {BENT: "1"}}, priced=False)
    assert "prices" not in edits


def test_the_choice_goes_to_the_browser_without_prices_for_the_unpriced() -> None:
    edits, _said = od.apply_answer({}, {"picked": ["c:B#0"], "defaults": ["c:B#0", "r:Z#0"], "prices": {BENT: "689"}})
    choice = od.collect({"items": _items()}, {}, review=_review(), edits=edits, priced=False).choice
    got = od.choice_payload(choice)
    assert got["title"] == "确认外协单" and got["prices"] == {} and not got["priced"]
    assert [r["key"] for r in got["rows"] if r["picked"]] == ["c:B#0"]
    assert {r["key"]: r["default"] for r in got["rows"]}["r:Z#0"] is True
    assert "99" not in str(got) and "88" not in str(got), "合同上的价不交给确认窗"
    assert od.choice_payload(None) is None


# ================================================================ 备注

def test_the_remark_keeps_the_process_lines_only(jx_company, monkeypatch) -> None:
    import copy

    from bll import company

    prof = copy.deepcopy(jx_company)
    prof["contract_wording"]["before_price"] = ["成品质量符合国标。"]       # 服务器上那份 2026-10-16 起有这一句
    monkeypatch.setattr(company, "load_company_config", lambda: copy.deepcopy(prof))
    text = "\n".join([
        "项目名称：某某大厦",
        "膜系：安彩单银80，膜面在室外看第二面；",
        "磨边：精磨四边；",
        "钢化：正弯，打CCC标+代码；",
        "中空：折弯铝条，黑色结构胶，充氩气；",
        "打孔、开夹见图纸。",
        "成品质量符合国标。",
        "此单价含税含运费。",
        "双面贴膜+木箱包装，送至廊坊市。",
        "发货前付清余款",
        "磨边：精磨四边；"])
    assert od.remark_from(text).splitlines() == [
        "膜系：安彩单银80，膜面在室外看第二面；",
        "磨边：精磨四边；",
        "钢化：正弯，打我司CCC标+代码；",
        "中空：折弯铝条，黑色结构胶，充氩气；",
        "打孔、开夹见图纸。"]
    assert od.remark_from("1、钢化：打我司“CCC”标+代码；\n2、副框45元/米") == "钢化：打我司“CCC”标+代码；"
    assert od.remark_from("钢化：打客户自带标；") == "钢化：打客户自带标；"


# ================================================================ 合同预览里的外协单

def test_the_outsource_layout_is_offered_only_for_orders() -> None:
    from bll.formats import contract_draft as cd

    assert dp.OUTSOURCE not in dp.LAYOUTS and cd.FILL_LAYOUTS == dp.LAYOUTS
    assert dp.order_layout_titles()[:-1] == dp.layout_titles()
    assert dp.order_layout_titles()[-1] == (dp.OUTSOURCE, "外协单")
    # 给了这一单的结论、判了外协的：那一项带着片数（数据）；没有判外协的只有名字
    assert dp.order_layout_titles(_two_bent())[-1] == (dp.OUTSOURCE, "外协单（2 片）")
    assert dp.order_layout_titles(_inbox(_row("A", 1, 2, OK)))[-1] == (dp.OUTSOURCE, "外协单")
    assert dp.norm_order_layout("outsource") == "outsource" and dp.norm_layout("outsource") == "contract"
    # 外协单没有自己的底子：让整理功能填的是合同那一份
    assert cd.norm_layout("outsource") == "contract"
    assert dp.form_key_for("outsource") == od.FORM_KEY != dp.form_key_for("contract") == dp.FORM_KEY


def test_the_preview_lists_the_outsourced_pieces_without_the_customer_price(conn, jx_company) -> None:
    oid = _order(conn)
    pv = dp.build(conn, oid, "outsource", inbox=_two_bent(), priced=True)
    assert pv.ok and pv.layout == "outsource" and [s.title for s in pv.sheets] == ["外协单"]
    sheet = pv.sheets[0]
    grid = "\n".join(_grid(sheet))
    assert "BL-2" in grid and "BL-3" in grid and "BL-1" not in grid
    assert "260" not in grid, "合同上卖给客户的价不许出现在外协单上"
    assert BENT in grid and "6.2362" in grid            # 1584×3937 的面积照实际面积算
    # 空着、人要填的：外协厂家（两处）、工序、交货日期、两片的单价；委托日期缺省今天、不标红
    blank = [c.key or c.role for c in _cells(sheet, blank=True)]
    assert blank.count("unit_price") == 2 and blank.count("outsourcer") == 2
    assert {"outsource_process", "delivery_date"} <= set(blank) and "order_date" not in blank
    from bll import clock

    assert _cells(sheet, key="order_date")[0].edit == clock.today_str()
    # 附加计费那一行三格能填、不标红；面积与总价不能填
    assert {c.key for c in _cells(sheet, kind="key") if c.key.startswith("extra1_")} == {
        "extra1_name", "extra1_price", "extra1_amount"}
    assert not [c for c in _cells(sheet, kind="item") if c.role in ("area", "amount")]
    assert _cells(sheet, kind="config")[0].key == BENT


def test_filling_the_outsource_sheet_does_not_touch_the_contract(conn, jx_company) -> None:
    oid = _order(conn)
    inbox = _two_bent()
    for target, text in (({"kind": "key", "key": "outsourcer"}, "某某玻璃科技有限公司"),
                         ({"kind": "key", "key": "outsource_process"}, "外协成品"),
                         ({"kind": "key", "key": "delivery_date"}, "2026-11-30"),
                         ({"kind": "item", "ref": "c:BL-2#0", "role": "unit_price"}, "689"),
                         ({"kind": "item", "ref": "c:BL-3#0", "role": "unit_price"}, "689"),
                         ({"kind": "key", "key": "extra1_name"}, "调弧共计1个"),
                         ({"kind": "key", "key": "extra1_price"}, "300元/个"),
                         ({"kind": "key", "key": "extra1_amount"}, "300")):
        assert dp.save_edit(conn, oid, target, text, layout="outsource") == ""
    assert dp.save_edit(conn, oid, {"kind": "key", "key": "extra1_amount"}, "三百", layout="outsource") == \
        "「三百」不是数，没有改。"
    assert dp.load_edits(conn, oid) == dp._empty_edits(), "外协单上填的字不进合同那一行"
    assert dp.load_edits(conn, oid, form_key=od.FORM_KEY)["keys"]["outsourcer"] == "某某玻璃科技有限公司"
    sheet = dp.build(conn, oid, "outsource", inbox=inbox, priced=True).sheets[0]
    grid = _grid(sheet)
    text = "\n".join(grid)
    assert "外协厂家：某某玻璃科技有限公司" in text and "加工单位：某某玻璃科技有限公司" in text
    assert "交货日期：2026 年 11 月 30 日" in text
    bl2 = next(r for r in grid if "BL-2" in r)
    assert "689.00" in bl2 and "4296.75" in bl2                 # 6.236208 × 689
    total = next(r for r in grid if "合计" in r)
    assert "12.6783" in total and "9035.37" in total          # 12.678336 × 689 + 调弧 300
    assert "调弧共计1个" in text and "300元/个" in text
    # 填了一行附加计费，后面再留一行空的
    assert {c.key for c in _cells(sheet, kind="key") if c.key.startswith("extra2_")} == {
        "extra2_name", "extra2_price", "extra2_amount"}
    # 合同那一张照旧是整单、照旧是卖给客户的价
    contract = dp.build(conn, oid, "contract_flat", inbox=inbox, priced=True).sheets[0]
    flat = "\n".join(_grid(contract))
    assert "BL-1" in flat and "BL-2" in flat and "260" in flat and "689" not in flat


def test_what_was_fixed_on_the_contract_follows_into_the_outsource_sheet(conn, jx_company) -> None:
    oid = _order(conn)
    # 人在合同预览上把 BL-2 的高改了、把产品名称写全了
    dp.save_edit(conn, oid, {"kind": "item", "ref": "line:2", "role": "height"}, "3940")
    dp.save_edit(conn, oid, {"kind": "config", "key": BENT}, BENT + "；R=1030")
    grid = "\n".join(_grid(dp.build(conn, oid, "outsource", inbox=_two_bent(), priced=True).sheets[0]))
    assert "3940" in grid and "3937" not in grid and "；R=1030" in grid


def test_nothing_ticked_no_sheet_but_the_rows_can_still_be_ticked(conn, jx_company) -> None:
    oid = _order(conn)
    none = dp.build(conn, oid, "outsource", inbox=None, priced=True)
    assert not none.ok and none.said == od.NONE_PICKED and none.layout == "outsource"
    # 没拼成也带着确认窗要摆的那一份：合同上的三行都能勾
    assert [c.key for c in none.outsource.rows] == ["c:BL-1#0", "c:BL-2#0", "c:BL-3#0"]
    fine = dp.build(conn, oid, "outsource", inbox=_inbox(_row("BL-1", 1200, 800, OK, name=FLAT)), priced=True)
    assert not fine.ok and fine.said == od.NONE_PICKED
    assert dp.outsource_unconfirmed(fine) and dp.note_of(fine) == "", "没拼成的那一张那一格不写数"


def test_confirming_saves_the_ticks_and_the_sheet_follows(conn, jx_company) -> None:
    oid = _order(conn)
    inbox = _two_bent()
    first = dp.build(conn, oid, "outsource", inbox=inbox, priced=True)
    # 还没确认：照工艺审核的缺省摆着，那一格数据里看得出还没确认
    assert first.ok and dp.outsource_unconfirmed(first) and dp.note_of(first).endswith("还没确认")
    choice = first.outsource
    assert choice.picked == choice.defaults == ["c:BL-2#0", "c:BL-3#0"] and choice.head["outsourcer"] == ""
    # 人在确认窗里：去掉 BL-3、勾上 BL-1，补外协厂家与弯玻璃的价
    said = dp.save_outsource_choice(conn, oid, {
        "picked": ["c:BL-1#0", "c:BL-2#0"], "defaults": choice.defaults,
        "head": {"outsourcer": "某某玻璃科技有限公司", "order_date": choice.head["order_date"]},
        "prices": {BENT: "689"}})
    assert said == ""
    pv = dp.build(conn, oid, "outsource", inbox=inbox, priced=True)
    assert pv.ok and not dp.outsource_unconfirmed(pv) and "还没确认" not in dp.note_of(pv)
    grid = _grid(pv.sheets[0])
    text = "\n".join(grid)
    assert "BL-1" in text and "BL-2" in text and "BL-3" not in text
    assert "689.00" in next(r for r in grid if "BL-2" in r) and "689" not in next(r for r in grid if "BL-1" in r)
    assert "外协厂家：某某玻璃科技有限公司" in text
    # 存的是相对缺省的改动；合同那一行一个字不动
    stored = dp.load_edits(conn, oid, form_key=od.FORM_KEY)
    assert stored["picks"] == {"on": ["c:BL-1#0"], "off": ["c:BL-3#0"]} and stored["prices"] == {BENT: "689"}
    assert dp.load_edits(conn, oid) == dp._empty_edits()
    # 之后在表上单改一格（`save_edit`）不丢人勾的、确认过的
    dp.save_edit(conn, oid, {"kind": "key", "key": "outsource_process"}, "外协成品", layout="outsource")
    stored = dp.load_edits(conn, oid, form_key=od.FORM_KEY)
    assert stored["picks"]["off"] == ["c:BL-3#0"] and stored["confirm"]["sig"]
    # 文件夹里又来了文件、工艺审核把 BL-1 也判成外协：判外协的那几片变了，要再确认一次
    changed = _inbox(_row("BL-1", 1200, 800, OUTSOURCE, name=FLAT), _row("BL-2", 1584, 3937, OUTSOURCE),
                     _row("BL-3", 1584, 4067, OUTSOURCE))
    assert dp.outsource_unconfirmed(dp.build(conn, oid, "outsource", inbox=changed, priced=True))


def test_a_piece_the_contract_does_not_have_is_shown_and_said(conn, jx_company) -> None:
    oid = _order(conn)
    inbox = _inbox(_row("BL-2", 1584, 3937, OUTSOURCE), _row("X-9", 300, 400, OUTSOURCE, name="19mm超白钢化"))
    pv = dp.build(conn, oid, "outsource", inbox=inbox, priced=True)
    assert pv.ok and "X-9" in "\n".join(_grid(pv.sheets[0]))
    assert pv.note == "有 1 行在合同上没对上，照审单读到的摆" and pv.note in dp.note_of(pv)


def test_without_price_permission_no_price_can_be_filled(conn, jx_company) -> None:
    oid = _order(conn)
    dp.save_edit(conn, oid, {"kind": "item", "ref": "c:BL-2#0", "role": "unit_price"}, "689", layout="outsource")
    dp.save_edit(conn, oid, {"kind": "key", "key": "extra1_amount"}, "300", layout="outsource")
    pv = dp.build(conn, oid, "outsource", inbox=_two_bent(), priced=False)
    assert pv.ok and not pv.priced
    sheet = pv.sheets[0]
    assert "689" not in "\n".join(_grid(sheet)) and "300" not in "\n".join(_grid(sheet))
    assert not _cells(sheet, kind="item", role="unit_price")
    # 附加计费那一行：名字照样能填，单价与总价两格不能
    assert {c.key for c in _cells(sheet, kind="key") if c.key.startswith("extra")} == {"extra1_name"}


def test_saving_names_the_file_after_the_outsourcer(conn, jx_company, tmp_path, monkeypatch) -> None:
    from bll import clock, exports

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    oid = _order(conn)
    dp.save_edit(conn, oid, {"kind": "key", "key": "outsourcer"}, "某某玻璃科技有限公司", layout="outsource")
    pv = dp.build(conn, oid, "outsource", inbox=_two_bent(), priced=True)
    ok, said = dp.save_into_order(conn, oid, pv.path, name="JX261122001_外协单", layout=pv.layout)
    assert ok, said
    name = f"{clock.now().strftime('%y%m%d')}某某玻璃科技有限公司外协单.xlsx"
    assert name in said
    row = conn.execute("SELECT doc_kind, order_id FROM files WHERE src_path LIKE ?", (f"%{name}",)).fetchone()
    # 2026-12-07 起外协单存进这一单的「外协」页签（单据类型外协资料），不再登记成转格式产物
    assert row is not None and row[0] == "outsource_file" and row[1] == oid


def test_blank_guarded_formulas_are_evaluated() -> None:
    raw = {(0, 0): 2.5, (0, 1): 100, (0, 2): '=IF(B1="","",A1*B1)',
           (1, 0): 1.5, (1, 2): '=IF(B2="","",A2*B2)',
           (2, 2): '=IF(COUNTBLANK(B1:B2)>0,"",SUM(C1:C2))', (3, 2): '=IF(COUNTBLANK(B1:B1)>0,"",SUM(C1:C2))'}
    got = dp.eval_formulas(raw)
    assert got[(0, 2)] == pytest.approx(250.0)
    assert got[(1, 2)] is None, "单价空着：总价空着，不是 0"
    assert got[(2, 2)] is None and got[(3, 2)] == pytest.approx(250.0)


# ================================================================ 整理页「转 Excel → 外协单」（2026-11-23）

def test_the_format_page_offers_the_outsource_sheet_under_excel() -> None:
    from bll.formats import any_export, planner

    assert planner.OUTSOURCE == any_export.OUTSOURCE_LAYOUT == dp.OUTSOURCE
    assert planner.OUTSOURCE_NAME == ox.TITLE == any_export._LAYOUT_ZH[any_export.OUTSOURCE_LAYOUT]
    assert any_export.OUTSOURCE_LAYOUT not in any_export.DOC_LAYOUTS, "它不是另一种要模型填的版式"
    box = planner.Box(layouts=[])
    keys = [k for k, _t, _ok in planner.options_for(box, "xlsx")]
    assert keys[-3:] == [planner.OUTSOURCE, planner.QUOTE, planner.CUSTOM_LAYOUT]       # 报价单（2026-11-28）排在外协单后面
    for target in ("pdf", "docx"):
        assert planner.OUTSOURCE not in [k for k, _t, _ok in planner.options_for(box, target)]
    assert planner.is_doc_plan("xlsx", planner.OUTSOURCE) and not planner.is_doc_plan("pdf", planner.OUTSOURCE)
    assert planner.doc_label(planner.OUTSOURCE) == "Excel（外协单）"
    assert planner.route(planner.Box(primary="a.pdf", table=True), "xlsx", planner.OUTSOURCE).kind == "content"
    # 照加工承揽合同那一条填：「转换规则」小窗摆合同那一类
    scope = planner.rules_scope(planner.Box(), "xlsx", planner.OUTSOURCE)
    assert scope.carries and scope.layout == "contract"


def _contract_plan(monkeypatch, *, asks=()):
    """整理页那一条的假底子：照合同填好的一份（不调模型）。"""
    from bll.formats import any_export

    form = SimpleNamespace(ok=True, flags=[], note="", values={"customer": "北京某某幕墙"}, data={
        "items": [{"glass_no": "A", "product_config": FLAT, "height_mm": 800, "width_mm": 1200, "qty": 2,
                   "unit_price": 260, "amount": 499.2},
                  {"glass_no": "B", "product_config": BENT, "height_mm": 3937, "width_mm": 1584, "qty": 1,
                   "unit_price": 900, "amount": 5612.59}],
        "requirements": "磨边：精磨四边；\n钢化：打CCC标+代码；\n此单价含税含运费。"})

    def fake(src, *, layout_key, **kwargs):
        assert layout_key == "contract" and kwargs.get("bubbles") is False
        plan = any_export.DocPlan(layout_key="contract", title="加工承揽合同", form=form, ok=True)
        plan.asks = [("contract_no", "合同号", ""), ("deposit", "预付定金", "")] + list(asks)
        plan.choices = {"contract_no": ["x"]}
        plan.remembered = {"salesman": "张三"}
        return plan

    real = any_export.plan_doc_with_layout
    monkeypatch.setattr(any_export, "plan_doc_with_layout",
                        lambda src, **kw: fake(src, **kw) if kw.get("layout_key") == "contract" else real(src, **kw))
    monkeypatch.setattr(any_export, "_plant_record", lambda: None)
    return any_export


def test_the_format_page_derives_the_outsource_sheet_from_the_contract_fill(monkeypatch, tmp_path, jx_company) -> None:
    from openpyxl import load_workbook

    any_export = _contract_plan(monkeypatch, asks=[("twice:items.1.width_mm", "第 2 行 · 宽", "")])
    plan = any_export.plan_doc_with_layout("x.pdf", layout_key="outsource")
    assert plan.ok and plan.kind == "outsource" and plan.layout_key == "outsource" and plan.title == "外协单"
    # 合同上才有的那几格不问；逐片的那一格照问；按记忆预填的也不带
    assert [k for k, _l, _v in plan.asks] == ["twice:items.1.width_mm"] and plan.choices == {} and plan.remembered == {}
    choice = any_export.outsource_choice(plan)
    assert [c.key for c in choice.rows] == ["c:A#0", "c:B#0"] and not choice.picked and not choice.confirmed
    # 没弹窗、又没有工艺审核的缺省：一行都没勾，不出文件、照实说
    path, said = any_export.render_plan(plan, out_path=tmp_path / "none.xlsx")
    assert path == "" and said == od.NONE_PICKED
    # 人在确认窗里勾了 B、补了外协厂家与价
    answer = {"picked": ["c:B#0"], "defaults": [], "head": {"outsourcer": "某某玻璃科技有限公司"},
              "prices": {BENT: "689"}}
    path, said = any_export.render_plan(plan, out_path=tmp_path / "out.xlsx", outsource=answer)
    assert path and "外协单" in said
    ws = load_workbook(path).active
    text = "\n".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)
    assert "外协厂家：某某玻璃科技有限公司" in text and BENT in text and FLAT not in text
    assert "900" not in text and "260" not in text and "5612" not in text, "合同上卖给客户的价不带过来"
    assert ws["G7"].value == 689
    # 备注取合同上说工艺的那几行
    assert "打我司CCC标" in text and "此单价" not in text and "磨边：精磨四边" in text


def test_the_format_page_defaults_to_the_process_review(monkeypatch, tmp_path, jx_company) -> None:
    any_export = _contract_plan(monkeypatch)
    plan = any_export.plan_doc_with_layout("x.pdf", layout_key="outsource")
    plan.plant = {"ok": True, "plant": {}}
    seen = {}

    def fake_review(items, *, said=(), record=None):
        seen["said"], seen["record"] = list(said), record
        return Review(rows=[_row("A", 1200, 800, OK, name=FLAT), _row("B", 1584, 3937, OUTSOURCE)])

    monkeypatch.setattr(od, "review_for", fake_review)
    choice = any_export.outsource_choice(plan)
    assert choice.defaults == choice.picked == ["c:B#0"] and seen["record"] is plan.plant
    assert "磨边" in seen["said"][0]
    # 没弹窗的那条路（用例、离屏）照工艺审核判外协的那几行出
    path, _said = any_export.render_plan(plan, out_path=tmp_path / "auto.xlsx")
    assert path and (tmp_path / "auto.xlsx").is_file()


def test_the_contract_rows_can_be_judged_without_an_inbox_verdict() -> None:
    # 整理页手上没有收件结论：照合同那几行现判（参数表没有就按骨架判，每一行有一条结论、不抛）
    items = [{"glass_no": "A", "product_config": "10mm超白钢化", "height_mm": 800, "width_mm": 1200, "qty": 2},
             {"glass_no": "", "product_config": "", "height_mm": None, "width_mm": None, "qty": None}]
    review = od.review_for(items, said=["磨边：精磨四边；"], record=None)
    assert review is not None and [r.glass_no for r in review.rows] == ["A", ""]
    assert all(r.status for r in review.rows)
    assert od.review_for([], record=None) is None


def test_a_queue_job_waiting_for_the_confirmation_says_so() -> None:
    from bll.formats import convert_queue as cq

    job = cq.ConvertJob(seq=1, kind="plan", label="Excel（外协单）", name="a.pdf")
    job.await_answers(0, od.WAITING_TEXT)
    assert job.state == cq.AWAITING and job.state_text() == "待确认"
    job.await_answers(3)
    assert job.state_text() == "待补 3 格"
