"""2026-10-26 用户一次提的几样界面改动（离屏）。

用户原话：「顶部页面标签栏的每一个标签都改大一些。首页“你还可以“板块做成可以用滚轮左右滑动，且可以自行管理板块显示的
功能。侧边栏中报价功能放到文件和知识。以及几个按键的改变：1. 云文件夹界面”信息收集完全“按键做成圆形按键，蓝框白底蓝字，
可以大一点。”导出订单/合同“按键变成现在的”信息收集完全“按键的设计。2. 整理界面的”按料单识别“按键和功能都删掉弃用。
3. 右键任何文件都可以跳出另存为功能。」

锁：
- 页签：高 38、最窄 88 / 最宽 220、标题 17px，标题栏 44；
- 资源页文件夹那一行：「信息收集完全」是两头半圆的描边键（圆角恒等于高的一半、蓝框白底蓝字、灰着换灰），
  「导出订单/合同」是主色键、带原先那颗的放大样式；
- 另存为（`activity/save_as.py`）：一份照选的路径存、几份存进一个文件夹且同名不覆盖、取消什么都不做、取不回如实说；
  公共右键菜单（文件列表、单选 / 多选）、文件框一行、对话里的两种文件卡片、首页附件都摆它；
- 「你还可以」：放不下就左右滑（滚轮、两头的圆钮、Tab 到被遮住的卡）、最小宽度只有一张卡那么窄；
  「管理」与卡片右键「不显示」记进 ui.yaml，缺省不显示的卡不自己冒出来。
（侧栏「报价」挪进「文件与知识」锁在 `test_nav_map.py` / `test_sidebar_offscreen.py`，
「按料单识别」删掉锁在 `test_format_pdf_routing.py::test_scanned_pdf_waits_for_you_to_ask`。）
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

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QContextMenuEvent, QFocusEvent, QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QWidget  # noqa: E402

from bll.widgets.theme import T  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _settle(n: int = 3) -> None:
    for _ in range(n):
        QApplication.processEvents()


# ================================================================ 页签放大

def test_page_tabs_are_bigger_and_the_title_bar_grew_with_them() -> None:
    from ui.widgets import tab_strip as ts
    from ui.widgets import window_chrome as wc

    assert (ts.TAB_H, ts.TAB_MIN_W, ts.TAB_MAX_W, ts.TITLE_PX) == (38, 88, 220, 17)
    assert wc.BAR_HEIGHT == 44 and ts.TAB_H <= wc.BAR_HEIGHT - 4, "上下各留几个像素"
    strip = ts.TabStrip()
    try:
        strip.resize(T.px(900), T.px(ts.TAB_H))
        strip.set_tabs([("home", "首页", ""), ("orders", "资源", "")])
        btn = strip.tab_button("home")
        assert btn.height() == T.px(ts.TAB_H)
        assert btn.width() >= T.px(ts.TAB_MIN_W), "一签最窄 88"
        assert btn._text_font().pixelSize() == T.px(ts.TITLE_PX)                 # noqa: SLF001
    finally:
        strip.deleteLater()


# ================================================================ 资源页文件夹那一行的两颗键

def _orders_page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "keys.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    c = real(db_path)
    oid = c.execute("INSERT INTO orders(order_no, customer, project_name, order_date) VALUES(?,?,?,?)",
                    ("JX261026001", "甲客户", "项目", "2026-10-26")).lastrowid
    c.commit()
    c.close()
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    page.resize(1200, 800)
    page.show()
    page.refresh()
    _settle()
    return page, oid


def test_the_complete_key_is_a_round_outline_key_and_export_took_its_old_look(monkeypatch, tmp_path) -> None:
    from ui.widgets.pill_button import HEIGHT_PX, PillButton

    page, oid = _orders_page(monkeypatch, tmp_path)
    try:
        page.enter_folder(oid)
        _settle()
        done = page._complete_btn                                               # noqa: SLF001
        assert isinstance(done, PillButton) and done.text() == "信息收集完全"
        assert done.height() == T.px(HEIGHT_PX) and done.radius() == done.height() / 2, "两头是半圆"
        assert done.isEnabled() and done.colors() == ("bg.card", "accent.primary", "accent.primary"), \
            "蓝框白底蓝字"
        export = page._export_btn                                               # noqa: SLF001
        assert export.objectName() == "orderExportBtn" and export.property("btnRole") == "primary"
        qss = (ROOT / "ui" / "styles" / "pages" / "orders.qss").read_text(encoding="utf-8")
        assert "QPushButton#orderExportBtn" in qss and "#orderCompleteBtn" not in qss, \
            "原先那颗主色大键的样子给了「导出订单/合同」"
        done.click()
        _settle()
        assert not done.isEnabled()
        assert done.colors()[1:] == ("border.ctrl", "text.faint"), "灰着要看得出点不动"
        assert done.height() == T.px(HEIGHT_PX)
    finally:
        page.close()


def test_the_pill_stays_round_at_a_bigger_font_scale(monkeypatch) -> None:
    from bll.widgets import theme
    from ui.widgets.pill_button import PillButton

    btn = PillButton("信息收集完全")
    try:
        small = btn.sizeHint()
        monkeypatch.setattr(theme.T, "px", lambda v: int(round(float(v) * 1.3)))
        big = btn.sizeHint()
        assert big.height() > small.height() and big.width() > small.width()
        btn.resize(big)
        assert btn.radius() == big.height() / 2
    finally:
        btn.deleteLater()


# ================================================================ 另存为：公共件

@pytest.fixture
def pick(monkeypatch):
    """把「另存为」窗与「选文件夹」窗换成直接给路径（`target["file"]` / `target["dir"]`；空串 = 取消）。"""
    from activity import save_as

    target: dict = {"file": "", "dir": "", "asked": []}

    def ask_file(_parent, name):
        target["asked"].append(("file", name))
        return target["file"]

    def ask_dir(_parent, count):
        target["asked"].append(("dir", count))
        return target["dir"]

    monkeypatch.setattr(save_as, "ask_file", ask_file)
    monkeypatch.setattr(save_as, "ask_dir", ask_dir)
    return target


def test_one_local_file_goes_where_the_person_picked(tmp_path, pick) -> None:
    from activity.save_as import SaveItem, save_as

    src = tmp_path / "缓存" / ("ab" * 32 + ".xlsx")
    src.parent.mkdir()
    src.write_bytes(b"PK-xlsx")
    dest = tmp_path / "桌面" / "料单（甲客户）.xlsx"
    pick["file"] = str(dest)
    said = save_as(None, [SaveItem(name="料单（甲客户）.xlsx", path=str(src))])
    assert dest.read_bytes() == b"PK-xlsx" and src.read_bytes() == b"PK-xlsx", "拷一份，原件不动"
    assert said == f"已另存为：{dest}"
    assert pick["asked"] == [("file", "料单（甲客户）.xlsx")], "缺省文件名是原名，不是缓存里的哈希名"
    assert not list(dest.parent.glob("*.part"))


def test_cancelling_saves_nothing_and_says_nothing(tmp_path, pick) -> None:
    from activity.save_as import SaveItem, save_as

    src = tmp_path / "a.pdf"
    src.write_bytes(b"%PDF")
    spoke: list = []
    assert save_as(None, [SaveItem(name="a.pdf", path=str(src))], say=spoke.append) == ""
    assert spoke == [] and sorted(p.name for p in tmp_path.iterdir() if p.is_file()) == ["a.pdf"]


def test_a_dropped_suffix_is_put_back(tmp_path, pick) -> None:
    from activity.save_as import SaveItem, save_as

    src = tmp_path / "图纸.dwg"
    src.write_bytes(b"AC1032")
    pick["file"] = str(tmp_path / "out" / "图纸")
    save_as(None, [SaveItem(name="图纸.dwg", path=str(src))])
    assert (tmp_path / "out" / "图纸.dwg").read_bytes() == b"AC1032"


def test_several_files_go_into_one_folder_and_same_names_do_not_overwrite(tmp_path, pick, monkeypatch) -> None:
    """几份：取件走 `blobs.materialize`（云端为真），同名的接「_2」，没取回来的点名说原因。"""
    from activity.save_as import SaveItem, save_as
    from bll.store import blobs

    cache = tmp_path / "cache"
    cache.mkdir()
    blobs_by_id = {1: b"one", 2: b"two"}

    def materialize(_conn, row, **_kw):
        fid = int(row["id"])
        if fid not in blobs_by_id:
            return "", "云存储里没有这一份"
        p = cache / f"{fid}.bin"
        p.write_bytes(blobs_by_id[fid])
        return str(p), ""

    monkeypatch.setattr(blobs, "materialize", materialize)
    out = tmp_path / "导出"
    out.mkdir()
    (out / "合同.xlsx").write_bytes(b"old")                    # 文件夹里本来就有一份同名的：不许盖
    pick["dir"] = str(out)
    said = save_as(None, [SaveItem(name="合同.xlsx", file_id=1), SaveItem(name="合同.xlsx", file_id=2),
                          SaveItem(name="丢了.pdf", file_id=9)])
    assert pick["asked"] == [("dir", 3)]
    assert (out / "合同.xlsx").read_bytes() == b"old"
    assert sorted(p.name for p in out.iterdir()) == ["合同.xlsx", "合同_2.xlsx", "合同_3.xlsx"]
    assert {(out / "合同_2.xlsx").read_bytes(), (out / "合同_3.xlsx").read_bytes()} == {b"one", b"two"}
    assert said.startswith(f"已另存 2 份到：{out}") and "「丢了.pdf」（云存储里没有这一份）" in said, said


def test_a_copy_that_fails_halfway_leaves_no_part_file(tmp_path, pick, monkeypatch) -> None:
    import shutil

    from activity.save_as import SaveItem, save_as

    src = tmp_path / "a.xlsx"
    src.write_bytes(b"PK")
    out = tmp_path / "out"
    out.mkdir()
    pick["file"] = str(out / "a.xlsx")

    def half(_s, d):
        Path(d).write_bytes(b"P")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(shutil, "copyfile", half)
    said = save_as(None, [SaveItem(name="a.xlsx", path=str(src))])
    assert said.startswith("没存成：「a.xlsx」") and list(out.iterdir()) == []


def test_names_are_made_safe_for_windows() -> None:
    from activity.save_as import clean_name

    assert clean_name('a/b:c*?"<>|.xlsx') == "b_c_.xlsx"
    assert clean_name("  ") == "文件"
    assert "/" not in clean_name("x/y.pdf") and "\\" not in clean_name("x\\y.pdf")


# ================================================================ 另存为：哪儿都有

def _file_table(rows):
    from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

    from ui.widgets.table_menu import install_row_menu

    table = QTableWidget(len(rows), 1)
    for i, r in enumerate(rows):
        table.setItem(i, 0, QTableWidgetItem(r.get("file_name", "")))
    menu = install_row_menu(table, kind="file", label="文件", row_getter=lambda i: rows[i] if 0 <= i < len(rows) else None)
    return table, menu


def test_the_shared_file_menu_has_save_as_for_one_and_for_several(tmp_path, pick, monkeypatch) -> None:
    from bll.store import blobs

    def materialize(_conn, row, **_kw):
        p = tmp_path / f"c{row['id']}.bin"
        p.write_bytes(str(row["id"]).encode())
        return str(p), ""

    monkeypatch.setattr(blobs, "materialize", materialize)
    rows = [{"id": 11, "file_name": "合同.xlsx", "src_path": ""}, {"id": 12, "file_name": "料单.xls", "src_path": ""}]
    table, menu = _file_table(rows)
    try:
        table.selectRow(0)
        one = menu.build_menu(table.visualItemRect(table.item(0, 0)).center())
        names = [a.text() for a in one.actions()]
        act = next(a for a in one.actions() if a.text() == "另存为…")
        assert act.isEnabled() and names.index("另存为…") == names.index("用电脑程序打开") + 1   # 文件表叫这个（12-07）
        pick["file"] = str(tmp_path / "存" / "合同.xlsx")
        act.trigger()
        assert (tmp_path / "存" / "合同.xlsx").read_bytes() == b"11"
        assert pick["asked"][-1] == ("file", "合同.xlsx")

        table.selectAll()
        both = menu.build_menu(QPoint(-5, -5))
        act = next(a for a in both.actions() if a.text().startswith("另存为…"))
        assert act.text() == "另存为…（2 份）" and act.isEnabled()
        pick["dir"] = str(tmp_path / "都存")
        (tmp_path / "都存").mkdir()
        act.trigger()
        assert sorted(p.name for p in (tmp_path / "都存").iterdir()) == ["合同.xlsx", "料单.xls"]
    finally:
        table.deleteLater()


def test_tables_without_files_have_no_save_as() -> None:
    from PySide6.QtWidgets import QTableWidget, QTableWidgetItem

    from ui.widgets.table_menu import install_row_menu

    table = QTableWidget(1, 1)
    table.setItem(0, 0, QTableWidgetItem("x"))
    menu = install_row_menu(table, kind="order", row_getter=lambda i: {"id": 1})
    try:
        table.selectRow(0)
        built = menu.build_menu(QPoint(-5, -5))
        assert not [a for a in built.actions() if a.text().startswith("另存为")]
    finally:
        table.deleteLater()


def test_a_row_in_a_file_box_offers_save_as_and_a_right_click_is_not_a_click_on_the_box(tmp_path, monkeypatch) -> None:
    from activity import save_as
    from ui.widgets.check_drop_box import CheckDropBox

    seen: list = []
    monkeypatch.setattr(save_as, "popup", lambda w, pos, items, say=None, **_kw: seen.append((items, say)))
    f = tmp_path / ("cd" * 32 + ".pdf")
    f.write_bytes(b"%PDF-1.4")
    box = CheckDropBox("要转的文件")
    try:
        box.resize(400, 300)
        box.show()
        box.add_paths([str(f)], names={str(f): "合同.pdf"})
        box.set_result("1 份文件", [(str(f), "")])
        _settle()
        clicks: list = []
        box.clicked.connect(lambda: clicks.append(1))
        row = box.rows()[0]
        centre = QPointF(row.rect().center())
        for et in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease):
            # 全局坐标按整数点换算再转回 QPointF：Qt5（Win7 那套）的 mapToGlobal 只收 QPoint
            QApplication.sendEvent(row, QMouseEvent(et, centre, QPointF(row.mapToGlobal(centre.toPoint())),
                                                    Qt.MouseButton.RightButton, Qt.MouseButton.RightButton
                                                    if et == QEvent.Type.MouseButtonPress else Qt.MouseButton.NoButton,
                                                    Qt.KeyboardModifier.NoModifier))
        QApplication.sendEvent(row, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(5, 5),
                                                      row.mapToGlobal(QPoint(5, 5))))
        _settle()
        assert clicks == [], "右键这一行不许先弹出「从哪儿选文件」那份菜单"
        assert len(seen) == 1
        items, say = seen[0]
        assert [(i.path, i.name) for i in items] == [(str(f), box.display_name(str(f)))]
        assert say is not None
        # 框是空的时也弹得出来（自检的菜单闸门走这条），那一项灰着
        seen.clear()
        box.clear_files()
        box.show_file_menu()
        assert seen and seen[0][0] == []
    finally:
        box.deleteLater()


def test_the_two_chat_file_cards_and_a_home_attachment_offer_save_as(tmp_path, monkeypatch) -> None:
    from activity import save_as
    from ui.widgets.file_drop import FileDropCard, FileResultCard
    from ui.widgets.prompt_box import AttachmentChip

    seen: list = []
    monkeypatch.setattr(save_as, "popup", lambda w, pos, items, say=None, **_kw: seen.append((w, items, say)))
    f = tmp_path / "下单资料.pdf"
    f.write_bytes(b"%PDF-1.4")

    def right_click(w) -> None:
        QApplication.sendEvent(w, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(3, 3),
                                                    w.mapToGlobal(QPoint(3, 3))))

    drop = FileDropCard(str(f))
    made = FileResultCard("合同_甲客户.xlsx", file_id=42, path=str(tmp_path / "没了.xlsx"))
    chip = AttachmentChip(str(f))
    lib = AttachmentChip("library:77", label="料单.xls")
    try:
        for w in (drop, made, chip, lib):
            right_click(w)
        got = [[(i.name, i.file_id, i.path) for i in items] for _w, items, _say in seen]
        assert got == [[("下单资料.pdf", None, str(f))],
                       [("合同_甲客户.xlsx", 42, "")],
                       [("下单资料.pdf", None, str(f))],
                       [("料单.xls", 77, "")]]
        # 放进来的那张卡：另存为的结果另写一行，不盖掉放进对话的那一句（2026-12-13 起卡片上没有键了）
        drop.set_status("文件编号 #9。")
        seen[0][2]("已另存为：D:/x.pdf")
        texts = [lb.text() for lb in drop.findChildren(QLabel)]
        assert "文件编号 #9。" in texts and "已另存为：D:/x.pdf" in texts
    finally:
        for w in (drop, made, chip, lib):
            w.deleteLater()


# ================================================================ 「你还可以」：名册

def test_hidden_cards_stay_hidden_and_optional_cards_do_not_pop_up_by_themselves() -> None:
    from activity.home_actions import catalog, registry

    pages = ("home", "orders", "format", "check", "customers", "pricing", "todos", "dict")
    keys = [a.key for a in registry(pages, order=["export_contract", "drawing_extract",
                                                  "add_customer", "new_order_folder"], hidden=[])]
    assert keys == ["export_contract", "drawing_extract", "add_customer", "new_order_folder"], \
        "多出来的那几张缺省不摆"
    keys = [a.key for a in registry(pages, order=["check_files", "export_contract"],
                                    hidden=["drawing_extract"])]
    assert keys == ["check_files", "export_contract", "add_customer", "new_order_folder"]
    keys = [a.key for a in registry(pages, order=["export_contract", "new_quote"], hidden=["new_quote"])]
    assert "new_quote" not in keys, "两张单子打架时听「关掉」的"
    cat = catalog(pages, order=["new_quote", "export_contract"], hidden=["add_customer"])
    shown = [a.key for a, on in cat if on]
    assert shown[:2] == ["new_quote", "export_contract"]
    rest = [a.key for a, on in cat if not on]
    assert "add_customer" in rest and "check_files" in rest and set(shown).isdisjoint(rest)
    assert len(cat) == 10, "名册上全部的卡（目标页都在）"


@pytest.fixture
def home():
    from activity.home_activity import HomeActivity

    page = HomeActivity()
    page._exec_dialogs = False                         # noqa: SLF001
    page._prompt._exec_dialogs = False                 # noqa: SLF001
    page.available_pages = ("chat", "home", "orders", "format", "check", "customers", "pricing", "todos",
                            "dict", "settings")
    page.rebuild_actions()
    return page


def test_managing_the_cards_is_remembered_in_ui_yaml(home) -> None:
    from bll.config import load_ui_config

    said = home._apply_quick_layout(["new_quote", "export_contract", "check_files"],     # noqa: SLF001
                                    ["drawing_extract", "add_customer", "new_order_folder"])
    assert [c.key for c in home._qa_row.cards] == ["new_quote", "export_contract", "check_files"]  # noqa: SLF001
    assert said == "「你还可以」现在摆 3 张。" and home._note.text() == said              # noqa: SLF001
    cfg = (load_ui_config() or {}).get("home") or {}
    assert cfg["quick_actions"] == ["new_quote", "export_contract", "check_files"]
    assert set(cfg["quick_actions_hidden"]) >= {"drawing_extract", "add_customer", "new_order_folder"}
    # 卡片右键「不显示」：只这一张挪走，别的照原样
    home._hide_quick_action("export_contract")                                          # noqa: SLF001
    assert [c.key for c in home._qa_row.cards] == ["new_quote", "check_files"]           # noqa: SLF001
    # 全关掉了（「管理」交回来的两张单子是写全的）：那一排藏起来，「管理」还在（不然再也找不回来）
    from activity.home_actions import catalog

    home._apply_quick_layout([], [a.key for a, _on in catalog(home.available_pages)])  # noqa: SLF001
    assert not home._qa_row.cards and home._qa_row.isHidden()                           # noqa: SLF001
    assert not home._qa_manage_btn.isHidden()                                           # noqa: SLF001
    assert home._qa_manage_btn.toolTip() == home._qa_manage_btn.accessibleName() == "管理"  # noqa: SLF001


def test_the_manage_dialog_returns_what_was_ticked_in_order() -> None:
    from ui.widgets.quick_actions_dialog import TITLE, QuickActionsDialog

    dlg = QuickActionsDialog([("a", "导出合同", True), ("b", "核对文件", False), ("c", "转格式", True)])
    try:
        assert dlg.windowTitle() == TITLE == "管理「你还可以」"
        dlg._list.setCurrentRow(2)                                                     # noqa: SLF001
        dlg.move_current(-1)
        assert dlg.choice() == (["a", "c"], ["b"])
        dlg._list.item(2).setCheckState(Qt.CheckState.Checked)                          # noqa: SLF001 - 挪过之后「核对文件」在第 3 行
        assert dlg.choice() == (["a", "c", "b"], [])
        dlg._list.setCurrentRow(0)                                                     # noqa: SLF001
        assert not dlg._up.isEnabled() and dlg._down.isEnabled()                        # noqa: SLF001
    finally:
        dlg.deleteLater()


def test_the_card_menu_offers_hide_and_manage(home) -> None:
    menu = home.build_quick_menu("export_contract")
    try:
        names = [x.text() for x in menu.actions() if not x.isSeparator()]
        assert names == ["不显示「导出合同」", "管理…"]
        next(a for a in menu.actions() if a.text() == "不显示「导出合同」").trigger()
        assert "export_contract" not in [c.key for c in home._qa_row.cards]               # noqa: SLF001
    finally:
        menu.deleteLater()


# ================================================================ 「你还可以」：左右滑

def _wheel(widget, dy: int, dx: int = 0) -> bool:
    pos = QPointF(widget.rect().center())
    ev = QWheelEvent(pos, QPointF(widget.mapToGlobal(pos.toPoint())), QPoint(0, 0), QPoint(dx, dy),
                     Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, ev)
    return ev.isAccepted()


def _row_with(n: int, width: int):
    from ui.widgets.quick_action_card import QuickActionCard, QuickActionRow

    host = QWidget()
    row = QuickActionRow(host)
    row.set_cards([QuickActionCard(f"k{i}", f"第{i}张", "check") for i in range(n)])
    row.resize(width, row.height())
    host.resize(width, row.height())
    host.show()
    _settle()
    return host, row


def test_a_row_that_fits_does_not_scroll_and_hands_the_wheel_on() -> None:
    host, row = _row_with(3, T.px(900))
    try:
        assert row.max_offset() == 0
        assert not _wheel(row, -120), "放得下就不吃滚轮"
        assert all(b.isHidden() for b in row._edges.values())                          # noqa: SLF001
        assert row.cards[0].width() > row.cards[0].minimumWidth(), "够放的时候照旧撑满"
    finally:
        host.deleteLater()


def test_a_row_that_does_not_fit_scrolls_with_the_wheel_and_the_edge_keys() -> None:
    host, row = _row_with(8, T.px(500))
    try:
        assert row.max_offset() > 0
        assert row.minimumSizeHint().width() <= T.px(170), "卡再多也不把首页顶宽"
        left, right = row._edges["left"], row._edges["right"]                           # noqa: SLF001
        assert left.isHidden() and not right.isHidden()
        assert right.toolTip() == right.accessibleName() == "向右滑"
        assert _wheel(row, -120)                                                         # 往下滚 = 往右滑
        assert row._offset > 0 and not left.isHidden()                                  # noqa: SLF001
        before = row._offset                                                            # noqa: SLF001
        assert _wheel(row, 0, dx=-120) and row._offset > before                         # 横着滚也认  # noqa: SLF001
        for _ in range(40):
            _wheel(row, -120)
        assert row._offset == row.max_offset() and right.isHidden()                     # noqa: SLF001
        assert not _wheel(row, -120), "滑到头了再滚就不吃这一下"
        left.click()
        assert row._offset == row.max_offset() - row.stride()                           # noqa: SLF001
        row.scroll_to(0)
        assert row._offset == 0 and left.isHidden()                                     # noqa: SLF001
    finally:
        host.deleteLater()


def test_tabbing_to_a_hidden_card_slides_it_into_view() -> None:
    host, row = _row_with(8, T.px(500))
    try:
        last = row.cards[-1]
        geo = last.geometry()
        assert geo.right() > row._offset + row.width()                                   # noqa: SLF001
        QApplication.sendEvent(last, QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason))
        assert last.geometry().right() <= row._offset + row.width()                      # noqa: SLF001
        assert last.geometry().left() >= row._offset                                     # noqa: SLF001
    finally:
        host.deleteLater()
