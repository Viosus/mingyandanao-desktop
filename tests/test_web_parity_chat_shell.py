# -*- coding: utf-8 -*-
"""网页版明言AI 与外壳跟电脑版对齐的几处（2026-11-05 对齐审计）。

钉的是：
- 对话里文件卡片上的「核对项」（电脑版 `ui/widgets/file_drop.py`）：只给那几种（与电脑版 `_CHECK_PICK_FMTS` 同一份）、
  读出来的清单同核对页那一扇（`bll/check/focus`）、读不出照电脑版那两句、按暂存号读也按文件编号读（暂存那一份没了）；
  勾的在登记那一下一起记进这个对话的文件名单（`check`）、之后再改名单跟着改，下一句交给模型的文件里带着它；
- 「核对项」那一扇的名字在 chat/meta 里，与核对页 check/meta 同一份；
- Ctrl+K 空词列全部页面、不查库（电脑版 `quick_switcher._render`）；
- 设置「外观」里的「字体」：选项同电脑版设置页那一份，按人存、只改那一格、认不得的拒。
"""

from __future__ import annotations

import ast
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

HTTPS = "https://testserver"
OWNERS = ("jxqc|czzs", "jxqc|czls")
CSV = "编号,宽,高,数量,配置\nBL-1,1200,800,2,6+12A+6\nBL-2,1500,900,1,6+12A+6\n"


def _app():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czls": testing.FakeUser("pw", name="李四")})
    app, _fake = testing.make_app(fake)
    return app


def _logged_in(app, username="czzs"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, "pw")
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, timeout=30.0):
    deadline = time.time() + timeout
    jobs = app.state.brain.jobs
    while time.time() < deadline:
        for owner in OWNERS:
            job = jobs.get(job_id, owner)
            if job is not None and job.state in ("done", "error", "stopped"):
                return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _upload(client, h, name, text):
    got = client.post("/api/uploads", params={"name": name}, content=text.encode("utf-8"), headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


def _new_session(client, h):
    got = client.post("/api/chat/sessions", json={"mode": "normal"}, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["id"]


@pytest.fixture
def app():
    return _app()


# ================================================================ 文件卡片上的「核对项」

def test_check_pick_formats_and_words_are_the_desktop_ones():
    pytest.importorskip("PySide6")
    from ui.widgets import file_drop
    from web.server.routers import chat as chat_router

    assert tuple(chat_router.CHECK_PICK_FMTS) == tuple(file_drop._CHECK_PICK_FMTS)
    source = Path(file_drop.__file__).read_text(encoding="utf-8")
    assert f'"{chat_router.NOTHING_TO_PICK}"' in source
    assert f'"{chat_router.CATALOG_FAILED}"' in source


def test_meta_carries_the_check_items_names_like_the_check_page(app):
    client, _h = _logged_in(app)
    with client:
        chat_meta = client.get("/api/chat/meta").json()
        check_meta = client.get("/api/check/meta").json()
    assert chat_meta["focus"] == check_meta["focus"]
    from bll.check import focus as fm

    assert chat_meta["focus"]["items_title"] == fm.ITEMS_TITLE and chat_meta["focus"]["picks_all"] == fm.PICKS_ALL


def test_a_sheet_card_reads_its_catalog_and_the_pick_follows_the_file(app, monkeypatch):
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ChatResult

    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        tok = _upload(client, h, "料单.csv", CSV)
        desc = client.post("/api/chat/describe", json={"token": tok}, headers=h).json()
        assert desc["can_check"] is True
        got = client.post("/api/chat/catalog", json={"token": tok}, headers=h)
        assert got.status_code == 200, got.text
        job = _wait_job(app, got.json()["job_id"])
        assert job.state == "done", job.error
        cat = job.result["catalog"]
        assert job.result["said"] == "" and cat["total"] == 2
        assert [r["key"] for r in cat["rows"]] == ["BL-1", "BL-2"]
        # 登记那一下带着勾的
        pick = {"items": ["BL-1"], "aspects": [], "columns": []}
        reg = client.post(f"/api/chat/sessions/{sid}/files", json={"token": tok, "action": "register", "check": pick},
                          headers=h)
        job = _wait_job(app, reg.json()["job_id"])
        assert job.state == "done", job.error
        fid = job.result["file_id"]
        files = client.get(f"/api/chat/sessions/{sid}").json()["files"]
        assert files[0]["file_id"] == fid and files[0]["check"] == {"items": ["BL-1"]}
        # 之后再改：名单跟着改；交给模型的那一份带着它
        put = client.put(f"/api/chat/sessions/{sid}/files/{fid}/check",
                         json={"check": {"items": [], "aspects": [], "columns": ["宽"]}}, headers=h)
        assert put.status_code == 200, put.text
        assert put.json()["files"][0]["check"] == {"columns": ["宽"]}
        seen: list = []

        def fake(messages, **kwargs):
            seen.append(messages)
            return ChatResult(content="好")

        monkeypatch.setattr(cs, "chat", fake)
        turn = client.post(f"/api/chat/sessions/{sid}/turns", json={"text": "核一下"}, headers=h)
        assert _wait_job(app, turn.json()["job_id"]).state == "done"
        prompt = "\n".join(str(m.get("content") or "") for m in seen[0])
        assert "料单.csv" in prompt and "核对时只核《宽》" in prompt
        # 全部勾上 = 不限，那一格拿掉
        clear = client.put(f"/api/chat/sessions/{sid}/files/{fid}/check", json={"check": {}}, headers=h).json()
        assert "check" not in clear["files"][0]
        assert client.put(f"/api/chat/sessions/{sid}/files/99999/check", json={"check": {}}, headers=h).status_code == 404


def test_catalog_by_file_id_when_the_staged_copy_is_gone(app):
    client, h = _logged_in(app)
    with client:
        sid = _new_session(client, h)
        tok = _upload(client, h, "料单.csv", CSV)
        reg = client.post(f"/api/chat/sessions/{sid}/files", json={"token": tok, "action": "register"}, headers=h)
        fid = _wait_job(app, reg.json()["job_id"]).result["file_id"]
        got = client.post("/api/chat/catalog", json={"token": "0" * 24, "file_id": fid}, headers=h)
        assert got.status_code == 200, got.text
        job = _wait_job(app, got.json()["job_id"])
        assert job.state == "done", job.error
        assert job.result["catalog"]["total"] == 2
        other, ho = _logged_in(app, "czls")
        with other:
            assert other.post("/api/chat/catalog", json={"token": tok}, headers=ho).status_code == 400, \
                "别人的暂存号不认"


def test_a_plain_note_has_nothing_to_pick_and_scans_are_not_offered(app):
    client, h = _logged_in(app)
    with client:
        tok = _upload(client, h, "随手记.txt", "随便写的")
        got = client.post("/api/chat/catalog", json={"token": tok}, headers=h).json()
        job = _wait_job(app, got["job_id"])
        assert job.result == {"catalog": None, "said": "这份文件里没读出可以挑的项。"}
        png = client.post("/api/uploads", params={"name": "照片.png"}, content=b"\x89PNG\r\n\x1a\n" + b"0" * 64,
                          headers=h).json()["token"]
        assert client.post("/api/chat/describe", json={"token": png}, headers=h).json()["can_check"] is False
        refused = client.post("/api/chat/catalog", json={"token": png}, headers=h).json()
        assert refused["job_id"] is None and refused["said"] == "这份文件里没读出可以挑的项。"


# ================================================================ Ctrl+K 空词

def test_empty_switcher_lists_every_page_without_touching_the_db(app, monkeypatch):
    from activity.nav_map import SWITCHER_PAGES
    from bll.search import quick
    from bll.store import db

    def boom(*_a, **_k):
        raise AssertionError("空词不查库")

    client, _h = _logged_in(app)
    with client:
        monkeypatch.setattr(db, "connect", boom)
        got = client.get("/api/search", params={"q": ""}).json()
    want = [h.page for h in quick.match_pages("", SWITCHER_PAGES)]
    assert [h["page"] for h in got["hits"]] == want and got["problems"] == []
    assert {h["group"] for h in got["hits"]} == {"页面"}


# ================================================================ 字体

def _desktop_font_families() -> list[tuple[str, str]]:
    """电脑版设置页「字体」那一格的选项（`activity/settings_activity.py` 里那两句 addItem），照源码读，不建 Qt 控件。"""
    tree = ast.parse((ROOT / "activity" / "settings_activity.py").read_text(encoding="utf-8"))
    found: list[tuple[int, list[tuple[str, str]]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "addItem":
            owner = node.func.value
            if isinstance(owner, ast.Attribute) and owner.attr == "_font_box" and len(node.args) == 2 \
                    and all(isinstance(a, ast.Constant) for a in node.args):
                found.append((node.lineno, [(node.args[0].value, node.args[1].value)]))
        if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple):
            calls = [n for n in ast.walk(node) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                     and n.func.attr == "addItem" and isinstance(n.func.value, ast.Attribute)
                     and n.func.value.attr == "_font_box"]
            if calls:
                found.append((node.lineno, [(e.value, e.value) for e in node.iter.elts]))
    # ast.walk 是一层一层走的，不按源码先后：按行号排回下拉里的先后
    return [entry for _line, group in sorted(found, key=lambda x: x[0]) for entry in group]


def test_font_families_are_the_desktop_ones():
    from web.server.routers.account import FONT_FAMILIES

    desktop = _desktop_font_families()
    assert desktop and desktop[0] == ("跟随系统", "")
    assert list(FONT_FAMILIES) == desktop


def test_font_family_is_per_person_validated_and_keeps_the_other_prefs(app):
    from web.server import prefs as prefs_file

    a, ha = _logged_in(app, "czzs")
    b, hb = _logged_in(app, "czls")
    with a, b:
        first = a.get("/api/prefs").json()
        assert first["font_family"] == "" and first["font_families"][0] == {"label": "跟随系统", "value": ""}
        a.put("/api/prefs", json={"theme": "dark"}, headers=ha)
        got = a.put("/api/prefs", json={"font_family": "SimHei"}, headers=ha).json()
        assert (got["font_family"], got["theme"]) == ("SimHei", "dark"), "只改字体那一格，主题照留"
        assert b.get("/api/prefs").json()["font_family"] == "", "张三改的不影响李四"
        bad = a.put("/api/prefs", json={"font_family": "Comic Sans MS"}, headers=ha)
        assert bad.status_code == 400 and "Comic Sans MS" in bad.json()["detail"]
        assert a.get("/api/prefs").json()["font_family"] == "SimHei"
        back = a.put("/api/prefs", json={"font_family": ""}, headers=ha).json()
        assert back["font_family"] == ""
    assert prefs_file is not None
