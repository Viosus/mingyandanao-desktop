# -*- coding: utf-8 -*-
"""岗位能用哪些功能（2026-11-02，`bll/auth/features.py`、令牌 `r` / `f`、`bll/auth/access_admin.py` 的岗位请求）。

由来：用户「管理员需要能管理人员名单……可以创建和删除岗位，然后单独管理每一个岗位用到的的权限。现在默认的岗位列表里面有
营运、销售、外协人员、生产线。其中外协人员只能使用资源界面……若是有些功能不被允许使用，那么用户的界面上根本就不显示」
「每一个功能下面的子功能的使用也要能管理」。

钉：
① 目录两层、键的形状、`*` / `页.*` 展开与收拢往返；
② 判据：单机 / 没登录 / admin / 没岗位 → 全有；带岗位的看 `f`；子功能要先有它那一页；设置谁都收不走；
③ 令牌：没岗位的人令牌逐字节不变；有岗位写 `r` / `f`，键序 u/m/s/e/c/l/p/r/f；身份从签过名的令牌读；
④ `access_admin`：人员里的岗位、`changes` 比 `role`、四个岗位请求的形状、岗位那几格怎么写。
零联网：账号服务一律 `httpx.MockTransport`。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import httpx
import pytest

from bll.auth import access_admin, features
from bll.auth.access_admin import Member, Role
from bll.auth.service import Identity
from bll.auth.tokens import sign_gls1, verify_gls1
from tests.every_row import every_row

_SECRET = "company-secret-not-real"


def _exp(days: int = 30) -> str:
    return (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds")


def _ident(*feats, membership="pro", via="cloud", role="外协人员"):
    return Identity("w", membership, via, "jxqc", caps=(), role=role, features=tuple(feats) if feats else None)


# ---------------------------------------------------------------- ① 目录

def test_the_catalog_is_two_levels_with_well_formed_unique_keys():
    seen = set()
    for page in features.PAGES:
        assert features.valid_key(page.key) and "." not in page.key
        assert page.key not in seen
        seen.add(page.key)
        for key, zh in page.subs:
            assert key.startswith(page.key + "."), key
            assert features.valid_key(key) and zh
            assert key not in seen
            seen.add(key)
    assert tuple(seen) and set(features.ALL_KEYS) == seen
    assert [p.key for p in features.PAGES[:5]] == ["home", "todos", "orders", "audit", "chat"]
    assert features.PAGE_BY_KEY["audit"].sub_keys == ("audit.files",)
    assert features.PAGE_BY_KEY["orders"].label == "资源" and features.label_of("orders.export") == "导出订单 / 合同"
    assert features.ALWAYS == {"settings"}


@every_row("key, ok", [
    ("*", True), ("orders", True), ("orders.export", True), ("orders.*", True),
    ("Orders", False), ("orders.", False), ("orders..x", False), (".x", False), ("orders.Export", False),
    ("a b", False), ("", False), (None, False), ("orders.export.x", False),
])
def test_key_shape(key, ok):
    assert features.valid_key(key) is ok


def test_expand_and_compact_round_trip():
    assert features.expand(["*"]) == set(features.ALL_KEYS)
    assert features.compact(features.ALL_KEYS) == ["*"]
    orders = features.PAGE_BY_KEY["orders"]
    got = features.expand(["orders.*"])
    assert got == {"orders", *orders.sub_keys, "settings"}
    assert features.compact(got) == ["orders.*"]
    part = features.expand(["orders", "orders.new", "format", "format.xlsx", "todos"])
    assert "orders.export" not in part and "todos" in part
    assert features.compact(part) == ["todos", "orders", "orders.new", "format", "format.xlsx"]
    # 设置那一页本身谁都收不走、不存；勾了它的子功能才存
    assert features.compact({"settings"}) == []
    assert features.compact({"settings", "settings.model"}) == ["settings", "settings.model"]
    assert features.compact({"settings", *features.PAGE_BY_KEY["settings"].sub_keys}) == ["settings.*"]
    assert features.expand(["no.such", "orders.nope", "kb.*"]) == {"settings", "kb", *features.PAGE_BY_KEY["kb"].sub_keys}
    assert features.is_all(["*"]) and not features.is_all(["orders.*"])
    assert not features.known("no.such") and features.known("kb.*") and features.known("*")


# ---------------------------------------------------------------- ② 判据

def test_everyone_without_a_role_has_everything():
    for who in (Identity("本机", "admin", "standalone"), Identity("", "basic", "cache"),
                Identity("boss", "admin", "cloud", "jxqc", caps=(), role="外协人员", features=("orders",)),
                Identity("n", "pro", "cloud", "jxqc", caps=())):
        assert not features.restricted(who)
        assert features.allowed("format", who) and features.allowed("format.dxf", who)
        assert features.hidden_keys(who) == ()
        assert features.first_page(who) == "home"
    assert features.role_name(Identity("boss", "admin", "cloud", "jxqc", caps=(), role="营运")) == "营运"
    assert features.role_name(Identity("本机", "admin", "standalone")) == ""


def test_a_role_limited_to_the_orders_page():
    who = _ident("orders.*")
    assert features.restricted(who)
    assert features.allowed("orders", who) and features.allowed("orders.export", who)
    assert features.allowed("settings", who) and features.allowed("about", who)
    assert not features.allowed("format", who) and not features.allowed("format.xlsx", who)
    assert not features.allowed("kb.pages", who) and not features.allowed("dict", who)
    assert features.allowed("deliver", who) and features.allowed("excel", who) and features.allowed("form", who)
    assert features.allowed("no.such.key", who), "目录外的东西不归岗位管"
    hidden = tuple(p.key for p in features.PAGES if not features.allowed(p.key, who))
    assert hidden == ("home", "todos", "audit", "chat", "format", "check", "pricing", "kb", "customers", "meetings", "shop",
                      "erp")
    assert features.first_page(who) == "orders"


def test_ai_audit_page_needs_one_of_its_two_tabs():
    """「AI审单」（2026-11-08）：页本身给了，还要「审几个文件」或资源页的「审单详情」至少一样能用才摆；外协（只有 orders）没有它。"""
    assert not features.allowed("audit", _ident("audit")), "两个页签都用不了：整页不摆"
    assert features.allowed("audit", _ident("audit", "audit.files"))
    assert features.allowed("audit", _ident("audit", "orders", "orders.inbox"))
    assert not features.allowed("audit.files", _ident("audit.files")), "子功能要先有它那一页"
    assert not features.allowed("audit", _ident("orders")), "外协岗位（只有资源页）看不到"
    assert features.allowed("audit", _ident("*")) and features.allowed("audit.files", _ident("*"))
    assert features.hidden_said("format") == "这个岗位用不了「整理」"
    assert features.hidden_said("dict") == "这个岗位用不了「知识库」"
    assert features.hidden_said("format.dxf") == "这个岗位用不了「转 DXF」"


def test_a_sub_feature_needs_its_page():
    who = _ident("orders.export", "format.xlsx", "format")
    assert not features.allowed("orders", who) and not features.allowed("orders.export", who)
    assert features.allowed("format", who) and features.allowed("format.xlsx", who)
    assert not features.allowed("format.pdf", who)
    assert features.first_page(who) == "format"
    # 一页都没有：落在设置
    assert features.first_page(_ident("orders.new")) == "settings"
    assert features.page_allowed("settings", _ident("orders.new"))


def test_ai_tool_groups_follow_the_pages(monkeypatch):
    who = _ident("orders.*", "chat", "chat.memory")
    assert features.group_allowed("orders", who) and not features.group_allowed("files", who)
    assert features.group_allowed("memory", who) and not features.group_allowed("rule_learn", who)
    assert features.group_allowed("no-such-group", who)
    assert not features.tool_allowed("web_search", who)
    assert features.tool_allowed("web_search", _ident("chat.*"))
    assert features.tool_allowed("create_order", who) and not features.tool_allowed("convert_file", who)
    assert features.tool_allowed("get_order", who), "常驻、没按功能管的工具照旧"


def test_access_page_only_for_admins(monkeypatch):
    monkeypatch.setattr(access_admin, "is_admin", lambda: False)
    assert not features.page_allowed("access", _ident())
    monkeypatch.setattr(access_admin, "is_admin", lambda: True)
    assert features.page_allowed("access", _ident("orders"))


def test_an_identity_that_cannot_be_read_is_not_restricted(monkeypatch):
    from bll.auth import service

    def boom(cfg=None):
        raise RuntimeError("认不出")

    monkeypatch.setattr(service, "current_identity", boom)
    assert features.allowed("format") and not features.restricted()


# ---------------------------------------------------------------- ③ 令牌

def test_tokens_without_a_role_are_byte_for_byte_the_same():
    plain = sign_gls1(_SECRET, "u", "pro", "jxqc", "2026-12-01T00:00:00", caps=[])
    assert sign_gls1(_SECRET, "u", "pro", "jxqc", "2026-12-01T00:00:00", caps=[], role=None, features=None) == plain
    got = verify_gls1(_SECRET, plain, now="2026-10-20T00:00:00")
    assert got["role"] == "" and got["features"] is None


def test_tokens_with_a_role_carry_r_and_f_in_order():
    token = sign_gls1(_SECRET, "u", "pro", "jxqc", _exp(), caps=[], limits=["kb.hidden"], people=["u:u=甲"],
                      role="外协人员", features=["orders.*"])
    got = verify_gls1(_SECRET, token)
    assert got["role"] == "外协人员" and got["features"] == ("orders.*",)
    b64 = token.split(".")[1]
    payload = json.loads(__import__("base64").urlsafe_b64decode(b64 + "=" * (-len(b64) % 4)))
    assert list(payload) == ["u", "m", "s", "e", "c", "l", "p", "r", "f"]
    # 岗位是「全部」的人照样写（账号服务那边只在有岗位时写；空串岗位名不写 r）
    got = verify_gls1(_SECRET, sign_gls1(_SECRET, "u", "pro", "jxqc", _exp(), caps=[], features=["*"]))
    assert got["role"] == "" and got["features"] == ("*",)


def test_current_identity_reads_the_role_from_the_signed_token(tmp_path):
    from bll.auth import service

    token = sign_gls1(_SECRET, "w", "pro", "jxqc", _exp(), caps=[], role="外协人员", features=["orders.*"])
    cred = tmp_path / "credential.json"
    cred.write_text(json.dumps({"token": token, "saved_at": datetime.now().isoformat(timespec="seconds")}),
                    encoding="utf-8")
    cfg = {"enabled": True, "cloud_secret": _SECRET, "server_id": "jxqc", "credential_path": str(cred),
           "cache_ttl_s": 86400}
    who = service.current_identity(cfg)
    assert who.role == "外协人员" and who.features == ("orders.*",)
    assert features.restricted(who) and not features.allowed("format", who)


def test_web_identity_carries_the_role():
    from web.server.glassauth import identity_from

    token = sign_gls1(_SECRET, "w", "pro", "jxqc", _exp(), caps=[], role="销售", features=["*"])
    web = identity_from(token, {"cloud_secret": _SECRET}, "jxqc")
    assert web.role == "销售" and web.features == ("*",)


# ---------------------------------------------------------------- ④ access_admin

def _members():
    return [
        Member("boss", "老板", "管理", True, ("kb.edit", "rules.edit", "kb.review"), (), None),
        Member("sales", "销售乙", "普通", False, (), (), None, role=(2, "销售"), features=("*",)),
        Member("out", "外协丙", "普通", False, (), (), None),
    ]


def test_members_parse_their_role():
    m = access_admin._member_of({"username": "a", "name": "甲", "membership_label": "普通", "fixed": False,
                                 "caps": [], "limits": [], "scope": None,
                                 "role": {"id": "3", "name": "外协人员"}, "features": ["orders.*"]})
    assert m.role == (3, "外协人员") and m.role_id == 3 and m.features == ("orders.*",)
    assert access_admin.role_text(m) == "外协人员"
    n = access_admin._member_of({"username": "b", "role": None, "features": None})
    assert n.role is None and n.features is None and access_admin.role_text(n) == access_admin.ROLE_NONE
    assert access_admin.role_text(_members()[0]) == access_admin.SCOPE_ALL
    assert "岗位" in access_admin.member_columns() and access_admin.member_columns()[3] == "岗位"
    assert [k for k, _zh in access_admin.SEGMENTS] == ["people", "roles", "folders", "shop"]   # 车间 2026-12-09


def test_changing_a_role_is_a_change_and_is_sent(monkeypatch):
    from bll.auth import caps_admin

    monkeypatch.setattr(caps_admin, "_session", lambda base_url=None: ("http://acct.test", "s" * 40, ""))
    before, after = _members(), _members()
    roles = [Role(2, "销售", ("*",)), Role(3, "外协人员", ("orders.*",), members=("out",), builtin=True)]
    access_admin.set_role(after[2], roles[1])
    access_admin.set_role(after[1], None)
    access_admin.set_role(after[0], roles[1])          # 管理员那一行不改
    assert after[0].role is None
    assert access_admin.changes(before, after) == [("sales", {"role": None}), ("out", {"role": 3})]
    assert access_admin.role_choices(roles) == [(None, access_admin.ROLE_NONE), (2, "销售"), (3, "外协人员")]

    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request.method, request.url.path, json.loads(request.content or b"null")))
        return httpx.Response(200, json={"member": {}})

    said = access_admin.save_many(access_admin.changes(before, after), transport=httpx.MockTransport(handler))
    assert said.startswith("已保存 2 人的权限。")
    assert sent == [("POST", "/api/auth/access", {"username": "sales", "role": None}),
                    ("POST", "/api/auth/access", {"username": "out", "role": 3})]


@pytest.fixture
def acct(monkeypatch):
    from bll.auth import caps_admin

    monkeypatch.setattr(caps_admin, "_session", lambda base_url=None: ("http://acct.test", "s" * 40, ""))
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        calls.append((request.method, request.url.path, body))
        if request.headers.get("X-Token") != "s" * 40:
            return httpx.Response(401)
        if request.method == "GET" and request.url.path == "/api/auth/access/roles":
            return httpx.Response(200, json={"roles": [
                {"id": 1, "name": "营运", "features": ["*"], "builtin": True, "members": ["ops"]},
                {"id": 3, "name": "外协人员", "features": ["orders.*"], "builtin": True, "members": [],
                 "outsourcer": True},
                {"id": "x", "name": "坏的"},
            ]})
        if request.method == "POST" and request.url.path == "/api/auth/access/roles":
            if body.get("name") == "营运":
                return httpx.Response(400, json={"detail": "已经有一个叫「营运」的岗位"})
            return httpx.Response(200, json={"role": {"id": 9, **body, "members": []}})
        if request.method == "PUT" and request.url.path == "/api/auth/access/roles/3":
            return httpx.Response(200, json={"role": {"id": 3, "name": body.get("name", "外协人员"),
                                                      "features": body.get("features", ["orders.*"]), "members": []}})
        if request.method == "DELETE" and request.url.path == "/api/auth/access/roles/1":
            return httpx.Response(400, json={"detail": "「营运」上还有 1 个人，没有删"})
        if request.method == "DELETE" and request.url.path == "/api/auth/access/roles/3":
            return httpx.Response(200, json={"deleted": 3})
        return httpx.Response(404)

    return httpx.MockTransport(handler), calls


def test_role_requests(acct):
    transport, calls = acct
    roles, said = access_admin.list_roles(transport=transport)
    assert said == "" and [(r.id, r.name, r.builtin, r.members) for r in roles] == \
        [(1, "营运", True, ("ops",)), (3, "外协人员", True, ())]
    assert roles[0].is_all() and not roles[1].is_all()
    assert roles[1].outsourcer and not roles[0].outsourcer
    assert access_admin.role_features_text(roles[0]) == access_admin.ROLE_ALL
    assert access_admin.role_features_text(roles[1]) == "资源"
    assert access_admin.role_features_text(Role(5, "x", ("orders", "orders.new", "kb.*", "todos"))) == \
        "待办、资源（1 项）、知识库"

    role, said = access_admin.create_role("  生产线  ", ["orders.*", "bad key", "format", "format", "*"], transport=transport)
    assert said == "" and role.id == 9 and role.name == "生产线"
    assert calls[-1] == ("POST", "/api/auth/access/roles",
                         {"name": "生产线", "features": ["orders.*", "format", "*"], "outsourcer": False})
    role, said = access_admin.create_role("营运", ["*"], transport=transport)
    assert role is None and said == "已经有一个叫「营运」的岗位"
    role, said = access_admin.create_role("   ", ["*"], transport=transport)
    assert role is None and said == access_admin.ROLE_NAME_EMPTY

    role, said = access_admin.update_role(3, features=["orders.*", "format.*"], transport=transport)
    assert said == "" and role.features == ("orders.*", "format.*")
    assert calls[-1] == ("PUT", "/api/auth/access/roles/3", {"features": ["orders.*", "format.*"]})
    role, said = access_admin.update_role(3, transport=transport)
    assert role is None and said == access_admin.NO_CHANGE
    role, said = access_admin.update_role(3, outsourcer=True, transport=transport)
    assert said == "" and calls[-1] == ("PUT", "/api/auth/access/roles/3", {"outsourcer": True})

    assert access_admin.delete_role(1, transport=transport) == (False, "「营运」上还有 1 个人，没有删")
    assert access_admin.delete_role(3, transport=transport) == (True, "")


def test_role_changed_only_names_what_changed():
    before = Role(3, "外协人员", ("orders.*",))
    assert access_admin.role_changed(before, "外协人员", before.granted()) == {}
    assert access_admin.role_changed(before, "外协", before.granted()) == {"name": "外协"}
    diff = access_admin.role_changed(before, "", before.granted() | {"format", "format.xlsx"})
    assert diff == {"features": ["orders.*", "format", "format.xlsx"]}
    diff = access_admin.role_changed(before, "外协人员", set(features.ALL_KEYS))
    assert diff == {"features": ["*"]}
    assert access_admin.role_changed(before, "外协人员", before.granted(), outsourcer=False) == {}
    assert access_admin.role_changed(before, "外协人员", before.granted(), outsourcer=True) == {"outsourcer": True}
