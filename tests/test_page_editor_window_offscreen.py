"""知识库「AI 规矩」「公司知识」的编辑小窗（2026-10-20，`activity/page_editor_window.py`）。

用户原话：「现在的ai规则界面以及公司知识界面同时显示了输入框和规则，能否做成默认只显示规则，只有选中规则或者
新建规则的时候才出现小窗口显示所有的输入框。」

锁：
- 进页面只看得到列表：输入框不在页面里，在一扇藏着的小窗里（格式页「转换规则」小窗照旧把编辑区摆在自己里面）；
- 人点一行（左键、没按 Ctrl / Shift）才开窗、摆的是那一行；按着 Ctrl 多选不开；程序自己选中一行不开；
- 「新增一页」开一扇空窗、光标在标题框；
- 存成了窗就关、结果在列表下面那一行；没存成窗留着、原因摆在窗底下；
- 换页签窗藏起来，改了一半的字照留，再点同一行接着改；
- 在标题框里按回车不会按下保存（窗里的键一律不当缺省键）；
- 收件箱「看规则」带编号跳过来时窗打开；列表上删掉正在改的那一条时窗关掉；
- 公司知识 / 行业通识多出来的「文件夹」「标签」「原件」那几格（2026-11-08）也在小窗里，页面上露着的输入框只有检索框；
  已有原件的页在标题框里按回车不按到新键（打开 / 另存为… / 换一份），文件拖到标签框上交给页面导入、不变成一段字。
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

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.probes_pages import refresh_pages  # noqa: E402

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
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001
    p._confirm_dialogs = False         # noqa: SLF001
    p.resize(1200, 800)
    p.show()
    _app.processEvents()
    yield p
    for panel in (p._rules, p._pages):              # noqa: SLF001
        panel.editor_window.close()
    p.hide()
    p.deleteLater()
    _app.processEvents()


def _click_row(panel, row: int, modifier=Qt.KeyboardModifier.NoModifier) -> None:
    rect = panel.table.visualRect(panel.table.model().index(row, 0))
    QTest.mouseClick(panel.table.viewport(), Qt.MouseButton.LeftButton, modifier, rect.center())
    if modifier != Qt.KeyboardModifier.NoModifier:
        # 离屏平台上带修饰键的事件之后全局修饰键会停在那一档（CLAUDE.md 外壳那条），补一次不带修饰键的松开
        QTest.keyRelease(panel.table, Qt.Key.Key_Control, Qt.KeyboardModifier.NoModifier)
    _app.processEvents()


def _shown_pages(page):
    """切到「公司知识」页签（真摆在眼前，点得着）并读一遍。"""
    page.apply_params({"focus": "pages"})
    _app.processEvents()
    panel = page._pages                             # noqa: SLF001
    assert panel.isVisible()
    assert len(panel.rows) >= 2, "随程序发的公司知识页至少两页"
    return panel


def test_entering_the_page_shows_only_the_list(page) -> None:
    from activity.page_editor_window import PageEditorWindow

    for panel in (page._rules, page._pages):        # noqa: SLF001
        win = panel.editor_window
        assert isinstance(win, PageEditorWindow) and win.isHidden()
        # 输入框都在小窗里，不在页面那一扇窗里
        for w in (panel.title, panel.body, panel.feature, panel.save_btn, panel.conflict_box):
            assert w.window() is win, w
        assert panel.table.window() is page.window() and panel.hint.window() is page.window()
    refresh_pages(page)
    assert page._pages.editor_window.isHidden()     # noqa: SLF001


def test_the_format_rules_window_keeps_its_editor_inline() -> None:
    from activity.format_rules_window import FormatRulesWindow
    from bll.knowledge.assemble import Context

    win = FormatRulesWindow("转 Excel · 加工承揽合同", scope=Context(feature="format", layout="contract", owner=""))
    try:
        panel = win.panel
        assert panel.editor_window is None
        assert panel.title.window() is win and panel.body.window() is win
    finally:
        win.stop_workers()
        win.deleteLater()


def test_clicking_a_row_opens_the_window_with_that_row(page) -> None:
    panel = _shown_pages(page)
    _click_row(panel, 1)
    win = panel.editor_window
    assert win.isVisible()
    assert panel.edit_id == panel.rows[1].id and panel.title.text() == panel.rows[1].title
    assert win.windowTitle() == panel.rows[1].title
    # 窗开着时换一行：窗里跟着换
    _click_row(panel, 0)
    assert panel.title.text() == panel.rows[0].title and win.windowTitle() == panel.rows[0].title


def test_ctrl_click_to_multi_select_does_not_open_the_window(page) -> None:
    panel = _shown_pages(page)
    _click_row(panel, 0, Qt.KeyboardModifier.ControlModifier)
    _click_row(panel, 1, Qt.KeyboardModifier.ControlModifier)
    assert len(panel.selected()) == 2
    assert panel.editor_window.isHidden()


def test_selecting_a_row_from_code_fills_the_editor_but_does_not_open_it(page) -> None:
    panel = _shown_pages(page)
    panel.table.selectRow(1)
    _app.processEvents()
    assert panel.title.text() == panel.rows[1].title
    assert panel.editor_window.isHidden()


def test_the_new_button_opens_an_empty_window_with_the_cursor_in_the_title(page) -> None:
    panel = _shown_pages(page)
    _click_row(panel, 0)
    panel.editor_window.close()
    panel.new_btn.click()
    _app.processEvents()
    win = panel.editor_window
    assert win.isVisible() and win.windowTitle() == "新增一页"
    assert panel.edit_id == "" and panel.title.text() == "" and panel.body.toPlainText() == ""
    assert win.focusWidget() is panel.title
    assert page._rules.editor_window.isHidden()     # noqa: SLF001
    page._rules.new_btn.click()                     # noqa: SLF001
    _app.processEvents()
    assert page._rules.editor_window.windowTitle() == "新增一条"   # noqa: SLF001


def test_a_saved_page_closes_the_window_and_the_result_is_under_the_list(page) -> None:
    panel = _shown_pages(page)
    panel.new_btn.click()
    panel.title.setText("冠鲁的编号习惯")
    panel.body.setPlainText("冠鲁的料单同一个编号常分两批下。")
    panel.save_btn.click()
    _app.processEvents()
    assert panel.editor_window.isHidden()
    assert "待确认" in panel.hint.text()
    assert any(p.title == "冠鲁的编号习惯" for p in panel.rows)


def test_a_save_that_does_not_go_through_keeps_the_window_and_says_why(page, monkeypatch) -> None:
    panel = _shown_pages(page)
    panel.new_btn.click()
    panel.title.setText("连不上库时写的一页")
    panel.body.setPlainText("正文。")
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    def refuse():
        raise DbUnavailable("公司数据库没连上")

    monkeypatch.setattr(db, "connect", refuse)
    panel.save_btn.click()
    _app.processEvents()
    win = panel.editor_window
    assert win.isVisible()
    assert "公司数据库没连上" in win.note.text() and win.note.text() == panel.hint.text()
    # 字照留，人改好了还能接着存
    assert panel.title.text() == "连不上库时写的一页"


def test_switching_tabs_hides_the_window_and_keeps_what_was_typed(page) -> None:
    panel = _shown_pages(page)
    _click_row(panel, 1)
    panel.body.setPlainText("改了一半的正文")
    page.apply_params({"focus": "normalize"})
    _app.processEvents()
    assert panel.editor_window.isHidden()
    page.apply_params({"focus": "pages"})
    _app.processEvents()
    # 回来再点同一行：编辑区摆的还是它，改了一半的字还在
    row = next(i for i, p in enumerate(panel.rows) if p.id == panel.edit_id)
    _click_row(panel, row)
    assert panel.editor_window.isVisible() and panel.body.toPlainText() == "改了一半的正文"


def test_enter_in_the_title_does_not_press_save(page) -> None:
    panel = _shown_pages(page)
    panel.new_btn.click()
    _app.processEvents()
    panel.title.setText("按回车不该存")
    panel.body.setPlainText("正文。")
    QTest.keyClick(panel.title, Qt.Key.Key_Return)
    _app.processEvents()
    assert panel.editor_window.isVisible()
    assert not any(p.title == "按回车不该存" for p in panel.rows)


def test_jumping_here_to_look_at_one_rule_opens_the_window(page) -> None:
    from bll.store import db
    from tests.rules_fixtures import insert_rule

    conn = db.connect()
    try:
        rid = insert_rule(conn, "精磨四边。", feature="format", title="磨边写法", slug="edge", status="pending")
    finally:
        conn.close()
    said = page.apply_params({"focus": "skills", "select": rid})
    _app.processEvents()
    panel = page._rules                             # noqa: SLF001
    assert "磨边写法" in said
    assert panel.editor_window.isVisible() and panel.title.text() == "磨边写法"


def test_the_window_never_shows_what_the_rule_writer_said(page) -> None:
    """2026-10-26 用户：「点开ai规则的某一条之后，ai的原话会把整个小窗口占满，其实完全不需要显示原话。」
    等审的改法只摆它和生效那一版的对比；`source_text` 库里照存、窗里一个字都不摆。"""
    from bll.rules.model import fingerprint
    from bll.store import db
    from tests.rules_fixtures import insert_rule

    said = "每日合同分析：订单号 JX260801001，依据：员工那份写「精磨四边。」，明言大脑转出的写「磨边：精磨。」" * 8
    conn = db.connect()
    try:
        only = insert_rule(conn, "精磨四边。", feature="format", title="磨边写法", slug="edge", status="pending",
                           source_text=said)
        live = insert_rule(conn, "钢化：打CCC标+代码。", feature="format", title="钢化写法", slug="temper")
        cur = conn.execute(
            "INSERT INTO rule_versions(rule_id, version_no, enforce, type_code, params_json, title, body, feature,"
            " layout, stage, doc_kind, priority, source_text, source_ref, fingerprint, decision, decided_by,"
            " decided_at, created_by, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (live, 2, "model", "", "{}", "钢化写法", "钢化：正弯，打CCC标+代码。", "format", "any", "global", "",
             2, said, "", fingerprint("钢化写法", "钢化：正弯，打CCC标+代码。"), "", "", "", "", "2026-10-26 09:00:00"))
        conn.execute("UPDATE rules SET pending_version_id = ? WHERE id = ?", (int(cur.lastrowid), live))
        conn.commit()
    finally:
        conn.close()
    panel = page._rules                             # noqa: SLF001
    page.apply_params({"focus": "skills", "select": only})
    _app.processEvents()
    assert panel.editor_window.isVisible() and panel.title.text() == "磨边写法"
    assert "原话" not in panel.workbench.text() and "每日合同分析" not in panel.workbench.text()
    assert panel.workbench.isHidden()
    # 生效那一版之上的等审改法：对比照摆，原话不摆
    row = next(i for i, p in enumerate(panel.rows)
               if p.db_id == live and (p.extra or {}).get("entry") == "pending")
    _click_row(panel, row)
    text = panel.workbench.text()
    assert "和生效那一版比" in text and "正弯" in text
    assert "原话" not in text and "每日合同分析" not in text


def test_the_customer_box_lists_customers_whose_name_has_what_was_typed(page) -> None:
    """2026-10-26 用户：「假如要把文件绑定客户，需要有写入部分名称后直接下面出现一列相关客户名字可选」。
    名字里任何一截都算（不只开头），不分大小写；选中一个就填进那一格。"""
    from bll.store import db
    from bll.store.customers import create_customer

    conn = db.connect()
    try:
        for name in ("山东冠鲁建设有限公司", "冠鲁幕墙", "青岛沐鑫家居", "ALA Glass"):
            create_customer(conn, name)
        conn.commit()
    finally:
        conn.close()
    panel = _shown_pages(page)
    panel.new_btn.click()
    _app.processEvents()
    completer = panel.customer.completer()
    assert completer is not None

    def offered(typed: str) -> list[str]:
        completer.setCompletionPrefix(typed)
        model = completer.completionModel()
        return sorted(model.index(i, 0).data() for i in range(model.rowCount()))

    assert offered("冠鲁") == ["冠鲁幕墙", "山东冠鲁建设有限公司"]
    assert offered("沐鑫") == ["青岛沐鑫家居"]
    assert offered("ala") == ["ALA Glass"]
    assert offered("没有这家") == []
    # 在框里打字时真的弹出那一列，点中一个就填进去（离屏上 keyClicks 打中文会让进程退出，用西文名打）
    panel.editor_window.activateWindow()
    panel.customer.setFocus()
    QTest.keyClicks(panel.customer, "gla")
    _app.processEvents()
    popup = completer.popup()
    assert popup.isVisible() and popup.model().rowCount() == 1
    rect = popup.visualRect(popup.model().index(0, 0))
    QTest.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rect.center())
    _app.processEvents()
    assert panel.customer.text() == "ALA Glass"
    # 「AI 规矩」那一页没有「客户」那一格（2026-10-08 规则弃用客户），名册也不去读
    assert page._rules._customer_names.rowCount() == 0             # noqa: SLF001


def test_deleting_the_row_being_edited_closes_the_window(page) -> None:
    panel = _shown_pages(page)
    panel.new_btn.click()
    panel.title.setText("要删的一页")
    panel.body.setPlainText("正文。")
    panel.save_btn.click()
    _app.processEvents()
    row = next(i for i, p in enumerate(panel.rows) if p.title == "要删的一页")
    _click_row(panel, row)
    assert panel.editor_window.isVisible()
    panel.delete_selected()
    _app.processEvents()
    assert panel.editor_window.isHidden()
    assert not any(p.title == "要删的一页" for p in panel.rows)


def test_rules_tab_lists_rules_without_any_input_box_on_the_page(page) -> None:
    from PySide6.QtWidgets import QLineEdit, QPlainTextEdit

    page.apply_params({"focus": "skills"})
    _app.processEvents()
    panel = page._rules                             # noqa: SLF001
    # 页面那一扇窗里露着的输入框只剩检索框（数据的筛子），标题框、正文框都不在
    boxes = [*panel.findChildren(QLineEdit), *panel.findChildren(QPlainTextEdit)]
    shown = [w for w in boxes if w.window() is page.window() and w.isVisible()]
    assert shown == [panel.keyword], shown


# ---------------------------------------------------------------- 文件夹、标签、原件那几格（2026-11-08）

def test_the_folder_tag_and_original_rows_live_in_the_window(page) -> None:
    for panel in (page._pages, page._industry):     # noqa: SLF001
        pane = panel.classify_pane
        win = panel.editor_window
        for w in (pane.folder_combo, pane.tags_edit, pane.original_label, pane.open_btn, pane.save_as_btn,
                  pane.attach_btn):
            assert w.window() is win, w
        # 窗是建好那一刻才把键的 autoDefault 关掉的：这几颗也关着（标题里按回车按不到它们）
        for btn in (pane.open_btn, pane.save_as_btn, pane.attach_btn):
            assert not btn.autoDefault() and not btn.isDefault()
    assert page._rules.classify_pane is None        # noqa: SLF001 - AI 规矩没有文件夹那一层


def test_only_the_search_box_is_an_input_on_the_two_knowledge_tabs(page) -> None:
    from PySide6.QtWidgets import QComboBox, QLineEdit, QPlainTextEdit

    for focus, panel in (("pages", page._pages), ("industry", page._industry)):   # noqa: SLF001
        page.apply_params({"focus": focus})
        _app.processEvents()
        boxes = [*panel.findChildren(QLineEdit), *panel.findChildren(QPlainTextEdit)]
        shown = [w for w in boxes if w.window() is page.window() and w.isVisible()]
        assert shown == [panel.keyword], (focus, shown)
        editable = [c for c in panel.findChildren(QComboBox)
                    if c.window() is page.window() and c.isVisible() and c.isEditable()]
        assert editable == [], (focus, editable)        # 标签下拉不可编辑


def _with_original(tmp_path):
    from bll.knowledge import originals, store
    from bll.knowledge.model import Page
    from bll.store import db

    src = tmp_path / "钢化作业指导书.docx"
    src.write_bytes(b"PK\x03\x04 kb original")
    conn = db.connect()
    try:
        p = Page(slug="", title="钢化作业指导书", body="钢化的正文。", kind="doc")
        ok, said = store.add_page(conn, p, updated_by="测试")
        assert ok, said
        fid, said = originals.register(conn, src, name=src.name, send=False)
        assert fid, said
        originals.attach(conn, [p], fid, sha256=originals.content_sha(src), name=src.name, gate=False)
        conn.commit()
    finally:
        conn.close()
    return p


def test_enter_in_the_title_of_a_page_with_an_original_presses_no_new_button(page, monkeypatch, tmp_path) -> None:
    import activity.knowledge_classify_pane as pane_mod

    made = _with_original(tmp_path)
    pressed: list = []
    monkeypatch.setattr(pane_mod, "_ask_file", lambda *a, **k: pressed.append("attach") or "")
    monkeypatch.setattr("activity.file_fetch.fetch_then", lambda *a, **k: pressed.append("open") or "")
    monkeypatch.setattr("activity.save_as.save_as", lambda *a, **k: pressed.append("save_as") or "")
    panel = _shown_pages(page)
    row = next(i for i, p in enumerate(panel.rows) if p.db_id == made.db_id)
    _click_row(panel, row)
    pane = panel.classify_pane
    assert panel.editor_window.isVisible() and pane.open_btn.isEnabled() and pane.attach_btn.text() == "换一份"
    panel.title.setFocus()
    QTest.keyClick(panel.title, Qt.Key.Key_Return)
    _app.processEvents()
    assert pressed == [] and panel.editor_window.isVisible()


def test_a_file_dropped_on_the_tag_box_goes_to_import_not_into_the_text(page, monkeypatch, tmp_path) -> None:
    from PySide6.QtCore import QMimeData, QPoint, QPointF, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent

    panel = _shown_pages(page)
    panel.new_btn.click()
    _app.processEvents()
    calls: list = []
    monkeypatch.setattr(page, "take_files", lambda rows, paths, folder_id=None: calls.append(list(paths)) or "")
    f = tmp_path / "钢化工艺.txt"
    f.write_text("钢化炉最大 3600×22000。", encoding="utf-8")
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(f))])
    box = panel.classify_pane.tags_edit
    box.setText("")
    enter = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(box, enter)
    assert enter.isAccepted()
    drop = QDropEvent(QPointF(5, 5), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(box, drop)
    assert box.text() == ""                          # 路径没被插成一段字（存成标签）
    for _ in range(3):
        _app.processEvents()
    assert [[Path(x) for x in c] for c in calls] == [[f]]


def test_no_gray_text_squeezes_the_body_box(page) -> None:
    """2026-11-19 用户：「点开一条ai规矩的时候会有大量无效文字在“保存这一条”按键下面，挤掉了规则的文本框。
    这些灰色提示文字其实可以完全不显示。」——「正在改：…」、改法对比、冲突为什么打架那一段都不摆；冲突框只剩键，
    写了合并稿才摆合并稿；正文框拿到那几块让出来的高度。"""
    from types import SimpleNamespace

    from bll.knowledge import maintain
    from bll.knowledge.model import Page
    from bll.rules import store
    from bll.store import db

    conn = db.connect()
    try:
        body = "\n".join(f"{i}、照原件写。" for i in range(1, 15))
        _ok, _s, ref = store.propose(conn, Page(slug="order", title="加工要求顺序", body=body, kind="rule",
                                                feature="format", layout="contract", owner=""), updated_by="测")
        store.confirm_now(conn, ref, updated_by="测")
        rid = int(store.find_slot(conn, "", "order").id)
        store.propose(conn, Page(slug="order", title="加工要求顺序", body=body.replace("原件", "底单"), kind="rule",
                                 feature="format", layout="contract", owner=""), base=f"rule:{rid}", updated_by="测")
        _ok, _s, ref = store.propose(conn, Page(slug="hollow", title="中空写法", body="中空：照本厂写法。", kind="rule",
                                                feature="format", layout="contract", owner=""), updated_by="测")
        store.confirm_now(conn, ref, updated_by="测")
        conn.commit()
    finally:
        conn.close()
    page.apply_params({"focus": "skills"})
    _app.processEvents()
    panel = page._rules                             # noqa: SLF001
    other = next(p for p in panel.rows if p.title == "中空写法")
    hit = SimpleNamespace(by="ai", kind="矛盾", why="一条照原件、一条照本厂写法，说法不一样。" * 4, finding=object())
    panel._related = lambda pid, _h=hit: [_h]       # noqa: SLF001
    panel._other = lambda h, _o=other: _o           # noqa: SLF001
    row = next(i for i, p in enumerate(panel.rows) if (p.extra or {}).get("entry") == "pending")
    _click_row(panel, row)
    assert panel.editor_window.isVisible()
    assert panel.editing.isHidden() and "正在改" in panel.editing.text()       # 字照旧算着，不摆
    assert panel.workbench.isHidden() and "和生效那一版比" in panel.workbench.text()
    assert not hasattr(panel, "_bench_box"), "改法对比那一块（能收的标题 + 滚动区）删了"
    assert panel.conflict_box.isVisible() and panel.keep_a_btn.isVisible()
    assert panel.conflict_text.text() == "" and panel._conflict_scroll.isHidden()   # noqa: SLF001
    tall = panel.body.height()
    assert tall >= 250, tall                         # 原先等审改法 + 冲突一起摆时只剩 94 像素
    # 写了合并稿：只摆合并稿本身（点「用合并稿」之前要看过）
    merged = SimpleNamespace(ok=True, title="加工要求顺序", body="合并后的正文。", note="")
    view = maintain.pair_view(panel.rows[row], other, SimpleNamespace(by="ai", kind="重复", why="一样。"), 1,
                              (panel.rows[row], other, merged))
    assert view["draft_text"] == "合并稿：【加工要求顺序】\n合并后的正文。"
    assert "一样。" not in view["draft_text"]
