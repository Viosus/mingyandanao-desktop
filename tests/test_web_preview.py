# -*- coding: utf-8 -*-
"""网页版预览窗（2026-10-26 网页版第 2 期）：PDF 逐页尺寸、按页渲成图、缓存；画笔颜色与「第 N / M 页」与电脑版同一份。

钉的是：渲出来的就是电脑版那个渲染器渲的（尺寸照 open_info）；同一页同一档像素第二次不再渲；
没上云的照实说取不到；**文件一个字节都不动**（同电脑版 test_pdf_highlight_readonly 那条底线）。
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
pdfium = pytest.importorskip("pypdfium2")

from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"


def _pdf(path: Path) -> Path:
    doc = pdfium.PdfDocument.new()
    doc.new_page(595, 842)
    doc.new_page(842, 595)
    doc.save(str(path))
    doc.close()
    return path


@pytest.fixture
def two_pages(monkeypatch, tmp_path):
    from bll.store import blobs, db

    app, _fake = testing.make_app()
    pdf = _pdf(tmp_path / "两页.pdf")
    conn = db.connect()
    fid = conn.execute("INSERT INTO files(sha256, src_path, oss_key) VALUES(?,?,?)",
                       ("p1", str(pdf), "erpf/blobs/p1")).lastrowid
    local = conn.execute("INSERT INTO files(sha256, src_path, oss_key) VALUES(?,?,?)",
                         ("p2", str(pdf), "")).lastrowid
    conn.commit()
    conn.close()
    calls = []

    def fake_materialize(_conn, row, **_kw):
        calls.append(int(row["id"]))
        return str(pdf), ""

    monkeypatch.setattr(blobs, "materialize", fake_materialize)
    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: pytest.fail("预览不许补传"))
    return app, fid, local, pdf, calls


def _client(app):
    client = TestClient(app, base_url=HTTPS)
    assert testing.login(client).status_code == 200
    return client


def test_pages_and_settings_are_the_desktop_ones(two_pages):
    from bll.formats import pdf_render
    from bll.widgets import viewer_text

    app, fid, _local, _pdf_path, _calls = two_pages
    with _client(app) as client:
        got = client.get(f"/api/files/{fid}/pages").json()
        plain = client.get("/api/preview/settings").json()
    assert got["pages"] == [[595.0, 842.0], [842.0, 595.0]]
    assert got["max_px"] == pdf_render.PREVIEW_DEFAULTS["max_render_px"]
    assert [(c["name"], c["color"]) for c in got["pen_colors"]] == list(viewer_text.PEN_COLORS)
    assert got["page_label"].replace("{n}", "1").replace("{total}", "2") == viewer_text.page_label(1, 2)
    assert plain["pen_colors"] == got["pen_colors"]


def test_a_page_renders_once_and_the_file_is_untouched(two_pages):
    app, fid, _local, pdf_path, calls = two_pages
    before = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
    with _client(app) as client:
        first = client.get(f"/api/files/{fid}/page/1", params={"px": 777})
        again = client.get(f"/api/files/{fid}/page/1", params={"px": 701})
        beyond = client.get(f"/api/files/{fid}/page/5")
    assert first.status_code == 200 and first.headers["content-type"] == "image/png"
    assert first.content[:8] == b"\x89PNG\r\n\x1a\n"
    from io import BytesIO

    from PIL import Image

    w, h = Image.open(BytesIO(first.content)).size
    assert max(w, h) == 800 and w > h, "按 200 一档往上取整；第 2 页是横的"
    assert again.content == first.content, "同一档像素第二次直接给缓存"
    assert beyond.status_code == 404
    assert hashlib.sha256(pdf_path.read_bytes()).hexdigest() == before
    assert calls.count(fid) == 1, "翻页不每一页都去取件"


def test_not_on_cloud_says_so(two_pages):
    app, _fid, local, _pdf_path, calls = two_pages
    with _client(app) as client:
        got = client.get(f"/api/files/{local}/pages")
    assert got.status_code == 404 and got.json()["detail"] == "这份文件还没上云，网页上取不到。"
    assert local not in calls
