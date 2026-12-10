# -*- coding: utf-8 -*-
"""侧栏「权限管理」页（2026-11-01，`activity/access_activity.py`、`bll/auth/access_admin.py`）。

由来：用户「给工厂的管理员做一个权限管理系统……每一个人能看到和多少人相关的云文件夹。管理系统需要在侧边栏上作为单独一个
功能出现」「能否看到公司知识库和 ai 规则也是需要做权限管理的」；拍板「全部权限一页管」。
2026-11-02 多了「岗位」：「管理员需要能管理人员名单，在名单中可以管理每一个用户的岗位和权限，管理人员可以创建和删除岗位，
然后单独管理每一个岗位用到的的权限……每一个功能下面的子功能的使用也要能管理。」

锁：
- 侧栏那一项只给用公司账号登录的管理员摆；别人进来照实说一句、一次请求都不发、一行库都不读；
- 人员：名单、岗位那一格（下拉）、能看到的文件夹那一格、几个开关（按 `switch_columns` 数，不写死）；勾 / 改范围 / 换岗位只改
  手上那一份，「保存」只发改过的那几格、那几个人；管理员那几行不给改；没存成逐个说；列名单在后台线程上跑；
  岗位名单读不出时那一格只摆名字、不给改，原因写在页头下面那一行，别的格照旧能看能存；
- 能选的人 = 账号 ∪ 更改记录里出现过、对不上账号的姓名（对得上的并进账号）；
- 岗位：三列的表；功能树勾父项 = 整页、去父项子项跟着去、「设置」的父项灰着勾着；存一个改过的岗位只发改过的几格；
  新建走 `create_role`；删除先问再发、账号服务拒绝的原因上屏、上面还有人的不发；存成了人员那一段的下拉跟着换；
- 文件夹：自动认出的与指定的两列、筛「认不出和谁相关的」、多选几个一次指定（写进公司库 form_drafts、记一笔更改记录）；
- 设置页不再有「维护权限」那一块，有范围的人「账号」一组多一行「能看到的文件夹」。
零联网：账号服务那几次请求打桩；库是临时 SQLite。
"""

from __future__ import annotations

import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import access_admin, caps, limits  # noqa: E402
from bll.auth.access_admin import Member, Role  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from tests import probes_pages  # noqa: E402

_app = QApplication.instance() or QApplication([])

ADMIN = Identity("boss", "admin", "cloud", "jxqc", caps=())
SALES = Identity("sales", "basic", "cloud", "jxqc", caps=())
SWITCHES = len(access_admin.switch_columns())      # 人员表后面那几格勾选框（随 CAPS 变，不写死）


def _members():
    return [
        Member("boss", "老板", "管理", True, caps.CAPS, (), None),
        Member("ops", "营运甲", "高级", False, ("kb.edit",), (), None, role=(1, "营运")),
        Member("sales", "销售乙", "普通", False, (), (limits.KB_HIDDEN,), ("n:外协丙",)),
    ]


def _roles():
    return [
        Role(1, "营运", ("*",), members=("ops",), builtin=True),
        Role(2, "销售", ("*",), builtin=True),
        Role(3, "外协人员", ("orders.*",), builtin=True, outsourcer=True),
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
    """打桩的账号服务：记下每一次「保存」发了什么；岗位那几条也在（`roles_fail` 里的调法整个拒绝）。"""
    state = {"members": _members(), "roles": _roles(), "sent": [], "calls": 0, "fail": set(),
             "role_calls": [], "roles_fail": {}, "next_id": 10}

    def list_members(**_kw):
        state["calls"] += 1
        from dataclasses import replace

        return [replace(m) for m in state["members"]], ""

    def assign(username, **diff):
        if username in state["fail"]:
            return False, f"{username}：这家公司里没有这个账号"
        state["sent"].append((username, {k: v for k, v in diff.items() if k in ("caps", "limits", "scope", "role")}))
        if "role" in diff:                      # 账号服务记下岗位：下一次列名单就是这个
            names = {r.id: r.name for r in state["roles"]}
            for m in state["members"]:
                if m.username == username:
                    m.role = None if diff["role"] is None else (int(diff["role"]), names.get(diff["role"], ""))
        return True, ""

    def list_roles(**_kw):
        if "list" in state["roles_fail"]:
            return None, state["roles_fail"]["list"]
        from dataclasses import replace

        return [replace(r) for r in state["roles"]], ""

    def create_role(name, features, *, outsourcer=False, **_kw):
        state["role_calls"].append(("create", name, list(features), outsourcer))
        if "create" in state["roles_fail"]:
            return None, state["roles_fail"]["create"]
        role = Role(state["next_id"], name, tuple(features), outsourcer=outsourcer)
        state["next_id"] += 1
        state["roles"].append(role)
        return role, ""

    def update_role(role_id, **kw):
        fields = {k: v for k, v in kw.items() if k in ("name", "features", "outsourcer")}
        state["role_calls"].append(("update", role_id, fields))
        if "update" in state["roles_fail"]:
            return None, state["roles_fail"]["update"]
        from dataclasses import replace

        for i, r in enumerate(state["roles"]):
            if r.id == role_id:
                new = replace(r, **{k: (tuple(v) if k == "features" else v) for k, v in fields.items()})
                state["roles"][i] = new
                return new, ""
        return None, "没有这个岗位"

    def delete_role(role_id, **_kw):
        state["role_calls"].append(("delete", role_id))
        if "delete" in state["roles_fail"]:
            return False, state["roles_fail"]["delete"]
        state["roles"] = [r for r in state["roles"] if r.id != role_id]
        return True, ""

    monkeypatch.setattr(access_admin, "list_members", list_members)
    monkeypatch.setattr(access_admin, "assign", assign)
    monkeypatch.setattr(access_admin, "list_roles", list_roles)
    monkeypatch.setattr(access_admin, "create_role", create_role)
    monkeypatch.setattr(access_admin, "update_role", update_role)
    monkeypatch.setattr(access_admin, "delete_role", delete_role)
    return state


def _page():
    from activity.access_activity import AccessActivity

    page = AccessActivity()
    page._exec_dialogs = False                 # noqa: SLF001
    return page


def _cells(table, row):
    return [table.item(row, c).text() if table.item(row, c) else "" for c in range(table.columnCount())]


def _tree_item(page, key):
    """功能树里记着这个键的那一格。"""
    tree = page._role_tree                                      # noqa: SLF001
    for i in range(tree.topLevelItemCount()):
        top = tree.topLevelItem(i)
        if top.data(0, Qt.ItemDataRole.UserRole) == key:
            return top
        for k in range(top.childCount()):
            if top.child(k).data(0, Qt.ItemDataRole.UserRole) == key:
                return top.child(k)
    raise AssertionError(f"功能树里没有「{key}」")


# ---------------------------------------------------------------- 只给管理员

def test_not_an_admin_sees_one_fact_and_nothing_is_fetched(as_user, temp_db, server):
    as_user(SALES)
    page = _page()
    page.on_enter()
    assert page._state.text() == "这个账号不是本厂管理员。"     # noqa: SLF001
    assert server["calls"] == 0 and page._people_table.rowCount() == 0     # noqa: SLF001
    assert page._folder_table.rowCount() == 0                  # noqa: SLF001
    assert page._role_table.rowCount() == 0 and server["role_calls"] == []   # noqa: SLF001
    assert not page._save_btn.isEnabled()                      # noqa: SLF001
    assert not page._role_new_btn.isEnabled()                  # noqa: SLF001


def test_the_sidebar_item_is_for_admins_only():
    from activity.nav_map import ADMIN_KEYS, SIDEBAR_KEYS, label_of, owner_of
    from ui.widgets.sidebar import Sidebar

    assert ADMIN_KEYS == ("outsource", "access") and "access" not in SIDEBAR_KEYS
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
    # 2026-11-02 按岗位管功能起任何一项都能藏 / 摆（`bll/auth/features`，壳层 `_sync_feature_items`）；整组藏了小标题跟着藏
    bar.set_item_visible("home", False)
    assert bar.buttons["home"].isHidden()
    bar.set_item_visible("home", True)
    assert not bar.buttons["home"].isHidden()


# ---------------------------------------------------------------- 人员

def test_members_people_and_scope_text(as_user, temp_db, server):
    from activity.access_activity import ROLE_COL, SCOPE_COL, TOGGLE_COL0

    as_user(ADMIN)
    page = _page()
    page.on_enter()
    t = page._people_table                                      # noqa: SLF001
    assert t.rowCount() == 3
    assert t.columnCount() == TOGGLE_COL0 + SWITCHES
    assert (ROLE_COL, SCOPE_COL) == (3, 4), "岗位在等级后面、能看到的文件夹再后面"
    assert _cells(t, 0)[:5] == ["boss", "老板", "管理", "全部", "全部"]
    assert _cells(t, 1)[:5] == ["ops", "营运甲", "高级", "营运", "全部"]
    assert _cells(t, 2)[:5] == ["sales", "销售乙", "普通", "没有岗位", "自己 + 外协丙"]
    # 销售乙看不到公司知识库：那一格不勾；营运甲有「维护知识库」
    assert t.item(2, TOGGLE_COL0).checkState() == Qt.CheckState.Unchecked
    assert t.item(1, TOGGLE_COL0 + 3).checkState() == Qt.CheckState.Checked
    assert not (t.item(0, TOGGLE_COL0).flags() & Qt.ItemFlag.ItemIsUserCheckable), "管理员不给改"
    for j in range(SWITCHES):
        assert t.item(1, TOGGLE_COL0 + j) is not None, "勾选框按 switch_columns 数，一格不少"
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


# ---------------------------------------------------------------- 人员：岗位那一格

def test_role_combo_changes_only_the_copy_and_save_sends_role(as_user, temp_db, server):
    from activity.access_activity import ROLE_COL

    as_user(ADMIN)
    page = _page()
    page.on_enter()
    t = page._people_table                                      # noqa: SLF001
    assert t.cellWidget(0, ROLE_COL) is None and t.item(0, ROLE_COL).text() == "全部", "管理员那一格改不了"
    box = t.cellWidget(2, ROLE_COL)
    assert box is not None
    assert [box.itemText(i) for i in range(box.count())] == ["没有岗位", "营运", "销售", "外协人员"]
    assert box.currentText() == "没有岗位"
    assert t.cellWidget(1, ROLE_COL).currentText() == "营运"
    box.setCurrentIndex(2)                                      # 销售乙 → 销售
    assert page.pending() == [("sales", {"role": 2})]
    assert t.item(2, ROLE_COL).text() == "销售"
    assert "岗位改了" not in page.unsaved_reason() and "1 个人" in page.unsaved_reason()
    said = page.save_people()
    assert server["sent"] == [("sales", {"role": 2})] and said.startswith("已保存 1 人")
    # 换回「没有岗位」发的是 None
    t.cellWidget(2, ROLE_COL).setCurrentIndex(0)
    assert page.pending() == [("sales", {"role": None})]


def test_roles_unreadable_leaves_the_rest_usable(as_user, temp_db, server):
    from activity.access_activity import ROLE_COL, TOGGLE_COL0

    as_user(ADMIN)
    server["roles_fail"]["list"] = "连不上账号服务。"
    page = _page()
    page.on_enter()
    assert page._state.text() == "连不上账号服务。"            # noqa: SLF001
    t = page._people_table                                      # noqa: SLF001
    assert t.rowCount() == 3
    assert t.cellWidget(2, ROLE_COL) is None and _cells(t, 1)[ROLE_COL] == "营运", "只摆名字、不给改"
    assert page._role_table.rowCount() == 0                     # noqa: SLF001
    assert not page._role_new_btn.isEnabled()                   # noqa: SLF001
    t.item(2, TOGGLE_COL0).setCheckState(Qt.CheckState.Checked)
    assert page.save_people().startswith("已保存 1 人")
    assert server["sent"] == [("sales", {"limits": []})]


# ---------------------------------------------------------------- 岗位

def test_roles_segment_lists_three_columns(as_user, temp_db, server):
    as_user(ADMIN)
    page = _page()
    page.on_enter()
    t = page._role_table                                        # noqa: SLF001
    assert [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())] == ["岗位", "能用的功能", "人数"]
    assert t.rowCount() == 3
    assert _cells(t, 0) == ["营运", "全部", "1"]
    assert _cells(t, 2) == ["外协人员", "资源", "0"]
    assert page._roles_hint.text() == "共 3 个岗位。"           # noqa: SLF001
    page.apply_params({"focus": "roles"})
    assert page._stack.currentIndex() == 1                      # noqa: SLF001
    assert page._role_new_btn.isEnabled() and not page._role_delete_btn.isEnabled()   # noqa: SLF001
    assert not page._role_tree.isEnabled(), "没选中岗位时编辑区灰着"   # noqa: SLF001


def test_feature_tree_parent_and_children_follow_each_other(as_user, temp_db, server):
    from bll.auth import features

    as_user(ADMIN)
    page = _page()
    page.on_enter()
    page._role_table.selectRow(2)                               # noqa: SLF001 - 外协人员：只有资源那一页
    assert page._role_name.text() == "外协人员"                 # noqa: SLF001
    assert page._role_outsourcer.isChecked()                    # noqa: SLF001
    assert page._role_title.text() == "「外协人员」能用的功能"  # noqa: SLF001
    orders = _tree_item(page, "orders")
    assert orders.checkState(0) == Qt.CheckState.Checked
    assert all(orders.child(k).checkState(0) == Qt.CheckState.Checked for k in range(orders.childCount()))
    assert _tree_item(page, "chat").checkState(0) == Qt.CheckState.Unchecked
    assert _tree_item(page, "chat.web").checkState(0) == Qt.CheckState.Unchecked
    # 勾父项 = 整页
    chat = _tree_item(page, "chat")
    chat.setCheckState(0, Qt.CheckState.Checked)
    assert all(chat.child(k).checkState(0) == Qt.CheckState.Checked for k in range(chat.childCount()))
    assert {"chat", *features.PAGE_BY_KEY["chat"].sub_keys} <= page._tree_keys()    # noqa: SLF001
    # 去父项 = 子项跟着去
    chat.setCheckState(0, Qt.CheckState.Unchecked)
    assert all(chat.child(k).checkState(0) == Qt.CheckState.Unchecked for k in range(chat.childCount()))
    assert "chat" not in page._tree_keys() and "chat.web" not in page._tree_keys()   # noqa: SLF001
    # 去一个子项：父项半勾，页还在；勾一个子项时它那一页跟着勾上
    _tree_item(page, "orders.delete").setCheckState(0, Qt.CheckState.Unchecked)
    assert orders.checkState(0) == Qt.CheckState.PartiallyChecked
    assert "orders" in page._tree_keys() and "orders.delete" not in page._tree_keys()   # noqa: SLF001
    _tree_item(page, "chat.web").setCheckState(0, Qt.CheckState.Checked)
    assert chat.checkState(0) == Qt.CheckState.PartiallyChecked
    assert {"chat", "chat.web"} <= page._tree_keys()            # noqa: SLF001
    # 「设置」的父项灰着勾着、改不动；子项照常勾
    settings = _tree_item(page, "settings")
    assert settings.checkState(0) == Qt.CheckState.Checked
    assert not (settings.flags() & Qt.ItemFlag.ItemIsUserCheckable)
    settings.setCheckState(0, Qt.CheckState.Unchecked)
    assert settings.checkState(0) == Qt.CheckState.Checked
    model = _tree_item(page, "settings.model")
    assert model.flags() & Qt.ItemFlag.ItemIsUserCheckable
    model.setCheckState(0, Qt.CheckState.Checked)
    assert "settings.model" in page._tree_keys()                # noqa: SLF001
    assert "岗位改了" in page.unsaved_reason()


def test_saving_a_role_sends_only_the_changed_fields(as_user, temp_db, server):
    from activity.access_activity import ROLE_COL

    as_user(ADMIN)
    page = _page()
    page.on_enter()
    page._role_table.selectRow(1)                               # noqa: SLF001 - 销售：全部
    assert page.save_role() == "没有改动。"
    _tree_item(page, "kb").setCheckState(0, Qt.CheckState.Unchecked)
    said = page.save_role()
    assert said == "已保存岗位「销售」。"
    # 「AI审单」（2026-11-08）是目录里紧跟资源的一页：「全部」去掉知识库之后它照样在
    assert server["role_calls"] == [("update", 2, {"features": ["home.*", "todos", "orders.*", "audit.*", "chat.*",
                                                                "format.*", "check.*", "pricing.*", "customers.*",
                                                                "meetings.*", "shop.*", "settings.*", "erp"]})]
    assert _cells(page._role_table, 1)[1] != "全部"             # noqa: SLF001 - 重读之后表上跟着换
    assert page._role_table.currentRow() == 1, "存完还停在这个岗位上"   # noqa: SLF001
    # 只改名：只发 name；人员那一段的下拉跟着换
    page._role_name.setText("销售部")                           # noqa: SLF001
    assert page._role_title.text() == "「销售部」能用的功能"    # noqa: SLF001
    assert page.save_role() == "已保存岗位「销售部」。"
    assert server["role_calls"][-1] == ("update", 2, {"name": "销售部"})
    box = page._people_table.cellWidget(2, ROLE_COL)            # noqa: SLF001
    assert [box.itemText(i) for i in range(box.count())] == ["没有岗位", "营运", "销售部", "外协人员"]
    # 只勾「外协人员」：只发 outsourcer
    page._role_outsourcer.setChecked(True)                      # noqa: SLF001
    assert page.save_role() == "已保存岗位「销售部」。"
    assert server["role_calls"][-1] == ("update", 2, {"outsourcer": True})
    # 改成已有的名字：不发
    page._role_name.setText("营运")                             # noqa: SLF001
    assert page.save_role() == "已经有一个叫「营运」的岗位。"
    assert server["role_calls"][-1] == ("update", 2, {"outsourcer": True})


def test_a_refused_role_save_shows_the_reason(as_user, temp_db, server):
    as_user(ADMIN)
    server["roles_fail"]["update"] = "这家公司里没有这个岗位。"
    page = _page()
    page.on_enter()
    page._role_table.selectRow(0)                               # noqa: SLF001
    _tree_item(page, "erp").setCheckState(0, Qt.CheckState.Unchecked)
    assert page.save_role() == "这家公司里没有这个岗位。"
    assert page._roles_hint.text() == "这家公司里没有这个岗位。"   # noqa: SLF001


def test_new_role_goes_through_create_role(as_user, temp_db, server):
    from activity.access_activity import ROLE_COL

    as_user(ADMIN)
    page = _page()
    page.on_enter()
    page._role_table.selectRow(0)                               # noqa: SLF001
    page.new_role()
    assert page._role_name.text() == "" and not page._role_outsourcer.isChecked()   # noqa: SLF001
    assert page._role_title.text() == ""                        # noqa: SLF001
    assert page._tree_keys() == {"settings"}                    # noqa: SLF001
    assert not page._role_table.selectionModel().selectedRows()   # noqa: SLF001
    assert not page._role_delete_btn.isEnabled() and page._role_save_btn.isEnabled()   # noqa: SLF001
    assert page.unsaved_reason() == ""
    assert page.save_role() == "岗位名是空的。"
    page._role_name.setText("营运")                             # noqa: SLF001
    assert page.save_role() == "已经有一个叫「营运」的岗位。"
    page._role_name.setText("制图")                             # noqa: SLF001
    assert "岗位改了" in page.unsaved_reason()
    _tree_item(page, "format").setCheckState(0, Qt.CheckState.Checked)
    _tree_item(page, "format.rules").setCheckState(0, Qt.CheckState.Unchecked)
    _tree_item(page, "orders.export").setCheckState(0, Qt.CheckState.Checked)   # 勾子项，资源那一页跟着勾上
    assert page.save_role() == "已新建岗位「制图」。"
    assert server["role_calls"] == [("create", "制图", ["orders", "orders.export", "format", "format.xlsx", "format.pdf",
                                                      "format.docx", "format.dxf", "format.image", "format.text",
                                                      "format.save_material", "format.erp_entry"], False)]
    t = page._role_table                                        # noqa: SLF001
    assert t.rowCount() == 4 and _cells(t, 3) == ["制图", "资源（1 项）、整理（8 项）", "0"]
    assert t.currentRow() == 3 and page._role_name.text() == "制图"   # noqa: SLF001
    assert page.unsaved_reason() == ""
    box = page._people_table.cellWidget(2, ROLE_COL)            # noqa: SLF001
    assert box.itemText(box.count() - 1) == "制图"


def test_deleting_a_role_asks_first_and_says_the_refusal(as_user, temp_db, server):
    as_user(ADMIN)
    page = _page()
    page.on_enter()
    assert page.delete_role() == "没有选中岗位。"
    page._role_table.selectRow(0)                               # noqa: SLF001 - 营运：上面还有人
    assert page.delete_role() == "「营运」上还有 1 个人，没有删。"
    assert server["role_calls"] == [], "上面还有人的不发请求"
    # 没人的那个：先问
    page._role_table.selectRow(1)                               # noqa: SLF001
    server["roles_fail"]["delete"] = "账号服务：这个岗位删不了。"
    said = page.delete_role()
    dlg = page._last_dialog                                     # noqa: SLF001
    from ui.widgets.confirm_dialog import ConfirmDialog

    assert isinstance(dlg, ConfirmDialog) and dlg._body.text() == "删除岗位「销售」？"   # noqa: SLF001
    assert server["role_calls"] == [("delete", 2)]
    assert said == "账号服务：这个岗位删不了。"
    assert page._role_table.rowCount() == 3                     # noqa: SLF001
    # 账号服务点头：删了、表与编辑区跟着
    server["roles_fail"].clear()
    assert page.delete_role() == "已删除岗位「销售」。"
    t = page._role_table                                        # noqa: SLF001
    assert [_cells(t, i)[0] for i in range(t.rowCount())] == ["营运", "外协人员"]
    assert not t.selectionModel().selectedRows() and page._role_name.text() == ""   # noqa: SLF001


# ---------------------------------------------------------------- 人员：新建账号（2026-11-02）

@pytest.fixture
def registrar(monkeypatch, server):
    """打桩的 `outsource_admin.register_account`：记下每一次交的参数；`refuse` 里给了原因就照它拒，否则把人加进名单。"""
    from bll.auth import outsource_admin

    state = {"calls": [], "refuse": ""}

    def register_account(username, name, membership="basic", role_id=None, password="", **_kw):
        state["calls"].append((username, name, membership, role_id, password))
        if state["refuse"]:
            return False, state["refuse"], ""
        pw = password or "gen9Kx2pQ"
        server["members"].append(Member(username, name, "高级" if membership == "pro" else "普通", False, (), (), None,
                                        role=None if role_id is None else (role_id, "外协人员")))
        return True, outsource_admin.REGISTERED_SAID.format(username=username, password=pw), pw

    monkeypatch.setattr(outsource_admin, "register_account", register_account)
    return state


def _fill_register(dlg, *, username="czxm", name="小明", membership="高级", role="外协人员", password=""):
    dlg._username.setText(username)                             # noqa: SLF001
    dlg._name.setText(name)                                     # noqa: SLF001
    dlg._membership.setCurrentIndex(dlg._membership.findText(membership))   # noqa: SLF001
    dlg._role.setCurrentIndex(dlg._role.findText(role))         # noqa: SLF001
    dlg._password.setText(password)                             # noqa: SLF001


def test_new_account_is_for_an_admin_with_the_list_read(as_user, temp_db, server, registrar):
    as_user(SALES)
    page = _page()
    page.on_enter()
    assert not page._register_btn.isEnabled()                   # noqa: SLF001
    assert page.new_account() == "" and page._last_dialog is None   # noqa: SLF001
    as_user(ADMIN)
    page.refresh()
    assert page._register_btn.isEnabled()                       # noqa: SLF001
    assert page._register_btn.text() == "新建账号…"             # noqa: SLF001
    # 名单读不出来：灰着
    page.on_identity_changed()
    assert not page._register_btn.isEnabled()                   # noqa: SLF001
    assert registrar["calls"] == []


def test_new_account_sends_the_fields_shows_the_password_and_keeps_unsaved_edits(as_user, temp_db, server, registrar):
    from activity.access_activity import TOGGLE_COL0

    as_user(ADMIN)
    page = _page()
    page.on_enter()
    # 先在人员表上改一格不存：建完账号重读名单之后这一格照留
    page._people_table.item(2, TOGGLE_COL0).setCheckState(Qt.CheckState.Checked)   # noqa: SLF001
    before_pending = page.pending()
    listed_before = server["calls"]
    page.new_account()
    dlg = page._last_dialog                                     # noqa: SLF001
    assert dlg.windowTitle() == "新建账号"
    assert [dlg._role.itemText(i) for i in range(dlg._role.count())] == ["没有岗位", "营运", "销售", "外协人员"]   # noqa: SLF001
    assert [dlg._membership.itemText(i) for i in range(dlg._membership.count())] == ["普通", "高级"]           # noqa: SLF001
    assert dlg._name.placeholderText() == "姓名"                # noqa: SLF001
    _fill_register(dlg)
    said = page.apply_register_dialog(dlg)
    assert registrar["calls"] == [("czxm", "小明", "pro", 3, "")]
    assert said == "已建账号 czxm，初始密码 gen9Kx2pQ。"
    assert page._people_hint.text() == said                     # noqa: SLF001
    assert dlg.is_closed()
    assert server["calls"] == listed_before + 1, "建成了重读一次名单"
    t = page._people_table                                      # noqa: SLF001
    assert t.rowCount() == 4 and _cells(t, 3)[:4] == ["czxm", "小明", "高级", "外协人员"]
    assert page.pending() == before_pending, "手上改了还没存的那一格照留"
    assert t.item(2, TOGGLE_COL0).checkState() == Qt.CheckState.Checked
    assert _cells(page._role_table, 2) == ["外协人员", "资源", "1"], "岗位表那一行的人数跟着加一"   # noqa: SLF001
    # 自己给的密码照交；不分岗位交的是 None
    page.new_account()
    dlg2 = page._last_dialog                                    # noqa: SLF001
    _fill_register(dlg2, username="czxh", name="小红", membership="普通", role="没有岗位", password="abcdef1")
    assert page.apply_register_dialog(dlg2) == "已建账号 czxh，初始密码 abcdef1。"
    assert registrar["calls"][-1] == ("czxh", "小红", "basic", None, "abcdef1")


def test_a_refused_new_account_keeps_the_dialog_open_with_the_reason(as_user, temp_db, server, registrar):
    from tests.test_no_hints_ui import runtime_offenders
    from tests.test_plain_text_ui import _offenders, _visible_texts

    as_user(ADMIN)
    page = _page()
    page.on_enter()
    hint = page._people_hint.text()                             # noqa: SLF001
    listed_before = server["calls"]
    page.new_account()
    dlg = page._last_dialog                                     # noqa: SLF001
    assert not runtime_offenders(dlg, "RegisterAccountDialog")
    _fill_register(dlg, username="sales", name="销售乙")
    registrar["refuse"] = "账号 sales 已经有人用了"
    assert page.apply_register_dialog(dlg) == "账号 sales 已经有人用了"
    assert not dlg.is_closed() and not dlg._said.isHidden()     # noqa: SLF001
    assert dlg._said.text() == "账号 sales 已经有人用了"        # noqa: SLF001
    assert dlg._ok.isEnabled() and dlg.values()["username"] == "sales", "窗不关、填了的不丢"   # noqa: SLF001
    assert page._people_hint.text() == hint and server["calls"] == listed_before, "没建成不重读、页上那一行不动"   # noqa: SLF001
    assert not runtime_offenders(dlg, "RegisterAccountDialog")
    assert not _offenders(_visible_texts(dlg) + [("窗口标题", dlg.windowTitle())])


def test_new_account_with_roles_unreadable_offers_only_no_role(as_user, temp_db, server, registrar):
    as_user(ADMIN)
    server["roles_fail"]["list"] = "连不上账号服务。"
    page = _page()
    page.on_enter()
    assert page._register_btn.isEnabled()                       # noqa: SLF001
    page.new_account()
    dlg = page._last_dialog                                     # noqa: SLF001
    assert [dlg._role.itemText(i) for i in range(dlg._role.count())] == ["没有岗位"]   # noqa: SLF001
    _fill_register(dlg, role="没有岗位")
    assert page.apply_register_dialog(dlg).startswith("已建账号 czxm")
    assert registrar["calls"] == [("czxm", "小明", "pro", None, "")]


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


# ---------------------------------------------------------------- 车间（2026-12-09）
# 用户：「现在的车间功能没有进入到权限管理系统里供管理员发放」——谁是排单的人、谁做哪几道工序、谁停用，管理员在这一段定；
# 数据是公司库里的车间名单（`bll/shop/service.crew_board` / `save_crew`，车间页「车间名单」窗同一份）。

def _seed_crew(path):
    from bll.shop import store
    from bll.store import db as db_mod

    conn = db_mod.connect(path)
    try:
        store.save_steps(conn, ["切割", "磨边", "钢化", "中空"])
        store.crew_set(conn, "temper", name="钢化工", steps=["钢化"], by="boss")
        conn.commit()
    finally:
        conn.close()


def _crew_now(path) -> dict:
    from bll.shop import store
    from bll.store import db as db_mod

    conn = db_mod.connect(path)
    try:
        return {m.username: m for m in store.crew(conn)}
    finally:
        conn.close()


def _shop_rows(page) -> dict:
    return {r["username"]: r for r in page._shop_editor.rows()}            # noqa: SLF001


def test_the_shop_segment_lists_the_crew_and_every_company_account_but_outsourcers(as_user, temp_db, server):
    as_user(ADMIN)
    server["members"].append(Member("wx", "外协丁", "普通", False, (), (), None, role=(3, "外协人员")))
    _seed_crew(temp_db)
    page = _page()
    page.on_enter({"focus": "shop"})
    assert ("shop", "车间") in access_admin.SEGMENTS
    assert page._stack.currentIndex() == [k for k, _ in access_admin.SEGMENTS].index("shop")   # noqa: SLF001
    rows = _shop_rows(page)
    assert set(rows) == {"temper", "boss", "ops", "sales"}, "外协人员不摆；名单里的人与本公司账号都摆"
    assert rows["temper"]["listed"] and rows["temper"]["steps"] == ["钢化"]
    assert not rows["ops"]["listed"] and rows["ops"]["post"] == "营运" and rows["boss"]["admin"]
    table = page._shop_editor._table                                         # noqa: SLF001
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert headers == ["账号", "姓名", "岗位", "排单", "停用"]
    boss = [r for r in range(table.rowCount()) if table.item(r, 0).text() == "boss"][0]
    planner = table.item(boss, 3)
    assert planner.checkState() == Qt.CheckState.Checked, "管理员恒是排单的人"
    assert not (planner.flags() & Qt.ItemFlag.ItemIsEnabled), "管理员那一格改不了"
    assert page._shop_hint.text() == "4 个账号，1 个在车间名单里，1 个排单的人。"   # noqa: SLF001
    assert page.unsaved_reason() == ""


def test_the_admin_names_a_planner_and_gives_steps_and_only_changed_people_are_saved(as_user, temp_db, server):
    from bll.shop import store

    as_user(ADMIN)
    _seed_crew(temp_db)
    page = _page()
    page.on_enter({"focus": "shop"})
    ed = page._shop_editor                                                  # noqa: SLF001
    table = ed._table                                                       # noqa: SLF001
    ops = [r for r in range(table.rowCount()) if table.item(r, 0).text() == "ops"][0]
    table.item(ops, 3).setCheckState(Qt.CheckState.Checked)                 # 排单
    table.setCurrentCell(ops, 0)
    steps = ed._step_list                                                   # noqa: SLF001
    for k in range(steps.count()):
        if steps.item(k).text() == "切割":
            steps.item(k).setCheckState(Qt.CheckState.Checked)
    assert page.unsaved_reason() == access_admin.SHOP_UNSAVED
    assert [c["username"] for c in ed.changes()] == ["ops"]
    assert ed.changes()[0]["name"] == "营运甲", "名单里还没有的人第一次存要带上名字"
    page.save_shop()
    crew = _crew_now(temp_db)
    assert set(crew) == {"temper", "ops"}, "没改的本公司账号不写进名单"
    assert crew["ops"].role == store.ROLE_PLANNER and crew["ops"].steps == ["切割"] and crew["ops"].name == "营运甲"
    assert "营运甲：排单，切割。" in ed._said.text()                         # noqa: SLF001
    assert page.unsaved_reason() == "" and ed.changes() == []
    assert page.save_shop() == "名单没有改动。"


def test_the_shop_segment_says_why_when_the_tables_are_missing(as_user, temp_db, server, monkeypatch):
    from bll.shop import service, store

    def missing(conn, people=()):
        raise store.ShopUnavailable("公司库里还没有车间那四张表。")

    monkeypatch.setattr(service, "crew_board", missing)
    as_user(ADMIN)
    page = _page()
    page.on_enter({"focus": "shop"})
    assert page._shop_hint.text() == "公司库里还没有车间那四张表。"           # noqa: SLF001
    assert not page._shop_editor.isEnabled() and page._shop_editor.rows() == []   # noqa: SLF001


def test_a_non_admin_sees_no_crew(as_user, temp_db, server):
    as_user(SALES)
    _seed_crew(temp_db)
    page = _page()
    page.on_enter({"focus": "shop"})
    assert page._shop_editor.rows() == [] and page._shop_hint.text() == ""   # noqa: SLF001
    assert page.save_shop([{"username": "temper", "steps": ["切割"]}]) == access_admin.NOT_ADMIN
    assert _crew_now(temp_db)["temper"].steps == ["钢化"]
