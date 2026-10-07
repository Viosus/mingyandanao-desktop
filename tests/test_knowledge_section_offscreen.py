"""知识库两页共用一个页头（2026-09-24 明言大脑电脑版改版 P5「并页」）。

侧栏上只剩一项「知识库」：记录库是 kb 页，话术库 / 归一词典 / AI 规矩是 dict 页的三个页签。
两页顶上摆同一个页头（知识库 + 四段页签），人看到的是一个知识库、四段内容。这里锁：

- 两页的四段一模一样、顺序一样，大字都是「知识库」；
- kb 页点另外三段 = 跳到词典页那个页签；dict 页点「记录库」= 跳回 kb 页，点本页三段只切不跳；
- 页头高亮跟着 dict 页的页签走（AI `focus_dict` / `apply_params` 切页签时一起挪）；
- dict 页自己的页签条藏起来，但**页签名一个字没动**（AI 契约）；
- 壳层 `_go("dict")` 时侧栏亮「知识库」；
- 页头纯文字（铁律 5）、样式只用 token；
- 两页的删除确认换成 ConfirmDialog（QMessageBox 在 PySide2 + offscreen 上必段错误）。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 2026-09-26 起五段：第五段「公司知识」是 dict 页的第四个页签（公司知识层 bll/knowledge）
#: 2026-10-06 起六段：第六段「我的记忆」是 dict 页的第五个页签（activity/memory_panel.py）
FOUR = ["记录库", "话术库", "归一词典", "AI 规矩", "公司知识", "记忆"]


def _kb():
    from activity.kb_activity import KbActivity

    return KbActivity()


def _dict():
    from activity.dict_activity import DictActivity

    return DictActivity()


def _recorder(page) -> list:
    got: list = []
    page.navigate.connect(lambda key, params: got.append((key, params)))
    return got


# ---------------------------------------------------------------- 同一个页头

def test_both_pages_show_the_same_four_segments_in_order() -> None:
    from activity.knowledge_header import KNOWLEDGE_SEGMENTS

    kb, dct = _kb(), _dict()
    for page in (kb, dct):
        tabs = page._header.tabs                                     # noqa: SLF001
        assert tabs.labels() == FOUR
        assert [b.text() for b in tabs.buttons.values()] == FOUR, "按钮上的字与段名对不上"
        assert page._header.title.text() == "知识库"                   # noqa: SLF001
        assert page._header.title.property("class") == "pageTitle"   # noqa: SLF001
    assert [k for k, _ in KNOWLEDGE_SEGMENTS] == ["kb", "remarks", "normalize", "skills", "pages", "memory"]
    # 后四段的 key 就是 dict 页的页签 key（focus_dict 用的那四个；原来三个一个没动）
    assert set(k for k, _ in KNOWLEDGE_SEGMENTS[1:]) == set(dct._TAB_INDEX)   # noqa: SLF001
    assert kb.page_title == "知识库"
    assert kb._header.current() == "kb"                              # noqa: SLF001
    assert dct._header.current() == "remarks"                        # noqa: SLF001


def test_the_old_page_titles_are_gone_from_the_page_heads() -> None:
    """页头取代了各自的标题：「记录库」只剩段名那一处，「词典与话术库」一处都不剩。"""
    for page, stale in ((_kb(), "记录库"), (_dict(), "词典与话术库")):
        titles = [w.text() for w in page.findChildren(QLabel)
                  if w.property("class") == "pageTitle"]
        assert titles == ["知识库"], titles
        assert stale not in titles


# ---------------------------------------------------------------- kb 页上点

def test_clicking_normalize_on_kb_goes_to_dict_normalize() -> None:
    kb = _kb()
    got = _recorder(kb)
    kb._header.tabs.buttons["normalize"].click()                     # noqa: SLF001
    assert got == [("dict", {"focus": "normalize"})]
    # 本页摆的永远是记录库，高亮不许留在「归一词典」上
    assert kb._header.current() == "kb"                              # noqa: SLF001
    assert kb._header.tabs.buttons["kb"].isChecked()                 # noqa: SLF001
    assert not kb._header.tabs.buttons["normalize"].isChecked()      # noqa: SLF001


def test_clicking_the_record_library_on_kb_does_nothing() -> None:
    kb = _kb()
    got = _recorder(kb)
    kb._header.tabs.buttons["kb"].click()                            # noqa: SLF001
    assert got == []
    assert kb._header.tabs.buttons["kb"].isChecked(), "点亮着的那段把它点灭了"  # noqa: SLF001


# ---------------------------------------------------------------- dict 页上点

def test_clicking_the_record_library_on_dict_goes_to_kb() -> None:
    dct = _dict()
    dct._tabs.setCurrentIndex(dct._TAB_INDEX["skills"])              # noqa: SLF001
    got = _recorder(dct)
    dct._header.tabs.buttons["kb"].click()                           # noqa: SLF001
    assert got == [("kb", None)]
    assert dct._header.current() == "skills", "跳走之前高亮要放回本页摆着的页签"  # noqa: SLF001
    assert dct._tabs.currentIndex() == dct._TAB_INDEX["skills"]      # noqa: SLF001


def test_clicking_a_dict_segment_switches_the_tab_without_navigating() -> None:
    dct = _dict()
    got = _recorder(dct)
    dct._header.tabs.buttons["normalize"].click()                    # noqa: SLF001
    assert got == []
    assert dct._tabs.currentIndex() == dct._TAB_INDEX["normalize"]   # noqa: SLF001
    assert dct._header.current() == "normalize"                      # noqa: SLF001


def test_apply_params_focus_moves_the_highlight() -> None:
    dct = _dict()
    said = dct.apply_params({"focus": "skills"})
    assert dct._tabs.currentIndex() == dct._TAB_INDEX["skills"]      # noqa: SLF001
    assert dct._header.current() == "skills"                         # noqa: SLF001
    # 2026-09-30 起「AI 规矩」与公司知识同一个编辑器，打开时刷一遍并报条数（连不上库也当场说）
    assert said.startswith("已打开知识库的「AI 规矩」"), said
    # AI 的 focus_dict 最终也是切 _tabs：直接切一下，页头照样跟
    dct._tabs.setCurrentIndex(dct._TAB_INDEX["normalize"])           # noqa: SLF001
    assert dct._header.current() == "normalize"                      # noqa: SLF001


def test_the_tab_bar_is_hidden_but_the_tab_names_stay() -> None:
    dct = _dict()
    tabs = dct._tabs                                                 # noqa: SLF001
    assert tabs.tabBar().isHidden()
    assert tabs.documentMode()
    # 2026-09-26 起四个页签：前三个的 key 与名字一个没动，第四个是「公司知识」（pages）
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["话术库", "归一词典", "AI 规矩", "公司知识",
                                                             "我的记忆"]
    assert dct._TAB_ZH == {"remarks": "话术库", "normalize": "归一词典", "skills": "AI 规矩",  # noqa: SLF001
                           "pages": "公司知识", "memory": "我的记忆"}
    assert dct._TAB_INDEX == {"remarks": 0, "normalize": 1, "skills": 2, "pages": 3,  # noqa: SLF001
                              "memory": 4}


def test_a_keyword_without_a_tab_shows_the_tab_it_searched() -> None:
    """只带关键词不带页签：按话术库检索，就把话术库摆出来（原先检索跑在看不见的页签上）。"""
    dct = _dict()
    dct._tabs.setCurrentIndex(dct._TAB_INDEX["normalize"])           # noqa: SLF001
    said = dct.apply_params({"keyword": "充氩气"})
    assert dct._tabs.currentIndex() == dct._TAB_INDEX["remarks"]     # noqa: SLF001
    assert dct._header.current() == "remarks"                        # noqa: SLF001
    assert "话术库" in said


def test_no_tab_no_keyword_names_the_tab_on_screen() -> None:
    dct = _dict()
    dct._tabs.setCurrentIndex(dct._TAB_INDEX["normalize"])           # noqa: SLF001
    assert dct.apply_params({"别的": 1}) == "已打开知识库的「归一词典」。"


def test_an_unknown_tab_is_refused_in_plain_words() -> None:
    said = _dict().apply_params({"focus": "kb"})
    assert "没有「kb」" in said and "词典页" not in said
    assert "open_page kb" in said, "页头上摆着记录库：要说清它是另一页、怎么去"


# ---------------------------------------------------------------- 壳层

@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    w.close()


def test_the_shell_lights_knowledge_for_the_dict_page(win) -> None:
    win._go("dict", {"focus": "normalize"})                          # noqa: SLF001
    assert win.current_page_key() == "dict"
    assert win._sidebar.current() == "kb"                            # noqa: SLF001
    assert win._pages["dict"]._header.current() == "normalize"       # noqa: SLF001


def test_the_header_click_travels_through_the_shell(win) -> None:
    """页头发出去的跳转真的被壳层接住：kb 点「AI 规矩」→ 工作区换成词典页的那个页签，侧栏仍亮知识库。"""
    win._go("kb")                                                    # noqa: SLF001
    win._pages["kb"]._header.tabs.buttons["skills"].click()          # noqa: SLF001
    _app.processEvents()
    assert win.current_page_key() == "dict"
    assert win._pages["dict"]._header.current() == "skills"          # noqa: SLF001
    assert win._sidebar.current() == "kb"                            # noqa: SLF001
    win._pages["dict"]._header.tabs.buttons["kb"].click()            # noqa: SLF001
    _app.processEvents()
    assert win.current_page_key() == "kb"
    assert win._sidebar.current() == "kb"                            # noqa: SLF001


# ---------------------------------------------------------------- 分段页签本身

def test_set_current_moves_the_highlight_without_emitting() -> None:
    from ui.widgets.segmented_tabs import SegmentedTabs

    tabs = SegmentedTabs([("a", "甲"), ("b", "乙")])
    got: list = []
    tabs.picked.connect(got.append)
    tabs.set_current("b")
    assert got == [] and tabs.current() == "b"
    assert tabs.buttons["b"].isChecked() and not tabs.buttons["a"].isChecked()
    tabs.buttons["a"].click()
    assert got == ["a"] and tabs.current() == "a"
    tabs.buttons["a"].click()                     # 再点亮着的那段：不许把它点灭
    assert got == ["a", "a"] and tabs.buttons["a"].isChecked()
    tabs.set_current("没有这段")                    # 认不得的 key：一段都不亮，不猜
    assert tabs.current() == "" and not any(b.isChecked() for b in tabs.buttons.values())
    assert tabs.objectName() == "segmentedTabs"
    assert all(b.property("btnRole") is None for b in tabs.buttons.values()), \
        "分段页签不是五种按钮角色之一，样式归 #segmentedTabs 那一段管"


def test_the_header_is_plain_text() -> None:
    from activity.knowledge_header import KnowledgeHeader
    from tests.test_plain_text_ui import _offenders, _visible_texts

    header = KnowledgeHeader("kb", lambda _k: None)
    pairs = _visible_texts(header)
    assert {t for _w, t in pairs} >= set(FOUR) | {"知识库"}
    assert not _offenders(pairs), _offenders(pairs)


def test_the_segmented_style_uses_only_existing_tokens() -> None:
    from bll.widgets import theme

    src = (ROOT / "ui" / "styles" / "base.qss").read_text(encoding="utf-8")
    start = src.index("#segmentedTabs {")
    block = src[start:src.index("/*", start)] if "/*" in src[start:] else src[start:]
    assert "#segmentedTabs QPushButton:checked" in block
    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b(?![-\w])", block.replace("#segmentedTabs", "")), \
        "分段页签的样式里写了裸色值，要用 @{token}"
    tokens = set(re.findall(r"@\{([\w.]+)", block))
    assert tokens, "一个 token 都没用上"
    for key in tokens:
        assert key in theme.DARK and key in theme.LIGHT, f"@{{{key}}} 在深色或浅色主题里没有"
    from ui.styles.loader import load_base_stylesheet

    assert "#segmentedTabs QPushButton:checked" in load_base_stylesheet()   # 替换得出来、不抛


@pytest.mark.parametrize("make", [_kb, _dict], ids=["kb", "dict"])
def test_the_pages_still_fit_the_work_area(make) -> None:
    """页头多了一排四段：两页的最小宽度仍要塞得进工作区的下限，否则一开明言AI 三栏互压。"""
    from activity.main_window import _WORK_MIN_W
    from ui.styles.loader import load_app_stylesheet

    page = make()
    page.setStyleSheet(load_app_stylesheet())
    assert page.minimumSizeHint().width() <= _WORK_MIN_W, page.minimumSizeHint().width()


# ---------------------------------------------------------------- 删除确认换成 ConfirmDialog

def test_no_message_box_left_in_the_two_pages() -> None:
    for rel in ("activity/kb_activity.py", "activity/dict_activity.py"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "QMessageBox(" not in src and "apply_message_box_style" not in src, rel
        assert "ConfirmDialog(" in src, rel


def _seed_kb_entry(title: str) -> int:
    from bll.store import db

    conn = db.connect()
    try:
        conn.execute("INSERT INTO kb_entries(kind, title, body, action_json)"
                     " VALUES('note', ?, '正文', '')", (title,))
        conn.commit()
        return int(conn.execute("SELECT MAX(id) AS i FROM kb_entries").fetchone()["i"])
    finally:
        conn.close()


def _kb_titles() -> list[str]:
    from bll.store import db

    conn = db.connect()
    try:
        return [r["title"] for r in conn.execute("SELECT title FROM kb_entries")]
    finally:
        conn.close()


def _answer(accept: bool) -> None:
    def act() -> None:
        from ui.widgets.confirm_dialog import ConfirmDialog

        w = QApplication.activeModalWidget()
        if isinstance(w, ConfirmDialog):
            (w.accept if accept else w.reject)()
    QTimer.singleShot(50, act)


def test_kb_delete_asks_through_confirm_dialog_and_honours_the_answer() -> None:
    from ui.widgets.confirm_dialog import ConfirmDialog

    _seed_kb_entry("要删的")
    page = _kb()
    page.refresh()
    page._table.selectRow(0)                                         # noqa: SLF001

    page._exec_dialogs = False                                       # noqa: SLF001 - 只建不弹
    page._delete_selected()                                          # noqa: SLF001
    dlg = page._last_confirm                                         # noqa: SLF001
    assert isinstance(dlg, ConfirmDialog) and "删除选中的 1 条记录" in ps.body_text(dlg)
    assert "要删的" in _kb_titles(), "没人点「删除」就删了"

    page._exec_dialogs = True                                        # noqa: SLF001 - 真 exec
    page._table.selectRow(0)                                         # noqa: SLF001
    _answer(False)
    page._delete_selected()                                          # noqa: SLF001
    assert "要删的" in _kb_titles()
    page._table.selectRow(0)                                         # noqa: SLF001
    _answer(True)
    page._delete_selected()                                          # noqa: SLF001
    assert "要删的" not in _kb_titles()


def test_dict_deletes_ask_through_confirm_dialog() -> None:
    from ui.widgets.confirm_dialog import ConfirmDialog

    page = _dict()
    page._exec_dialogs = False                                       # noqa: SLF001
    page._selected_ids = lambda: [1, 2]                              # noqa: SLF001
    page._delete_selected()                                          # noqa: SLF001
    assert isinstance(page._last_confirm, ConfirmDialog)             # noqa: SLF001
    assert "删除选中的 2 条话术" in ps.body_text(page._last_confirm)  # noqa: SLF001

    from bll.knowledge.model import Page

    deleted: list = []
    rule = Page(slug="r7", title="规则七", body="b", kind="rule")
    rule.db_id = 7
    page._rules.selected = lambda: [rule]                            # noqa: SLF001
    page._rules.menu_delete = lambda rows: deleted.append(rows) or ""  # noqa: SLF001
    page._rules.delete_selected()                                    # noqa: SLF001
    assert "删除选中的 1 条 AI 规则" in ps.body_text(page._last_confirm)  # noqa: SLF001
    assert deleted == [], "没人点「删除」就删了"

    page._exec_dialogs = True                                        # noqa: SLF001 - 真 exec、点删除
    _answer(True)
    page._rules.delete_selected()                                    # noqa: SLF001
    assert deleted == [[{"id": 7}]]

    page._confirm_dialogs = False                                    # noqa: SLF001 - 测试开关：直接放行
    page._rules.delete_selected()                                    # noqa: SLF001
    assert len(deleted) == 2
