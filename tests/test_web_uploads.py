# -*- coding: utf-8 -*-
"""网页版的上传暂存（2026-10-26 网页版第 2 期）：浏览器交上来的文件先落在这个人自己的暂存目录里，真干活的接口收号。

钉的是：名字照原名（只换掉不安全的字）、粘贴的图片照电脑版起名、超限 / 空文件不收、号只认这个人自己的、
用过而没上云的留着（那一行的 src_path 指着它）、上了云的删掉、没人用的过时扫掉；底栏那一句与电脑版同一份写法。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from web.server import staging, testing  # noqa: E402

HTTPS = "https://testserver"


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def test_safe_name_keeps_the_name_and_drops_what_is_unsafe():
    assert staging.safe_name("料单.xls") == "料单.xls"
    assert staging.safe_name("C:\\客户\\冠鲁\\合同.pdf") == "合同.pdf"
    assert staging.safe_name("../../etc/passwd") == "passwd"
    assert staging.safe_name('a:b*c?"d<e>f|g.txt') == "a_b_c__d_e_f_g.txt"
    assert staging.safe_name("") == "未命名"
    assert staging.safe_name("...") == "未命名"
    assert staging.safe_name(".bashrc") == "bashrc"
    long = staging.safe_name("长" * 300 + ".xlsx")
    assert long.endswith(".xlsx") and len(long) == 120 + len(".xlsx")


def test_upload_lands_under_the_users_own_folder_with_its_name():
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        got = client.post("/api/uploads", params={"name": "冠鲁料单.xls"}, content=b"abc" * 10,
                          headers={"X-CSRF-Token": csrf})
        assert got.status_code == 200, got.text
        body = got.json()
    assert body["name"] == "冠鲁料单.xls" and body["size"] == 30
    assert staging.TOKEN_RE.match(body["token"])
    from bll.config import data_path

    folders = list(Path(data_path("web", "users")).glob(f"*/staged/{body['token']}"))
    assert len(folders) == 1, "落在这个人自己的 staged 底下"
    assert (folders[0] / "冠鲁料单.xls").read_bytes() == b"abc" * 10


def test_upload_needs_the_csrf_header():
    app, _fake = testing.make_app()
    client, _csrf = _logged_in(app)
    with client:
        got = client.post("/api/uploads", params={"name": "a.txt"}, content=b"x")
    assert got.status_code in (400, 403)


def test_pasted_images_are_named_like_the_desktop():
    from bll.widgets import pasted

    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        body = client.post("/api/uploads", params={"name": "image.png", "pasted": 1}, content=b"\x89PNG....",
                           headers={"X-CSRF-Token": csrf}).json()
    assert body["name"].startswith(pasted.PASTED_STEM + "_") and body["name"].endswith(".png")


def test_free_name_numbers_a_second_image_in_the_same_second(tmp_path):
    from bll.widgets import pasted

    first = pasted.free_name(tmp_path, "粘贴的图片_x")
    first.write_bytes(b"1")
    second = pasted.free_name(tmp_path, "粘贴的图片_x")
    assert first.name == "粘贴的图片_x.png" and second.name == "粘贴的图片_x_2.png"


def test_too_large_and_empty_files_are_not_kept():
    app, _fake = testing.make_app(settings={"uploads": {"max_mb": 1}})
    client, csrf = _logged_in(app)
    h = {"X-CSRF-Token": csrf}
    with client:
        big = client.post("/api/uploads", params={"name": "大.bin"}, content=b"x" * (1024 * 1024 + 1), headers=h)
        empty = client.post("/api/uploads", params={"name": "空.txt"}, content=b"", headers=h)
    assert big.status_code == 400 and big.json()["detail"] == staging.TOO_LARGE.format(mb=1)
    assert empty.status_code == 400 and empty.json()["detail"] == staging.EMPTY
    from bll.config import data_path

    left = [p for p in Path(data_path("web", "users")).glob("*/staged/*") if p.is_dir()]
    assert left == [], "没收下的不留目录"


class _U:
    """只带上下文的假用户（staging 只用 user.ctx）。"""

    def __init__(self, username: str):
        from types import SimpleNamespace

        from bll.context import RequestContext

        self.ctx = RequestContext(identity=SimpleNamespace(username=username, server_id="jxqc"))


def _staged(user, name="a.txt", data=b"abc") -> tuple[str, Path]:
    import secrets

    token = secrets.token_hex(12)
    folder = staging.root_for(user) / token
    folder.mkdir(parents=True)
    path = folder / name
    path.write_bytes(data)
    return token, path


def test_take_only_knows_this_persons_tokens():
    a, b = _U("aaa"), _U("bbb")
    token, path = _staged(a)
    assert staging.take(a, [token]) == [path]
    with pytest.raises(HTTPException):
        staging.take(b, [token])
    with pytest.raises(HTTPException):
        staging.take(a, ["../" + token])
    with pytest.raises(HTTPException):
        staging.take(a, [])


def test_take_refuses_the_whole_batch_when_one_is_gone():
    a = _U("aaa")
    t1, _p1 = _staged(a, "一.txt")
    with pytest.raises(HTTPException) as err:
        staging.take(a, [t1, "0" * 24])
    assert err.value.detail == staging.NO_FILE


def test_drop_removes_unused_but_not_used():
    a = _U("aaa")
    t1, p1 = _staged(a, "一.txt")
    t2, p2 = _staged(a, "二.txt")
    staging.mark_used(p2)
    staging.drop(a, t1)
    staging.drop(a, t2)
    assert not p1.parent.exists()
    assert p2.exists(), "用过的（进了库、src_path 指着它）不删"


def test_sweep_leaves_fresh_and_used_folders(tmp_path):
    a = _U("aaa")
    t_old, p_old = _staged(a, "旧.txt")
    t_used, p_used = _staged(a, "用过.txt")
    t_new, p_new = _staged(a, "新.txt")
    staging.mark_used(p_used)
    long_ago = time.time() - 3 * 3600
    for p in (p_old.parent, p_used.parent):
        os.utime(p, (long_ago, long_ago))
    removed = staging.sweep(staging.root_for(a), 3600)
    assert removed == 1
    assert not p_old.parent.exists() and p_used.exists() and p_new.exists()


def test_drop_if_on_cloud_deletes_only_when_the_row_has_an_oss_key():
    from bll.store import db

    a = _U("aaa")
    _t1, on_cloud = _staged(a, "上了云.xls")
    _t2, local = _staged(a, "没上云.xls")
    conn = db.connect()
    try:
        fid_cloud = conn.execute("INSERT INTO files(sha256, src_path, oss_key) VALUES(?,?,?)",
                                 ("s1", str(on_cloud), "erpf/blobs/s1")).lastrowid
        fid_local = conn.execute("INSERT INTO files(sha256, src_path, oss_key) VALUES(?,?,?)",
                                 ("s2", str(local), "")).lastrowid
        conn.commit()
        assert staging.drop_if_on_cloud(conn, on_cloud, fid_cloud) is True
        assert staging.drop_if_on_cloud(conn, local, fid_local) is False
    finally:
        conn.close()
    assert not on_cloud.parent.exists()
    assert local.exists() and (local.parent / staging.USED_MARK).exists()


def test_the_footer_ring_sentence_is_the_desktop_one():
    """底栏那一句电脑版与网页同一份：网页照 TEMPLATES 填空，拼出来要与 ring_line / ring_tip 逐字相同。"""
    from bll.widgets import progress_text as pt

    def fill(key, **kw):
        return pt.TEMPLATES[key].format(**kw)

    assert pt.ring_line(35, 100, "料单.xls") == fill("line", verb=pt.VERB_UPLOAD, name="料单.xls", pct=35)
    assert pt.ring_line(1, 4, "") == fill("line_no_name", verb=pt.VERB_UPLOAD, pct=25)
    assert pt.ring_line(0, -1, "a.pdf", "正在取回文件") == fill("line_unknown", verb="正在取回文件", name="a.pdf")
    assert pt.ring_line(0, -1) == fill("line_unknown_no_name", verb=pt.VERB_WORK)
    assert pt.ring_line(5, 0, "x") == ""
    assert pt.ring_tip(3 * 1048576, 8 * 1048576, "料单.xls") == fill(
        "tip", verb=pt.VERB_UPLOAD, name="料单.xls", done_mb="3.0", total_mb="8.0")
    assert pt.ring_tip(0, -1, "料单.xls") == fill("tip_unknown", verb=pt.VERB_UPLOAD, name="料单.xls")
    assert pt.shorten("一" * 30) == "一" * 9 + "…" + "一" * 8
    assert len(pt.shorten("一" * 30)) == pt.LABEL_MAX


def test_shell_hands_the_progress_templates_to_the_browser():
    from bll.widgets import progress_text

    app, _fake = testing.make_app()
    client, _csrf = _logged_in(app)
    with client:
        shell = client.get("/api/shell").json()
    assert shell["progress"] == progress_text.TEMPLATES
