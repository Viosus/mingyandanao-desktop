"""词典页：公司库连不上（没登录）时不许「点了没反应」，要把原因写在本页签的提示条上。

2026-09-15 起公司库要登录才连（`db.company_db_login_gate`，388d6f8）。这一页原先有 8 处
`conn = db.connect()` 没包 try——在此之前它只在磁盘坏掉时才抛，没人撞上；现在点
「确认 / 删除 / 添加 / 刷新」会直接在 Qt 槽里抛 DbUnavailable，表现就是「点了没反应」
（只在 stderr 留个栈，CLAUDE.md Win7 那条）。0.6.7 / 0.6.8 已带闸门发到真机，这是正在发生的事。

三个页签各验一处：话术库（确认选中）、AI 规矩（右键删除）、归一词典（刷新 / 添加）。
判据两条：① 不抛；② 提示条上是 DbUnavailable 的中文原文，不是别的话。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from PySide6.QtWidgets import QApplication  # noqa: E402

REASON = "这台机器还没登录过公司账号。公司数据库要登录之后才能连。"


@pytest.fixture
def page(monkeypatch):
    from activity.dict_activity import DictActivity
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    _app = QApplication.instance() or QApplication([])
    p = DictActivity()
    p._exec_dialogs = False            # noqa: SLF001

    def refuse():
        raise DbUnavailable(REASON)

    monkeypatch.setattr(db, "connect", refuse)
    return p


def test_dict_tab_refresh_says_why(page) -> None:
    page.refresh_dict()                                        # 原先这里直接抛
    assert REASON in page._d_hint.text()                       # noqa: SLF001


def test_dict_tab_add_says_why(page) -> None:
    page._d_variant.setText("歇甲城")                           # noqa: SLF001
    page._d_standard.setText("昌平区北七家镇歇甲庄村")           # noqa: SLF001
    page._add_dict_entry()                                     # noqa: SLF001
    assert REASON in page._d_hint.text()                       # noqa: SLF001


def test_remarks_tab_confirm_says_why(page, monkeypatch) -> None:
    monkeypatch.setattr(page, "_selected_ids", lambda: [1, 2])
    page._confirm_selected()                                   # noqa: SLF001
    assert REASON in page._r_hint.text()                       # noqa: SLF001


def test_skills_tab_menu_delete_returns_why(page) -> None:
    said = page._menu_delete_skills([{"id": 5}])               # noqa: SLF001
    assert REASON in said
    assert REASON in page._s_hint.text()                       # noqa: SLF001


def test_no_bare_connect_left_in_dict_page() -> None:
    """锁住形态：这一页不许再出现没包 try 的 `conn = db.connect()`。"""
    import re

    src = (ROOT / "activity" / "dict_activity.py").read_text(encoding="utf-8")
    lines = src.splitlines()
    bare = []
    for i, line in enumerate(lines):
        if re.match(r"^\s*conn = db\.connect\(\)\s*$", line):
            # 往上找 3 行内有没有 try:
            window = "\n".join(lines[max(0, i - 3):i])
            if "try:" not in window:
                bare.append(i + 1)
    assert bare == [], f"这些行的 db.connect() 没包 try：{bare}"
