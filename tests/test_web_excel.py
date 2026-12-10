# -*- coding: utf-8 -*-
"""网页版 Excel 编辑页（2026-10-26 网页版第 2 期）：照电脑版 `activity/excel_activity.py`。

钉的是电脑版 2026-10-12 修过的那几处在网页上也成立：数字按数字写、编号与公式与空格照原样、只写改过的那几格、
第二次保存照样回传、保存会丢东西没问过一格不写、老 .xls / 假 xls 转成 xlsx 登记成库里新的一份（单与客户跟过去）、
图片只读显示（缩略图 + 原图）、点名的分表不在就如实说、跳不过去的行不假装跳到了；外加网页版自己的：工作副本按人分、
别处在打开之后存过不写（回 conflict，选「仍然保存」才写进别处那一份）、别人的副本看不见。
字一律是 `bll/excel/page_text`（电脑版同一份）给的。零联网：云存储用一份记在内存里的假的。
"""

from __future__ import annotations

import sys
import time
from io import BytesIO
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from bll.excel import page_text as pt  # noqa: E402
from web.server import excel_work, testing  # noqa: E402

HTTPS = "https://testserver"
OWNER = f"{testing.COMPANY}|czzs"

_HTML_XLS = ('<html><head><meta http-equiv="Content-Type" content="text/html; charset=utf-8">'
             '</head><body><table><tr><td>玻璃编号</td><td>数量</td></tr>'
             '<tr><td>甲-01</td><td>5</td></tr></table></body></html>')


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def _wait_job(app, job_id, owner=OWNER, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app.state.brain.jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _run(app, client, csrf, path, body, owner=OWNER):
    resp = client.post(f"/api/excel/{path}", json=body, headers={"X-CSRF-Token": csrf})
    assert resp.status_code == 200, resp.text
    job = _wait_job(app, resp.json()["job"], owner)
    assert job.state == "done", job.error
    return job.result


def _xlsx_bytes(build) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    build(wb)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _two_sheets(wb):
    a = wb.active
    a.title = "甲"
    for col, v in zip("ABCD", ("编号", "宽", "高", "备注")):
        a[f"{col}1"] = v
    a["A2"] = "BL-1"
    a["B2"] = 1200
    b = wb.create_sheet("乙")
    b["A1"] = "乙表"


def _upload(client, csrf, name, data) -> str:
    got = client.post("/api/uploads", params={"name": name}, content=data, headers={"X-CSRF-Token": csrf})
    assert got.status_code == 200, got.text
    return got.json()["token"]


def _import(app, client, csrf, name, data, **extra):
    token = _upload(client, csrf, name, data)
    return _run(app, client, csrf, "import", {"token": token, **extra})


def _book(work):
    from openpyxl import load_workbook

    return load_workbook(str(work.path))


class FakeOss:
    """记在内存里的云存储：只认 object_exists / put_object / get_object 三样（blobs 只用这三样）。"""

    def __init__(self):
        from bll.store import oss

        self.cfg = oss.OssConfig(endpoint="oss-cn-beijing.aliyuncs.com", bucket="", access_key_id="k",
                                 access_key_secret="s")
        self.objects: dict = {}
        self.puts: list = []

    def object_exists(self, key):
        return key in self.objects

    def put_object(self, key, data, **_kw):
        self.objects[key] = bytes(data)
        self.puts.append(key)

    def get_object(self, key, **_kw):
        from bll.store import oss

        if key not in self.objects:
            raise oss.OssUnavailable("云上没有这个对象")
        return self.objects[key]


@pytest.fixture(autouse=True)
def _fresh_work_store(monkeypatch):
    """开着的工作副本记在进程里：每条用例一份新的（沙箱库每条都是新的，文件编号会重来）。"""
    monkeypatch.setattr(excel_work, "WORKS", excel_work.WorkStore())


@pytest.fixture
def cloud(monkeypatch):
    from bll.store import oss

    fake = FakeOss()
    monkeypatch.setattr(oss, "load_client", lambda *a, **k: fake)
    return fake


def test_meta_hands_over_the_desktop_names_and_shapes():
    app, _fake = testing.make_app()
    client, _csrf = _logged_in(app)
    with client:
        got = client.get("/api/excel/meta").json()
    assert got["title"] == pt.PAGE_TITLE == "Excel 编辑"
    assert got["names"]["open"] == "打开表格文件" and got["names"]["convert"] == "转成 xlsx"
    assert got["said"]["discard_body"].format(n=3) == pt.discard_body(3) == "不保存这 3 处改动就换走？"
    assert got["said"]["pasted"].format(rows=2, cols=2) == pt.pasted(2, 2) == "已粘贴 2 行 2 列。"
    assert got["said"]["save_label"].format(n=4) == pt.save_label(4) == "保存（4 处改动）"
    assert got["image_row_min_px"] == 72


def test_a_local_file_is_registered_first_then_opened_like_the_desktop():
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        got = _import(app, client, csrf, "冠鲁料单.xlsx", _xlsx_bytes(_two_sheets))
    assert got["ok"] and got["editable"] and got["sheets"] == ["甲", "乙"] and got["sheet"] == "甲"
    assert got["grid"]["columns"][:4] == ["A", "B", "C", "D"]
    assert got["grid"]["rows"][1][:2] == ["BL-1", "1200"], "格子里摆的字照电脑版 shown_value（str）"
    assert got["said"].startswith("冠鲁料单.xlsx：已登记档案（没有解析内容）。")
    assert "已打开 冠鲁料单.xlsx 的「甲」。" in got["said"]
    from bll.store import db

    conn = db.connect()
    try:
        row = conn.execute("SELECT parse_status FROM files WHERE id = ?", (got["file_id"],)).fetchone()
    finally:
        conn.close()
    assert row is not None and row[0] == "registered", "只登记档案，不解析"


def test_numbers_codes_formulas_and_blanks_are_written_like_the_desktop():
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        got = _import(app, client, csrf, "值.xlsx", _xlsx_bytes(_two_sheets))
        saved = _run(app, client, csrf, "save", {
            "file_id": got["file_id"], "sid": got["sid"], "base_sha": got["base_sha"], "sheet": "甲",
            "cells": [{"row": 2, "col": 2, "text": "1,300"}, {"row": 2, "col": 3, "text": "007"},
                      {"row": 2, "col": 4, "text": "=B2*2"}, {"row": 1, "col": 4, "text": ""}]})
    assert saved["ok"] and saved["saved"] == 4
    assert saved["said"].startswith(pt.saved(4) + "　没有回传云端："), "沙箱里没配云存储：照实说没回传"
    ws = _book(excel_work.WORKS.get(OWNER, saved["sid"]))["甲"]
    assert ws["B2"].value == 1300 and isinstance(ws["B2"].value, int)
    assert ws["C2"].value == "007" and ws["D2"].value == "=B2*2" and ws["D1"].value is None
    assert ws["A2"].value == "BL-1", "没改的格子一格不动"


def test_saved_but_not_uploaded_edits_survive_reopening_for_that_person():
    """回传没成（沙箱里没配云存储）：存下的改动留在这个人的副本里，再打开（刷新页面）接着用它，不拿原件盖掉。"""
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        got = _import(app, client, csrf, "留着.xlsx", _xlsx_bytes(_two_sheets))
        saved = _run(app, client, csrf, "save", {
            "file_id": got["file_id"], "sid": got["sid"], "base_sha": got["base_sha"], "sheet": "甲",
            "cells": [{"row": 2, "col": 2, "text": "1300"}]})
        assert "没有回传云端" in saved["said"]
        again = _run(app, client, csrf, "open", {"file_id": got["file_id"]})
    assert again["sid"] == saved["sid"] and again["grid"]["rows"][1][1] == "1300"


def test_saving_again_goes_up_to_the_cloud_too(cloud):
    """电脑版 (a)：第二次保存照样存得上、照样回传（同一秒里连存两次也算改动，不当成躺着的老备份）。"""
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        got = _import(app, client, csrf, "云上的.xlsx", _xlsx_bytes(_two_sheets))
        assert "已打开 云上的.xlsx 的「甲」。" in got["said"]
        first = _run(app, client, csrf, "save", {
            "file_id": got["file_id"], "sid": got["sid"], "base_sha": got["base_sha"], "sheet": "甲",
            "cells": [{"row": 2, "col": 2, "text": "1300"}]})
        assert first["ok"] and first["said"] == pt.saved(1) + "　已把本机改过的 云上的.xlsx 回传云端。"
        assert first["base_sha"] != got["base_sha"]
        second = _run(app, client, csrf, "save", {
            "file_id": got["file_id"], "sid": first["sid"], "base_sha": first["base_sha"], "sheet": "甲",
            "cells": [{"row": 2, "col": 3, "text": "2400"}]})
        assert second["ok"] and second["said"] == pt.saved(1) + "　已把本机改过的 云上的.xlsx 回传云端。"
        again = _run(app, client, csrf, "open", {"file_id": got["file_id"]})
    assert again["base_sha"] == second["base_sha"]
    rows = again["grid"]["rows"]
    assert rows[1][1] == "1300" and rows[1][2] == "2400", "重新打开是回传上去的那一份"
    assert len(cloud.puts) == 3, "导入一次、两次保存各回传一次"


def test_a_save_after_someone_else_saved_asks_first_and_force_writes_into_their_copy():
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        got = _import(app, client, csrf, "两人.xlsx", _xlsx_bytes(_two_sheets))
        from bll.store import db

        conn = db.connect()
        try:
            conn.execute("UPDATE files SET sha256 = ? WHERE id = ?", ("别处存过的", got["file_id"]))
            conn.commit()
        finally:
            conn.close()
        body = {"file_id": got["file_id"], "sid": got["sid"], "base_sha": got["base_sha"], "sheet": "甲",
                "cells": [{"row": 2, "col": 2, "text": "1500"}]}
        held = _run(app, client, csrf, "save", body)
        assert held == {"ok": False, "conflict": True, "said": pt.CONFLICT_SAID}
        forced = _run(app, client, csrf, "save", {**body, "force": True})
    assert forced["ok"] and forced["reload"], "写进别处那一份：浏览器上摆的要重读"
    assert _book(excel_work.WORKS.get(OWNER, forced["sid"]))["甲"]["B2"].value == 1500


def test_a_lossy_book_says_what_will_be_lost_and_needs_the_confirm_flag(tmp_path):
    from tools.win7_dialog_sweep import make_lossy_xlsx

    src = make_lossy_xlsx(tmp_path / "嵌入图.xlsx")
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        got = _import(app, client, csrf, "嵌入图.xlsx", src.read_bytes())
        assert got["lossy"] == ["格子里的 1 张图片（WPS 嵌入）"]
        assert got["lossy_body"] == pt.lossy_body(got["lossy"]) == "这份表里的格子里的 1 张图片（WPS 嵌入）存不进去，照样保存？"
        assert got["grid"]["image_cells"] == [[0, 2]] and got["grid"]["rows"][0][2] == "", "嵌入格的图那一格摆空"
        body = {"file_id": got["file_id"], "sid": got["sid"], "base_sha": got["base_sha"], "sheet": "料单",
                "cells": [{"row": 2, "col": 2, "text": "99"}]}
        refused = _run(app, client, csrf, "save", body)
        assert refused["ok"] is False and refused["said"] == pt.lossy_refused(got["lossy"])
        work = excel_work.WORKS.get(OWNER, got["sid"])
        assert _book(work)["料单"]["B2"].value is None, "没问过一格不写"
        ok = _run(app, client, csrf, "save", {**body, "confirm_lossy": True})
    assert ok["ok"] and _book(excel_work.WORKS.get(OWNER, ok["sid"]))["料单"]["B2"].value == 99


def test_switching_sheets_and_naming_a_sheet_and_a_cell():
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        got = _import(app, client, csrf, "两表.xlsx", _xlsx_bytes(_two_sheets))
        other = _run(app, client, csrf, "sheet", {"file_id": got["file_id"], "sid": got["sid"], "sheet": "乙"})
        assert other["ok"] and other["grid"]["rows"][0][0] == "乙表"
        assert other["said"] == pt.opened("两表.xlsx", "乙") == "已打开 两表.xlsx 的「乙」。"
        missing = _run(app, client, csrf, "open", {"file_id": got["file_id"], "sheet": "丙"})
        assert missing["sheet"] == "甲" and missing["said"].endswith(pt.missing_sheet("丙", "甲"))
        assert missing["said"].startswith("这份文件还没上云（"), "读的不是云端那一份时取件那一句在前（电脑版 fetch_then）"
        focused = _run(app, client, csrf, "open", {"file_id": got["file_id"], "sheet": "甲", "cell": "B2"})
        assert focused["grid"]["focus"] == {"row": 1, "col": 1}
        assert focused["said"].endswith("已打开 两表.xlsx 的「甲」。　已停在第 2 行。")
        far = _run(app, client, csrf, "open", {"file_id": got["file_id"], "row": 900, "col": 1})
    assert far["grid"]["focus"] is None
    assert far["said"].endswith("这一处在第 900 行，而这里只显示了前 2 行，跳不过去。")


def test_an_html_fake_xls_converts_into_a_new_library_file_under_the_same_order():
    from bll.store import db

    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        got = _import(app, client, csrf, "ERP导出.xls", _HTML_XLS.encode("utf-8"))
        assert got["convertible"] and not got["editable"] and got["sheets"] == []
        assert got["said"].endswith(pt.HTML_XLS)
        conn = db.connect()
        try:
            oid = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260101001','冠鲁')").lastrowid
            conn.execute("UPDATE files SET order_id = ?, customer = ? WHERE id = ?", (oid, "冠鲁", got["file_id"]))
            conn.commit()
        finally:
            conn.close()
        made = _run(app, client, csrf, "convert", {"file_id": got["file_id"], "sid": got["sid"]})
    assert made["ok"] and made["editable"] and made["file_id"] != got["file_id"]
    assert made["grid"]["rows"][0][0] == "玻璃编号"
    assert made["said"].startswith("已把 ERP导出.xls 转成 ERP导出_") and "（原件没有动）。　登记成库里新的一份。" in made["said"]
    conn = db.connect()
    try:
        row = conn.execute("SELECT order_id, customer FROM files WHERE id = ?", (made["file_id"],)).fetchone()
    finally:
        conn.close()
    assert row[0] == oid and row[1] == "冠鲁", "原件那一行的单与客户跟过去"


def test_floating_images_come_as_thumbnails_and_originals_and_other_people_cannot_see_them():
    from openpyxl.drawing.image import Image as XlImage
    from PIL import Image

    def build(wb):
        buf = BytesIO()
        Image.new("RGB", (40, 30), (220, 20, 20)).save(buf, format="PNG")
        buf.seek(0)
        ws = wb.active
        ws.title = "料单"
        ws["A1"] = "编号"
        ws["B2"] = "这里有图"
        ws.add_image(XlImage(buf), "B2")

    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw"), "czls": testing.FakeUser("pw2")})
    app, _fake = testing.make_app(fake)
    client, csrf = _logged_in(app)
    with client:
        got = _import(app, client, csrf, "有图.xlsx", _xlsx_bytes(build))
        assert got["grid"]["images"] == [{"row": 1, "col": 1, "ref": "float:0"}]
        assert got["said"].endswith("已打开 有图.xlsx 的「料单」。　表里有 1 张图片。")
        sid = got["sid"]
        thumb = client.get(f"/api/excel/{sid}/thumb", params={"sheet": "料单", "ref": "float:0"})
        assert thumb.status_code == 200 and thumb.content.startswith(b"\x89PNG")
        full = client.get(f"/api/excel/{sid}/image", params={"sheet": "料单", "ref": "float:0"})
        assert full.status_code == 200 and full.headers["content-type"] == "image/png"
        nope = client.get(f"/api/excel/{sid}/image", params={"sheet": "料单", "ref": "float:7"})
        assert nope.status_code == 422 and nope.json()["detail"] == "这张图在文件里找不到了。"
        down = client.get(f"/api/excel/{sid}/download")
        assert down.status_code == 200 and "attachment" in down.headers["content-disposition"]
    other, _csrf2 = _logged_in(app, "czls", "pw2")
    with other:
        assert other.get(f"/api/excel/{sid}/thumb", params={"sheet": "料单", "ref": "float:0"}).status_code == 404
        assert other.get(f"/api/excel/{sid}/download").json()["detail"] == pt.COPY_GONE


def test_a_file_whose_body_is_on_another_machine_says_it_is_not_on_the_cloud():
    from bll.store import db

    app, _fake = testing.make_app()
    conn = db.connect()
    try:
        fid = conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES(?,?,?)",
                           ("x", "Z:/别的电脑/表.xlsx", "material_list")).lastrowid
        conn.commit()
    finally:
        conn.close()
    client, csrf = _logged_in(app)
    with client:
        got = _run(app, client, csrf, "open", {"file_id": fid})
        gone = _run(app, client, csrf, "open", {"file_id": 999999})
    assert got == {"ok": False, "said": pt.NOT_UPLOADED}
    assert gone == {"ok": False, "said": excel_work.FILE_GONE}


def test_bad_requests_say_why():
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        bad_token = client.post("/api/excel/import", json={"token": "x"}, headers={"X-CSRF-Token": csrf})
        assert bad_token.status_code == 400
        got = _import(app, client, csrf, "表.xlsx", _xlsx_bytes(_two_sheets))
        base = {"file_id": got["file_id"], "sid": got["sid"], "base_sha": got["base_sha"], "sheet": "甲"}
        bad_cell = _run(app, client, csrf, "save", {**base, "cells": [{"row": 0, "col": 1, "text": "1"}]})
        nothing = _run(app, client, csrf, "save", {**base, "cells": []})
        no_csrf = client.post("/api/excel/save", json={**base, "cells": []})
    assert bad_cell == {"ok": False, "said": excel_work.BAD_CELLS}
    assert nothing == {"ok": False, "said": excel_work.NOT_EDITED}
    assert no_csrf.status_code == 403


def test_working_copies_live_under_each_persons_own_folder_and_old_ones_are_cleared():
    app, _fake = testing.make_app()
    client, csrf = _logged_in(app)
    with client:
        got = _import(app, client, csrf, "表.xlsx", _xlsx_bytes(_two_sheets))
        work = excel_work.WORKS.get(OWNER, got["sid"])
        assert work.path.parent.parent.name == "excel" and "czzs" in str(work.path)
        first = work.folder
        sids = [got["sid"]]
        for _ in range(excel_work.MAX_PER_PERSON):
            sids.append(_run(app, client, csrf, "open", {"file_id": got["file_id"]})["sid"])
    assert not first.exists(), "一个人开着的超过上限，最久没动的那份收掉"
    assert excel_work.WORKS.get(OWNER, sids[0]) is None and excel_work.WORKS.get(OWNER, sids[-1]) is not None


def test_desktop_and_web_share_the_page_text():
    """电脑版 Excel 页转调 page_text：几句话两边逐字一样（电脑版自己的离屏用例另锁着它们照旧）。"""
    assert pt.col_letter(27) == "AA" and pt.cell_ref(5, 4) == "D5"
    assert pt.shown_value(None) == "" and pt.shown_value(1200) == "1200" and pt.shown_value("=x", True) == ""
    assert pt.paste_rows("1\t2\n3\t4\n\n") == [["1", "2"], ["3", "4"]]
    assert pt.focus_target((0, 1), 5, 5) == (None, 0, "")
    assert pt.focus_target((3, 9), 5, 4) == (2, 3, "已停在第 3 行。")
    assert pt.opened("a.xlsx", "甲", "", 2) == "已打开 a.xlsx 的「甲」。　表里有 2 张图片。"
    assert pt.resync_said(False, "云存储未启用") == "　没有回传云端：云存储未启用"
    assert pt.save_label(0) == "保存"
