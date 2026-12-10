"""明言AI 做出来的那份文件能「存进文件夹」（离屏，2026-12-03）。

用户报「使用了明言大脑自带的 AI 规则维护功能，却没能把改好的文件真正上传进文件夹」：「优化转换规则 / 总结规则」里试转出来的
那一份只落本机缓存、不登记不挂单，卡片上只有「打开」。现在卡片上多一颗「存进文件夹」，点了弹「存进本单 / 存进已有文件夹 /
新建文件夹」（同整理页右栏那一颗），存走 `to_folder.put_all_into_folder`：
- 没有编号的（试转那一份）当「转出来的文件」交，单据类型 converted；
- 有编号的（转格式登记过的）当「框里的库里文件」交，按编号归过去、不另登记一行。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from bll.widgets import format_text as ft  # noqa: E402
from ui.widgets.file_drop import FileResultCard  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _page(tmp_path):
    from activity.chat_activity import ChatActivity
    from bll.store import db

    db.connect(str(tmp_path / "c.db")).close()
    page = ChatActivity()
    page._exec_dialogs = False  # noqa: SLF001 - 离屏不弹模态
    return page


def _card(page, tmp_path, *, file_id=None) -> tuple[FileResultCard, Path]:
    out = tmp_path / "玻璃明细_照现有规则.xlsx"
    out.write_text("x", encoding="utf-8")
    page._on_file_ready({"file_id": file_id, "name": out.name, "path": str(out),  # noqa: SLF001
                         "note": "照现有规则转的，没存进库"})
    layout = page._messages  # noqa: SLF001
    cards = [layout.itemAt(i).widget() for i in range(layout.count())
             if isinstance(layout.itemAt(i).widget(), FileResultCard)]
    assert len(cards) == 1
    return cards[0], out


def _said(card) -> str:
    return "\n".join(lab.text() for lab in card.findChildren(QLabel))


def _fake_store(monkeypatch, calls: list):
    from bll.formats import to_folder

    def fake(conn, files, made, *, order_id=None, new_order=None, sheets=None, progress=None):
        calls.append({"files": list(files), "made": list(made), "order_id": order_id, "new_order": new_order})
        return to_folder.Packed(True, "已存进订单号「JX260101001」的文件夹。", order={"order_id": order_id})

    monkeypatch.setattr(to_folder, "put_all_into_folder", fake)


def test_the_card_has_a_save_to_folder_button_that_asks_the_page(tmp_path):
    page = _page(tmp_path)
    card, _out = _card(page, tmp_path)
    names = [b.text() for b in card.findChildren(QPushButton)]
    assert ft.SAVE_TO_FOLDER in names and "打开" in names
    got: list = []
    card.folder_requested.connect(got.append)
    next(b for b in card.findChildren(QPushButton) if b.text() == ft.SAVE_TO_FOLDER).click()
    assert len(got) == 1


def test_the_menu_has_the_three_ways_and_into_this_order_needs_a_current_order(tmp_path):
    page = _page(tmp_path)
    card, out = _card(page, tmp_path)
    menu = page.show_card_folder_menu(card, name=out.name, path=str(out), file_id=None)
    acts = {a.text(): a for a in menu.actions()}
    assert set(acts) == {label for _k, label in ft.PRODUCTS_FOLDER_MENU}
    assert not acts[ft.PRODUCTS_INTO_ORDER].isEnabled()           # 没有当前单
    page.context_provider = lambda: {"order_id": 5, "order_no": "JX260101001"}
    menu = page.show_card_folder_menu(card, name=out.name, path=str(out), file_id=None)
    assert {a.text(): a for a in menu.actions()}[ft.PRODUCTS_INTO_ORDER].isEnabled()


def test_a_trial_file_without_an_id_is_registered_into_the_order(tmp_path, monkeypatch):
    calls: list = []
    _fake_store(monkeypatch, calls)
    page = _page(tmp_path)
    page.context_provider = lambda: {"order_id": 5}
    card, out = _card(page, tmp_path)
    menu = page.show_card_folder_menu(card, name=out.name, path=str(out), file_id=None)
    {a.text(): a for a in menu.actions()}[ft.PRODUCTS_INTO_ORDER].trigger()
    assert len(calls) == 1
    assert calls[0]["order_id"] == 5 and calls[0]["files"] == []
    made = calls[0]["made"]
    assert len(made) == 1 and made[0].path == str(out) and made[0].doc_kind == "converted"
    assert "已存进" in _said(card)


def test_a_registered_file_goes_by_its_id_not_registered_again(tmp_path, monkeypatch):
    calls: list = []
    _fake_store(monkeypatch, calls)
    page = _page(tmp_path)
    page.context_provider = lambda: {"order_id": 9}
    card, out = _card(page, tmp_path, file_id=37)
    menu = page.show_card_folder_menu(card, name=out.name, path=str(out), file_id=37)
    {a.text(): a for a in menu.actions()}[ft.PRODUCTS_INTO_ORDER].trigger()
    assert calls[0]["made"] == [] and [f.file_id for f in calls[0]["files"]] == [37]
    assert calls[0]["order_id"] == 9


def test_picking_an_existing_folder_cancelled_says_nothing_was_stored(tmp_path, monkeypatch):
    calls: list = []
    _fake_store(monkeypatch, calls)
    page = _page(tmp_path)
    card, out = _card(page, tmp_path)
    menu = page.show_card_folder_menu(card, name=out.name, path=str(out), file_id=None)
    {a.text(): a for a in menu.actions()}[ft.PRODUCTS_INTO_EXISTING].trigger()   # 离屏不弹挑单那一扇 = 取消
    assert calls == []
    assert ft.SAVE_CANCELLED in _said(card)


def test_into_this_order_without_a_current_order_does_not_store(tmp_path, monkeypatch):
    from activity import save_to_folder

    calls: list = []
    _fake_store(monkeypatch, calls)
    page = _page(tmp_path)
    said: list = []
    out = tmp_path / "x.xlsx"
    out.write_text("x", encoding="utf-8")
    save_to_folder.save_file(page, "order", path=str(out), name=out.name, file_id=None, say=said.append)
    assert calls == [] and said and "没有存进文件夹" in said[0]
