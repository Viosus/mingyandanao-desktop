"""客户 Excel 的表头交给模型认、程序照它读，同一种表头只问一次（`bll/formats/column_map`，2026-12-15）。

用户 2026-12-15：「宽和高的这些表头现在是为什么不让模型读？这些东西模型一定是读的明白语义的，就不用管词语对应了」。
起因是助手真跑时一份表头写「宽(mm)」「高(mm)」的下单表，导入按词表读、宽高全空照样入库。用户拍板：先换解析入库与整理；
同一种表头对过一次记下来只问一次。这里钉解析入库那一头与记性；整理那一头在 `tests/test_sheet_facts_selfcheck.py`。
第二笔（同日，用户「继续」）：核对框、合同逐片、备注回填、报价、整理页料单表也走它，`xls_material` 的客户词表删了——钉在文件后半。
第三笔（同日，用户「能让模型判的，就让模型判…只是算数方面要程序」，答「没见过的也问」）：厂里自己开的订单与合同也问模型认表头
（固定版式只剩知识库里的单据格式），合同逐片、按订单文件夹报价碰上没记过的表头也问一次；不是一片玻璃的那几行问模型认
（`table_rows`，钉在 `tests/test_table_rows.py`）。
测试里模型的回答是 `tests/probes_column_map` 那个替身（conftest 缺省换上），要别的回答的用例自己打桩。数据全是现造的。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import openpyxl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bll.formats import column_map  # noqa: E402
from tests import probes_column_map  # noqa: E402

_HEAD = ["序号", "玻璃编号", "玻璃配置", "宽(mm)", "高(mm)", "数量", "面积(㎡)"]


def _book(path: Path, sheets: dict) -> Path:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(list(row))
    wb.save(path)
    return path


def _order(path: Path, rows=((1, "C1", "6+12A+6", 1200, 1500, 2, 3.6), (2, "C2", "6+12A+6", 900, 1500, 1, 1.35)),
           total=(3, 4.95)) -> Path:
    body = [["东湖示例幕墙 下单表"], ["项目名称：东湖示例幕墙"], _HEAD, *rows]
    if total is not None:
        body.append(["合计", "", "", "", "", total[0], total[1]])
    return _book(path, {"下单": body})


class _Counting:
    """数模型被问了几次；回答照替身。`tables`：认表那一问（哪一列是什么）；认行那一问（`table_rows`）每份问一次，不在这里数。"""

    def __init__(self, answer=probes_column_map.answer):
        self.prompts: list[str] = []
        self.answer = answer

    def __call__(self, prompt: str) -> dict:
        self.prompts.append(prompt)
        return self.answer(prompt)

    @property
    def tables(self) -> list[str]:
        return [p for p in self.prompts if "不是一片玻璃" not in p]      # 认行那一问的说法（同替身怎么分两问）


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def _lines(conn) -> list[tuple]:
    return [tuple(r) for r in conn.execute(
        "SELECT glass_no, width_mm, height_mm, qty FROM material_lines ORDER BY id").fetchall()]


def _memory(conn) -> list[dict]:
    return [json.loads(r["values_json"]) for r in conn.execute(
        "SELECT values_json FROM form_drafts WHERE form_key LIKE ?", (column_map.FORM_PREFIX + "%",)).fetchall()]


# ---------------------------------------------------------------- 解析入库

def test_import_reads_a_header_the_word_table_missed(tmp_path, conn, monkeypatch):
    from bll.parsers.xls_material import read_by_formats
    from bll.sources.importer import import_file

    p = _order(tmp_path / "下单表.xlsx")
    assert not read_by_formats(p).sheets      # 前提：料单解析器只读单据格式，别的表整份交给 column_map（第三笔）
    asked = _Counting()
    monkeypatch.setattr(column_map, "ask_model", asked)
    res = import_file(conn, p)
    assert res.parsed and len(asked.tables) == 1 and "宽(mm)" in asked.tables[0]
    assert _lines(conn) == [("C1", 1200, 1500, 2), ("C2", 900, 1500, 1)]


def test_the_same_header_is_asked_once(tmp_path, conn, monkeypatch):
    from bll.sources.importer import import_file

    asked = _Counting()
    monkeypatch.setattr(column_map, "ask_model", asked)
    assert import_file(conn, _order(tmp_path / "第一批.xlsx")).parsed
    second = _order(tmp_path / "第二批.xlsx", rows=((1, "D1", "8+12A+8", 1000, 2000, 3, 6.0),), total=(3, 6.0))
    assert import_file(conn, second).parsed
    assert len(asked.tables) == 1                            # 第二份照记下的读
    remembered = _memory(conn)
    assert len(remembered) == 1 and remembered[0]["columns"]["width_mm"] == "宽(mm)"
    assert ("D1", 1000, 2000, 3) in _lines(conn)


def test_a_remembered_header_that_no_longer_reads_is_asked_again(tmp_path, conn, monkeypatch):
    """记错了的（宽记成了数量那一列）：照它读过不了自检，再问一次，问来的过了就改掉那一行。"""
    p = _order(tmp_path / "下单表.xlsx")
    grids = column_map._grids(p)
    column_map._remember(conn, [(column_map._key_rows(grids[0][1], 2, 1),
                                 {"glass_no": "玻璃编号", "width_mm": "数量", "height_mm": "高(mm)", "qty": "数量"},
                                 "下单")])
    asked = _Counting()
    got = column_map.read_material(p, ask=asked, conn=conn)
    assert got.ok and got.asked and len(asked.prompts) == 1
    assert [m["columns"]["width_mm"] for m in _memory(conn)] == ["宽(mm)"]


def test_without_the_model_the_import_says_so_and_keeps_the_file(tmp_path, conn, monkeypatch):
    from bll.sources.importer import import_file

    def unready(_prompt):
        raise column_map.AskFailed("模型是演示模式")

    monkeypatch.setattr(column_map, "ask_model", unready)
    res = import_file(conn, _order(tmp_path / "下单表.xlsx"))
    assert res.ok and res.file_id is not None and not res.parsed
    assert "模型是演示模式" in res.message and "已只登记档案" in res.message
    assert _lines(conn) == [] and _memory(conn) == []


def test_a_customer_blank_is_imported_with_what_did_not_pass(tmp_path, conn):
    """客户自己空着一格数量：读出来的照样入库，没过自检的那一句跟着回执走（不记表头）。"""
    from bll.sources.importer import import_file

    p = _order(tmp_path / "下单表.xlsx", rows=((1, "C1", "6+12A+6", 1200, 1500, 2, 3.6),
                                               (2, "C2", "6+12A+6", 900, 1500, "", "")), total=None)
    res = import_file(conn, p)
    assert res.parsed and "第 2 行没读出数量" in res.message
    assert _lines(conn) == [("C1", 1200, 1500, 2), ("C2", 900, 1500, None)]
    assert _memory(conn) == []


# ---------------------------------------------------------------- 照列读的那几样

def test_a_sheet_without_its_own_header_continues_the_one_before(tmp_path, conn):
    """2026-12-07 用户第 10 条：一张表接着几张工作表写，合计写在最后一张上管整串。"""
    p = _book(tmp_path / "两张.xlsx", {
        "一": [_HEAD, (1, "A1", "6+12A+6", 1200, 1500, 1, 1.8), (2, "A2", "6+12A+6", 1200, 1500, 1, 1.8)],
        "二": [(3, "A3", "6+12A+6", 1000, 1500, 2, 3.0), ("合计", "", "", "", "", 4, 6.6)],
    })
    got = column_map.read_material(p, conn=conn)
    assert got.ok, got.problem or got.why
    [sheet] = got.ml.sheets
    assert [ln.glass_no for ln in sheet.lines] == ["A1", "A2", "A3"] and sheet.total_qty == 4


def test_identical_sheets_are_read_once(tmp_path, conn):
    rows = [_HEAD, (1, "A1", "6+12A+6", 1200, 1500, 1, 1.8)]
    got = column_map.read_material(_book(tmp_path / "两份.xlsx", {"带价": rows, "下车间": rows}), conn=conn)
    assert got.ok and len(got.ml.sheets) == 1


def test_an_area_column_is_settled_by_arithmetic(tmp_path, conn):
    """只写「面积」：宽 × 高对得上的是单片面积，不当这一行的合计（不然乘上数量就多算了）。"""
    p = _book(tmp_path / "面积.xlsx", {"S": [["编号", "宽", "高", "数量", "面积"],
                                             ("A1", 1000, 2000, 2, 2.0), ("A2", 1000, 1500, 3, 1.5),
                                             ("合计", "", "", 5, "")]})
    got = column_map.read_material(p, conn=conn)
    assert got.ok, got.problem or got.why
    assert [(ln.piece_area_m2, ln.total_area_m2) for ln in got.ml.sheets[0].lines] == [(2.0, None), (1.5, None)]


def test_a_contract_price_table_is_not_a_piece_list(tmp_path, conn):
    p = _book(tmp_path / "价表.xlsx", {"S": [["产品名称", "尺寸档", "面积", "单价", "金额"],
                                             ("6+12A+6", "3米以内", 10, 200, 2000)]})
    got = column_map.read_material(p, conn=conn)
    assert got.ml is None and got.why and not got.unasked


ORDER_SHEET = Path(__file__).resolve().parents[1] / "samples" / "26.8.17廊坊顺捷.xls"     # 厂里自己开的订单


@pytest.mark.skipif(not ORDER_SHEET.is_file(), reason="本机无廊坊顺捷订单样例")
def test_the_factory_own_order_is_asked_once_and_remembered(conn):
    """厂里自己开的订单不再有一套固定的列位读法（第三笔）：认表头问一次、记下来，下一份同一种表头照记下的读。"""
    asked = _Counting()
    got = column_map.read_material(ORDER_SHEET, ask=asked, conn=conn)
    assert got.ok and got.asked and not got.fixed and len(asked.tables) == 1
    assert sum(len(s.lines) for s in got.ml.sheets) > 0
    again = column_map.read_material(ORDER_SHEET, ask=_Counting(), conn=conn)
    assert again.ok and again.recalled


# ---------------------------------------------------------------- 第二笔：核对框、合同逐片、备注回填、报价、整理页料单表

def test_the_fixed_layout_parser_no_longer_reads_a_customer_list(tmp_path):
    """词表删了：像客户料单（「序号」+「玻璃编号」）的表，料单解析器（只剩单据格式）整份交回空的，交给 column_map 认。"""
    from bll.parsers.xls_material import read_by_formats

    head = ["序号", "玻璃编号", "玻璃配置", "宽度W", "高度H", "数量", "单件面积", "总面积"]
    p = _book(tmp_path / "料单.xlsx", {"1": [["采购订单(玻璃)"], head, [1, "A-01", "8超白", 1000, 2000, 2, 2.0, 4.0]]})
    assert read_by_formats(p).sheets == []
    assert probes_column_map.read(p).sheets[0].lines[0].glass_no == "A-01"


def test_without_model_only_the_remembered_headers_are_read(tmp_path, conn):
    """按订单文件夹报价、合同逐片那几处不问模型：没记过的照实说没读成，记过的照读。"""
    asked = _Counting()
    p = _order(tmp_path / "下单表.xlsx")
    with column_map.without_model():
        got = column_map.read_material(p, ask=asked, conn=conn)
    assert got.ml is None and got.unasked and asked.prompts == [] and got.told == ""
    assert column_map.read_material(p, ask=asked, conn=conn, model=False).ml is None
    assert column_map.read_material(p, ask=asked, conn=conn).ok and len(asked.prompts) == 1      # 记下了
    with column_map.without_model():
        again = column_map.read_material(p, ask=asked, conn=conn)
    assert again.ok and again.recalled and len(asked.prompts) == 1


def test_a_total_that_does_not_add_up_is_said_not_refused(tmp_path, conn):
    """每一行宽高数量都读出来了、只是合计对不上：那是原件的事（进 warnings），读法照样算过了、照样记下——不然再问一次，
    问来的少认一列面积反倒「过了自检」（整理页料单表那张 8.90 的订单，第三笔起厂里的订单也问模型认表头）。"""
    from tests.test_piece_table import _order_sheet

    path = _order_sheet(tmp_path / "订单.xlsx")
    wb = openpyxl.load_workbook(path)
    wb.active.cell(row=6, column=6).value = 8.90
    wb.save(path)
    asked = _Counting()
    got = column_map.read_material(path, ask=asked, conn=conn)
    assert got.ok and got.asked and len(asked.tables) == 1
    assert got.ml.sheets[0].lines[0].total_area_m2 == 8.90
    assert any("对不上" in w for w in got.ml.warnings)
    assert len(_memory(conn)) == 1


def test_a_reading_without_one_whole_row_is_not_a_material_list(tmp_path, conn):
    """照列读出来一行宽高数量都不全（宽 1、高 2 这种小表）：不交读出来的东西，核对框退回普通表格比。"""
    head = ["编号", "宽", "高", "数量"]
    p = _book(tmp_path / "两张.xlsx", {"甲": [head, ["A1", 1, 2, 3]], "乙": [head, ["B1", 4, 5, 6]]})
    got = column_map.read_material(p, conn=conn)
    assert got.ml is None and not got.ok
    assert _memory(conn) == []


def test_the_check_box_reads_a_customer_header_and_retries_when_the_model_was_not_reached(tmp_path, monkeypatch):
    from bll.check import from_files

    p = _order(tmp_path / "下单表.xlsx")
    box = from_files.read_box([str(p)], label="核对框 1")
    assert [(ln.glass_no, ln.width_mm) for ml in box.material_lists for s in ml.sheets for ln in s.lines] == \
        [("C1", 1200), ("C2", 900)]

    def unready(_prompt):
        raise column_map.AskFailed("模型是演示模式")

    monkeypatch.setattr(column_map, "ask_model", unready)
    head = ["序号", "玻璃编号", "玻璃配置", "宽 mm", "高 mm", "数量", "面积"]      # 没记过的另一种表头
    other = _book(tmp_path / "另一张.xlsx", {"下单": [head, [1, "E1", "6", 1000, 1000, 1, 1.0]]})
    box = from_files.read_box([str(other)], label="核对框 2")
    assert not box.material_lists and box.files[-1].retry, "没问成模型的那份读取备忘不记，下一次重读"
    assert "模型" not in box.files[-1].note and "AI" not in box.files[-1].note


def test_the_quote_folder_path_asks_an_unseen_header_once(tmp_path, monkeypatch):
    """按订单文件夹报价（`allow_model=False`，扫描件抄字照旧不叫模型）：没记过的表头也问一次模型认（第三笔，用户「没见过的也问」），
    同一份提示词这个进程里不问第二次。"""
    from bll.quote.inputs import items_from_sources

    asked = _Counting()
    monkeypatch.setattr(column_map, "ask_model", asked)
    p = _order(tmp_path / "下单表.xlsx")
    items, _said = items_from_sources([str(p)], allow_model=False)
    assert len(asked.tables) == 1 and [i.glass_no for i in items] == ["C1", "C2"]
    items, _said = items_from_sources([str(p)])
    assert len(asked.tables) == 1 and [i.glass_no for i in items] == ["C1", "C2"]


def test_contract_pieces_ask_an_unseen_header_once(tmp_path, conn, monkeypatch):
    """合同表体的逐片明细：没记过的表头也问一次模型（第三笔，用户「没见过的也问」）；记下了，下一份同一种表头不再问。"""
    from bll.sources.importer import save_contract_pieces

    asked = _Counting()
    monkeypatch.setattr(column_map, "ask_model", asked)
    assert save_contract_pieces(conn, _order(tmp_path / "合同.xlsx"), "xlsx", None, None) == 2
    assert len(asked.tables) == 1
    second = _order(tmp_path / "合同二.xlsx", rows=((1, "D1", "8+12A+8", 1000, 2000, 3, 6.0),), total=(3, 6.0))
    assert save_contract_pieces(conn, second, "xlsx", None, None) == 1
    assert len(asked.tables) == 1


def test_the_format_page_drops_a_read_that_finished_after_the_file_changed(tmp_path, monkeypatch):
    """整理页读 Excel 料单表挪到后台（会问模型）：读完时框里已经换了文件，就不摆那一份。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from activity import upload_tasks
    from tests.test_format_sheet_input import _page

    page, _db = _page(monkeypatch, tmp_path)
    parked: list = []

    def park(_page, job, *, label, on_done, **_kw):
        parked.append((job, on_done))

    monkeypatch.setattr(upload_tasks, "run_task", park)
    p = _order(tmp_path / "下单表.xlsx")
    assert page._read_sheet_path(str(p), "下单表.xlsx") == ""            # noqa: SLF001 - 在后台读，当场不说
    page._source_path = str(tmp_path / "别的.xlsx")                       # noqa: SLF001 - 读的时候换了文件
    from bll.store import db

    c = db.connect()
    try:
        job, on_done = parked[-1]
        on_done(*job(c, lambda *_a: None))
    finally:
        c.close()
    assert page._table_data is None                                       # noqa: SLF001


# ---------------------------------------------------------------- 不是 Excel 的表（`read_grids`，2026-12-16 第四笔 B0）

def _pdf_pages(first: str = "C1"):
    """按版面划出来的 PDF 表：第 1 页有表头，第 2 页接着列、没表头，合计在第 2 页；另有一张签字的小表。"""
    p1 = [["东湖示例幕墙 下单表"], _HEAD, ["1", first, "6+12A+6", "1200", "1500", "2", "3.6"],
          ["2", "C2", "6+12A+6", "900", "1500", "1", "1.35"]]
    p2 = [["3", "C3", "6+12A+6", "1000", "1600", "1", "1.6"], ["合计", "", "", "", "", "4", "6.55"]]
    return [("第1页表1", p1), ("第2页表1", p2), ("第2页表2", [["签字", "日期"], ["张三", "2026-12-16"]])]


def test_grids_from_a_pdf_are_read_like_a_sheet_and_the_header_is_remembered(conn, monkeypatch):
    asked = _Counting()
    monkeypatch.setattr(column_map, "ask_model", asked)
    got = column_map.read_grids("D:/资料/下单表.pdf", _pdf_pages(), conn=conn)
    assert got.ok, got.problem or got.why
    assert [(ln.glass_no, ln.width_mm, ln.height_mm, ln.qty) for s in got.ml.sheets for ln in s.lines] == [
        ("C1", 1200, 1500, 2), ("C2", 900, 1500, 1), ("C3", 1000, 1600, 1)]
    assert got.sheets == ["第1页表1", "第2页表1"], "签字那张不是逐片，留给调用方当普通表格"
    assert got.ml.source_file == "下单表.pdf"
    assert len(asked.tables) == 1 and "【工作表 第1页表1】" in asked.tables[0]
    again = column_map.read_grids("D:/资料/第二份.pdf", _pdf_pages(first="D1")[:2], conn=conn)
    assert again.ok and again.recalled and len(asked.tables) == 1, "同一种表头的第二份照记下的读，续表不算没见过"
    column_map.read_grids("D:/资料/第三份.pdf", _pdf_pages(first="E1"), conn=conn)
    assert len(asked.tables) == 2, "签字那张没见过：照「没见过的也问」再问一次"


def test_grids_whose_columns_the_caller_knows_are_not_asked_which_column(monkeypatch):
    asked = _Counting()
    monkeypatch.setattr(column_map, "ask_model", asked)
    maps = [{"sheet": "第1页表1", "header_row": 2,
             "columns": {"glass_no": "玻璃编号", "width_mm": "宽(mm)", "height_mm": "高(mm)", "qty": "数量"}}]
    got = column_map.read_grids("下单表.pdf", _pdf_pages()[:2], maps=maps)
    assert got.ok and not asked.tables, asked.tables
    assert [ln.glass_no for s in got.ml.sheets for ln in s.lines] == ["C1", "C2", "C3"]


def test_merged_cells_of_a_grid_come_from_the_caller():
    grid = [_HEAD, ["1", "C1", "6+12A+6", "1200", "1500", "2", "3.6"], ["2", "C2", "", "900", "1500", "1", "1.35"]]
    got = column_map.read_grids("表.docx", [("表格1", grid)], merged={"表格1": [(1, 3, 2, 3)]})
    assert [ln.product_config for s in got.ml.sheets for ln in s.lines] == ["6+12A+6", "6+12A+6"]


def test_grids_without_the_model_say_they_were_not_asked():
    with column_map.without_model():
        got = column_map.read_grids("下单表.pdf", _pdf_pages())
    assert got.ml is None and got.unasked
