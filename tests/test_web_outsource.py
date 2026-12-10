# -*- coding: utf-8 -*-
"""网页版侧栏「外协管理」那一页（2026-11-02，`web/server/routers/outsource.py`；判据与写法在 `bll/store/file_shares`、
字与外协名单在 `bll/auth/outsource_admin`，电脑版同一份）。

- 只给有「外发给外协」权限的人（`bll/auth/caps.SHARE_OUT`）：别人进来接口一律 403 照实说一句；外协人员自己也是 403；
- 文件夹照这个人的限制列、各写着几份发出去了；点中一单列它的文件（五路并集，含本系统出的产物），每份写着发给了谁；
- 「外协可见…」整份换掉这几份的外协可见：写进 form_drafts（`file_shares.shares_of_order` 核）、记更改记录、说那一句；
  一个都不勾 = 收回；不在这一单名下的文件不发；不在本公司外协名单里的账号不发；
- 外协名单取不到时那一句放 `note`、文件夹照摆；看不见的单 404。
零联网：假账号服务（`web.server.testing`，多了 `GET /api/auth/access/outsourcers`）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"
DENIED = "没有「外发给外协」权限"


def _client(app, username, password):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def _app():
    app, fake = testing.make_app()
    fake.users["czzs"].name = "张三"                                                     # 普通员工，没有「外发给外协」
    fake.users["czfa"] = testing.FakeUser("pw3", name="发件人", caps=("files.share_out",))   # 能外发
    fake.users["czadm"] = testing.FakeUser("pw9", membership="admin", name="管理员", caps=None)
    fake.users["wx"] = testing.FakeUser("pw4", membership="basic", name="外协王", caps=(),
                                        limits=("files.shared_only",), outsourcer=True)
    fake.users["wx2"] = testing.FakeUser("pw5", membership="basic", name="外协李", caps=(),
                                         limits=("files.shared_only",), outsourcer=True)
    return app, fake


def _seed() -> tuple[dict, dict]:
    """两单：A 两份自己挂的文件 + 一份经任务单挂进来的；B 一份。"""
    from bll.store import db

    conn = db.connect()
    try:
        ids, files = {}, {}
        for key, no, project in (("A", "JX260901001", "一号楼"), ("B", "JX260902001", "二号楼")):
            ids[key] = int(conn.execute("INSERT INTO orders(order_no, customer, project_name, status) VALUES(?,?,?,?)",
                                        (no, "甲客户", project, "collecting")).lastrowid)
        for key, order_key, name, kind in (("a1", "A", "合同.pdf", "contract"), ("a2", "A", "料单.xls", "material_list"),
                                           ("b1", "B", "B的图.dxf", "drawing")):
            files[key] = int(conn.execute(
                "INSERT INTO files(order_id, sha256, src_path, doc_kind, customer) VALUES(?,?,?,?,?)",
                (ids[order_key], f"sha-{key}", f"D:/客户/{name}", kind, "甲客户")).lastrowid)
        files["at"] = int(conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES(?,?,?)",
                                       ("sha-at", "D:/客户/任务单.pdf", "task_sheet")).lastrowid)
        conn.execute("INSERT INTO task_sheets(order_id, file_id, task_no) VALUES(?,?,?)", (ids["A"], files["at"], "JX260901001"))
        conn.commit()
        return ids, files
    finally:
        conn.close()


def _share(client, csrf, oid, file_ids, usernames):
    return client.post("/api/outsource/share", json={"oid": oid, "file_ids": file_ids, "usernames": usernames},
                       headers={"X-CSRF-Token": csrf})


def test_without_the_cap_every_entry_is_403_in_one_sentence():
    app, _fake = _app()
    ids, files = _seed()
    plain, csrf = _client(app, "czzs", "pw")
    with plain:
        r = plain.get("/api/outsource")
        assert r.status_code == 403 and r.json()["detail"] == DENIED
        r = plain.get(f"/api/outsource/folder/{ids['A']}")
        assert r.status_code == 403 and r.json()["detail"] == DENIED
        r = _share(plain, csrf, ids["A"], [files["a1"]], ["wx"])
        assert r.status_code == 403 and r.json()["detail"] == DENIED


def test_an_outsourcer_cannot_enter_the_page():
    app, _fake = _app()
    ids, _files = _seed()
    out, _csrf = _client(app, "wx", "pw4")
    with out:
        r = out.get("/api/outsource")
        assert r.status_code == 403 and r.json()["detail"] == DENIED


def test_lists_folders_with_counts_and_the_outsourcer_roster():
    from bll.auth import outsource_admin as oa

    app, _fake = _app()
    ids, _files = _seed()
    sharer, _csrf = _client(app, "czfa", "pw3")
    with sharer:
        got = sharer.get("/api/outsource").json()
    assert got["columns"] == {"folders": list(oa.FOLDER_COLUMNS), "files": list(oa.FILE_COLUMNS)}
    assert got["texts"]["title"] == "外协管理" and got["texts"]["share"] == oa.SHARE_BTN
    rows = {r["id"]: r for r in got["folders"]}
    assert set(rows) == {ids["A"], ids["B"]}
    assert rows[ids["A"]]["order_no"] == "JX260901001" and rows[ids["A"]]["customer"] == "甲客户"
    assert rows[ids["A"]]["project_name"] == "一号楼" and rows[ids["A"]]["shared"] == 0 and rows[ids["A"]]["shared_text"] == ""
    assert [(o["username"], o["label"]) for o in got["outsourcers"]] == [("wx", "外协王"), ("wx2", "外协李")]
    assert got["note"] == "" and got["folder_note"] == "共 2 个订单文件夹，其中 0 个有发给外协的文件。"
    # 管理员恒能外发（caps.has：admin 全有）
    admin, _c = _client(app, "czadm", "pw9")
    with admin:
        assert admin.get("/api/outsource").status_code == 200


def test_reads_one_folder_with_every_file_and_who_sees_it():
    app, _fake = _app()
    ids, files = _seed()
    sharer, csrf = _client(app, "czfa", "pw3")
    with sharer:
        got = sharer.get(f"/api/outsource/folder/{ids['A']}").json()
        assert got["order_no"] == "JX260901001" and got["project_name"] == "一号楼"
        by_id = {f["id"]: f for f in got["files"]}
        assert set(by_id) == {files["a1"], files["a2"], files["at"]}, "经任务单挂进来的那一份也算这一单的"
        assert by_id[files["a1"]]["name"] == "合同.pdf" and by_id[files["a1"]]["doc_kind_zh"] == "合同"
        assert by_id[files["at"]]["doc_kind_zh"] == "任务单"
        assert all(f["shared_to"] == [] and f["shared_text"] == "" for f in got["files"])
        assert got["note"] == "共 3 份文件，其中 0 份发给了外协。"
        # 发给一个人之后那一列写着姓名
        assert _share(sharer, csrf, ids["A"], [files["a1"]], ["wx"]).json()["ok"] is True
        again = sharer.get(f"/api/outsource/folder/{ids['A']}").json()
        row = next(f for f in again["files"] if f["id"] == files["a1"])
        assert row["shared_to"] == ["wx"] and row["shared_text"] == "外协王"
        assert again["note"] == "共 3 份文件，其中 1 份发给了外协。"
        # 看不见的单（这里是没有的单）404 照实说
        r = sharer.get("/api/outsource/folder/99999")
        assert r.status_code == 404 and r.json()["detail"] == "这一单不在你能看的范围里"


def test_share_writes_form_drafts_records_it_and_says_so():
    from bll.store import db, file_shares

    app, _fake = _app()
    ids, files = _seed()
    sharer, csrf = _client(app, "czfa", "pw3")
    with sharer:
        got = _share(sharer, csrf, ids["A"], [files["a1"], files["a2"]], ["wx", "wx2"]).json()
        assert got["ok"] is True
        assert got["said"] == file_shares.SHARED_SAID.format(files=2, people=2) == "已把 2 份文件发给 2 个外协。"
        shared = {f["id"]: f for f in got["files"]}
        assert shared[files["a1"]]["shared_to"] == ["wx", "wx2"] and shared[files["a1"]]["shared_text"] == "外协王、外协李"
        assert shared[files["at"]]["shared_to"] == []
        assert got["note"] == "共 3 份文件，其中 2 份发给了外协。"
        # 左边那一列跟着变
        folders = {r["id"]: r for r in sharer.get("/api/outsource").json()["folders"]}
        assert folders[ids["A"]]["shared"] == 2 and folders[ids["A"]]["shared_text"] == "2 份"
        assert folders[ids["B"]]["shared"] == 0
    conn = db.connect()
    try:
        assert file_shares.shares_of_order(conn, ids["A"]) == {files["a1"]: ["wx", "wx2"], files["a2"]: ["wx", "wx2"]}
        logged = conn.execute("SELECT actor, field, new_value, note FROM change_log WHERE order_id = ? AND action = ?",
                              (ids["A"], file_shares.ACTION_SHARE)).fetchall()
        assert [(r["actor"], r["field"], r["new_value"], r["note"]) for r in logged] == [
            ("czfa@网页", "外协可见", "外协王、外协李", "2 份文件")]
    finally:
        conn.close()


def test_unshare_and_the_two_refusals():
    from bll.store import db, file_shares

    app, _fake = _app()
    ids, files = _seed()
    sharer, csrf = _client(app, "czfa", "pw3")
    with sharer:
        assert _share(sharer, csrf, ids["A"], [files["a1"], files["a2"]], ["wx"]).json()["ok"] is True
        # 收回：一个都不勾
        got = _share(sharer, csrf, ids["A"], [files["a1"]], []).json()
        assert got["ok"] is True and got["said"] == file_shares.UNSHARED_SAID.format(files=1)
        rows = {f["id"]: f for f in got["files"]}
        assert rows[files["a1"]]["shared_to"] == [] and rows[files["a2"]]["shared_to"] == ["wx"], "没点名的那一份不动"
        # 不在这一单名下的文件不发
        got = _share(sharer, csrf, ids["A"], [files["b1"]], ["wx"]).json()
        assert got["ok"] is False and got["said"] == file_shares.NOT_IN_ORDER_SAID.format(n=1)
        # 不是本公司外协的账号不发（czzs 是员工）
        got = _share(sharer, csrf, ids["A"], [files["a1"]], ["czzs"]).json()
        assert got["ok"] is False and got["said"] == "不是本公司的外协人员：czzs，没有改。"
    conn = db.connect()
    try:
        assert file_shares.shares_of_order(conn, ids["A"]) == {files["a2"]: ["wx"]}
        actions = [r["action"] for r in conn.execute(
            "SELECT action FROM change_log WHERE order_id = ? AND action IN (?, ?) ORDER BY id",
            (ids["A"], file_shares.ACTION_SHARE, file_shares.ACTION_UNSHARE)).fetchall()]
        assert actions == [file_shares.ACTION_SHARE, file_shares.ACTION_UNSHARE]
    finally:
        conn.close()


def test_folders_still_list_when_the_roster_cannot_be_fetched(monkeypatch):
    from bll.auth import outsource_admin as oa

    app, _fake = _app()
    ids, files = _seed()
    monkeypatch.setattr(oa, "list_outsourcers", lambda **_k: (None, "连不上账号服务。"))
    sharer, csrf = _client(app, "czfa", "pw3")
    with sharer:
        got = sharer.get("/api/outsource").json()
        assert got["note"] == "连不上账号服务。" and got["outsourcers"] == []
        assert {r["id"] for r in got["folders"]} == {ids["A"], ids["B"]}
        # 名单取不到：形状对的账号照旧收，名字照账号写
        shared = _share(sharer, csrf, ids["A"], [files["a1"]], ["wx"]).json()
        assert shared["ok"] is True
        assert next(f for f in shared["files"] if f["id"] == files["a1"])["shared_text"] == "wx"
