# -*- coding: utf-8 -*-
"""维护权限的界面（2026-09-29）：知识库各页签按权限置灰、记录库与归一词典的待确认一档、设置页「维护权限」。

- 没权限的按钮灰着、不写原因（铁律 12）；有了就亮；
- 记录库、归一词典列出状态，「确认选中」把待确认的提议转正；
- 设置页：人人看得到自己有哪几项（分配权限那一块 2026-11-01 挪去侧栏「权限管理」，测在
  `tests/test_access_page_offscreen.py`）。
零联网：账号服务那两次请求打桩。库是临时 SQLite。
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _who(*granted, membership="basic", via="cloud"):
    return Identity("sales" if membership != "admin" else "boss", membership, via, "jxqc", caps=tuple(granted))


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    path = str(tmp_path / "caps_ui.db")
    db_mod.connect(path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    return path


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)
    return use


# ---------------------------------------------------------------- 词典页

def test_dict_page_buttons_follow_caps(temp_db, as_user):
    from activity.dict_activity import DictActivity

    as_user(_who())
    page = DictActivity()
    page.refresh_dict()
    # 「AI 规矩」「公司知识」两个页签 2026-09-30 起是同一个面板的两个实例（_rules / _pages）
    off = [getattr(page, n) for n in ("_d_confirm_btn", "_d_delete_btn")]      # 话术库那两颗 2026-10-08 随页签撤了
    off += [getattr(panel, n) for panel in (page._rules, page._pages)          # noqa: SLF001
            for n in ("confirm_btn", "hide_btn", "delete_btn")]
    off.append(page._pages.import_btn)                                          # noqa: SLF001
    assert not any(b.isEnabled() for b in off)
    # 「AI 规矩」页签的「从文件导入」人人可点（2026-10-04）。2026-10-05 旧转换规则那一支删了（D14），按键照旧
    # 人人可点：导进「我自己」不用权限，往公司共享里导 .erpfkb.md 的权限闸在 bll
    assert page._rules.import_btn.isEnabled()                                   # noqa: SLF001
    as_user(_who("kb.edit", "rules.edit", "kb.review"))
    page.refresh_dict()
    assert all(b.isEnabled() for b in off)
    # 规矩要「维护 AI 规则」、公司知识要「维护知识库」：各给一项，只亮各自那一边
    as_user(_who("rules.edit"))
    page.refresh_dict()
    assert page._rules.delete_btn.isEnabled() and not page._pages.delete_btn.isEnabled()  # noqa: SLF001
    as_user(_who("kb.edit"))
    page.refresh_dict()
    assert page._pages.delete_btn.isEnabled() and not page._rules.delete_btn.isEnabled()  # noqa: SLF001


def test_normalize_proposal_shows_as_pending_and_can_be_confirmed(temp_db, as_user):
    from activity.dict_activity import DictActivity

    as_user(_who())
    page = DictActivity()
    page._d_variant.setText("精磨")          # noqa: SLF001
    page._d_standard.setText("精磨边")       # noqa: SLF001
    page._add_dict_entry()                   # noqa: SLF001
    assert "待确认的提议" in page._d_hint.text()   # noqa: SLF001
    assert page._d_table.item(0, 4).text() == "待确认"   # noqa: SLF001
    as_user(_who("kb.review"))
    page.refresh_dict()
    page._d_table.selectRow(0)               # noqa: SLF001
    page._confirm_dict_selected()            # noqa: SLF001
    assert page._d_table.item(0, 4).text() == "生效"     # noqa: SLF001


# 记录库页（常用功能）那一条 2026-10-08 随 kb 页删了。


# ---------------------------------------------------------------- 设置页

def _rows_of(page) -> dict:
    from PySide6.QtWidgets import QLabel

    grid = page._account_grid                # noqa: SLF001
    out = {}
    for r in range(grid.rowCount()):
        a, b = grid.itemAtPosition(r, 0), grid.itemAtPosition(r, 1)
        if a and b and isinstance(a.widget(), QLabel):
            wb = b.widget()
            out[a.widget().text()] = wb.text() if hasattr(wb, "text") else ""
    return out


def test_everyone_sees_their_own_caps_and_settings_no_longer_assigns(as_user):
    from activity.settings_activity import SettingsActivity

    as_user(_who("kb.edit"))
    page = SettingsActivity()
    page._refresh_account()                  # noqa: SLF001
    assert _rows_of(page).get("维护权限") == "维护知识库"
    as_user(_who())
    page._refresh_account()                  # noqa: SLF001
    assert _rows_of(page).get("维护权限") == "只能提议"
    as_user(_who(membership="admin"))
    page._refresh_account()                  # noqa: SLF001
    assert not hasattr(page, "_caps_box"), "分配权限那一块挪去侧栏「权限管理」了（2026-11-01）"
