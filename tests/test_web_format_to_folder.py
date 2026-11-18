# -*- coding: utf-8 -*-
"""网页版整理页「放进云文件夹」（2026-11-02，同电脑版 `format_activity._on_to_folder`，判据 `bll/formats/to_folder.py`）。

钉的是：挑文件夹那一扇 `mode=pack` 换成这一套字（第三颗键「新建文件夹」、只看收集完全的账号不摆）并交回新建那一扇的几格；
`POST format/to_folder` 把框里的全部文件放进挑的那一单 / 新建的那一单（后台），交回的话里没有服务器上的路径；
框里一份都没有、没挑文件夹时什么都不做。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from tests.test_web_format import _add, _logged_in, _seed_order, _upload, _wait_job, app  # noqa: E402,F401


def _files_of(oid: int) -> list[str]:
    from bll.store import db

    conn = db.connect()
    try:
        return sorted(Path(r["src_path"]).name for r in conn.execute(
            "SELECT src_path FROM files WHERE order_id = ?", (int(oid),)))
    finally:
        conn.close()


def test_the_picker_in_pack_mode_says_the_to_folder_words(app):
    from bll.widgets import format_text as ft

    oid = _seed_order()
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/format/folders", params={"mode": "pack", "current": oid}).json()
    assert got["title"] == ft.TO_FOLDER_TITLE and got["confirm"] == ft.TO_FOLDER_CONFIRM
    assert got["skip"] == ft.TO_FOLDER_NEW and got["cancelled"] == ft.TO_FOLDER_CANCELLED
    assert [r["id"] for r in got["rows"]] == [oid]
    assert [f["label"] for f in got["new"]["fields"]] == [label for _k, label in ft.NEW_FOLDER_FIELDS]
    assert [f["key"] for f in got["new"]["fields"] if f["date"]] == ["order_date", "delivery_date"]
    assert got["new"]["title"] == ft.NEW_FOLDER_TITLE and got["new"]["ok"] == ft.NEW_FOLDER_CREATE
    # 不带 mode 的那一种（首页「导出合同」）照旧
    with client:
        plain = client.get("/api/format/folders", params={"what": "导出合同"}).json()
    assert plain["skip"] == ft.FOLDER_SKIP and "new" not in plain


def test_a_confirmed_only_account_gets_no_new_folder_key(app, monkeypatch):
    from bll.auth import limits

    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: True)
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/format/folders", params={"mode": "pack"}).json()
        meta = client.get("/api/format/meta").json()
        new = client.get("/api/format/folders", params={"mode": "new"}).json()
    assert got["skip"] == ""
    assert [m["key"] for m in meta["products_folder_menu"]] == ["order", "existing"], "「存进云文件夹」没有「新建文件夹」"
    assert "new" not in new


def test_the_products_menu_modes_existing_and_new(app):
    """「存进云文件夹」（2026-11-17）：「存进已有文件夹」那一扇只挑一单、不摆第三颗键；「新建文件夹」不列订单、只交新建那几格。"""
    from bll.widgets import format_text as ft

    oid = _seed_order()
    client, _h = _logged_in(app)
    with client:
        existing = client.get("/api/format/folders", params={"mode": "existing", "current": oid}).json()
        new = client.get("/api/format/folders", params={"mode": "new"}).json()
    assert existing["title"] == ft.TO_FOLDER_TITLE and existing["skip"] == "" and "new" not in existing
    assert [r["id"] for r in existing["rows"]] == [oid] and existing["current"] == oid
    assert new["rows"] == [] and new["new"]["title"] == ft.NEW_FOLDER_TITLE
    assert [f["label"] for f in new["new"]["fields"]] == [label for _k, label in ft.NEW_FOLDER_FIELDS]


def test_putting_the_box_into_a_picked_folder(app, tmp_path):
    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        a = f"staged-{_upload(client, h, '下单资料.txt', '需方 冠鲁'.encode('utf-8'))}"
        b = f"staged-{_upload(client, h, '聊天记录.txt', b'7 days')}"
        _add(client, h, app, [a, b])
        started = client.post("/api/format/to_folder", json={"sources": [{"src": a}, {"src": b}], "order_id": oid},
                              headers=h).json()
        assert "job_id" in started, started
        job = _wait_job(app, started["job_id"])
        assert job.state == "done", job.error
        out = job.result
    assert out["ok"] and out["order"]["order_id"] == oid
    assert _files_of(oid) == ["下单资料.txt", "聊天记录.txt"]
    assert "已处理 2 份文件" in out["said"]
    assert str(tmp_path) not in str(out) and "\\web\\users\\" not in str(out) and "/web/users/" not in str(out)


def test_putting_the_box_into_a_new_folder(app):
    client, h = _logged_in(app)
    with client:
        a = f"staged-{_upload(client, h, '下单资料.txt', '需方 冠鲁'.encode('utf-8'))}"
        _add(client, h, app, [a])
        started = client.post("/api/format/to_folder", json={"sources": [{"src": a}], "new_order": {
            "customer": "网页新建客户", "order_no": "", "project_name": "五号楼",
            "order_date": "2026-11-02", "delivery_date": ""}}, headers=h).json()
        job = _wait_job(app, started["job_id"])
        assert job.state == "done", job.error
        out = job.result
    assert out["ok"] and out["said"].startswith("已新建一单（订单号未提供）。")
    assert _files_of(out["order"]["order_id"]) == ["下单资料.txt"]


def test_nothing_happens_without_files_or_a_folder(app):
    from bll.widgets import format_text as ft

    client, h = _logged_in(app)
    with client:
        empty = client.post("/api/format/to_folder", json={"sources": [], "order_id": 1}, headers=h).json()
        a = f"staged-{_upload(client, h, '甲.txt', b'x')}"
        _add(client, h, app, [a])
        nowhere = client.post("/api/format/to_folder", json={"sources": [{"src": a}]}, headers=h).json()
    assert empty == {"said": ft.TO_FOLDER_NOTHING, "ok": False}
    assert nowhere == {"said": ft.TO_FOLDER_NO_TARGET, "ok": False}


def test_products_go_into_a_picked_folder(app, tmp_path):
    """「存进指定云文件夹」：转出来的那一份按它自己的单据类型存进挑的那一单。"""
    from tests.test_web_format import _wait_queue

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '说明.txt', '交期 9 月 30 日'.encode('utf-8'))}"
        _add(client, h, app, [src])
        out = client.post("/api/format/convert", json={"sources": [{"src": src}], "target": "text", "option": ""},
                          headers=h).json()
        q, job = _wait_queue(client, out["queued"])
        assert job["state"] == "done", job
        pid = q["products"][0]["id"]
        none = client.post("/api/format/products/to_folder", json={"ids": [], "order_id": oid}, headers=h).json()
        started = client.post("/api/format/products/to_folder", json={"ids": [pid], "order_id": oid},
                              headers=h).json()
        done = _wait_job(app, started["job_id"])
        assert done.state == "done", done.error
        res = done.result
    from bll.widgets import format_text as ft

    assert none == {"said": ft.NO_PRODUCT_PICKED, "ok": False}
    assert res["ok"] and res["order"]["order_id"] == oid and res["said"].startswith("1 份已存进")
    from bll.store import db

    conn = db.connect()
    try:
        kinds = [r["doc_kind"] for r in conn.execute("SELECT doc_kind FROM files WHERE order_id = ?", (oid,))]
    finally:
        conn.close()
    assert kinds == ["converted"]
    assert str(tmp_path) not in str(res) and ("web" + chr(92) + "users") not in str(res)
