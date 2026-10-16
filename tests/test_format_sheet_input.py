"""格式页吃 Excel（2026-09-16 用户「xls 需要能提取内容啊，需要能从 xls 转格式啊」）。

锁四件事：
① `sheet_scan.read_sheet_table`：厂里自己开的订单版式 xlsx → ScanTable，值逐格原文、
   没问题的行已勾选、合计行进来了、**不 import 模型**；
② 自检 `verbatim=True`：编号为空不算问题、库内比对不跑（新单的新配置不会被标成可疑）；
   编号重复照样抓（冠鲁那单 BL-503 写两遍那类）；面积算术用核对规则 area-formula 自己的容差
   （2026-10-04），算不平的行不默认勾上；
③ 格式页拖进 xlsx：读出行数、无问题时不弹核对窗（`_reviewed_for` 已记）、
   料单四条出口可用、「料单转 Excel」真能导出；
④ 拖进不认识的后缀仍然收进框，但话要说清。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

openpyxl = pytest.importorskip("openpyxl")

from tests.test_piece_table import _order_sheet  # noqa: E402


def test_sheet_scan_reads_factory_order_sheet(tmp_path) -> None:
    from bll.parsers.sheet_scan import read_sheet_table

    path = _order_sheet(tmp_path / "订单.xlsx")
    table = read_sheet_table(path)
    assert len(table.detail_rows) == 3
    first = table.detail_rows[0]
    assert first.get("width_mm") == "1415" and first.get("height_mm") == "3130"   # 1415.0 → 1415
    assert first.get("qty") == "2" and first.get("total_area_m2") == "8.8579"
    assert first.get("product_config") == "19mm超白钢化"
    assert first.get("glass_no") == ""                        # 订单版首列本来就空，不是问题
    assert all(r.selected for r in table.detail_rows), [r.issues for r in table.detail_rows]
    assert table.total_row is not None and table.total_row.get("qty") == "5"
    assert "从 Excel 直接读出 3 行" in table.note and "模型" not in table.note   # 2026-10-15 不讲经没经过模型


def test_sheet_scan_module_never_touches_the_model() -> None:
    import re

    src = (ROOT / "bll" / "parsers" / "sheet_scan.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\s+bll\.ai\b", src, re.M)
    assert "llm_client" not in src


def test_sheet_scan_says_why_when_unreadable(tmp_path) -> None:
    from bll.parsers.sheet_scan import read_sheet_table

    missing = read_sheet_table(tmp_path / "没有.xlsx")
    assert not missing.rows and "找不到" in missing.note
    wb = openpyxl.Workbook()
    wb.active.append(["随便", "两列"])
    wb.active.append(["a", "b"])
    plain = tmp_path / "普通表.xlsx"
    wb.save(plain)
    t = read_sheet_table(plain)
    assert not t.rows and "没读出逐片明细" in t.note


def test_verbatim_selfcheck_skips_db_and_empty_glass_no(tmp_path) -> None:
    from bll.parsers.scan_selfcheck import selfcheck
    from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable
    from bll.store import db as db_mod

    def _row(i: int, no: str, cfg: str = "6+12A+6") -> ScanRow:
        r = ScanRow(index=i)
        for k, v in (("glass_no", no), ("product_config", cfg), ("width_mm", "1000"),
                     ("height_mm", "500"), ("qty", "2"), ("total_area_m2", "1")):
            if v:
                r.cells[k] = ScanCell(key=k, raw=v)
        return r

    conn = db_mod.connect(str(tmp_path / "t.db"))
    try:
        conn.execute("INSERT INTO material_lines (material_list_id, glass_no, product_config)"
                     " VALUES (1, 'X', '8mm钢化')")
        conn.commit()
        table = ScanTable(rows=[_row(0, ""), _row(1, "A"), _row(2, "A")])
        selfcheck(table, conn=conn, verbatim=True)
    finally:
        conn.close()
    assert table.rows[0].issues == []                                 # 编号空、配置库里没见过：都不算
    assert table.rows[1].issues == []
    assert any("重复" in s for s in table.rows[2].issues)             # 重复照样抓



def test_sheet_rows_whose_area_does_not_add_up_are_not_pre_ticked(tmp_path) -> None:
    """2026-10-04 第五波：Excel 那条路的行没问题就默认勾上、能直接存成本单料单或导出。
    订单版式没有单件面积那一格，核对规则 area-formula 不核这一行（它要单件面积）；自检拿 宽×高×数量
    核行总面积，容差取「规则有单件那一格时最多能放过的差」：line_total_tol + 数量 × material_piece_tol
    = 0.01 + 2 × 0.001 = 0.012㎡。3130×1415×2 = 8.8579㎡，表上写成 8.90（差 0.042㎡，不到 1%）：
    单件面积不管写成多少，规则都放不过它；原先自检按 max(0.01㎡, 1%) 放过、默认勾上。"""
    from bll.parsers.sheet_scan import read_sheet_table

    path = _order_sheet(tmp_path / "订单.xlsx")
    wb = openpyxl.load_workbook(path)
    ws = wb.active
    assert ws.cell(row=6, column=6).value == 8.8579
    ws.cell(row=6, column=6).value = 8.90
    wb.save(path)
    table = read_sheet_table(path)
    first, *rest = table.detail_rows
    assert first.selected is False and any("总面积对不上" in t for t in first.issues), first.issues
    assert all(r.selected for r in rest), [r.issues for r in rest]
    assert "自检 1 行有问题" in table.note

def _page(monkeypatch, tmp_path):
    from tests.test_format_rework_offscreen import _page as build

    return build(monkeypatch, tmp_path)


def test_format_page_takes_xlsx_and_exports_without_review(monkeypatch, tmp_path) -> None:
    page, _db = _page(monkeypatch, tmp_path)
    path = _order_sheet(tmp_path / "订单.xlsx")
    said = page.open_path(str(path))
    assert "3 行" in said and "模型" not in said
    assert page._table_data is not None and len(page._table_data.detail_rows) == 3  # noqa: SLF001
    assert page._reviewed_for == str(path)                                          # noqa: SLF001
    assert page._grid.rowCount() == 3                                               # noqa: SLF001
    for key in ("pdf", "xlsx", "docx", "dxf"):
        assert page._convert_blocked(key) == "", key                                # noqa: SLF001
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("xlsx"))               # noqa: SLF001
    page._on_confirm()                                                              # noqa: SLF001
    products = page._product_rows                                                   # noqa: SLF001
    assert products and products[-1]["src_path"].endswith(".xlsx")
    assert Path(products[-1]["src_path"]).is_file()


def test_editing_a_cell_of_an_excel_table_rechecks_it_the_excel_way(monkeypatch, tmp_path) -> None:
    """2026-10-04 第五波合并：Excel 读进来的表改一格，复检照读进来时那条路（verbatim）跑。
    原先改一格就一律按视觉识别那条路复检：厂里订单版首列本来就空的编号被标「玻璃编号没读出来」、
    整行勾掉，还在界面线程上开一次库去做库内比对（verbatim 本来就不做）。"""
    from PySide6.QtCore import Qt

    from bll.parsers.scan_table import COLUMNS
    from bll.store import db as db_mod

    page, _db = _page(monkeypatch, tmp_path)
    page.open_path(str(_order_sheet(tmp_path / "订单.xlsx")))
    rows = page._table_data.detail_rows                                             # noqa: SLF001
    assert rows[0].get("glass_no") == "" and all(r.selected for r in rows)

    opened: list = []
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda *a, **k: (opened.append(1), real(*a, **k))[1])
    col = 1 + [k for k, _zh in COLUMNS].index("remark")
    page._grid.item(1, col).setText("改过的备注")                                    # noqa: SLF001
    assert rows[1].get("remark") == "改过的备注"
    assert rows[0].issues == [] and rows[0].selected, rows[0].issues
    assert page._grid.item(0, 0).checkState() == Qt.CheckState.Checked              # noqa: SLF001
    assert opened == [], "复检 Excel 读进来的表不该在界面线程上开库"


def test_a_recognized_table_is_never_rechecked_the_excel_way(monkeypatch, tmp_path) -> None:
    """反过来：识别出来的表（视觉那条路）改一格，复检照旧按视觉那条路——编号为空照样要标。
    `_table_verbatim` 按对象认，换成识别出来的表就自然不算 Excel 那一张了。"""
    from bll.parsers.scan_table import COLUMNS

    page, _db = _page(monkeypatch, tmp_path)
    page.open_path(str(_order_sheet(tmp_path / "订单.xlsx")))
    from bll.parsers.sheet_scan import read_sheet_table

    seen = read_sheet_table(_order_sheet(tmp_path / "另一份.xlsx"))                    # 一张「识别」回来的表
    page._on_recognized(seen, "")                                                   # noqa: SLF001
    assert not page._table_verbatim                                                 # noqa: SLF001
    col = 1 + [k for k, _zh in COLUMNS].index("remark")
    page._grid.item(1, col).setText("改过的备注")                                    # noqa: SLF001
    first = page._table_data.detail_rows[0]                                         # noqa: SLF001
    assert any("玻璃编号没读出来" in t for t in first.issues), first.issues
    assert not first.selected


def test_sheet_hint_says_only_what_was_read(monkeypatch, tmp_path) -> None:
    """放进 Excel 之后那句话只说读出了什么（2026-09-28 铁律 12）：原先后面接着
    「在「转成什么格式」里选一种、点「确认转换」就直接转…」那段下一步，删了。"""
    page, _db = _page(monkeypatch, tmp_path)
    said = page.open_path(str(_order_sheet(tmp_path / "订单.xlsx")))
    assert "3 行" in said and "模型" not in said, said
    for tail in ("「转成什么格式」", "「确认转换」", "中间"):
        assert tail not in said, said
    assert page._hint.text() == said                                                # noqa: SLF001


def test_format_page_unknown_suffix_is_kept_but_explained(monkeypatch, tmp_path) -> None:
    page, _db = _page(monkeypatch, tmp_path)
    weird = tmp_path / "东西.zzz"
    weird.write_bytes(bytes(range(256)) * 4)      # 真认不出的：二进制垃圾（内容是文字的会被读出来）
    said = page.open_path(str(weird))
    assert "还不会读" in said or "认不出" in said
    assert page._convert_blocked("text")                                            # noqa: SLF001
    txt = tmp_path / "说明.txt"
    txt.write_text("一行字", encoding="utf-8")
    said = page.open_path(str(txt))
    assert "已收进" in said and "提取文字" not in said, said
    assert page._convert_blocked("text") == ""                                      # noqa: SLF001
    assert page._convert_blocked("xlsx") == ""                                      # noqa: SLF001
    assert page._convert_blocked("pdf") == ""                                       # noqa: SLF001
