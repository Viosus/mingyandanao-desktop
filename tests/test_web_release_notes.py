# -*- coding: utf-8 -*-
"""网页版更新公告（2026-12-07，`web/server/routers/release_notes.py`）：正文与电脑版同一份、看过按人记、新人不弹、老用户弹一次。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from bll import release_notes as rn  # noqa: E402
from web.server import testing  # noqa: E402

HTTPS = "https://testserver"
CLIENT_SRC = ROOT / "web" / "client" / "src"
ONE = [rn.Section("99.0.0", "2099-01-01", ("新的一条",))]


def _client(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


@pytest.fixture
def notes(monkeypatch):
    monkeypatch.setattr(rn, "read", lambda path=None: list(ONE))
    monkeypatch.setattr(rn, "current_version", lambda: "99.0.0")
    monkeypatch.setattr(rn, "AUTO", True)


def test_the_shell_carries_the_same_notes_and_a_new_person_is_not_popped(notes):
    app, _fake = testing.make_app()
    client, _csrf = _client(app)
    with client:
        got = client.get("/api/shell").json()["release_notes"]
    assert got["button"] == rn.BUTTON_NAME and got["title"] == rn.DIALOG_TITLE and got["close"] == rn.CLOSE_NAME
    assert got["sections"] == [{"heading": "99.0.0（2099-01-01）", "lines": ["新的一条"]}]
    assert got["unseen"] is False, "目录里什么都没有的新人记成这一版看过、不弹"


def test_someone_who_used_the_web_before_sees_it_once(notes):
    app, _fake = testing.make_app()
    client, csrf = _client(app)
    with client:
        assert client.put("/api/prefs", json={"theme": "dark"}, headers={"X-CSRF-Token": csrf}).status_code == 200
        assert client.get("/api/shell").json()["release_notes"]["unseen"] is True
        assert client.post("/api/release-notes/seen").status_code == 403, "要过会话检查"
        assert client.post("/api/release-notes/seen", headers={"X-CSRF-Token": csrf}).json() == {"ok": True}
        assert client.get("/api/shell").json()["release_notes"]["unseen"] is False


def test_the_footer_shows_the_button_from_the_shell():
    src = (CLIENT_SRC / "shell" / "FooterBar.vue").read_text(encoding="utf-8")
    assert "notes.button" in src and "release-notes/seen" in src and "notes.empty" in src
    app_vue = (CLIENT_SRC / "App.vue").read_text(encoding="utf-8")
    assert ':notes="session.shell?.release_notes"' in app_vue
