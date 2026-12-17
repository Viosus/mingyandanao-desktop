# -*- coding: utf-8 -*-
"""好几张工作表的 Excel 单据读全（2026-12-07 用户第 10 条：「多页表格读不出」，旗滨那份就出了问题）。

钉的是：
- 照「单据格式」读（`bll/parsers/format_sheet.py`）：一张工作表一张加工单的工作簿每一张都读；最后一张「汇总」是同一批货，
  只算一份，可它逐行写着的单价、总价补进前面那几行；落款行（「批准人：」落在编号那一列）不是一片玻璃；
  没有表头的工作表接着上一张的表头读；
- 客户料单（`xls_material`）跨了两张工作表、第二张没有表头的接着读；合计写在第二张上时管两张，对得上不提醒、对不上点名两张；
- 合同（`contract_diff.read_contract`，录进 ERP 与规则学习读的就是它）每一张写着逐片尺寸的工作表都算，
  同一批货的另一张（合同那张逐片列了、明细又列一遍）不重复算；附加计费哪一张上写的都收；
- 整理页 Excel 源「直接摆表」：表头逐格一样的几张接成一张；
- 随程序发的旗滨那一页读法写得对；
- 真样本（`docs/大公司/`、`samples/`、`docs/比对组/`，不进 git，没有就跳过）：每条路读出几行几片钉住——人核过的数。
零联网、零模型。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.every_row import every_row

ROOT = Path(__file__).resolve().parents[1]


def _shipped_formats():
    from bll.knowledge import doc_formats, pagefile, sources

    path = next(p for p, _src in sources.knowledge_files() if p.name == "prompt_knowledge_formats.md")
    pages, bad = pagefile.parse(path.read_text(encoding="utf-8-sig"), source="shipped", file_label="formats")
    assert not bad
    return {f.title: f for f in doc_formats.from_pages(pages)}


def _qibin_like(tmp_path: Path, *, with_summary: bool = True) -> Path:
    """两张加工单 + 一张汇总，样子照着旗滨那份（字是编的）。"""
    from openpyxl import Workbook

    wb = Workbook()
    first = True
    orders = {"M1": ("10(C)G+12A+10(C)G", [("X1", "0001", "1200*2400", "A-1", 1, "T-1"),
                                            ("", "0002", "1200*2400", "A-2", 2, "T-1")]),
              "M2": ("8(C)W+12Er(国结)+8(C)W-Y》12.0", [("X2", "0001", "800*1500", "B-1", 1, "T-2")])}
    for name, (config, rows) in orders.items():
        ws = wb.active if first else wb.create_sheet()
        first = False
        ws.title = name
        ws.append(["生产加工单"])
        ws.append(["订单编号：", "", name, "", "", "", "", "测试旗滨节能玻璃有限公司"])
        ws.append(["项目名称：", "", "某某项目", "", "", "", "", "交货日期：", "2027-01-02"])
        ws.append(["产品名称：", "", config])
        ws.append(["箱号", "序号", "产品规格", "标签", "片数", "图号", "说明"])
        for box, seq, size, no, qty, drawing in rows:
            ws.append([box, seq, size, no, qty, drawing, ""])
        ws.append(["制单人：", "某某", "", "批准人：", "", "", ""])     # 落款：「批准人：」正好落在「标签」那一列
    if with_summary:
        ws = wb.create_sheet("汇总")
        ws.append(["单号", "产品名称", "箱号", "序号", "宽度", "高度", "面积", "标签", "片数", "图号", "说明", "单价", "总价"])
        ws.append(["M1", "10(C)G+12A+10(C)G", "X1", "0001", 1200, 2400, 2.88, "A-1", 1, "T-1", "", 450, 1296])
        ws.append(["M1", "10(C)G+12A+10(C)G", "", "0002", 1200, 2400, 5.76, "A-2", 2, "T-1", "", 450, 2592])
        ws.append(["M2", "8(C)W+12Er(国结)+8(C)W-Y》12.0", "X2", "0001", 800, 1500, 1.2, "B-1", 1, "T-2", "", 600, 720])
    path = tmp_path / "旗滨样子.xlsx"
    wb.save(path)
    return path


# ---------------------------------------------------------------- 照单据格式读

def test_every_order_sheet_is_read_and_the_summary_fills_in_the_prices(tmp_path) -> None:
    from bll.parsers import format_sheet

    fmt = _shipped_formats()["旗滨：生产加工单"]
    got = format_sheet.read_file(_qibin_like(tmp_path), formats=[fmt])
    assert [b.sheet for b in got.blocks] == ["M1", "M2"], "汇总是同一批货，只算一份"
    assert [(ln.glass_no, ln.width_mm, ln.height_mm, ln.qty) for ln in got.lines] == \
        [("A-1", 1200.0, 2400.0, 1), ("A-2", 1200.0, 2400.0, 2), ("B-1", 800.0, 1500.0, 1)]
    assert [(ln.unit_price, ln.amount) for ln in got.lines] == [(450.0, 1296.0), (450.0, 2592.0), (600.0, 720.0)]
    assert [ln.product_config for ln in got.lines] == ["10(C)G+12A+10(C)G"] * 2 + ["8(C)W+12Er(国结)+8(C)W-Y》12.0"]
    assert all("批准人" not in ln.glass_no for ln in got.lines), "落款行不是一片玻璃"
    assert got.first("project") == "某某项目" and got.first("delivery_date") == "2027-01-02"
    assert got.notes == ["「汇总」和前面的工作表是同一批货，只算一份。"]


def test_without_a_summary_the_order_sheets_read_unpriced(tmp_path) -> None:
    from bll.parsers import format_sheet

    fmt = _shipped_formats()["旗滨：生产加工单"]
    got = format_sheet.read_file(_qibin_like(tmp_path, with_summary=False), formats=[fmt])
    assert len(got.lines) == 3 and all(ln.unit_price is None for ln in got.lines)
    assert got.notes == []


def test_the_material_parser_takes_the_rows_and_says_it_is_priced(tmp_path, monkeypatch) -> None:
    from bll.knowledge import doc_formats
    from tests import probes_column_map

    fmt = _shipped_formats()["旗滨：生产加工单"]
    monkeypatch.setattr(doc_formats, "load", lambda: [fmt])
    ml = probes_column_map.read(str(_qibin_like(tmp_path)))
    assert [s.sheet_name for s in ml.sheets] == ["M1", "M2"]
    assert sum(len(s.lines) for s in ml.sheets) == 3 and ml.has_price
    assert ml.project_name == "某某项目"


def test_a_sheet_without_a_header_goes_on_with_the_sheet_before(tmp_path) -> None:
    from openpyxl import Workbook

    from bll.parsers import format_sheet

    wb = Workbook()
    ws = wb.active
    ws.title = "第一页"
    ws.append(["生产加工单"])
    ws.append(["订单编号：", "", "M9", "", "", "", "", "测试旗滨节能玻璃有限公司"])
    ws.append(["产品名称：", "", "6(C)G"])
    ws.append(["箱号", "序号", "产品规格", "标签", "片数", "图号", "说明"])
    ws.append(["X1", "0001", "1000*2000", "C-1", 1, "", ""])
    nxt = wb.create_sheet("第二页")
    nxt.append(["", "0002", "1100*2100", "C-2", 1, "", ""])         # 没有表头：接着上一页的表读
    nxt.append(["", "0003", "1200*2200", "C-3", 3, "", ""])
    other = wb.create_sheet("别的")
    other.append(["随便", "写", "一点"])                              # 读不出一行写全宽高的：不算
    path = tmp_path / "跨页.xlsx"
    wb.save(path)
    fmt = _shipped_formats()["旗滨：生产加工单"]
    got = format_sheet.read_file(path, formats=[fmt])
    assert [ln.glass_no for ln in got.lines] == ["C-1", "C-2", "C-3"]
    assert [b.sheet for b in got.blocks] == ["第一页", "第二页"]
    assert got.blocks[1].lines[0].product_config == "6(C)G", "接着读的那一页照旧归上一页那张加工单的产品"


def test_the_shipped_qibin_page_reads_cleanly() -> None:
    from bll.knowledge import doc_formats

    fmt = _shipped_formats()["旗滨：生产加工单"]
    assert fmt.reads_rows and fmt.of("unit_price") == ("单价",) and fmt.of("amount") == ("总价",)
    assert fmt.matches(doc_formats.fold("天津旗滨节能玻璃有限公司 生产加工单"))
    assert not fmt.matches(doc_formats.fold("天津南玻节能玻璃有限公司 生产加工单"))


# ---------------------------------------------------------------- 客户料单跨了两张工作表

def _customer_list(tmp_path: Path, total: float) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "1-玻璃单"
    ws.append(["项目名称：某某项目"])
    ws.append(["序号", "玻璃编号", "玻璃配置", "宽度(mm)", "高度(mm)", "数量", "总面积"])
    ws.append([1, "BL-1", "6+12A+6", 1000, 2000, 1, 2.0])
    ws.append([2, "BL-2", "6+12A+6", 1000, 1500, 2, 3.0])
    ws2 = wb.create_sheet("2")
    ws2.append([3, "BL-3", "6+12A+6", 500, 1000, 2, 1.0])            # 没有表头，接着上一张写
    ws2.append(["合计", "", "", "", "", 5, total])
    path = tmp_path / "料单跨页.xlsx"
    wb.save(path)
    return path


def test_a_customer_list_carried_onto_a_second_sheet_is_read_in_full(tmp_path) -> None:
    """客户料单经 `column_map`（2026-12-15）：第二张没有表头、接着上一张写的，照上一张的列读、并进那一张；
    合计写在第二张上、管的是两张——对得上就过自检。"""
    from bll.formats import column_map
    from tests.probes_column_map import answer

    got = column_map.read_material(_customer_list(tmp_path, 6.0), ask=answer)
    assert [(s.sheet_name, [ln.glass_no for ln in s.lines]) for s in got.ml.sheets] == \
        [("1-玻璃单", ["BL-1", "BL-2", "BL-3"])]
    assert got.ok, got.problem


def test_a_total_on_the_second_sheet_that_does_not_add_up_names_both_sheets(tmp_path) -> None:
    from bll.formats import column_map
    from tests.probes_column_map import answer

    got = column_map.read_material(_customer_list(tmp_path, 9.0), ask=answer, ask_rows=answer)
    # 第三笔：每一行都读全了、只是合计对不上——那是原件的事，照实写进 warnings，读法照样算过了
    assert got.ok and got.problem == ""
    assert any(w.startswith("「1-玻璃单」逐行面积 6 对不上合计 9") for w in got.ml.warnings)


# ---------------------------------------------------------------- 合同的每一张工作表

def _contract_book(tmp_path: Path, *, repeat: bool) -> Path:
    """厂里逐片表体样子的两张工作表（`piece_table` 认的：编号 | 高度 | 宽度 | 数量 | 面积 | 单价 | 金额）。"""
    from openpyxl import Workbook

    head = ["编号", "高度(mm)", "宽度(mm)", "数量", "面积", "单价", "金额"]
    wb = Workbook()
    ws = wb.active
    ws.title = "第一张"
    ws.append(["加工承揽合同"])
    ws.append(head)
    ws.append(["产品名称：6mm超白钢化"])
    ws.append(["A-1", 2000, 1000, 1, 2.0, 100, 200])
    ws.append(["A-2", 1500, 1000, 1, 1.5, 100, 150])
    ws.append(["合计", "", "", 2, 3.5, "", 350])
    ws2 = wb.create_sheet("第二张")
    ws2.append(head)
    ws2.append(["产品名称：8mm超白钢化"])
    rows = [("A-1", 2000, 1000, 1, 2.0, 100, 200), ("A-2", 1500, 1000, 1, 1.5, 100, 150)] if repeat else \
        [("B-1", 1200, 800, 2, 1.92, 120, 230.4)]
    for r in rows:
        ws2.append(list(r))
    ws2.append(["调弧共计2个", "", "", "", "", "200元/个", 400])      # 附加计费照厂里合同的样子排在合计上面
    ws2.append(["粘附框共计20米", "", "", "", "", "", ""])             # 没写价的那种：只有按格子读那一道认得出
    ws2.append(["合计", "", "", sum(r[3] for r in rows), round(sum(r[4] for r in rows), 2), "",
                round(sum(r[6] for r in rows), 2)])
    path = tmp_path / ("合同重复.xlsx" if repeat else "合同两张.xlsx")
    wb.save(path)
    return path


def test_the_contract_reader_takes_every_sheet_with_pieces(tmp_path) -> None:
    from bll.rules import contract_diff

    doc = contract_diff.read_contract(_contract_book(tmp_path, repeat=False))
    assert [(p.glass_no, p.qty) for p in doc.pieces] == [("A-1", 1), ("A-2", 1), ("B-1", 2)]
    assert doc.totals["合计数量"] == 4 and doc.totals["合计面积"] == pytest.approx(5.42)
    names = [e["name"] for e in doc.extras]
    assert "调弧共计2个" in names, "附加计费写在第二张上也收"
    # 没写价的那一行只有对照那一读收（`diff_files` 收全附加计费）；录进 ERP 照 11-24 缺省读法不收（2026-12-16 第四笔 B3：原先
    # 靠 `contract_diff._extras_from_cells` 按格子补读，那一道删了）
    names = [e["name"] for e in contract_diff.read_contract(_contract_book(tmp_path, repeat=False), all_fees=True).extras]
    assert "调弧共计2个" in names and "粘附框共计20米" in names


def test_a_sheet_that_only_repeats_the_pieces_is_not_counted_twice(tmp_path) -> None:
    from bll.rules import contract_diff

    doc = contract_diff.read_contract(_contract_book(tmp_path, repeat=True))
    assert [p.glass_no for p in doc.pieces] == ["A-1", "A-2"]


# ---------------------------------------------------------------- 整理页「直接摆表」

def test_sheets_with_the_same_header_are_laid_out_as_one_table() -> None:
    from bll.formats import ai_convert
    from bll.formats.content import Content

    head = ["编号", "宽", "高"]
    c = Content(kind="sheet", ok=True, grids=[("一", [head, ["A-1", "1", "2"]]), ("二", [head, ["A-2", "3", "4"]]),
                                              ("三", [["别的表"], ["x"]])])
    got = ai_convert.to_table(c)
    assert got.headers == head and got.rows == [["A-1", "1", "2"], ["A-2", "3", "4"]]
    assert got.note == "工作表「一」「二」；另有 1 张工作表没有一起摆"


def test_join_sheets_only_joins_identical_headers() -> None:
    from bll.check.table_read import join_sheets

    a = [["编号", "宽", ""], ["1", "2", ""]]
    b = [["编号", "宽"], ["3", "4"]]                 # 末尾空格不算不一样
    c = [["编号", "高"], ["5", "6"]]
    got = join_sheets([("a", a), ("b", b), ("c", c)])
    assert [(names, len(grid)) for names, grid in got] == [(["a", "b"], 3), (["c"], 2)]


# ---------------------------------------------------------------- 真样本（人核过的数）

_REAL = [
    # (文件, 料单读法 [工作表数, 行数, 片数, 有没有价, 带价的行数], 合同读法 [行数, 片数])
    ("docs/大公司/旗滨/烟台洲际酒店xls(1)(1).xls", [16, 93, 95, True, 93], None),
    ("samples/26.8.13山东冠鲁歇甲城料单带单价.xls", None, [75, 194]),
    ("samples/T6-01 玻璃提料单-0804/T6-01 玻璃提料单-0804/T6-01 玻璃提料单-分单-0804.xls", None, [75, 194]),
]


@every_row("name,material,contract", _REAL, ids=[r[0].rsplit("/", 1)[-1] for r in _REAL])
def test_real_workbooks_read_in_full(name, material, contract) -> None:
    from bll.knowledge import doc_formats
    from bll.rules import contract_diff
    from tests import probes_column_map

    path = ROOT / name
    if not path.exists():
        pytest.skip("真样本不在这台电脑上（不进 git）")
    doc_formats.clear_cache()
    if material is not None:
        ml = probes_column_map.read(str(path))
        lines = [ln for s in ml.sheets for ln in s.lines]
        assert [len(ml.sheets), len(lines), sum(ln.qty or 0 for ln in lines), ml.has_price,
                sum(1 for ln in lines if ln.unit_price is not None)] == material
    if contract is not None:
        doc = contract_diff.read_contract(path)
        assert [len(doc.pieces), sum(int(p.qty or 0) for p in doc.pieces)] == contract
