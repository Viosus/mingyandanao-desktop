# -*- coding: utf-8 -*-
"""文件夹可见范围 + 看不到知识库 / AI 规则（2026-11-01 权限管理，`bll/auth/limits.py`、`bll/store/folder_people.py`）。

由来：用户「给工厂的管理员做一个权限管理系统，管理所有业务人员和营运人员的访问权限：每一个人能看到和多少人相关的
云文件夹」「能否看到公司知识库和 ai 规则也是需要做权限管理的」。拍板：和谁相关 = 更改记录里谁建的、谁往里放过文件
∪ 管理员指定；认不出和谁相关的，有范围的人看不见；知识库与规则「只管看」。

锁：
- actor 的几种写法认成哪几个人（电脑版、网页版、插件新老两种、只写姓名的、认不出的）；
- `visible_sql` 拼出来的 SQL 与 Python 这一边的 `matches` 在同一批 actor 上逐个一致（SQLite 真跑）；
- 列文件夹 / 文件 / 选择器 / 按号找单 / 统计都照范围；admin、没范围的人一单不少；与「只看收集完全」两样一起管；
- 只算「建 / 放文件」那几种动作，别的动作（补号、改状态）不算；管理员指定的人算；认不出的单有范围的人看不见；
- 看不见的单照实说范围（「只看和自己及另外 N 个人相关的」）；
- 看不到知识库 / AI 规则就没有对应的维护权限；
- 令牌 `p`：None 不写、空列表照写；网页版的身份带着范围。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

import pytest

from bll.auth import caps, limits
from bll.auth.service import Identity
from bll.auth.tokens import sign_gls1, verify_gls1
from bll.store import folder_people as fp
from tests.every_row import every_row

_SECRET = "company-secret-not-real"
SELF_ONLY = Identity("czzhy", "pro", "cloud", "jxqc", caps=(), scope=("u:czzhy=张浩雨",))
WITH_OTHERS = Identity("czlq", "pro", "cloud", "jxqc", caps=(), scope=("u:czlq=李群", "n:祝振欣", "u:czzd=张迪"))
FREE = Identity("czzyf", "pro", "cloud", "jxqc", caps=())
ADMIN = Identity("boss", "admin", "cloud", "jxqc", scope=("u:boss",))
BOTH = Identity("czwds", "pro", "cloud", "jxqc", caps=(), limits=(limits.CONFIRMED_ONLY,),
                scope=("u:czwds=王德石", "n:祝振欣"))


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(limits, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    return use


# ---------------------------------------------------------------- 认人

@every_row("actor, want", [
    ("czzhy@liniuniuの电脑", ["u:czzhy"]),
    ("czzhy@网页", ["u:czzhy"]),
    ("张浩雨（czzhy）-erp-extension", ["u:czzhy", "n:张浩雨"]),
    ("张浩雨（czzhy）-ERP 助手插件", ["u:czzhy", "n:张浩雨"]),
    ("祝振欣-erp-extension", ["n:祝振欣"]),
    ("刘植莹-ERP 助手插件", ["n:刘植莹"]),
    ("李群", ["n:李群"]),
    ("zhanghaoyu-erp-extension", ["n:zhanghaoyu"]),
    ("ERP 助手插件", []), ("erp-extension", []), ("测试-ERP 助手插件", []),
    ("本机@DESKTOP-9LVP2UL", []), ("", []), ("@x", []),
    ("a'b@机器", []),                       # 账号里带引号：不认（绝不拼进 SQL）
])
def test_people_of_actor(actor, want):
    assert fp.people_of_actor(actor) == want


def test_entries_expand_to_keys():
    assert fp.split_entry("u:czzhy=张浩雨") == ("u:czzhy", "张浩雨")
    assert fp.split_entry("u:czzhy") == ("u:czzhy", "")
    assert fp.split_entry("n:祝振欣") == ("n:祝振欣", "祝振欣")
    assert fp.split_entry("u:czzhy=张'雨") == ("", "")
    assert fp.split_entry("x:1") == ("", "")
    assert fp.expand_entries(["u:czzhy=张浩雨", "n:张浩雨", "bad", "u:czlq"]) == ["u:czzhy", "n:张浩雨", "u:czlq"]


def test_sql_and_python_agree_on_every_actor(tmp_path):
    """同一批 actor、同一批人：`visible_sql` 在 SQLite 上挑出来的单，与 `matches` 判的一个不差。"""
    from bll.store import db

    actors = ["czzhy@机器", "czzhy@网页", "czzhy2@机器", "xczzhy@机器", "张浩雨（czzhy）-erp-extension",
              "张浩雨（czzhy）-ERP 助手插件", "张浩雨-erp-extension", "张浩雨", "张浩雨二", "祝振欣-erp-extension",
              "祝振欣（czzx）-erp-extension", "ERP 助手插件", "本机@机器", "李群", "李群-ERP 助手插件", "czlq@网页"]
    conn = db.connect(str(tmp_path / "agree.db"))
    try:
        for i, actor in enumerate(actors, start=1):
            conn.execute("INSERT INTO orders(id, order_no) VALUES(?, ?)", (i, f"JX{i}"))
            conn.execute("INSERT INTO change_log(actor, action, entity_kind, order_id) VALUES(?,?,?,?)",
                         (actor, "import_file", "file", i))
        conn.commit()
        for people in (["u:czzhy"], ["n:张浩雨"], ["u:czzhy", "n:张浩雨"], ["n:祝振欣"], ["n:李群", "u:czlq"],
                       ["u:czzx"], ["n:没这个人"]):
            got = {int(r["id"]) for r in conn.execute(f"SELECT id FROM orders WHERE {fp.visible_sql(people)}")}
            want = {i for i, a in enumerate(actors, start=1) if fp.matches(a, people)}
            assert got == want, people
        assert conn.execute(f"SELECT COUNT(*) FROM orders WHERE {fp.visible_sql([])}").fetchone()[0] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------- 库：八单，谁建的 / 谁放过文件各不一样

@pytest.fixture
def lib(tmp_path):
    from bll.store import db

    conn = db.connect(str(tmp_path / "scope.db"))
    ids = {}
    plan = (
        ("own_desktop", "czzhy@liniuniuの电脑", "create_order", "complete"),
        ("own_plugin_new", "张浩雨（czzhy）-erp-extension", "import_file", "collecting"),
        ("own_plugin_old", "张浩雨-erp-extension", "import_file", "complete"),
        ("zhu", "祝振欣-erp-extension", "import_file", "complete"),
        ("anonymous", "ERP 助手插件", "import_file", "complete"),
        ("only_numbered", "czzhy@liniuniuの电脑", "assign_order_no", "complete"),   # 补号不算「和他相关」
        ("manual", "ERP 助手插件", "import_file", "complete"),                     # 认不出，管理员指定给祝振欣
        ("liqun", "李群", "move_file", "complete"),
    )
    for key, actor, action, status in plan:
        oid = conn.execute("INSERT INTO orders(order_no, customer, project_name, status) VALUES(?,?,?,?)",
                           (f"JX-{key.upper()}", "甲客户", f"项目{key}", status)).lastrowid
        ids[key] = oid
        conn.execute("INSERT INTO change_log(actor, action, entity_kind, entity_id, order_id) VALUES(?,?,?,?,?)",
                     (actor, action, "order", oid, oid))
    files = {}
    for key, oid in ids.items():
        files[key] = conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind, order_id) VALUES(?,?,?,?,?)",
                                  (f"sha-{key}", f"D:/x/{key}.xls", "xls", "material_list", oid)).lastrowid
    conn.commit()
    fp.set_manual(conn, [ids["manual"]], ["n:祝振欣"])
    yield conn, ids, files
    conn.close()


def _listed(conn):
    from bll.store import customer_overview as co
    from bll.store.order_filter import LedgerFilter

    return {o["project_name"][2:] for o in co.list_orders(conn, LedgerFilter())}


def test_folders_follow_the_scope(lib, as_user):
    conn, ids, _files = lib
    as_user(FREE)
    assert _listed(conn) == set(k for k in ids)
    as_user(ADMIN)
    assert _listed(conn) == set(k for k in ids), "管理员恒全部"
    as_user(SELF_ONLY)
    assert _listed(conn) == {"own_desktop", "own_plugin_new", "own_plugin_old"}
    as_user(WITH_OTHERS)
    assert _listed(conn) == {"zhu", "manual", "liqun"}
    # 只看收集完全 + 范围：两样一起管
    as_user(BOTH)
    assert _listed(conn) == {"zhu", "manual"}
    with_draft = dict(ids)
    conn.execute("UPDATE orders SET status = 'collecting' WHERE id = ?", (with_draft["zhu"],))
    conn.commit()
    assert _listed(conn) == {"manual"}


def test_files_pickers_and_counts_follow_the_scope(lib, as_user):
    from bll.store import customer_overview as co
    from bll.store import order_ops, stores
    from bll.store.order_filter import LedgerFilter

    conn, ids, files = lib
    as_user(WITH_OTHERS)
    shown = {f["id"] for f in co._files(conn, LedgerFilter(), [], 100)}
    assert shown == {files["zhu"], files["manual"], files["liqun"]}
    assert {o["id"] for o in order_ops.orders_for_selector(conn, [])} == {ids["zhu"], ids["manual"], ids["liqun"]}
    assert stores.order_stats_text(conn) == "订单 3 个，任务单 0 张，文件 3 份"
    assert co.hidden_file_ids(conn, files.values()) == {files[k] for k in ids if k not in ("zhu", "manual", "liqun")}
    assert limits.visible_order_ids(conn, ids.values()) == {ids["zhu"], ids["manual"], ids["liqun"]}
    assert limits.can_see(conn, {"id": ids["zhu"]}) is True
    assert limits.can_see(conn, {"id": ids["anonymous"]}) is False
    as_user(FREE)
    assert co.hidden_file_ids(conn, files.values()) == set()
    assert limits.can_see(conn, {"id": ids["anonymous"]}) is True


def test_finding_a_hidden_order_says_the_scope(lib, as_user):
    from bll.store.order_ops import find_visible_order, missing_order_said

    conn, ids, _files = lib
    as_user(WITH_OTHERS)
    assert find_visible_order(conn, "JX-zhu")["id"] == ids["zhu"]
    assert find_visible_order(conn, "JX-anonymous") is None
    assert missing_order_said(conn, "JX-anonymous") == \
        "订单号「JX-anonymous」那一单不在你能看的范围里（只看和自己及另外 2 个人相关的订单文件夹）"
    as_user(SELF_ONLY)
    assert limits.hidden_said() == "这一单不在你能看的范围里（只看和自己相关的订单文件夹）"
    as_user(BOTH)
    assert limits.hidden_tail() == \
        "不在你能看的范围里（只看标过信息收集完全的订单文件夹；只看和自己及另外 1 个人相关的订单文件夹）"
    as_user(FREE)
    assert limits.hidden_tail() == "不在你能看的范围里"


def test_a_scoped_person_can_create_and_then_sees_the_new_folder(lib, as_user, monkeypatch):
    from bll.store import changelog, order_ops

    conn, _ids, _files = lib
    as_user(SELF_ONLY)
    monkeypatch.setattr(changelog, "actor_name", lambda: "czzhy@测试机")
    oid, _no = order_ops.create_order(conn, customer="乙客户", project_name="新项目")
    assert limits.visible_order_ids(conn, [oid]) == {oid}


def test_manual_people_write_and_clear(lib, as_user):
    conn, ids, _files = lib
    row = conn.execute("SELECT values_json FROM form_drafts WHERE form_key = ? AND order_id = ?",
                       (fp.FORM_KEY, ids["manual"])).fetchone()
    assert json.loads(row["values_json"]) == {"people": ["n:祝振欣"]}
    log = conn.execute("SELECT action, field, new_value FROM change_log WHERE order_id = ? ORDER BY id DESC LIMIT 1",
                       (ids["manual"],)).fetchone()
    assert (log["action"], log["field"]) == ("update_order_field", "相关的人")
    assert fp.set_manual(conn, [ids["manual"]], ["n:祝振欣"]) == 0, "没变就不写"
    assert fp.set_manual(conn, [ids["manual"], ids["anonymous"]], ["u:czzhy", "n:张'坏"]) == 2
    assert fp.manual_people(conn, [ids["manual"], ids["anonymous"]]) == {ids["manual"]: ["u:czzhy"],
                                                                         ids["anonymous"]: ["u:czzhy"]}
    as_user(SELF_ONLY)
    assert {"manual", "anonymous"} <= _listed(conn)
    assert fp.set_manual(conn, [ids["manual"], ids["anonymous"]], []) == 2
    assert conn.execute("SELECT COUNT(*) FROM form_drafts WHERE form_key = ?", (fp.FORM_KEY,)).fetchone()[0] == 0


def test_order_people_reads_both_halves(lib):
    conn, ids, _files = lib
    got = fp.order_people(conn)
    assert got[ids["own_plugin_new"]] == (["u:czzhy", "n:张浩雨"], [])
    assert got[ids["manual"]] == ([], ["n:祝振欣"])
    assert ids["anonymous"] not in got and ids["only_numbered"] not in got
    assert set(fp.seen_names(conn)) == {"u:czzhy", "n:张浩雨", "n:祝振欣", "n:李群"}


# ---------------------------------------------------------------- 看不到知识库 / AI 规则

def test_hidden_views_take_the_matching_caps_away(as_user):
    full = ("kb.edit", "rules.edit", "kb.review")
    as_user(Identity("a", "pro", "cloud", "jxqc", caps=full, limits=(limits.KB_HIDDEN,)))
    assert not limits.can_view_kb() and limits.can_view_rules()
    assert caps.granted() == ("rules.edit", "kb.review")
    as_user(Identity("a", "pro", "cloud", "jxqc", caps=full, limits=(limits.KB_HIDDEN, limits.RULES_HIDDEN)))
    assert caps.granted() == ()
    as_user(Identity("boss", "admin", "cloud", "jxqc", caps=(), limits=(limits.KB_HIDDEN, limits.RULES_HIDDEN)))
    assert limits.can_view_kb() and limits.can_view_rules() and caps.granted() == caps.CAPS
    as_user(Identity("本机", "admin", "standalone"))
    assert limits.can_view_kb() and limits.can_view_rules()


# ---------------------------------------------------------------- 令牌

def _exp(days: int = 30) -> str:
    return (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds")


def test_token_people_round_trip():
    plain = sign_gls1(_SECRET, "u", "pro", "jxqc", "2026-12-01T00:00:00", caps=[])
    assert sign_gls1(_SECRET, "u", "pro", "jxqc", "2026-12-01T00:00:00", caps=[], people=None) == plain
    assert verify_gls1(_SECRET, plain, now="2026-10-20T00:00:00")["people"] is None
    got = verify_gls1(_SECRET, sign_gls1(_SECRET, "u", "pro", "jxqc", _exp(), caps=[], people=[]))
    assert got["people"] == ()
    got = verify_gls1(_SECRET, sign_gls1(_SECRET, "u", "pro", "jxqc", _exp(), caps=[], people=["u:u=甲", "n:乙"]))
    assert got["people"] == ("u:u=甲", "n:乙")


def test_current_identity_and_web_identity_carry_the_scope(tmp_path, monkeypatch):
    from bll.auth import service
    from web.server.glassauth import identity_from

    token = sign_gls1(_SECRET, "czzhy", "pro", "jxqc", _exp(), caps=[], people=["u:czzhy=张浩雨"])
    cred = tmp_path / "credential.json"
    cred.write_text(json.dumps({"token": token, "saved_at": datetime.now().isoformat(timespec="seconds")}),
                    encoding="utf-8")
    cfg = {"enabled": True, "cloud_secret": _SECRET, "server_id": "jxqc", "credential_path": str(cred),
           "cache_ttl_s": 86400}
    who = service.current_identity(cfg)
    assert who.scope == ("u:czzhy=张浩雨",)
    assert limits.scope_people(who) == ("u:czzhy=张浩雨",)
    web = identity_from(token, {"cloud_secret": _SECRET}, "jxqc")
    assert web.scope == ("u:czzhy=张浩雨",)


def test_orders_where_takes_a_table_prefix_for_the_phone_server(as_user):
    """手机端服务端自己写 `erpf_` 表名（2026-11-01「手机照同一套过滤」）：子查询里的表名带上前缀，电脑版留空不带。"""
    as_user(WITH_OTHERS)
    plain = limits.orders_where("o")
    assert "FROM change_log" in plain and "FROM form_drafts" in plain
    pre = limits.orders_where("o", prefix="erpf_")
    assert "FROM erpf_change_log" in pre and "FROM erpf_form_drafts" in pre and "o.id IN" in pre

