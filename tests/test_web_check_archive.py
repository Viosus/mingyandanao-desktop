# -*- coding: utf-8 -*-
"""网页版核对页读压缩包（2026-11-24 用户：「核对功能里目前不知是否可以放进压缩文件进行读取」）。

电脑版 1.17.0 起拖进核对框就把压缩包拆成一份份；网页版原先整包一行、跑核对时服务器上才解，框里拿不掉单份、
每一份没有自己的说明，报告「在哪儿」还可能露出服务器上的缓存目录。现在放进框时交给 `check/take`，服务端照电脑版
那一套拆开、每一份挂一个暂存号（`staging.expand_archives`，整理页同一份 `expand_members`）。
"""

from __future__ import annotations

import io
import sys
import time
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"
A_TEXT = "2026-10-26 10:00 王：交期 9 月 30 日\n2026-10-26 10:01 李：好的\n"
B_TEXT = "2026-10-26 10:00 王：交期 10 月 8 日\n2026-10-26 10:01 李：好的\n"


def _logged_in(app):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, "czzs", "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _upload(client, h, name, data):
    got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


def _zip_bytes(members: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _wait_job(app, job_id, timeout=20.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        job = jobs.get(job_id, "jxqc|czzs")
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


@pytest.fixture
def app():
    app, _fake = testing.make_app()
    return app


def test_take_turns_an_archive_into_its_members(app):
    client, h = _logged_in(app)
    with client:
        z = _upload(client, h, "聊天.zip", _zip_bytes({"甲.txt": A_TEXT.encode("utf-8"), "乙.txt": B_TEXT.encode("utf-8")}))
        plain = _upload(client, h, "单独.txt", A_TEXT.encode("utf-8"))
        got = client.post("/api/check/take", json={"entries": [{"token": z, "name": "聊天.zip"},
                                                                 {"token": plain, "name": "单独.txt"}]},
                          headers=h).json()
        assert sorted(k["name"] for k in got["keep"]) == ["乙.txt", "单独.txt", "甲.txt"]
        assert plain in [k["token"] for k in got["keep"]], "不是压缩包的原样交回"
        assert z not in [k["token"] for k in got["keep"]], "拆开了的那个号删掉"
        assert "压缩包「聊天.zip」解开了 2 份" in got["note"]
        # 拆出来的每一份都有自己的号，拿它们跑核对；报告里没有服务器上的目录
        members = {k["name"]: k["token"] for k in got["keep"]}
        run = client.post("/api/check/run", json={"boxes": [
            {"sources": [{"src": f"staged-{members['甲.txt']}"}]},
            {"sources": [{"src": f"staged-{members['乙.txt']}"}]},
        ]}, headers=h).json()
        job = _wait_job(app, run["job_id"])
    assert job.state == "done", job.error
    blob = repr(job.result)
    from bll.config import data_root

    root = str(data_root())
    assert root not in blob and root.replace("\\", "/") not in blob
    assert [f["name"] for f in job.result["boxes"][0]["files"]] == ["甲.txt"]


def test_an_archive_that_cannot_be_opened_stays_as_it_is(app):
    client, h = _logged_in(app)
    with client:
        bad = _upload(client, h, "坏.rar", b"Rar!\x1a\x07\x01\x00" + b"\x00" * 40)
        got = client.post("/api/check/take", json={"entries": [{"token": bad, "name": "坏.rar"}]}, headers=h).json()
    assert [k["token"] for k in got["keep"]] == [bad]
    assert "解不开" in got["note"]


def test_a_folder_with_an_archive_gives_the_members(app):
    client, h = _logged_in(app)
    with client:
        z = _upload(client, h, "资料.zip", _zip_bytes({"甲.txt": A_TEXT.encode("utf-8")}))
        t = _upload(client, h, "乙.txt", B_TEXT.encode("utf-8"))
        got = client.post("/api/check/folder", json={"folder": "订单", "entries": [
            {"token": z, "rel": "资料.zip"}, {"token": t, "rel": "乙.txt"}]}, headers=h).json()
    # 文件夹里扫到的照电脑版那一套挑（纯文本不算单据、不收）；收下的压缩包拆成里面的一份份
    names = [k["name"] for k in got["keep"]]
    assert "甲.txt" in names and "资料.zip" not in names
    assert "解开了 1 份" in got["note"]


def test_a_library_archive_does_not_leak_server_paths(app):
    """库里放进来的是压缩包：跑核对那一下才解，里面那几份落在服务器的压缩包缓存里，报告里也按文件名换掉。"""
    import hashlib

    from bll.config import data_root
    from bll.store import db

    local = data_root() / "exports" / "资料.zip"
    local.parent.mkdir(parents=True, exist_ok=True)
    data = _zip_bytes({"甲.txt": A_TEXT.encode("utf-8")})
    local.write_bytes(data)
    conn = db.connect()
    oid = conn.execute("INSERT INTO orders(order_no, customer, status) VALUES(?,?,?)",
                       ("JX260910001", "某某", "complete")).lastrowid
    fid = conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind, customer) VALUES(?,?,?,?,?)",
                       (oid, hashlib.sha256(data).hexdigest(), str(local), "other", "某某")).lastrowid
    conn.commit()
    conn.close()
    client, h = _logged_in(app)
    with client:
        t = _upload(client, h, "乙.txt", B_TEXT.encode("utf-8"))
        run = client.post("/api/check/run", json={"boxes": [{"sources": [{"src": f"lib-{fid}"}]},
                                                            {"sources": [{"src": f"staged-{t}"}]}]},
                          headers=h).json()
        job = _wait_job(app, run["job_id"])
    assert job.state == "done", job.error
    blob = repr(job.result)
    root = str(data_root())
    assert root not in blob and root.replace("\\", "/") not in blob, "服务器上的目录不上屏"
    assert "甲.txt" in blob
