# -*- coding: utf-8 -*-
"""网页版给本机手机服务端开的那几条（2026-11-08，`web/server/routers/mobile_bridge.py` + `web/server/drafts.py`）。

钉的是门与接线：只认本机直连（回环、没有反代加的头）、只认验得过的 gls1；看不见的单不交进收件箱、不给状态；岗位用不了审单详情、
外协人员 403；`bridge.enabled` 关着 404；合同草稿看不到价 403、排一件跑的是电脑版那一份 `contract_draft.make`、存进本单登记 converted、
草稿随之拿掉。零联网、零真模型（转草稿那一步换成假的 make）。
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

LOCAL = ("127.0.0.1", 50123)


def _seed() -> dict:
    """两单：A（标过信息收集完全、有一份合同）、B（信息收集中，空文件夹）。"""
    from bll.store import db

    conn = db.connect()
    ids: dict = {}
    for key, no, customer, status in (("A", "JX260910001", "山东冠鲁玻璃", "complete"),
                                      ("B", "JX260805001", "别家", "collecting")):
        ids[key] = int(conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date, status)"
                                    " VALUES(?,?,?,?,?)", (no, customer, "项目" + key, "2026-09-10", status)).lastrowid)
    ids["f"] = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                                (ids["A"], "a" * 64, "C:/资料/合同.xls", "xls", "contract")).lastrowid)
    conn.execute("INSERT INTO contracts(order_id, file_id, customer, order_date, requirements_text) VALUES(?,?,?,?,?)",
                 (ids["A"], ids["f"], "山东冠鲁玻璃有限公司", "2026.9.10", "1、精磨四边\n2、客户自提"))
    conn.commit()
    conn.close()
    return ids


@pytest.fixture
def bridge():
    app, fake = testing.make_app()
    fake.users["czwds"] = testing.FakeUser("pw", limits=("orders.confirmed_only",))
    fake.users["xs01"] = testing.FakeUser("pw", membership="basic")
    fake.users["wx01"] = testing.FakeUser("pw", limits=("files.shared_only",), outsourcer=True)
    fake.roles[9] = {"name": "只看资源", "features": ["orders"], "builtin": False}
    fake.users["sc01"] = testing.FakeUser("pw", role=9)
    # 只用得了审单详情、用不了「审几个文件」的岗位（2026-11-08 散件审单那几条的门）
    fake.roles[10] = {"name": "只看审单详情", "features": ["audit", "orders", "orders.inbox"], "builtin": False}
    fake.users["sd01"] = testing.FakeUser("pw", role=10)
    return app, fake, _seed()


def _client(app, *, local: bool = True) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:8660", client=LOCAL if local else ("10.0.0.9", 50000))


def _h(fake, username: str = "czzs") -> dict:
    return {"X-Brain-Gls1": fake.token_for(username), "X-Brain-Name": "%E5%BC%A0%E4%B8%89"}


# ---------------------------------------------------------------- 门

def test_只认本机直连(bridge):
    app, fake, ids = bridge
    body = {"order_ids": [ids["A"]]}
    assert _client(app, local=False).post("/api/bridge/inbox/scan", json=body, headers=_h(fake)).status_code == 403
    proxied = {**_h(fake), "X-Forwarded-For": "1.2.3.4"}
    r = _client(app).post("/api/bridge/inbox/scan", json=body, headers=proxied)
    assert r.status_code == 403 and r.json()["detail"] == "这几条只给本机的手机服务端用。"
    assert _client(app).post("/api/bridge/inbox/scan", json=body, headers=_h(fake)).status_code == 200


def test_令牌_没带401_验不过401_不是本厂401(bridge):
    app, fake, ids = bridge
    c = _client(app)
    body = {"order_ids": [ids["A"]]}
    assert c.post("/api/bridge/inbox/scan", json=body).status_code == 401
    bad = c.post("/api/bridge/inbox/scan", json=body, headers={"X-Brain-Gls1": "gls1.not-a-token"})
    assert bad.status_code == 401
    other = {"X-Brain-Gls1": fake.token_for("czzs", company="mzy")}
    assert c.post("/api/bridge/inbox/scan", json=body, headers=other).status_code == 401


def test_关掉就404(bridge):
    _app, fake, ids = bridge
    app, fake2 = testing.make_app(fake, settings={"bridge": {"enabled": False}})
    r = _client(app).post("/api/bridge/inbox/scan", json={"order_ids": [ids["A"]]}, headers=_h(fake2))
    assert r.status_code == 404


def test_外协人员与岗位用不了审单详情_403(bridge):
    app, fake, ids = bridge
    c = _client(app)
    body = {"order_ids": [ids["A"]]}
    out = c.post("/api/bridge/inbox/scan", json=body, headers=_h(fake, "wx01"))
    assert out.status_code == 403 and "外协" in out.json()["detail"]
    role = c.post("/api/bridge/inbox/scan", json=body, headers=_h(fake, "sc01"))
    assert role.status_code == 403 and "审单详情" in role.json()["detail"]


# ---------------------------------------------------------------- 收件箱

def test_交进收件箱的只有他看得见的单(bridge, monkeypatch):
    app, fake, ids = bridge
    hub = app.state.brain.inbox
    seen: list = []
    monkeypatch.setattr(hub, "scan", lambda order_ids: seen.append(list(order_ids)))
    c = _client(app)
    r = c.post("/api/bridge/inbox/scan", json={"order_ids": [ids["A"], ids["B"], 999]}, headers=_h(fake))
    assert r.status_code == 200 and r.json()["scanned"] == 2 and seen[-1] == [ids["A"], ids["B"]]
    r = c.post("/api/bridge/inbox/scan", json={"order_ids": [ids["A"], ids["B"]]}, headers=_h(fake, "czwds"))
    assert r.json()["scanned"] == 1 and seen[-1] == [ids["A"]], "只看已确认的账号看不见 B"


def test_重新核对_当场零模型算一遍_交给后台(bridge, monkeypatch):
    app, fake, ids = bridge
    hub = app.state.brain.inbox
    asked: list = []
    monkeypatch.setattr(hub, "recheck", lambda oid, include_old=False: asked.append((oid, include_old)))
    c = _client(app)
    r = c.post(f"/api/bridge/inbox/{ids['A']}/recheck", json={"include_old": True}, headers=_h(fake))
    assert r.status_code == 200, r.text
    st = r.json()
    assert asked == [(ids["A"], True)]
    assert st["order_id"] == ids["A"] and st["chip"] and st["level"] and st["reading"] is False
    assert hub.result(ids["A"]) is not None, "当场算的那一份记进了这一家厂那一份收件箱"
    hidden = c.post(f"/api/bridge/inbox/{ids['B']}/recheck", json={}, headers=_h(fake, "czwds"))
    assert hidden.status_code == 404


def test_状态片_正在读那一枚_还没算过的是空串(bridge):
    app, fake, ids = bridge
    hub = app.state.brain.inbox
    c = _client(app)
    c.post(f"/api/bridge/inbox/{ids['A']}/recheck", json={}, headers=_h(fake))
    with hub._lock:                                    # noqa: SLF001 - 模拟后台那一轮正在读 A
        hub._reading.add(ids["A"])                     # noqa: SLF001
    r = c.post("/api/bridge/inbox/states", json={"order_ids": [ids["A"], ids["B"]]}, headers=_h(fake))
    items = r.json()["items"]
    assert items[str(ids["A"])]["chip"] == "正在读" and items[str(ids["A"])]["reading"] is True
    assert items[str(ids["B"])] == {"chip": "", "level": "", "tooltip": "", "reading": False, "said": ""}
    r = c.post("/api/bridge/inbox/states", json={"order_ids": [ids["B"]]}, headers=_h(fake, "czwds"))
    assert r.json()["items"] == {}


def test_停止_只读的人不许(bridge, monkeypatch):
    app, fake, ids = bridge
    hub = app.state.brain.inbox
    stopped: list = []
    monkeypatch.setattr(hub, "stop", lambda: stopped.append(1))
    c = _client(app)
    assert c.post(f"/api/bridge/inbox/{ids['A']}/stop", headers=_h(fake)).status_code == 200
    assert stopped == [1]


# ---------------------------------------------------------------- 合同草稿

def _fake_make(calls: list):
    """假的 `contract_draft.make`：落一份草稿与说明，同真的那一份的形状。"""
    from bll.formats import contract_draft as cd

    def make(conn, order_id, *, cfg=None, should_stop=None, force=False, now=None):
        calls.append((int(order_id), bool(force)))
        d = cd.draft_dir(order_id)
        d.mkdir(parents=True, exist_ok=True)
        path = d / "合同草稿_JX260910001.xlsx"
        path.write_bytes(b"PK-fake-xlsx")
        rows = cd.originals(conn, order_id)
        meta = {"fp": "x", "layout": "contract", "status": "ready", "made_at": "2026-11-08 10:30:05",
                "files": [{"name": path.name, "path": str(path), "asks": ["交期"], "mtime": cd._mtime(path),  # noqa: SLF001
                           "bubbles": ""}],
                "sources": [int(r["id"]) for r in rows]}
        cd._write_meta(int(order_id), meta)            # noqa: SLF001
        return cd.Made(order_id=int(order_id), status="ready", meta=meta)

    return make


def _wait_idle(app, oid, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not app.state.brain.drafts.active(oid):
            return
        time.sleep(0.02)
    raise AssertionError("草稿那一件没在时限里跑完")


def test_合同草稿_看不到价403(bridge):
    app, fake, ids = bridge
    r = _client(app).get(f"/api/bridge/drafts/{ids['A']}", headers=_h(fake, "xs01"))
    assert r.status_code == 403 and "看不到价" in r.json()["detail"]


def test_合同草稿_排一件_状态_取那一份_存进本单_草稿随之拿掉(bridge, monkeypatch):
    from bll.formats import contract_draft as cd
    from bll.store import db

    app, fake, ids = bridge
    calls: list = []
    monkeypatch.setattr(cd, "make", _fake_make(calls))
    c = _client(app)
    oid = ids["A"]
    assert c.get(f"/api/bridge/drafts/{oid}", headers=_h(fake)).json()["status"] == "none"
    r = c.post(f"/api/bridge/drafts/{oid}", json={"force": True}, headers=_h(fake))
    assert r.status_code == 200, r.text
    _wait_idle(app, oid)
    assert calls == [(oid, True)]
    st = c.get(f"/api/bridge/drafts/{oid}", headers=_h(fake)).json()
    assert st["status"] == "ready" and st["stale"] is False
    assert st["files"] == [{"name": "合同草稿_JX260910001.xlsx", "asks": ["交期"], "edited": False}]
    assert st["text"].startswith("11-08 10:30 转好")
    assert "path" not in str(st), "服务器上的路径不出去"
    got = c.get(f"/api/bridge/drafts/{oid}/file", params={"name": "合同草稿_JX260910001.xlsx"}, headers=_h(fake))
    assert got.status_code == 200 and got.content == b"PK-fake-xlsx"
    assert c.get(f"/api/bridge/drafts/{oid}/file", params={"name": "../../x.xlsx"}, headers=_h(fake)).status_code == 404
    saved = c.post(f"/api/bridge/drafts/{oid}/save", json={"name": "合同草稿_JX260910001.xlsx"}, headers=_h(fake))
    body = saved.json()
    assert body["ok"] is True and body["name"].startswith("JX260910001_加工承揽合同_"), body
    assert body["said"].startswith("已存进订单号「JX260910001」名下")
    conn = db.connect()
    try:
        row = conn.execute("SELECT doc_kind, order_id FROM files WHERE id = ?", (body["file_id"],)).fetchone()
    finally:
        conn.close()
    assert (row["doc_kind"], row["order_id"]) == ("converted", oid)
    assert c.get(f"/api/bridge/drafts/{oid}", headers=_h(fake)).json()["status"] == "none", "存进本单之后草稿拿掉"


def test_合同草稿_原件变了不存(bridge, monkeypatch):
    from bll.formats import contract_draft as cd
    from bll.store import db

    app, fake, ids = bridge
    monkeypatch.setattr(cd, "make", _fake_make([]))
    c = _client(app)
    oid = ids["A"]
    c.post(f"/api/bridge/drafts/{oid}", json={}, headers=_h(fake))
    _wait_idle(app, oid)
    conn = db.connect()
    conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                 (oid, "b" * 64, "C:/资料/料单.xls", "xls", "material_list"))
    conn.commit()
    conn.close()
    st = c.get(f"/api/bridge/drafts/{oid}", headers=_h(fake)).json()
    assert st["stale"] is True and st["text"].endswith("原件变了")
    r = c.post(f"/api/bridge/drafts/{oid}/save", json={"name": "合同草稿_JX260910001.xlsx"}, headers=_h(fake))
    assert r.json() == {"ok": False, "said": "这一单的原件变了，这份草稿没存。"}


def test_合同草稿_同一单正在转不再排第二件(bridge, monkeypatch):
    from bll.formats import contract_draft as cd

    app, fake, ids = bridge
    hub = app.state.brain.drafts
    with hub._lock:                                    # noqa: SLF001 - 模拟 A 正排着
        hub._active[ids["A"]] = "running"              # noqa: SLF001
    calls: list = []
    monkeypatch.setattr(cd, "make", _fake_make(calls))
    st = _client(app).post(f"/api/bridge/drafts/{ids['A']}", json={}, headers=_h(fake)).json()
    assert st["status"] == "running" and st["text"] == "正在转"
    assert calls == []


# ---------------------------------------------------------------- 散件审单（2026-11-08「AI审单」页「审几个文件」）

def _loose_file(sha: str, actor: str = "czzs@手机") -> int:
    from bll.store import db

    conn = db.connect()
    fid = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, parse_status, oss_key)"
                           " VALUES(NULL,?,?,?,?, 'registered', 'erpf/blobs/x')",
                           (sha, f"mobile://czzs/{sha[:4]}.txt", "unknown", "unknown")).lastrowid)
    conn.execute("INSERT INTO change_log(actor, action, entity_kind, entity_id, order_id, field, old_value, new_value, note)"
                 " VALUES(?, 'import_file', 'file', ?, NULL, '', '', 'x.txt', '归到「未分类」 · 手机AI审单')", (actor, fid))
    conn.commit()
    conn.close()
    return fid


def test_hello_认得散件_带判法与读文件版本(bridge):
    from bll.inbox.ai_read import READER_REV
    from bll.inbox.service import LOGIC_VERSION

    app, fake, _ids = bridge
    got = _client(app).get("/api/bridge/hello", headers=_h(fake)).json()
    assert got == {"features": ["inbox", "drafts", "loose", "shop", "quote"], "logic_version": LOGIC_VERSION,
                   "reader_rev": READER_REV}
    assert _client(app, local=False).get("/api/bridge/hello", headers=_h(fake)).status_code == 403


def test_散件_排读_问状态_停(bridge):
    app, fake, _ids = bridge
    fid = _loose_file("e" * 64)
    c = _client(app)
    st = c.post("/api/bridge/loose/read", json={"file_ids": [fid]}, headers=_h(fake)).json()
    assert st["audit_key"] and set(st) >= {"reading", "queued", "said", "left", "busy", "version"}
    again = c.post("/api/bridge/loose/states", json={"file_ids": [fid]}, headers=_h(fake)).json()
    assert again["audit_key"] == st["audit_key"]
    assert c.post("/api/bridge/loose/stop", json={"file_ids": [fid]}, headers=_h(fake)).status_code == 200
    r = c.post("/api/bridge/loose/read", json={"file_ids": [999999]}, headers=_h(fake))
    assert r.status_code == 400 and r.json()["detail"] == "没有要审的文件。"


def test_散件_放进已有_与新建_全在别处不建空单(bridge):
    from bll.store import db

    app, fake, ids = bridge
    c = _client(app)
    fid = _loose_file("f" * 64)
    r = c.post("/api/bridge/loose/put", json={"file_ids": [fid], "order_id": ids["B"]}, headers=_h(fake)).json()
    assert r["ok"] and r["attached"] == 1 and not r["created"]
    conn = db.connect()
    before = int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
    conn.close()
    r = c.post("/api/bridge/loose/put", json={"file_ids": [ids["f"]], "new_order": {"customer": "甲"}},
               headers=_h(fake)).json()
    assert not r["ok"]
    conn = db.connect()
    assert int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]) == before
    conn.close()
    more = _loose_file("g" * 64)
    r = c.post("/api/bridge/loose/put", json={"file_ids": [more], "new_order": {"customer": "甲"}}, headers=_h(fake)).json()
    assert r["ok"] and r["created"]


def test_散件_门_岗位没有审几个文件_外协_别人的散件(bridge):
    app, fake, _ids = bridge
    c = _client(app)
    fid = _loose_file("h" * 64, actor="someone@PC")
    assert c.post("/api/bridge/loose/read", json={"file_ids": [fid]}, headers=_h(fake, "sc01")).status_code == 403
    no_files = c.post("/api/bridge/loose/read", json={"file_ids": [fid]}, headers=_h(fake, "sd01"))
    assert no_files.status_code == 403, "有审单详情、没有「审几个文件」"
    assert c.post("/api/bridge/loose/read", json={"file_ids": [fid]}, headers=_h(fake, "wx01")).status_code == 403
    r = c.post("/api/bridge/loose/read", json={"file_ids": [fid]}, headers=_h(fake, "czwds"))
    assert r.status_code == 400, "有限制的人收不进别人登记的散件"


def test_nginx_对外封住_bridge():
    """外网根本到不了这几条（进程那边还只认直连，这是第二道）：nginx 那一份里 /brain/api/bridge/ 一律 404。"""
    conf = (ROOT / "web" / "deploy" / "nginx_brain_web.conf").read_text(encoding="utf-8")
    assert "location ^~ /brain/api/bridge/ { return 404; }" in conf
    assert "location ^~ /brain/api/internal/ { return 404; }" in conf
