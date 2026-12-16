"""报价页收 Word 表格、从原文读逐片加工费要的那几样（2026-12-02，docs/报价文件 那一批）。

锁的事：
- Word 询价单 / 旧报价单的表照 Excel 那一套认表认行（2026-12-16 第四笔 B2：原先 `items_from_word` 按表头词认，换掉了；
  测试替身的粗词认不出「尺寸」这种列名，认表那一问由用例自己答）：配置、合在一格的「3890×3270 R≥4000」拆成宽高与半径、
  写着的单价不采用；有片数照宽 × 高算，没写片数只写了总面积的按总面积算（`total_area_m2`）；合计行不算一条；
- 没有玻璃明细的 Word 照实说没读出；
- 规格文字里「孔径20、30mm」的「30mm」不当玻璃厚度；孔数、孔径、门夹种类、圆角、八字边、飞边、副框、贴膜、形状、弯弧半径
  只从写明白的说法读，认不出空着；只写了几个夹没写种类的记「程序推」；
- 原件给了的不覆盖（只往空格子里填）。
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.quote.inputs import UNSUPPORTED, items_from_sources, parse_pasted  # noqa: E402
from bll.quote_core.model import QuoteItem  # noqa: E402
from bll.quote_core.process_words import GUESSED, fill_item, hole_dias  # noqa: E402


def _docx(path: Path, rows: list[list[str]], *, before: str = "报价单") -> Path:
    from docx import Document

    doc = Document()
    doc.add_paragraph(before)
    table = doc.add_table(rows=len(rows), cols=len(rows[0]))
    for r, row in enumerate(rows):
        for c, text in enumerate(row):
            table.cell(r, c).text = text
    doc.add_paragraph("注：以上价格含税。")
    doc.save(str(path))
    return path


def _columns(monkeypatch, columns: dict, rows: dict | None = None) -> None:
    """认表那一问照这里给的答；认行那一问照替身，`rows` 给了就照它（{第几行: 是什么}）。"""
    from bll.formats import column_map
    from tests import probes_column_map as probe

    def ask(prompt):
        names = [name for name, _rows in probe._sheets(prompt)]
        if "不是一片玻璃" in prompt:
            if rows is None:
                return probe.answer(prompt)
            return {"doc": "报价单", "items": [{"sheet": s[0], "row": r, "kind": k} for s in probe._row_sheets(prompt)
                                              for r, k in rows.items()]}
        return {"tables": [{"sheet": name, "header_row": 1, "columns": columns} for name in names]}

    monkeypatch.setattr(column_map, "ask_model", ask)


XINYI_COLUMNS = {"product_config": "产品名称", "size": "尺寸（mm）", "size_order": "宽高", "total_area_m2": "面积（㎡）",
                 "unit_price": "单价（元/㎡）", "remark": "备注"}
XINYI_LIKE = [
    ["序号", "产品名称", "尺寸（mm）", "面积（㎡）", "单价（元/㎡）", "备注"],
    ["1", "12超白弯钢化+1.52PVB+12超白弯钢化", "3890×3270 R≥4000", "12.72", "739", ""],
    ["2", "8超白钢化+12Ar暖边条+8超白钢化", "2400×1600", "3.84", "771", "双面贴膜"],
    ["合计", "", "", "16.56", "", ""],
]


def test_a_word_quote_table_becomes_items_without_its_prices(tmp_path, monkeypatch):
    _columns(monkeypatch, XINYI_COLUMNS)
    p = _docx(tmp_path / "询价单.docx", XINYI_LIKE)
    items, problems = items_from_sources([str(p)])
    assert not any("没读出" in x for x in problems), problems
    assert len(items) == 2                                   # 合计那一行不算
    a, b = items
    assert a.config == "12超白弯钢化+1.52PVB+12超白弯钢化"
    assert (a.width_mm, a.height_mm) == (Decimal("3890"), Decimal("3270"))
    assert a.qty is None and a.total_area_m2 == Decimal("12.72")
    assert a.bend_radius == Decimal("4000")                  # 「R≥4000」拆出来（弯钢才认）
    assert "R≥4000" in a.remark
    assert b.film_sides == 2 and "覆膜" in b.processes
    assert all(not hasattr(i, "unit_price") or getattr(i, "unit_price", None) in (None, "") for i in items)
    assert "询价单.docx" in a.source.label


def test_a_word_table_with_quantities_uses_them(tmp_path, monkeypatch):
    _columns(monkeypatch, {"product_config": "产品名称", "width_mm": "宽", "height_mm": "高", "qty": "数量",
                           "remark": "备注"})
    rows = [["产品名称", "宽", "高", "数量", "备注"],
            ["6钢", "1200", "1800", "3", "打孔 2 个，孔径20mm"]]
    items, problems = items_from_sources([str(_docx(tmp_path / "a.docx", rows))])
    assert not any("没读出" in x for x in problems), problems
    (it,) = items
    assert (it.width_mm, it.height_mm, it.qty) == (Decimal("1200"), Decimal("1800"), 3)
    assert it.total_area_m2 is None
    assert it.holes == 2 and it.hole_dias == [Decimal("20")]


def test_a_word_without_a_usable_table_says_so(tmp_path):
    p = _docx(tmp_path / "说明.docx", [["项目", "内容"], ["交期", "15天"]])
    items, problems = items_from_sources([str(p)])
    assert items == []
    assert problems == ["「说明.docx」里没读出逐片明细。"]


def test_a_row_missing_its_size_is_named(tmp_path, monkeypatch):
    """模型说第 2 行是一片没写全宽高的玻璃：照样列上（缺的格空着），按写着的面积报，说一句是哪一行。"""
    _columns(monkeypatch, {"product_config": "产品名称", "size": "尺寸", "size_order": "宽高", "total_area_m2": "面积"},
             rows={2: "unsized"})
    rows = [["产品名称", "尺寸", "面积"], ["6钢", "", "2.1"]]
    items, problems = items_from_sources([str(_docx(tmp_path / "b.docx", rows))])
    assert len(items) == 1 and items[0].width_mm is None and items[0].total_area_m2 == Decimal("2.1")
    assert [x for x in problems if "没读出尺寸" in x] == ["「b.docx」表格1 第 1 行没读出尺寸"], problems


def test_word_files_go_through_the_quote_page_sources(tmp_path, monkeypatch):
    _columns(monkeypatch, XINYI_COLUMNS)
    p = _docx(tmp_path / "旧报价单.docx", XINYI_LIKE)
    counts: dict = {}
    items, problems = items_from_sources([str(p)], counts=counts)
    assert len(items) == 2
    assert counts.get(str(p)) == 2
    assert not any(UNSUPPORTED in x for x in problems)


def test_the_unsupported_sentence_only_says_why():
    """2026-12-07 起 PDF、图片、扫描件、CSV 都读，「报不了价」只剩认不出是什么的那几种，句子只说原因（铁律 12）。"""
    assert UNSUPPORTED == "报不了价：这种文件里读不出玻璃明细"


# ---------------------------------------------------------------- 从原文读加工费那几样

def _item(config="6钢", **kw) -> QuoteItem:
    return QuoteItem(key="k", config=config, **kw)


def test_hole_diameters_are_not_taken_for_a_glass_thickness():
    items, problems = parse_pasted("6钢 1200×1800 2块 打孔4个 孔径20、30mm")
    (it,) = items
    assert it.config.startswith("6钢")
    assert it.qty == 2 and it.holes == 4
    assert it.hole_dias == [Decimal("20"), Decimal("30")]


def test_hole_diameter_forms():
    assert hole_dias("孔径20、30mm") == [Decimal("20"), Decimal("30")]
    assert hole_dias("开孔直径 12mm") == [Decimal("12")]
    assert hole_dias("Φ25 孔") == [Decimal("25")]
    assert hole_dias("Φ25") == []                        # 没说孔，Φ 不当孔径
    assert hole_dias("6mm钢化") == []


def test_clamp_kinds_and_a_guessed_kind():
    it = fill_item(_item(), "双孔门夹 2 个")
    assert it.clamp_kind == "双孔" and "开夹" in it.processes
    it = fill_item(_item(), "合页夹")
    assert it.clamp_kind == "合页"
    it = fill_item(_item(), "地锁")
    assert it.clamp_kind == "常规"
    it = fill_item(_item(clamps=2), "")
    assert it.clamp_kind in (None, "")                    # 空原文什么都不动
    it = fill_item(_item(clamps=2), "3孔2夹")
    assert it.clamp_kind in (None, "") and it.status.get("clamp_kind") == GUESSED


def test_corners_edges_fly_frame_film_shape():
    it = fill_item(_item(), "四角倒圆角 R30 抛光")
    assert (it.corners, it.corner_r, it.corner_polished) == (4, Decimal("30"), True)
    it = fill_item(_item(), "2个圆角 圆角R50")
    assert (it.corners, it.corner_r) == (2, Decimal("50"))
    it = fill_item(_item(), "八字边 3.2 米")
    assert it.edge_kind == "八字边" and it.edge_m == Decimal("3.2")
    it = fill_item(_item(), "45°切边")
    assert it.edge_kind == "角度切边"
    it = fill_item(_item(), "飞边涂黑 3公分 不除膜 飞边 4.5 米")
    assert (it.fly_removed, it.fly_cm, it.fly_m) == ("不除膜", Decimal("3"), Decimal("4.5"))
    it = fill_item(_item(), "飞边30mm涂黑")
    assert it.fly_cm == Decimal("3")
    it = fill_item(_item(), "粘附框")
    assert "粘副框" in it.processes and it.frame_m is None
    it = fill_item(_item(), "单面贴膜")
    assert it.film_sides == 1
    it = fill_item(_item(), "贴保护膜")
    assert it.film_sides is None and "覆膜" in it.processes
    it = fill_item(_item(), "直角梯形")
    assert it.shape == "直梯"
    it = fill_item(_item(), "平行四边形")
    assert it.shape == "平行四边形"


def test_bend_radius_only_for_bent_glass_and_not_a_corner_radius():
    it = fill_item(_item("10超白弯钢"), "R1500")
    assert it.bend_radius == Decimal("1500")
    it = fill_item(_item("10超白钢化"), "R1500")
    assert it.bend_radius is None                          # 不弯不认
    it = fill_item(_item("10超白弯钢"), "倒圆角 R30")
    assert it.bend_radius is None                          # 几十的是圆角
    it = fill_item(_item("10超白弯钢"), "R≥4000")
    assert it.bend_radius == Decimal("4000")


def test_what_the_source_gave_is_not_overwritten():
    it = _item(holes=3, hole_dias=[Decimal("12")], shape="圆形", film_sides=1)
    it.status["holes"] = "图纸"
    fill_item(it, "打孔 5 个 孔径20 平行四边形 双面贴膜")
    assert it.holes == 3 and it.hole_dias == [Decimal("12")]
    assert it.shape == "圆形" and it.film_sides == 1
    assert it.status["holes"] == "图纸"
