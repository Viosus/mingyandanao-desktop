# -*- coding: utf-8 -*-
"""网页版资源页文件夹「文件」页签下面那张合同预览（2026-11-05，跟上电脑版 2026-11-04 那一笔）。

钉的是：拼法、标红、版式名字全是电脑版 `bll/inbox/doc_preview` 那一份（交给浏览器的格子就是它的 `Cell`）；
人填一格存进公司库 `form_drafts(doc-preview)`、再拼一张时那一格就是填的字；交上来的那一格要在这个人最后拼的那一张里真能填，
对不上不存；没有看价权限的人那一张里没有价钱、单价不能填、「存进本单」403；「存进本单」把这个人最后拼的那一张登记进这一单；
拼出来的那一份每人一份（不同的人落不同的目录）；外协人员 403；岗位用不了「合同预览」的人 403。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from tests.test_web_format import _logged_in, _wait_job  # noqa: E402
from web.server import testing  # noqa: E402


@pytest.fixture()
def app():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czjc": testing.FakeUser("pw", membership="basic", name="基础")})
    got, _fake = testing.make_app(fake)
    return got


def _seed_order() -> int:
    from bll.store import db

    conn = db.connect()
    oid = conn.execute("INSERT INTO orders(order_no, customer, status, project_name) VALUES(?,?,?,?)",
                       ("JX261105001", "山东冠鲁玻璃", "complete", "冠鲁A地块")).lastrowid
    conn.commit()
    conn.close()
    return int(oid)


def _build(app, client, h, oid, layout="", owner="jxqc|czzs", path="preview", **extra):
    started = client.post(f"/api/resources/folder/{oid}/{path}", json={"layout": layout, **extra}, headers=h)
    assert started.status_code == 200, started.text
    job = _wait_job(app, started.json()["job_id"], owner=owner)
    assert job.state == "done", job.error
    return job.result


def _cells(pv):
    return [c for s in pv["sheets"] for c in s["cells"]]


def _first_blank_key(pv):
    return next(c for c in _cells(pv) if c.get("kind") == "key" and c.get("blank"))


def test_a_preview_is_the_desktop_one_with_blanks_marked(app):
    from bll.inbox import doc_preview as dp

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        pv = _build(app, client, h, oid)
    assert pv["ok"] and pv["layout"] == dp.DEFAULT_LAYOUT
    assert [tuple(x) for x in pv["layouts"]] == list(dp.layout_titles())
    assert pv["priced"] and pv["save_label"] == dp.SAVE_LABEL
    assert pv["blanks"] > 0 and pv["note"] == dp.blanks_said(pv["blanks"])
    sheet = pv["sheets"][0]
    assert sheet["n_rows"] > 0 and sheet["n_cols"] > 0 and sheet["merges"] and sheet["col_widths"]
    assert all(isinstance(px, int) for _c, px in sheet["col_widths"])
    blank = _first_blank_key(pv)
    assert blank["edit"] == "" and blank["key"] not in ("contract_no", "supplier", "summary")
    # 客户名称填进去了：需方那一格不是空的
    assert any("山东冠鲁玻璃" in c["t"] for c in _cells(pv))


def test_filling_a_cell_saves_it_and_shows_it(app):
    from bll.forms import load_draft
    from bll.inbox import doc_preview as dp
    from bll.store import db

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        pv = _build(app, client, h, oid)
        cell = _first_blank_key(pv)
        target = {k: cell[k] for k in ("kind", "key", "ref", "role")}
        again = _build(app, client, h, oid, path="preview/edit", target=target, text="青岛市城阳区")
    conn = db.connect()
    try:
        saved, _when = load_draft(conn, dp.FORM_KEY, order_id=oid)
    finally:
        conn.close()
    assert saved["keys"][cell["key"]] == "青岛市城阳区"
    filled = next(c for c in _cells(again) if c.get("kind") == "key" and c.get("key") == cell["key"])
    assert not filled["blank"] and filled["edit"] == "青岛市城阳区"


def test_a_target_that_is_not_in_the_last_preview_is_not_saved(app):
    from bll.forms import load_draft
    from bll.inbox import doc_preview as dp
    from bll.store import db

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        _build(app, client, h, oid)
        _build(app, client, h, oid, path="preview/edit",
               target={"kind": "key", "key": "made_up_key", "ref": "", "role": ""}, text="x")
    conn = db.connect()
    try:
        saved, _when = load_draft(conn, dp.FORM_KEY, order_id=oid)
    finally:
        conn.close()
    assert not (saved or {}).get("keys")


def test_a_number_cell_must_be_a_number(app):
    from bll.inbox import doc_preview as dp

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        pv = _build(app, client, h, oid)
        dep = next((c for c in _cells(pv) if c.get("kind") == "field" and c.get("key") == "deposit"), None)
        if dep is None:
            pytest.skip("这一份模板上没有预付定金那一格")
        target = {k: dep[k] for k in ("kind", "key", "ref", "role")}
        got = _build(app, client, h, oid, path="preview/edit", target=target, text="三千")
    assert got["result"] == dp.NOT_A_NUMBER.format(text="三千")


def test_without_price_permission_there_is_no_price_and_no_save(app):
    oid = _seed_order()
    client, h = _logged_in(app, username="czjc")
    with client:
        pv = _build(app, client, h, oid, owner="jxqc|czjc")
        save = client.post(f"/api/resources/folder/{oid}/preview/save", json={"layout": ""}, headers=h)
    assert pv["ok"] and not pv["priced"]
    assert not any(c.get("role") == "unit_price" for c in _cells(pv))
    assert save.status_code == 403


def test_save_puts_this_users_preview_into_the_order(app):
    from bll.store import db

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        none = client.post(f"/api/resources/folder/{oid}/preview/save", json={"layout": "order"}, headers=h).json()
        _build(app, client, h, oid)
        started = client.post(f"/api/resources/folder/{oid}/preview/save", json={"layout": ""}, headers=h).json()
        job = _wait_job(app, started["job_id"])
        assert job.state == "done", job.error
    from bll.inbox import doc_preview as dp

    assert none == {"said": dp.NOTHING_TO_SAVE, "ok": False}
    assert job.result["ok"] and job.result["said"].startswith("已存进本单")
    conn = db.connect()
    try:
        rows = conn.execute("SELECT src_path, doc_kind FROM files WHERE order_id = ?", (oid,)).fetchall()
    finally:
        conn.close()
    assert [r["doc_kind"] for r in rows] == ["converted"]
    assert Path(rows[0]["src_path"]).name.startswith("JX261105001_")


def test_each_user_gets_their_own_preview_folder(app):
    from bll import context
    from bll.inbox import doc_preview as dp

    a = context.RequestContext(identity=type("I", (), {"username": "czzs", "server_id": "jxqc"})())
    b = context.RequestContext(identity=type("I", (), {"username": "czjc", "server_id": "jxqc"})())
    with context.bind(a):
        pa = dp.preview_dir(7)
    with context.bind(b):
        pb = dp.preview_dir(7)
    plain = dp.preview_dir(7)
    assert pa != pb and pa.parent.parent == pb.parent.parent and pa.parent.parent.name == "web"
    assert "web" not in plain.parts and plain.name == "7"


def test_outsourcers_and_roles_without_the_feature_get_403(app, monkeypatch):
    from bll.auth import limits
    from web.server import features as fx

    oid = _seed_order()
    client, h = _logged_in(app)
    real = fx.allowed
    with client:
        monkeypatch.setattr(fx, "allowed", lambda key, ident=None: key != "orders.preview" and real(key, ident))
        no_role = client.post(f"/api/resources/folder/{oid}/preview", json={}, headers=h)
        monkeypatch.setattr(fx, "allowed", real)
        monkeypatch.setattr(limits, "is_outsourcer", lambda ident=None: True)
        outsourcer = client.post(f"/api/resources/folder/{oid}/preview", json={}, headers=h)
        hidden = client.get("/api/shell").json()["hidden"]
    assert no_role.status_code == 403 and outsourcer.status_code == 403
    assert outsourcer.json()["detail"] == limits.READ_ONLY_SAID + "。"
    assert "orders.preview" in hidden


def test_ask_ai_on_preview_rows_says_how_many(app):
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/chat/ask-text", json={"kind": "doc_preview", "rows": [{"index": 3}, {"index": 4}]},
                          headers=h).json()
    assert got["text"] == "选中的这 2 条合同预览，帮我看看有没有问题？"

