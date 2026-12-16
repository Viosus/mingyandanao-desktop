"""报价读法加强（2026-12-07 用户：「报价功能里面有大量条目读不出来……加强功能本身的读取功能」）。

锁的事：
- Word / PDF / 抄出来的表经 `column_map` 认表认行，读出来的照 `grid_items.items_from_material` 换成条目（2026-12-16 第四笔 B2：
  原先报价自己按表头词认，`HEADS` 那一套换掉了）：「材料编号 / 规格型号 / 宽（W）/ 高（H）」、「玻璃编码 / 规格配置 + 厚度 / 成品宽度」
  （配置分在两列写的模型说哪两列、程序照先后连，标「程序推」；「1555+1955」挑出来的宽标「程序推」）、表头在第 6 行的信义外协单、
  表头上面「产品名称：」那一行写着配置的旗滨生产加工单、两行表头；
- 不当玻璃读的：价目表（「尺寸」那一列写的是「4米以内」）、落款（「批准人：」「付款方式 60000」）、合计行；
- 合并格的配置往下带、标「程序推」；
- CSV、文字版 PDF（一行行写着规格的）进报价；
- 扫描件、图片：审单读过的直接拿来（出处「审单」、要人勾、不叫模型）；明说不叫模型时审单没读过就不读、说一句；
  核对框那一套抄出来的出处「扫描件」/「图片」、要人勾。
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.quote import box_items, grid_items, service  # noqa: E402
from bll.quote.inputs import NOT_READ_VISUAL, items_from_sources, source_prefix  # noqa: E402


def _grid(rows):
    return [[("" if c is None else str(c)) for c in r] for r in rows]


def _read(rows, name, **kw):
    return grid_items.items_from_grids([("表1", rows)], name=name, **kw)


def _columns(monkeypatch, columns: dict) -> None:
    """认表那一问照这里给的答（测试替身的粗词认不出「厚度」「产品规格」这种列名，也不会把配置写成一串）；认行那一问照替身。"""
    from bll.formats import column_map
    from tests import probes_column_map as probe

    def ask(prompt):
        if "不是一片玻璃" in prompt:
            return probe.answer(prompt)
        return {"tables": [{"sheet": name, "header_row": 1, "columns": columns} for name, _rows in probe._sheets(prompt)]}

    monkeypatch.setattr(column_map, "ask_model", ask)


# ================================================================ 通用表格


def test_youbo_style_header_material_no_spec_model_and_lettered_width():
    rows = _grid([
        ["序号", "材料编号", "规格型号", "宽（W）", "高（H）", "数量", "面积", "加工图", "技术要求", "备注"],
        ["6", "N-BL-06", "12+12Ar+12Low-E", "1784", "5719", "1", "10.2", "副框粘接加工图三", "同封样", ""],
        ["9", "N-BL-09", "12+12Ar+12Low-E", "1864", "5719", "2", "21.3", "副框粘接加工图三", "同封样", "带飞边"],
    ])
    items, problems = _read(rows, "友玻.xlsx")
    assert problems == []
    assert [(i.glass_no, i.config, i.width_mm, i.height_mm, i.qty) for i in items] == [
        ("N-BL-06", "12+12Ar+12Low-E", Decimal(1784), Decimal(5719), 1),
        ("N-BL-09", "12+12Ar+12Low-E", Decimal(1864), Decimal(5719), 2)]
    assert "加工图 副框粘接加工图三" in items[0].remark and "带飞边" in items[1].remark
    assert not any(service.needs_look(i) for i in items), "每一格都照抄原件"


def test_thickness_column_joins_the_config_and_a_plus_width_takes_the_bigger_one(monkeypatch):
    """配置分在「规格配置」「厚度」两列：模型说照「厚度、规格配置」的先后连，程序连成「15mm超白玻璃」、标「程序推」；
    宽写成「1555+1955」的那一片模型说没写全宽高，报价挑大的当宽、标「程序推」、原文留在备注里（2026-12-07 拍板 ②）。"""
    _columns(monkeypatch, {"glass_no": "玻璃编码", "product_config": ["厚度(mm)", "规格配置"], "width_mm": "成品宽度(mm)",
                           "height_mm": "成品高度(mm)", "qty": "数量（片）", "total_area_m2": "面积（㎡）",
                           "drawing_no": "加工图号", "remark": "备  注"})
    rows = _grid([
        ["序号", "玻璃编码", "规格配置", "厚度(mm)", "成品宽度(mm)", "成品高度(mm)", "数量（片）", "面积（㎡）", "加工图号", "备  注"],
        ["1", "B-XY-01", "超白玻璃", "15", "2984", "2489", "1", "7.43", "JG-BL-001", "北立面异形玻璃"],
        ["2", "B-XY-02", "超白玻璃", "15", "2984", "2489", "1", "7.43", "JG-BL-001", "北立面异形玻璃"],
        ["3", "B-XY-03", "超白玻璃", "15", "1555+1955", "2489", "1", "4.37", "JG-BL-003", "北立面异形玻璃"],
        ["4", "B-XY-04", "超白玻璃", "15", "2984", "2489", "1", "7.43", "JG-BL-001", "北立面异形玻璃"],
    ])
    items, _ = _read(rows, "玻璃幕墙.xlsx")
    one, _two, three, _four = items
    assert one.config == "15mm超白玻璃" and one.status["config"] == "程序推"
    assert three.width_mm == Decimal(1955) and three.status["width"] == "程序推"
    assert three.remark.startswith("宽 1555+1955")
    assert three.status["height"] == "原件"
    assert service.needs_look(one), "拼出来的配置要人勾"


def test_header_further_down_and_kind_column_appended(monkeypatch):
    _columns(monkeypatch, {"seq": "序号", "product_config": ["厚度", "种类"], "width_mm": "宽W", "height_mm": "高H",
                           "qty": "片数", "total_area_m2": "面积", "glass_no": "编号", "drawing_no": "图号",
                           "remark": "备注"})
    rows = _grid([
        ["", "", "", "某某玻璃（天津）有限公司"],
        ["", "", "", "外协订单明细表"],
        ["订单名称：  TY-某项目", "", "", ""],
        ["", "", "", ""],
        ["", "", "", ""],
        ["序号", "种类", "厚度", "宽W", "高H", "片数", "面积", "编号", "图号", "注意", "发货地", "备注"],
        ["1", "钢化", "12超白单银", "2227", "2530", "1", "5.63", "BL-4#-C5-01", "JG-BL-C5-01", "", "天津", "回厂"],
        ["2", "钢化", "12超白单银", "3868", "2530", "17", "92.07", "BL-4#-C5-02", "JG-BL-C5-01", "", "天津", "回厂"],
    ])
    items, _ = _read(rows, "外协订单.xlsx")
    assert [(i.glass_no, i.config, i.qty) for i in items] == [
        ("BL-4#-C5-01", "12超白单银钢化", 1), ("BL-4#-C5-02", "12超白单银钢化", 17)]


def test_label_row_above_the_header_carries_the_config(monkeypatch):
    _columns(monkeypatch, {"seq": "序号", "size": "产品规格", "size_order": "宽高", "glass_no": "标签", "qty": "片数"})
    rows = _grid([
        ["生产加工单", "", "", "", "", ""],
        ["产品名称：", "", "8(C)WM#2+12Er+6(C)V", "", "", ""],
        ["", "", "", "", "", ""],
        ["箱号", "", "序号", "产品规格", "标签", "片数"],
        ["J2026001A", "", "0005", "1018*2384", "DT-21", "1"],
        ["", "", "0006", "1019*2384", "DT-1", "1"],
        ["批准人：", "", "", "", "校对人：", ""],
    ])
    items, _ = _read(rows, "生产加工单.xls")
    assert [(i.glass_no, i.width_mm, i.height_mm, i.config) for i in items] == [
        ("DT-21", Decimal(1018), Decimal(2384), "8(C)WM#2+12Er+6(C)V"),
        ("DT-1", Decimal(1019), Decimal(2384), "8(C)WM#2+12Er+6(C)V")], "落款那一行不算"


def test_two_row_header_and_group_rows_and_totals():
    rows = _grid([
        ["序号", "编号", "规格", "", "数 量\n(片)", "面积\n(㎡)", "备注"],
        ["", "", "高度(mm)", "宽度W(mm)", "", "", ""],
        ["产品名称：6+12A+6钢化中空", "", "", "", "", "", ""],
        ["1", "C1", "1800", "1200", "2", "4.32", ""],
        ["2", "C2", "1500", "900", "1", "1.35", ""],
        ["小计", "", "", "", "3", "5.67", ""],
        ["产品名称：8mm超白钢化", "", "", "", "", "", ""],
        ["3", "D1", "2000", "1000", "4", "8", ""],
        ["合计", "", "", "", "7", "13.67", ""],
    ])
    items, _ = _read(rows, "订货明细.xls")
    assert [(i.glass_no, i.config, i.width_mm, i.height_mm, i.qty) for i in items] == [
        ("C1", "6+12A+6钢化中空", Decimal(1200), Decimal(1800), 2),
        ("C2", "6+12A+6钢化中空", Decimal(900), Decimal(1500), 1),
        ("D1", "8mm超白钢化", Decimal(1000), Decimal(2000), 4)]


def test_price_lists_and_contract_footers_are_not_read_as_glass():
    price_list = _grid([
        ["规格", "厂家", "尺寸", "单价"],
        ["白玻", "河北南玻", "4米以内", "1150"],
        ["超白", "天津信义", "4-5米", "1700"],
    ])
    assert _read(price_list, "报价.xlsx") == ([], [])
    footer = _grid([
        ["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡"],
        ["4米以内具体尺寸见明细", "", "", "0", "0"],
        ["付款方式", "", "60000", "", ""],
        ["其中增值税金额：", "", "0", "", ""],
    ])
    assert _read(footer, "合同.xls")[0] == []


def test_merged_config_cells_carry_down_marked_guessed():
    rows = _grid([
        ["编号", "玻璃配置", "宽", "高", "数量"],
        ["A1", "6+12A+6", "1000", "2000", "1"],
        ["A2", "", "1100", "2000", "1"],
        ["A3", "8钢", "900", "900", "2"],
    ])
    items, _ = _read(rows, "尺寸表.pdf")
    assert [i.config for i in items] == ["6+12A+6", "6+12A+6", "8钢"]
    assert items[0].status["config"] == "原件" and items[1].status["config"] == "程序推"


def test_csv_files_are_read(tmp_path):
    p = tmp_path / "明细.csv"
    p.write_text("编号,玻璃配置,宽,高,数量\nG1,6+12A+6,1200,1800,2\nG2,8钢,600,900,4\n", encoding="utf-8")
    counts: dict = {}
    items, problems = items_from_sources([str(p)], counts=counts)
    assert [(i.glass_no, i.qty) for i in items] == [("G1", 2), ("G2", 4)]
    assert counts[str(p)] == 2
    assert all(i.key.startswith(source_prefix("明细.csv")) for i in items)


def test_a_text_pdf_with_spec_lines_is_read(tmp_path):
    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    p = tmp_path / "询价.pdf"
    c = canvas.Canvas(str(p))
    c.drawString(72, 760, "GL-01 6+12A+6 1200x1800 2")
    c.drawString(72, 740, "GL-02 6+12A+6 900x1500 3")
    c.save()
    items, problems = items_from_sources([str(p)])
    assert [(i.glass_no, i.width_mm, i.height_mm, i.qty) for i in items] == [
        ("GL-01", Decimal(1200), Decimal(1800), 2), ("GL-02", Decimal(900), Decimal(1500), 3)], problems


# ================================================================ 扫描件、图片


def _png(path: Path) -> Path:
    from PIL import Image

    Image.new("RGB", (40, 30), "white").save(path)
    return path


def test_scans_reuse_what_the_audit_already_read_without_calling_a_model(tmp_path, monkeypatch):
    img = _png(tmp_path / "下单资料.png")
    sha = box_items.file_sha256(img)
    from bll.inbox import facts_store

    record = {"ok": True, "items": [
        {"key": "sizes", "value": "1200×1800", "qty": "2", "no": "C1", "name": "6+12A+6", "quote": "C1 1200×1800 2"},
        {"key": "sizes", "value": "900×1500", "qty": "1", "no": "C2", "name": "6+12A+6", "quote": "C2 900×1500 1"},
        {"key": "product_detail", "value": "6+12A+6", "quote": "6+12A+6"}]}
    asked: list = []
    monkeypatch.setattr(facts_store, "get", lambda conn, key, ver: record if key == sha else None)
    monkeypatch.setattr(box_items, "items_from_read_box",
                        lambda *a, **k: asked.append(a) or ([], ["不该走到这里"]))
    items, problems = items_from_sources([str(img)], conn=object())
    assert asked == [], "审单读过就不再抄"
    assert [(i.glass_no, i.width_mm, i.height_mm, i.qty, i.config) for i in items] == [
        ("C1", Decimal(1200), Decimal(1800), 2, "6+12A+6"), ("C2", Decimal(900), Decimal(1500), 1, "6+12A+6")]
    assert all(i.status["width"] == "审单" and service.needs_look(i) for i in items)


def test_without_models_an_unread_scan_is_skipped_and_said(tmp_path, monkeypatch):
    img = _png(tmp_path / "截图.png")
    monkeypatch.setattr(box_items, "items_from_read_box", lambda *a, **k: pytest.fail("不许叫模型"))
    items, problems = items_from_sources([str(img)], conn=None, allow_model=False)
    assert items == [] and problems == [f"「截图.png」{NOT_READ_VISUAL}。"]


def test_rows_transcribed_off_a_scan_are_marked_and_need_a_look(monkeypatch, tmp_path):
    from bll.check import from_files
    from schemas.order import MaterialLine, MaterialList, MaterialSheet

    img = _png(tmp_path / "手写单.png")

    def fake_read_box(paths, **_k):
        box = from_files.Box()
        box.files.append(from_files.BoxFile(path=str(paths[0]), fmt="image", doc_kind="material_list", read=True,
                                            by_model=True))
        box.material_lists.append(MaterialList(sheets=[MaterialSheet(sheet_name="抄出的表", lines=[
            MaterialLine(seq=1, glass_no="X1", product_config="10钢", width_mm=1000, height_mm=2000, qty=3)])]))
        return box

    monkeypatch.setattr(from_files, "read_box", fake_read_box)
    items, problems = items_from_sources([str(img)])
    assert [(i.glass_no, i.qty) for i in items] == [("X1", 3)]
    assert items[0].status["width"] == "图片" and service.needs_look(items[0])


def test_configs_split_over_two_columns_come_joined_from_the_check_box_and_need_a_look(monkeypatch):
    """2026-12-08 真跑：扫描的下单资料把配置写在「产品名称」那一列、信义外协单拆成「种类 + 厚度」，核对框认表不认这两种，
    读出来的行一格配置都没有，报价另照表头补一遍（`_fill_configs`）。2026-12-16 第四笔 B2 起认表那一问就说配置在哪几列、
    照什么先后连，核对框读出来的行带着配置；连起来的标「程序推」；第 2 页起不印表头的接着用上一页的列。"""
    from bll.check import box_content, from_files

    _columns(monkeypatch, {"seq": "序号", "product_config": ["厚度", "种类"], "width_mm": "宽", "height_mm": "高",
                           "qty": "数量", "glass_no": "编号"})
    grids = [("抄出的表 2", [["序号", "种类", "厚度", "宽", "高", "数量", "编号"],
                          ["1", "钢化", "15Y0(CH)GM", "2765", "5640", "1", "6#-XB09"],
                          ["2", "钢化", "12", "900", "800", "1", "Z1"]]),
             ("抄出的表 3", [["3", "钢化", "15Y0(CH)GM", "2565", "5640", "1", "6#-XB11"],      # 第 2 页起不印表头
                          ["4", "钢化", "15Y0(CH)GM", "2565", "5640", "1", "6#-XB12"]])]
    ml, _tables, _said = box_content.split_grids(grids, source="下单资料.pdf")
    box = from_files.Box()
    box.files.append(from_files.BoxFile(path="下单资料.pdf", fmt="pdf_scan", doc_kind="material_list", read=True,
                                        by_model=True, grids=grids))
    box.material_lists.append(ml)
    items, _problems = box_items.items_from_box(box, name="下单资料.pdf")
    got = {i.glass_no: (i.config, i.status.get("config")) for i in items}
    assert got == {"6#-XB09": ("15Y0(CH)GM钢化", "程序推"), "Z1": ("12mm钢化", "程序推"),
                   "6#-XB11": ("15Y0(CH)GM钢化", "程序推"), "6#-XB12": ("15Y0(CH)GM钢化", "程序推")}
    assert items[0].status["width"] == "扫描件"


def test_the_new_provenances_all_need_a_look():
    for status in ("扫描件", "图片", "审单", "整理"):
        assert status in service.NEEDS_LOOK


def test_a_next_page_with_one_more_trailing_column_still_takes_the_header():
    """2026-12-08 真跑信义 7 页外协单：表头抄成 10 格、明细行末尾多一格（「BT11A」）是 11 格，第 2 页起没有表头。
    原先只比表头几格，后几页接不上，328 片只读出第 1 页 43 片。核对框与报价的通用表格都比上一张最宽的那一行。"""
    from bll.check import box_content
    from bll.quote.grid_items import items_from_grids

    head = ["序号", "种类", "厚度", "宽", "高", "数量", "面积", "编号", "图号", "箱号"]
    page1 = [head, ["1", "钢化", "15", "2765", "5640", "1", "15.59", "6#-XB09", "BJG12", "T-001", "BT11A"]]
    page2 = [["23", "钢化", "15", "2065", "5530", "2", "22.84", "6#-XB20", "BJG12", "T-023", "BT11A"],
             ["24", "钢化", "15", "2065", "5530", "2", "22.84", "6#-XB20", "BJG12", "T-024", "BT11A"]]
    grids = [("抄出的表1", page1), ("抄出的表2", page2)]
    ml, _tables, _said = box_content.split_grids(grids, source="信义.pdf")
    assert [ln.glass_no for s in ml.sheets for ln in s.lines] == ["6#-XB09", "6#-XB20", "6#-XB20"]
    items, _ = items_from_grids(grids, name="信义.pdf", status="扫描件")
    assert sum(i.qty for i in items) == 5


# ---------------------------------------------------------------- 没标宽高的两个数照本厂规则摆（2026-12-08）

def test_without_the_factory_rule_two_written_numbers_stay_width_first(monkeypatch):
    from bll.quote import size_order

    monkeypatch.setattr(size_order, "written_first", lambda: "")
    items, _ = items_from_sources([], "19超白钢 1620×6810 7片")
    assert [(i.width_mm, i.height_mm) for i in items] == [(Decimal("1620"), Decimal("6810"))]


def test_the_factory_rule_puts_height_first_and_moves_the_provenance_along(monkeypatch):
    """用户「报价也按照那条规则吧」：本厂「AI 规矩」里「没标宽高的尺寸照书写先后」（锦绣前程前高后宽），报价同转合同一样摆。"""
    from bll.quote import size_order

    monkeypatch.setattr(size_order, "written_first", lambda: "height")
    items, _ = items_from_sources([], "19超白钢 1620×6810 7片\n10钢 900×900 1片")
    assert [(i.width_mm, i.height_mm) for i in items] == [(Decimal("6810"), Decimal("1620")),
                                                          (Decimal("900"), Decimal("900"))]
    assert items[0].status["width"] == items[0].status["height"]


def test_pairs_labelled_elsewhere_in_the_batch_are_left_alone(monkeypatch, tmp_path):
    """组7：手写「10402×3230=1」，同一批下料单的表上标着宽 10402、高 3230——标了的照标的，不按书写先后对调。"""
    from bll.quote import size_order

    monkeypatch.setattr(size_order, "written_first", lambda: "height")
    csv = tmp_path / "下料单.csv"
    csv.write_text("编号,玻璃宽,玻璃高,数量\nDBL-01,10402,3230,1\n", encoding="utf-8-sig")
    items, _ = items_from_sources([str(csv)], "15超白钢 10402×3230 1片\n15超白钢 1620×6810 7片")
    sizes = [(i.glass_no, i.width_mm, i.height_mm) for i in items]
    assert ("DBL-01", Decimal("10402"), Decimal("3230")) in sizes
    assert ("", Decimal("10402"), Decimal("3230")) in sizes          # 规格里那一行也不动：下料单上标过
    assert ("", Decimal("6810"), Decimal("1620")) in sizes           # 哪儿都没标的照书写先后


def test_a_handwritten_scan_follows_the_factory_rule(monkeypatch, tmp_path):
    from bll.check import from_files
    from bll.quote import size_order
    from schemas.order import MaterialLine, MaterialList, MaterialSheet

    monkeypatch.setattr(size_order, "written_first", lambda: "height")
    img = _png(tmp_path / "纸板.png")

    def fake_read_box(paths, **_k):
        box = from_files.Box()
        box.files.append(from_files.BoxFile(path=str(paths[0]), fmt="image", doc_kind="material_list", read=True,
                                            by_model=True, text="1620×6810=7块\n300×3820=4块"))
        box.material_lists.append(MaterialList(sheets=[MaterialSheet(sheet_name="抄出的", lines=[
            MaterialLine(seq=1, glass_no="", width_mm=1620, height_mm=6810, qty=7),
            MaterialLine(seq=2, glass_no="", width_mm=300, height_mm=3820, qty=4)])]))
        return box

    monkeypatch.setattr(from_files, "read_box", fake_read_box)
    items, _ = items_from_sources([str(img)])
    assert [(i.height_mm, i.width_mm, i.qty) for i in items] == [(Decimal("1620"), Decimal("6810"), 7),
                                                                 (Decimal("300"), Decimal("3820"), 4)]
    assert items[0].status["height"] == "图片"
