# -*- coding: utf-8 -*-
"""侧栏「权限管理」页（2026-11-01，`activity/access_activity.py`、`bll/auth/access_admin.py`）。

由来：用户「给工厂的管理员做一个权限管理系统……每一个人能看到和多少人相关的云文件夹。管理系统需要在侧边栏上作为单独一个
功能出现」「能否看到公司知识库和 ai 规则也是需要做权限管理的」；拍板「全部权限一页管」。

锁：
- 侧栏那一项只给用公司账号登录的管理员摆；别人进来照实说一句、一次请求都不发、一行库都不读；
- 人员：名单、能看到的文件夹那一格、六个开关；勾 / 改范围只改手上那一份，「保存」只发改过的那几格、那几个人；
  管理员那几行不给改；没存成逐个说；列名单在后台线程上跑；
- 能选的人 = 账号 ∪ 更改记录里出现过、对不上账号的姓名（对得上的并进账号）；
- 文件夹：自动认出的与指定的两列、筛「认不出和谁相关的」、多选几个一次指定（写进公司库 form_drafts、记一笔更改记录）；
- 设置页不再有「维护权限」那一块，有范围的人「账号」一组多一行「能看到的文件夹」。
零联网：账号服务那两次请求打桩；库是临时 SQLite。
"""

from __future__ import annotations

import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import access_admin, caps, limits  # noqa: E402
from bll.auth.access_admin import Member  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from tests import probes_pages  # noqa: E402

_app = QApplication.instance() or QApplication([])

ADMIN = Identity("boss", "admin", "cloud", "jxqc", caps=())
SALES = Identity("sales", "basic", "cloud", "jxqc", caps=())


def _members():
    return [
        Member("boss", "老板", "管理", True, caps.CAPS, (), None),
        Member("ops", "营运甲", "高级", False, ("kb.edit",), (), None),
        Member("sales", "销售乙", "普通", False, (), (limits.KB_HIDDEN,), ("n:外协丙",)),
    ]


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr(limits, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    return use


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    path = str(tmp_path / "access.db")
    conn = db_mod.connect(path)
    for no, actor in (("JX1", "ops@机器"), ("JX2", "销售乙（sales）-erp-extension"), ("JX3", "外协丙-erp-extension"),
                      ("JX4", "ERP 助手插件")):
        oid = conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES(?,?,?)",
                           (no, "甲客户", f"项目{no}")).lastrowid
        conn.execute("INSERT INTO change_log(actor, action, entity_kind, order_id) VALUES(?,?,?,?)",
                     (actor, "import_file", "file", oid))
    conn.commit()
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    return path


@pytest.fixture
def server(monkeypatch):
    """打桩的账号服务：记下每一次「保存」发了什么。"""
    state = {"members": _members(), "sent": [], "calls": 0, "fail": set()}

    def list_members(**_kw):
        state["calls"] += 1
        from dataclasses import replace

        return [replace(m) for m in state["members"]], ""

    def assign(username, **diff):
        if username in state["fail"]:
            return False, f"{username}：这家公司里没有这个账号"
        state["sent"].append((username, {k: v for k, v in diff.items() if k in ("caps", "limits", "scope")}))
        return True, ""

    monkeypatch.setattr(access_admin, "list_members", list_members)
    monkeypatch.setattr(access_admin, "assign", assign)
    return state


def _page():
    from activity.access_activity import AccessActivity

    page = AccessActivity()
    page._exec_dialogs = False                 # noqa: SLF001
    return page


def _cells(table, row):
    return [table.item(row, c).text() if table.item(row, c) else "" for c in range(table.columnCount())]


# ---------------------------------------------------------------- 只给管理员

def test_not_an_admin_sees_one_fact_and_nothing_is_fetched(as_user, temp_db, server):
    as_user(SALES)
    page = _page()
    page.on_enter()
    assert page._state.text() == "这个账号不是本厂管理员。"     # noqa: SLF001
    assert server["calls"] == 0 and page._people_table.rowCount() == 0     # noqa: SLF001
    assert page._folder_table.rowCount() == 0                  # noqa: SLF001
    assert not page._save_btn.isEnabled()                      # noqa: SLF001


def test_the_sidebar_item_is_for_admins_only():
    from activity.nav_map import ADMIN_KEYS, SIDEBAR_KEYS, label_of, owner_of
    from ui.widgets.sidebar import Sidebar

    assert ADMIN_KEYS == ("access",) and "access" not in SIDEBAR_KEYS
    assert owner_of("access") == "access" and label_of("access") == "权限管理"
    bar = Sidebar()
    btn = bar.buttons["access"]
    assert btn.isHidden(), "缺省藏着"
    bar.set_item_visible("access", True)
    assert not btn.isHidden()
    bar.set_current("access")
    assert btn.isChecked()
    bar.set_item_visible("access", False)
    assert btn.isHidden()
    bar.set_item_visible("home", False)
    assert not bar.buttons["home"].isHidden(), "只认只给管理员的那几项"


# ---------------------------------------------------------------- 人员

def test_members_people_and_scope_text(as_user, temp_db, server):
    as_user(ADMIN)
    page = _page()
    page.on_enter()
    t = page._people_table                                      # noqa: SLF001
    assert t.rowCount() == 3
    assert _cells(t, 0)[:4] == ["boss", "老板", "管理", "全部"]
    assert _cells(t, 2)[:4] == ["sales", "销售乙", "普通", "自己 + 外协丙"]
    # 销售乙看不到公司知识库：那一格不勾；营运甲有「维护知识库」
    from activity.access_activity import TOGGLE_COL0

    assert t.item(2, TOGGLE_COL0).checkState() == Qt.CheckState.Unchecked
    assert t.item(1, TOGGLE_COL0 + 3).checkState() == Qt.CheckState.Checked
    assert not (t.item(0, TOGGLE_COL0).flags() & Qt.ItemFlag.ItemIsUserCheckable), "管理员不给改"
    # 能选的人：三个账号 + 更改记录里只按姓名记过的「外协丙」（「销售乙」对得上账号，并进去了）
    assert [p.label for p in page._people] == ["老板", "营运甲", "销售乙", "外协丙"]   # noqa: SLF001
    assert "共 3 人" in page._people_hint.text()                # noqa: SLF001


def test_ticks_and_scope_save_only_the_changed(as_user, temp_db, server):
    from activity.access_activity import TOGGLE_COL0

    as_user(ADMIN)
    page = _page()
    page.on_enter()
    assert page.save_people() == "没有改动。"
    t = page._people_table                                      # noqa: SLF001
    t.item(1, TOGGLE_COL0 + 1).setCheckState(Qt.CheckState.Unchecked)    # 营运甲：看不到 AI 规则
    t.item(1, TOGGLE_COL0 + 2).setCheckState(Qt.CheckState.Checked)      # 营运甲：只看收集完全
    t.selectRow(1)
    page.edit_scope()
    dlg = page._last_dialog                                     # noqa: SLF001
    assert "u:ops" not in dlg.values()[1], "自己恒在、不存"
    probes_pages.picker_set_all(dlg, False)
    probes_pages.picker_check(dlg, "u:sales", True)
    assert page.apply_scope_dialog(1, dlg) == "自己 + 销售乙"
    said = page.save_people()
    assert server["sent"] == [("ops", {"limits": ["orders.confirmed_only", "rules.hidden"], "scope": ["u:sales"]})]
    assert said.startswith("已保存 1 人")
    # 管理员那一行改不了
    t.selectRow(0)
    assert page.edit_scope() == "管理员恒看全部文件夹。"


def test_a_failed_save_is_said_per_person(as_user, temp_db, server):
    from activity.access_activity import TOGGLE_COL0

    as_user(ADMIN)
    server["fail"].add("sales")
    page = _page()
    page.on_enter()
    page._people_table.item(2, TOGGLE_COL0).setCheckState(Qt.CheckState.Checked)   # noqa: SLF001
    said = page.save_people()
    assert "已保存 0 人" in said and "sales：这家公司里没有这个账号" in said


def test_changes_compares_by_field():
    before = _members()
    after = _members()
    after[2].scope = None
    after[1].caps = ()
    got = dict(access_admin.changes(before, after))
    assert got == {"sales": {"scope": None}, "ops": {"caps": []}}


# ---------------------------------------------------------------- 文件夹

def test_folders_show_both_halves_and_assign_writes_the_db(as_user, temp_db, server):
    from bll.store import db, folder_people

    as_user(ADMIN)
    page = _page()
    page.on_enter()
    t = page._folder_table                                      # noqa: SLF001
    rows = {_cells(t, i)[0]: _cells(t, i) for i in range(t.rowCount())}
    assert rows["JX1"][3] == "营运甲" and rows["JX2"][3] == "销售乙" and rows["JX3"][3] == "外协丙"
    assert rows["JX4"][3] == "" and rows["JX4"][4] == ""
    assert "1 个认不出" in page._folder_hint.text()            # noqa: SLF001
    page._folder_filter.setCurrentIndex(1)                     # noqa: SLF001
    assert t.rowCount() == 1 and _cells(t, 0)[0] == "JX4"
    t.selectRow(0)
    page.assign_people()
    dlg = page._last_dialog                                     # noqa: SLF001
    probes_pages.picker_check(dlg, "n:外协丙", True)
    probes_pages.picker_check(dlg, "u:ops", True)
    said = page.apply_assign_dialog(page._selected_folders(), dlg)   # noqa: SLF001
    assert said == "已改 1 个文件夹的相关的人。"
    assert t.rowCount() == 0, "指定过就不再是认不出的"
    conn = db.connect()
    try:
        oid = conn.execute("SELECT id FROM orders WHERE order_no = 'JX4'").fetchone()[0]
        assert folder_people.manual_people(conn, [oid]) == {oid: ["u:ops", "n:外协丙"]}
        log = conn.execute("SELECT field, new_value FROM change_log WHERE order_id = ? ORDER BY id DESC LIMIT 1",
                           (oid,)).fetchone()
        assert (log[0], log[1]) == ("相关的人", "营运甲、外协丙")
    finally:
        conn.close()


# ---------------------------------------------------------------- 线程

def test_members_are_listed_off_the_gui_thread(monkeypatch, as_user, temp_db):
    from activity import brain_tasks, upload_tasks

    monkeypatch.setattr(upload_tasks, "SYNC", False)
    ran_on: list = []

    def members(**_kw):
        ran_on.append(threading.current_thread() is threading.main_thread())
        return _members(), ""

    monkeypatch.setattr(access_admin, "list_members", members)
    as_user(ADMIN)
    page = _page()
    page._load_members()                                        # noqa: SLF001
    assert not page._save_btn.isEnabled()                       # noqa: SLF001
    assert brain_tasks.wait_all(5000)
    for _ in range(5):
        _app.processEvents()
        loop = QEventLoop()
        QTimer.singleShot(20, loop.quit)
        loop.exec()
    assert ran_on == [False]
    assert page._people_table.rowCount() == 3                  # noqa: SLF001


# ---------------------------------------------------------------- 设置页

def test_settings_shows_the_own_scope_and_no_assign_box(as_user):
    from activity.settings_activity import SettingsActivity
    from PySide6.QtWidgets import QLabel

    as_user(Identity("sales", "basic", "cloud", "jxqc", caps=(), scope=("u:sales=销售乙", "u:ops=营运甲")))
    page = SettingsActivity()
    page._refresh_account()                                     # noqa: SLF001
    grid = page._account_grid                                   # noqa: SLF001
    rows = {}
    for r in range(grid.rowCount()):
        a, b = grid.itemAtPosition(r, 0), grid.itemAtPosition(r, 1)
        if a and b and isinstance(a.widget(), QLabel):
            rows[a.widget().text()] = b.widget().text() if hasattr(b.widget(), "text") else ""
    assert rows.get("能看到的文件夹") == "和自己、营运甲相关的"
    assert not hasattr(page, "_caps_box")
