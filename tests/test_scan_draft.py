"""扫描件识别草稿（2026-11-21 用户拍板「导入时能读，识别后逐格核对再入库」）：`bll/formats/scan_draft.py`。

- JSON 往返：行、格、勾选、问题原样回来；needs_review 恒 True、有问题的行读回来照样勾不上；
- 按文件编号 / 按路径找草稿、存完核对删掉；
- 识别那道闸：模型没配（测试里恒 mock）不读文件、不叫模型，照实说为什么；
- 导入一条路：识别出 N 行 → 回执接一句、草稿挂在文件编号下；没认出 → 回执照旧。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import scan_draft  # noqa: E402
from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable  # noqa: E402


def _table():
    return ScanTable(source_path="D:/x/扫描料单.pdf", note="料单 2 行（第 1 页）", issues=["整表合计对不上"],
                     rows=[
                         ScanRow(index=0, cells={"glass_no": ScanCell(key="glass_no", raw="BL-01"),
                                                 "width_mm": ScanCell(key="width_mm", raw="1,200"),
                                                 "qty": ScanCell(key="qty", raw="3")},
                                 selected=True),
                         ScanRow(index=1, issues=["宽没读出来"],
                                 cells={"glass_no": ScanCell(key="glass_no", raw="BL-02")},
                                 selected=False),
                         ScanRow(index=2, is_total=True,
                                 cells={"total_area_m2": ScanCell(key="total_area_m2", raw="4.8")}),
                     ])


@pytest.fixture
def conn(tmp_path):
    from bll.store import db

    c = db.connect(str(tmp_path / "draft.db"))
    yield c
    c.close()


def test_draft_round_trip_keeps_rows_and_gates(conn):
    scan_draft.save(conn, 7, _table(), order_id=3)
    back = scan_draft.load(conn, 7)
    assert back is not None and back.source_path == "D:/x/扫描料单.pdf"
    assert back.note == "料单 2 行（第 1 页）" and back.issues == ["整表合计对不上"]
    rows = back.rows
    assert [r.index for r in rows] == [0, 1, 2]
    assert rows[0].selected and rows[0].get("glass_no") == "BL-01" and rows[0].get("width_mm") == "1,200"
    assert rows[0].cells["qty"].confidence == "low"
    assert all(c.needs_review for r in rows for c in r.cells.values()), "needs_review 恒 True"
    assert not rows[1].selected and rows[1].issues == ["宽没读出来"]
    assert rows[2].is_total and back.total_row is rows[2]


def test_an_issue_row_saved_as_selected_comes_back_unselected(conn):
    """护栏不靠存的时候：草稿里就算写勾上了，有问题的行读回来照样勾不上（`sync_selection`）。"""
    table = _table()
    table.rows[1].selected = True           # 模拟一份坏草稿
    scan_draft.save(conn, 9, table)
    back = scan_draft.load(conn, 9)
    assert not back.rows[1].selected


def test_load_for_finds_by_path_and_delete_for_clears(conn):
    cur = conn.execute("INSERT INTO files(kind, doc_kind, src_path, sha256, order_id)"
                       " VALUES('pdf_scan','material_list',?,?, 3)", ("D:/x/扫描料单.pdf", "abc"))
    fid = int(cur.lastrowid)
    conn.commit()
    scan_draft.save(conn, fid, _table(), order_id=3)
    assert scan_draft.load_for(conn, "D:/x/扫描料单.pdf").rows
    assert scan_draft.load_for(conn, "D:/别的.pdf") is None
    scan_draft.delete_for(conn, "D:/x/扫描料单.pdf")
    assert scan_draft.load(conn, fid) is None
    assert scan_draft.load_for(conn, "D:/x/扫描料单.pdf") is None


def test_recognize_says_why_when_vision_is_unready(tmp_path):
    """测试里模型配置恒 mock（conftest）：不读文件、不叫模型，照实说为什么。"""
    png = tmp_path / "料单.png"
    png.write_bytes(b"\x89PNG fake")
    table, said = scan_draft.recognize(png, fmt="image")
    assert table is None and said == "现在是演示模式，不调视觉模型。"


def test_import_of_a_scan_saves_a_draft_and_says_so(conn, tmp_path, monkeypatch):
    """导入一张图片：登记档案之外，识别出的料单行存成草稿、回执接一句（2026-11-21）。"""
    from bll.sources import importer

    monkeypatch.setattr(scan_draft, "recognize", lambda path, **kw: (_table(), "料单 2 行"))
    png = tmp_path / "手写料单.png"
    png.write_bytes(b"\x89PNG fake")
    res = importer.import_file(conn, png, parse=True)
    assert res.ok and res.file_id is not None
    assert "已登记档案，读出 2 行料单存进草稿" in res.message
    assert "其中 1 行自检有疑问" in res.message
    back = scan_draft.load(conn, res.file_id)
    assert back is not None
    assert back.rows[0].get("glass_no") == "BL-01"


def test_import_keeps_the_old_saying_when_recognition_finds_nothing(conn, tmp_path, monkeypatch):
    from bll.sources import importer

    monkeypatch.setattr(scan_draft, "recognize", lambda path, **kw: (None, "模型没认出料单表格。"))
    png = tmp_path / "不是料单.png"
    png.write_bytes(b"\x89PNG fake")
    res = importer.import_file(conn, png, parse=True)
    assert "不能自动入库" in res.message and "只登记了档案" in res.message
    assert "存进草稿" not in res.message
