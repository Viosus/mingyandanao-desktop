"""批六（2026-12-08，用户「照着推荐做吧」）：锦绣前程公司库里还交给模型的几条规则，能由程序做的写进程序，规则删掉或只留一句。

每一节锁一条：程序照原件做到了规则原来要模型做的那件事，模型漏写、写错也一样。全部零联网（模型打桩或不用模型）。
"""

from __future__ import annotations


# ---------------------------------------------------------------- 规则 77：「回厂」= 代办运输

def test_back_to_factory_is_recognised_but_not_its_negation():
    from bll.formats import form_check

    assert form_check.says_back_to_factory("交货地 天津 回厂")
    assert form_check.says_back_to_factory("玻璃做好 回 厂")              # 原件里常被空格隔开
    assert not form_check.says_back_to_factory("这批不回厂，自提")
    assert not form_check.says_back_to_factory("回厂家再说")
    assert form_check.ships_said("交货地 天津 回厂")                     # 送货那一类：落地前核对不把代办运输清掉


def _build(obj, source, layout="contract"):
    from bll.formats.ai_form import FormResult, _build

    out = FormResult()
    _build(out, obj, layout, source_text=source)
    return out


ITEM = {"product_config": "12mm超白钢化", "height_mm": "2227", "width_mm": "2530", "qty": "1", "unit_price": "300"}


def test_build_fills_delivery_mode_when_the_source_says_back_to_factory():
    out = _build({"items": [dict(ITEM)], "delivery_mode": None}, "外协订货单 交货地 天津 回厂\n12超白钢化 2227 2530 1")
    assert out.values.get("delivery_mode") == "乙方送货"                  # 合同上勾「代办运输」
    assert any("回厂" in f for f in out.flags)


def test_build_leaves_what_the_model_wrote_and_pickup_alone():
    out = _build({"items": [dict(ITEM)], "delivery_mode": None}, "外协订货单 回厂 自提")
    assert not out.values.get("delivery_mode")                          # 原件也说了自提：认不出，两个框都空着
    out = _build({"items": [dict(ITEM)], "delivery_mode": None}, "外协订货单 12超白钢化")
    assert not out.values.get("delivery_mode")


def test_pack_line_writes_send_to_the_customers_factory():
    from bll.formats import wording_pass as wp

    line, _ = wp.pack_line([], "外协订货单 交货地 天津 回厂")
    assert line.endswith("，送至客户工厂。")
    line, _ = wp.pack_line(["裸片，送货。"], "外协订货单 交货地 天津 回厂", mode="代办运输")
    assert line.endswith("，送至客户工厂。")                             # 原件没写「送」：模型的「送货」核不上，照回厂写
    line, _ = wp.pack_line(["裸片，送至天津。"], "外协订货单 送至天津 回厂", mode="代办运输")
    assert line.endswith("，送至天津。")                                 # 核得上的照留
    line, _ = wp.pack_line(["裸片，自提。"], "回厂 自提", mode="自提")
    assert line.endswith("，自提。")


# ---------------------------------------------------------------- 规则 74：膜面的本厂缺省、膜玻客户提供

FACE_ONE = {"name": "膜面", "detect": ["膜面", "外视", "室外看"], "value": "在室外看第二面", "mode": "fill",
            "when": "lowe_one"}
FACE_MANY = dict(FACE_ONE, value="在每个单片的外视第2面", when="lowe_many")
FACE_RULES = [("r1", "when_missing", FACE_ONE), ("r2", "when_missing", FACE_MANY)]


def test_face_default_joins_the_coating_line_the_way_staff_write_it():
    from bll.rules import program

    req = "项目名称：某项目\n膜系安彩单银80；\n精磨四边。"
    single = [{"product_config": "6mm超白Low-E钢化"}]                      # 单片玻璃：膜面算不出来，照本厂缺省
    got = program.apply(FACE_RULES, req, "无", single, "contract").requirements
    assert got.splitlines()[1] == "膜系安彩单银80，膜面在室外看第二面；"
    got = program.apply(FACE_RULES, "精磨四边。", "无", single, "contract").requirements
    assert got.splitlines()[0] == "膜面在室外看第二面；"
    double = [{"product_config": "6mm超白Low-E钢化+12Ar+6mm超白Low-E钢化+12Ar+6mm超白钢化"}]
    got = program.apply(FACE_RULES, req, "无", double, "contract").requirements
    assert "膜系安彩单银80，膜面在每个单片的外视第2面；" in got
    got = program.apply(FACE_RULES, "膜系X，膜面在室外看第四面；", "镀膜在外视第4面", single, "contract")
    assert got.added == []                                                # 写了就不补


def test_face_goes_before_the_film_glass_half_of_the_line():
    from bll.rules.program import merge_face

    assert merge_face("膜系QDE11-58(T)；膜玻客户提供；", "膜面在室外看第四面") == \
        "膜系QDE11-58(T)，膜面在室外看第四面；膜玻客户提供；"
    assert merge_face("膜系安彩单银80；", "膜面在室外看第二面") == "膜系安彩单银80，膜面在室外看第二面；"


def test_face_default_rules_do_not_fire_when_products_face_differently():
    """膜面算出来不止一种时「只有单层 / 多层 Low-E」不算成立（2026-12-09 从 `_build` 单占的一步挪进条件，程序规则 87 / 88 用它）。"""
    from bll.rules.program import _faces_agree, apply, condition_met

    two = [{"product_config": "6mm超白Low-E钢化+12A+6mm超白钢化"},           # 第二面
           {"product_config": "6mm超白钢化+12A+6mm超白Low-E钢化"}]            # 第三面
    assert not _faces_agree(two)
    assert _faces_agree(two[:1]) and _faces_agree([{"product_config": "6mm超白Low-E钢化"}])
    one = {"name": "膜面", "detect": ["膜面", "外视", "室外看"], "value": "在室外看第二面", "mode": "fill", "when": "lowe_one"}
    assert not condition_met(one, two) and condition_met(one, two[:1])
    rules = [(87, "when_missing", one)]
    assert "第二面" not in apply(rules, "精磨四边。", "", two, "contract").requirements
    assert "在室外看第二面" in apply(rules, "精磨四边。", "", two[:1], "contract").requirements


# ---------------------------------------------------------------- 规则 75：客户自带标只写「打客户自带标」

def test_own_mark_keeps_only_the_bend_and_the_short_phrase():
    from bll.formats.ai_form import FormResult, _own_mark_line

    req = "精磨四边。\n钢化：正弯，打客户自带标，标在室外看左下角，距边50*50mm，红色；"
    got = _own_mark_line(FormResult(), req, "钢化：正弯，打客户自带标，室外看左下角正标，距边50*50mm")
    assert got.splitlines()[1] == "钢化：正弯，打客户自带标；"
    got = _own_mark_line(FormResult(), "精磨四边。", "印客户商标，商标见图")
    assert "钢化：打客户自带标；" in got.splitlines()
    for src in ("打CCC标和客户商标", "正常打标", "不打客户标", "标签打客户名称"):
        assert _own_mark_line(FormResult(), req, src) == req, src


# ---------------------------------------------------------------- 规则 76：中空那一行

INS = [{"product_config": "6mm超白钢化+12Ar+6mm超白钢化"}]


def test_a_coating_line_without_the_word_is_still_the_coating_line():
    """规则 74 那一版（2026-12-09 用户确认）：底单把镀膜片的牌子写在双银前面的，那一行不写「膜系」二字。补膜面、按工序排、
    开头几行都认它是膜系那一行（`program.is_coating_line`，判据只此一处）。"""
    from bll.rules.program import face_line, insert_line, is_coating_line, sort_by_process

    for line in ("膜系QDE11-58(T)；", "安彩双银80，膜面在室外看第四面；", "1、南玻单银Low-E；", "膜面在室外看第二面；"):
        assert is_coating_line(line), line
    for line in ("钢化：打CCC标+代码；", "中空：折弯铝条，黑色结构胶；", "信义原片；精磨四边。", "无银Low-e原片；", "成品质量符合国标。"):
        assert not is_coating_line(line), line
    assert face_line("项目名称：X；\n安彩双银80；\n精磨四边。", "在室外看第二面") == \
        "项目名称：X；\n安彩双银80，膜面在室外看第二面；\n精磨四边。"
    assert sort_by_process(["精磨四边。", "钢化：打CCC标+代码；", "安彩双银80，膜面在室外看第四面；"])[0].startswith("安彩双银80")
    assert insert_line("安彩双银80；\n精磨四边。", "膜面", "在室外看第二面").splitlines()[0] == "安彩双银80；"


def test_steps_the_replays_never_proved_are_gone():
    """丁基胶 / 结构胶牌子那道、「膜玻客户提供」那道：回放与三次真跑里一次都没动过，2026-12-09 用户拍板删掉（规则 76 / 74 照旧交代模型）。"""
    from bll.formats import ai_form

    for name in ("_clean_insulating", "_film_glass_line", "_face_default_ok"):
        assert not hasattr(ai_form, name), name


def test_insulating_line_gets_depth_u_slot_and_frame_from_the_source():
    from bll.formats.ai_form import FormResult, _insulating_from_source

    out = FormResult()
    got = _insulating_from_source(out, "中空：折弯铝条，黑色结构胶，充氩气；", INS,
                                  "胶深18mm（不包含铝隔条）；装U槽；副框客户提供")
    assert got == "中空：折弯铝条，黑色结构胶，胶深18mm，充氩气，粘附框由客户提供，装U槽见图纸；"
    got = _insulating_from_source(FormResult(), "中空：胶深18mm（不包含铝隔条）；", INS, "胶深18mm（不包含铝隔条）")
    assert got == "中空：胶深18mm；"
    got = _insulating_from_source(FormResult(), "精磨四边。", INS, "胶深12mm")
    assert "中空：胶深12mm；" in got.splitlines()
    for src in ("不装U槽", "副框由贵司提供", "胶深12mm 胶深14mm"):
        assert _insulating_from_source(FormResult(), "中空：折弯铝条；", INS, src) == "中空：折弯铝条；", src
    assert _insulating_from_source(FormResult(), "精磨四边。", [{"product_config": "6mm超白钢化"}], "胶深12mm") \
        == "精磨四边。"                                                      # 不是中空玻璃


# ---------------------------------------------------------------- 规则 73：一片玻璃里的字序

def test_pane_words_are_put_in_the_factory_order():
    from bll.formats.sheet_facts import canonical_config, pane_order

    assert pane_order("8mm超白弯半钢化双银Low-E") == "8mm超白双银Low-E弯半钢化"
    assert pane_order("10mm超白均质钢化") == "10mm超白钢化均质"
    assert pane_order("6mm双银Low-E超白钢化") == "6mm超白双银Low-E钢化"
    assert pane_order("8mm超白弯双银Low-E钢化") == "8mm超白双银Low-E弯钢化"
    for kept in ("12mm超白防火弯钢化", "6mm超白钢化(双银Low-E)", "15mm超白弯钢化均质", "8mm福特蓝钢化"):
        assert pane_order(kept) == kept, kept                              # 认不出的字、本来就对的不动
    assert canonical_config("8超白弯半钢化双银Low-E+12Ar+8超白弯半钢化")[0] == \
        "8mm超白双银Low-E弯半钢化+12Ar+8mm超白弯半钢化"


# ---------------------------------------------------------------- 规则 34：项目名称去掉批次与部位

def test_project_name_drops_the_batch_and_what_follows_it():
    from bll.formats.form_check import trim_project_name

    assert trim_project_name("武清区示范区第一批东立面，下沉庭院", []) == "武清区示范区"
    assert trim_project_name("某某项目 第3批 南立面 下单汇总", ["下单汇总"]) == "某某项目"
    assert trim_project_name("某某小区二期", []) == "某某小区二期"                # 期是项目名的一部分
    assert trim_project_name("第一批东立面", []) == "第一批东立面"                # 整个都是就不动


# ---------------------------------------------------------------- 规则 33：弯钢半径写在编号下一行

def test_radius_moves_to_the_next_line_and_is_written_r_number():
    from bll.formats import glass_no_marks as g

    assert g.tidy("Z2-FF-OC-GL01-040 R3256") == "Z2-FF-OC-GL01-040\nR3256"
    assert g.tidy("GS-05（R=1500）") == "GS-05\nR1500"
    assert g.tidy("GS-05\nR=1500") == "GS-05\nR1500"
    assert g.tidy("BL-01/异形 R2000") == "BL-01/异形\nR2000"
    assert g.tidy("BL-01/图4\nr1578.0") == "BL-01/图4\nR1578.0"                # 照原件的数
    assert g.tidy("BL-01 R2") == "BL-01 R2"                                    # 两位数多半是版次，不动
    assert g.tidy("GS-03/MQ4-04\nR1500") == "GS-03/MQ4-04\nR1500"


def test_radius_written_in_the_source_table_is_added_by_the_program():
    from types import SimpleNamespace

    from bll.formats.ai_form import _mark_rows_from_grids

    obj = {"items": [{"glass_no": "GS-05", "height_mm": "2000", "width_mm": "1000"},
                     {"glass_no": "GS-06", "height_mm": "2000", "width_mm": "1000"},
                     {"glass_no": "GS-07", "height_mm": "2000", "width_mm": "1000"}]}
    grid = ("报价单", [["位置", "宽", "高", "数量", "半径"], ["GS-05", "1000", "2000", "1", "1500"],
                       ["GS-06", "1000", "2000", "1", ""]])
    content = SimpleNamespace(grids=[grid], text="GS-07|1000|2000|1|正弯，R=3256")
    _mark_rows_from_grids(obj, content)
    assert [it["glass_no"] for it in obj["items"]] == ["GS-05\nR1500", "GS-06", "GS-07\nR3256"]


def test_an_arc_edge_radius_in_a_drawing_list_is_not_a_bend_radius():
    """2026-12-08 真跑比对组组9：图纸清单里拱形平板玻璃那一行写着弧边「R3616」，被接到了编号下面。这一行没说「弯」，
    又不是「半径」那一列——不接（平板玻璃弧边的半径不是弯钢半径，2026-11-17）。"""
    from types import SimpleNamespace

    from bll.formats.ai_form import _mark_rows_from_grids

    obj = {"items": [{"glass_no": "B-1/异形", "height_mm": "3616", "width_mm": "1400"}]}
    grid = ("图纸清单", [["玻璃编号", "宽", "高", "数量", "形状", "标注"], ["B-1", "1400", "3616", "1", "拱形", "R3616，弧长 1410"]])
    _mark_rows_from_grids(obj, SimpleNamespace(grids=[grid], text=""))
    assert obj["items"][0]["glass_no"] == "B-1/异形"


# ---------------------------------------------------------------- 2026-12-08 真跑照出来的三处（规则改短之前就该守住）

def test_a_frame_drawing_name_copied_into_the_number_is_the_frame_mark():
    """比对组组8：模型把料单「加工图」那一格「副框粘接加工图三」抄进了编号——说的是这一片粘副框。"""
    from bll.formats import glass_no_marks as g

    assert g.tidy("N-BL-06/副框粘接加工图三") == "N-BL-06/粘附框"
    assert g.tidy("B-BL-19/副框粘接加工图七/飞边") == "B-BL-19/飞边/粘附框"
    assert g.base_of("N-BL-06；副框粘接加工图三") == "N-BL-06"
    assert g.tidy("副框粘接加工图三") == "副框粘接加工图三"                    # 整格就这一截：不是记号，不动
    assert g.tidy("GS-03/MQ4-04") == "GS-03/MQ4-04"                            # 编号里的斜杠照旧不拆


def test_a_word_split_across_two_lines_still_counts_as_said():
    """比对组组7：截图抄出来是「单边飞\\n边加涂黑」，原先判成原件没提飞边，把对的「/飞边」拿掉了。"""
    from bll.formats.ai_form import FormResult, _drop_unsaid_fly
    from bll.formats.content import Content

    obj = {"items": [{"glass_no": "DBL-03/飞边"}, {"glass_no": "DBL-01"}]}
    out = FormResult()
    _drop_unsaid_fly(out, obj, Content(text="DBL-03|3230|9262|1|右侧竖向单边飞\n边加涂黑（精磨\n边）"))
    assert [it["glass_no"] for it in obj["items"]] == ["DBL-03/飞边", "DBL-01"]
    assert not out.flags
    _drop_unsaid_fly(out, obj, Content(text="DBL-03|3230|9262|1|精磨四边"))
    assert obj["items"][0]["glass_no"] == "DBL-03" and out.flags                 # 真没提过照旧拿掉


def test_regroup_finds_marked_rows_by_the_number_itself():
    """比对组组4：模型照规则把「异形」写进了编号（「A-02/异形」），原先拿整格去原文里找、一行带记号的都认不出，
    重新分组那一步没跑。按编号本身找，模型交回的编号少了记号也认。"""
    import json

    from bll.formats.mark_regroup import apply, marked_rows
    from tests.test_mark_regroup import QUOTE, SOURCE, _items

    items = _items()
    for it in items[:3]:
        it["glass_no"] += "/异形"
    assert marked_rows(items, SOURCE, "三角") == {1}
    reply = json.loads(json.dumps({"quote": QUOTE, "rows": [
        {"no": 1, "glass_no": "A-01", "product_config": "10mm超白钢化"},
        {"no": 2, "glass_no": "A-02/异形", "product_config": "15mm超白钢化"},
        {"no": 3, "glass_no": "A-03；异形", "product_config": "10mm超白钢化"},
        {"no": 4, "glass_no": "B-01", "product_config": "10mm超白钢化"}]}, ensure_ascii=False))
    names = {"15mm超白钢化": "15mm超白钢化", "10mm超白钢化": "10mm超白钢化"}
    merged, why, _no_price, _quote = apply({"items": items}, reply, {1}, names, source_text=SOURCE)
    assert merged is not None, why
    assert [it["glass_no"] for it in merged["items"]][:2] == ["A-01/异形", "A-03/异形"]   # 编号照原样，不照模型交回的


def test_comparing_with_the_staff_contract_ignores_how_the_marks_are_separated():
    """员工合同写「N-BL-06；粘附框」、程序 2026-12-07 起写「N-BL-06/粘附框」：记号一样，不算编号对不上
    （不然每日合同分析与规则学习会照着提「改回『；』」）。记号不一样的照旧报。"""
    from bll.rules.contract_diff import ContractDoc, Piece, _pieces

    def doc(*nos):
        return ContractDoc(path="", name="", ok=True,
                           pieces=[Piece("6mm超白钢化", no, 1000.0, 2000.0, 1.0, 2.0, None, None) for no in nos])

    out = _pieces(doc("N-BL-06；粘附框", "B-BL-19；飞边；粘附框", "DBL-01"),
                  doc("N-BL-06/粘附框", "B-BL-19/飞边/粘附框", "DBL-01/飞边"), {}, ("人工", "明言大脑"), 20)
    assert out["对得上的片数"] == 2
    assert out["编号对不上（按先后成对摆）"] == [{"人工": "DBL-01", "明言大脑": "DBL-01/飞边"}]


# ---------------------------------------------------------------- 规则 64：生产加工单由程序直接摆成最终表

import pytest  # noqa: E402
from pathlib import Path  # noqa: E402

FINAL_HEADS = ["项目名称", "销售订单号", "产品名称", "订单编号：", "箱号", "序号", "标签", "宽度", "高度", "片数", "图号",
               "分组", "要求"]


def _work_order_book(path: Path) -> Path:
    """一张合成的生产加工单（照南玻那种摆法，单据格式那一页认得出：「南玻」「生产加工单」）。"""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "原始表"
    for row in (["生产加工单"],
                ["订单编号：", "MB1", "公司名称：", "天津南玻节能玻璃有限公司"],
                ["项目名称", "某某项目", "销售订单号", "SO-1"],
                ["产品名称", "6(C)G+12A+6(C)G"],
                ["箱号", "序号", "产品规格", "标签", "图号", "片数", "分组"],
                ["B1", "0001", "1000*2000", "BL-1", "JG-1", 2, "层一R：2000"],
                [None, "0002", "1200*2100", "BL-2", "JG-2", 1, None]):
        ws.append(row)
    wb.create_sheet("最终表")
    wb.save(path)
    return path


def test_a_work_order_is_laid_out_by_the_program(tmp_path):
    from bll.formats.final_sheet import program_rows

    rows, _said = program_rows(_work_order_book(tmp_path / "单.xlsx"), ["原始表"], FINAL_HEADS)
    assert rows == [
        ["某某项目", "SO-1", "6(C)G+12A+6(C)G", "MB1", "B1", "0001", "BL-1", "1000", "2000", "2", "JG-1", "层一R：2000",
         "层一R：2000、图号：JG-1"],
        ["", "SO-1", "6(C)G+12A+6(C)G", "MB1", "B1", "0002", "BL-2", "1200", "2100", "1", "JG-2", "", "图号：JG-2"],
    ]                                                                       # 项目名称只首行、箱号照上一行


def test_a_column_the_program_cannot_find_goes_back_to_the_model(tmp_path):
    from bll.formats.final_sheet import program_rows

    assert program_rows(_work_order_book(tmp_path / "单.xlsx"), ["原始表"], [*FINAL_HEADS, "颜色"]) is None


def test_export_does_not_ask_the_model_for_a_work_order(tmp_path, monkeypatch):
    from openpyxl import load_workbook

    from bll.formats import ai_convert
    from bll.formats.final_sheet import export_detail_workbook

    def boom(*_a, **_k):
        raise AssertionError("生产加工单不该交给模型")

    monkeypatch.setattr(ai_convert, "to_table", boom)
    path, said = export_detail_workbook(str(_work_order_book(tmp_path / "单.xlsx")), out_path=tmp_path / "出.xlsx")
    assert path, said
    ws = load_workbook(path)["最终表"]
    assert ws.cell(row=2, column=7).value == "BL-1" and ws.cell(row=3, column=13).value == "图号：JG-2"


_GROUP1 = next(iter(Path(__file__).resolve().parents[1].glob("docs/比对组/订货明细组1/*真实案例*.xls")), None)


@pytest.mark.skipif(_GROUP1 is None, reason="比对组样本不在仓库里")
def test_the_real_work_order_matches_the_staff_final_sheet_cell_by_cell():
    import xlrd

    from bll.formats.final_sheet import program_rows

    fin = xlrd.open_workbook(str(_GROUP1)).sheet_by_name("最终表")
    heads = [str(c.value).strip() for c in fin.row(0)]
    rows, _said = program_rows(_GROUP1, ["原始表"], heads)

    def norm(v) -> str:
        t = str(v).strip()
        try:
            f = float(t)
        except ValueError:
            return t
        return str(int(f)) if f.is_integer() else str(f)

    want = [[norm(c.value) for c in fin.row(r)] for r in range(1, fin.nrows)]
    assert [[norm(x) for x in row] for row in rows] == want                 # 79 行 × 13 列
