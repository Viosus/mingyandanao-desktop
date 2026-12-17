"""表格里「哪一行是什么、哪一格是什么」交给模型认、程序照它取数（`bll/formats/table_rows`，2026-12-15 第三笔）。

用户 2026-12-15：「其实能让模型判的，就让模型判，语义理解的部分模型绝对比程序优秀，只是算数方面要程序。」
这里钉的是**程序照做的那一半**：模型说了这一行是什么、哪一格是什么，程序怎么读、怎么核、核不上怎么办、问不成怎么办。
所以每条用例自己写模型的回答（认表一份、认行一份），不用 `tests/probes_column_map` 那个按字粗认的替身——
哪种行算附加计费、哪种算分组，是模型的判断，换模型由比对组真跑定，不在这里钉。数据全是现造的。
"""

from __future__ import annotations

import sys
from pathlib import Path

import openpyxl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bll.formats import column_map  # noqa: E402

HEAD = ["编号", "高度（mm）", "宽度（mm）", "数量", "面积", "单价", "金额"]
COLUMNS = {"glass_no": "编号", "height_mm": "高度（mm）", "width_mm": "宽度（mm）", "qty": "数量",
           "total_area_m2": "面积", "unit_price": "单价", "amount": "金额"}


def _book(path: Path, rows, title: str = "表") -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title
    for row in rows:
        ws.append(list(row))
    wb.save(path)
    return path


class _Model:
    """认表、认行各一份回答（照提示词的格式），数两问各被问了几次。"""

    def __init__(self, header_row: int, items: list[dict], columns: dict | None = None, sheet: str = "表", doc: str = ""):
        self.table = {"tables": [{"sheet": sheet, "header_row": header_row, "columns": dict(columns or COLUMNS)}]}
        self.items = {"items": [{"sheet": sheet, **it} for it in items], **({"doc": doc} if doc else {})}
        self.tables = self.rows = 0

    def __call__(self, prompt: str) -> dict:
        if "不是一片玻璃" in prompt:                 # 认行那一问（`table_rows.ROWS_PROMPT`）
            self.rows += 1
            return self.items
        self.tables += 1
        return self.table


def _read(path: Path, model: _Model, **kw):
    return column_map.read_material(path, ask=model, ask_rows=model, **kw)


def _lines(got) -> list:
    return [ln for s in got.ml.sheets for ln in s.lines]


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


# ---------------------------------------------------------------- 分组与小计

def test_a_row_writing_its_own_config_ends_the_group_above_it():
    """武清示范区那份 PDF（2026-12-16 第四笔 B2 真跑查出来的）：跨页的配置合并格被切开，第 2 页续表顶上那一行只印着上一组的配置，
    认行那一问说它是分组行；下面「玻璃-04」自己那一格写着另一种配置，05～24 那一格空着（同一个合并格）。分组行只管到自己写了
    别的配置的那一行为止：05 不吃上一组的配置，空着交往下带那一步（PDF、抄出来的表，报价标「程序推」）。"""
    from bll.quote.grid_items import GUESSED, items_from_material

    grid = [["配置", "编号", "宽", "高", "数量"],
            ["12弯钢化+2.28SGP+12弯钢化", "", "", "", ""],
            ["", "电梯-37", "298", "4182", "1"],
            ["12钢化Low-e+12Ar+12钢化", "玻璃-04", "2968", "4665", "1"],
            ["", "玻璃-05", "2968", "4665", "1"]]
    model = _Model(1, [{"row": 2, "kind": "group", "config": "A"}], sheet="第2页表1")
    maps = [{"sheet": "第2页表1", "header_row": 1,
             "columns": {"product_config": "配置", "glass_no": "编号", "width_mm": "宽", "height_mm": "高", "qty": "数量"}}]
    got = column_map.read_grids("下料单.pdf", [("第2页表1", grid)], maps=maps, ask_rows=model)
    assert [(ln.glass_no, ln.product_config) for ln in _lines(got)] == [
        ("电梯-37", "12弯钢化+2.28SGP+12弯钢化"), ("玻璃-04", "12钢化Low-e+12Ar+12钢化"), ("玻璃-05", "")]
    items, _said = items_from_material(got.ml, name="下料单.pdf", carry=True)
    assert [(it.glass_no, it.config, it.status.get("config")) for it in items][1:] == [
        ("玻璃-04", "12钢化Low-e+12Ar+12钢化", "原件"), ("玻璃-05", "12钢化Low-e+12Ar+12钢化", GUESSED)]


def test_the_subtotal_row_prices_its_group(tmp_path):
    """小计行写着的单价补给这一组没写单价的行；这一组只有一行时，小计的金额也是它的；行上写着的单价不改
    （原先 `piece_table._read_subtotal_row`，2026-10-16 组2 委外单：单价、金额只写在小计行、名字在格子里）。"""
    p = _book(tmp_path / "委外单.xlsx", [
        HEAD,
        ["产品名称：15mm超白钢化"],
        ["a", 2239, 7029, 1, 15.737931],
        ["小计", None, None, None, None, "单价:1175", "金额:18492.0689"],
        ["产品名称：8mm超白钢化"],
        ["b", 1000, 1000, 1, 1.0],
        ["c", 1000, 1000, 1, 1.0],
        ["小计", None, None, None, None, 1175, 2350],
        ["产品名称：6mm超白钢化"],
        ["d", 1000, 1000, 1, 1.0, 99, 99],
        ["小计", None, None, None, None, 1175],
    ])
    model = _Model(1, [
        {"row": 2, "kind": "group", "config": {"cell": "A", "text": "15mm超白钢化"}},
        {"row": 4, "kind": "subtotal", "unit_price": "F", "amount": "G"},
        {"row": 5, "kind": "group", "config": "A"},
        {"row": 8, "kind": "subtotal", "unit_price": "F", "amount": "G"},
        {"row": 9, "kind": "group", "config": "A"},
        {"row": 11, "kind": "subtotal", "unit_price": "F"},
    ])
    got = _read(p, model)
    assert got.ok, got.problem or got.why
    assert [(ln.glass_no, ln.product_config, ln.unit_price, ln.amount) for ln in _lines(got)] == [
        ("a", "15mm超白钢化", 1175.0, 18492.0689),
        ("b", "8mm超白钢化", 1175.0, None), ("c", "8mm超白钢化", 1175.0, None),     # 几行的组：小计金额是合起来的
        ("d", "6mm超白钢化", 99.0, 99.0)]
    assert got.ml.has_price


# ---------------------------------------------------------------- 合同抬头、附加计费、合计、定金余款

def _contract(path: Path) -> Path:
    return _book(path, [
        ["加工承揽合同"],
        ["供方：甲玻璃厂", None, None, None, "需方：乙玻璃公司"],
        ["订货时间：2026年12月1日", None, None, None, "提货方式：代办运输（ ）自提（√）"],
        [*HEAD, "加工要求"],
        ["产品名称：8mm超白钢化", None, None, None, None, None, None, "加工要求：精磨四边。"],
        ["A-1", 2000, 1000, 2, 4.0, 100, 400],
        ["A-2", 1500, 1000, 1, 1.5, 100, 150],
        ["木箱共计1个", None, None, None, None, "300元/个", 300],
        ["运费", None, None, None, None, None, 200],
        ["合    计", None, None, 3, 5.5, None, 1050],
        ["付款方式", "预付定金：500", None, "提(送)货前应结算货款：", 550],
        ["备注：1.质量异议三日内提出。2.运费另计。"],
    ])


_CONTRACT_ROWS = [
    {"row": 2, "kind": "supplier", "cell": {"cell": "A", "text": "甲玻璃厂"}},
    {"row": 2, "kind": "customer", "cell": "E"},                         # 整格交的：程序去掉「需方：」
    {"row": 3, "kind": "order_date", "cell": "A"},
    {"row": 3, "kind": "pickup_method", "cell": {"cell": "E", "text": "自提"}},
    {"row": 5, "kind": "group", "config": {"cell": "A", "text": "8mm超白钢化"}},
    {"row": 5, "kind": "requirements", "cell": "H"},
    {"row": 8, "kind": "fee", "name": {"cell": "A", "text": "木箱"}, "qty": {"cell": "A", "text": "1个"},
     "unit_price": "F", "amount": "G"},
    {"row": 9, "kind": "fee", "name": "A", "amount": "G"},
    {"row": 10, "kind": "total", "qty": "D", "area": "E", "amount": "G"},
    {"row": 11, "kind": "deposit", "cell": "B"},
    {"row": 11, "kind": "balance", "cell": "E"},
    {"row": 12, "kind": "terms", "cell": "A"},
]


def test_contract_fields_fees_and_money_come_from_the_cells_the_model_points_at(tmp_path):
    from bll.parsers.xls_contract import parse_contract

    p = _contract(tmp_path / "合同.xlsx")
    model = _Model(4, _CONTRACT_ROWS)
    c = parse_contract(str(p), ask=model, ask_rows=model)
    assert (c.supplier, c.customer, c.order_date, c.pickup_method) == ("甲玻璃厂", "乙玻璃公司", "2026-12-01", "自提")
    assert c.requirements_text == "加工要求：精磨四边。" and c.terms_text.startswith("备注：1.质量异议")
    assert (c.total_amount, c.total_area_m2, c.deposit, c.balance_due) == (1050.0, 5.5, 500.0, 550.0)
    # 缺省读法：数量、单价都读得出的那一笔收；只写金额的运费不收（ERP 直连录入读它，一笔没数量单价的会拦住能录的单）
    assert [(e.name, e.qty, e.unit, e.unit_price, e.amount) for e in c.extra_rows] == [("木箱", 1.0, "个", 300.0, 300.0)]
    assert [(r.product_config, r.area_m2, r.unit_price, r.amount) for r in c.price_rows] == [
        ("8mm超白钢化", 5.5, 100.0, 550.0)]
    full = parse_contract(str(p), all_fees=True, ask=model, ask_rows=model)
    assert [(e.name, e.amount) for e in full.extra_rows] == [("木箱", 300.0), ("运费", 200.0)]
    assert model.tables == 1 and model.rows == 1                 # 同一份提示词这个进程里只问一次


@pytest.mark.parametrize("doc, contract", [("合同", True), ("", True), ("订单", False), ("料单", False)])
def test_only_a_document_the_model_calls_a_contract_has_a_supplier_and_price_rows(tmp_path, doc, contract):
    """导入靠「有价档或有供方」认合同：模型说这份是委外单、订货单、料单的，供方再认得对也不填、逐片不并成价表
    （组2 委外单写着「受托方：锦绣前程」，2026-12-15 真跑认成了合同）；没说（没问成、老答复）照旧。别的抬头字段照读。"""
    from bll.parsers.xls_contract import parse_contract

    model = _Model(4, _CONTRACT_ROWS, doc=doc)
    c = parse_contract(str(_contract(tmp_path / "合同.xlsx")), ask=model, ask_rows=model)
    assert bool(c.supplier) is contract and bool(c.price_rows) is contract
    assert c.customer == "乙玻璃公司" and c.total_amount == 1050.0


def test_a_requirements_cell_with_only_its_label_is_not_written(tmp_path):
    """加工要求那一格只写着「加工要求：」、后面空着：就是没写，交空（铁律 3；2026-12-15 真跑海智和那几份读成了「加工要求：」）。"""
    from bll.parsers.xls_contract import parse_contract

    p = _book(tmp_path / "合同.xlsx", [[*HEAD, "加工要求"], ["A-1", 2000, 1000, 1, 2.0, 100, 200, "加工要求："]])
    model = _Model(1, [{"row": 2, "kind": "requirements", "cell": "H"}], doc="合同")
    assert parse_contract(str(p), ask=model, ask_rows=model).requirements_text == ""


def test_a_head_field_pointed_at_a_whole_cell_of_several_lines_is_left_for_a_person(tmp_path):
    """抬头字段只有一个值：模型把它指到一整格、标签后面却是好几行字的，那一格不是这一个值，不用（空着，问人）。
    2026-12-16 比对组真跑：组11、组7 程序出的合同把「项目名称：锦州项目」写在加工要求那一大格的第二行，有一遍模型把
    项目名称指到了整格，读成「项目名称：锦州项目\\n1、精磨四边……」。指出那一截（`text`）的照用；加工要求、条款本来就是整段。"""
    from bll.parsers.xls_contract import parse_contract

    req = "加工要求：\n项目名称：锦州项目\n1、精磨四边。\n2、此单价含税。"
    p = _book(tmp_path / "合同.xlsx", [["供方：甲玻璃厂"], [*HEAD, "加工要求"],
                                       ["A-1", 2000, 1000, 1, 2.0, 100, 200, req]])
    whole = _Model(2, [{"row": 1, "kind": "supplier", "cell": "A"},
                       {"row": 3, "kind": "project_name", "cell": "H"},
                       {"row": 3, "kind": "requirements", "cell": "H"}], doc="合同")
    c = parse_contract(str(p), ask=whole, ask_rows=whole)
    assert (c.supplier, c.project_name, c.requirements_text) == ("甲玻璃厂", "", req)
    part = _Model(2, [{"row": 3, "kind": "project_name", "cell": {"cell": "H", "text": "锦州项目"}}], doc="合同")
    assert parse_contract(str(p), ask=part, ask_rows=part).project_name == "锦州项目"


def test_an_empty_contract_still_gives_its_head_and_its_header_is_not_remembered(tmp_path, conn):
    """空着的合同模板（一行玻璃都没写）：抬头上写着的供方、提货方式、合计照样交（HEAD 的读法也交，2026-12-15 真跑
    `samples/合同.xls` 那份读成了一样都没有）；可没有一行证明这几列认对了，表头不记，下一份照样问。"""
    from bll.parsers.xls_contract import parse_contract

    p = _book(tmp_path / "空合同.xlsx", [
        ["加工承揽合同"],
        ["供方：甲玻璃厂"],
        ["提货方式：代办运输（ ）自提（√）"],
        HEAD,
        ["合    计", None, None, 0, 0, None, 0],
    ])
    model = _Model(4, [{"row": 2, "kind": "supplier", "cell": "A"},
                       {"row": 3, "kind": "pickup_method", "cell": {"cell": "A", "text": "自提"}},
                       {"row": 5, "kind": "total", "qty": "D", "area": "E", "amount": "G"}], doc="合同")
    c = parse_contract(str(p), ask=model, ask_rows=model, conn=conn)
    assert (c.supplier, c.pickup_method, c.total_amount, c.price_rows) == ("甲玻璃厂", "自提", 0.0, [])
    assert column_map.read_material(p, ask=model, ask_rows=model, conn=conn).recalled is False


def test_a_subtotal_amount_that_does_not_fit_the_one_line_is_not_given_to_it(tmp_path):
    """一组只一行时小计的金额是程序推给那一行的：面积 × 单价对不上（模型指到了附费那一格）就不推，
    不然那一行「面积 × 单价对不上金额」整份读法作废（组2 程序出的合同，2026-12-15 真跑）。"""
    p = _book(tmp_path / "x.xlsx", [
        HEAD,
        ["A1", 2000, 1000, 1, 2, None, None],
        ["小计", "单价:100", None, None, None, None, "附费:900"],
        ["B1", 2000, 1000, 1, 2, None, None],
        ["小计", "单价:100", None, None, None, None, "金额:200"],
    ])
    model = _Model(1, [{"row": 3, "kind": "subtotal", "unit_price": "B", "amount": "G"},
                       {"row": 5, "kind": "subtotal", "unit_price": "B", "amount": "G"}])
    got = _read(p, model)
    assert got.ok
    assert [(ln.unit_price, ln.amount) for ln in _lines(got)] == [(100.0, None), (100.0, 200.0)]


def test_a_sheet_whose_header_was_not_remembered_is_still_asked(tmp_path, conn):
    """记下的表头只盖住一张、别的工作表的表头没见过：那几张照样问一次（只问那几张），几张都读（2026-12-15 真跑：百泰
    「合同+明细」的明细表头先从另一份记下了，合同那张尺寸档没问）。"""
    _read(_book(tmp_path / "先来的.xlsx", [HEAD, ["A0", 2000, 1000, 1, 2, 100, 200]]), _Model(1, []), conn=conn)
    wb = openpyxl.Workbook()
    wb.active.title = "明细"
    for row in (HEAD, ["A1", 2000, 1000, 1, 2, 100, 200]):
        wb.active.append(row)
    other = wb.create_sheet("合同")
    for row in (["编号", "高", "宽", "数量", "面积", "单价", "金额"], ["B1", 1500, 800, 1, 1.2, 100, 120]):
        other.append(row)
    wb.save(tmp_path / "合同+明细.xlsx")
    asked: list[str] = []

    def ask(prompt):
        if "不是一片玻璃" in prompt:
            return {"doc": "合同", "items": []}
        asked.append(prompt)
        return {"tables": [{"sheet": "合同", "header_row": 1, "columns": {
            "glass_no": "编号", "height_mm": "高", "width_mm": "宽", "qty": "数量", "total_area_m2": "面积",
            "unit_price": "单价", "amount": "金额"}}]}

    got = column_map.read_material(tmp_path / "合同+明细.xlsx", ask=ask, ask_rows=ask, conn=conn)
    # 整本交给模型（明细那张也在，模型才判得了「同一批又写了一遍」），只取没盖住的那张
    assert len(asked) == 1 and "【工作表 合同】" in asked[0] and "【工作表 明细】" in asked[0]
    assert sorted(ln.glass_no for ln in _lines(got)) == ["A1", "B1"] and got.recalled and got.asked


def test_a_summary_sheet_the_model_left_out_is_not_taken_when_the_other_header_is_remembered(tmp_path, conn):
    """明细那张的表头记下了，另一张是同一批玻璃按配置汇总了一遍（S1「按配置尺寸汇总」）：整本问时模型没交它，
    记下之后再读这一份也不收它（2026-12-15 真跑：补问只交那一张，模型看不见明细，把汇总当成了又一张明细，214 行）。"""
    wb = openpyxl.Workbook()
    wb.active.title = "明细"
    for row in (HEAD, ["A1", 2000, 1000, 1, 2, 100, 200], ["A2", 2000, 1000, 1, 2, 100, 200]):
        wb.active.append(row)
    summary = wb.create_sheet("汇总")
    for row in (["配置", "规格", "数量", "面积"], ["8超白", "2000×1000", 2, 4]):
        summary.append(row)
    path = wb.save(tmp_path / "S1.xlsx") or tmp_path / "S1.xlsx"
    model = _Model(1, [], sheet="明细")
    first = column_map.read_material(path, ask=model, ask_rows=model, conn=conn, with_unsized=True)
    again = column_map.read_material(path, ask=model, ask_rows=model, conn=conn)
    assert [len(_lines(g)) for g in (first, again)] == [2, 2] and again.recalled
    assert model.tables == 1                     # 补问跟头一回是同一份提示词，不再花钱


def test_a_table_in_blocks_reads_every_block_and_takes_the_grand_total(tmp_path):
    """表分几段、每段一行合计、下一段前面表头又写一遍、最后一行共计（组5 那份报价单，2026-12-15 真跑：读到第一个合计就停，
    少了两段）：几段都读，合计取最后那一行共计。合计下面隔着玻璃、表头没重写的不换（那几片本来就不收）。"""
    p = _book(tmp_path / "x.xlsx", [
        HEAD,
        ["A1", 2000, 1000, 1, 2, 100, 200],
        ["合计", None, None, 1, 2, None, 200],
        HEAD,
        ["B1", 2000, 1000, 2, 4, 100, 400],
        ["合计", None, None, 2, 4, None, 400],
        ["共计", None, None, 3, 6, None, 600],
        [None],
        ["C1", 2000, 1000, 1, 2, 100, 200],
        ["总计", None, None, 4, 8, None, 800],
    ])
    model = _Model(1, [{"row": 3, "kind": "total", "qty": "D", "area": "E", "amount": "G"},
                       {"row": 4, "kind": "header"},
                       {"row": 6, "kind": "total", "qty": "D", "area": "E", "amount": "G"},
                       {"row": 7, "kind": "total", "qty": "D", "area": "E", "amount": "G"},
                       {"row": 10, "kind": "total", "qty": "D", "area": "E", "amount": "G"}])
    got = _read(p, model)
    assert [ln.glass_no for ln in _lines(got)] == ["A1", "B1"]
    sheet = got.ml.sheets[0]
    assert (sheet.total_qty, sheet.total_area_m2, sheet.total_amount) == (3, 6.0, 600.0)


def test_a_material_reading_does_not_carry_a_total_that_needs_the_fees_it_left_out(tmp_path):
    """缺省读法没收只写金额的那笔运费：表上合计（含运费）这一读不带，不然拿它对账的地方差的正好是那一笔；
    `all_fees` 那一读费用、合计都带，逐行加附加计费对得上合计，不说对不上。"""
    p = _contract(tmp_path / "合同.xlsx")
    model = _Model(4, _CONTRACT_ROWS)
    plain = _read(p, model)
    s = plain.ml.sheets[0]
    assert [e.name for e in s.extras] == ["木箱"] and s.total_amount is None
    assert (s.deposit, s.balance_due) == (500.0, 550.0)
    full = _read(p, model, all_fees=True)
    s = full.ml.sheets[0]
    assert [e.name for e in s.extras] == ["木箱", "运费"] and s.total_amount == 1050.0
    assert full.ml.warnings == [] and plain.ml.warnings == []


# ---------------------------------------------------------------- 模型指的格子核不上

def test_cells_that_do_not_check_out_are_not_used(tmp_path):
    """模型只指格子、不抄数：指的那一截不在格子里、指到空格子的那一项不用（只进日志），别的照读；
    名目都核不上的附加计费整项不要。"""
    p = _contract(tmp_path / "合同.xlsx")
    rows = [dict(it) for it in _CONTRACT_ROWS]
    rows[0] = {"row": 2, "kind": "supplier", "cell": {"cell": "A", "text": "丙玻璃厂"}}      # 格子里没有这几个字
    rows[6] = {"row": 8, "kind": "fee", "name": {"cell": "A", "text": "运输"}, "amount": "G"}
    rows[8] = {"row": 10, "kind": "total", "qty": "D", "area": "E", "amount": "C"}          # C 那一格是空的
    model = _Model(4, rows)
    full = _read(p, model, all_fees=True)
    s = full.ml.sheets[0]
    assert [e.name for e in s.extras] == ["运费"]
    assert (s.total_qty, s.total_area_m2, s.total_amount) == (3, 5.5, None)
    from bll.parsers.xls_contract import parse_contract

    assert parse_contract(str(p), ask=model, ask_rows=model).supplier == ""


# ---------------------------------------------------------------- 问不成、没列出

def test_without_the_row_question_only_the_pieces_are_read_and_the_rest_is_counted(tmp_path, conn):
    """认行问不成（在 `without_model()` 里、模型没配）：只读宽高写成数的那几行，合计、费用、定金、抬头一样不认（铁律 3），
    照实说有几行没认出是什么。认表那一问照记下的读。"""
    p = _contract(tmp_path / "合同.xlsx")
    model = _Model(4, _CONTRACT_ROWS)
    assert _read(p, model, conn=conn).ok and model.tables == 1      # 先读一次，表头记下了
    with column_map.without_model():
        got = _read(p, model, conn=conn)
    assert got.ok and got.recalled and (model.tables, model.rows) == (1, 1)
    s = got.ml.sheets[0]
    assert [ln.glass_no for ln in s.lines] == ["A-1", "A-2"]
    assert [ln.product_config for ln in s.lines] == ["", ""]                 # 分组行没认，不猜
    assert (s.total_amount, s.total_qty, s.deposit, s.extras) == (None, None, None, [])
    assert got.ml.warnings == ["表里有 6 行没认出是什么。"]


def test_a_row_the_model_left_out_that_is_not_a_piece_is_counted(tmp_path):
    """模型没列（等于说它是一片玻璃）、程序却读不出宽高的那一行：照实数进「没认出」，不当玻璃也不悄悄丢。"""
    p = _contract(tmp_path / "合同.xlsx")
    rows = [it for it in _CONTRACT_ROWS if it["row"] != 9]                   # 运费那一行没列
    got = _read(p, _Model(4, rows), all_fees=True)
    assert [ln.glass_no for ln in _lines(got)] == ["A-1", "A-2"]
    assert "表里有 1 行没认出是什么。" in got.ml.warnings


def test_a_row_the_model_calls_cancelled_is_not_a_piece_and_is_said(tmp_path):
    """划掉、作废、写明不做了的行（2026-12-17 第四笔 B4a）：认行说 cancelled，不当一片玻璃，编号进 `SheetRead.cancelled` /
    `Reading.cancelled`，料单上照实说一句。"""
    p = _book(tmp_path / "料单.xlsx", [HEAD, ["A-1", 1000, 800, 2, 1.6, 100, 160],
                                     ["A-2（划掉）", 1200, 900, 1, 1.08, 100, 108], ["A-3", 600, 500, 1, 0.3, 100, 30]])
    got = _read(p, _Model(1, [{"row": 3, "kind": "cancelled"}]))
    assert got.ok and [ln.glass_no for ln in _lines(got)] == ["A-1", "A-3"]
    assert got.reads[0].cancelled == [(2, "A-2（划掉）")] and got.cancelled == ["A-2（划掉）"]
    assert got.ml.warnings == ["表上 1 片不做了（划掉 / 作废），没收：A-2（划掉）。"]


def test_the_header_is_asked_once_and_the_rows_once_per_document(tmp_path, conn):
    """同一种表头认一次、记下来；哪一行是什么每份表都不一样，每份问一次。"""
    model = _Model(4, _CONTRACT_ROWS)
    assert _read(_contract(tmp_path / "一.xlsx"), model, conn=conn).ok
    other = _book(tmp_path / "二.xlsx", [
        ["加工承揽合同"], ["供方：甲玻璃厂"], ["订货时间：2026年12月2日"], [*HEAD, "加工要求"],
        ["B-1", 1000, 1000, 1, 1.0, 100, 100], ["合    计", None, None, 1, 1.0, None, 100]])
    model.items = {"items": [{"sheet": "表", "row": 6, "kind": "total", "qty": "D", "area": "E", "amount": "G"}]}
    got = _read(other, model, conn=conn)
    assert got.ok and got.recalled and (model.tables, model.rows) == (1, 2)
    assert got.ml.sheets[0].total_amount == 100.0


# ---------------------------------------------------------------- 尺寸档

def test_size_tiers_are_read_only_in_the_contract_reading(tmp_path):
    """尺寸档（「3米以内」那种有面积单价金额、没有宽高的行）：合同那一读（`tiers=True`）照模型指的那一格收档名，
    面积、单价、金额照列读；料单那一读没有一片玻璃就不算读成。"""
    from bll.parsers.xls_contract import parse_contract

    p = _book(tmp_path / "大合同.xlsx", [
        ["加工承揽合同"], ["供方：甲玻璃厂"],
        ["产品名称", "尺寸档", "面积", "单价", "金额"],
        ["产品名称：6+12A+6钢化中空"],
        [None, "3米以内具体尺寸见料单", 10, 200, 2000],
        [None, "3米以上", 5, 260, 1300],
        ["合计", None, 15, None, 3300],
    ])
    model = _Model(3, [
        {"row": 2, "kind": "supplier", "cell": "A"},
        {"row": 4, "kind": "group", "config": {"cell": "A", "text": "6+12A+6钢化中空"}},
        {"row": 5, "kind": "tier", "label": "B"},
        {"row": 6, "kind": "tier", "label": "B"},
        {"row": 7, "kind": "total", "area": "C", "amount": "E"},
    ], columns={"product_config": "产品名称", "total_area_m2": "面积", "unit_price": "单价", "amount": "金额"})
    c = parse_contract(str(p), ask=model, ask_rows=model)
    assert [(r.product_config, r.size_tier, r.area_m2, r.unit_price, r.amount) for r in c.price_rows] == [
        ("6+12A+6钢化中空", "3米以内具体尺寸见料单", 10.0, 200.0, 2000.0),
        ("6+12A+6钢化中空", "3米以上", 5.0, 260.0, 1300.0)]
    assert c.supplier == "甲玻璃厂" and c.total_amount == 3300.0
    assert _read(p, model).ml is None


# ---------------------------------------------------------------- 问法与读法对得上

def test_the_prompts_name_every_key_the_reader_reads():
    """读模型答复的那一步认哪几个键，问法里就得逐字写着（2026-12-15 真跑：问法没说「哪一种」写在哪个键里，千问写成 "type"，
    整份的合计、定金、供方需方一项都没读上——替身照代码写的 "kind" 答，测试照不出来）。"""
    from bll.formats import table_rows as tr

    for key in ("items", "sheet", "row", "kind", "cell", "text", *tr.KINDS,
                *(ref for refs, _must in tr.KINDS.values() for ref in refs)):
        assert f'"{key}"' in tr.ROWS_PROMPT, key
    for key in ("tables", "sheet", "header_row", "columns", "size_order", *column_map.ROLES):
        assert f'"{key}"' in column_map.COLUMNS_PROMPT, key
