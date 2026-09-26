"""资源页（原接单页，2026-09-24 明言大脑电脑版改版）的离屏闭环：卡片网格、文件夹、面包屑、
「更多」「排序」、视图切换、拖到卡片上导入、交给首页的 FolderFeed。

用户原话：文件夹要摆成「大的圆角卡片，一行最多五六个（右半边开着明言AI 时两三个）」，每张卡片上
最要紧的是项目名称（最大、加粗）、客户、合同号；像 Windows 资源管理器那样能在「大图标」与
「详细信息」之间切换；点进文件夹，文件也是卡片（加粗的文件名、文件类型、最后修改日期）。

计划「不做」清单：「未归属」伪文件夹不做（当前范围的全部文件已经覆盖它），这里也不测它。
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

from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QCursor, QDragEnterEvent, QDragMoveEvent, QDropEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402

_app = QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 搭一个小库

def _seed(db_path: str) -> dict:
    """三单两家客户；四份文件：A 自己挂的、只经 A 的任务单挂到 A 的、谁都不挂的、B 的。"""
    from bll.sources.store import upsert_customer
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    upsert_customer(conn, "山东冠鲁玻璃")
    ids: dict = {}
    for key, no, customer, project, od in (
            ("A", "JX-A", "山东冠鲁玻璃", "歇甲庄", "2026-09-10"),
            ("B", "JX-B", "别家", "项目二", "2026-08-05"),
            ("C", "JX-C", "山东冠鲁玻璃", "", "2026-09-20")):
        ids[key] = conn.execute(
            "INSERT INTO orders(contract_no, customer, project_name, order_date) VALUES(?,?,?,?)",
            (no, customer, project, od)).lastrowid
    for key, name, order_key, kind in (("f_own", "A自己的合同.pdf", "A", "contract"),
                                       ("f_sheet", "只经任务单挂的.pdf", None, "task_sheet"),
                                       ("f_loose", "散着的图.dxf", None, "drawing"),
                                       ("f_b", "B的料单.xls", "B", "material_list")):
        ids[key] = conn.execute(
            "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer) VALUES(?,?,?,?,?)",
            (ids[order_key] if order_key else None, key, f"D:/客户/{name}", kind,
             "山东冠鲁玻璃" if order_key != "B" else "别家")).lastrowid
    conn.execute("INSERT INTO task_sheets(order_id, task_no, customer, project_name, file_id)"
                 " VALUES(?,?,?,?,?)", (ids["A"], "T1", "山东冠鲁玻璃", "歇甲庄", ids["f_sheet"]))
    conn.commit()
    conn.close()
    return ids


def _page(monkeypatch, tmp_path, *, show: bool = False):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "resources.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    ids = _seed(db_path)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001 - 离屏不能 exec 模态框 / 弹菜单
    page._confirm_dialogs = False     # noqa: SLF001
    if show:
        page.resize(1200, 800)
        page.show()
        page.activateWindow()
        _settle()
    page.refresh()
    _settle()
    return page, ids, db_path


def _settle(n: int = 3) -> None:
    for _ in range(n):
        QApplication.processEvents()


def _wait(ms: int) -> None:
    """等一会儿、期间照常跑事件循环（PySide2 的 QTest 没有 qWait）。"""
    import time

    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


def _file_ids(page) -> set:
    return {int(f["id"]) for f in page._files}           # noqa: SLF001


def _table_nos(page) -> list:
    t = page._orders_table                               # noqa: SLF001
    return [t.item(r, 0).text() for r in range(t.rowCount())]


def _card(page, key):
    model = page._order_grid.card_model()                # noqa: SLF001
    return model.item(model.row_of_key(key))


# ---------------------------------------------------------------- 建页不碰库

def test_building_the_page_touches_no_database(monkeypatch) -> None:
    """建页零副作用：资源页 refresh 里有「补 LS 号」这条写操作，建窗口时不许走到它。"""
    from bll.store import db as db_mod

    def boom(*a, **k):
        raise AssertionError("建页时连了库")

    monkeypatch.setattr(db_mod, "connect", boom)
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    assert page.folder_key() is None and page.current_section() == "orders"
    assert page._count_badge.isHidden(), "还没列过就摆一个数目，是在说「没有」"  # noqa: SLF001
    assert page.folder_feed() is page.folder_feed(), "交给首页的只能是同一份"
    assert page.folder_feed().model is page._folder_model         # noqa: SLF001
    assert page.folder_feed().selection is page._folder_selection  # noqa: SLF001
    assert page._order_grid.selectionModel() is page._folder_selection  # noqa: SLF001


def test_status_and_source_names_come_from_card_text() -> None:
    """表格与卡片说同一句话：状态 / 来源的中文只有 card_text 一份。"""
    import activity.orders_activity as oa
    from bll.widgets import card_text

    assert oa._STATUS_ZH is card_text.STATUS_ZH                    # noqa: SLF001
    assert oa._SOURCE_ZH is card_text.SOURCE_ZH                    # noqa: SLF001
    assert oa._FILE_COLUMNS[-1] == "最后修改"                       # noqa: SLF001


def test_the_page_stylesheet_loads_with_theme_tokens_only() -> None:
    """资源页的 QSS 过得了令牌替换（写错一个令牌，整个应用的样式表都装不上、程序起不来）。"""
    from ui.styles.loader import PAGE_STYLES, load_page_stylesheet

    assert PAGE_STYLES["orders"] == "orders.qss"
    qss = load_page_stylesheet("orders")
    assert "#crumbRoot" in qss and "#countBadge" in qss and "@{" not in qss


def test_selftest_and_the_win7_sweep_really_open_the_new_menus() -> None:
    """「更多」「排序」、订单卡片的右键进了自检那份名单（Win7 那次事故栽在菜单从没真 exec 过）；
    Win7 排查脚本逐张卡片网格右键点一遍。"""
    import main
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        labels = {label: fn for label, fn in main.selftest_menu_targets(win)}
        orders = win._pages["orders"]                              # noqa: SLF001
        for label, attr in (("资源页『更多』", "_show_more_menu"), ("资源页『排序』", "_show_sort_menu"),
                            ("资源页『卡片右键』", "show_card_menu")):
            assert labels[label] == getattr(orders, attr)
    finally:
        win.close()
    src = (ROOT / "tools" / "win7_click_sweep.py").read_text(encoding="utf-8")
    assert "findChildren(CardGridView)" in src and "customContextMenuRequested.emit" in src


def test_screenshot_demo_data_only_ever_lands_in_the_selftest_sandbox(monkeypatch, tmp_path) -> None:
    """`--shots` 往库里放演示订单（卡片空着拍不出样子）——**只许**写进自检沙盒库：
    库路径不在 `erpf-selftest-` 临时目录里就一行不写（验证动作不许改生产数据，2026-09-11 那条）。"""
    import main
    from bll.store import db as db_mod

    real_like = tmp_path / "明言大脑电脑版_data" / "erpf.db"
    real_like.parent.mkdir()
    monkeypatch.setattr(db_mod, "default_db_path", lambda: real_like)
    assert main._seed_shot_demo() is False                         # noqa: SLF001
    assert not real_like.exists() or db_mod.connect(str(real_like)).execute(
        "SELECT COUNT(*) FROM orders").fetchone()[0] == 0

    sandbox = tmp_path / "erpf-selftest-abc" / "erpf.db"
    sandbox.parent.mkdir()
    monkeypatch.setattr(db_mod, "default_db_path", lambda: sandbox)
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(str(p or sandbox)))
    assert main._seed_shot_demo() is True                          # noqa: SLF001
    conn = real_connect(str(sandbox))
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 5
    conn.close()
    assert main._seed_shot_demo() is False, "沙盒里已经有单就不再放"   # noqa: SLF001


# ---------------------------------------------------------------- 卡片与表格同一份

def test_cards_and_rows_show_the_same_orders_in_the_same_order(monkeypatch, tmp_path) -> None:
    from bll.widgets.card_text import CardItem

    page, ids, _ = _page(monkeypatch, tmp_path)
    page.set_sort("order_date", remember=False)
    # 按下单日期、新的在前（缺省）：C（9-20）、A（9-10）、B（8-05）
    assert _table_nos(page) == ["JX-C", "JX-A", "JX-B"]
    assert page._order_grid.card_keys() == [ids["C"], ids["A"], ids["B"]]   # noqa: SLF001
    headers = [it.title for it in page._folder_model.items() if not it.is_card]  # noqa: SLF001
    assert headers == ["9月", "8月"]
    assert not page._count_badge.isHidden() and page._count_badge.text() == "3"  # noqa: SLF001
    # 项目名缺了写「项目名：未提供」，**绝不拿合同号顶上**
    c = _card(page, ids["C"])
    assert isinstance(c, CardItem) and c.title == "项目名：未提供" and c.title_missing
    assert "JX-C" not in c.title


def test_clicking_a_card_only_picks_it_and_double_click_enters(monkeypatch, tmp_path) -> None:
    """单击 = 当前单（不筛选、不重列）；双击 = 进文件夹（同资源管理器，2026-09-11 第 5 条）。"""
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        page.set_view_mode("cards", remember=False)
        _settle()
        grid = page._order_grid                                    # noqa: SLF001
        grid.relayout()
        _settle()
        rect = grid.card_rect(ids["B"])
        assert rect.isValid()
        calls = []
        orig = page.refresh
        page.refresh = lambda: (calls.append(1), orig())[1]       # 单击不许整页重列
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        _settle()
        assert page.current_order_id() == ids["B"] and calls == []
        assert page._f_order_no.text() == "" and page.scoped_order_id() is None  # noqa: SLF001
        assert "当前单：JX-B" in page._stats.text()                 # noqa: SLF001
        assert "JX-B" in page._summary.text()                      # noqa: SLF001 - 概况跟着当前单
        table = page._orders_table                                 # noqa: SLF001
        sel = table.selectionModel().selectedRows()
        assert [table.item(i.row(), 0).text() for i in sel] == ["JX-B"], "两种视图同一个选中"
        page.refresh = orig
        QTest.mouseDClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        _settle()
        assert page.folder_key() == ids["B"] and page.current_section() == "files"
    finally:
        page.close()


def test_ctrl_click_keeps_a_multi_selection(monkeypatch, tmp_path) -> None:
    """Ctrl+点第二张：两张都留着选中、当前单换成第二张（P6 复核：原先 120ms 后那次挑单同步
    ClearAndSelect，多选被收回成一张，菜单上「N 张」的批量项点不到）。"""
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    grid = page._order_grid                                        # noqa: SLF001
    try:
        page.set_view_mode("cards", remember=False)
        _settle()
        grid.relayout()
        _settle()
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton,
                         pos=grid.card_rect(ids["A"]).center())
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.ControlModifier, grid.card_rect(ids["B"]).center())
        _wait(250)                                                 # 等那次 120ms 的挑单同步
        model = grid.card_model()
        keys = {model.item(i.row()).key for i in grid.selectionModel().selectedIndexes()}
        assert keys == {ids["A"], ids["B"]}, keys
        assert page.current_order_id() == ids["B"]
        table = page._orders_table                                 # noqa: SLF001
        rows = [table.item(i.row(), 0).text() for i in table.selectionModel().selectedRows()]
        assert "JX-B" in rows, "当前单在表格那边也是选中的（两种视图跟的是同一个当前单）"
    finally:
        # 带修饰键的鼠标事件之后离屏平台的全局修饰键会停在 Ctrl 上（同 test_home_offscreen 那条
        # Shift 的坑），后面用例的 selectRow 会变成「Ctrl+点」——补一次不带修饰键的松开清掉
        QTest.keyRelease(grid, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
        page.close()


def test_keyboard_moves_pick_after_a_short_pause(monkeypatch, tmp_path) -> None:
    """键盘在卡片间走：停下 120ms 才换当前单（每按一格就查一次库会卡）。"""
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        page.set_view_mode("cards", remember=False)
        page.pick_order(ids["C"])
        grid = page._order_grid                                    # noqa: SLF001
        grid.setFocus()
        _settle()
        QTest.keyClick(grid, Qt.Key.Key_Right)
        assert page.current_order_id() == ids["C"], "还没停够就换了当前单"
        _wait(300)
        assert page.current_order_id() == ids["A"]
    finally:
        page.close()


# ---------------------------------------------------------------- 进、出文件夹

def test_enter_and_leave_the_folder_three_ways(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        said = page.enter_folder(ids["A"])
        _settle()
        assert "已打开合同号「JX-A」的文件夹" in said and "2 份文件" in said
        assert page.folder_key() == ids["A"] and page.current_section() == "files"
        assert not page._crumb_title.isHidden() and page._crumb_title.full_text() == "歇甲庄"  # noqa: SLF001
        assert not page._crumb_sep.isHidden() and not page._crumb_more.isHidden()   # noqa: SLF001
        assert "山东冠鲁玻璃" in page._folder_meta.text() and "JX-A" in page._folder_meta.text()  # noqa: SLF001

        # 一：点面包屑上的「资源」
        page._crumb_root.click()                                   # noqa: SLF001
        assert page.folder_key() is None and page.current_section() == "orders"
        assert page._crumb_title.isHidden() and page._crumb_sep.isHidden()   # noqa: SLF001

        # 二：退格（不在输入框里）
        page.enter_folder(ids["A"])
        page._file_grid.setFocus()                                 # noqa: SLF001
        _settle()
        QTest.keyClick(page._file_grid, Qt.Key.Key_Backspace)      # noqa: SLF001
        _settle()
        assert page.folder_key() is None

        # 退格在输入框里是删字，不许把人从文件夹里赶出来
        page.enter_folder(ids["A"])
        page._toggle_filters()                                     # noqa: SLF001 - 展开才看得见输入框
        page._f_project.setText("歇甲")                             # noqa: SLF001
        page._f_project.setFocus()                                 # noqa: SLF001
        _settle()
        QTest.keyClick(page._f_project, Qt.Key.Key_Backspace)      # noqa: SLF001
        _settle()
        assert page._f_project.text() == "歇" and page.folder_key() == ids["A"]  # noqa: SLF001

        # 三：Alt+上
        page._file_grid.setFocus()                                 # noqa: SLF001
        _settle()
        QTest.keyClick(page._file_grid, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)  # noqa: SLF001
        _settle()
        assert page.folder_key() is None
    finally:
        page.close()


def test_missing_project_name_is_said_not_replaced_by_the_contract_number(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["C"])
    assert page._crumb_title.full_text() == "项目名：未提供"         # noqa: SLF001


def test_folder_lists_the_five_route_union_and_ignores_the_list_filters(monkeypatch, tmp_path) -> None:
    """文件夹里是这一单的**全部**文件：自己挂的 + 只经它的任务单挂上来的（五路并集）；
    检索栏里的任务单号这类条件管的是列表摆哪几个文件夹，进了文件夹就不再叠上去。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    page._f_task_no.setText("T1")                                  # noqa: SLF001
    page.refresh()
    assert _file_ids(page) == {ids["f_sheet"]}, "列表层照检索栏筛文件（与改版前一致）"
    page.enter_folder(ids["A"])
    assert _file_ids(page) == {ids["f_own"], ids["f_sheet"]}
    # 只经任务单挂上来的那份，「所属合同号」不许当着这一单的面写「未归属」
    row = next(r for r in range(page._files_table.rowCount())    # noqa: SLF001
               if int(page._files[r]["id"]) == ids["f_sheet"])    # noqa: SLF001
    cell = page._files_table.item(row, 4).text()                   # noqa: SLF001
    assert cell != "未归属" and "JX-A" in cell
    # 文件卡片与表格同一批
    assert set(page._file_grid.card_keys()) == _file_ids(page)     # noqa: SLF001
    assert page._files_table.columnCount() == 7                    # noqa: SLF001


def test_an_untranslatable_doc_kind_is_said_in_words(monkeypatch, tmp_path) -> None:
    """插件直写进共库的单据类型码（`DOC_KIND_ZH` 没有）：表格、卡片、复制出来的都说人话、
    说**同一句**，不摆英文码（铁律 6）。"""
    page, ids, db_path = _page(monkeypatch, tmp_path)
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    conn.execute("UPDATE files SET doc_kind = 'plugin_new_code' WHERE id = ?", (ids["f_own"],))
    conn.commit()
    conn.close()
    page.enter_folder(ids["A"])
    row = next(r for r in range(page._files_table.rowCount())    # noqa: SLF001
               if int(page._files[r]["id"]) == ids["f_own"])      # noqa: SLF001
    cell = page._files_table.item(row, 1).text()                   # noqa: SLF001
    assert cell and "plugin_new_code" not in cell and not cell.isascii()
    model = page._file_grid.card_model()                           # noqa: SLF001
    card = model.item(model.row_of_key(ids["f_own"]))
    assert "plugin_new_code" not in " ".join(card.lines) and "plugin_new_code" not in card.copy_values
    assert card.lines[0].startswith(cell), "卡片上的类型与表格那一格说的是同一句"


def test_refresh_drops_a_folder_that_was_filtered_away(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["A"])
    page._f_customer.setText("别家")                                # noqa: SLF001
    page.refresh()
    assert page.folder_key() is None and page.current_section() == "orders"
    assert "已不在当前范围里" in page._hint.text()                   # noqa: SLF001


def test_picking_another_order_leaves_the_open_folder(monkeypatch, tmp_path) -> None:
    """首页点了另一张卡片（选中是同一个）：资源页不许还停在原来那一单的文件夹里。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["A"])
    page.folder_feed().pick_now(ids["B"])
    assert page.folder_key() is None and page.current_order_id() == ids["B"]
    assert ids["f_own"] in _file_ids(page), "退回列表层后文件要按列表层重列"


def test_scope_view_shows_the_scope_summary_and_log(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.pick_order(ids["A"])
    said = page.enter_scope_view()
    assert "当前范围" in said and page.folder_key() == "scope"
    assert page._crumb_title.full_text() == "当前范围的全部文件"     # noqa: SLF001
    assert page._crumb_more.isHidden(), "范围视图不是某一单，没有这一单的菜单"   # noqa: SLF001
    page.show_section("summary")
    # 选中了 A 也不讲 A：范围视图强制讲范围
    assert page._summary_title.text() == "当前范围的概况"            # noqa: SLF001
    assert "订单：3 个" in page._summary.text()                      # noqa: SLF001
    assert page._log_note.text().startswith("库里")                 # noqa: SLF001
    assert _file_ids(page) == {ids["f_own"], ids["f_sheet"], ids["f_loose"], ids["f_b"]}


def test_the_all_files_icon_next_to_the_heading_enters_the_scope_view(monkeypatch, tmp_path) -> None:
    """「订单文件夹」标题旁那枚「所有文件」图标键（2026-09-25）：常亮、说清看的是范围不进某一单、
    点一下就进范围视图（与「更多」菜单里那一条同一个入口）。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    btn = page._scope_btn                                          # noqa: SLF001
    assert btn.icon_name() == "files"
    assert btn.isEnabled() and not btn.isHidden()
    assert "全部文件" in btn.toolTip() and "不进某一单" in btn.toolTip()
    assert btn.accessibleName() == "所有文件"
    assert page.folder_key() is None
    btn.click()
    _settle()
    assert page.folder_key() == "scope"
    assert not page._crumb_title.isHidden()                          # noqa: SLF001
    assert page._crumb_title.full_text() == "当前范围的全部文件"     # noqa: SLF001
    assert page.current_section() == "files"
    assert _file_ids(page) == {ids["f_own"], ids["f_sheet"], ids["f_loose"], ids["f_b"]}


# ---------------------------------------------------------------- 文件夹里的动作

def test_bind_inside_a_folder_always_asks(monkeypatch, tmp_path) -> None:
    """文件夹里「归到合同号」总是问：归到当前单 = 归回这个文件夹自己，点了什么都没发生。"""
    from PySide6.QtWidgets import QInputDialog

    from bll.store import db as db_mod

    page, ids, db_path = _page(monkeypatch, tmp_path)
    asked: list = []

    def fake_get_item(parent, title, label, items, current, editable):  # noqa: ARG001
        asked.append((list(items), current))
        return next(x for x in items if "JX-B" in x), True

    monkeypatch.setattr(QInputDialog, "getItem", staticmethod(fake_get_item))
    page.enter_folder(ids["A"])
    page._exec_dialogs = True                                      # noqa: SLF001
    assert page._file_grid.select_key(ids["f_own"])                # noqa: SLF001
    said = page.bind_selected_files_to_order()
    assert asked, "有当前单也得问"
    items, start = asked[0]
    assert "JX-A" in items[start], "清单先指着这一单，挑别的才算挪走"
    assert "JX-B" in said
    conn = db_mod.connect(db_path)
    assert conn.execute("SELECT order_id FROM files WHERE id = ?", (ids["f_own"],)).fetchone()[0] == ids["B"]
    conn.close()

    # 列表层有当前单时照旧不问（改版前的口径不动）
    asked.clear()
    page.leave_folder()
    page.pick_order(ids["A"])
    page.set_view_mode("rows", remember=False)
    r = next(i for i, f in enumerate(page._files) if int(f["id"]) == ids["f_loose"])  # noqa: SLF001
    page._files_table.selectRow(r)                                 # noqa: SLF001
    page.bind_selected_files_to_order()
    assert asked == []


def test_disabled_delete_button_says_why(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    btn = page._del_order_btn                                      # noqa: SLF001
    assert not btn.isEnabled()
    assert "点中那一行" in btn.toolTip() and "填完整合同号" in btn.toolTip()
    page.pick_order(ids["A"])
    assert btn.isEnabled() and "只删当前合同号本身" in btn.toolTip()


def test_one_sentence_says_how_to_pick_an_order(monkeypatch, tmp_path) -> None:
    page, _ids, _ = _page(monkeypatch, tmp_path)
    how = page._how_to_pick()                                      # noqa: SLF001
    assert "点中那一行" in how and "填完整合同号" in how and "资源页" in how
    for fn in (page.rename_current_order, page.delete_current_order, page.doc_no_dialog,
               page.export_doc_via_format, page.enter_folder):
        assert how in fn(), fn.__name__


def test_file_cards_open_with_preview_and_share_the_selection(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["A"])
    seen: list = []
    monkeypatch.setattr(page, "_preview_file", lambda row: seen.append(row) or "")
    model = page._file_grid.card_model()                           # noqa: SLF001
    card = model.item(model.row_of_key(ids["f_own"]))
    page._file_grid.open_requested.emit(card)                      # noqa: SLF001
    assert [int(r["id"]) for r in seen] == [ids["f_own"]]
    # 卡片菜单第一项就是「预览」
    menu = page._file_grid_menu.build_menu(page._file_grid.card_rect(ids["f_own"]).center())  # noqa: SLF001
    assert menu.actions()[0].text() == "预览"
    # 在表里选、切成卡片还是那一份（同资源管理器）；反过来也一样
    page.set_view_mode("rows", remember=False)
    r = next(i for i, f in enumerate(page._files) if int(f["id"]) == ids["f_sheet"])  # noqa: SLF001
    page._files_table.selectRow(r)                                 # noqa: SLF001
    page.set_view_mode("cards", remember=False)
    assert [int(f["id"]) for f in page._selected_files()] == [ids["f_sheet"]]  # noqa: SLF001
    assert page._file_grid.select_key(ids["f_own"])                # noqa: SLF001
    page.set_view_mode("rows", remember=False)
    assert [int(f["id"]) for f in page._selected_files()] == [ids["f_own"]]    # noqa: SLF001


# ---------------------------------------------------------------- apply_params：每一个 focus 词

_EVERY_FOCUS = ("orders", "files", "drawings", "overview", "summary", "log", "changes",
                "chat", "messages", "import", "export", "customer",
                "folder", "scope", "filter")


@pytest.mark.parametrize("focus", _EVERY_FOCUS)
def test_every_focus_key_lands_somewhere_and_says_so(monkeypatch, tmp_path, focus) -> None:
    """旧的 focus 词一个都不许丢（AI 契约），新的 folder / scope / filter 各有去处。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    exported: list = []
    monkeypatch.setattr(page, "_export_doc",
                        lambda form_key: exported.append((form_key, page.current_order_id())) or "出了")
    page.pick_order(ids["A"])
    said = page.apply_params({"focus": focus})
    assert said.startswith("已打开资源页，") and said.endswith("。")
    want = {"orders": ("orders", None), "files": ("files", ids["A"]), "drawings": ("files", ids["A"]),
            "folder": ("files", ids["A"]), "overview": ("summary", ids["A"]),
            "summary": ("summary", ids["A"]), "log": ("log", ids["A"]), "changes": ("log", ids["A"]),
            "scope": ("files", "scope"), "filter": ("orders", None)}
    if focus in want:
        section, key = want[focus]
        assert page.current_section() == section and page.folder_key() == key, (focus, said)
    if focus in ("chat", "messages"):
        assert "沟通记录页签已下线" in said
    if focus == "import":
        assert "导入资料" in said
    if focus == "export":
        assert exported == [("order", ids["A"])]
    if focus == "customer":
        assert "资料已打开" in said
    if focus == "filter":
        assert not page._filters_collapsed and "检索栏" in said   # noqa: SLF001


@pytest.mark.parametrize("focus", ("files", "summary", "log"))
def test_folder_sections_without_a_current_order_fall_back_to_the_scope_view(
        monkeypatch, tmp_path, focus) -> None:
    page, _ids, _ = _page(monkeypatch, tmp_path)
    said = page.apply_params({"focus": focus})
    assert page.folder_key() == "scope" and page.current_section() == focus, said


def test_a_stale_pick_does_not_beat_the_named_order_on_the_way_back(monkeypatch, tmp_path) -> None:
    """报价页回程点名 A 出合同，而人之前点中过 B：出的必须是 A（2026-09-24 查出的旧 bug）。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    exported: list = []
    monkeypatch.setattr(page, "_export_doc",
                        lambda form_key: exported.append((form_key, page.current_order_id())) or "")
    page.pick_order(ids["B"])
    page.apply_params({"order_no": "JX-A", "focus": "export", "doc": "contract"})
    assert exported == [("contract", ids["A"])]


def test_order_id_of_a_filtered_away_order_clears_the_filter_and_says_so(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    page._f_customer.setText("别家")                                # noqa: SLF001
    page.refresh()
    assert _table_nos(page) == ["JX-B"]
    said = page.apply_params({"order_id": ids["A"]})
    assert "筛掉了" in said and "为了看到它" in said and "JX-A" in said
    assert page._f_customer.text() == "" and page.current_order_id() == ids["A"]  # noqa: SLF001
    assert page.current_section() == "orders", "只锁定不进文件夹"
    assert page._order_grid.current_item().key == ids["A"], "那张卡片选中了"  # noqa: SLF001


def test_order_id_with_focus_folder_opens_that_folder(monkeypatch, tmp_path) -> None:
    """首页双击卡片交过来的就是 {order_id, focus: folder}。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["B"])
    said = page.on_enter({"order_id": ids["A"], "focus": "folder"})
    assert page.folder_key() == ids["A"] and page.current_section() == "files"
    assert "JX-A" in said


def test_keyword_hit_on_a_task_sheet_with_an_order_enters_that_folder(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    said = page.apply_params({"keyword": "T1"})
    assert "已定位到「T1」" in said and page.folder_key() == ids["A"]
    said = page.apply_params({"keyword": "JX-B"})
    assert "已锁定订单「JX-B」" in said and page.current_section() == "orders"
    assert page.current_order_id() == ids["B"] and page._f_order_no.text() == ""  # noqa: SLF001


# ---------------------------------------------------------------- 「更多」「排序」、视图切换

def test_more_menu_items_and_where_they_go(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    menu = page._show_more_menu()                                  # noqa: SLF001
    assert isinstance(menu, QMenu)
    assert [a.text() for a in menu.actions()] == [
        "价目表与报价", "加价规则", "Excel 编辑", "", "交付导出", "导出台账", "",
        "当前范围的全部文件、概况与更改记录", "", "客户资料…"]
    assert all(a.toolTip() for a in menu.actions() if a.text())
    jumps: list = []
    page.navigate.connect(lambda k, p: jumps.append((k, p)))
    page.pick_order(ids["A"])
    acts = {a.text(): a for a in page._show_more_menu().actions()}  # noqa: SLF001
    acts["价目表与报价"].trigger()
    acts["加价规则"].trigger()
    acts["Excel 编辑"].trigger()
    acts["交付导出"].trigger()
    assert jumps == [("pricing", {"order_id": ids["A"]}), ("pricing", {"focus": "rules"}),
                     ("excel", None), ("deliver", None)]
    acts["当前范围的全部文件、概况与更改记录"].trigger()
    assert page.folder_key() == "scope"


def test_view_toggle_keeps_the_selection_and_is_remembered(monkeypatch, tmp_path) -> None:
    from bll.config import load_ui_config

    page, ids, _ = _page(monkeypatch, tmp_path)
    page.set_view_mode("cards")
    page.pick_order(ids["A"])
    rows_btn = next(b for m, b in page._view_btn_pairs if m == "rows")  # noqa: SLF001
    rows_btn.click()
    assert page.view_mode() == "rows" and page._list_stack.currentIndex() == 1  # noqa: SLF001
    assert rows_btn.isChecked()
    sel = page._orders_table.selectionModel().selectedRows()       # noqa: SLF001
    assert [page._orders_table.item(i.row(), 0).text() for i in sel] == ["JX-A"]  # noqa: SLF001
    assert load_ui_config()["cards"]["view"] == "rows"
    # 下次打开还是一行一条
    from activity.orders_activity import OrdersActivity

    again = OrdersActivity()
    assert again.view_mode() == "rows" and again._list_stack.currentIndex() == 1  # noqa: SLF001
    page.set_view_mode("cards")
    assert page._order_grid.current_item().key == ids["A"]         # noqa: SLF001
    assert load_ui_config()["cards"]["view"] == "cards"


def test_sort_regroups_both_views_and_is_remembered(monkeypatch, tmp_path) -> None:
    from bll.config import load_ui_config

    page, ids, _ = _page(monkeypatch, tmp_path)
    page.set_sort("order_date")
    assert [it.title for it in page._folder_model.items() if not it.is_card] == ["9月", "8月"]  # noqa: SLF001
    menu = page._show_sort_menu()                                  # noqa: SLF001
    acts = menu.actions()
    assert [a.text() for a in acts] == ["按下单日期（新的在前）", "按最近改动（新的在前）", "按合同号"]
    assert all(a.isCheckable() for a in acts) and [a.isChecked() for a in acts] == [True, False, False]
    acts[2].trigger()
    assert page.current_sort() == "contract_no"
    assert _table_nos(page) == ["JX-A", "JX-B", "JX-C"]
    assert page._order_grid.card_keys() == [ids["A"], ids["B"], ids["C"]]   # noqa: SLF001
    assert all(it.is_card for it in page._folder_model.items()), "按合同号排不分月份组"  # noqa: SLF001
    assert load_ui_config()["cards"]["sort"] == "contract_no"
    assert "不认识" in page.set_sort("乱写的")


# ---------------------------------------------------------------- 菜单：卡片、行、面包屑同一份

def _texts(menu) -> list:
    """菜单项的文字；两种视图**本来就该**说法不同的两项归一：「复制「指着的那一格」」与
    「复制整行 / 复制全部信息」（卡片不是一行，table_menu 那边定的口径）。"""
    out = []
    for a in menu.actions():
        t = a.text()
        if t.startswith("复制整行") or t.startswith("复制全部信息"):
            t = "复制全部"
        elif t.startswith("复制「"):
            t = "复制这一格"
        out.append(t)
    return out


def test_card_row_and_crumb_menus_offer_the_same_items(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        page.set_view_mode("cards", remember=False)
        page._order_grid.relayout()                                # noqa: SLF001
        _settle()
        card_menu = page._order_menu.build_menu(page._order_grid.card_rect(ids["A"]).center())  # noqa: SLF001
        row = _table_nos(page).index("JX-A")
        rect = page._orders_table.visualItemRect(page._orders_table.item(row, 3))  # noqa: SLF001
        row_menu = page._orders_menu.build_menu(rect.center())     # noqa: SLF001
        # 复制这一格那一项写的是指着的那一格（卡片上指的是项目名、表上是项目名那一格），其余逐项相同
        card_t, row_t = _texts(card_menu), _texts(row_menu)
        assert card_t[0] == row_t[0] == "打开"
        assert card_t == row_t
        for want in ("看这一单的文件", "填单据号…", "换合同号…", "客户资料…", "按库里这一单出合同…"):
            assert want in card_t
        page.enter_folder(ids["A"])
        crumb = page._show_crumb_menu()                            # noqa: SLF001
        assert [t for t in _texts(crumb) if not t.startswith("复制")] == \
            [t for t in card_t if not t.startswith("复制")]
        assert isinstance(page.show_card_menu(), QMenu)
    finally:
        page.close()


def test_the_selftest_card_menu_never_picks_an_order_behind_your_back(monkeypatch, tmp_path) -> None:
    """自检从 `show_card_menu` 弹卡片菜单：没有当前那张时指空白，不许顺手选中一张（当前单悄悄换了）。"""
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        page.set_view_mode("cards", remember=False)
        page._order_grid.relayout()                                # noqa: SLF001
        _settle()
        menu = page.show_card_menu()
        _wait(200)
        assert page.current_order_id() is None
        first = menu.actions()[0]
        assert first.text() == "打开" and not first.isEnabled()
        page.pick_order(ids["A"])
        menu = page.show_card_menu()
        assert menu.actions()[0].isEnabled() and page.current_order_id() == ids["A"]
    finally:
        page.close()


def test_see_this_orders_files_really_enters_the_folder(monkeypatch, tmp_path) -> None:
    """「看这一单的文件」2026-09-24 起真的进文件夹（此前只是按合同号筛了一下，悬停说的和做的不是一回事）。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    menu = QMenu()
    rows = [o for o in page._order_rows if int(o["id"]) == ids["B"]]   # noqa: SLF001
    page._orders_menu_extra(menu, rows)                            # noqa: SLF001
    next(a for a in menu.actions() if a.text() == "看这一单的文件").trigger()
    assert page.folder_key() == ids["B"] and page._f_order_no.text() == ""  # noqa: SLF001
    assert _file_ids(page) == {ids["f_b"]}


# ---------------------------------------------------------------- 拖文件到卡片上

def test_dropping_on_a_card_enters_that_folder_and_imports_into_it(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    page, ids, db_path = _page(monkeypatch, tmp_path, show=True)
    try:
        page.set_view_mode("cards", remember=False)
        grid = page._order_grid                                    # noqa: SLF001
        grid.relayout()
        _settle()
        vp = grid.viewport()
        center = grid.card_rect(ids["B"]).center()
        QCursor.setPos(vp.mapToGlobal(center))
        _settle()
        f = tmp_path / "拖到B上的图.dxf"
        f.write_text("0\nEOF\n", encoding="utf-8")
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(f))])
        # Qt 把拖动中的 DragMove / Drop 投给「接了 DragEnter 的那一个」（QDragManager 的当前目标），
        # 所以照真拖放的顺序来：先进、再移、再放
        enter = QDragEnterEvent(center, Qt.DropAction.CopyAction, mime,
                                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(vp, enter)
        move = QDragMoveEvent(center, Qt.DropAction.CopyAction, mime,
                              Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(vp, move)
        assert page.drop_target() == ids["B"]
        assert grid.drop_row() == grid.card_model().row_of_key(ids["B"]), "拖到哪张上要圈出来"
        drop = QDropEvent(QPointF(center), Qt.DropAction.CopyAction, mime,
                          Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(vp, drop)
        _settle()
        assert page.folder_key() == ids["B"] and page.current_section() == "files"
        assert grid.drop_row() == -1
        conn = db_mod.connect(db_path)
        got = conn.execute("SELECT order_id FROM files WHERE src_path LIKE ?", ("%拖到B上的图.dxf",)).fetchone()
        conn.close()
        assert got is not None and got[0] == ids["B"]
    finally:
        page.close()


def test_dropping_on_blank_space_without_a_current_order_opens_the_scope_view(monkeypatch, tmp_path) -> None:
    page, _ids, _ = _page(monkeypatch, tmp_path)
    f = tmp_path / "随手拖进来的.dxf"
    f.write_text("0\nEOF\n", encoding="utf-8")
    page.on_files_dropped([str(f)])
    assert page.folder_key() == "scope" and page.current_section() == "files"


# ---------------------------------------------------------------- 交给首页的 FolderFeed

def test_folder_feed_contract(monkeypatch, tmp_path) -> None:
    from bll.store import db as db_mod

    page, ids, db_path = _page(monkeypatch, tmp_path)
    feed = page.folder_feed()
    fired: list = []
    feed.changed.connect(lambda: fired.append(1))

    st = feed.state()
    assert set(st) == {"count", "filter_note", "db_why", "current_label"}
    assert st["count"] == 3 and st["db_why"] == "" and st["current_label"] == "" and st["filter_note"] == ""

    # 刷新：补号那句话攒着，取一次就清
    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO orders(contract_no, customer, project_name) VALUES('', '新客户', '新项目')")
    conn.commit()
    conn.close()
    # 刚在库里直接加了一单，页面不知道（2026-09-25 起不带 force 的 refresh 只在过期 / 标了「变了」时才列）
    feed.refresh(force=True)
    assert fired, "列完要告诉首页"
    assert feed.state()["count"] == 4
    notice = feed.take_notice()
    assert "自动补上临时号" in notice and feed.take_notice() == ""

    fired.clear()
    assert "JX-B" in feed.pick_now(ids["B"])
    assert fired and page.current_order_id() == ids["B"] and feed.state()["current_label"] == "JX-B"

    assert [k for k, _l in feed.sort_choices()] == ["order_date", "updated", "contract_no"]
    feed.set_sort("contract_no")
    assert feed.current_sort() == "contract_no"

    page._f_customer.setText("别家")                                # noqa: SLF001
    page.refresh()
    assert "别家" in feed.state()["filter_note"]
    feed.clear_filters()
    assert page._f_customer.text() == "" and feed.state()["filter_note"] == ""  # noqa: SLF001


def test_folder_feed_menu_on_another_grid_opens_the_folder_through_navigation(monkeypatch, tmp_path) -> None:
    """首页那一网格用同一个模型与选中，右键「打开」跳到资源页再进文件夹（首页上没有文件夹可进）。"""
    from ui.widgets.card_grid import CardGridView

    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        feed = page.folder_feed()
        home_grid = CardGridView(kind="folder")
        home_grid.setModel(feed.model)
        home_grid.setSelectionModel(feed.selection)
        home_grid.resize(800, 500)
        home_grid.show()
        home_grid.relayout()
        _settle()
        said_to_home: list = []
        menu_obj = feed.install_menu(home_grid, on_result=said_to_home.append)
        jumps: list = []
        page.navigate.connect(lambda k, p: jumps.append((k, p)))
        menu = menu_obj.build_menu(home_grid.card_rect(ids["A"]).center())
        acts = {a.text(): a for a in menu.actions()}
        acts["打开"].trigger()
        assert jumps == [("orders", {"order_id": ids["A"], "focus": "folder"})]
        # 在首页上点了这一张（右键先选中它）：两边的选中是同一个
        assert page._order_grid.current_item().key == ids["A"]     # noqa: SLF001
        jumps.clear()
        acts["看这一单的文件"].trigger()
        assert jumps == [("orders", {"order_id": ids["A"], "focus": "folder"})]
        assert page.folder_key() is None, "首页那边点的，资源页自己不跳"
        home_grid.close()
    finally:
        page.close()


def test_folder_feed_says_why_when_the_database_is_down(monkeypatch, tmp_path) -> None:
    page, _ids, _ = _page(monkeypatch, tmp_path)
    from bll.store import db as db_mod

    def boom(*a, **k):
        raise OSError("还没登录公司账号")

    monkeypatch.setattr(db_mod, "connect", boom)
    page._folder_model.set_items([])                               # noqa: SLF001 - 模拟启动时一张都没列出来
    page._folders_listed_at = None                                 # noqa: SLF001 - 同上：从没列过，进首页一定会列
    page.folder_feed().refresh()
    st = page.folder_feed().state()
    assert st["db_why"] == "还没登录公司账号"
    assert page._order_grid.showing_empty_text()                   # noqa: SLF001
    assert "列不出订单" in page._order_grid.empty_text() and "还没登录公司账号" in page._order_grid.empty_text()  # noqa: SLF001
