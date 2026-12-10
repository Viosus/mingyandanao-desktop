# -*- coding: utf-8 -*-
"""知识库「公司知识」「行业通识」的文件夹树、标签下拉与原件（2026-11-08，计划 `oss-tag-nifty-candy` 第五节）。

用户 2026-11-07：「现在知识库所有的知识都没有储存原来的格式，且所有知识都没有被分类，所以需要 oss 的一个新分区存储，
也需要一个用文件夹和 tag 分类的知识管理格式。」拍板：左边文件夹树 + 右边列表。

锁（计划「验证 · 界面」那一条）：
- 树上的几格与数量（文件夹的数含子文件夹）；**点树上一格、换标签不连库**（`db.connect` 换成会抛的去点）；
- 换了一格，选中的页按 `Page.id` 跟着走：筛掉的不再选中，回到「全部」时选中的还是那一页（不按行号）；
- 标签下拉：「全部标签」+ 各标签（数），不可编辑，重填不丢选中的那一个；
- 右键菜单（树上一格、标签下拉、列表一行）那几项与它们做的事（问名字的小窗打桩）；
- 真 `QDropEvent` 落在子文件夹那一格的**上沿**也落进那一格（不落到上一层）；本页签的行拖到一格 = 放进那个文件夹，
  别的页签的行、「全部」那一格不收；文件拖到一格 = 照那一格导入（`take_files(folder_id)`），回的只是复制；
- 0 / 3 / 30 个长名字的文件夹，这一页的最小宽度仍塞得进工作区下限 600；
- 两张分类表不在时的样子（树只有「全部」、标签下拉 / 「标签」列 / 编辑小窗那一行藏起来，刷新不说话，点分类动作照实说）；
- `apply_params` 先把树与标签复位、带 `folder` 就选中那一格，没有说「没有「X」这个文件夹」；
- `stop_workers` 等「整理分类」那条线程停；
- 行右键「打开所属文件」交给系统程序的是 `cache/blobs` 外面的一份只读副本、原名；「另存为…」缺省名是原名；
  副本在取件那一步（`fetch_then` 的 `prepare`，后台线程上）拷，不在界面线程上（复核 2026-11-08）；
- 复核修掉的另几处：标签改名 / 「从所有页去掉」打在不筛的那一份上（带着搜索也不裂成两个）、「导出给别人」带分类且导回来还在、
  人收起来的文件夹点别处 / 刷新之后照旧收着、两张表读不出时 AI 带文件夹进来照那一句说。
库是临时 SQLite（conftest 隔离数据盘、模型），取件与系统程序打桩，零联网。
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl  # noqa: E402
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QComboBox  # noqa: E402

_app = QApplication.instance() or QApplication([])

pytestmark = pytest.mark.usefixtures("no_slot_errors")


@pytest.fixture
def page(monkeypatch, tmp_path):
    from activity.dict_activity import DictActivity
    from activity.knowledge_pages_panel import PagesPanel
    from bll.store import db

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    monkeypatch.setattr(PagesPanel, "_conflict_threads", False)
    monkeypatch.setattr(PagesPanel, "_judge_threads", False)
    monkeypatch.setattr("bll.knowledge.originals.open_root", lambda: tmp_path / "open")
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001
    p._confirm_dialogs = False         # noqa: SLF001
    p._pages._import_threads = False   # noqa: SLF001
    p.resize(1200, 800)
    p.show()
    _app.processEvents()
    yield p
    p.stop_workers()
    for panel in (p._rules, p._pages, p._industry):   # noqa: SLF001
        if panel.editor_window is not None:
            panel.editor_window.close()
    p.hide()
    p.deleteLater()
    _app.processEvents()


def _conn():
    from bll.store import db

    return db.connect()


def _seed(page):
    """四页库里的公司知识 + 「工艺 / 钢化」「包装」两棵枝；两页在钢化、一页在包装、一页没分类；两页带「钢化」标签。"""
    from bll.knowledge import classify, store
    from bll.knowledge.model import Page

    conn = _conn()
    try:
        made = {}
        for title in ("钢化炉参数", "钢化标的打法", "木箱怎么钉", "一页没分类的"):
            p = Page(slug="", title=title, body=f"{title}的正文。", kind="doc")
            ok, said = store.add_page(conn, p, updated_by="测试")
            assert ok, said
            made[title] = store.pages_of(conn, [p.db_id])[0]
        craft, said = classify.add_folder(conn, "pages", "工艺")
        assert craft, said
        temper, said = classify.add_folder(conn, "pages", "钢化", parent_id=craft)
        assert temper, said
        pack, said = classify.add_folder(conn, "pages", "包装")
        assert pack, said
        assert classify.set_folder(conn, [made["钢化炉参数"], made["钢化标的打法"]], temper)[0]
        assert classify.set_folder(conn, [made["木箱怎么钉"]], pack)[0]
        assert classify.change_tags(conn, [made["钢化炉参数"]], add=["钢化", "设备"])[0]
        assert classify.change_tags(conn, [made["钢化标的打法"]], add=["钢化"])[0]
    finally:
        conn.close()
    page.apply_params({"focus": "pages"})
    _app.processEvents()
    return made, {"工艺": craft, "钢化": temper, "包装": pack}


def _panel(page):
    return page._pages                                   # noqa: SLF001


def _items(tree):
    out = []
    stack = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    while stack:
        item = stack.pop(0)
        out.append(item)
        stack.extend(item.child(i) for i in range(item.childCount()))
    return out


def _item(tree, key: str):
    from ui.widgets.folder_tree import _KEY_ROLE

    return next(i for i in _items(tree) if str(i.data(0, _KEY_ROLE)) == str(key))


def _click_node(tree, key: str) -> None:
    rect = tree.visualItemRect(_item(tree, key))
    QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rect.center())
    _app.processEvents()


def _titles(panel) -> list[str]:
    return [p.title for p in panel.rows]


def _label(page_obj):
    from bll.knowledge import classify

    conn = _conn()
    try:
        shelf = classify.load(conn)
    finally:
        conn.close()
    return shelf.folder_of(page_obj), shelf.tags_of(page_obj)


def _refuse_db(monkeypatch) -> None:
    from bll.store import db

    def refuse(*_a, **_k):
        raise AssertionError("点树上一格 / 换标签连了库")

    monkeypatch.setattr(db, "connect", refuse)


def _menu_items(menu) -> dict:
    """菜单（含子菜单）里每一项的 名字 → 亮不亮。"""
    out = {}
    for act in menu.actions():
        if act.isSeparator():
            continue
        out[act.text()] = act.isEnabled()
        sub = act.menu()
        if sub is not None:
            for s in sub.actions():
                if not s.isSeparator():
                    out[f"{act.text()}/{s.text()}"] = s.isEnabled()
    return out


def _trigger(menu, path: str) -> None:
    head, _, tail = path.partition("/")
    act = next(a for a in menu.actions() if a.text() == head)
    if tail:
        act = next(a for a in act.menu().actions() if a.text() == tail)
    assert act.isEnabled(), path
    act.trigger()
    _app.processEvents()


# ---------------------------------------------------------------- 树与计数

def test_the_tree_shows_all_unsorted_and_the_folders_with_counts(page) -> None:
    made, ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    tree = pane.tree
    texts = {i.text(0) for i in _items(tree)}
    n_all = len(panel.rows)
    assert f"全部（{n_all}）" in texts
    assert "工艺（2）" in texts and "钢化（2）" in texts and "包装（1）" in texts
    assert f"未分类（{n_all - 3}）" in texts
    # 「钢化」挂在「工艺」下面；文件夹那一格的悬停是全路径（数据）
    temper = _item(tree, str(ids["钢化"]))
    assert temper.parent() is _item(tree, str(ids["工艺"]))
    assert temper.toolTip(0) == "工艺 / 钢化"
    # 列表多一列「标签」，「标题」仍是最后一列
    heads = [panel.table.horizontalHeaderItem(c).text() for c in range(panel.table.columnCount())]
    assert heads[-1] == "标题" and heads[-2] == "标签"
    row = next(i for i, p in enumerate(panel.rows) if p.title == "钢化炉参数")
    assert panel.table.item(row, heads.index("标签")).text() == "钢化、设备"


def test_clicking_nodes_and_changing_the_tag_never_touch_the_db(page, monkeypatch) -> None:
    _made, ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    _refuse_db(monkeypatch)
    _click_node(pane.tree, str(ids["工艺"]))             # 含子文件夹
    assert sorted(_titles(panel)) == ["钢化标的打法", "钢化炉参数"]
    _click_node(pane.tree, str(ids["包装"]))
    assert _titles(panel) == ["木箱怎么钉"]
    _click_node(pane.tree, "none")
    assert "一页没分类的" in _titles(panel) and "木箱怎么钉" not in _titles(panel)
    _click_node(pane.tree, "all")
    combo = pane.tag_combo
    assert isinstance(combo, QComboBox) and not combo.isEditable()
    labels = [combo.itemText(i) for i in range(combo.count())]
    assert labels[0] == "全部标签" and "钢化（2）" in labels and "设备（1）" in labels
    combo.setCurrentIndex(labels.index("设备（1）"))
    _app.processEvents()
    assert _titles(panel) == ["钢化炉参数"]
    # 一格 + 一个标签：一页都没有时照筛选条件说一句事实
    _click_node(pane.tree, str(ids["包装"]))
    assert panel.rows == []
    assert "包装" in panel.hint.text() and "设备" in panel.hint.text()


def test_the_selection_follows_the_page_id_not_the_row_number(page) -> None:
    made, ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    keep, drop = made["钢化标的打法"], made["一页没分类的"]
    panel.table.clearSelection()
    model = panel.table.selectionModel()
    from PySide6.QtCore import QItemSelectionModel

    for want in (keep, drop):
        i = next(n for n, p in enumerate(panel.rows) if p.id == want.id)
        model.select(panel.table.model().index(i, 0),
                     QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
    assert {p.id for p in panel.selected()} == {keep.id, drop.id}
    at_all = next(n for n, p in enumerate(panel.rows) if p.id == keep.id)
    _click_node(pane.tree, str(ids["钢化"]))
    assert [p.id for p in panel.selected()] == [keep.id]       # 筛掉的那一页不再选中
    at_folder = next(n for n, p in enumerate(panel.rows) if p.id == keep.id)
    assert at_folder != at_all, "这一页在两种筛法下要在不同的行上，才证明得了是按编号重选的"
    _click_node(pane.tree, "all")
    assert [p.id for p in panel.selected()] == [keep.id]       # 回到「全部」：还是那一页，不是同一个行号上的另一页


def test_a_refresh_keeps_the_node_and_falls_back_to_all_when_the_folder_is_gone(page) -> None:
    from bll.knowledge import classify

    _made, ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    _click_node(pane.tree, str(ids["包装"]))
    panel.refresh()
    assert pane.tree.current_key() == str(ids["包装"]) and _titles(panel) == ["木箱怎么钉"]
    conn = _conn()
    try:
        assert classify.delete_folder(conn, ids["包装"])[0]
    finally:
        conn.close()
    panel.refresh()
    assert pane.tree.current_key() == "all"
    assert "木箱怎么钉" in _titles(panel)


def test_select_page_puts_back_all_when_the_page_is_filtered_out(page) -> None:
    made, ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    _click_node(pane.tree, str(ids["包装"]))
    assert panel.select_page(made["钢化炉参数"].db_id)
    assert pane.tree.current_key() == "all" and pane.tag == ""
    assert [p.id for p in panel.selected()] == [made["钢化炉参数"].id]


# ---------------------------------------------------------------- 右键菜单

def test_the_tree_menus_create_rename_and_delete_folders(page, monkeypatch) -> None:
    import activity.knowledge_classify_pane as pane_mod
    from bll.knowledge import classify

    made, ids = _seed(page)
    pane = _panel(page).classify_pane
    top = _menu_items(pane._tree_menu("all"))                       # noqa: SLF001
    assert top == {"新建文件夹": True, "整理分类": True}
    folder = _menu_items(pane._tree_menu(str(ids["工艺"])))          # noqa: SLF001
    assert folder == {"新建子文件夹": True, "改名": True, "删除文件夹": True}
    answers = iter(["压延", "钢化工艺"])
    monkeypatch.setattr(pane_mod, "_ask_text", lambda *a, **k: next(answers))
    _trigger(pane._tree_menu(str(ids["工艺"])), "新建子文件夹")       # noqa: SLF001
    _trigger(pane._tree_menu(str(ids["钢化"])), "改名")               # noqa: SLF001
    conn = _conn()
    try:
        shelf = classify.load(conn)
    finally:
        conn.close()
    assert shelf.resolve_path("pages", "工艺 / 压延") is not None
    assert shelf.path_text(ids["钢化"]) == "工艺 / 钢化工艺"
    # 删除文件夹先问一句（只有问题与对象名），里面的两页挪到上一层「工艺」
    page._confirm_dialogs = True                                     # noqa: SLF001 - 建窗不弹，按取消算
    _trigger(pane._tree_menu(str(ids["钢化"])), "删除文件夹")         # noqa: SLF001
    assert page._last_confirm._body.text() == "删除文件夹「工艺 / 钢化工艺」？"   # noqa: SLF001
    assert _label(made["钢化炉参数"])[0] == ids["钢化"]               # 取消了：一个字没动
    page._confirm_dialogs = False                                    # noqa: SLF001
    _trigger(pane._tree_menu(str(ids["钢化"])), "删除文件夹")         # noqa: SLF001
    assert _label(made["钢化炉参数"])[0] == ids["工艺"]
    from ui.widgets.folder_tree import _KEY_ROLE

    assert str(ids["钢化"]) not in {str(i.data(0, _KEY_ROLE)) for i in _items(pane.tree)}


def test_the_row_menu_moves_tags_and_untags_pages(page, monkeypatch) -> None:
    import activity.knowledge_classify_pane as pane_mod

    made, ids = _seed(page)
    panel = _panel(page)
    target = made["一页没分类的"]
    row = next(i for i, p in enumerate(panel.rows) if p.id == target.id)
    pos = panel.table.visualRect(panel.table.model().index(row, 0)).center()
    items = _menu_items(panel._row_menu.build_menu(pos))             # noqa: SLF001
    assert items["放进文件夹"] and items["放进文件夹/未分类"] and items["放进文件夹/工艺 / 钢化"]
    assert items["加标签…"] and items["整理分类"]
    assert items["去掉标签"] is False                                 # 这一页一个标签都没有：灰着
    _trigger(panel._row_menu.build_menu(pos), "放进文件夹/包装")     # noqa: SLF001
    assert _label(target)[0] == ids["包装"]
    monkeypatch.setattr(pane_mod, "_ask_item", lambda *a, **k: "木箱")
    row = next(i for i, p in enumerate(panel.rows) if p.id == target.id)
    pos = panel.table.visualRect(panel.table.model().index(row, 0)).center()
    _trigger(panel._row_menu.build_menu(pos), "加标签…")            # noqa: SLF001
    assert _label(target)[1] == ("木箱",)
    row = next(i for i, p in enumerate(panel.rows) if p.id == target.id)
    pos = panel.table.visualRect(panel.table.model().index(row, 0)).center()
    _trigger(panel._row_menu.build_menu(pos), "去掉标签/木箱")       # noqa: SLF001
    assert _label(target)[1] == ()


def test_the_tag_menu_renames_and_drops_a_tag(page, monkeypatch) -> None:
    import activity.knowledge_classify_pane as pane_mod

    made, _ids = _seed(page)
    pane = _panel(page).classify_pane
    assert _menu_items(pane._tag_menu()) == {"改名": False, "从所有页去掉": False}   # noqa: SLF001 - 「全部标签」
    combo = pane.tag_combo
    combo.setCurrentIndex(next(i for i in range(combo.count()) if combo.itemData(i) == "钢化"))
    _app.processEvents()
    assert _menu_items(pane._tag_menu()) == {"改名": True, "从所有页去掉": True}    # noqa: SLF001
    monkeypatch.setattr(pane_mod, "_ask_text", lambda *a, **k: "钢化程度")
    _trigger(pane._tag_menu(), "改名")                               # noqa: SLF001
    assert _label(made["钢化炉参数"])[1] == ("钢化程度", "设备")
    assert pane.tag == "钢化程度" and combo.currentData() == "钢化程度"   # 接着筛改过名的那一个
    _trigger(pane._tag_menu(), "从所有页去掉")                       # noqa: SLF001
    assert _label(made["钢化标的打法"])[1] == () and _label(made["钢化炉参数"])[1] == ("设备",)


# ---------------------------------------------------------------- 拖到树上

def _drop_on(tree, item, mime, *, top_edge: bool = True) -> QDropEvent:
    rect = tree.visualItemRect(item)
    at = QPointF(rect.left() + 20, rect.top() if top_edge else rect.center().y())
    for cls in (QDragEnterEvent, QDragMoveEvent):
        ev = cls(at.toPoint(), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, mime,
                 Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(tree.viewport(), ev)
    drop = QDropEvent(at, Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, mime, Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(tree.viewport(), drop)
    for _ in range(3):
        _app.processEvents()
    return drop


def test_rows_dropped_on_the_top_edge_of_a_child_land_in_that_child(page) -> None:
    from ui.widgets.folder_tree import make_refs_mime

    made, ids = _seed(page)
    tree = _panel(page).classify_pane.tree
    target = made["一页没分类的"]
    drop = _drop_on(tree, _item(tree, str(ids["钢化"])), make_refs_mime("pages", [target.id]))
    assert drop.isAccepted() and drop.dropAction() == Qt.DropAction.CopyAction
    assert _label(target)[0] == ids["钢化"]                          # 不是上一层「工艺」


def test_the_tree_refuses_rows_of_the_other_tab_and_the_all_node(page) -> None:
    from ui.widgets.folder_tree import make_refs_mime

    made, ids = _seed(page)
    tree = _panel(page).classify_pane.tree
    target = made["一页没分类的"]
    other = _drop_on(tree, _item(tree, str(ids["包装"])), make_refs_mime("industry", [target.id]),
                     top_edge=False)
    assert not other.isAccepted() and _label(target)[0] == 0
    on_all = _drop_on(tree, _item(tree, "all"), make_refs_mime("pages", [target.id]), top_edge=False)
    assert not on_all.isAccepted() and _label(target)[0] == 0


def test_files_dropped_on_a_node_import_into_that_folder_one_turn_later(page, monkeypatch, tmp_path) -> None:
    _made, ids = _seed(page)
    tree = _panel(page).classify_pane.tree
    calls: list = []
    monkeypatch.setattr(page, "take_files", lambda rows, paths, folder_id=None: calls.append(
        (list(rows), list(paths), folder_id)) or "")
    f = tmp_path / "钢化工艺.txt"
    f.write_text("钢化炉最大 3600×22000。", encoding="utf-8")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(f))])
    item = _item(tree, str(ids["包装"]))
    rect = tree.visualItemRect(item)
    at = QPointF(rect.center())
    for cls in (QDragEnterEvent, QDragMoveEvent):
        QApplication.sendEvent(tree.viewport(), cls(at.toPoint(), Qt.DropAction.CopyAction | Qt.DropAction.MoveAction,
                                                    mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    drop = QDropEvent(at, Qt.DropAction.CopyAction | Qt.DropAction.MoveAction, mime, Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(tree.viewport(), drop)
    assert calls == []                                               # 落下那一下不问、不导
    assert drop.isAccepted() and drop.dropAction() == Qt.DropAction.CopyAction   # 只回复制：资源管理器不会把原文件删掉
    for _ in range(3):
        _app.processEvents()
    assert [(r, [Path(x) for x in ps], fid) for r, ps, fid in calls] == [([], [f], ids["包装"])]


def test_the_import_question_names_the_folder(page, tmp_path) -> None:
    _made, ids = _seed(page)
    page._confirm_dialogs = True                                     # noqa: SLF001 - 建窗不弹，按取消算
    f = tmp_path / "钢化工艺.txt"
    f.write_text("钢化炉最大 3600×22000。", encoding="utf-8")
    assert page.take_files([], [str(f)], folder_id=ids["钢化"]) == ""
    assert page._last_confirm._body.text().startswith("把这 1 份文件导入公司知识「工艺 / 钢化」？")   # noqa: SLF001


# ---------------------------------------------------------------- 宽度

@pytest.mark.parametrize("n", [0, 3, 30])
def test_long_folder_names_still_fit_the_work_area(page, n) -> None:
    from activity.main_window import _WORK_MIN_W
    from bll.knowledge import classify
    from ui.styles.loader import load_app_stylesheet

    conn = _conn()
    try:
        parent = 0
        for i in range(n):
            name = f"钢化玻璃加工工艺参数与质量控制要点汇总第{i:02d}号文件夹"[:30]
            fid, said = classify.add_folder(conn, "pages", name, parent_id=parent if i < 4 else 0)
            assert fid, said
            parent = fid if i < 3 else 0
    finally:
        conn.close()
    page.apply_params({"focus": "pages"})
    _app.processEvents()
    page.setStyleSheet(load_app_stylesheet())
    width = page.minimumSizeHint().width()
    assert width <= _WORK_MIN_W, width
    assert _panel(page).classify_pane.tree.topLevelItemCount() == 2 + min(n, 1) + max(0, n - 4)


# ---------------------------------------------------------------- 两张表不在

def test_without_the_two_tables_the_page_looks_like_before(page, monkeypatch) -> None:
    from bll.knowledge import classify
    from bll.knowledge.listing import TAGS_COLUMN

    _seed(page)
    monkeypatch.setattr(classify, "load", lambda conn: classify.Shelf(ok=False, said=classify.MISSING_SAID,
                                                                       missing=True))
    panel = _panel(page)
    pane = panel.classify_pane
    panel.refresh()
    assert classify.MISSING_SAID not in panel.hint.text()            # 刷新时不说话
    assert pane.tree.topLevelItemCount() == 1 and pane.tree.topLevelItem(0).text(0).startswith("全部（")
    assert pane.tag_combo.isHidden()
    col = next(c for c in range(panel.table.columnCount())
               if panel.table.horizontalHeaderItem(c).text() == TAGS_COLUMN)
    assert panel.table.isColumnHidden(col)
    panel.select_page(next(p.db_id for p in panel.rows if p.source == "db"))
    assert pane.label_row.isHidden()
    assert pane.original_row is not None and not pane.original_row.isHidden()   # 原件照常
    pane.new_folder_btn.click()
    assert panel.hint.text() == classify.MISSING_SAID
    pane.sort_btn.click()
    assert panel.hint.text() == classify.MISSING_SAID


def test_when_the_db_is_down_the_folder_buttons_say_why_not_that_the_tables_are_missing(page, monkeypatch) -> None:
    from bll.knowledge import classify
    from bll.store import db, dbapi

    panel = _panel(page)
    page.apply_params({"focus": "pages"})

    def down(*_a, **_k):
        raise dbapi.DbUnavailable("连不上公司数据库。")

    monkeypatch.setattr(db, "connect", down)
    panel.refresh()
    pane = panel.classify_pane
    assert pane.tree.topLevelItemCount() == 1
    pane.new_folder_btn.click()
    assert panel.hint.text() != classify.MISSING_SAID and "连不上公司数据库" in panel.hint.text()


# ---------------------------------------------------------------- AI 带参数进来

def test_apply_params_resets_the_tree_and_honours_folder(page) -> None:
    _made, ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    _click_node(pane.tree, str(ids["包装"]))
    combo = pane.tag_combo
    page.apply_params({"focus": "pages"})
    assert pane.tree.current_key() == "all" and pane.tag == "" and combo.currentIndex() == 0
    said = page.apply_params({"focus": "pages", "folder": "工艺/钢化"})
    assert pane.tree.current_key() == str(ids["钢化"])
    assert sorted(_titles(panel)) == ["钢化标的打法", "钢化炉参数"]
    assert "「工艺 / 钢化」里" in said
    said = page.apply_params({"focus": "pages", "folder": "未分类"})
    assert pane.tree.current_key() == "none" and "木箱怎么钉" not in _titles(panel)
    said = page.apply_params({"focus": "pages", "folder": "没有这一格"})
    assert said.endswith("没有「没有这一格」这个文件夹。")
    assert pane.tree.current_key() == "all"


def test_focus_dict_passes_the_folder_through_and_refuses_it_for_other_tabs() -> None:
    from activity import ui_actions

    target, params, why = ui_actions.resolve("focus_dict", {"folder": "工艺 / 钢化"})
    assert (target, why) == ("dict", "") and params == {"focus": "pages", "folder": "工艺 / 钢化"}
    target, params, why = ui_actions.resolve("focus_dict", {"tab": "industry", "folder": "国标"})
    assert params == {"focus": "industry", "folder": "国标"}
    target, _params, why = ui_actions.resolve("focus_dict", {"tab": "skills", "folder": "工艺"})
    assert target == "" and "两个页签有文件夹" in why


# ---------------------------------------------------------------- 整理分类的线程

def test_stop_workers_waits_for_the_sort_thread(page, monkeypatch) -> None:
    import activity.knowledge_classify_pane as pane_mod
    from bll.knowledge import sorting

    _seed(page)
    started = threading.Event()

    def slow(conn, pages, *, should_stop=None, **_kw):
        started.set()
        while not (should_stop and should_stop()):
            threading.Event().wait(0.02)
        return sorting.Suggested(ok=False, said="停了。", stopped=True)

    monkeypatch.setattr(sorting, "suggest", slow)
    monkeypatch.setattr(pane_mod.KnowledgeClassifyPane, "_sort_threads", True)
    panel = _panel(page)
    pane = panel.classify_pane
    assert pane.start_sort() == pane_mod.SORTING_SAID
    worker = next(w for w in panel._conflict_workers if isinstance(w, pane_mod._SortWorker))   # noqa: SLF001
    assert started.wait(5)
    assert pane.start_sort() == pane_mod.SORT_BUSY_SAID
    page.stop_workers()
    assert not worker.isRunning()
    _app.processEvents()
    assert pane.sort_dialog is None


def test_the_sort_dialog_applies_only_the_ticked_rows(page, monkeypatch) -> None:
    import activity.knowledge_classify_pane as pane_mod
    from activity.kb_sort_dialog import KbSortDialog
    from bll.knowledge import sorting

    made, ids = _seed(page)
    monkeypatch.setattr(pane_mod.KnowledgeClassifyPane, "_sort_threads", False)
    target = made["一页没分类的"]

    def fake(conn, pages, *, section, shelf=None, **_kw):
        out = []
        for p in pages:
            if p.id != target.id:
                continue
            out.append(sorting.Suggestion(page=p, ref=p.id, title=p.title, current_folder=0, current_path="未分类",
                                          current_tags=(), folder=("包装",), folder_id=ids["包装"], new=False,
                                          tags=("木箱",), prefill=("木箱",), changed=True))
        return sorting.Suggested(ok=True, said="", items=out)

    monkeypatch.setattr(sorting, "suggest", fake)
    pane = _panel(page).classify_pane
    pane.start_sort([target])
    dlg = pane.sort_dialog
    assert isinstance(dlg, KbSortDialog)
    assert dlg.table.item(0, 0).checkState() == Qt.CheckState.Checked
    assert dlg.table.cellWidget(0, 2).currentText() == "包装" and dlg.table.cellWidget(0, 3).text() == "木箱"
    dlg.apply_btn.click()
    _app.processEvents()
    assert _label(target) == (ids["包装"], ("木箱",))
    dlg.deleteLater()


# ---------------------------------------------------------------- 原件：编辑小窗那一行、行右键「打开所属文件」「另存为…」

def _with_original(page, tmp_path, *, name: str = "GB-T 11944-2025.pdf"):
    from bll.knowledge import originals

    made, ids = _seed(page)
    src = tmp_path / name
    src.write_bytes(b"%PDF-1.4\n% kb original\n")
    target = made["钢化炉参数"]
    conn = _conn()
    try:
        fid, said = originals.register(conn, src, name=name, send=False)
        assert fid, said
        n, said = originals.attach(conn, [target], fid, sha256=originals.content_sha(src), name=name, gate=False)
        assert n == 1, said
        conn.commit()
    finally:
        conn.close()
    panel = _panel(page)
    panel.refresh()
    return panel, target, fid, src


def test_the_row_menu_opens_a_read_only_copy_outside_the_blob_cache(page, monkeypatch, tmp_path) -> None:
    from bll import files_open
    from bll.config import data_root
    from bll.store import blobs

    panel, target, fid, src = _with_original(page, tmp_path)
    cache = Path(data_root()) / "cache" / "blobs" / "桶" / "kb" / "ab" / "abc.pdf"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(src.read_bytes())
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **kw: (str(cache), ""))
    opened: list = []
    monkeypatch.setattr(files_open, "open_file", lambda path: opened.append(str(path)) or (True, "已打开。"))
    row = next(i for i, p in enumerate(panel.rows) if p.id == target.id)
    assert panel.row_dict(row)["file_id"] == fid and panel.row_dict(row)["file_name"] == "GB-T 11944-2025.pdf"
    pos = panel.table.visualRect(panel.table.model().index(row, 0)).center()
    _trigger(panel._row_menu.build_menu(pos), "打开所属文件")         # noqa: SLF001
    assert len(opened) == 1
    got = Path(opened[0])
    assert got.name == "GB-T 11944-2025.pdf"
    assert "blobs" not in got.parts and got != cache
    assert not os.access(got, os.W_OK)                               # 只读副本
    assert os.access(cache, os.W_OK)                                 # 缓存那份照旧能清


def test_the_row_menu_save_as_defaults_to_the_original_name(page, monkeypatch, tmp_path) -> None:
    panel, target, fid, _src = _with_original(page, tmp_path)
    got: list = []
    monkeypatch.setattr("activity.save_as.save_as", lambda parent, items, say=None: got.extend(items) or "")
    row = next(i for i, p in enumerate(panel.rows) if p.id == target.id)
    pos = panel.table.visualRect(panel.table.model().index(row, 0)).center()
    _trigger(panel._row_menu.build_menu(pos), "另存为…")              # noqa: SLF001
    assert [(i.name, i.file_id) for i in got] == [("GB-T 11944-2025.pdf", fid)]


def test_a_page_without_an_original_greys_open_and_save_as(page) -> None:
    made, _ids = _seed(page)
    panel = _panel(page)
    row = next(i for i, p in enumerate(panel.rows) if p.id == made["木箱怎么钉"].id)
    assert "file_id" not in panel.row_dict(row)
    pos = panel.table.visualRect(panel.table.model().index(row, 0)).center()
    items = _menu_items(panel._row_menu.build_menu(pos))             # noqa: SLF001
    assert items["打开所属文件"] is False and items["另存为…"] is False


def test_the_editor_shows_the_original_row_with_its_name(page, tmp_path) -> None:
    panel, target, _fid, _src = _with_original(page, tmp_path)
    pane = panel.classify_pane
    panel.select_page(target.db_id)
    assert pane.original_label.objectName() == "dictPageOriginal"
    assert pane.original_label.text().startswith("GB-T 11944-2025.pdf")
    assert pane.open_btn.isEnabled() and pane.save_as_btn.isEnabled() and pane.attach_btn.text() == "换一份"
    assert pane.original_label.toolTip() == "还没上云"
    # 没挂原件的页：「未提供」、打开 / 另存为灰着、键写「补上原件」
    other = next(p for p in panel.rows if p.title == "木箱怎么钉")
    panel.select_page(other.db_id)
    assert pane.original_label.text() == "未提供"
    assert not pane.open_btn.isEnabled() and pane.attach_btn.text() == "补上原件"


def test_the_editor_saves_folder_and_tags_without_sending_the_page_back_to_pending(page) -> None:
    from bll.knowledge import store

    made, ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    target = made["一页没分类的"]
    conn = _conn()
    try:
        store.set_status(conn, [target.db_id], "confirmed", updated_by="测试")
    finally:
        conn.close()
    panel.refresh()
    panel.select_page(target.db_id)
    before = next(p for p in panel.rows if p.id == target.id).status
    pane.folder_combo.setCurrentIndex(pane.folder_combo.findData(ids["包装"]))
    pane.tags_edit.setText("木箱、裸片")
    panel.save_btn.click()
    _app.processEvents()
    assert _label(target) == (ids["包装"], ("木箱", "裸片"))
    after = next(p for p in panel.rows if p.id == target.id).status
    assert after == before


def test_a_new_page_defaults_to_the_selected_folder(page) -> None:
    _made, ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    _click_node(pane.tree, str(ids["钢化"]))
    panel.new_btn.click()
    _app.processEvents()
    assert pane.folder_combo.currentData() == ids["钢化"]
    assert not pane.original_row.isVisible()                         # 还没存的新页没有原件那一行
    panel.title.setText("新的一页放钢化")
    panel.body.setPlainText("正文。")
    panel.save_btn.click()
    _app.processEvents()
    saved = next(p for p in panel._all_rows if p.title == "新的一页放钢化")   # noqa: SLF001
    assert _label(saved)[0] == ids["钢化"]


# ---------------------------------------------------------------- 原件只读：业务那一边交过来的三处（2026-11-08）

def _kb_row(conn, path: Path, name: str) -> int:
    from bll.knowledge import originals

    fid, said = originals.register(conn, path, name=name, send=False)
    assert fid, said
    conn.commit()
    return int(fid)


def test_the_excel_page_refuses_to_save_a_kb_original_before_writing(monkeypatch, tmp_path) -> None:
    from openpyxl import Workbook

    from activity.excel_activity import ExcelActivity
    from bll.store import blobs, db

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    src = tmp_path / "报价单原件.xlsx"
    wb = Workbook()
    wb.active["A1"] = "编号"
    wb.save(str(src))
    conn = _conn()
    try:
        fid = _kb_row(conn, src, src.name)
    finally:
        conn.close()
    before = src.read_bytes()
    page = ExcelActivity()
    page._exec_dialogs = False                                       # noqa: SLF001
    page.open_path(str(src), fid)
    page._dirty = {(1, 1): "改过"}                                   # noqa: SLF001
    page._save()                                                     # noqa: SLF001
    assert page._hint.text() == blobs.KB_READONLY_SAID              # noqa: SLF001
    assert src.read_bytes() == before                                # 一个字节都没写
    assert page._dirty == {(1, 1): "改过"}                           # noqa: SLF001 - 改动还在页面上，没当成存了
    page.deleteLater()


def test_converting_a_kb_original_to_xlsx_makes_no_business_copy(monkeypatch, tmp_path) -> None:
    from bll.excel.library import register_copy
    from bll.store import blobs, db

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    src = tmp_path / "老报价单.xls"
    src.write_bytes(b"\xd0\xcf\x11\xe0 kb original")
    out = tmp_path / "老报价单.xlsx"
    out.write_bytes(b"PK\x03\x04 converted")
    conn = _conn()
    try:
        fid = _kb_row(conn, src, src.name)
        n_before = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        got, said = register_copy(conn, out, fid)
        n_after = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    finally:
        conn.close()
    assert got is None and said == f"没有登记进库：{blobs.KB_READONLY_SAID}"
    assert n_after == n_before


def test_changing_doc_kinds_counts_only_the_rows_really_changed(monkeypatch, tmp_path) -> None:
    from bll.store import db, folder_actions, stores

    monkeypatch.setattr(db, "default_db_path", lambda: tmp_path / "erpf.db")
    src = tmp_path / "国标原件.pdf"
    src.write_bytes(b"%PDF-1.4 kb original")
    other = tmp_path / "国标原件二.pdf"
    other.write_bytes(b"%PDF-1.4 kb original two")
    conn = _conn()
    try:
        kb1 = _kb_row(conn, src, src.name)
        kb2 = _kb_row(conn, other, other.name)
        biz = []
        for i in range(2):
            f = tmp_path / f"合同{i}.pdf"
            f.write_bytes(f"%PDF-1.4 contract {i}".encode())
            biz.append(stores.register_file(conn, src_path=str(f), kind="pdf"))
        conn.commit()
        mixed = folder_actions.set_doc_kinds(conn, [kb1, *biz], "contract")
        again = folder_actions.set_doc_kinds(conn, [kb1, kb2], "contract")
        same = folder_actions.set_doc_kinds(conn, [*biz, kb2], "contract")
        rows = {r["id"]: r["doc_kind"] for r in conn.execute("SELECT id, doc_kind FROM files").fetchall()}
    finally:
        conn.close()
    assert mixed == "已把 2 份文件的单据类型改成「合同」。另有 1 份是知识库里的原件，没有改。"
    assert again == "单据类型没有改：2 份是知识库里的原件。"
    assert same == "单据类型没有改：1 份是知识库里的原件、2 份本来就是「合同」。"
    assert rows[kb1] == rows[kb2] == "kb_original" and all(rows[b] == "contract" for b in biz)


# ---------------------------------------------------------------- 「从文件导入」：能多选、放进选中的文件夹、在后台跑

def _export_file(tmp_path, title: str) -> Path:
    from bll.knowledge.model import Page
    from bll.knowledge.pagefile import EXPORT_SUFFIX, export_text

    p = tmp_path / f"{title}{EXPORT_SUFFIX}"
    page = Page(slug="", title=title, body=f"{title}的正文。", kind="doc")
    p.write_text(export_text([page], who="测试"), encoding="utf-8")
    return p


def test_import_from_file_takes_several_files_into_the_selected_folder(page, monkeypatch, tmp_path) -> None:
    from PySide6.QtWidgets import QFileDialog

    _made, ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    _click_node(pane.tree, str(ids["包装"]))
    files = [_export_file(tmp_path, "裸片怎么包"), _export_file(tmp_path, "铁架怎么钉")]
    asked: list = []

    def pick(*a, **k):
        asked.append(a[1] if len(a) > 1 else "")
        return [str(f) for f in files], ""

    monkeypatch.setattr(QFileDialog, "getOpenFileNames", staticmethod(pick))
    page._exec_dialogs = True                                        # noqa: SLF001 - 文件框打了桩，不弹真窗
    try:
        panel.import_pages()
    finally:
        page._exec_dialogs = False                                   # noqa: SLF001
    assert asked == ["导入公司知识"]
    new = [p for p in panel._all_rows if p.title in ("裸片怎么包", "铁架怎么钉")]   # noqa: SLF001
    assert len(new) == 2
    assert all(_label(p)[0] == ids["包装"] for p in new)


def test_import_from_file_runs_in_a_thread_and_stop_workers_waits(page, monkeypatch, tmp_path) -> None:
    from PySide6.QtCore import QThread

    from activity import knowledge_pages_panel as panel_mod
    from bll.knowledge import maintain

    started = threading.Event()

    def slow(conn, path, **_kw):
        started.set()
        while not QThread.currentThread().isInterruptionRequested():
            threading.Event().wait(0.02)
        return "停了。"

    monkeypatch.setattr(maintain, "import_file", slow)
    panel = _panel(page)
    panel._import_threads = True                                     # noqa: SLF001
    said = panel.import_paths([str(_export_file(tmp_path, "甲")), str(_export_file(tmp_path, "乙"))])
    assert said == maintain.import_started(2)
    worker = next(w for w in panel._conflict_workers if isinstance(w, panel_mod._FileImportWorker))   # noqa: SLF001
    assert started.wait(5) and panel.importing()
    assert panel.import_paths([str(_export_file(tmp_path, "丙"))]) == maintain.IMPORT_BUSY
    page.stop_workers()
    assert not worker.isRunning() and not panel.importing()


# ---------------------------------------------------------------- 编辑小窗里原件那一排键、标签补全、只存分类

def _open_editor_on(panel, page_obj) -> None:
    assert panel.select_page(page_obj.db_id, open_editor=True)
    _app.processEvents()
    assert panel.editor_window.isVisible()


def test_the_editor_open_button_hands_over_a_read_only_copy(page, monkeypatch, tmp_path) -> None:
    from bll import files_open
    from bll.config import data_root
    from bll.store import blobs

    panel, target, _fid, src = _with_original(page, tmp_path, name="钢化作业指导书.docx")
    cache = Path(data_root()) / "cache" / "blobs" / "桶" / "kb" / "cd" / "cdef.docx"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(src.read_bytes())
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **kw: (str(cache), ""))
    opened: list = []
    monkeypatch.setattr(files_open, "open_file", lambda path: opened.append(str(path)) or (True, "已打开。"))
    _open_editor_on(panel, target)
    panel.classify_pane.open_btn.click()
    _app.processEvents()
    assert len(opened) == 1 and Path(opened[0]).name == "钢化作业指导书.docx"
    assert Path(opened[0]) != cache and not os.access(opened[0], os.W_OK)


def test_the_editor_previews_a_pdf_original_in_the_editor_window(page, monkeypatch, tmp_path) -> None:
    from bll.config import data_root
    from bll.store import blobs
    import ui.widgets.pdf_viewer as pdf_viewer

    panel, target, _fid, src = _with_original(page, tmp_path)
    cache = Path(data_root()) / "cache" / "blobs" / "桶" / "kb" / "ef" / "ef01.pdf"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(src.read_bytes())
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **kw: (str(cache), ""))
    seen: list = []

    class _Fake:
        ok, why_not = True, ""

        def __init__(self, path, parent=None, **_kw):
            seen.append((str(path), parent))

        def setWindowTitle(self, _t):  # noqa: N802 - 照 Qt 的名字
            pass

        def exec(self):
            return 0

        def shutdown(self):
            pass

        def deleteLater(self):  # noqa: N802
            pass

    monkeypatch.setattr(pdf_viewer, "PdfPreviewDialog", _Fake)
    monkeypatch.setattr(pdf_viewer, "available", lambda: (True, ""))
    state = _copy_spies(monkeypatch)
    _open_editor_on(panel, target)
    said = panel.classify_pane.open_original()
    assert seen == [(str(cache), panel.editor_window)]                # 父窗是编辑小窗，读的是缓存那份（程序自己的预览窗）
    assert state["preps"] == [None] and state["copies"] == []         # 程序自己的预览窗读缓存那份，不拷临时副本
    assert "GB-T 11944-2025.pdf" in said


def test_the_editor_save_as_button_uses_the_original_name(page, monkeypatch, tmp_path) -> None:
    panel, target, fid, _src = _with_original(page, tmp_path)
    got: list = []
    monkeypatch.setattr("activity.save_as.save_as",
                        lambda parent, items, say=None: got.append((parent, list(items))) or "")
    _open_editor_on(panel, target)
    panel.classify_pane.save_as_btn.click()
    assert len(got) == 1
    parent, items = got[0]
    assert parent is panel.editor_window and [(i.name, i.file_id) for i in items] == [("GB-T 11944-2025.pdf", fid)]


def test_the_attach_button_hangs_a_picked_file_on_the_page(page, monkeypatch, tmp_path) -> None:
    import activity.knowledge_classify_pane as pane_mod

    made, _ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    target = made["木箱怎么钉"]
    picked = tmp_path / "木箱图纸.pdf"
    picked.write_bytes(b"%PDF-1.4 box drawing")
    monkeypatch.setattr(pane_mod, "_ask_file", lambda *a, **k: str(picked))
    _open_editor_on(panel, target)
    assert pane.attach_btn.text() == "补上原件"
    pane.attach_btn.click()
    _app.processEvents()
    fresh = next(p for p in panel._all_rows if p.id == target.id)    # noqa: SLF001
    orig = pane.original_of(fresh)
    assert orig is not None and orig.visible and orig.name == "木箱图纸.pdf"
    assert pane.original_label.text().startswith("木箱图纸.pdf") and pane.attach_btn.text() == "换一份"


def test_shipped_pages_and_new_pages_have_no_original_row(page) -> None:
    _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    shipped = next(p for p in panel.rows if p.source != "db")
    row = next(i for i, p in enumerate(panel.rows) if p.id == shipped.id)
    panel.table.selectRow(row)
    _app.processEvents()
    assert pane.original_row.isHidden()
    panel.new_btn.click()
    _app.processEvents()
    assert pane.original_row.isHidden()


def test_the_tag_box_completes_only_the_last_tag(page) -> None:
    _seed(page)
    pane = _panel(page).classify_pane
    box = pane.tags_edit
    comp = box.completer()
    words = comp.model().stringList()
    assert "钢化" in words and "设备" in words
    box.setText("钢化、设")
    assert comp.splitPath(box.text()) == ["设"]
    idx = comp.model().index(words.index("设备"), 0)
    assert comp.pathFromIndex(idx) == "钢化、设备"


def test_a_label_only_save_does_not_refresh_the_snapshot(page, monkeypatch) -> None:
    made, ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    calls: list = []
    monkeypatch.setattr(panel, "_snapshot_said", lambda conn: calls.append(1) or "")
    target = made["一页没分类的"]
    panel.select_page(target.db_id)
    pane.folder_combo.setCurrentIndex(pane.folder_combo.findData(ids["包装"]))
    panel.save_btn.click()
    _app.processEvents()
    assert _label(target)[0] == ids["包装"] and calls == []
    panel.select_page(target.db_id)
    panel.body.setPlainText("正文改了一句。")
    panel.save_btn.click()
    _app.processEvents()
    assert calls == [1]                                              # 内容变了才刷快照


def test_files_taken_with_a_folder_land_in_that_folder(page, monkeypatch, tmp_path) -> None:
    import json

    class _Result:
        def __init__(self, content: str) -> None:
            self.content, self.stopped, self.truncated = content, False, False

    reply = {"summary": "钢化的要点。", "points": ["钢化炉最大 3600×22000"]}
    monkeypatch.setattr("bll.knowledge.doc_digest.model_ready", lambda cfg=None: (True, ""))
    monkeypatch.setattr("bll.ai.llm_client.chat", lambda messages, **_kw: _Result(json.dumps(reply, ensure_ascii=False)))
    _made, ids = _seed(page)
    panel = _panel(page)
    f = tmp_path / "钢化工艺.txt"
    f.write_text("钢化炉最大 3600×22000。\n", encoding="utf-8")
    said = page.take_files([], [str(f)], folder_id=ids["钢化"])
    new = [p for p in panel._all_rows if p.title.startswith("钢化工艺")]   # noqa: SLF001
    assert len(new) == 2, said
    assert all(_label(p)[0] == ids["钢化"] for p in new)


# ---------------------------------------------------------------- 列表的几行拖出去（RowDragTable）

def test_a_drag_starts_only_on_a_selected_row_and_carries_the_selected_pages(page, monkeypatch) -> None:
    import ui.widgets.row_drag_table as rdt
    from ui.widgets.folder_tree import KB_REFS_MIME, refs_in
    from ui.widgets.row_drag_table import RowDragTable

    made, _ids = _seed(page)
    panel = _panel(page)
    table = panel.table
    assert isinstance(table, RowDragTable)
    a = next(i for i, p in enumerate(panel.rows) if p.id == made["钢化炉参数"].id)
    b = next(i for i, p in enumerate(panel.rows) if p.id == made["木箱怎么钉"].id)
    table.clearSelection()
    table.selectRow(a)
    _app.processEvents()
    on_b = table.visualRect(table.model().index(b, 0)).center()
    on_a = table.visualRect(table.model().index(a, 0)).center()
    QTest.mousePress(table.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_b)
    assert not table.dragEnabled()                                   # 没选中的那一行：照旧框选
    QTest.mouseRelease(table.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_b)
    table.clearSelection()
    table.selectRow(a)
    _app.processEvents()
    QTest.mousePress(table.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_a)
    assert table.dragEnabled()                                       # 按在选中的那一行上：这一下才开拖
    QTest.mouseRelease(table.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_a)
    assert not table.dragEnabled()
    done: list = []

    class _Drag:
        def __init__(self, _source):
            self.mime = None

        def setMimeData(self, mime):  # noqa: N802 - 照 Qt 的名字
            self.mime = mime

        def exec(self, actions):
            done.append((self.mime, actions))
            return actions

    monkeypatch.setattr(rdt, "QDrag", _Drag)
    table.startDrag(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)
    (mime, actions), = done
    assert actions == Qt.DropAction.CopyAction                       # 只给复制
    assert mime.hasFormat(KB_REFS_MIME) and refs_in(mime) == ("pages", [made["钢化炉参数"].id])


def test_library_files_dropped_on_a_node_import_into_that_folder(page, monkeypatch) -> None:
    from ui.widgets.library_mime import make_library_mime

    _made, ids = _seed(page)
    tree = _panel(page).classify_pane.tree
    calls: list = []
    monkeypatch.setattr(page, "take_files", lambda rows, paths, folder_id=None: calls.append(
        (list(rows), list(paths), folder_id)) or "")
    mime = make_library_mime([{"id": 12, "name": "报价说明.pdf"}])
    drop = _drop_on(tree, _item(tree, "none"), mime, top_edge=False)
    assert drop.isAccepted() and drop.dropAction() == Qt.DropAction.CopyAction
    assert len(calls) == 1
    rows, paths, folder = calls[0]
    assert [int(r["id"]) for r in rows] == [12] and paths == [] and folder == 0   # 「未分类」那一格


def test_the_keyword_also_hits_tags(page) -> None:
    made, _ids = _seed(page)
    panel = _panel(page)
    said = page.apply_params({"focus": "pages", "keyword": "设备"})
    assert [p.id for p in panel.rows if p.source == "db"] == [made["钢化炉参数"].id], said


# ---------------------------------------------------------------- 复核（2026-11-08）修掉的几处

def test_renaming_and_dropping_a_tag_reach_the_pages_the_search_hides(page, monkeypatch) -> None:
    """标签改名、「从所有页去掉」打在这个页签（不筛）他看得见的每一页上，不只眼前搜出来的那几行：带着关键词改名，
    没搜出来的那几页原先还挂着老名字，一个标签裂成两个（网页版 `_visible_rows` 同口径）。"""
    import activity.knowledge_classify_pane as pane_mod

    made, _ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    page.apply_params({"focus": "pages", "keyword": "炉"})
    assert [p.id for p in panel.rows if p.source == "db"] == [made["钢化炉参数"].id]
    combo = pane.tag_combo
    combo.setCurrentIndex(next(i for i in range(combo.count()) if combo.itemData(i) == "钢化"))
    _app.processEvents()
    monkeypatch.setattr(pane_mod, "_ask_text", lambda *a, **k: "钢化程度")
    said = pane.rename_tag("钢化")
    assert "2 页" in said, said
    assert _label(made["钢化炉参数"])[1] == ("钢化程度", "设备")
    assert _label(made["钢化标的打法"])[1] == ("钢化程度",)            # 搜索框里没搜出来的那一页也改了
    said = pane.drop_tag("钢化程度")
    assert "2 页" in said, said
    assert _label(made["钢化标的打法"])[1] == () and _label(made["钢化炉参数"])[1] == ("设备",)


def test_export_writes_folders_and_tags_and_they_come_back_on_import(page, tmp_path) -> None:
    """「导出给别人」文件头第二行带上分类（计划第八节）：导出、把页与文件夹都删掉、再导进来，文件夹与标签都回来了。"""
    from PySide6.QtCore import QItemSelectionModel

    from bll.knowledge import classify, store
    from bll.knowledge.pagefile import EXPORT_SUFFIX, parse_labels

    made, ids = _seed(page)
    panel = _panel(page)
    table = panel.table
    table.clearSelection()
    model = table.selectionModel()
    flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
    for i, p in enumerate(panel.rows):
        if p.source == "db":
            model.select(table.model().index(i, 0), flags)
    assert len(panel.selected()) == 4
    panel.export_pages()
    text = panel.last_export_text
    assert "erpf-knowledge-labels" in text.splitlines()[1]
    assert sorted(lab["folder"] for lab in parse_labels(text).values()) == [["包装"], ["工艺", "钢化"], ["工艺", "钢化"]]
    path = tmp_path / f"公司知识{EXPORT_SUFFIX}"
    path.write_text(text, encoding="utf-8")
    conn = _conn()
    try:
        store.delete_pages(conn, [p.db_id for p in made.values()], updated_by="测试")
        assert classify.delete_folder(conn, ids["工艺"])[0] and classify.delete_folder(conn, ids["包装"])[0]
    finally:
        conn.close()
    panel.refresh()
    panel.import_from(str(path))
    conn = _conn()
    try:
        shelf = classify.load(conn)
        back, _why = store.list_pages(conn, rules=False)
    finally:
        conn.close()
    by_title = {p.title: p for p in back}
    assert set(made) <= set(by_title)
    assert shelf.path_text(shelf.folder_of(by_title["钢化炉参数"])) == "工艺 / 钢化"
    assert shelf.path_text(shelf.folder_of(by_title["木箱怎么钉"])) == "包装"
    assert shelf.folder_of(by_title["一页没分类的"]) in (0, None)
    assert shelf.tags_of(by_title["钢化炉参数"]) == ("钢化", "设备")
    assert shelf.tags_of(by_title["钢化标的打法"]) == ("钢化",)


def test_a_collapsed_folder_stays_collapsed_across_clicks_and_refresh(page) -> None:
    _made, ids = _seed(page)
    panel = _panel(page)
    tree = panel.classify_pane.tree
    tree.collapseItem(_item(tree, str(ids["工艺"])))
    _app.processEvents()
    assert not _item(tree, str(ids["工艺"])).isExpanded()
    _click_node(tree, str(ids["包装"]))
    assert not _item(tree, str(ids["工艺"])).isExpanded()            # 点别的一格不再把它弹开
    panel.refresh()
    _app.processEvents()
    assert not _item(tree, str(ids["工艺"])).isExpanded()
    page.apply_params({"focus": "pages", "folder": "工艺/钢化"})
    assert tree.current_key() == str(ids["钢化"])
    assert _item(tree, str(ids["工艺"])).isExpanded()                # 选中那一格的上一层展开，看得见选中的是谁


def test_focus_dict_with_a_folder_says_why_when_the_two_tables_cannot_be_read(page, monkeypatch) -> None:
    """两张分类表读不出（这里是没权限）时，AI 带着文件夹进来照那一句说，不说「没有这个文件夹」（文件夹可能在，只是读不出）。"""
    from bll.knowledge import classify

    _seed(page)
    monkeypatch.setattr(classify, "load", lambda conn: classify.Shelf(ok=False, said=classify.DENIED_SAID))
    said = page.apply_params({"focus": "pages", "folder": "工艺"})
    assert classify.DENIED_SAID in said and "没有「工艺」这个文件夹" not in said, said


def _copy_spies(monkeypatch):
    """记下 `fetch_then` 交没交 `prepare`、`originals.open_copy` 是不是在 `prepare` 里调的（拷副本该在取件那条后台线程上）。"""
    import activity.file_fetch as file_fetch
    from bll.knowledge import originals

    state = {"inside": False, "preps": [], "copies": []}
    real_fetch = file_fetch.fetch_then
    real_copy = originals.open_copy

    def spy_fetch(*a, prepare=None, **k):
        state["preps"].append(prepare)
        if prepare is not None:
            inner = prepare

            def prepare(path):  # noqa: F811 - 包一层，记下「正在预处理」
                state["inside"] = True
                try:
                    return inner(path)
                finally:
                    state["inside"] = False
        return real_fetch(*a, prepare=prepare, **k)

    def spy_copy(*a, **k):
        state["copies"].append(state["inside"])
        return real_copy(*a, **k)

    monkeypatch.setattr(file_fetch, "fetch_then", spy_fetch)
    monkeypatch.setattr(originals, "open_copy", spy_copy)
    return state


def test_the_row_menu_makes_the_read_only_copy_while_fetching(page, monkeypatch, tmp_path) -> None:
    from bll import files_open
    from bll.config import data_root
    from bll.store import blobs

    panel, target, _fid, src = _with_original(page, tmp_path)
    cache = Path(data_root()) / "cache" / "blobs" / "桶" / "kb" / "aa" / "aaa.pdf"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(src.read_bytes())
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **kw: (str(cache), ""))
    opened: list = []
    monkeypatch.setattr(files_open, "open_file", lambda path: opened.append(str(path)) or (True, "已打开。"))
    state = _copy_spies(monkeypatch)
    row = next(i for i, p in enumerate(panel.rows) if p.id == target.id)
    pos = panel.table.visualRect(panel.table.model().index(row, 0)).center()
    _trigger(panel._row_menu.build_menu(pos), "打开所属文件")         # noqa: SLF001
    assert len(state["preps"]) == 1 and callable(state["preps"][0])
    assert state["copies"] == [True]                                 # 只拷一次，而且是在取件那一步里拷的
    assert len(opened) == 1 and Path(opened[0]) != cache and not os.access(opened[0], os.W_OK)


def test_the_editor_open_button_copies_while_fetching_but_not_for_a_pdf_preview(page, monkeypatch, tmp_path) -> None:
    from bll import files_open
    from bll.config import data_root
    from bll.store import blobs
    import ui.widgets.pdf_viewer as pdf_viewer

    panel, target, _fid, src = _with_original(page, tmp_path, name="钢化作业指导书.docx")
    cache = Path(data_root()) / "cache" / "blobs" / "桶" / "kb" / "cc" / "ccc.docx"
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(src.read_bytes())
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **kw: (str(cache), ""))
    opened: list = []
    monkeypatch.setattr(files_open, "open_file", lambda path: opened.append(str(path)) or (True, "已打开。"))
    state = _copy_spies(monkeypatch)
    _open_editor_on(panel, target)
    panel.classify_pane.open_original()
    assert callable(state["preps"][-1]) and state["copies"] == [True]
    assert len(opened) == 1 and Path(opened[0]).name == "钢化作业指导书.docx"
    # PDF 在程序自己的预览窗里看：不拷副本
    monkeypatch.setattr(pdf_viewer, "available", lambda: (True, ""))
    assert panel.classify_pane._previewed_here("pdf") and panel.classify_pane._previewed_here("image")   # noqa: SLF001
    assert not panel.classify_pane._previewed_here("other")                                            # noqa: SLF001


# ---------------------------------------------------------------- 终审（2026-11-08）

def test_the_editor_greys_folder_and_tags_for_someone_who_cannot_label_the_page(page, monkeypatch) -> None:
    """改不动这一页分类的人（公司的页、没有「维护知识库」）：编辑小窗的文件夹与标签两格灰着（同网页版 `labelLocked`）；
    新的一页（分类跟着存一次写好，人人可）两格照旧亮着。原先两格亮着，挑好按保存才被拒。"""
    from bll.auth.service import Identity

    made, _ids = _seed(page)
    panel = _panel(page)
    pane = panel.classify_pane
    monkeypatch.setattr("bll.auth.service.current_identity",
                        lambda: Identity("czme", "pro", "cloud", "jxqc", caps=()))
    panel.refresh()
    _open_editor_on(panel, made["钢化炉参数"])
    assert pane.label_row.isVisible()
    assert not pane.folder_combo.isEnabled() and not pane.tags_edit.isEnabled()
    panel.new_btn.click()
    _app.processEvents()
    assert pane.folder_combo.isEnabled() and pane.tags_edit.isEnabled()


def test_sorting_with_nothing_selected_takes_every_unsorted_page_not_just_the_searched_ones(page, monkeypatch) -> None:
    """没选就整理「未分类」里的全部（使用手册那一句、同网页版）：搜索框里有字也不缩小范围（2026-11-08 终审）。"""
    import activity.knowledge_classify_pane as pane_mod
    from bll.knowledge import sorting

    made, _ids = _seed(page)
    seen: list = []

    def fake(conn, pages, *, section, shelf=None, **_kw):
        seen.append(sorted(p.title for p in pages))
        return sorting.Suggested(ok=True, said="", items=[])

    monkeypatch.setattr(sorting, "suggest", fake)
    monkeypatch.setattr(pane_mod.KnowledgeClassifyPane, "_sort_threads", False)
    panel = _panel(page)
    panel.keyword.setText("钢化")
    panel.refresh()
    assert "一页没分类的" not in _titles(panel), "搜索把它筛掉了"
    panel.table.clearSelection()
    panel.classify_pane.start_sort()
    assert seen and "一页没分类的" in seen[0], seen


def test_ai_navigating_to_a_missing_folder_says_so_on_the_page_too(page) -> None:
    """AI 带着一个不在的文件夹跳过来：那一句也写在列表下面那一行（结果，同网页版），不只回给模型。"""
    _seed(page)
    said = page.apply_params({"focus": "pages", "folder": "不存在的文件夹"})
    assert "没有「不存在的文件夹」这个文件夹。" in said
    assert "没有「不存在的文件夹」这个文件夹。" in _panel(page).hint.text()


def test_the_refresh_reads_originals_in_at_most_three_more_round_trips_with_a_tag_hit(page, tmp_path) -> None:
    """刷新时在开着的那条连接上至多再三趟（`classify.load` / 按标签补查 / `originals.describe`）：关键词只命中一页的标签、
    那一页挂着原件，原先 describe 里「有没有一页他看得见的页引用它」还要再查一趟（计划第五节「至多三趟」）。"""
    from bll.knowledge import classify, store

    _panel_, holder, _fid, _src = _with_original(page, tmp_path)
    conn = _conn()
    try:
        assert classify.change_tags(conn, [holder], add=["独有标签"])[0]
    finally:
        conn.close()
    pane = _panel(page).classify_pane
    statements: list[str] = []

    class Tracing:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, sql, *a, **k):
            statements.append(" ".join(str(sql).split())[:60])
            return self._inner.execute(sql, *a, **k)

        def __getattr__(self, name):
            return getattr(self._inner, name)

    conn = _conn()
    try:
        got, _why = store.list_pages(conn, owner="", keyword="独有标签")
        assert not got, "标题正文里没有这几个字：只有标签命中"
        statements.clear()
        out = pane.read(Tracing(conn), got, keyword="独有标签", status="", owner="", keep=lambda p: True)
    finally:
        conn.close()
    assert any(p.file_id is not None for p in out), "挂着原件的那一页按标签补查进来了"
    assert len(statements) <= 3, statements
