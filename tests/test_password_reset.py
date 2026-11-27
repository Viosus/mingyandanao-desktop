# -*- coding: utf-8 -*-
"""改密码、重置密码、管理员改等级（2026-11-26，`bll/auth/password.py`、`bll/auth/access_admin.py`）。

用户：「每个公司的管理员可以用权限分发新账号，并且重置密码为一个固定格式。但是注意，管理员没法分发管理员账号，
管理员没法观测到用户自己改的密码，用户也需要有办法改写密码。」拍板：统一 123456、不强制改但告诉人、等级能在普通 / 高级之间改。

锁：
- 登录响应顶层 `password_initial: true` → 凭证记下、登录那一下的结果多一句、设置页「账号与权限」多一行「密码」；没有这一格 = 不是；
  换令牌时跟着换（只在是的时候才有，没有 = 不是）；凭证是别人的不认；
- 改密码：没填全、两次不一样当场拦（不发请求）；账号服务那一句照说；老账号服务没有这一项说清；改成了凭证里那一位清掉；
  请求体里不留在任何地方（凭证里没有口令）；
- 重置：管理员那几行不发请求；回来那一句写着初始密码；老账号服务的 404 / 405 说清、账号服务自己说的 404 照说；
- 等级：只在 basic / pro 之间改，改了「保存」只发改过的那几格（含 `membership`）；管理员那几行不改；
- 设置页：「修改密码…」只在登录了公司账号时摆；小窗没改成窗不关、原因写在窗底，改成了关窗、结果写在账号那一行；
- 权限管理页：「等级」那一格对不是管理员的人是下拉，「重置密码…」先问一句再发、结果上屏，管理员那几行灰着。
零联网：httpx.MockTransport / 打桩。
"""

from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import httpx  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import access_admin, caps_admin, password  # noqa: E402
from bll.auth.access_admin import Member  # noqa: E402
from bll.auth.service import Identity  # noqa: E402

_app = QApplication.instance() or QApplication([])

_BASE = "http://106.15.230.133"
ME = Identity("sales", "basic", "cloud", "jxqc", caps=())


@pytest.fixture
def session(monkeypatch):
    monkeypatch.setattr(caps_admin, "_session", lambda base_url=None: (_BASE, "tok" * 10, ""))


@pytest.fixture
def cred(tmp_path, monkeypatch):
    """凭证落在 tmp_path；身份恒是 ME（云端账号）。"""
    import bll.auth.service as service

    path = tmp_path / "credential.json"
    monkeypatch.setattr(service, "load_auth_config",
                        lambda: {"base_url": _BASE, "credential_path": str(path), "enabled": True})
    monkeypatch.setattr(service, "current_identity", lambda cfg=None: ME)

    def write(**data):
        path.write_text(json.dumps({"token": "gls1.x", "username": "sales", **data}), encoding="utf-8")

    def read():
        return json.loads(path.read_text(encoding="utf-8"))

    return type("Cred", (), {"write": staticmethod(write), "read": staticmethod(read), "path": path})


def _transport(status=200, body=None, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append((request.url.path, json.loads(request.content or b"{}"), request.headers.get("x-token")))
        return httpx.Response(status, json=body if body is not None else {"ok": True})
    return httpx.MockTransport(handler)


# ---------------------------------------------------------------- 初始密码那一格

def test_the_flag_is_shown_only_for_this_cloud_user(cred):
    from bll.auth.service import password_initial

    cred.write(password_initial=True)
    assert password_initial() is True
    cred.write(password_initial=True, username="someone_else")
    assert password_initial() is False
    cred.write()
    assert password_initial() is False


def test_login_records_the_flag_and_says_it(tmp_path, monkeypatch):
    """一次登录：顶层 `password_initial: true` 记进凭证，结果第二行就是那一句。"""
    from tests.test_auth_provision import _SECRET, _auth_yaml, _sign
    from bll.auth.provision import login_and_provision
    import bll.auth.service as service
    import bll.config as config

    monkeypatch.setattr(config, "user_config_dir", lambda: tmp_path / "config")
    monkeypatch.setattr(service, "load_auth_config",
                        lambda: {"base_url": _BASE, "timeout_s": 5, "cloud_secret": _SECRET, "server_id": "jxqc",
                                 "credential_path": str(tmp_path / "credential.json")})
    for mod, fn, val in (("db", "validate_db_yaml", {"engine": "mysql"}), ("oss", "validate_oss_yaml", {"enabled": True}),
                         ("llm", "validate_llm_yaml", {"text": {}})):
        monkeypatch.setattr(f"bll.auth.{mod}_provision.{fn}", lambda t, v=val: (v, ""))
    gls1 = _sign(_SECRET, "sales", "basic", "jxqc")

    def handler(initial):
        def h(request):
            if request.url.path == "/api/auth/login":
                body = {"token": "s" * 40, "profile": {"server_token": gls1}}
                if initial:
                    body["password_initial"] = True
                return httpx.Response(200, json=body)
            if request.url.path == "/erpf-private/auth.yaml":
                return httpx.Response(200, text=_auth_yaml())
            if request.url.path in ("/erpf-private/db.yaml", "/erpf-private/oss.yaml", "/erpf-private/llm.yaml"):
                return httpx.Response(200, text="x: 1\n")
            return httpx.Response(404)
        return httpx.MockTransport(h)

    ok, lines, _sid = login_and_provision("sales", "123456", transport=handler(True))
    assert ok and lines[1] == password.INITIAL_SAID
    cred = json.loads((tmp_path / "credential.json").read_text(encoding="utf-8"))
    assert cred["password_initial"] is True
    assert "123456" not in json.dumps(cred)                     # 口令不落盘
    ok, lines, _sid = login_and_provision("sales", "abc12345", transport=handler(False))
    assert ok and password.INITIAL_SAID not in lines
    assert json.loads((tmp_path / "credential.json").read_text(encoding="utf-8"))["password_initial"] is False


def test_refreshing_the_token_follows_the_flag(cred, monkeypatch):
    import bll.auth.service as service

    monkeypatch.setattr(service, "verify_gls1", lambda secret, tok: {"username": "sales", "membership": "basic",
                                                                     "server_id": "jxqc"})
    monkeypatch.setattr(service, "_is_enabled", lambda conf: True)
    cred.write(session_token="s" * 40, password_initial=True)

    def tr(initial):
        body = {"profile": {"server_token": "gls1.new"}}
        if initial:
            body["password_initial"] = True
        return httpx.MockTransport(lambda r: httpx.Response(200, json=body))

    assert service.refresh_token(transport=tr(False))[0]
    assert cred.read()["password_initial"] is False             # 本人在别处改了
    assert service.refresh_token(transport=tr(True))[0]
    assert cred.read()["password_initial"] is True              # 管理员重置过


# ---------------------------------------------------------------- 改密码

@pytest.mark.parametrize("old, new, again, said", [
    ("", "abcdefg", "abcdefg", password.NOT_FILLED),
    ("pw", "", "", password.NOT_FILLED),
    ("pw", "abcdefg", "abcdefh", password.MISMATCH),
])
def test_obvious_mistakes_never_reach_the_server(session, old, new, again, said):
    seen = []
    assert password.change_password(old, new, again, transport=_transport(seen=seen)) == (False, said)
    assert seen == []


def test_a_successful_change_clears_the_flag(session, cred):
    cred.write(password_initial=True)
    seen = []
    ok, said = password.change_password("123456", "abc12345", "abc12345", transport=_transport(seen=seen))
    assert ok and said == password.CHANGED
    assert seen == [("/api/auth/password", {"old_password": "123456", "new_password": "abc12345"}, "tok" * 10)]
    assert cred.read()["password_initial"] is False
    assert "abc12345" not in cred.path.read_text(encoding="utf-8")


@pytest.mark.parametrize("status, body, said", [
    (400, {"detail": "原密码不对。"}, "原密码不对。"),
    (429, {"detail": "登录失败次数太多，这个账号暂时锁住了（还要约 15 分钟）。"}, "登录失败次数太多，这个账号暂时锁住了（还要约 15 分钟）。"),
    (401, {"detail": "登录已过期，请重新登录"}, "公司账号的登录已经过期了。"),
    (404, {"detail": "Not Found"}, password.NOT_SUPPORTED),
    (405, {"detail": "Method Not Allowed"}, password.NOT_SUPPORTED),
])
def test_server_refusals_are_said(session, cred, status, body, said):
    cred.write(password_initial=True)
    assert password.change_password("123456", "abc12345", transport=_transport(status, body)) == (False, said)
    assert cred.read()["password_initial"] is True


def test_no_session_no_request(monkeypatch):
    monkeypatch.setattr(caps_admin, "_session", lambda base_url=None: ("", "", "这台机器没有留着登录会话。"))
    assert password.change_password("a" * 6, "b" * 6) == (False, "这台机器没有留着登录会话。")


# ---------------------------------------------------------------- 重置、等级（bll）

def _m(username="sales", *, fixed=False, membership="basic", name="销售乙"):
    return Member(username, name, {"basic": "普通", "pro": "高级", "admin": "管理"}[membership], fixed, (), (), None,
                  membership=membership)


def test_reset_sends_the_username_and_says_the_initial_password(session):
    seen = []
    tr = _transport(200, {"server_id": "jxqc", "username": "sales", "password": "123456"}, seen)
    ok, said = access_admin.reset_password(_m(), transport=tr)
    assert ok and said == "已把销售乙（sales）的密码重置成 123456。"
    assert seen == [("/api/auth/access/reset-password", {"username": "sales"}, "tok" * 10)]


def test_admins_are_never_reset(session):
    seen = []
    assert access_admin.reset_password(_m("boss", fixed=True, membership="admin"), transport=_transport(seen=seen)) == (
        False, access_admin.RESET_ADMIN)
    assert seen == []


@pytest.mark.parametrize("status, body, said", [
    (404, {"detail": "Not Found"}, access_admin.RESET_NOT_SUPPORTED),
    (405, {"detail": "Method Not Allowed"}, access_admin.RESET_NOT_SUPPORTED),
    (404, {"detail": "这家公司里没有这个账号"}, "销售乙（sales）：这家公司里没有这个账号"),
    (403, {"detail": "只有管理员能分配权限"}, "销售乙（sales）：只有管理员能分配权限"),
])
def test_reset_refusals_are_said(session, status, body, said):
    assert access_admin.reset_password(_m(), transport=_transport(status, body)) == (False, said)


def test_membership_moves_only_between_basic_and_pro():
    m = _m()
    access_admin.set_membership(m, "pro")
    assert (m.membership, access_admin.membership_text(m)) == ("pro", "高级")
    access_admin.set_membership(m, "admin")
    assert m.membership == "pro"
    boss = _m("boss", fixed=True, membership="admin")
    access_admin.set_membership(boss, "basic")
    assert boss.membership == "admin" and access_admin.membership_text(boss) == "管理"


def test_changes_carry_the_membership_and_assign_sends_it(session):
    before = [_m()]
    after = [_m()]
    access_admin.set_membership(after[0], "pro")
    assert access_admin.changes(before, after) == [("sales", {"membership": "pro"})]
    seen = []
    assert access_admin.assign("sales", membership="pro", transport=_transport(seen=seen)) == (True, "")
    assert seen == [("/api/auth/access", {"username": "sales", "membership": "pro"}, "tok" * 10)]
    seen.clear()
    assert access_admin.assign("sales", membership="admin", transport=_transport(seen=seen))[0] is False
    assert seen == []


def test_member_parsing_keeps_the_membership_code():
    m = access_admin._member_of({"username": "ops", "name": "甲", "membership": "pro", "membership_label": "高级"})  # noqa: SLF001
    assert m.membership == "pro" and m.payload()["membership"] == "pro"


# ---------------------------------------------------------------- 设置页

@pytest.fixture
def settings_page(monkeypatch, cred):
    from activity.settings_activity import SettingsActivity

    page = SettingsActivity()
    page._exec_dialogs = False                    # noqa: SLF001
    return page


def test_the_change_button_is_only_for_company_accounts(settings_page, monkeypatch):
    settings_page._refresh_account()              # noqa: SLF001
    assert not settings_page._passwd_btn.isHidden()   # noqa: SLF001
    monkeypatch.setattr("bll.auth.service.current_identity",
                        lambda cfg=None: Identity("本机", "admin", "standalone", ""))
    settings_page._refresh_account()              # noqa: SLF001
    assert settings_page._passwd_btn.isHidden()   # noqa: SLF001


def test_the_initial_password_row_shows_while_it_is_initial(settings_page, cred):
    cred.write(password_initial=True)
    rows = dict(settings_page._account_rows())    # noqa: SLF001
    assert rows[password.INITIAL_ROW] == password.INITIAL_SAID
    cred.write()
    assert password.INITIAL_ROW not in dict(settings_page._account_rows())   # noqa: SLF001


def test_the_dialog_stays_open_on_failure_and_closes_on_success(settings_page, monkeypatch):
    calls = []
    monkeypatch.setattr(password, "change_password", lambda o, n, a: (calls.append((o, n, a)) or (False, "原密码不对。")))
    settings_page.change_password()
    dlg = settings_page._last_dialog              # noqa: SLF001
    dlg.fill(old="x", new="abcdefg", again="abcdefX")
    assert settings_page.apply_password_dialog(dlg) == password.MISMATCH
    assert calls == [] and not dlg.is_closed()
    dlg.fill(again="abcdefg")
    assert settings_page.apply_password_dialog(dlg) == "原密码不对。"
    assert calls == [("x", "abcdefg", "abcdefg")] and not dlg.is_closed()
    assert dlg.findChild(type(settings_page._account_hint), "changePasswordSaid").text() == "原密码不对。"   # noqa: SLF001
    monkeypatch.setattr(password, "change_password", lambda o, n, a: (True, password.CHANGED))
    assert settings_page.apply_password_dialog(dlg) == password.CHANGED
    assert dlg.is_closed() and settings_page._account_hint.text() == password.CHANGED   # noqa: SLF001
    assert all(not v for v in dlg.values().values())  # 关了就不在内存里留着口令


# ---------------------------------------------------------------- 权限管理页

@pytest.fixture
def access_page(monkeypatch):
    from activity.access_activity import AccessActivity
    from bll.auth import caps, limits

    boss = Identity("boss", "admin", "cloud", "jxqc", caps=())
    monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: boss)
    monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else boss)
    monkeypatch.setattr(limits, "_identity", lambda ident_=None: ident_ if ident_ is not None else boss)
    members = [_m("boss", fixed=True, membership="admin", name="老板"), _m("sales"), _m("ops", membership="pro",
                                                                                      name="营运甲")]
    sent = []
    monkeypatch.setattr(access_admin, "list_members", lambda **_kw: ([__import__("dataclasses").replace(m)
                                                                       for m in members], ""))
    monkeypatch.setattr(access_admin, "list_roles", lambda **_kw: ([], ""))
    monkeypatch.setattr(access_admin, "assign", lambda username, **diff: (sent.append((username, diff)) or (True, "")))
    monkeypatch.setattr("bll.auth.access_admin.folder_rows", lambda conn: {"rows": [], "seen": []})
    page = AccessActivity()
    page._exec_dialogs = False                    # noqa: SLF001
    page._on_members(access_admin.list_members(), False)   # noqa: SLF001
    return page, sent


def test_membership_is_a_dropdown_except_for_admins(access_page):
    from activity.access_activity import MEMBERSHIP_COL

    page, sent = access_page
    t = page._people_table                         # noqa: SLF001
    assert t.cellWidget(0, MEMBERSHIP_COL) is None and t.item(0, MEMBERSHIP_COL).text() == "管理"
    box = t.cellWidget(1, MEMBERSHIP_COL)
    assert [box.itemText(i) for i in range(box.count())] == ["普通", "高级"]
    assert box.currentData() == "basic"
    box.setCurrentIndex(box.findData("pro"))
    assert t.item(1, MEMBERSHIP_COL).text() == "高级"
    assert page.pending() == [("sales", {"membership": "pro"})]
    page.save_people()
    assert sent == [("sales", {"membership": "pro"})]


def test_reset_asks_first_then_says_the_result(access_page, monkeypatch):
    page, _sent = access_page
    calls = []
    monkeypatch.setattr(access_admin, "reset_password",
                        lambda m: (calls.append(m.username) or (True, f"已把{m.display}的密码重置成 123456。")))
    t = page._people_table                         # noqa: SLF001
    t.selectRow(0)
    assert not page._reset_btn.isEnabled()        # noqa: SLF001 - 管理员那一行
    assert page.reset_password() == access_admin.RESET_ADMIN and calls == []
    t.selectRow(1)
    assert page._reset_btn.isEnabled()            # noqa: SLF001
    said = page.reset_password()
    dlg = page._last_dialog                        # noqa: SLF001
    assert "把销售乙（sales）的密码重置成初始密码？" in " ".join(lbl.text() for lbl in dlg.findChildren(
        __import__("PySide6.QtWidgets", fromlist=["QLabel"]).QLabel))
    assert calls == ["sales"] and said == "已把销售乙（sales）的密码重置成 123456。"
