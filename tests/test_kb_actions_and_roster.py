"""页面名册不许分叉 + 快速跳转列表纯文字（原「常用功能的写入口与出口」，2026-10-08 常用功能整个删了）。

本文件原名 `test_index_panel.py`；索引栏 2026-09-24 退休，常用功能（知识库里 kind='action' 的条目）2026-10-08 删了
（用户：「常用功能这个库直接删掉，用户的操作习惯可以 ai 总结直接存进个人记忆」）——原先锁「kb 页给条目绑页面、
kb_add 能绑、Ctrl+K 里选中就跳 / 交给 AI」的那几条随之删掉。

本文件仍锁两件事：
1. 快速跳转列表上的字守纯文字铁律（`test_plain_text_ui` 扫不到 QListWidgetItem）；
2. 页面名册不许分叉：UI 侧 `KNOWN_PAGES` / `PAGE_TITLES`、侧栏 `nav_map`、主窗口 `_pages`
   （`kb` 页没了，但 key 还在名册里：打开它落到知识库那一页 dict）。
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

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.store import db  # noqa: E402
from tests import probes_shell as ps  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def win():
    from activity.main_window import MainWindow

    w = MainWindow()
    w.resize(1440, 900)
    w.show()
    _app.processEvents()
    yield w
    w.close()


# ---------------------------------------------------------------- 快速跳转列表

def test_switcher_list_is_plain_text(tmp_path) -> None:
    """快速跳转列表纯文字（铁律 5）。

    接替「索引树节点纯文字」：`test_plain_text_ui` 扫不到 QTreeWidgetItem，同样扫不到 QListWidgetItem，
    这里补。判据取 `test_plain_text_ui` 那一份，不另写。
    """
    from activity.main_window import _SWITCHER_PAGES
    from bll.search.quick import search_local
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _pictograph_in
    from ui.widgets.quick_switcher import QuickSwitcher

    conn = db.connect(str(tmp_path / "erpf.db"))
    try:
        conn.execute("INSERT INTO orders(contract_no, customer) VALUES('HT-1','山东冠鲁')")
        for i, cust in enumerate(("山东冠鲁", "山东冠鲁", "北京孙建峰")):
            conn.execute("INSERT INTO task_sheets(task_no, customer) VALUES(?,?)",
                         (f"JX{i}", cust))
        conn.commit()
        found, problems = search_local(conn, "冠鲁")
    finally:
        conn.close()

    dlg = QuickSwitcher(pages=_SWITCHER_PAGES, run_search=False)
    ps.set_results(dlg, found, problems)
    texts = dlg.all_texts()
    assert any("山东冠鲁" in t for t in texts), texts
    for text in texts:
        assert not _pictograph_in(text), f"列表条目带图形记号: {text!r}"
        for marker in _MARKDOWN_MARKERS:
            assert marker not in text, f"列表条目里有 Markdown 记号 {marker!r}: {text!r}"
    dlg.deleteLater()


# ---------------------------------------------------------------- 名册

def test_action_page_rosters_stay_in_sync() -> None:
    """页面名册不许分叉（bll 侧的 `_ACTION_PAGES` 2026-10-08 随 kb_add 删了）。

    2026-09-24 改版起要对齐：`PAGE_TITLES`（回灌给模型的中文页名，`ui_actions` 写着
    「每加一个要在同一次提交里同步」），以及侧栏 `nav_map`——AI 能打开的每一页，
    侧栏都得认得它归哪一项（在侧栏上、收进别处、或是过路页），否则开了一页侧栏一项都不亮。
    """
    from activity.nav_map import FOLDED_OWNER, SIDEBAR_KEYS, TRANSIENT
    from activity.ui_actions import KNOWN_PAGES, PAGE_TITLES

    assert set(PAGE_TITLES) == set(KNOWN_PAGES), "PAGE_TITLES 与 KNOWN_PAGES 分叉了"
    covered = set(SIDEBAR_KEYS) | set(FOLDED_OWNER) | set(TRANSIENT)
    missing = sorted(set(KNOWN_PAGES) - covered)
    assert not missing, f"侧栏 nav_map 不认得这几页：{missing}"


def test_every_known_page_exists_in_the_window(win) -> None:
    """AI 能打开的每一页，主窗口里都真有、或者改道到一页真有的——否则 open_page 只会回「没有叫 xxx 的页面」。
    kb（常用功能）2026-10-08 删了，key 还在：打开它落到知识库那一页 dict。"""
    from activity.ui_actions import KNOWN_PAGES, open_page_target

    missing = sorted(k for k in KNOWN_PAGES
                     if k not in win._pages and open_page_target(k)[0] not in win._pages)   # noqa: SLF001
    assert not missing, f"KNOWN_PAGES 里有、窗口里没有：{missing}"
    assert "kb" not in win._pages                                   # noqa: SLF001
    said = win._go("kb")                                            # noqa: SLF001
    assert win.current_page_key() == "dict" and "没有叫" not in said
