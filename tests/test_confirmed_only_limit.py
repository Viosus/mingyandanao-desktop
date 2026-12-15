# -*- coding: utf-8 -*-
"""按人按公司的限制「只看标过信息收集完全的订单文件夹」（2026-10-20，`bll/auth/limits.py`；2026-10-24 订单状态按阶段重做，
判据改成 `limits.visible_sql`：标过「信息收集完全」的（complete / supplemented:N / 旧码里确认过的那几种）都看得见）。

由来：用户「给王德石建立一个锦绣前程的账号，给到的权限是pro，然后他有一条特殊规则：只能看到被标记已确认的
云文件夹」；拍板「新建键对他灰掉」。限制随 gls1 令牌下发在 `l`（账号服务 `server/limits.py`）。

锁：
- 令牌有 `l` / 没有 `l`；没有限制的人令牌逐字节同改动前；登录请求带 `client_version`；
- 判据：单机、没登录、admin 一律没有限制，否则看 `l`；`current_identity` 取签过名的令牌里的；
- 资源页列文件夹、文件（含「所有文件」）、按单列文件、所属订单那一格、选择器、任务单筛选、Ctrl+K、
  AI 按号找单 / 按编号读文件 / 找文件 / 最近文件、底栏计数——都只认已确认的单；没有限制时一样不少；
- 他看不见的单照实说「不在你能看的范围里」，真没有的照旧说「没有找到」；
- 新建订单文件夹：业务层拦下，资源页、首页卡片、眼睛小窗那三颗键灰着；设置页摆一行「限制」。
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.auth import limits  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.auth.tokens import sign_gls1, verify_gls1  # noqa: E402
from tests.every_row import every_row

_app = QApplication.instance() or QApplication([])

_SECRET = "company-secret-not-real"
LIMITED = Identity("czwds", "pro", "cloud", "jxqc", caps=(), limits=(limits.CONFIRMED_ONLY,))
FREE = Identity("czzhy", "pro", "cloud", "jxqc", caps=())


def _exp(days: int = 30) -> str:
    return (datetime.now() + timedelta(days=days)).isoformat(timespec="seconds")


@pytest.fixture
def as_user(monkeypatch):
    def use(ident):
        monkeypatch.setattr(limits, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
    return use


# ---------------------------------------------------------------- 令牌与判据

def test_token_carries_limits_only_when_there_are_some():
    plain = sign_gls1(_SECRET, "u", "pro", "jxqc", "2026-12-01T00:00:00", caps=[])
    assert sign_gls1(_SECRET, "u", "pro", "jxqc", "2026-12-01T00:00:00", caps=[], limits=[]) == plain
    assert verify_gls1(_SECRET, plain, now="2026-10-20T00:00:00")["limits"] == ()
    got = verify_gls1(_SECRET, sign_gls1(_SECRET, "u", "pro", "jxqc", _exp(), caps=[],
                                         limits=[limits.CONFIRMED_ONLY]))
    assert got["limits"] == (limits.CONFIRMED_ONLY,) and got["caps"] == ()


@every_row("ident, want", [
    (Identity("本机", "admin", "standalone", limits=(limits.CONFIRMED_ONLY,)), False),
    (Identity("", "basic", "cache", limits=(limits.CONFIRMED_ONLY,)), False),
    (Identity("boss", "admin", "cloud", "jxqc", limits=(limits.CONFIRMED_ONLY,)), False),
    (FREE, False),
    (LIMITED, True),
    (Identity("x", "basic", "cloud", "jxqc", limits=(limits.CONFIRMED_ONLY,)), True),
])
def test_judgement(ident, want):
    assert limits.confirmed_only(ident) is want
    assert limits.held(ident) == ((limits.CONFIRMED_ONLY,) if want else ())


def test_an_identity_that_cannot_be_read_has_no_limit(monkeypatch):
    from bll.auth import service

    def boom(cfg=None):
        raise RuntimeError("认不出")

    monkeypatch.setattr(service, "current_identity", boom)
    assert limits.confirmed_only() is False


def test_current_identity_reads_limits_from_the_signed_token(tmp_path, monkeypatch):
    import bll.auth.service as service

    conf = {"enabled": True, "base_url": "http://106.15.230.133", "timeout_s": 5, "cloud_secret": _SECRET,
            "server_id": "jxqc", "credential_path": str(tmp_path / "credential.json")}
    monkeypatch.setattr(service, "load_auth_config", lambda: dict(conf))
    token = sign_gls1(_SECRET, "czwds", "pro", "jxqc", _exp(), caps=[], limits=[limits.CONFIRMED_ONLY])
    # 凭证文件自述没有限制：以令牌为准
    cred = {"token": token, "session_token": "s" * 40, "username": "czwds", "membership": "admin",
            "server_id": "jxqc", "saved_at": datetime.now().isoformat(timespec="seconds"), "limits": []}
    (tmp_path / "credential.json").write_text(json.dumps(cred), encoding="utf-8")
    ident = service.current_identity()
    assert ident.limits == (limits.CONFIRMED_ONLY,) and limits.confirmed_only(ident)


def test_login_reports_the_client_version():
    from bll.auth.service import login_payload
    from bll.version import VERSION

    body = login_payload("czwds", "pw")
    assert body == {"username": "czwds", "password": "pw", "client": "desktop", "client_version": VERSION}


# ---------------------------------------------------------------- 库：一单已确认、一单草稿、一单已报价

@pytest.fixture
def lib(tmp_path):
    from bll.store import db

    conn = db.connect(str(tmp_path / "lim.db"))
    ids = {}
    for key, no, status in (("ok", "JX-OK", "complete"), ("draft", "JX-DRAFT", "collecting"),
                            ("quoted", "JX-QUOTED", "quoted"), ("supp", "JX-SUPP", "supplemented:2")):
        ids[key] = conn.execute(
            "INSERT INTO orders(order_no, customer, project_name, status, order_date) VALUES(?,?,?,?,?)",
            (no, "甲客户", f"项目{key}", status, "2026-10-01")).lastrowid
    files = {}
    for key, oid in (("ok", ids["ok"]), ("draft", ids["draft"]), ("loose", None)):
        files[key] = conn.execute(
            "INSERT INTO files(sha256, src_path, kind, doc_kind, order_id) VALUES(?,?,?,?,?)",
            (f"sha-{key}", f"D:/x/{key}料单.xls", "xls", "material_list", oid)).lastrowid
    # 一份没挂单号、只经任务单挂在已确认那一单上的文件；一份同时挂在草稿单（自己）与已确认单（经任务单）上的
    files["via_sheet"] = conn.execute(
        "INSERT INTO files(sha256, src_path, kind, doc_kind) VALUES('sha-v','D:/x/任务单.pdf','pdf','task_sheet')"
    ).lastrowid
    files["both"] = conn.execute(
        "INSERT INTO files(sha256, src_path, kind, doc_kind, order_id) VALUES('sha-b','D:/x/两边.pdf','pdf',"
        "'task_sheet',?)", (ids["draft"],)).lastrowid
    for fid, task_no in ((files["via_sheet"], "T-OK"), (files["both"], "T-OK2")):
        conn.execute("INSERT INTO task_sheets(order_id, file_id, task_no, customer) VALUES(?,?,?,?)",
                     (ids["ok"], fid, task_no, "甲客户"))
    conn.execute("INSERT INTO task_sheets(order_id, task_no, customer) VALUES(?,?,?)",
                 (ids["draft"], "T-DRAFT", "乙客户"))
    conn.commit()
    yield conn, ids, files
    conn.close()


def test_folders_and_files_follow_the_limit(lib, as_user):
    from bll.store import customer_overview as co
    from bll.store.order_filter import LedgerFilter

    conn, ids, files = lib
    as_user(FREE)
    assert {o["id"] for o in co.list_orders(conn, LedgerFilter())} == set(ids.values())
    assert len(co._files(conn, LedgerFilter(), [], 100)) == 5
    as_user(LIMITED)
    # 标过「信息收集完全」的都看得见：旧码已报价也算，信息N次补充完成也算
    assert {o["id"] for o in co.list_orders(conn, LedgerFilter())} == {ids["ok"], ids["quoted"], ids["supp"]}
    # 「所有文件」：只列挂在已确认那一单上的（自己挂的 / 经任务单挂的 / 两边都挂的），没归档的与草稿单的不列
    shown = {f["id"]: f for f in co._files(conn, LedgerFilter(), [], 100)}
    assert set(shown) == {files["ok"], files["via_sheet"], files["both"]}
    # 所属订单那一格不写他看不见的单
    assert shown[files["both"]]["order_label"].startswith("JX-OK") and "DRAFT" not in shown[files["both"]]["order_label"]
    assert {r["id"] for r in co.order_file_rows(conn, ids["ok"])} == {files["ok"], files["via_sheet"], files["both"]}
    # 草稿单名下只剩那份同时挂在已确认单上的（看不见的单本来就到不了这里：入口全按已确认的单给编号）
    assert [r["id"] for r in co.order_file_rows(conn, ids["draft"])] == [files["both"]]
    # 按编号读：没归档的不拦（他刚放进对话的），只挂在看不见的单上的拦
    assert co.hidden_file_ids(conn, files.values()) == {files["draft"]}
    as_user(FREE)
    assert co.hidden_file_ids(conn, files.values()) == set()


def test_pickers_task_sheets_and_counts(lib, as_user):
    from bll.store import order_filter, order_ops, stores

    conn, ids, _files = lib
    as_user(LIMITED)
    assert {o["id"] for o in order_ops.orders_for_selector(conn, [])} == {ids["ok"], ids["quoted"], ids["supp"]}
    assert {r["task_no"] for r in order_filter.filter_task_sheets(conn)} == {"T-OK", "T-OK2"}
    assert order_filter.locate_task_sheet(conn, "T-DRAFT") == (0, None)
    lf = order_filter.resolve_filters(conn, order_no="JX-")
    assert lf.order_ids == (ids["ok"], ids["quoted"], ids["supp"])
    assert stores.order_stats_text(conn) == "订单 3 个，任务单 2 张，文件 3 份"
    as_user(FREE)
    assert stores.order_stats_text(conn) == "订单 4 个，任务单 3 张，文件 5 份"


def test_finding_an_order_by_number_says_why(lib, as_user):
    from bll.store.order_ops import find_order, find_visible_order, missing_order_said

    conn, ids, _files = lib
    as_user(LIMITED)
    assert find_visible_order(conn, "JX-OK")["id"] == ids["ok"]
    assert find_visible_order(conn, "JX-DRAFT") is None
    assert find_order(conn, "JX-DRAFT") is not None, "查重那一个不筛"
    assert missing_order_said(conn, "JX-DRAFT") == \
        "订单号「JX-DRAFT」那一单不在你能看的范围里（只看标过信息收集完全的订单文件夹）"
    assert missing_order_said(conn, "JX-NONE", "。") == "没有找到订单号「JX-NONE」。"


def test_ai_tools_follow_the_limit(lib, as_user):
    from bll.ai import file_tools, library_tools, tools

    conn, ids, files = lib
    as_user(LIMITED)
    assert "不在你能看的范围里" in tools._order_files(conn, {"order_no": "JX-DRAFT"})
    path, said, fid = tools._library_file(conn, {"file_id": files["draft"]})
    assert path == "" and "看不到的订单文件夹" in said and fid == files["draft"]
    found = json.loads(library_tools.search_files(conn, {}))
    assert {r["file_id"] for r in found["文件"]} == {files["ok"], files["via_sheet"], files["both"]}
    recent = json.loads(file_tools.recent_files(conn, {}))
    listed = json.dumps(recent, ensure_ascii=False)
    assert "draft料单" not in listed and "loose料单" not in listed and "ok料单" in listed
    assert "不在你能看的范围里" in tools._update_order_field(
        conn, {"order_no": "JX-DRAFT", "field": "project_name", "value": "改"})
    assert "T-DRAFT" not in tools._query_task_sheets(conn, {"keyword": "T-"})
    assert "T-DRAFT" not in tools._get_task_sheet(conn, {"order_no": "JX-DRAFT"})


def test_quick_search_follows_the_limit(lib, as_user):
    from bll.search import quick

    conn, ids, files = lib
    as_user(LIMITED)
    assert {h.title for h in quick._orders(conn, "JX", 10)} == {"项目ok", "项目quoted", "项目supp"}
    names = {h.title for h in quick._files(conn, "料单", 10)}
    assert names == {"ok料单.xls"}
    assert {h.title for h in quick._customers(conn, "客户", 10)} == {"甲客户"}
    as_user(FREE)
    assert len(quick._orders(conn, "JX", 10)) == 4


def test_creating_a_folder_is_refused(lib, as_user):
    from bll.store import order_ops

    conn, _ids, _files = lib
    as_user(LIMITED)
    with pytest.raises(ValueError, match="只看标过信息收集完全的订单文件夹，不能新建"):
        order_ops.create_order(conn, customer="甲客户", order_no="JX261001001")
    assert conn.execute("SELECT COUNT(*) FROM orders WHERE order_no = 'JX261001001'").fetchone()[0] == 0
    as_user(FREE)
    order_ops.create_order(conn, customer="甲客户", order_no="JX261001001")


# ---------------------------------------------------------------- 界面

def test_new_folder_keys_are_greyed_and_settings_says_so(monkeypatch, tmp_path, as_user):
    from activity.eye_new_folder import NewFolderPanel
    from activity.home_activity import HomeActivity
    from activity.orders_activity import OrdersActivity
    from bll.store import db as db_mod

    real = db_mod.connect
    path = str(tmp_path / "ui.db")
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    as_user(LIMITED)
    orders = OrdersActivity()
    orders.on_enter({})
    assert not orders._new_order_btn.isEnabled()          # noqa: SLF001
    home = HomeActivity()
    home.available_pages = ("orders", "format", "customers")     # 壳层建好页面之后给的那份
    home.rebuild_actions()
    card = home._qa_cards["new_order_folder"]             # noqa: SLF001
    assert not card.isEnabled()
    panel = NewFolderPanel()
    panel.show()
    assert not panel._create_btn.isEnabled()              # noqa: SLF001
    as_user(FREE)
    orders.on_enter({})
    assert orders._new_order_btn.isEnabled()              # noqa: SLF001
    home.refresh()
    assert card.isEnabled()
    panel.hide()
    panel.show()
    assert panel._create_btn.isEnabled()                  # noqa: SLF001
    for w in (orders, home, panel):
        w.deleteLater()


def test_settings_shows_the_limit(monkeypatch):
    from activity import settings_activity

    monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: LIMITED)
    monkeypatch.setattr("bll.auth.service.load_auth_config", lambda: {"enabled": True})
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda cfg=None: True)
    rows = dict(settings_activity.SettingsActivity._account_rows())    # noqa: SLF001
    assert rows["限制"] == "只看标过信息收集完全的订单文件夹"
    monkeypatch.setattr("bll.auth.service.current_identity", lambda cfg=None: FREE)
    assert "限制" not in dict(settings_activity.SettingsActivity._account_rows())    # noqa: SLF001
