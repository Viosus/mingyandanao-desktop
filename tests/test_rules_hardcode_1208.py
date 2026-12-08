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


def test_build_skips_the_face_default_when_products_face_differently():
    from bll.formats.ai_form import _face_default_ok

    two = [{"product_config": "6mm超白Low-E钢化+12A+6mm超白钢化"},           # 第二面
           {"product_config": "6mm超白钢化+12A+6mm超白Low-E钢化"}]            # 第三面
    assert not _face_default_ok(two)
    assert _face_default_ok(two[:1]) and _face_default_ok([{"product_config": "6mm超白Low-E钢化"}])


def test_film_glass_supplied_by_the_customer_is_written_as_such():
    from bll.formats.ai_form import FormResult, _film_glass_line

    out = FormResult()
    got = _film_glass_line(out, "膜系QDE11-58(T)，膜面在室外看第四面；\n精磨四边。", "膜玻我司提供，镀膜在外视第4面")
    assert got.splitlines()[0] == "膜系QDE11-58(T)，膜面在室外看第四面；膜玻客户提供；"
    got = _film_glass_line(FormResult(), "膜系X；膜玻我司提供；", "膜玻我司提供")
    assert got == "膜系X；膜玻客户提供；"
    for src in ("膜玻我司不提供", "膜玻用安彩双银80", "镀膜玻璃由贵司提供"):
        assert _film_glass_line(FormResult(), "膜系X；", src) == "膜系X；", src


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


def test_insulating_line_drops_butyl_and_glue_brands():
    from bll.formats.ai_form import _clean_insulating

    got = _clean_insulating("中空：暖边条，道康宁995黑色结构胶，丁基胶，打胶饱满，充氩气；", "")
    assert got == "中空：暖边条，黑色结构胶，充氩气；"
    assert _clean_insulating("中空：双组分硅酮结构胶；", "") == "中空：结构胶；"          # 交给本厂写法补
    assert _clean_insulating("中空：双组分硅酮结构胶；", "灰色结构胶") == "中空：灰色结构胶；"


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
