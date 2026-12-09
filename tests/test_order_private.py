# -*- coding: utf-8 -*-
"""订单文件夹「不公开」（2026-12-08，`bll/store/order_private.py`、`bll/auth/limits.py`）。

由来：用户「订单文件夹创建以后可以选择不公开，只有自己可见，可以随时调整成公开」；拍板「只有自己（管理员也看不到）」
「只有建的人能改」。

锁：
- 建的时候勾「不公开」：只有自己列得出来，同事、管理员都列不出、按号找不到、按编号问看不见，找不到时说「建的人没有公开」；
- 只有建的人能改成不公开（认不出是谁建的、别人建的都改不成），只有主人能改回公开；每改一次记一笔更改记录；
- 文件跟着走：只挂在别人不公开的文件夹上的文件看不见；没归档的、同时挂在看得见的单上的照样看得见；
- 与「只看收集完全」「文件夹范围」一起管；单机不拼；外协人员照发给他的那几份看；
- 更改记录列全库那一路剔掉别人不公开的那几单；权限管理页「文件夹」那一段也不列；
- 拼进 SQL 的账号不认引号（绝不拼进去）。
"""

from __future__ import annotations

import pytest

from bll.auth import limits
from bll.auth.service import Identity
from bll.store import order_private as op

OWNER = Identity("czzhy", "pro", "cloud", "jxqc", caps=())
MATE = Identity("czlq", "pro", "cloud", "jxqc", caps=())
ADMIN = Identity("boss", "admin", "cloud", "jxqc")
SOLO = Identity("", "admin", "standalone", "")
CONFIRMED = Identity("czwds", "pro", "cloud", "jxqc", caps=(), limits=(limits.CONFIRMED_ONLY,))
OUTSOURCER = Identity("wx01", "basic", "cloud", "jxqc", caps=(), limits=(limits.SHARED_ONLY,))


@pytest.fixture
def as_user(monkeypatch):
    from bll.auth import caps

    def use(ident):
        monkeypatch.setattr(limits, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.store.changelog.actor_name",
                            lambda: f"{ident.username or '本机'}@机器")
    return use


@pytest.fixture
def lib(tmp_path):
    from bll.store import db

    conn = db.connect(str(tmp_path / "private.db"))
    ids = {}
    for key, actor, status in (("mine", "czzhy@机器", "complete"),
                               ("mate", "czlq@网页", "complete"),
                               ("plugin", "张浩雨（czzhy）-erp-extension", "complete"),
                               ("anon", "ERP 助手插件", "complete"),
                               ("phone", "czzhy@手机", "collecting")):
        oid = conn.execute("INSERT INTO orders(order_no, customer, project_name, status) VALUES(?,?,?,?)",
                           (f"JX-{key.upper()}", "甲客户", f"项目{key}", status)).lastrowid
        ids[key] = oid
        conn.execute("INSERT INTO change_log(actor, action, entity_kind, entity_id, order_id) VALUES(?,?,?,?,?)",
                     (actor, "create_order", "order", oid, oid))
    files = {}
    for key, oid in ids.items():
        files[key] = conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind, order_id) VALUES(?,?,?,?,?)",
                                  (f"sha-{key}", f"D:/x/{key}.xls", "xls", "material_list", oid)).lastrowid
    files["loose"] = conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind) VALUES(?,?,?,?)",
                                  ("sha-loose", "D:/x/loose.pdf", "pdf", "other")).lastrowid
    conn.commit()
    yield conn, ids, files
    conn.close()


def _listed(conn):
    from bll.store import customer_overview as co
    from bll.store.order_filter import LedgerFilter

    return {o["project_name"][2:] for o in co.list_orders(conn, LedgerFilter())}


def test_creator_is_read_from_the_create_record(lib):
    conn, ids, _f = lib
    assert op.creators(conn, ids.values()) == {ids["mine"]: "czzhy", ids["mate"]: "czlq",
                                               ids["plugin"]: "czzhy", ids["phone"]: "czzhy"}
    for actor, want in (("czzhy@网页", "czzhy"), ("张浩雨-erp-extension", ""), ("本机@机器", ""),
                        ("李群", ""), ("a'b@x", "")):
        assert op.creator_of_actor(actor) == want, actor


def test_only_the_creator_can_hide_and_only_the_owner_can_show(lib, as_user):
    conn, ids, _f = lib
    as_user(MATE)
    with pytest.raises(ValueError, match="不是你建的"):
        op.set_private(conn, ids["mine"], True, "czlq")
    with pytest.raises(ValueError, match="认不出"):
        op.set_private(conn, ids["anon"], True, "czlq")
    as_user(OWNER)
    assert op.set_private(conn, ids["mine"], True, "czzhy") == op.CHANGED_PRIVATE_SAID
    assert op.owner_of(conn, ids["mine"]) == "czzhy"
    assert op.set_private(conn, ids["mine"], True, "czzhy") == op.ALREADY_PRIVATE_SAID + "。"
    # 插件（登录过的）与手机建的，也认得出是他建的
    op.set_private(conn, ids["plugin"], True, "czzhy")
    op.set_private(conn, ids["phone"], True, "CZZHY")
    assert set(op.owners(conn)) == {ids["mine"], ids["plugin"], ids["phone"]}
    as_user(MATE)
    with pytest.raises(ValueError, match="不是你设成不公开"):
        op.set_private(conn, ids["mine"], False, "czlq")
    as_user(OWNER)
    assert op.set_private(conn, ids["mine"], False, "czzhy") == op.CHANGED_PUBLIC_SAID
    assert op.owner_of(conn, ids["mine"]) == ""
    logs = conn.execute("SELECT field, old_value, new_value FROM change_log WHERE order_id = ? AND field = ?",
                        (ids["mine"], op.FIELD)).fetchall()
    assert [(r["old_value"], r["new_value"]) for r in logs] == [("公开", "不公开"), ("不公开", "公开")]


def test_a_private_folder_is_only_seen_by_its_owner_not_even_admin(lib, as_user):
    from bll.store import customer_overview as co
    from bll.store import order_ops, stores
    from bll.store.order_filter import LedgerFilter

    conn, ids, files = lib
    as_user(OWNER)
    op.set_private(conn, ids["mine"], True, "czzhy")
    everything = {"mine", "mate", "plugin", "anon", "phone"}
    assert _listed(conn) == everything
    for who in (MATE, ADMIN):
        as_user(who)
        assert _listed(conn) == everything - {"mine"}
        assert order_ops.find_visible_order(conn, "JX-MINE") is None
        assert order_ops.missing_order_said(conn, "JX-MINE") == \
            "订单号「JX-MINE」那一单不在你能看的范围里（建的人没有公开）"
        assert limits.can_see(conn, {"id": ids["mine"]}) is False
        assert ids["mine"] not in {o["id"] for o in order_ops.orders_for_selector(conn, [])}
        assert limits.visible_order_ids(conn, ids.values()) == set(ids.values()) - {ids["mine"]}
        shown = {f["id"] for f in co._files(conn, LedgerFilter(), [], 100)}
        assert files["mine"] not in shown and files["mate"] in shown
        # 没归档的照样列得出来（NULL 那一格：只要有一份别人的不公开文件夹，原先整个列不出）
        assert files["loose"] in shown
        assert {r["id"] for r in conn.execute(
            f"SELECT f.id FROM files f WHERE {limits.files_where('f')}").fetchall()} == set(files.values()) - {files["mine"]}
        assert co.hidden_file_ids(conn, files.values()) == {files["mine"]}
        assert stores.order_stats_text(conn).startswith("订单 4 个")
    # 单机：库是这台机器自己的，不拼
    as_user(SOLO)
    assert limits.orders_where() == ""
    assert _listed(conn) == everything


def test_a_file_also_in_a_visible_folder_stays_visible(lib, as_user):
    from bll.store import customer_overview as co

    conn, ids, files = lib
    as_user(OWNER)
    op.set_private(conn, ids["mine"], True, "czzhy")
    # mate 那一单的合同引用着 mine 名下那份文件：经五路并集也挂在看得见的单上
    conn.execute("INSERT INTO contracts(order_id, file_id) VALUES(?, ?)", (ids["mate"], files["mine"]))
    conn.commit()
    as_user(MATE)
    assert co.hidden_file_ids(conn, files.values()) == set()


def test_works_with_confirmed_only_and_leaves_outsourcers_alone(lib, as_user):
    from bll.store import file_shares

    conn, ids, files = lib
    as_user(OWNER)
    op.set_private(conn, ids["mine"], True, "czzhy")
    as_user(CONFIRMED)
    assert _listed(conn) == {"mate", "plugin", "anon"}           # 收集中的 phone 本来就看不见
    assert limits.hidden_tail() == "不在你能看的范围里（只看标过信息收集完全的订单文件夹）"
    # 外协：主人发给他的照样看得见（撤要主人在「外协」页签撤）
    as_user(OWNER)                                               # 主人看得见这一单、也就挑得到这份文件
    ok, said = file_shares.set_shares(conn, ids["mine"], [files["mine"]], ["wx01"], ident=ADMIN)
    assert ok, said
    as_user(OUTSOURCER)
    assert limits.private_applies() is False
    assert ids["mine"] in limits.visible_order_ids(conn, ids.values())


def test_creating_a_private_folder(lib, as_user):
    from bll.store import order_ops

    conn, _ids, _f = lib
    as_user(OWNER)
    oid, _no = order_ops.create_order(conn, customer="乙客户", project_name="私单", private=True)
    assert op.owner_of(conn, oid) == "czzhy"
    assert op.state(conn, oid, "czzhy")["can_toggle"] is True
    as_user(MATE)
    assert "私单" not in {o for o in _listed(conn)}
    assert oid not in limits.visible_order_ids(conn, [oid])
    assert op.state(conn, oid, "czlq") == {"private": True, "owner": "czzhy", "can_toggle": False,
                                           "why": op.NOT_OWNER_SAID}
    as_user(SOLO)
    with pytest.raises(ValueError, match="没有登录公司账号"):
        order_ops.create_order(conn, customer="丙客户", private=True)
    assert conn.execute("SELECT COUNT(*) FROM orders WHERE customer = '丙客户'").fetchone()[0] == 0


def test_global_change_log_and_access_page_skip_hidden_folders(lib, as_user):
    from bll.auth import access_admin
    from bll.store import changelog

    conn, ids, _f = lib
    as_user(OWNER)
    op.set_private(conn, ids["mine"], True, "czzhy")
    changelog.record(conn, action="kb_page_add", entity_kind="knowledge_page", entity_id=1)   # 没挂单的照列
    as_user(ADMIN)
    logs = changelog.list_changes(conn, hidden_orders=limits.private_hidden_sub())
    assert ids["mine"] not in {r["order_id"] for r in logs}
    assert any(r["order_id"] is None for r in logs)
    assert ids["mine"] not in {r["id"] for r in access_admin.folder_rows(conn)["rows"]}
    as_user(OWNER)
    assert ids["mine"] in {r["order_id"] for r in changelog.list_changes(
        conn, hidden_orders=limits.private_hidden_sub())}


def test_states_for_several_folders_at_once(lib, as_user):
    conn, ids, _f = lib
    as_user(OWNER)
    op.set_private(conn, ids["mine"], True, "czzhy")
    got = op.states(conn, ids.values(), "czzhy")
    assert got[ids["mine"]]["private"] is True and got[ids["mine"]]["can_toggle"] is True
    assert got[ids["mate"]] == {"private": False, "owner": "", "can_toggle": False, "why": op.NOT_CREATOR_SAID}
    assert got[ids["anon"]]["why"] == op.UNKNOWN_CREATOR_SAID
    assert got[ids["plugin"]]["can_toggle"] is True
    assert op.states(conn, ids.values(), "") [ids["mate"]]["why"] == op.NOT_LOGGED_IN_SAID
    assert {k: v for k, v in op.states(conn, [ids["mine"]], "czlq").items()} == {
        ids["mine"]: {"private": True, "owner": "czzhy", "can_toggle": False, "why": op.NOT_OWNER_SAID}}


def test_quotes_in_the_account_never_reach_the_sql():
    assert "'" not in op.others_sub("a'b").replace(f"'{op.FORM_KEY}'", "")
    assert op.norm_user("a'b") == "" and op.norm_user(" CZzhy ") == "czzhy"
    assert "LOWER(title)" not in op.others_sub("")      # 认不出是谁：谁的不公开都看不见
