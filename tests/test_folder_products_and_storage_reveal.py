# -*- coding: utf-8 -*-
"""2026-11-23 用户一句话里的两件小的：

1. 「现在转好的文件存进云文件夹之后只在预览能看到，我需要能在文件界面也能看到」——文件夹「文件」页签 2026-11-21 起
   列本系统出的产物，但只有进文件夹那一趟传了 `FOLDER_SKIP_KINDS`，**整页刷新那一条没传**：预览「存进本单」之后、
   从整理页回来之后都走整页刷新，刚存的那一份就从列表里没了。锁：开着文件夹时每一条列文件的路都列产物；
   已制合同照旧只在专门那一页签；列表层 / 范围视图照旧不列产物。
2. 「现在还是没法在设置里面改数据库的位置，并且能直接在文件管理器里reveal」——设置页那一组改叫「存储位置」，
   「更换存储位置…」挪到面板最上面，旁边一颗「在文件管理器中显示」（`storage_move.reveal`：打开数据存放的文件夹、
   库在里面就选中它；文件夹不在只说不在、不替人建）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _settle(n: int = 3) -> None:
    for _ in range(n):
        QApplication.processEvents()


# ================================================================ 一：文件夹「文件」页签每一条路都列产物

def _orders_page(monkeypatch, tmp_path):
    from bll.store import db as db_mod
    from tests.inbox_builders import add_file, add_order

    db_path = str(tmp_path / "folder.db")
    conn = db_mod.connect(db_path)
    oid = add_order(conn, contract_no="JX-P1", customer="山东冠鲁玻璃", project="歇甲庄")
    add_file(conn, oid, "冠鲁料单.xls", doc_kind="material_list")
    add_file(conn, oid, "261123山东冠鲁玻璃.xlsx", doc_kind="converted")        # 整理页 / 预览存进来的那一份
    add_file(conn, oid, "已签的合同.pdf", doc_kind="contract_final")
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    page.refresh()
    _settle()
    return page, oid


def _names(page) -> list[str]:
    from bll.ai.tools import name_of

    return sorted(name_of(f) for f in page._files)       # noqa: SLF001


def test_a_stored_product_stays_listed_after_a_full_refresh(monkeypatch, tmp_path) -> None:
    page, oid = _orders_page(monkeypatch, tmp_path)
    try:
        page.enter_folder(oid)
        _settle()
        want = ["261123山东冠鲁玻璃.xlsx", "冠鲁料单.xls"]
        assert _names(page) == want, "进文件夹那一趟：产物照列，已制合同只在专门那一页签"
        page.refresh()                 # 预览「存进本单」之后、从整理页回来之后走的都是这一条
        _settle()
        assert _names(page) == want, "整页刷新之后存进来的那一份还在「文件」页签里"
        got = page._folder_only_data(__import__("bll.store.db", fromlist=["connect"]).connect())   # noqa: SLF001
        overview = got[0]
        assert sorted(Path(str(f.get("src_path"))).name for f in overview["files"]) == want, "检索栏写错时单列的那一条也一样"
    finally:
        page.close()
        page.deleteLater()


def test_the_list_layer_still_leaves_products_out(monkeypatch, tmp_path) -> None:
    """不在某一单的文件夹里（列表层 / 范围视图）：照老口径不列本系统出的产物。"""
    page, _oid = _orders_page(monkeypatch, tmp_path)
    try:
        assert page._folder_skip_kinds() is None                 # noqa: SLF001
        assert "261123山东冠鲁玻璃.xlsx" not in _names(page)
    finally:
        page.close()
        page.deleteLater()


# ================================================================ 二：设置页「存储位置」与「在文件管理器中显示」

def test_reveal_selects_the_database_or_opens_the_folder(tmp_path, monkeypatch) -> None:
    from bll import storage_move

    calls: list = []
    monkeypatch.setattr(storage_move, "REVEAL_ENABLED", True)
    monkeypatch.setattr(storage_move, "_spawn", lambda argv: calls.append(list(argv)))
    root = tmp_path / "数据"
    ok, said = storage_move.reveal(root)
    assert not ok and said == f"「{root}」不在这台电脑上。" and calls == []
    assert not root.exists(), "文件夹不在只说不在，不替人建（2026-09-11 那次事故）"
    root.mkdir()
    ok, said = storage_move.reveal(root)
    assert ok and said == f"已在文件管理器中显示「{root}」。"
    assert calls[-1][-1] == str(root) and "/select," not in calls[-1], "库还没建：只打开文件夹"
    (root / "erpf.db").write_bytes(b"")
    storage_move.reveal(root)
    if os.name == "nt":
        assert calls[-1][-2:] == ["/select,", str(root / "erpf.db")], "库在里面：打开文件夹并选中它"
        assert Path(calls[-1][0]).name.lower() == "explorer.exe"


def test_reveal_does_not_launch_anything_under_test(tmp_path, monkeypatch) -> None:
    from bll import storage_move

    assert storage_move.REVEAL_ENABLED is False, "测试全程不起资源管理器（conftest 会话级）"
    monkeypatch.setattr(storage_move, "_spawn", lambda argv: (_ for _ in ()).throw(AssertionError("不该起外部程序")))
    assert storage_move.reveal(tmp_path)[0] is True


def test_reveal_says_why_when_the_file_manager_will_not_start(tmp_path, monkeypatch) -> None:
    from bll import storage_move

    def boom(argv):
        raise OSError(2, "No such file or directory")

    monkeypatch.setattr(storage_move, "REVEAL_ENABLED", True)
    monkeypatch.setattr(storage_move, "_spawn", boom)
    ok, said = storage_move.reveal(tmp_path)
    assert not ok and said.startswith("打不开文件管理器：") and "Errno" not in said


def test_the_settings_group_is_called_storage_and_leads_with_both_buttons(tmp_path, monkeypatch) -> None:
    import bll.config as cfg_mod
    from activity.settings_activity import _SECTIONS, SettingsActivity
    from bll import storage_move
    from bll.auth import features

    assert dict(_SECTIONS)["advanced"] == "存储位置", "左边那一项叫「存储位置」（key 不变）"
    assert dict(dict((p.key, p.subs) for p in features.PAGES)["settings"])["settings.advanced"] == "存储位置"
    root = tmp_path / "数据盘"
    root.mkdir()
    monkeypatch.setattr(cfg_mod, "_data_root", lambda: root)
    seen: list = []
    monkeypatch.setattr(storage_move, "reveal", lambda *a: (seen.append(a) or True, "已在文件管理器中显示。"))
    page = SettingsActivity()
    try:
        page.show()
        page.show_section("advanced")
        _settle()
        move = page.findChild(QPushButton, "storageMoveBtn")
        reveal = page.findChild(QPushButton, "storageRevealBtn")
        assert move is not None and move.text() == "更换存储位置…" and move.isVisible()
        assert reveal is not None and reveal.text() == "在文件管理器中显示" and reveal.isVisible()
        assert reveal.toolTip() == "" and move.toolTip() == ""
        grid_top = min(page._advanced_grid.itemAt(i).widget().mapTo(page, page.rect().topLeft()).y()   # noqa: SLF001
                       for i in range(page._advanced_grid.count()))                                      # noqa: SLF001
        assert move.mapTo(page, move.rect().topLeft()).y() < grid_top, "那一排摆在那几行路径的上面"
        reveal.click()
        assert seen == [()] and page._hint.text() == "已在文件管理器中显示。"     # noqa: SLF001
    finally:
        page.close()
        page.deleteLater()
