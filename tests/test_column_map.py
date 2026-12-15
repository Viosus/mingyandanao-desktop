"""客户 Excel 的表头交给模型认、程序照它读，同一种表头只问一次（`bll/formats/column_map`，2026-12-15）。

用户 2026-12-15：「宽和高的这些表头现在是为什么不让模型读？这些东西模型一定是读的明白语义的，就不用管词语对应了」。
起因是助手真跑时一份表头写「宽(mm)」「高(mm)」的下单表，导入按词表读、宽高全空照样入库。用户拍板：先换解析入库与整理；
同一种表头对过一次记下来只问一次。这里钉解析入库那一头与记性；整理那一头在 `tests/test_sheet_facts_selfcheck.py`。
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
    """数模型被问了几次；回答照替身。"""

    def __init__(self, answer=probes_column_map.answer):
        self.prompts: list[str] = []
        self.answer = answer

    def __call__(self, prompt: str) -> dict:
        self.prompts.append(prompt)
        return self.answer(prompt)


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
    from bll.parsers.xls_material import parse_material_list
    from bll.sources.importer import import_file

    p = _order(tmp_path / "下单表.xlsx")
    old = parse_material_list(str(p))
    assert all(ln.width_mm is None for s in old.sheets for ln in s.lines)     # 前提：按词表读，宽高全空
    asked = _Counting()
    monkeypatch.setattr(column_map, "ask_model", asked)
    res = import_file(conn, p)
    assert res.parsed and len(asked.prompts) == 1 and "宽(mm)" in asked.prompts[0]
    assert _lines(conn) == [("C1", 1200, 1500, 2), ("C2", 900, 1500, 1)]


def test_the_same_header_is_asked_once(tmp_path, conn, monkeypatch):
    from bll.sources.importer import import_file

    asked = _Counting()
    monkeypatch.setattr(column_map, "ask_model", asked)
    assert import_file(conn, _order(tmp_path / "第一批.xlsx")).parsed
    second = _order(tmp_path / "第二批.xlsx", rows=((1, "D1", "8+12A+8", 1000, 2000, 3, 6.0),), total=(3, 6.0))
    assert import_file(conn, second).parsed
    assert len(asked.prompts) == 1                           # 第二份照记下的读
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
def test_the_factory_own_order_is_read_by_its_fixed_layout(conn):
    asked = _Counting()
    got = column_map.read_material(ORDER_SHEET, ask=asked, conn=conn)
    assert got.ok and got.fixed and asked.prompts == []
