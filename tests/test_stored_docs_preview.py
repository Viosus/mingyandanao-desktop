# -*- coding: utf-8 -*-
"""文件夹里已存的单据摆进「文件」页签下面那张预览（2026-11-23，`bll/inbox/stored_docs`）。

用户：「在整理界面可以直接修改输出的文件，包括文件名，然后在保存的时候可以直接把修改好的文件存进云文件夹，
并且在预览上也能看到」。锁的：
- 版式下拉里多出这一单已存的 Excel 单据（「已存：文件名」，新的在前；台账、图纸清单、已制合同、不是 xlsx 的不算）；
- 文件夹里有已存的单据、人没在这一单里挑过版式：先摆最新存的那一份——照文件本身读（只读、不标红、不经过模板），
  **不为它让整理功能再填一遍**；没有「存进本单」，那颗键叫「修改」、接到 Excel 页（按库里的编号）；
- 人挑了别的版式就照人的；换一个文件夹重新算；那一份内容换了（编号不变、指纹变）预览重读；
- 没有看价权限的账号不摆（存着的单据带着价钱）；不是这一单的、不在了的照实说。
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

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.inbox_builders import add_file, add_material, add_order  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _xlsx(path: Path, rows: list, formula: str = "") -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "合同"
    for r in rows:
        ws.append(r)
    if formula:
        ws["D2"] = formula
    wb.save(str(path))
    return path


def _store(conn, path: Path, order_id: int, doc_kind: str = "converted") -> int:
    from bll.store import stores

    fid = stores.register_export(conn, str(path), order_id=order_id, doc_kind=doc_kind)
    assert fid is not None
    return int(fid)


# ================================================================ bll

def test_choices_list_only_stored_excel_documents_newest_first() -> None:
    from bll.inbox import stored_docs

    rows = [
        {"id": 1, "doc_kind": "material_list", "src_path": r"D:\x\料单.xlsx", "created_at": "2026-11-20 10:00:00"},
        {"id": 2, "doc_kind": "converted", "src_path": r"D:\x\早的合同.xlsx", "created_at": "2026-11-21 10:00:00"},
        {"id": 3, "doc_kind": "export", "src_path": r"D:\x\晚的订单.xlsx", "created_at": "2026-11-22 10:00:00"},
        {"id": 4, "doc_kind": "converted", "src_path": r"D:\x\合同.pdf", "created_at": "2026-11-23 10:00:00"},
        {"id": 5, "doc_kind": "ledger", "src_path": r"D:\x\台账.xlsx", "created_at": "2026-11-23 10:00:00"},
        {"id": 6, "doc_kind": "drawing_sheets", "src_path": r"D:\x\图纸清单.xlsx", "created_at": "2026-11-23 10:00:00"},
    ]
    assert stored_docs.choices(rows) == [("file:3", "已存：晚的订单.xlsx"), ("file:2", "已存：早的合同.xlsx")]
    assert stored_docs.choices(rows, priced=False) == [], "没有看价权限不摆（存着的单据带着价钱）"
    assert stored_docs.file_id_of("file:3") == 3 and stored_docs.is_stored("file:3")
    assert stored_docs.file_id_of("contract") is None and not stored_docs.is_stored("file:x")
    assert stored_docs.stamp(rows) == ((3, ""), (2, ""))


def test_build_reads_the_stored_file_as_it_is(tmp_path) -> None:
    from bll.inbox import stored_docs
    from bll.store import db

    made = _xlsx(tmp_path / "261123甲公司.xlsx", [["需方：", "甲公司", "", ""], ["C001", 1200, 800, None]],
                 formula="=B2*C2/1000000")
    conn = db.connect(str(tmp_path / "s.db"))
    try:
        oid = add_order(conn, order_no="JX-S1")
        other = add_order(conn, order_no="JX-S2")
        fid = _store(conn, made, oid)
        pv = stored_docs.build(conn, oid, fid)
        assert pv.ok and pv.layout == "file:%d" % fid and pv.order_id == oid and pv.priced
        sheet = pv.sheets[0]
        texts = {pos: c.text for pos, c in sheet.cells.items()}
        assert texts[(0, 0)] == "需方：" and texts[(0, 1)] == "甲公司" and texts[(1, 1)] == "1200"
        assert texts[(1, 3)] == "0.96", "认得的公式照算"
        assert not any(c.editable or c.blank for c in sheet.cells.values()), "照文件本身摆：只读、不标红"
        assert pv.blanks == 0
        assert stored_docs.build(conn, other, fid).said == stored_docs.NOT_HERE, "不是这一单的不摆"
        assert stored_docs.build(conn, oid, 9999).said == stored_docs.NOT_HERE
        no_price = stored_docs.build(conn, oid, fid, priced=False)
        assert not no_price.ok and no_price.said == stored_docs.NO_PRICE
        conn.execute("UPDATE files SET doc_kind = 'contract_final' WHERE id = ?", (fid,))
        assert not stored_docs.build(conn, oid, fid).ok, "换了单据类型（放进了已制合同）就不算已存的单据"
    finally:
        conn.close()


# ================================================================ 资源页

@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity import inbox_board
    from bll.store import db as db_mod

    db_path = str(tmp_path / "stored_page.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    conn = real(db_path)
    oid = add_order(conn, order_no="JX-A", project="歇甲庄")
    fid = add_file(conn, oid, "A料单.xls", doc_kind="material_list")
    add_material(conn, oid, fid, [("6钢+12A+6钢", 1200, 800)])
    empty = add_order(conn, order_no="JX-B", project="没存过的那一单")
    made = _xlsx(tmp_path / "261123歇甲庄.xlsx", [["需方：", "人改过的甲公司"], ["C001", 1200]])
    stored = _store(conn, made, oid)
    conn.close()
    monkeypatch.setattr(inbox_board, "AUTO", False)
    from activity.orders_activity import OrdersActivity

    p = OrdersActivity()
    p._exec_dialogs = False          # noqa: SLF001 - 离屏不 exec
    p._confirm_dialogs = False       # noqa: SLF001
    p.oid, p.empty, p.stored, p.made, p.db_path = oid, empty, stored, made, db_path
    yield p
    p.inbox_board.shutdown()
    p.contract_drafts.shutdown()
    p.deleteLater()
    _app.processEvents()


def _open(page, oid=None) -> None:
    page.refresh()
    page.enter_folder(page.oid if oid is None else oid)
    _app.processEvents()
    page._preview_build(force=True)        # noqa: SLF001 - conftest 关着 AUTO，这里点名拼一次
    _app.processEvents()


def _rows(page) -> list:
    t = page._preview_view._table          # noqa: SLF001
    return [" | ".join(t.item(r, c).text() if t.item(r, c) else "" for c in range(t.columnCount()))
            for r in range(t.rowCount())]


def _titles(page) -> list:
    box = page._preview_view._layout_box   # noqa: SLF001
    return [box.itemText(i) for i in range(box.count())]


def test_a_folder_with_a_stored_document_shows_it_first(page, monkeypatch) -> None:
    wanted = []
    monkeypatch.setattr(page._drafts, "want", lambda *a, **k: wanted.append(a) or True)   # noqa: SLF001
    _open(page)
    view = page._preview_view                                  # noqa: SLF001
    key = f"file:{page.stored}"
    assert view.current_layout() == key == page._preview_layout   # noqa: SLF001
    assert _titles(page)[0] == "已存：261123歇甲庄.xlsx" and "订单" in _titles(page), "那几种版式照旧摆在后面"
    assert any("人改过的甲公司" in r for r in _rows(page)), "摆的就是存着的那份文件"
    assert view._save_btn.isHidden(), "它已经在文件夹里：没有「存进本单」"     # noqa: SLF001
    assert view._fill_btn.text() == "修改" and not view._fill_btn.isHidden()   # noqa: SLF001
    assert wanted == [], "不为已存的那一份让整理功能再填一遍"
    assert page._preview_save() == "眼前没有能存的预览。"                       # noqa: SLF001


def test_the_edit_key_opens_the_stored_file_in_the_excel_page(page) -> None:
    _open(page)
    went = []
    page.navigate.connect(lambda key, params: went.append((key, dict(params or {}))))
    page._preview_fill()                                       # noqa: SLF001 - 那颗键这时叫「修改」
    _app.processEvents()
    assert went and went[0][0] == "excel" and went[0][1]["file_id"] == page.stored


def test_picking_a_layout_is_respected_and_another_folder_starts_over(page) -> None:
    _open(page)
    view = page._preview_view                                  # noqa: SLF001
    page._on_preview_layout("contract")                        # noqa: SLF001 - 人自己挑了合同
    _app.processEvents()
    assert page._preview_layout == "contract" and any("需方：" in r for r in _rows(page))   # noqa: SLF001
    page._preview_build(force=True)                            # noqa: SLF001
    _app.processEvents()
    assert page._preview_layout == "contract", "人挑过了：不再替他换回最新存的那一份"        # noqa: SLF001
    assert not view._save_btn.isHidden()                       # noqa: SLF001
    page._on_preview_layout(f"file:{page.stored}")             # noqa: SLF001 - 再挑回已存的那一份
    _app.processEvents()
    assert page._preview_layout == f"file:{page.stored}"       # noqa: SLF001
    # 换到另一单（那一单没存过单据）：从合同看起，下拉里没有上一单的那一份
    page._set_list_view()                                      # noqa: SLF001
    _open(page, page.empty)
    assert page._preview_layout == "contract" and not any(t.startswith("已存：") for t in _titles(page))   # noqa: SLF001
    # 回到原来那一单：又先摆最新存的那一份
    page._set_list_view()                                      # noqa: SLF001
    _open(page)
    assert page._preview_layout == f"file:{page.stored}"       # noqa: SLF001


def test_the_preview_rereads_the_document_after_it_was_changed(page) -> None:
    """同一份文件人改过再存：编号不变、内容指纹变——预览那一把钥匙跟着变，重读出改过的内容。"""
    from bll.store import db, stores

    _open(page)
    before = page._preview_key(page.oid)                       # noqa: SLF001
    st = page.made.stat()
    _xlsx(page.made, [["需方：", "第二次改的乙公司"], ["C001", 1500]])
    os.utime(page.made, (st.st_atime + 60, st.st_mtime + 60))
    conn = db.connect()
    try:
        assert stores.update_export(conn, page.stored, str(page.made)) == "changed"
    finally:
        conn.close()
    page.refresh()
    _app.processEvents()
    assert page._preview_key(page.oid) != before               # noqa: SLF001
    page._preview_build()                                      # noqa: SLF001 - 不强拼：钥匙变了自己会重读
    _app.processEvents()
    assert any("第二次改的乙公司" in r for r in _rows(page))


def test_a_stored_document_that_is_gone_falls_back_to_the_contract(page) -> None:
    from bll.store import db

    _open(page)
    conn = db.connect()
    try:
        conn.execute("DELETE FROM files WHERE id = ?", (page.stored,))
        conn.commit()
    finally:
        conn.close()
    page.refresh()
    _app.processEvents()
    page._preview_build(force=True)                            # noqa: SLF001
    _app.processEvents()
    assert page._preview_layout == "contract" and not any(t.startswith("已存：") for t in _titles(page))   # noqa: SLF001


def test_an_account_without_price_access_is_not_shown_stored_documents(page, monkeypatch) -> None:
    from bll.auth import service

    monkeypatch.setattr(service, "can_see_price", lambda *a, **k: False)
    _open(page)
    assert page._preview_layout == "contract" and not any(t.startswith("已存：") for t in _titles(page))   # noqa: SLF001
