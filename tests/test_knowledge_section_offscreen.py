"""知识库的页头（2026-09-24 明言大脑电脑版改版 P5「并页」；2026-10-08 起只剩一页）。

侧栏上只有一项「知识库」。原先第一段「常用功能」（原记录库）是 kb 页，2026-10-08 整个删了：
知识库从此就是 dict 页，四段 = 它的四个页签；`kb` 这个 key 还在，打开它落到 dict 页。这里锁：

- 四段的顺序与名字，大字是「知识库」；点哪段都只切页签、不跳页；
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
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

#: 2026-09-26 起五段：第五段「公司知识」是 dict 页的第四个页签（公司知识层 bll/knowledge）
#: 2026-10-06 起六段：第六段「我的记忆」是 dict 页的第五个页签（activity/memory_panel.py）
# 2026-10-08：话术库撤了、记录库改叫常用功能、记忆改叫用户记忆
# 2026-10-08 下午：常用功能（kb 页）整个删了
# 2026-10-26：加「行业通识」（国标这类，排在公司知识后面）。名字 FOUR 留着，是段的名单
FOUR = ["归一词典", "AI 规矩", "公司知识", "行业通识", "用户记忆"]
#: 2026-12-11 页头多一段「原件」（知识库原件管理页签，只在电脑版）
SIX = FOUR + ["原件"]


def _dict():
    from activity.dict_activity import DictActivity

    return DictActivity()


def _recorder(page) -> list:
    got: list = []
    page.navigate.connect(lambda key, params: got.append((key, params)))
    return got


# ---------------------------------------------------------------- 同一个页头

def test_the_header_shows_the_four_segments_in_order() -> None:
    from activity.knowledge_header import KNOWLEDGE_SEGMENTS

    dct = _dict()
    tabs = dct._header.tabs                                          # noqa: SLF001
    assert tabs.labels() == SIX
    assert [b.text() for b in tabs.buttons.values()] == SIX, "按钮上的字与段名对不上"
    assert dct._header.title.text() == "知识库"                       # noqa: SLF001
    assert dct._header.title.property("class") == "pageTitle"       # noqa: SLF001
    assert [k for k, _ in KNOWLEDGE_SEGMENTS] == ["normalize", "skills", "pages", "industry", "memory"]
    # 段的 key 就是 dict 页的页签 key（focus_dict 用的那几个）；「原件」只在电脑版页头、网页版段名单里没有它
    assert set(k for k, _ in KNOWLEDGE_SEGMENTS) == set(dct._TAB_INDEX) - {"originals"}   # noqa: SLF001
    assert dct.page_title == "知识库"
    assert dct._header.current() == "normalize"                      # noqa: SLF001


def test_the_old_page_titles_are_gone_from_the_page_head() -> None:
    titles = [w.text() for w in _dict().findChildren(QLabel) if w.property("class") == "pageTitle"]
    assert titles == ["知识库"], titles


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
    # 2026-10-08：话术库撤了（remarks 不再是页签，AI 带老名字来落到 AI 规矩），记忆改叫用户记忆；
    # 2026-12-11：加「原件」（知识库原件的管理页签）
    assert [tabs.tabText(i) for i in range(tabs.count())] == SIX
    assert dct._TAB_ZH == {"normalize": "归一词典", "skills": "AI 规矩",  # noqa: SLF001
                           "pages": "公司知识", "industry": "行业通识", "memory": "用户记忆",
                           "originals": "原件"}
    assert dct._TAB_INDEX == {"normalize": 0, "skills": 1, "pages": 2, "industry": 3, "memory": 4,
                              "originals": 5}                        # noqa: SLF001
    said = dct.apply_params({"focus": "remarks"})
    assert dct._tabs.currentIndex() == dct._TAB_INDEX["skills"] and "话术库已经撤掉" in said  # noqa: SLF001


def test_a_keyword_without_a_tab_shows_the_tab_it_searched() -> None:
    """只带关键词不带页签：在归一词典里找，就把归一词典摆出来（原先检索跑在看不见的页签上；
    话术库 2026-10-08 撤了之前找的是话术库）。"""
    dct = _dict()
    dct._tabs.setCurrentIndex(dct._TAB_INDEX["skills"])              # noqa: SLF001
    said = dct.apply_params({"keyword": "充氩气"})
    assert dct._tabs.currentIndex() == dct._TAB_INDEX["normalize"]   # noqa: SLF001
    assert dct._header.current() == "normalize"                      # noqa: SLF001
    assert "归一词典" in said


def test_no_tab_no_keyword_names_the_tab_on_screen() -> None:
    dct = _dict()
    dct._tabs.setCurrentIndex(dct._TAB_INDEX["normalize"])           # noqa: SLF001
    assert dct.apply_params({"别的": 1}) == "已打开知识库的「归一词典」。"


def test_an_unknown_tab_is_refused_in_plain_words() -> None:
    said = _dict().apply_params({"focus": "kb"})
    assert "没有「kb」" in said and "词典页" not in said
    assert "open_page kb" not in said and "常用功能" not in said, "常用功能删了，别再指去它"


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


def test_kb_lands_on_the_knowledge_page(win) -> None:
    """常用功能（kb 页）删了，key 还在：侧栏点知识库、AI 的 open_page kb、单独开窗都落到 dict 页，侧栏亮知识库。"""
    from activity.ui_actions import resolve

    assert "kb" not in win._pages                                    # noqa: SLF001
    said = win._go("kb")                                             # noqa: SLF001
    assert win.current_page_key() == "dict" and "没有叫" not in said
    assert win._sidebar.current() == "kb"                            # noqa: SLF001
    win._pages["dict"]._header.tabs.buttons["skills"].click()        # noqa: SLF001
    _app.processEvents()
    assert win.current_page_key() == "dict"
    assert win._pages["dict"]._header.current() == "skills"          # noqa: SLF001
    page, params, why = resolve("open_page", {"page": "kb"})
    assert (page, params, why) == ("dict", {}, "")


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

    header = KnowledgeHeader("normalize", lambda _k: None)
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


@every_row("make", [_dict], ids=["dict"])
def test_the_pages_still_fit_the_work_area(make) -> None:
    """页头多了一排四段：这一页的最小宽度仍要塞得进工作区的下限，否则一开明言AI 三栏互压。"""
    from activity.main_window import _WORK_MIN_W
    from ui.styles.loader import load_app_stylesheet

    page = make()
    page.setStyleSheet(load_app_stylesheet())
    assert page.minimumSizeHint().width() <= _WORK_MIN_W, page.minimumSizeHint().width()


@every_row("focus", ["pages", "industry"])
def test_the_folder_split_fits_and_keeps_both_sides(focus) -> None:
    """公司知识 / 行业通识（2026-11-08）：列表换成左边文件夹树、右边标签下拉 + 表的横向分栏——两排工具栏不动，这一页照样
    塞得进工作区下限；左栏最窄 `T.px(120)`、开头 180，两边都拖不没（树上名字再长的那几种量在 test_kb_classify_offscreen）。"""
    from activity.knowledge_classify_pane import LEFT_MIN_PX
    from activity.main_window import _WORK_MIN_W
    from bll.widgets.theme import T
    from ui.styles.loader import load_app_stylesheet

    page = _dict()
    page.apply_params({"focus": focus})
    page.setStyleSheet(load_app_stylesheet())
    panel = page._pages if focus == "pages" else page._industry          # noqa: SLF001
    split = panel.classify_pane.split
    assert not split.childrenCollapsible()
    assert split.widget(0).minimumWidth() == T.px(LEFT_MIN_PX)
    assert split.widget(1).isAncestorOf(panel.table)
    assert page.minimumSizeHint().width() <= _WORK_MIN_W, page.minimumSizeHint().width()
    assert page._rules.classify_pane is None                              # noqa: SLF001 - AI 规矩不分栏


# ---------------------------------------------------------------- 删除确认换成 ConfirmDialog

def test_no_message_box_left_in_the_two_pages() -> None:
    for rel in ("activity/dict_activity.py",):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert "QMessageBox(" not in src and "apply_message_box_style" not in src, rel
        assert "ConfirmDialog(" in src, rel


def _answer(accept: bool) -> None:
    def act() -> None:
        from ui.widgets.confirm_dialog import ConfirmDialog

        w = QApplication.activeModalWidget()
        if isinstance(w, ConfirmDialog):
            (w.accept if accept else w.reject)()
    QTimer.singleShot(50, act)


def test_dict_deletes_ask_through_confirm_dialog() -> None:

    page = _dict()
    page._exec_dialogs = False                                       # noqa: SLF001

    from bll.knowledge.model import Page

    deleted: list = []
    rule = Page(slug="r7", title="规则七", body="b", kind="rule")
    rule.db_id, rule.id = 7, "rule:7"                                # 规则中心的编号（2026-10-09）
    page._rules.selected = lambda: [rule]                            # noqa: SLF001
    page._rules.menu_delete = lambda rows: deleted.append(rows) or ""  # noqa: SLF001
    page._rules.delete_selected()                                    # noqa: SLF001
    assert "删除选中的 1 条 AI 规则" in ps.body_text(page._last_confirm)  # noqa: SLF001
    assert deleted == [], "没人点「删除」就删了"

    page._exec_dialogs = True                                        # noqa: SLF001 - 真 exec、点删除
    _answer(True)
    page._rules.delete_selected()                                    # noqa: SLF001
    assert deleted == [[{"id": "rule:7"}]]

    page._confirm_dialogs = False                                    # noqa: SLF001 - 测试开关：直接放行
    page._rules.delete_selected()                                    # noqa: SLF001
    assert len(deleted) == 2
