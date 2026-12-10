"""文件在应用里来回转、整理页能预览（2026-12-07 第 9 条，离屏）。

用户原话：「右键文件夹里的文件，复制和预览这种功能不重要，重要的是能在应用里面来回转、自由存储，这一点在整理里更要清楚；
整理需要有文件预览」。锁的：
- 资源页文件右键：「发送到 ▸ 整理 / 核对框 1 / 核对框 2 / 明言AI」「移到 ▸ 另一个文件夹… / 已制合同」，没有「预览」与复制；
  「移到另一个文件夹」挂到挑的那一单、记更改记录；挑的就是这一单时不动、说一句；
- 整理页框里一行：右键多「预览」「发送到 ▸ 核对框 1 / 核对框 2 / 明言AI / 云文件夹…」，双击就是预览；
- 发送到核对框：核对页按路径收进那个框（原名跟着）；发送到明言AI：库里有编号的按编号交、本机文件交路径；
- 「转出来的文件」右键多「预览」「发送到」，双击照旧是「修改」。
弹窗不 exec；预览窗打桩成记录。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

from activity import inbox_board  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _sub(menu, name):
    """按标题在菜单的子对象里找子菜单。别从临时的 QAction 上取 `a.menu()`：PySide2 上那个 QAction 的包装一丢，
    交回来的子菜单包装跟着失效（「already deleted」，Win7 那套实测；子菜单本身好好地挂在菜单底下）。"""
    from PySide6.QtWidgets import QMenu

    return next((m for m in menu.findChildren(QMenu) if m.title() == name), None)


def _texts(menu) -> list[str]:
    return [a.text() for a in menu.actions() if not a.isSeparator()]


# ---------------------------------------------------------------- 资源页：移到另一个文件夹


def _orders_page(monkeypatch, tmp_path):
    from bll.store import db as db_mod
    from tests.inbox_builders import add_file, add_order

    db_path = str(tmp_path / "move.db")
    conn = db_mod.connect(db_path)
    a = add_order(conn, contract_no="JX-A", customer="山东冠鲁玻璃", project="歇甲庄")
    b = add_order(conn, contract_no="JX-B", customer="青岛沐鑫", project="家居")
    fid = add_file(conn, a, "冠鲁料单.xls", doc_kind="material_list")
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    monkeypatch.setattr(inbox_board, "AUTO", False)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    page.refresh()
    return page, a, b, fid, db_path


def test_moving_files_to_another_folder_binds_them_and_logs_it(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    page, a, b, fid, db_path = _orders_page(monkeypatch, tmp_path)
    page.enter_folder(a)
    menu = QMenu()
    page._files_menu_extra(menu, [{"id": fid, "name": "冠鲁料单.xls"}])    # noqa: SLF001
    assert _texts(_sub(menu, "移到")) == ["另一个文件夹…", "已制合同", "外协"]     # 外协 2026-12-07 加
    asked = []

    def ask(orders):
        asked.append(sorted(int(o["id"]) for o in orders))
        return b

    monkeypatch.setattr(page, "_ask_move_target", ask)
    said = page.move_files_to_folder([{"id": fid}])
    assert asked == [sorted([a, b])], "挑单那一扇列的是全部看得见的单，不是检索栏筛过的那一层"
    assert "1" in said and page._hint.text() == said                       # noqa: SLF001
    conn = db_mod.connect(db_path)
    try:
        assert conn.execute("SELECT order_id FROM files WHERE id = ?", (fid,)).fetchone()[0] == b
        assert conn.execute("SELECT COUNT(*) FROM change_log WHERE action = 'move_file'").fetchone()[0] >= 1
    finally:
        conn.close()
    # 挑的就是这一单：不动、说一句
    page.enter_folder(b)
    monkeypatch.setattr(page, "_ask_move_target", lambda orders: b)
    assert page.move_files_to_folder([{"id": fid}]) == "就在这个文件夹里，没有移。"
    assert page.move_files_to_folder([]) == "没有选中文件。"


def test_sending_to_ai_without_a_shell_says_so(monkeypatch, tmp_path) -> None:
    page, a, _b, fid, _db = _orders_page(monkeypatch, tmp_path)
    assert page.send_files_to_ai([{"id": fid, "name": "冠鲁料单.xls"}]) == "这里打不开明言AI，没有交过去。"
    assert page.send_files_to_ai([{"name": "没编号"}]).startswith("选中的文件没有库里的编号")


# ---------------------------------------------------------------- 整理页：框里一行的预览、发送到


@pytest.fixture
def fpage():
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    yield p
    from tests.probes_pages import wait_workers

    wait_workers(p)
    p.close()
    p.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _csv(tmp_path, name: str) -> str:
    path = tmp_path / name
    path.write_text("编号,宽,高\nBL-1,100,200\n", encoding="utf-8-sig")
    return str(path)


def _double_click(row) -> None:
    ev = QMouseEvent(QEvent.Type.MouseButtonDblClick, QPointF(3, 3), QPointF(103, 103),
                     Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(row, ev)


def test_box_rows_preview_and_send(fpage, tmp_path, monkeypatch) -> None:
    a = _csv(tmp_path, "甲.csv")
    box = fpage._src_box                                                  # noqa: SLF001
    box.add_paths([a])
    shown = []
    monkeypatch.setattr("activity.file_preview.show_preview",
                        lambda parent, path, name="", exec_=True: (shown.append((path, name)), f"已预览 {name}")[1])
    box.exec_menus = False
    box._on_row_menu(a, box.mapToGlobal(box.rect().center()))            # noqa: SLF001
    names = _texts(box.last_menu)
    assert names[:3] == ["预览", "发送到", "另存为…"], names
    assert "拿掉" in names
    sends = _texts(_sub(box.last_menu, "发送到"))
    assert sends == ["核对框 1", "核对框 2", "明言AI", "云文件夹…"], sends

    box.last_menu.actions()[0].trigger()
    assert shown == [(a, "甲.csv")] and fpage._hint.text() == "已预览 甲.csv"      # noqa: SLF001
    _double_click(box.row_for(a))
    assert len(shown) == 2, "双击一行就是预览"

    jumps = []
    fpage.navigate.connect(lambda page, params: jumps.append((page, params)))
    next(x for x in _sub(box.last_menu, "发送到").actions() if x.text() == "核对框 2").trigger()
    assert jumps == [("check", {"paths": [a], "names": {a: "甲.csv"}, "box": 2})]

    given = []
    fpage.ai_files_handler = lambda rows, paths: (given.append((rows, paths)), "已把 1 份文件交给明言AI。")[1]
    monkeypatch.setattr(fpage, "_file_id_of", lambda p: 41 if p == a else None)
    fpage.send_to_ai([a])
    assert given == [([{"id": 41, "name": "甲.csv"}], [])], "库里有编号的按编号交，不再登记一遍"


def test_the_check_page_takes_local_paths_into_the_named_box(tmp_path) -> None:
    from activity.check_activity import CheckActivity

    a = _csv(tmp_path, "料单.csv")
    page = CheckActivity()
    page._exec_dialogs = False                                            # noqa: SLF001
    try:
        said = page.apply_params({"paths": [a], "names": {a: "客户料单.csv"}, "box": 2})
        assert said.startswith("已打开核对页")
        assert page._boxes[1].paths() == [a]                              # noqa: SLF001
        assert page._boxes[1].display_name(a) == "客户料单.csv"           # noqa: SLF001
        assert page._boxes[0].paths() == []                               # noqa: SLF001
    finally:
        page.stop_workers()
        page.deleteLater()


def test_products_menu_has_preview_and_send(fpage, tmp_path, monkeypatch) -> None:
    made = _csv(tmp_path, "合同.csv")
    fpage._product_rows.insert(0, {"src_path": made, "doc_kind": "converted"})   # noqa: SLF001
    shown = []
    monkeypatch.setattr("activity.file_preview.show_preview",
                        lambda parent, path, name="", exec_=True: (shown.append(path), "已预览")[1])
    menu = QMenu()
    menu.anchor_row = fpage._product_rows[0]                              # noqa: SLF001
    fpage._product_menu_extra(menu, [fpage._product_rows[0]])            # noqa: SLF001
    names = _texts(menu)
    assert names[:2] == ["预览", "发送到"] and "修改" in names, names
    next(a for a in menu.actions() if a.text() == "预览").trigger()
    assert shown == [made]
    assert _texts(_sub(menu, "发送到"))[:2] == ["核对框 1", "核对框 2"]
