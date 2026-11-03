# -*- coding: utf-8 -*-
"""外协（2026-11-02，`bll/store/file_shares.py`、`bll/auth/limits.SHARED_ONLY`、`bll/auth/caps.SHARE_OUT`）。

由来：用户「制作一个外协管理界面，让用户可以把指定的云文件夹里的指定文件变得"外协人员可见"……在外协人员的界面里，他只能在
资源界面看到被允许看到的文件夹和文件，也只能使用这一个功能……把文件发给外协的动作不是所有人可以做，所以这是一个可管理的权限」。

锁：
- 哪份文件发给了谁：一人一文件一行写进 form_drafts（零 DDL）、整份换、收回、记更改记录；不在这一单名下的文件不给发；
  没有「外发给外协」权限写不了；账号形状不对一个字不拼进 SQL；
- 外协人员：列文件夹只列发给他的文件所在的那几单、列文件只列那几份（含资源页那条路与「所有文件」）、按编号读别的文件说不在范围里、
  文件夹范围与只看收集完全对他不再看；不能新建 / 导入 / 删；没有明言AI；自己恒没有「外发给外协」；
- 员工：判据与改之前一字不变（没有限制的人一单一份都不少；有范围的人照旧五路并集）；
- 令牌：`l` 里带 files.shared_only 就是外协，`c` 里带 files.share_out 就能外发；admin 恒能外发；
- 侧栏那一项的 key 与名字。
"""

from __future__ import annotations

import pytest

from bll.auth import caps, limits
from bll.auth.service import Identity
from bll.store import file_shares as fs

OUT = Identity("wx", "basic", "cloud", "jxqc", caps=(), limits=(limits.SHARED_ONLY,))
OUT2 = Identity("wx2", "basic", "cloud", "jxqc", caps=(), limits=(limits.SHARED_ONLY,))
SHARER = Identity("czzhy", "pro", "cloud", "jxqc", caps=(caps.SHARE_OUT,))
PLAIN = Identity("czlq", "pro", "cloud", "jxqc", caps=())
ADMIN = Identity("boss", "admin", "cloud", "jxqc")
SCOPED_SHARER = Identity("czzd", "pro", "cloud", "jxqc", caps=(caps.SHARE_OUT,), scope=("u:czzd=张迪",))


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(limits, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: ident)
    return use


@pytest.fixture
def lib(tmp_path):
    from bll.store import db

    conn = db.connect(str(tmp_path / "shares.db"))
    ids, files = {}, {}
    for key in ("a", "b", "c"):
        oid = conn.execute("INSERT INTO orders(order_no, customer, project_name, status) VALUES(?,?,?,?)",
                           (f"JX-{key.upper()}", "甲客户", f"项目{key}", "collecting")).lastrowid
        ids[key] = int(oid)
        conn.execute("INSERT INTO change_log(actor, action, entity_kind, entity_id, order_id) VALUES(?,?,?,?,?)",
                     ("czzd@机器", "create_order", "order", oid, oid))
        for n in (1, 2):
            fid = conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind, order_id) VALUES(?,?,?,?,?)",
                               (f"sha-{key}{n}", f"D:/x/{key}{n}.pdf", "pdf", "customer_source", oid)).lastrowid
            files[f"{key}{n}"] = int(fid)
    # 一份经任务单挂在 b 单上的文件（五路并集的另一路）
    fid = conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind) VALUES(?,?,?,?)",
                       ("sha-bt", "D:/x/bt.pdf", "pdf", "task_sheet")).lastrowid
    files["bt"] = int(fid)
    conn.execute("INSERT INTO task_sheets(order_id, file_id, task_no) VALUES(?,?,?)", (ids["b"], fid, "JX-B"))
    conn.commit()
    yield conn, ids, files
    conn.close()


# ---------------------------------------------------------------- 写

def test_set_shares_writes_rows_and_a_change_log(lib, as_user):
    conn, ids, files = lib
    as_user(SHARER)
    ok, said = fs.set_shares(conn, ids["a"], [files["a1"], files["a2"]], ["wx", "wx2"], said_people="外协王、外协李")
    assert ok and said == "已把 2 份文件发给 2 个外协。"
    assert fs.shares_of_order(conn, ids["a"]) == {files["a1"]: ["wx", "wx2"], files["a2"]: ["wx", "wx2"]}
    rows = conn.execute("SELECT form_key, order_id, title FROM form_drafts ORDER BY id").fetchall()
    assert [r["form_key"] for r in rows] == [f"outsource-share:wx:{files['a1']}", f"outsource-share:wx2:{files['a1']}",
                                             f"outsource-share:wx:{files['a2']}", f"outsource-share:wx2:{files['a2']}"]
    assert all(r["order_id"] == ids["a"] for r in rows) and rows[0]["title"] == "wx"
    log = conn.execute("SELECT action, field, new_value, note FROM change_log WHERE order_id = ? AND action LIKE 'share%'",
                       (ids["a"],)).fetchone()
    assert (log["action"], log["field"], log["new_value"], log["note"]) == ("share_files", "外协可见", "外协王、外协李", "2 份文件")
    # 整份换：只留 wx；一份都不动的再存一次 = 没有改动
    ok, said = fs.set_shares(conn, ids["a"], [files["a1"]], ["wx"])
    assert ok and said == "已把 1 份文件发给 1 个外协。"
    assert fs.shares_of_order(conn, ids["a"]) == {files["a1"]: ["wx"], files["a2"]: ["wx", "wx2"]}
    assert fs.set_shares(conn, ids["a"], [files["a1"]], ["wx"]) == (True, "没有改动。")
    # 收回
    ok, said = fs.set_shares(conn, ids["a"], [files["a1"], files["a2"]], [])
    assert ok and said == "已收回 2 份文件的外协可见。"
    assert fs.shares_of_order(conn, ids["a"]) == {}
    assert conn.execute("SELECT COUNT(*) AS n FROM change_log WHERE action = 'unshare_files'").fetchone()["n"] == 1


def test_set_shares_refuses_outsiders_bad_users_and_people_without_the_cap(lib, as_user):
    conn, ids, files = lib
    as_user(SHARER)
    assert fs.set_shares(conn, ids["a"], [files["b1"]], ["wx"]) == (False, "有 1 份文件不在这一单名下，没有改。")
    assert fs.set_shares(conn, ids["a"], [files["a1"]], ["wx", "a'b"]) == (False, "外协账号写得不对：a'b，没有改。")
    assert fs.set_shares(conn, ids["a"], [], ["wx"]) == (False, "没有改动。")
    # 经任务单挂在 b 上的那份也算 b 的
    assert fs.set_shares(conn, ids["b"], [files["bt"]], ["wx"])[0]
    as_user(PLAIN)
    assert fs.set_shares(conn, ids["a"], [files["a1"]], ["wx"]) == (False, "没有「外发给外协」权限，没有改。")
    as_user(OUT)
    assert fs.set_shares(conn, ids["a"], [files["a1"]], ["wx2"]) == (False, "没有「外发给外协」权限，没有改。")
    as_user(ADMIN)
    assert fs.set_shares(conn, ids["a"], [files["a1"]], ["wx2"])[0]
    assert conn.execute("SELECT COUNT(*) AS n FROM form_drafts").fetchone()["n"] == 2


def test_sql_never_takes_a_bad_username():
    assert fs.orders_sql("a'b") == "0 = 1" and fs.files_sql("x y") == "0 = 1"
    assert "'" not in fs.orders_sql("czzhy").replace("'outsource-share:czzhy:'", "")
    assert fs.parse_form_key("outsource-share:czzhy:12") == ("czzhy", 12)
    assert fs.parse_form_key("outsource-share:cz:zhy:12") is None and fs.parse_form_key("order-people") is None
    assert fs.clean_users(["wx", " wx ", "bad user", "wx2"]) == ["wx", "wx2"]


# ---------------------------------------------------------------- 外协人员看什么

def _listed(conn):
    from bll.store import customer_overview as co
    from bll.store.order_filter import LedgerFilter

    return {o["project_name"][2:] for o in co.list_orders(conn, LedgerFilter())}


def _files_listed(conn, order_id=None):
    from bll.store import customer_overview as co
    from bll.store.order_filter import LedgerFilter

    f = LedgerFilter(order_ids=(order_id,)) if order_id is not None else LedgerFilter()
    return {r["src_path"].rsplit("/", 1)[1][:-4] for r in co._files(conn, f, [], 50)}


def test_outsourcer_sees_only_shared_files_and_their_folders(lib, as_user):
    conn, ids, files = lib
    as_user(SHARER)
    fs.set_shares(conn, ids["a"], [files["a1"]], ["wx"])
    fs.set_shares(conn, ids["b"], [files["bt"]], ["wx", "wx2"])
    as_user(OUT)
    assert limits.is_outsourcer() and limits.restricted() and limits.read_only()
    assert _listed(conn) == {"a", "b"}
    assert _files_listed(conn) == {"a1", "bt"}
    assert _files_listed(conn, ids["a"]) == {"a1"}
    from bll.store import customer_overview as co

    assert {r["id"] for r in co.order_file_rows(conn, ids["a"])} == {files["a1"]}
    assert co.hidden_file_ids(conn, [files["a1"], files["a2"], files["c1"]]) == {files["a2"], files["c1"]}
    assert limits.hidden_tail() == "不在你能看的范围里（只看发给自己的文件）"
    assert co.hidden_file_said() == "这份文件在你看不到的订单文件夹里（只看发给自己的文件）"
    assert limits.visible_order_ids(conn, ids.values()) == {ids["a"], ids["b"]}
    assert not limits.can_see(conn, {"id": ids["c"], "status": "collecting"})
    as_user(OUT2)
    assert _listed(conn) == {"b"} and _files_listed(conn) == {"bt"}
    # 员工照旧一单一份都不少；有范围的人照旧按五路并集
    as_user(PLAIN)
    assert _listed(conn) == {"a", "b", "c"} and len(_files_listed(conn)) == 7
    as_user(SCOPED_SHARER)
    assert _listed(conn) == {"a", "b", "c"} and len(_files_listed(conn)) == 7


def test_outsourcer_cannot_write_or_chat(lib, as_user):
    conn, ids, files = lib
    as_user(OUT)
    from bll.sources import importer
    from bll.store import deletes, order_ops

    with pytest.raises(ValueError, match="外协人员"):
        order_ops.create_order(conn, customer="乙")
    with pytest.raises(ValueError, match="外协人员"):
        importer.import_paths(conn, ["D:/nowhere/x.pdf"])
    with pytest.raises(ValueError, match="外协人员"):
        importer.import_file(conn, "D:/nowhere/x.pdf")
    assert deletes.delete_files(conn, [files["a1"]]) == "这个账号是外协人员，只能看发给自己的文件，没有删。"
    assert deletes.delete_order(conn, ids["a"]).startswith("这个账号是外协人员")
    assert conn.execute("SELECT COUNT(*) AS n FROM files").fetchone()["n"] == 7
    assert not caps.has(caps.SHARE_OUT) and not caps.has(caps.KB_EDIT)
    events = []
    from bll.ai.chat_service import ChatService

    svc = ChatService.__new__(ChatService)
    assert svc.run_turn(1, "你好", lambda kind, payload: events.append((kind, payload))) is None
    assert events == [("error", "这个账号是外协人员，没有明言AI。")]
    as_user(PLAIN)
    limits.ensure_can_write()          # 员工不抛


@pytest.mark.parametrize("ident, outsourcer, sharer", [
    (OUT, True, False),
    (SHARER, False, True),
    (PLAIN, False, False),
    (ADMIN, False, True),
    (Identity("本机", "admin", "standalone", limits=(limits.SHARED_ONLY,)), False, True),
    (Identity("", "basic", "cache", limits=(limits.SHARED_ONLY,)), False, False),
    (Identity("boss", "admin", "cloud", "jxqc", limits=(limits.SHARED_ONLY,)), False, True),
])
def test_judgement(ident, outsourcer, sharer):
    assert limits.is_outsourcer(ident) is outsourcer
    assert caps.has(caps.SHARE_OUT, ident) is sharer


def test_tokens_and_labels():
    from bll.auth.tokens import sign_gls1, verify_gls1
    from bll.store.changelog import ACTION_ZH

    tok = sign_gls1("s", "wx", "basic", "jxqc", "2099-01-01T00:00:00", caps=[], limits=[limits.SHARED_ONLY])
    got = verify_gls1("s", tok, now="2026-11-02T00:00:00")
    assert got["limits"] == (limits.SHARED_ONLY,)
    tok = sign_gls1("s", "czzhy", "pro", "jxqc", "2099-01-01T00:00:00", caps=[caps.SHARE_OUT])
    assert verify_gls1("s", tok, now="2026-11-02T00:00:00")["caps"] == (caps.SHARE_OUT,)
    assert limits.LIMIT_LABELS[limits.SHARED_ONLY] == "外协人员（只看发给自己的文件）"
    assert caps.CAP_LABELS[caps.SHARE_OUT] == "外发给外协"
    assert ACTION_ZH["share_files"] == "发给外协" and ACTION_ZH["unshare_files"] == "收回外协可见"


def test_sidebar_key_and_label():
    from activity.nav_map import ADMIN_KEYS, NAV_CAPPED, SIDEBAR_KEYS, label_of, owner_of

    assert NAV_CAPPED == (("outsource", "外协管理", "users"),)
    assert ADMIN_KEYS == ("outsource", "access") and "outsource" not in SIDEBAR_KEYS
    assert owner_of("outsource") == "outsource" and label_of("outsource") == "外协管理"


def test_counts_and_lookups(lib, as_user):
    conn, ids, files = lib
    as_user(SHARER)
    fs.set_shares(conn, ids["a"], [files["a1"], files["a2"]], ["wx"])
    fs.set_shares(conn, ids["b"], [files["b1"]], ["wx2"])
    assert fs.shared_counts(conn, ids.values()) == {ids["a"]: 2, ids["b"]: 1}
    assert fs.orders_shared_to(conn, "wx") == [ids["a"]] and fs.orders_shared_to(conn, "nobody") == []
    assert fs.files_shared_to(conn, "wx") == {files["a1"], files["a2"]}
    assert fs.files_shared_to(conn, "wx", ids["b"]) == set()
    assert fs.forget_user(conn, "wx") == 2 and fs.shared_counts(conn, ids.values()) == {ids["b"]: 1}
