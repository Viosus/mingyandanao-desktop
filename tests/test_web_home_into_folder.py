# -*- coding: utf-8 -*-
"""网页版首页会话框「收入文件夹」（2026-11-05，同电脑版 `home_activity._into_folder`，判据 `bll/formats/to_folder.py`）。

钉的是：键名与菜单那两项由 `/api/shell` 交（电脑版 `format_text` 同一份字），不能新建的账号第二项空着；
「追加进已有」挑一单那一扇不摆第三颗键；`POST resources/into_folder` 把本机文件（暂存号）与库里的文件（编号）放进挑的那一单 /
新建的一单（后台），交回的话里没有服务器上的路径；库里的散件归过来、在别的文件夹里的不挪；看不见的文件一份都不放；
岗位用不了「导入资料」的人 403。不经过整理页那一道门（岗位用不了「整理」照样能收）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from tests.test_web_format import _logged_in, _seed_order, _upload, _wait_job, app  # noqa: E402,F401


def _files_of(oid: int) -> list[str]:
    from bll.store import db

    conn = db.connect()
    try:
        return sorted(Path(r["src_path"]).name for r in conn.execute(
            "SELECT src_path FROM files WHERE order_id = ?", (int(oid),)))
    finally:
        conn.close()


def _loose_file(name: str, order_id: int | None = None) -> int:
    from bll.store import db

    conn = db.connect()
    try:
        fid = conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind) VALUES(?,?,?,?)",
                           (order_id, f"sha-{name}", f"D:/外面/{name}", "material")).lastrowid
        conn.commit()
        return int(fid)
    finally:
        conn.close()


def _run(app, client, h, body):
    started = client.post("/api/resources/into_folder", json=body, headers=h).json()
    assert "job_id" in started, started
    job = _wait_job(app, started["job_id"])
    assert job.state == "done", job.error
    return job.result


def test_the_shell_hands_over_the_key_and_both_menu_items(app, monkeypatch):
    from bll.auth import limits
    from bll.widgets import format_text as ft

    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/shell").json()["into_folder"]
        assert got == {"name": ft.INTO_FOLDER, "existing": ft.INTO_EXISTING, "new": ft.TO_FOLDER_NEW,
                       "nothing": ft.TO_FOLDER_NOTHING}
        monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: True)
        assert client.get("/api/shell").json()["into_folder"]["new"] == ""


def test_the_existing_picker_has_no_third_key_and_new_only_has_the_form(app):
    from bll.widgets import format_text as ft

    oid = _seed_order()
    client, _h = _logged_in(app)
    with client:
        existing = client.get("/api/resources/into_folder", params={"what": "existing"}).json()
        new = client.get("/api/resources/into_folder", params={"what": "new"}).json()
    assert existing["title"] == ft.TO_FOLDER_TITLE and existing["confirm"] == ft.TO_FOLDER_CONFIRM
    assert existing["skip"] == "" and "new" not in existing
    assert [r["id"] for r in existing["rows"]] == [oid]
    assert new["rows"] == [] and new["new"]["title"] == ft.NEW_FOLDER_TITLE
    # 2026-12-08 起登录了公司账号的人多一格「不公开」勾选框（`order_private.py`）
    from bll.widgets import folder_text as _fo

    assert [f["label"] for f in new["new"]["fields"]] == [label for _k, label in ft.NEW_FOLDER_FIELDS] + [_fo.PRIVATE_CHECK]
    assert new["new"]["fields"][-1].get("check") is True


def test_local_and_library_files_go_into_the_picked_folder(app, tmp_path):
    oid = _seed_order()
    loose = _loose_file("散件料单.xls")
    client, h = _logged_in(app)
    with client:
        token = _upload(client, h, '下单资料.txt', '需方 冠鲁'.encode('utf-8'))
        out = _run(app, client, h, {"tokens": [token], "library": [{"id": loose, "name": "散件料单.xls"}],
                                    "order_id": oid})
    assert out["ok"] and out["order"]["order_id"] == oid
    assert _files_of(oid) == ["下单资料.txt", "散件料单.xls"]
    assert str(tmp_path) not in str(out) and "\\web\\users\\" not in str(out) and "/web/users/" not in str(out)


def test_a_file_in_another_folder_is_not_moved(app):
    from bll.widgets import format_text as ft

    oid = _seed_order()
    from bll.store import db

    conn = db.connect()
    other = conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)",
                         ("JX261027002", "另一家", "complete")).lastrowid
    conn.commit()
    conn.close()
    elsewhere = _loose_file("别家的合同.pdf", order_id=int(other))
    client, h = _logged_in(app)
    with client:
        out = _run(app, client, h, {"library": [{"id": elsewhere, "name": "x"}], "order_id": oid})
    assert out["ok"]
    assert ft.to_folder_elsewhere(["别家的合同.pdf"]) in out["said"]
    assert _files_of(oid) == [] and _files_of(int(other)) == ["别家的合同.pdf"]


def test_into_a_new_folder(app):
    client, h = _logged_in(app)
    with client:
        token = _upload(client, h, '聊天记录.txt', b'7 days')
        out = _run(app, client, h, {"tokens": [token], "new_order": {
            "customer": "首页新建客户", "order_no": "", "project_name": "六号楼",
            "order_date": "2026-11-05", "delivery_date": ""}})
    assert out["ok"] and out["said"].startswith("已新建一单（订单号未提供）。")
    assert _files_of(out["order"]["order_id"]) == ["聊天记录.txt"]


def test_nothing_happens_without_files_or_a_folder(app):
    from bll.widgets import format_text as ft

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        empty = client.post("/api/resources/into_folder", json={"order_id": oid}, headers=h).json()
        nowhere = client.post("/api/resources/into_folder", json={"library": [{"id": 1}]}, headers=h).json()
    assert empty == {"said": ft.TO_FOLDER_NOTHING, "ok": False}
    assert nowhere == {"said": ft.TO_FOLDER_NO_TARGET, "ok": False}


def test_files_the_account_cannot_see_are_not_put_anywhere(app, monkeypatch):
    from bll.store import customer_overview

    oid = _seed_order()
    loose = _loose_file("看不见的.xls")
    monkeypatch.setattr(customer_overview, "hidden_file_ids", lambda conn, ids: {int(i) for i in ids})
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/resources/into_folder", json={"library": [{"id": loose}], "order_id": oid},
                          headers=h)
    assert got.status_code == 400 and "没有放进去" in got.json()["detail"]
    assert _files_of(oid) == []


def test_a_role_without_import_gets_403_but_does_not_need_the_format_page(app, monkeypatch):
    from web.server import features as fx

    oid = _seed_order()
    real = fx.allowed
    client, h = _logged_in(app)
    with client:
        token = _upload(client, h, '甲.txt', b'x')
        monkeypatch.setattr(fx, "allowed", lambda key, ident=None: key != "format" and real(key, ident))
        ok = _run(app, client, h, {"tokens": [token], "order_id": oid})
        monkeypatch.setattr(fx, "allowed", lambda key, ident=None: key != "orders.import" and real(key, ident))
        denied = client.post("/api/resources/into_folder", json={"order_id": oid}, headers=h)
        listing = client.get("/api/resources/into_folder")
    assert ok["ok"] and _files_of(oid) == ["甲.txt"]
    assert denied.status_code == 403 and listing.status_code == 403
