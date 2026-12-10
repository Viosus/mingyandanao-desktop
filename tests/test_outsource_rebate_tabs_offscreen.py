# -*- coding: utf-8 -*-
"""资源页文件夹里的「外协」「返利明细」两个页签（2026-12-07 用户第 8、6 条，离屏）。

锁的：
- 两个页签按一单看：进文件夹亮出来、范围视图里藏着；返利明细没有看价权限不摆；
- 「放入外协」= 登记档案（不解析）、单据类型外协资料、挂在这一单上、发给挑的那几位；它不在「文件」页签里；
  「给谁看」那一列写着发给了谁；缺省给哪几位 = 这一单上一次发的那几位；「移出外协」收回外协可见、改回未分类、回到「文件」；
  「文件」页签右键「移到 ▸ 外协」；没有「外发给外协」能力时三颗键不摆、硬调只说原因；停在「外协」页签上拖进来放进外协；
- 返利明细进这个页签才读、照这一单的明细带出、改一格当场重算、存了再进照存着的、加一行 / 删行、下载出 xlsx。
导入与读写在 `upload_tasks.SYNC` 下当场跑完。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _settle(n: int = 3) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _page(monkeypatch, tmp_path):
    from bll.store import db as db_mod
    from tests.inbox_builders import add_file, add_material, add_order

    db_path = str(tmp_path / "tabs.db")
    conn = db_mod.connect(db_path)
    oid = add_order(conn, contract_no="JX-W1", customer="某某玻璃有限公司", project="某某项目")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6超白钢+12A+6超白钢", 1200, 2400)])
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    page.refresh()
    _settle()
    return page, oid, db_path


def _visible(page, key: str) -> bool:
    from activity.orders_activity import _FOLDER_TABS

    return page._folder_tabs.isTabVisible(_FOLDER_TABS.index(key))     # noqa: SLF001


def _rows(db_path, sql: str, args=()) -> list[tuple]:
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    try:
        return [tuple(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def _local_file(tmp_path, name: str) -> str:
    p = tmp_path / name
    p.write_bytes(b"%PDF-1.4\n%fake\n" + name.encode("utf-8"))
    return str(p)


# ---------------------------------------------------------------- 外协

def test_both_tabs_show_inside_a_folder_and_hide_in_the_scope_view(monkeypatch, tmp_path) -> None:
    page, oid, _db = _page(monkeypatch, tmp_path)
    page.enter_folder(oid)
    _settle()
    assert _visible(page, "outsource") and _visible(page, "rebate")
    page.enter_scope_view()
    _settle()
    assert not _visible(page, "outsource") and not _visible(page, "rebate")


def test_putting_files_into_outsource_shares_them_and_keeps_them_out_of_the_files_tab(monkeypatch, tmp_path) -> None:
    page, oid, db_path = _page(monkeypatch, tmp_path)
    page.enter_folder(oid)
    _settle()
    said = page.import_outsource_files([_local_file(tmp_path, "外协图纸.pdf")], users=["czwds"])
    _settle()
    assert "已放入外协 1 份" in said and "发给 1 个外协" in said, said
    got = _rows(db_path, "SELECT id, order_id, doc_kind FROM files WHERE src_path LIKE ?", ("%外协图纸.pdf",))
    assert len(got) == 1 and got[0][1:] == (oid, "outsource_file")
    fid = got[0][0]
    assert _rows(db_path, "SELECT form_key FROM form_drafts WHERE order_id = ?", (oid,)) == \
        [(f"outsource-share:czwds:{fid}",)]
    assert page.current_section() == "outsource"
    table = page._outsource_table                                   # noqa: SLF001
    assert table.rowCount() == 1 and table.item(0, 0).text() == "外协图纸.pdf" and table.item(0, 3).text() == "czwds"
    assert "外协图纸.pdf" not in [f.get("file_name") for f in page._files]   # noqa: SLF001
    assert page._outsource_last == ["czwds"]                        # noqa: SLF001 - 下次缺省勾他


def test_moving_files_in_and_out_of_outsource(monkeypatch, tmp_path) -> None:
    page, oid, db_path = _page(monkeypatch, tmp_path)
    page.enter_folder(oid)
    _settle()
    row = next(f for f in page._files if f.get("file_name") == "料单.xls")       # noqa: SLF001
    said = page.move_into_outsource([row], users=["czwds", "czzy"])
    _settle()
    assert "已挪进外协 1 份" in said and "发给 2 个外协" in said, said
    assert _rows(db_path, "SELECT doc_kind FROM files WHERE id = ?", (row["id"],)) == [("outsource_file",)]
    assert [f["file_name"] for f in page._outsource_files] == ["料单.xls"]       # noqa: SLF001
    said = page.move_out_of_outsource(page._outsource_files)                      # noqa: SLF001
    _settle()
    assert said.startswith("已移出外协 1 份"), said
    assert _rows(db_path, "SELECT doc_kind FROM files WHERE id = ?", (row["id"],)) == [("unknown",)]
    assert _rows(db_path, "SELECT COUNT(*) FROM form_drafts WHERE order_id = ? AND form_key LIKE 'outsource-share:%'",
                 (oid,)) == [(0,)]
    assert page._outsource_files == []                                            # noqa: SLF001
    assert "料单.xls" in [f.get("file_name") for f in page._files]                # noqa: SLF001


def test_the_files_tab_menu_offers_move_to_outsource(monkeypatch, tmp_path) -> None:
    from bll.widgets import folder_text

    page, oid, _db = _page(monkeypatch, tmp_path)
    page.enter_folder(oid)
    _settle()
    from PySide6.QtWidgets import QMenu

    menu = QMenu()
    page._add_move_actions(menu, [page._files[0]], here="files")                  # noqa: SLF001
    # 按标题找子菜单（PySide2 上从临时 QAction 取 `a.menu()` 会失效，见 test_files_send_and_preview_offscreen._sub）
    moves = next(m for m in menu.findChildren(QMenu) if m.title() == folder_text.MOVE_TO)
    assert folder_text.MOVE_OUTSOURCE in [a.text() for a in moves.actions()]
    menu.deleteLater()


def test_without_share_out_the_buttons_are_gone_and_calls_say_why(monkeypatch, tmp_path) -> None:
    from bll.auth import caps
    from bll.store import outsource_tab

    page, oid, db_path = _page(monkeypatch, tmp_path)
    monkeypatch.setattr(caps, "has", lambda cap, ident=None: cap != caps.SHARE_OUT)
    page._apply_features()                                                        # noqa: SLF001
    page.enter_folder(oid)
    _settle()
    assert not page._outsource_put_btn.isVisibleTo(page)                          # noqa: SLF001
    said = page.import_outsource_files([_local_file(tmp_path, "x.pdf")], users=["czwds"])
    assert said == outsource_tab.NOT_ALLOWED_SAID
    assert _rows(db_path, "SELECT COUNT(*) FROM files WHERE src_path LIKE ?", ("%x.pdf",)) == [(0,)]


def test_dropping_on_the_outsource_tab_puts_files_into_outsource(monkeypatch, tmp_path) -> None:
    page, oid, db_path = _page(monkeypatch, tmp_path)
    page.enter_folder(oid)
    page.show_section("外协")
    _settle()
    asked: list = []
    monkeypatch.setattr(page, "_ask_outsourcers", lambda people, picked: asked.append(list(picked)) or ["czwds"])
    monkeypatch.setattr(page, "_with_outsourcers", lambda then: then([]))
    page.on_files_dropped([_local_file(tmp_path, "拖进来的.pdf")])
    _settle()
    got = _rows(db_path, "SELECT doc_kind FROM files WHERE src_path LIKE ?", ("%拖进来的.pdf",))
    assert got == [("outsource_file",)]
    assert asked == [], "本公司一个外协人员都没有时不弹挑人那一扇，照样放进来"
    assert page._hint.text().endswith("这家公司还没有外协人员。")                  # noqa: SLF001


# ---------------------------------------------------------------- 返利明细

def test_the_rebate_tab_reads_when_shown_and_recomputes_while_editing(monkeypatch, tmp_path) -> None:
    from bll import exports_order
    from bll import rebate_form as rf

    page, oid, db_path = _page(monkeypatch, tmp_path)
    monkeypatch.setattr(exports_order, "collect_order_sheet", lambda c, o: (
        {"items": [{"product_config": "6mm白玻钢化", "height_mm": 3356.0, "width_mm": 782.0, "qty": 1,
                    "unit_price": 675}]}, []))
    page.enter_folder(oid)
    _settle()
    tab = page._rebate_tab                                                         # noqa: SLF001
    assert tab._rebate is None, "进文件夹那一趟不读返利明细"                       # noqa: SLF001
    page.show_section("返利明细")
    _settle()
    table = tab._table                                                             # noqa: SLF001
    assert table.rowCount() == 1 and table.item(0, 0).text() == "6mm白玻钢化"
    assert table.item(0, 4).text() == "2.6244" and table.item(0, 7).text() == ""
    assert tab._note.text() == rf.FROM_ORDER                                       # noqa: SLF001
    assert tab._customer.text() == "某某玻璃有限公司"                               # noqa: SLF001
    table.item(0, 6).setText("155")                                                # 人填返利单价
    _settle()
    assert table.item(0, 7).text() == "406.78" and "返利总计 406.78" in tab._totals.text()   # noqa: SLF001
    tab._save_now()                                                                # noqa: SLF001 - 不等计时器
    _settle()
    stored = _rows(db_path, "SELECT values_json FROM form_drafts WHERE form_key = ? AND order_id = ?",
                   (rf.FORM_KEY, oid))
    assert len(stored) == 1 and '"rebate_price": "155"' in stored[0][0]
    tab.add_row()
    assert table.rowCount() == 2
    tab.drop_rows([1])
    assert table.rowCount() == 1
    out = tmp_path / "下载的.xlsx"
    said = tab.download(str(out))
    assert out.is_file() and said.startswith("已存到"), said
    # 换一单再回来：照存着的那一张
    page.leave_folder()
    page.enter_folder(oid)
    page.show_section("rebate")
    _settle()
    assert tab._rebate.edited and table.item(0, 6).text() == "155"                 # noqa: SLF001


def test_the_rebate_tab_is_hidden_without_price_permission(monkeypatch, tmp_path) -> None:
    from bll import rebate_form as rf

    page, oid, _db = _page(monkeypatch, tmp_path)
    monkeypatch.setattr(rf, "price_ok", lambda: False)
    page.enter_folder(oid)
    _settle()
    assert not _visible(page, "rebate") and _visible(page, "outsource")
    assert page.show_section("rebate") == rf.NO_PRICE_SAID


def test_rebuild_throws_away_the_saved_form(monkeypatch, tmp_path) -> None:
    from bll import exports_order
    from bll import rebate_form as rf

    page, oid, db_path = _page(monkeypatch, tmp_path)
    monkeypatch.setattr(exports_order, "collect_order_sheet", lambda c, o: (
        {"items": [{"product_config": "A", "height_mm": 1000.0, "width_mm": 1000.0, "qty": 1, "unit_price": 1}]}, []))
    page.enter_folder(oid)
    page.show_section("rebate")
    _settle()
    tab = page._rebate_tab                                                         # noqa: SLF001
    tab._table.item(0, 0).setText("改过的名字")                                    # noqa: SLF001
    tab._save_now()                                                                # noqa: SLF001
    _settle()
    said = tab.rebuild()
    _settle()
    assert said == rf.REBUILT and tab._table.item(0, 0).text() == "A"              # noqa: SLF001
    assert _rows(db_path, "SELECT COUNT(*) FROM form_drafts WHERE form_key = ?", (rf.FORM_KEY,)) == [(0,)]
