"""资源页（原接单页，2026-09-24 明言大脑电脑版改版）的离屏闭环：卡片网格、文件夹、面包屑、
「更多」「排序」、视图切换、拖到卡片上导入、交给首页的 FolderFeed。

用户原话：文件夹要摆成「大的圆角卡片，一行最多五六个（右半边开着明言AI 时两三个）」，每张卡片上
最要紧的是项目名称（最大、加粗）、客户、合同号（2026-10-23 起是订单号）；像 Windows 资源管理器那样能在「大图标」与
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

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QCursor, QDragEnterEvent, QDragMoveEvent, QDropEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu  # noqa: E402
from tests import probes_shell as ps  # noqa: E402
from tests.probes_pages import file_view_mode, select_order  # noqa: E402
from tests.every_row import every_row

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
            "INSERT INTO orders(order_no, customer, project_name, order_date) VALUES(?,?,?,?)",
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
    # 首页那一份是资源页那一份少了项目卡片（2026-12-13），由资源页同时换
    assert page.folder_feed().model is page._home_folder_model    # noqa: SLF001
    # 2026-09-28 起选中只是样子，不交给首页（首页的网格有自己的一份）
    assert not hasattr(page.folder_feed(), "selection")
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
    assert ps.card_keys(page._order_grid) == [ids["C"], ids["A"], ids["B"]]  # noqa: SLF001
    headers = [it.title for it in page._folder_model.items() if not it.is_card]  # noqa: SLF001
    assert headers == ["9月", "8月"]
    assert not page._count_badge.isHidden() and page._count_badge.text() == "3"  # noqa: SLF001
    # 项目名缺了写「项目名：未提供」，**绝不拿合同号顶上**
    c = _card(page, ids["C"])
    assert isinstance(c, CardItem) and c.title == "项目名：未提供" and c.title_missing
    assert "JX-C" not in c.title


def test_clicking_a_card_only_selects_it_and_double_click_enters(monkeypatch, tmp_path) -> None:
    """单击 = 只改选中的样子（不定当前单、不写字、不重列）；双击 = 进文件夹、它才成为当前单
    （2026-09-28 用户：「单击一个文件夹后台不应该有任何的计算和操作」，同资源管理器）。
    零后台动作那一半（连库、计时器、feed.changed）在 test_single_click_is_inert_offscreen 里钉着。"""
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        page.set_view_mode("cards", remember=False)
        _settle()
        grid = page._order_grid                                    # noqa: SLF001
        ps.relayout(grid)
        _settle()
        rect = grid.card_rect(ids["B"])
        assert rect.isValid()
        stats, summary = page._stats.text(), page._summary.text()  # noqa: SLF001
        calls = []
        orig = page.refresh
        page.refresh = lambda: (calls.append(1), orig())[1]       # 单击不许整页重列
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        _settle()
        assert grid.current_item().key == ids["B"], "单击照样把那张卡片画成选中"
        assert page.current_order_id() is None and calls == []
        assert page._f_order_no.text() == "" and page.scoped_order_id() is None  # noqa: SLF001
        assert page._stats.text() == stats and page._summary.text() == summary  # noqa: SLF001
        page.refresh = orig
        QTest.mouseDClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
        _settle()
        assert page.folder_key() == ids["B"] and page.current_section() == "files"
        assert page.current_order_id() == ids["B"], "点进去的那个文件夹才是当前单"
        assert "当前单：JX-B" in page._stats.text()                 # noqa: SLF001
    finally:
        page.close()


def test_ctrl_click_keeps_a_multi_selection(monkeypatch, tmp_path) -> None:
    """Ctrl+点第二张：两张都留着选中（菜单上「N 张」的批量项要点得到），当前单一直没有。"""
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    grid = page._order_grid                                        # noqa: SLF001
    try:
        page.set_view_mode("cards", remember=False)
        _settle()
        ps.relayout(grid)
        _settle()
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton,
                         pos=grid.card_rect(ids["A"]).center())
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton,
                         Qt.KeyboardModifier.ControlModifier, grid.card_rect(ids["B"]).center())
        _wait(250)                                                 # 原先那次 120ms 的挑单同步：等过也不许来
        model = grid.card_model()
        keys = {model.item(i.row()).key for i in grid.selectionModel().selectedIndexes()}
        assert keys == {ids["A"], ids["B"]}, keys
        assert page.current_order_id() is None
    finally:
        # 带修饰键的鼠标事件之后离屏平台的全局修饰键会停在 Ctrl 上（同 test_home_offscreen 那条
        # Shift 的坑），后面用例的 selectRow 会变成「Ctrl+点」——补一次不带修饰键的松开清掉
        QTest.keyRelease(grid, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
        page.close()


def test_keyboard_moves_only_the_highlight(monkeypatch, tmp_path) -> None:
    """键盘在卡片间走：只挪高亮，停多久都不换当前单（原先停下 120ms 就换、连一次库）；
    回车才进那个文件夹。"""
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        page.set_view_mode("cards", remember=False)
        grid = page._order_grid                                    # noqa: SLF001
        grid.select_key(ids["C"])
        grid.setFocus()
        _settle()
        QTest.keyClick(grid, Qt.Key.Key_Right)
        _wait(300)
        assert grid.current_item().key == ids["A"] and page.current_order_id() is None
        QTest.keyClick(grid, Qt.Key.Key_Return)
        _settle()
        assert page.folder_key() == ids["A"] and page.current_order_id() == ids["A"]
    finally:
        page.close()


# ---------------------------------------------------------------- 进、出文件夹

def test_enter_and_leave_the_folder_three_ways(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        said = page.enter_folder(ids["A"])
        _settle()
        assert "已打开订单号「JX-A」的文件夹" in said and "2 份文件" in said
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
    检索栏里的业务员这类条件管的是列表摆哪几个文件夹，进了文件夹就不再叠上去。
    （2026-10-23 之前拿「任务单号」那一格测，那一格随只用订单号删了，换成同样只筛任务单的业务员。）"""
    page, ids, db_path = _page(monkeypatch, tmp_path)
    from bll.store import db as db_mod

    conn = db_mod.connect(db_path)
    conn.execute("UPDATE task_sheets SET salesman = '张三'")
    conn.commit()
    conn.close()
    page.refresh()                                                 # 业务员下拉的选项现取
    page._f_salesman.setCurrentIndex(page._f_salesman.findData("张三"))   # noqa: SLF001 - 选了就重列
    assert _file_ids(page) == {ids["f_sheet"]}, "列表层照检索栏筛文件（与改版前一致）"
    page.enter_folder(ids["A"])
    assert _file_ids(page) == {ids["f_own"], ids["f_sheet"]}
    # 只经任务单挂上来的那份，「所属订单」不许当着这一单的面写「未归属」
    row = next(r for r in range(page._files_table.rowCount())    # noqa: SLF001
               if int(page._files[r]["id"]) == ids["f_sheet"])    # noqa: SLF001
    cell = page._files_table.item(row, 4).text()                   # noqa: SLF001
    assert cell != "未归属" and "JX-A" in cell
    # 文件卡片与表格同一批
    assert set(ps.card_keys(page._file_grid)) == _file_ids(page)   # noqa: SLF001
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


def test_naming_another_order_moves_from_one_folder_to_the_other(monkeypatch, tmp_path) -> None:
    """首页双击另一张卡片（交过来的是 {order_id, focus: folder}）：从 A 的文件夹出来、进 B 的——
    不许还停在原来那一单的文件夹里（看着 A、改的是 B）。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["A"])
    said = page.apply_params({"order_id": ids["B"], "focus": "folder"})
    assert page.folder_key() == ids["B"] and page.current_order_id() == ids["B"]
    assert _file_ids(page) == {ids["f_b"]}, "文件按 B 的文件夹重列"
    assert "JX-B" in said


def test_leaving_the_folder_releases_it_and_highlights_the_card_you_came_from(monkeypatch, tmp_path) -> None:
    """同资源管理器「向上」：出来之后那一单不再是当前单，只把那张卡片 / 那一行画成选中
    （2026-09-28：不留一个看不见的「上回点进去过的」当前单）。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["B"])
    assert page.current_order_id() == ids["B"]
    page.leave_folder()
    assert page.folder_key() is None and page.current_order_id() is None
    assert "当前单" not in page._stats.text()                         # noqa: SLF001
    assert [it.key for it in page._order_grid.selected_items()] == [ids["B"]]   # noqa: SLF001
    assert page._order_grid.current_item().key == ids["B"]         # noqa: SLF001
    t = page._orders_table                                         # noqa: SLF001
    assert [t.item(i.row(), 0).text() for i in t.selectionModel().selectedRows()] == ["JX-B"]
    # 检索栏锁着的那一单出来之后照旧是当前单（那把锁是人明着填的，看得见）
    select_order(page, "JX-A")
    page.enter_folder()
    assert page.folder_key() == ids["A"]
    page.leave_folder()
    assert page.current_order_id() == ids["A"]


def test_scope_view_shows_the_scope_summary_and_log(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["A"])
    said = page.enter_scope_view()
    assert "当前范围" in said and page.folder_key() == "scope"
    assert page._crumb_title.full_text() == "当前范围的全部文件"     # noqa: SLF001
    assert page._crumb_more.isHidden(), "范围视图不是某一单，没有这一单的菜单"   # noqa: SLF001
    page.show_section("summary")
    # 刚从 A 的文件夹过来也不讲 A：范围视图强制讲范围
    assert page._summary_title.text() == "当前范围的概况"            # noqa: SLF001
    assert "订单：3 个" in page._summary.text()                      # noqa: SLF001
    assert page._log_note.text().startswith("库里")                 # noqa: SLF001
    assert _file_ids(page) == {ids["f_own"], ids["f_sheet"], ids["f_loose"], ids["f_b"]}


def test_the_all_files_icon_next_to_the_heading_enters_the_scope_view(monkeypatch, tmp_path) -> None:
    """「订单文件夹」标题旁那枚「所有文件」图标键（2026-09-25）：常亮、悬停与读屏名就是名字
    （2026-09-28 铁律 12：不接说明）、点一下就进范围视图（与「更多」菜单里那一条同一个入口）。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    btn = page._scope_btn                                          # noqa: SLF001
    assert ps.icon_name(btn) == "files"
    assert btn.isEnabled() and not btn.isHidden()
    assert btn.toolTip() == btn.accessibleName() == "所有文件"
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

    # 列表层有当前单（检索栏锁着 A）时照旧不问（改版前的口径不动）
    asked.clear()
    page.leave_folder()
    select_order(page, "JX-A")
    page.set_view_mode("rows", remember=False)
    r = next(i for i, f in enumerate(page._files) if int(f["id"]) == ids["f_sheet"])  # noqa: SLF001
    page._files_table.selectRow(r)                                 # noqa: SLF001
    page.bind_selected_files_to_order()
    assert asked == []


def test_the_delete_button_follows_the_current_order_and_says_nothing_when_grey(monkeypatch, tmp_path) -> None:
    """灰着的按钮不说为什么（2026-09-28 铁律 12）；进了文件夹就亮，亮着也不挂说明——字就是名字。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    btn = page._del_order_btn                                      # noqa: SLF001
    assert not btn.isEnabled() and btn.toolTip() == ""
    page.enter_folder(ids["A"])
    assert btn.isEnabled() and btn.toolTip() == ""


def test_one_sentence_says_why_there_is_no_current_order(monkeypatch, tmp_path) -> None:
    """「为什么没有当前单」只有一句，几处共用（措辞不同、说法必须一致）；单击不再定当前单之后，
    它不许再叫人去「点中那一行」（那是假话），也只说原因、不说去哪儿点哪儿。"""
    page, _ids, _ = _page(monkeypatch, tmp_path)
    how = page._how_to_pick()                                      # noqa: SLF001
    assert "文件夹" in how and "完整订单号" in how
    assert "点中" not in how and "双击" not in how and "右键" not in how
    assert not hasattr(page, "doc_no_dialog"), "填单据号 2026-10-23 随只用订单号删了"
    for fn in (page.rename_current_order, page.delete_current_order,
               page.export_doc_via_format, page.enter_folder, page.quote_current_order):
        said = fn()
        assert how in said and said.startswith("没有当前单，"), (fn.__name__, said)
        # 只说结果与原因，不接下一步（「再点「X」」「先选一单再…」）
        assert "再点" not in said and "先选" not in said and "先锁定" not in said, (fn.__name__, said)
    # 「价目表与报价」照样跳过去，只说事实：选中一张卡片不等于有当前单，不许说「还没选中哪一单」
    said = page.open_pricing()
    assert said == "已转到报价页（没有当前单）"


def test_file_cards_open_with_preview_and_share_the_selection(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    page.enter_folder(ids["A"])
    seen: list = []
    monkeypatch.setattr(page, "_preview_file", lambda row: seen.append(row) or "")
    model = page._file_grid.card_model()                           # noqa: SLF001
    card = model.item(model.row_of_key(ids["f_own"]))
    page._file_grid.open_requested.emit(card)                      # noqa: SLF001
    assert [int(r["id"]) for r in seen] == [ids["f_own"]]
    # 卡片菜单不摆「预览」与复制那几项（2026-12-07 第 9 条：双击就是预览、Ctrl+C 照旧复制），第一项是「用电脑程序打开」
    menu = page._file_grid_menu.build_menu(page._file_grid.card_rect(ids["f_own"]).center())  # noqa: SLF001
    texts = [a.text() for a in menu.actions() if a.text()]
    assert texts[0] == "用电脑程序打开" and "预览" not in texts
    assert not any(t.startswith("复制") for t in texts)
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


@every_row("focus", _EVERY_FOCUS)
def test_every_focus_key_lands_somewhere_and_says_so(monkeypatch, tmp_path, focus) -> None:
    """旧的 focus 词一个都不许丢（AI 契约），新的 folder / scope / filter 各有去处。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    exported: list = []
    monkeypatch.setattr(page, "_export_doc",
                        lambda form_key: exported.append((form_key, page.current_order_id())) or "出了")
    select_order(page, "JX-A")                                      # 检索栏锁着 A（单击不再定当前单）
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


@every_row("focus", ("files", "summary", "log"))
def test_folder_sections_without_a_current_order_fall_back_to_the_scope_view(
        monkeypatch, tmp_path, focus) -> None:
    page, _ids, _ = _page(monkeypatch, tmp_path)
    said = page.apply_params({"focus": focus})
    assert page.folder_key() == "scope" and page.current_section() == focus, said


def test_the_named_order_wins_on_the_way_back(monkeypatch, tmp_path) -> None:
    """报价页回程点名 A 出合同，而人之前开过 B 的文件夹、又在列表里点亮了 B：出的必须是 A
    （2026-09-24 查出的旧 bug：那时点中的行压过点名的合同号）。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    exported: list = []
    monkeypatch.setattr(page, "_export_doc",
                        lambda form_key: exported.append((form_key, page.current_order_id())) or "")
    page.enter_folder(ids["B"])
    page.leave_folder()
    page._order_grid.select_key(ids["B"])                          # noqa: SLF001 - 只是样子
    page.apply_params({"order_no": "JX-A", "focus": "export", "doc": "contract"})
    assert exported == [("contract", ids["A"])]


def test_order_id_of_a_filtered_away_order_clears_the_filter_and_enters_it(monkeypatch, tmp_path) -> None:
    """程序点名一单（`order_id`）= 进那一单的文件夹（2026-09-28：看得见的跳转，不再悄悄锁定）；
    被检索栏筛掉了就清掉筛选，清了要说。"""
    page, ids, _ = _page(monkeypatch, tmp_path)
    page._f_customer.setText("别家")                                # noqa: SLF001
    page.refresh()
    assert _table_nos(page) == ["JX-B"]
    said = page.apply_params({"order_id": ids["A"]})
    assert "筛掉了" in said and "为了看到它" in said and "JX-A" in said
    assert page._f_customer.text() == "" and page.current_order_id() == ids["A"]  # noqa: SLF001
    assert page.folder_key() == ids["A"] and page.current_section() == "files", "点名 = 进文件夹"
    assert "已打开订单号「JX-A」的文件夹" in said
    assert page._f_order_no.text() == "", "按 id 点名不往订单号框里写字"   # noqa: SLF001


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
    # 2026-10-23 只用订单号：任务单号不当名字摆出来，说的是它落在哪一单（订单号）
    assert "含「T1」的生产任务单有 1 张" in said and "已打开订单号「JX-A」的文件夹" in said
    assert "已定位到「T1」" not in said and page.folder_key() == ids["A"]
    # 命中订单 = 打开那一单的文件夹（2026-09-28：AI 的 open_order 走的就是这条；原先悄悄锁定、留在列表层）
    said = page.apply_params({"keyword": "JX-B"})
    assert "已打开订单号「JX-B」的文件夹" in said and page.folder_key() == ids["B"]
    assert page.current_order_id() == ids["B"] and page._f_order_no.text() == ""  # noqa: SLF001


# ---------------------------------------------------------------- 「更多」「排序」、视图切换

def test_more_menu_items_and_where_they_go(monkeypatch, tmp_path) -> None:
    page, ids, _ = _page(monkeypatch, tmp_path)
    menu = page._show_more_menu()                                  # noqa: SLF001
    assert isinstance(menu, QMenu)
    assert [a.text() for a in menu.actions()] == [
        "报价", "价目表", "Excel 编辑", "", "交付导出", "导出台账", "",
        "当前范围的全部文件、概况与更改记录", "", "客户资料…"]
    # 菜单项只有名字，不挂悬停说明（铁律 12）
    assert not menu.toolTipsVisible()
    jumps: list = []
    page.navigate.connect(lambda k, p: jumps.append((k, p)))
    select_order(page, "JX-A")                                      # 检索栏锁着 A
    acts = {a.text(): a for a in page._show_more_menu().actions()}  # noqa: SLF001
    acts["报价"].trigger()
    acts["价目表"].trigger()
    acts["Excel 编辑"].trigger()
    acts["交付导出"].trigger()
    assert jumps == [("pricing", {"order_id": ids["A"]}), ("pricing", {"focus": "prices"}),
                     ("excel", None), ("deliver", None)]
    acts["当前范围的全部文件、概况与更改记录"].trigger()
    assert page.folder_key() == "scope"


def test_view_toggle_keeps_the_selection_and_is_remembered(monkeypatch, tmp_path) -> None:
    """列表头那一对切的是订单文件夹列表（记 `cards.folder_view`）；人选着的那一单跟着过去；
    文件夹里的文件那一格不动（2026-09-28 起是两个开关）。"""
    from bll.config import load_ui_config

    page, ids, _ = _page(monkeypatch, tmp_path)
    page.set_view_mode("cards")
    page._order_grid.select_key(ids["A"])                          # noqa: SLF001 - 只是选中
    rows_btn = next(b for m, b in page._view_btn_pairs if m == "rows")  # noqa: SLF001
    rows_btn.click()
    assert page.view_mode() == "rows" and page._list_stack.currentIndex() == 1  # noqa: SLF001
    assert rows_btn.isChecked()
    sel = page._orders_table.selectionModel().selectedRows()       # noqa: SLF001
    assert [page._orders_table.item(i.row(), 0).text() for i in sel] == ["JX-A"]  # noqa: SLF001
    cards = load_ui_config()["cards"]
    assert cards["folder_view"] == "rows" and cards["file_view"] == "cards"
    assert "view" not in cards, "老的 view 一格没人读了，写的时候顺手拿掉"
    assert file_view_mode(page) == "cards" and page._files_stack.currentIndex() == 0  # noqa: SLF001
    # 下次打开还是一行一条
    from activity.orders_activity import OrdersActivity

    again = OrdersActivity()
    assert again.view_mode() == "rows" and again._list_stack.currentIndex() == 1  # noqa: SLF001
    assert file_view_mode(again) == "cards"
    page.set_view_mode("cards")
    assert page._order_grid.current_item().key == ids["A"]         # noqa: SLF001
    assert load_ui_config()["cards"]["folder_view"] == "cards"
    assert page.current_order_id() is None, "切视图不定当前单"


def test_the_folder_row_toggle_switches_only_the_file_view(monkeypatch, tmp_path) -> None:
    """文件夹那一行那一对只切文件夹里的文件（记 `cards.file_view`）：原先它与列表头那一对是同一个
    开关，在文件夹里看一次「详细信息」，订单文件夹列表连同首页都成了一行一条、还记进了 ui.yaml。"""
    from bll.config import load_ui_config

    page, ids, _ = _page(monkeypatch, tmp_path)
    page.set_view_mode("cards")
    fired: list = []
    page.folder_feed().changed.connect(lambda: fired.append(1))
    page.enter_folder(ids["A"])
    fired.clear()
    rows_btn = next(b for m, b in page._file_view_btn_pairs if m == "rows")  # noqa: SLF001
    rows_btn.click()
    assert file_view_mode(page) == "rows" and page._files_stack.currentIndex() == 1  # noqa: SLF001
    assert page.view_mode() == "cards" and page._list_stack.currentIndex() == 0  # noqa: SLF001
    assert all(not b.isChecked() for m, b in page._view_btn_pairs if m == "rows")  # noqa: SLF001
    cards = load_ui_config()["cards"]
    assert cards["file_view"] == "rows" and cards["folder_view"] == "cards"
    assert fired == [], "切文件的视图不去惊动首页"
    # 文件的两种视图选的是同一份（选中跟着走），「选中的文件」按文件那一格的视图取
    assert page._file_grid.select_key(ids["f_own"])                # noqa: SLF001
    assert [int(f["id"]) for f in page._selected_files()] == [ids["f_own"]]  # noqa: SLF001


def test_a_stored_legacy_rows_view_is_ignored_and_dropped(monkeypatch, tmp_path) -> None:
    """老机器 ui.yaml 里记着 `cards.view: rows`：资源页两个开关都回到卡片（每台机器回到框一次），
    下一次写 cards 段时把那一格拿掉。"""
    from bll.config import load_ui_config, save_ui_config

    save_ui_config({"cards": {"view": "rows", "sort": "order_date"}})
    page, _ids, _ = _page(monkeypatch, tmp_path)
    assert page.view_mode() == "cards" and file_view_mode(page) == "cards"
    page.set_sort("contract_no")              # 老的「按合同号」照收，换成按订单号（2026-10-23）
    cards = load_ui_config()["cards"]
    assert "view" not in cards and cards["sort"] == "order_no"


def test_sort_regroups_both_views_and_is_remembered(monkeypatch, tmp_path) -> None:
    from bll.config import load_ui_config

    page, ids, _ = _page(monkeypatch, tmp_path)
    page.set_sort("order_date")
    assert [it.title for it in page._folder_model.items() if not it.is_card] == ["9月", "8月"]  # noqa: SLF001
    menu = page._show_sort_menu()                                  # noqa: SLF001
    acts = menu.actions()
    assert [a.text() for a in acts] == ["按下单日期（新的在前）", "按最近改动（新的在前）", "按订单号", "按收件状态"]
    assert all(a.isCheckable() for a in acts) and [a.isChecked() for a in acts] == [True, False, False, False]
    acts[2].trigger()
    assert page.current_sort() == "order_no"
    assert _table_nos(page) == ["JX-A", "JX-B", "JX-C"]
    assert ps.card_keys(page._order_grid) == [ids["A"], ids["B"], ids["C"]]  # noqa: SLF001
    assert all(it.is_card for it in page._folder_model.items()), "按订单号排不分月份组"  # noqa: SLF001
    assert load_ui_config()["cards"]["sort"] == "order_no"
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
        ps.relayout(page._order_grid)                              # noqa: SLF001
        _settle()
        card_menu = page._order_menu.build_menu(page._order_grid.card_rect(ids["A"]).center())  # noqa: SLF001
        row = _table_nos(page).index("JX-A")
        rect = page._orders_table.visualItemRect(page._orders_table.item(row, 3))  # noqa: SLF001
        row_menu = page._orders_menu.build_menu(rect.center())     # noqa: SLF001
        # 复制这一格那一项写的是指着的那一格（卡片上指的是项目名、表上是项目名那一格），其余逐项相同
        card_t, row_t = _texts(card_menu), _texts(row_menu)
        assert card_t[0] == row_t[0] == "打开"
        assert card_t == row_t
        for want in ("看这一单的文件", "改订单号…", "客户资料…", "按库里这一单出合同…"):
            assert want in card_t
        assert not any("单据号" in t or "合同号" in t for t in card_t), card_t
        page.enter_folder(ids["A"])
        crumb = page._show_crumb_menu()                            # noqa: SLF001
        assert [t for t in _texts(crumb) if not t.startswith("复制")] == \
            [t for t in card_t if not t.startswith("复制")]
        assert isinstance(page.show_card_menu(), QMenu)
    finally:
        page.close()


def test_the_selftest_card_menu_never_picks_an_order_behind_your_back(monkeypatch, tmp_path) -> None:
    """自检从 `show_card_menu` 弹卡片菜单：没有当前那张时指空白，不许顺手点亮一张；
    指着键盘停着的那张时，菜单打在它身上，但当前单照旧没有（右键不定当前单，2026-09-28）。"""
    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        page.set_view_mode("cards", remember=False)
        ps.relayout(page._order_grid)                              # noqa: SLF001
        _settle()
        menu = page.show_card_menu()
        _wait(200)
        assert page.current_order_id() is None
        assert page._order_grid.selected_items() == []             # noqa: SLF001
        first = menu.actions()[0]
        assert first.text() == "打开" and not first.isEnabled()
        page._order_grid.select_key(ids["A"])                      # noqa: SLF001
        menu = page.show_card_menu()
        assert menu.actions()[0].isEnabled() and menu.anchor_row["id"] == ids["A"]
        _wait(200)
        assert page.current_order_id() is None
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
        ps.relayout(grid)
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
        assert page._drop_target == ids["B"]                              # noqa: SLF001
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
    # listing / listed：2026-10-04 W13 首页列文件夹挪到后台之后，首页据此转圈、头一回没列回来时不下「没有」的结论
    assert set(st) == {"count", "filter_note", "db_why", "current_label", "listing", "listed"}
    assert st["count"] == 3 and st["db_why"] == "" and st["current_label"] == "" and st["filter_note"] == ""
    assert st["listing"] is False and st["listed"] is True

    # 刷新：2026-10-23 起不再给没有号的单补 LS 临时号——列一遍什么都不写，也没有那句话
    conn = db_mod.connect(db_path)
    conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('', '新客户', '新项目')")
    conn.commit()
    conn.close()
    # 刚在库里直接加了一单，页面不知道（2026-09-25 起不带 force 的 refresh 只在过期 / 标了「变了」时才列）
    feed.refresh(force=True)
    assert fired, "列完要告诉首页"
    assert feed.state()["count"] == 4
    assert feed.take_notice() == ""
    conn = db_mod.connect(db_path)
    assert conn.execute("SELECT order_no FROM orders WHERE customer = '新客户'").fetchone()[0] == ""
    conn.close()

    # 2026-09-28 起首页不再能「挑单」：当前单 = 资源页里点进去的那个文件夹，进去了首页那句跟着变
    for gone in ("pick_now", "selection", "current_view", "set_view", "current_key"):
        assert not hasattr(feed, gone), gone
    fired.clear()
    page.enter_folder(ids["B"])
    assert fired and page.current_order_id() == ids["B"] and feed.state()["current_label"] == "JX-B"
    page.leave_folder()
    assert feed.state()["current_label"] == ""

    assert [k for k, _l in feed.sort_choices()] == ["order_date", "updated", "order_no", "inbox"]
    feed.set_sort("order_no")
    assert feed.current_sort() == "order_no"

    page._f_customer.setText("别家")                                # noqa: SLF001
    page.refresh()
    assert "别家" in feed.state()["filter_note"]
    feed.clear_filters()
    assert page._f_customer.text() == "" and feed.state()["filter_note"] == ""  # noqa: SLF001


def test_folder_feed_menu_on_another_grid_opens_the_folder_through_navigation(monkeypatch, tmp_path) -> None:
    """首页那一网格用同一个模型（选中是它自己的），右键「打开」跳到资源页再进文件夹（首页上没有文件夹可进）。"""
    from ui.widgets.card_grid import CardGridView

    page, ids, _ = _page(monkeypatch, tmp_path, show=True)
    try:
        feed = page.folder_feed()
        home_grid = CardGridView(kind="folder")
        home_grid.setModel(feed.model)
        home_grid.resize(800, 500)
        home_grid.show()
        ps.relayout(home_grid)
        _settle()
        said_to_home: list = []
        menu_obj = feed.install_menu(home_grid, on_result=said_to_home.append)
        jumps: list = []
        page.navigate.connect(lambda k, p: jumps.append((k, p)))
        menu = menu_obj.build_menu(home_grid.card_rect(ids["A"]).center())
        acts = {a.text(): a for a in menu.actions()}
        acts["打开"].trigger()
        assert jumps == [("orders", {"order_id": ids["A"], "focus": "folder"})]
        # 在首页上右键了这一张（右键先选中它）：只点亮首页那一张，资源页的选中与当前单都不动
        assert home_grid.current_item().key == ids["A"]
        assert page._order_grid.selected_items() == []             # noqa: SLF001
        assert page.current_order_id() is None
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
    assert "列不出订单" in ps.empty_text(page._order_grid) and "还没登录公司账号" in ps.empty_text(page._order_grid)  # noqa: SLF001
