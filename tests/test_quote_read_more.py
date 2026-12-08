"""报价读法加强（2026-12-07 用户：「报价功能里面有大量条目读不出来……加强功能本身的读取功能」）。

锁的事：
- 料单解析器不认的表头，报价按表头认列再读一遍（`bll/quote/grid_items.py`）：「材料编号 / 规格型号 / 宽（W）/ 高（H）」、
  「玻璃编码 / 规格配置 + 厚度 / 成品宽度」（拼出来的配置、「1555+1955」挑出来的宽标「程序推」）、表头在第 6 行的信义外协单、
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


# ================================================================ 通用表格


def test_youbo_style_header_material_no_spec_model_and_lettered_width():
    rows = _grid([
        ["序号", "材料编号", "规格型号", "宽（W）", "高（H）", "数量", "面积", "加工图", "技术要求", "备注"],
        ["6", "N-BL-06", "12+12Ar+12Low-E", "1784", "5719", "1", "10.2", "副框粘接加工图三", "同封样", ""],
        ["9", "N-BL-09", "12+12Ar+12Low-E", "1864", "5719", "2", "21.3", "副框粘接加工图三", "同封样", "带飞边"],
    ])
    items, problems = grid_items.items_from_grid(rows, name="友玻.xlsx")
    assert problems == []
    assert [(i.glass_no, i.config, i.width_mm, i.height_mm, i.qty) for i in items] == [
        ("N-BL-06", "12+12Ar+12Low-E", Decimal(1784), Decimal(5719), 1),
        ("N-BL-09", "12+12Ar+12Low-E", Decimal(1864), Decimal(5719), 2)]
    assert "加工图 副框粘接加工图三" in items[0].remark and "带飞边" in items[1].remark
    assert not any(service.needs_look(i) for i in items), "每一格都照抄原件"


def test_thickness_column_joins_the_config_and_a_plus_width_takes_the_bigger_one():
    rows = _grid([
        ["序号", "玻璃编码", "规格配置", "厚度(mm)", "成品宽度(mm)", "成品高度(mm)", "数量（片）", "面积（㎡）", "加工图号", "备  注"],
        ["1", "B-XY-01", "超白玻璃", "15", "2984", "2489", "1", "7.43", "JG-BL-001", "北立面异形玻璃"],
        ["3", "B-XY-03", "超白玻璃", "15", "1555+1955", "2489", "1", "4.37", "JG-BL-003", "北立面异形玻璃"],
    ])
    items, _ = grid_items.items_from_grid(rows, name="玻璃幕墙.xlsx")
    one, three = items
    assert one.config == "15mm超白玻璃" and one.status["config"] == "程序推"
    assert three.width_mm == Decimal(1955) and three.status["width"] == "程序推"
    assert three.remark.startswith("宽 1555+1955")
    assert three.status["height"] == "原件"
    assert service.needs_look(one), "拼出来的配置要人勾"


def test_header_further_down_and_kind_column_appended():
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
    items, _ = grid_items.items_from_grid(rows, name="外协订单.xlsx")
    assert [(i.glass_no, i.config, i.qty) for i in items] == [
        ("BL-4#-C5-01", "12超白单银钢化", 1), ("BL-4#-C5-02", "12超白单银钢化", 17)]


def test_label_row_above_the_header_carries_the_config():
    rows = _grid([
        ["生产加工单", "", "", "", "", ""],
        ["产品名称：", "", "8(C)WM#2+12Er+6(C)V", "", "", ""],
        ["", "", "", "", "", ""],
        ["箱号", "", "序号", "产品规格", "标签", "片数"],
        ["J2026001A", "", "0005", "1018*2384", "DT-21", "1"],
        ["", "", "0006", "1019*2384", "DT-1", "1"],
        ["批准人：", "", "", "", "校对人：", ""],
    ])
    items, _ = grid_items.items_from_grid(rows, name="生产加工单.xls")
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
    items, _ = grid_items.items_from_grid(rows, name="订货明细.xls")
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
    assert grid_items.items_from_grid(price_list, name="报价.xlsx") == ([], [])
    footer = _grid([
        ["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡"],
        ["4米以内具体尺寸见明细", "", "", "0", "0"],
        ["付款方式", "", "60000", "", ""],
        ["其中增值税金额：", "", "0", "", ""],
    ])
    assert grid_items.items_from_grid(footer, name="合同.xls")[0] == []


def test_merged_config_cells_carry_down_marked_guessed():
    rows = _grid([
        ["编号", "玻璃配置", "宽", "高", "数量"],
        ["A1", "6+12A+6", "1000", "2000", "1"],
        ["A2", "", "1100", "2000", "1"],
        ["A3", "8钢", "900", "900", "2"],
    ])
    items, _ = grid_items.items_from_grid(rows, name="尺寸表.pdf")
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


def test_the_new_provenances_all_need_a_look():
    for status in ("扫描件", "图片", "审单", "整理"):
        assert status in service.NEEDS_LOOK
