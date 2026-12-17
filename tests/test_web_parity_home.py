# -*- coding: utf-8 -*-
"""网页版对齐电脑版（2026-11-05）：首页、待办、Excel 页、Word 看文字那几处服务端交的东西。

钉的是：
- 首页「订单文件夹」筛空了网格正中那一句的样子由 `home/folders/words` 交，填出来与电脑版首页 / 资源页逐字一样
  （`bll/widgets/folder_text.filtered_none`，两个电脑版页面都转调它，页面代码里不再各写一份）；
- 「新建订单文件夹」那张卡：只看标过「信息收集完全」的文件夹的账号灰着（`home/quick` 的 `disabled`，判据 `limits.confirmed_only`），
  别人不灰；岗位用不了首页那两块的人那两条接口 403；
- 待办每一条带 `can_toggle`（`TodoItem.can_toggle`，首页待办栏照它摆不摆勾选框）；
- Excel 页拖来几份库里的文件只开第一份那半句、没带编号那一句是 `bll/excel/page_text` 那一份；
- Word 看文字（`files/{id}/docx_text`）：全文照电脑版资源页那一份抽（`viewer_text.docx_text_or_empty`），标题「预览：X」，
  一个字没读出来说那半句原因；不是 .docx 的 400；没上云的照实说取不到；文件一个字节都不动。
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from tests.test_web_context import _real_todo_path  # noqa: E402
from web.server import testing  # noqa: E402

HTTPS = "https://testserver"


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


# ── 首页「订单文件夹」 ────────────────────────────────────────────────────


def test_the_filtered_to_zero_sentence_is_the_desktop_one():
    from bll.widgets import folder_text

    app, _fake = testing.make_app()
    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/home/folders/words").json()
    note = folder_text.filter_note("客户「冠鲁」", "missing")
    assert got["filtered_none"].replace("{note}", note) == folder_text.filtered_none(note)
    assert folder_text.filtered_none(note) == f"按现在的筛选列出来 0 个订单文件夹（{note}）。"


def test_the_desktop_pages_take_the_sentence_from_bll():
    """首页与资源页那一句只在 bll 一处：页面代码里不再各写一份（两份迟早一边改了另一边没改）。"""
    for rel in ("activity/home_activity.py", "activity/orders_activity.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "按现在的筛选列出来" not in text, rel
        # 资源页走 `grid_empty_text`（连列不出那一句一起），它里面转调的就是 filtered_none
        assert "filtered_none" in text or "grid_empty_text" in text, rel
    from bll.widgets import folder_text

    assert folder_text.grid_empty_text("按客户 冠鲁 筛选") == folder_text.filtered_none("按客户 冠鲁 筛选")


def test_new_order_folder_is_greyed_only_for_confirmed_only_accounts():
    from bll.auth import limits

    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czwd": testing.FakeUser("pw", name="王德", limits=(limits.CONFIRMED_ONLY,))})
    app, _fake = testing.make_app(fake)
    client, _h = _logged_in(app)
    with client:
        plain = client.get("/api/home/quick").json()
    other, _h2 = _logged_in(app, "czwd")
    with other:
        held = other.get("/api/home/quick").json()
    assert plain["disabled"] == []
    assert held["disabled"] == ["new_order_folder"]
    # 卡片照样摆着（灰着，不是不摆）
    assert "new_order_folder" in [c["key"] for c in held["cards"]]


def test_a_role_without_the_home_blocks_gets_403():
    roles = {**testing.default_roles(), 9: {"name": "只看资源", "features": ["home", "orders"], "builtin": False}}
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三", role=9)}, roles=roles)
    app, _fake = testing.make_app(fake)
    client, _h = _logged_in(app)
    with client:
        assert client.get("/api/home/folders/words").status_code == 403
        assert client.get("/api/home/quick").status_code == 403


# ── 待办 ────────────────────────────────────────────────────────────────


def test_every_todo_says_whether_it_can_be_ticked(monkeypatch):
    _real_todo_path(monkeypatch)
    app, _fake = testing.make_app()
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/todos", json={"title": "回电话给冠鲁"}, headers=h).json()
    item = next(t for t in got["items"] if t["title"] == "回电话给冠鲁")
    assert item["can_toggle"] is True


# ── Excel 页 ────────────────────────────────────────────────────────────


def test_excel_library_drop_words_are_the_desktop_ones():
    from bll.excel import page_text as pt

    app, _fake = testing.make_app()
    client, _h = _logged_in(app)
    with client:
        said = client.get("/api/excel/meta").json()["said"]
    assert said["no_library_id"] == pt.NO_LIBRARY_ID
    assert said["only_first"].replace("{n}", "2") == pt.only_first(2)
    assert said["only_first"].replace("{n}", "1") == pt.only_first(1)


# ── Word 看文字 ─────────────────────────────────────────────────────────


def _docx(path: Path, paragraphs=(), table=None) -> Path:
    from docx import Document

    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    if table:
        t = doc.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, value in enumerate(row):
                t.cell(r, c).text = value
    doc.save(str(path))
    return path


@pytest.fixture
def words(monkeypatch, tmp_path):
    from bll.store import blobs, db

    app, _fake = testing.make_app()
    full = _docx(tmp_path / "下单资料.docx", ["工程玻璃定作加工合同", "需方：冠鲁"], [["编号", "宽"], ["C1", "1500"]])
    empty = _docx(tmp_path / "空的.docx")
    pdf = tmp_path / "图.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")
    conn = db.connect()
    ids = {}
    for key, path, oss in (("full", full, "erpf/blobs/d1"), ("empty", empty, "erpf/blobs/d2"),
                           ("pdf", pdf, "erpf/blobs/d3"), ("local", full, "")):
        ids[key] = conn.execute("INSERT INTO files(sha256, src_path, oss_key) VALUES(?,?,?)",
                                (f"d-{key}", str(path), oss)).lastrowid
    conn.commit()
    conn.close()
    by_id = {ids["full"]: full, ids["empty"]: empty, ids["pdf"]: pdf}
    monkeypatch.setattr(blobs, "materialize", lambda _conn, row, **_kw: (str(by_id[int(row["id"])]), ""))
    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: pytest.fail("预览不许补传"))
    return app, ids, full


def test_docx_text_is_the_desktop_text(words):
    from bll.widgets import viewer_text

    app, ids, full = words
    before = hashlib.sha256(full.read_bytes()).hexdigest()
    client, _h = _logged_in(app)
    with client:
        got = client.get(f"/api/files/{ids['full']}/docx_text").json()
    assert got["text"] == viewer_text.docx_text_or_empty(full)
    assert "需方：冠鲁" in got["text"] and "C1 | 1500" in got["text"]
    assert got["title"] == viewer_text.docx_title("下单资料.docx") == "预览：下单资料.docx"
    assert got["said"] == ""
    assert hashlib.sha256(full.read_bytes()).hexdigest() == before


def test_docx_with_no_words_says_why(words):
    from bll.widgets import viewer_text

    app, ids, _full = words
    client, _h = _logged_in(app)
    with client:
        got = client.get(f"/api/files/{ids['empty']}/docx_text").json()
    assert got["text"] == ""
    assert got["said"] == viewer_text.docx_empty("空的.docx") + "。"


def test_docx_text_refuses_other_files_and_files_not_on_cloud(words):
    from web.server.routers.preview import NOT_DOCX
    from web.server.routers.resources import NOT_UPLOADED

    app, ids, _full = words
    client, _h = _logged_in(app)
    with client:
        other = client.get(f"/api/files/{ids['pdf']}/docx_text")
        local = client.get(f"/api/files/{ids['local']}/docx_text")
    assert other.status_code == 400 and other.json()["detail"] == NOT_DOCX
    assert local.status_code == 404 and local.json()["detail"] == NOT_UPLOADED


def test_the_desktop_word_preview_uses_the_same_reader(tmp_path):
    """电脑版资源页的 Word 看文字转调 `viewer_text.docx_text_or_empty`（网页版同一份），那几句也取自 viewer_text。
    2026-12-16 起 Word 进右半屏那扇预览窗，窗的标题由它照 `docx_title` 起（`ui/widgets/half_preview.py`）。"""
    from bll.widgets import viewer_text

    text = (ROOT / "activity" / "orders_activity.py").read_text(encoding="utf-8")
    assert "docx_text_or_empty" in text and "docx_empty(" in text
    assert "docx_title(" in (ROOT / "ui" / "widgets" / "half_preview.py").read_text(encoding="utf-8")
    path = _docx(tmp_path / "a.docx", ["一行"])
    assert viewer_text.docx_text_or_empty(path) == "一行"
    assert viewer_text.docx_text_or_empty(tmp_path / "没有.docx") == ""
