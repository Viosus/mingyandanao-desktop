# -*- coding: utf-8 -*-
"""车间草稿本在网页版服务端的那几条接口（2026-12-02，`web/server/shop_api.py` + `shop_hub.py` + 两套门）。

钉的是门、接线与「取增量不连库」，判据本身在 `tests/test_shop_core.py`：
- 浏览器会话门（`/api/shop/*`）与本机手机桥（`/api/bridge/shop/*`）各走一遍：我是谁、列表、打开、取增量、提交、按流程卡号找；
- 桥只认本机直连 + 验得过的 gls1；外协、岗位没有「车间」的 403；没分到他的单与不存在的单都是同一句 404；
- 页图只给这张单这一版清单里的，带长缓存头与 ETag；云上取不回来 502；
- 重发不重存；撤回之后只给状态；表没建时 me 说没准备好、别的 503；
- **没变化时取增量不连库**：把开连接的函数换成计数的；别人写了下一次拿得到；序号留了空档游标也追得上。
库是 conftest 的沙箱 SQLite，任务单、清单、车间名单照 `tests/test_shop_core.py` 的造法直接用 `bll/shop/store.py` 造。零联网。
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from bll.auth.service import Identity  # noqa: E402
from bll.shop import access, ink, manifest as mf, marks, model, pages, service, store, text  # noqa: E402
from bll.shop import config as shop_config  # noqa: E402
from bll.store import db  # noqa: E402
from web.server import shop_api, shop_hub, testing  # noqa: E402

FLOW = ["切割", "磨边", "钢化", "夹层合片", "中空", "包装"]
ADMIN = Identity("boss", "admin", "cloud", "jxqc", caps=(), limits=(), features=None)
LOCAL = ("127.0.0.1", 50123)
DOORS = ("browser", "bridge")
PAGE_BYTES = b"\x89PNG fake sheet page"
#: 清单里有、本机与云上都没有的那张图纸页
DRAWING_SHA = "b" * 64


# ---------------------------------------------------------------- 造数据（照 tests/test_shop_core.py）

def _task(task_no: str = "JX260801004.1", order_uid: str = "9001", flow=None, rows=3) -> model.ShopTask:
    order_no = task_no.split(".")[0]
    task = model.ShopTask(task_no=task_no, order_no=order_no, order_uid=order_uid, customer="某客户", project="某项目",
                          product="6mm钢化", flow=list(flow or FLOW))
    for i in range(rows):
        task.rows.append(model.TaskRow(seq=i + 1, glass_no=f"BL-{i + 1:02d}", width_mm=1000 + i, height_mm=2000,
                                       qty=2, flow_card_text=f"{i * 2 + 1:03d},{i * 2 + 2:03d}"))
    model.assign_row_keys(task.rows)
    return task


def _manifest(task: model.ShopTask, *, page_sha: str, pending_drawing: bool = False) -> dict:
    conf = shop_config.settings({})
    rows = []
    for i, r in enumerate(task.rows):
        y0 = 100 + i * 34
        rows.append({"key": r.row_key, "seq": r.seq, "glass_no": r.glass_no, "w": r.width_mm, "h": r.height_mm,
                     "qty": r.qty, "cards": r.flow_cards(), "card_text": r.flow_card_text, "refs": [], "page": 0,
                     "y0": y0, "y1": y0 + 34,
                     "cells": {s: [500 + j * 40, y0, 540 + j * 40, y0 + 34] for j, s in enumerate(task.flow)},
                     "dwg": None, "drawings": ["dabcp1"] if i == 0 else []})
    return {"v": mf.VERSION, "task": {"task_no": task.task_no}, "flow": shop_config.flow_colors(task.flow, conf),
            "pages": [{"key": "spage1", "sha": page_sha, "w": 842, "h": 595, "px": [1754, 1240]}],
            "rows": rows,
            "drawings": [{"key": "dabcp1", "sha": DRAWING_SHA, "w": 842, "h": 595, "px": [1754, 1240],
                          "title": "BLJG-201", "how": mf.HOW_GLASS if pending_drawing else mf.HOW_REF,
                          "pending": pending_drawing}],
            "changed": [], "synced_at": "2026-12-02 10:00:00"}


def _released(conn, task=None, **kw):
    task = task or _task()
    sheet, _new = store.upsert_sheet(conn, task)
    conn.commit()
    assert store.add_rev(conn, sheet, _manifest(task, **kw), content_hash=model.content_hash(task), layout_ver=1) == 1
    assert store.set_state(conn, sheet, model.RELEASED, by="boss")
    return store.get_sheet(conn, sheet.id), task


def _crew(conn, user: str, steps) -> None:
    store.crew_hello(conn, user, user)
    assert access.set_member(conn, access.viewer(conn, ADMIN), user, steps=steps)[0]


def _stroke(layer: str, page: str = "spage1", pts=None) -> dict:
    return {"cid": ink.new_cid(), "op": "stroke", "layer": layer, "page": page, "color": "#D4380D", "w": 20,
            "pts": pts or [100, 100, 500, 500, 900, 300]}


def _tick(layer: str, row: str, op: str = "tick") -> dict:
    return {"cid": ink.new_cid(), "op": op, "layer": layer, "row": row}


def _desk(fn):
    """排单人的电脑版（另一个进程）做的事：另开一条连接、用管理员的身份直接调 bll。"""
    conn = db.connect()
    try:
        return fn(conn, access.viewer(conn, ADMIN))
    finally:
        conn.close()


@pytest.fixture
def shop(monkeypatch):
    """一张已下发的任务单（流程六道，三行），车间名单里 temper 管钢化、drill 管打孔（这张单的流程里没有）。"""
    app, fake = testing.make_app()
    fake.users["boss"] = testing.FakeUser("pw", membership="admin", name="排单的")
    fake.users["temper"] = testing.FakeUser("pw", name="王师傅")
    fake.users["drill"] = testing.FakeUser("pw", name="李师傅")
    fake.users["wx01"] = testing.FakeUser("pw", limits=("files.shared_only",), outsourcer=True)
    fake.roles[9] = {"name": "只看资源", "features": ["orders"], "builtin": False}
    fake.users["sc01"] = testing.FakeUser("pw", role=9)
    # 板与记着的人在用例里不自己过期：要它过期的用例自己把时限拨成 0
    monkeypatch.setattr(shop_hub, "BOARD_TTL_S", 3600.0)
    monkeypatch.setattr(shop_hub, "VIEWER_TTL_S", 3600.0)
    sha = pages.keep_local(PAGE_BYTES)
    conn = db.connect()
    try:
        sheet, task = _released(conn, page_sha=sha)
        _crew(conn, "temper", ["钢化"])
        _crew(conn, "drill", ["打孔"])
    finally:
        conn.close()
    return SimpleNamespace(app=app, fake=fake, sid=sheet.id, task=task, sha=sha)


class _Door:
    """一套门上的一个人：`browser` = 登录过的浏览器会话，`bridge` = 本机手机服务端带着他的 gls1。"""

    def __init__(self, shop, kind: str, username: str) -> None:
        self.kind = kind
        if kind == "browser":
            self.base = "/api/shop"
            self.client = TestClient(shop.app, base_url="https://testserver")
            resp = testing.login(self.client, username, "pw")
            assert resp.status_code == 200, resp.text
            self.headers = {"X-CSRF-Token": resp.json()["csrf"]}
        else:
            self.base = "/api/bridge/shop"
            self.client = TestClient(shop.app, base_url="http://127.0.0.1:8660", client=LOCAL)
            self.headers = {"X-Brain-Gls1": shop.fake.token_for(username), "X-Brain-Name": "%E5%BC%A0%E4%B8%89"}

    def get(self, path: str, **params):
        return self.client.get(self.base + path, params=params or None, headers=self.headers)

    def post(self, path: str, body, **kw):
        return self.client.post(self.base + path, json=body, headers={**self.headers, **kw.get("headers", {})})

    def post_raw(self, path: str, content):
        return self.client.post(self.base + path, content=content, headers=self.headers)


def _counting(monkeypatch) -> list:
    """把接口开连接的那个函数换成计数的：交回的清单每开一次多一项。"""
    opened: list = []
    real = shop_api.open_conn

    def counted():
        opened.append(1)
        return real()

    monkeypatch.setattr(shop_api, "open_conn", counted)
    return opened


# ---------------------------------------------------------------- 两套门各走一遍

@pytest.mark.parametrize("kind", DOORS)
def test_a_worker_walks_through_both_doors(shop, kind) -> None:
    d = _Door(shop, kind, "temper")
    me = d.get("/me").json()
    assert me["enabled"] and me["ready"] and me["username"] == "temper" and me["steps"] == ["钢化"]
    assert not me["planner"] and me["can_mark"] and me["poll_s"] == 4 and me["pen_widths"] == [10, 20, 40]

    listed = d.get("/sheets").json()
    assert listed["total"] == 1 and len(listed["items"]) == 1
    item = listed["items"][0]
    assert (item["id"], item["task_no"], item["segment"], item["writable"]) == (shop.sid, "JX260801004.1", "released",
                                                                                 ["钢化"])
    opened = d.get(f"/sheets/{shop.sid}").json()
    assert set(opened) == {"sheet", "manifest", "layers", "writable", "head"}
    assert opened["layers"] == FLOW + ["排单"] and opened["writable"] == ["钢化"]
    assert opened["manifest"]["pages"][0]["sha"] == shop.sha
    assert opened["head"] == {"id": shop.sid, "state": "released", "state_zh": "已下发", "rev": 1, "mark_seq": 0,
                              "synced_at": opened["head"]["synced_at"]}

    path = f"/sheets/{shop.sid}/marks"
    assert d.get(path, after=0).json() == {"head": opened["head"], "marks": [], "next": 0, "more": False}
    row = shop.task.rows[0].row_key
    sent = d.post(path, {"ops": [_tick("钢化", row), _stroke("钢化"), _tick("磨边", row)], "device": "平板1"})
    assert sent.status_code == 200, sent.text
    body = sent.json()
    assert [(r["status"], r["seq"]) for r in body["results"]] == [("ok", 1), ("ok", 2), ("rejected", 0)]
    assert body["results"][2]["said"] == "只能写「钢化」这一层。" and body["head"]["mark_seq"] == 3
    got = d.get(path, after=0).json()
    assert [(m["op"], m["by"], m["layer"]) for m in got["marks"]] == [("tick", "temper", "钢化"), ("stroke", "temper", "钢化")]
    assert got["marks"][0]["row"] == row and got["marks"][1]["pts"] == [100, 100, 500, 500, 900, 300]
    assert got["more"] is False and got["next"] == got["head"]["mark_seq"] == 3

    hit = d.get("/find", q="jx260801004.004").json()
    assert hit == {"ok": True, "said": "JX260801004.004 在 JX260801004.1 第 2 行。", "sheet_id": shop.sid,
                   "task_no": "JX260801004.1", "row_key": shop.task.rows[1].row_key, "page": 0}
    miss = d.get("/find", q="JX999999999.1")
    assert miss.status_code == 200 and miss.json()["ok"] is False and miss.json()["said"] == "没找到流程卡 JX999999999.1。"


@pytest.mark.parametrize("kind", DOORS)
def test_the_planner_filters_by_segment(shop, kind) -> None:
    d = _Door(shop, kind, "boss")
    assert d.get("/me").json()["planner"] is True
    assert [s["id"] for s in d.get("/sheets", segment="released").json()["items"]] == [shop.sid]
    assert d.get("/sheets", segment="draft").json() == {"items": [], "total": 0}
    assert d.get(f"/sheets/{shop.sid}").json()["writable"] == FLOW + ["排单"]


# ---------------------------------------------------------------- 门

def test_the_bridge_only_takes_direct_local_calls_with_a_valid_token(shop) -> None:
    d = _Door(shop, "bridge", "temper")
    url = "/api/bridge/shop/sheets"
    assert d.client.get(url, headers=d.headers).status_code == 200
    proxied = d.client.get(url, headers={**d.headers, "X-Forwarded-For": "1.2.3.4"})
    assert proxied.status_code == 403 and proxied.json()["detail"] == "这几条只给本机的手机服务端用。"
    far = TestClient(shop.app, base_url="http://127.0.0.1:8660", client=("10.0.0.9", 50000))
    assert far.get(url, headers=d.headers).status_code == 403
    assert d.client.get(url).status_code == 401
    assert d.client.get(url, headers={"X-Brain-Gls1": "gls1.not-a-token"}).status_code == 401
    other = {"X-Brain-Gls1": shop.fake.token_for("temper", company="mzy")}
    assert d.client.get(url, headers=other).status_code == 401
    marks_url = f"/api/bridge/shop/sheets/{shop.sid}/marks"
    assert d.client.post(marks_url, json={"ops": []}).status_code == 401
    assert d.client.post(marks_url, content=b"not json").status_code == 401, "先认人、后读请求体"
    assert d.client.post(marks_url, json={"ops": []}, headers={**d.headers, "X-Real-IP": "1.2.3.4"}).status_code == 403


def test_the_bridge_refuses_outsourcers_and_roles_without_the_shop(shop) -> None:
    out = _Door(shop, "bridge", "wx01").get("/sheets")
    assert out.status_code == 403 and "外协" in out.json()["detail"]
    for path in ("/me", "/sheets", f"/sheets/{shop.sid}", f"/sheets/{shop.sid}/marks", "/find"):
        role = _Door(shop, "bridge", "sc01").get(path)
        assert role.status_code == 403 and role.json()["detail"] == "这个岗位用不了「车间」。", path
    hello = _Door(shop, "bridge", "temper").client
    got = hello.get("/api/bridge/hello", headers={"X-Brain-Gls1": shop.fake.token_for("temper")}).json()
    assert "shop" in got["features"], "手机服务端靠 hello 看这一版网页版有没有车间"


def test_the_bridge_is_gone_when_switched_off(shop) -> None:
    app, fake = testing.make_app(shop.fake, settings={"bridge": {"enabled": False}})
    client = TestClient(app, base_url="http://127.0.0.1:8660", client=LOCAL)
    assert client.get("/api/bridge/shop/me", headers={"X-Brain-Gls1": fake.token_for("temper")}).status_code == 404


def test_the_browser_door_needs_a_session_the_role_and_a_csrf_token(shop) -> None:
    anon = TestClient(shop.app, base_url="https://testserver")
    assert anon.get("/api/shop/me").status_code == 401
    role = _Door(shop, "browser", "sc01").get("/sheets")
    assert role.status_code == 403 and role.json()["detail"] == "这个岗位用不了「车间」。"
    out = _Door(shop, "browser", "wx01")
    for path in ("/me", "/sheets", f"/sheets/{shop.sid}/marks"):
        r = out.get(path)
        assert r.status_code == 403 and r.json()["detail"] == text.OUTSOURCER, path
    assert out.post(f"/sheets/{shop.sid}/marks", {"ops": []}).status_code == 403      # 外协只能看：改数据的那一道先拦
    worker = _Door(shop, "browser", "temper")
    no_csrf = worker.client.post(f"/api/shop/sheets/{shop.sid}/marks", json={"ops": []})
    assert no_csrf.status_code == 403
    assert worker.post(f"/sheets/{shop.sid}/marks", {"ops": []}).json()["results"] == []


# ---------------------------------------------------------------- 看不见的单

@pytest.mark.parametrize("kind", DOORS)
def test_a_sheet_not_routed_to_him_looks_exactly_like_no_sheet(shop, kind) -> None:
    d = _Door(shop, kind, "drill")                              # 这张单的流程里没有打孔
    assert d.get("/sheets").json() == {"items": [], "total": 0}
    for path in (f"/sheets/{shop.sid}", f"/sheets/{shop.sid}/marks", f"/sheets/{shop.sid}/page/{shop.sha}",
                 "/sheets/999", "/sheets/999/marks", f"/sheets/999/page/{shop.sha}"):
        r = d.get(path)
        assert r.status_code == 404 and r.json()["detail"] == text.NO_SHEET, path
    for sid in (shop.sid, 999):
        r = d.post(f"/sheets/{sid}/marks", {"ops": [_tick("打孔", shop.task.rows[0].row_key)]})
        assert r.status_code == 404 and r.json()["detail"] == text.NO_SHEET
    assert d.get("/find", q="JX260801004.004").json()["ok"] is False
    assert _desk(lambda conn, _boss: conn.execute("SELECT COUNT(*) AS n FROM shop_marks").fetchone()["n"]) == 0


@pytest.mark.parametrize("kind", DOORS)
def test_after_a_withdrawal_the_poll_gives_the_state_and_nothing_else(shop, kind) -> None:
    d = _Door(shop, kind, "temper")
    path = f"/sheets/{shop.sid}/marks"
    row = shop.task.rows[0].row_key
    assert d.post(path, {"ops": [_tick("钢化", row)]}).json()["results"][0]["status"] == "ok"
    assert _desk(lambda conn, boss: service.withdraw(conn, boss, shop.sid))[0]
    got = d.get(path, after=0).json()
    assert got["head"]["state"] == "withdrawn" and got["head"]["mark_seq"] == 1
    assert got["marks"] == [] and got["more"] is False
    assert got["next"] == 0, "只给状态的那一次不抬游标：他没拿到的标注，重新下发之后还得从原来的游标接着取"
    assert d.get(f"/sheets/{shop.sid}").status_code == 404 and d.get("/sheets").json()["total"] == 0
    refused = d.post(path, {"ops": [_tick("钢化", shop.task.rows[1].row_key)]})
    assert refused.status_code == 200 and refused.json()["results"][0]["status"] == "rejected"
    assert refused.json()["results"][0]["said"] == f"这张任务单现在不能勾也不能写：{text.WITHDRAWN}"
    assert _desk(lambda conn, boss: service.release(conn, boss, shop.sid))[0]
    back = d.get(path, after=got["next"], state="withdrawn").json()
    assert back["head"]["state"] == "released" and [m["row"] for m in back["marks"]] == [row]


# ---------------------------------------------------------------- 页图

@pytest.mark.parametrize("kind", DOORS)
def test_page_images_come_only_from_this_sheets_manifest_and_cache_forever(shop, kind) -> None:
    d = _Door(shop, kind, "temper")
    r = d.get(f"/sheets/{shop.sid}/page/{shop.sha}")
    assert r.status_code == 200 and r.content == PAGE_BYTES
    assert r.headers["content-type"] == "image/png"
    assert r.headers["cache-control"] == "private, max-age=31536000, immutable"
    assert r.headers["etag"] == f'"{shop.sha}"'
    stray = pages.keep_local(b"\x89PNG a page of some other sheet")       # 本机有这张图，可它不在这张单的清单里
    for sha in (stray, "nope", "A" * 64, "c" * 64):
        miss = d.get(f"/sheets/{shop.sid}/page/{sha}")
        assert miss.status_code == 404 and miss.json()["detail"] == pages.NOT_HERE, sha
    lost = d.get(f"/sheets/{shop.sid}/page/{DRAWING_SHA}")                  # 清单里有，本机没有、云存储也没配
    assert lost.status_code == 502 and lost.json()["detail"] == pages.NOT_HERE


def test_a_drawing_still_waiting_for_the_planner_is_not_served_to_workers(shop) -> None:
    other = _desk(lambda conn, _boss: _released(conn, _task("JX260801004.2", rows=1), page_sha=shop.sha,
                                                pending_drawing=True)[0])
    worker = _Door(shop, "bridge", "temper").get(f"/sheets/{other.id}/page/{DRAWING_SHA}")
    assert worker.status_code == 404                                        # 工人拿到的清单里没有这一页
    planner = _Door(shop, "bridge", "boss").get(f"/sheets/{other.id}/page/{DRAWING_SHA}")
    assert planner.status_code == 502                                       # 排单的人的清单里有，只是取不回来


def test_the_page_cache_is_pruned_now_and_then_not_on_every_request(shop, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(pages, "prune", lambda: calls.append(1) or 0)
    d = _Door(shop, "bridge", "temper")
    for _ in range(3):
        assert d.get(f"/sheets/{shop.sid}/page/{shop.sha}").status_code == 200
    assert calls == [1]
    monkeypatch.setattr(shop_hub, "PRUNE_EVERY_S", 0.0)
    d.get(f"/sheets/{shop.sid}/page/{shop.sha}")
    assert calls == [1, 1]


# ---------------------------------------------------------------- 提交

@pytest.mark.parametrize("kind", DOORS)
def test_resending_a_batch_stores_nothing_twice(shop, kind) -> None:
    d = _Door(shop, kind, "temper")
    path = f"/sheets/{shop.sid}/marks"
    ops = [_tick("钢化", shop.task.rows[0].row_key), _stroke("钢化")]
    first = d.post(path, {"ops": ops, "device": "平板1"}).json()
    assert [(r["status"], r["seq"]) for r in first["results"]] == [("ok", 1), ("ok", 2)]
    again = d.post(path, {"ops": ops, "device": "平板1"}).json()
    assert [(r["status"], r["seq"]) for r in again["results"]] == [("dup", 1), ("dup", 2)]
    assert _desk(lambda conn, _boss: conn.execute("SELECT COUNT(*) AS n FROM shop_marks").fetchone()["n"]) == 2


@pytest.mark.parametrize("kind", DOORS)
def test_a_body_of_the_wrong_shape_is_400_and_an_oversized_one_413(shop, kind, monkeypatch) -> None:
    d = _Door(shop, kind, "temper")
    path = f"/sheets/{shop.sid}/marks"
    for body in ({"ops": "x"}, {"device": "平板1"}, [1, 2], None):
        r = d.post(path, body)
        assert r.status_code == 400 and r.json()["detail"] == shop_api.BAD_BODY, body
    assert d.post_raw(path, b"not json").status_code == 400
    assert shop_api.MARKS_BODY_MAX >= 100 * 32768, "缺省的一批（100 条 × 32 KiB）要交得进来"
    monkeypatch.setattr(shop_api, "MARKS_BODY_MAX", 300)
    big = {"ops": [_stroke("钢化") for _ in range(5)]}
    declared = d.post(path, big)
    assert declared.status_code == 413 and declared.json()["detail"] == shop_api.BODY_TOO_BIG
    chunked = d.post_raw(path, iter([b'{"ops": [', b'"' + b"x" * 400 + b'"', b"]}"]))    # 没报长度的，读到上限就拒
    assert chunked.status_code == 413
    assert _desk(lambda conn, _boss: conn.execute("SELECT COUNT(*) AS n FROM shop_marks").fetchone()["n"]) == 0


# ---------------------------------------------------------------- 取增量不连库

@pytest.mark.parametrize("kind", DOORS)
def test_polling_without_changes_does_not_open_the_database(shop, kind, monkeypatch) -> None:
    d = _Door(shop, kind, "temper")
    path = f"/sheets/{shop.sid}/marks"
    opened = _counting(monkeypatch)
    first = d.get(path, after=0).json()
    assert len(opened) == 1, "头一次：还不认得他、板也没读过"
    assert first["marks"] == [] and first["next"] == 0 and first["more"] is False and first["head"]["mark_seq"] == 0
    for _ in range(3):
        assert d.get(path, after=0).json() == first
    assert d.get(path, after=0, rev=1, state="released").json() == first      # 带上版本与状态，一样的照旧不连
    assert len(opened) == 1
    assert d.get(path, after=0, rev=0).json()["head"]["rev"] == 1              # 他手上的版本旧了：问库
    assert len(opened) == 2
    assert d.get(path, after=0, state="draft").json()["head"]["state"] == "released"
    assert len(opened) == 3
    monkeypatch.setattr(shop_hub, "BOARD_TTL_S", 0.0)                          # 板过期了：要用它就重读
    assert d.get(path, after=0).json() == first
    assert len(opened) == 4


def test_marks_written_by_others_arrive_on_the_next_poll(shop, monkeypatch) -> None:
    tablet = _Door(shop, "bridge", "temper")
    planner = _Door(shop, "browser", "boss")
    path = f"/sheets/{shop.sid}/marks"
    assert tablet.get(path, after=0).json()["marks"] == []
    opened = _counting(monkeypatch)
    assert planner.post(path, {"ops": [_stroke("排单")]}).json()["results"][0]["status"] == "ok"   # 这个进程里写的
    assert len(opened) == 1
    got = tablet.get(path, after=0).json()
    assert [(m["by"], m["layer"]) for m in got["marks"]] == [("boss", "排单")] and got["next"] == 1
    assert len(opened) == 2
    assert tablet.get(path, after=1).json()["marks"] == [] and len(opened) == 2                     # 拿完又安静了

    _desk(lambda conn, boss: marks.append(conn, boss, shop.sid, [_stroke("排单")]))                  # 排单人的电脑版写的
    assert tablet.get(path, after=1).json()["head"]["mark_seq"] == 1 and len(opened) == 2           # 板还新着：照板答
    monkeypatch.setattr(shop_hub, "BOARD_TTL_S", 0.0)                                               # 板过期那一下读到
    late = tablet.get(path, after=1).json()
    assert [m["seq"] for m in late["marks"]] == [2] and late["next"] == 2 and late["head"]["mark_seq"] == 2


def test_a_gap_in_the_sequence_does_not_make_every_poll_hit_the_database(shop, monkeypatch) -> None:
    d = _Door(shop, "bridge", "temper")
    path = f"/sheets/{shop.sid}/marks"
    ops = [_tick("钢化", shop.task.rows[0].row_key), _stroke("钢化")]
    d.post(path, {"ops": ops})
    assert d.post(path, {"ops": ops}).json()["head"]["mark_seq"] == 4      # 重发的两条预留了序号没用上：标注只到 2
    got = d.get(path, after=0).json()
    assert [m["seq"] for m in got["marks"]] == [1, 2]
    assert got["next"] == 4, "答全了的那一次把游标抬到这张单现在的序号"
    opened = _counting(monkeypatch)
    for _ in range(3):
        assert d.get(path, after=got["next"]).json()["marks"] == []
    assert opened == []


def test_ten_polls_hitting_a_stale_board_reread_it_once(shop, monkeypatch) -> None:
    doors = [_Door(shop, "bridge", "temper") for _ in range(10)]
    path = f"/sheets/{shop.sid}/marks"
    opened: list = []
    real = shop_api.open_conn

    def slow():
        opened.append(1)
        time.sleep(0.3)                                       # 连公司库要这么久：这段时间里别的请求都到了
        return real()

    monkeypatch.setattr(shop_api, "open_conn", slow)
    answers: list = []
    threads = [threading.Thread(target=lambda d=d: answers.append(d.get(path, after=0).status_code)) for d in doors]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert answers == [200] * 10 and len(opened) == 1


def test_me_and_writes_always_recompute_who_he_is(shop) -> None:
    d = _Door(shop, "bridge", "drill")
    assert d.get("/me").json()["steps"] == ["打孔"] and d.get("/sheets").json()["total"] == 0
    _desk(lambda conn, boss: access.set_member(conn, boss, "drill", steps=["钢化"]))     # 排单的人给他换了工序
    assert d.get("/sheets").json()["total"] == 0, "记着的那一份还没换（最迟 VIEWER_TTL_S）"
    assert d.get("/me").json()["steps"] == ["钢化"]
    assert d.get("/sheets").json()["total"] == 1

    worker = _Door(shop, "bridge", "temper")
    path = f"/sheets/{shop.sid}/marks"
    assert worker.get(path, after=0).status_code == 200
    _desk(lambda conn, boss: access.set_member(conn, boss, "temper", active=False))      # 停用了
    assert worker.get(path, after=0).status_code == 200                                 # 读：照记着的那一份
    stopped = worker.post(path, {"ops": [_tick("钢化", shop.task.rows[0].row_key)]})
    assert stopped.status_code == 404, "写恒现算：停用的账号当场就写不进"


# ---------------------------------------------------------------- 表没建

@pytest.mark.parametrize("kind", DOORS)
def test_without_the_tables_me_says_not_ready_and_everything_else_is_503(shop, kind) -> None:
    conn = db.connect()
    for table in store.TABLES:
        conn.execute(f"DROP TABLE {table}")
    conn.commit()
    conn.close()
    d = _Door(shop, kind, "temper")
    me = d.get("/me")
    assert me.status_code == 200 and me.json() == {"enabled": False, "ready": False, "why": text.MISSING}
    for path in ("/sheets", f"/sheets/{shop.sid}", f"/sheets/{shop.sid}/marks", f"/sheets/{shop.sid}/page/{shop.sha}",
                 "/find"):
        r = d.get(path)
        assert r.status_code == 503 and r.json()["detail"] == text.MISSING, path
    r = d.post(f"/sheets/{shop.sid}/marks", {"ops": []})
    assert r.status_code == 503 and r.json()["detail"] == text.MISSING


# ---------------------------------------------------------------- 板自己

def test_the_board_keeps_the_larger_sequence_and_goes_stale_on_a_state_it_did_not_know(shop) -> None:
    conn = db.connect()
    try:
        assert shop_hub.peek(shop.sid) == (False, None)
        row = shop_hub.row_of(conn, shop.sid)
        assert row.mark_seq == 0 and shop_hub.peek(shop.sid) == (True, row)
        shop_hub.note_head({"id": shop.sid, "state": "released", "rev": 1, "mark_seq": 7})
        assert shop_hub.peek(shop.sid)[1].mark_seq == 7
        shop_hub.note_head({"id": shop.sid, "state": "released", "rev": 1, "mark_seq": 3})       # 序号只往大走
        assert shop_hub.peek(shop.sid)[1].mark_seq == 7
        shop_hub.note_head({"id": shop.sid, "state": "withdrawn", "rev": 1, "mark_seq": 7})      # 状态对不上：板算旧的
        assert shop_hub.peek(shop.sid)[0] is False
        assert shop_hub.row_of(conn, shop.sid).mark_seq == 7, "重读回来的比板上记着的小（读在写之前起的头）：留大的"
        shop_hub.reset()
        assert shop_hub.peek(shop.sid) == (False, None)
    finally:
        conn.close()
