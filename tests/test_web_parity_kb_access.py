# -*- coding: utf-8 -*-
"""网页版对齐电脑版（2026-11-05）：知识库四张表的右键、编辑小窗的收件规则 / 报价联动与客户名册、权限管理岗位的「外协人员」。

钉的是服务端那一半（浏览器那一半由 vue-tsc 与字的护栏管）：
- 右键「退回随程序发的 / 连随程序发的一起关」看哪几行：每一行的 `shipped_edit` 是 `maintain.shipped_edit`（电脑版面板同一份判据），
  名字是 `maintain.MENU_*`；「连随程序发的一起关」把 `with_shipped` 交到 `maintain.hide_pages`；
- 右键「从列表中删除」：问电脑版 table_menu 那一句（`delete_rows_question`，label「规则」/「知识页」/「记忆」），问过才删；
  文件里的条目照实说删不了；用户记忆那颗「删除选中」键照旧不问；
- 编辑小窗：「客户」那一格的名册（`customer_overview.customer_choices`，只给公司知识）、报价那一档的阶段；
- 岗位「外协人员」：新建 / 保存时交给 `access_admin.create_role` / `role_changed`，表里那一行带回来；老页面不发它 = 那一格没动。
零联网、零真模型：假账号服务（`web.server.testing`）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"
REVIEWER = ("kb.edit", "rules.edit", "kb.review")
#: 随程序发的一页公司知识（config/prompt_knowledge_cases.md）：它在公司库里的改法就是「随包那一页的改法」
SHIPPED_SLUG = "duplicate-glass-no"


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


@pytest.fixture
def app_users():
    app, fake = testing.make_app()
    fake.users["czrev"] = testing.FakeUser("pw", name="审核人", caps=REVIEWER)
    return app, fake


def _bound(username="czrev", caps=REVIEWER):
    from bll import context
    from bll.auth import service

    ident = service.Identity(username=username, membership="pro", via="cloud", server_id=testing.COMPANY, caps=caps)
    return context.bind(context.RequestContext(identity=ident, session_token="t", gls1="g"))


def _add_page(page) -> None:
    from bll.knowledge import store
    from bll.store import db

    conn = db.connect()
    try:
        with _bound():
            ok, said = store.add_page(conn, page, updated_by="审核人（czrev）")
        assert ok, said
    finally:
        conn.close()


def _wait(app, job_id, owner, timeout=20.0):
    import time

    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app.state.brain.jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            assert job.state == "done", job.error
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _rows(client, tab):
    return client.get("/api/knowledge/pages", params={"tab": tab}).json()


def _row(client, tab, title):
    return next((r for r in _rows(client, tab)["rows"] if r["title"] == title), None)


# ---------------------------------------------------------------- 判据：随包那一页的改法（bll，电脑版同一份）

def test_shipped_edit_and_menu_follow_the_desktop_panel():
    from bll.knowledge import maintain
    from bll.knowledge.model import Page

    slugs = {SHIPPED_SLUG: "重复编号"}
    # 电脑版右键交来的行 dict
    assert maintain.shipped_edit({"id": 3, "slug": SHIPPED_SLUG, "status": "confirmed"}, slugs)
    assert maintain.shipped_edit({"id": 3, "slug": SHIPPED_SLUG, "status": "pending"}, slugs)
    assert not maintain.shipped_edit({"id": None, "slug": SHIPPED_SLUG, "status": "confirmed"}, slugs), "文件里的条目不算"
    assert not maintain.shipped_edit({"id": 3, "slug": SHIPPED_SLUG, "status": "hidden"}, slugs)
    assert not maintain.shipped_edit({"id": 3, "slug": "my-own", "status": "confirmed"}, slugs)
    # 网页版那一边认 Page
    assert maintain.shipped_edit(Page(slug=SHIPPED_SLUG, title="x", body="", status="confirmed", db_id=5), slugs)
    assert not maintain.shipped_edit(Page(slug=SHIPPED_SLUG, title="x", body="", status="confirmed"), slugs)
    # 摆哪几项：有已确认的才摆「退回随程序发的」
    assert maintain.shipped_menu([{"id": 1, "slug": SHIPPED_SLUG, "status": "pending"}], slugs) == [
        (True, maintain.MENU_HIDE_WITH_SHIPPED)]
    assert maintain.shipped_menu([{"id": 1, "slug": SHIPPED_SLUG, "status": "confirmed"}], slugs) == [
        (False, maintain.MENU_BACK_TO_SHIPPED), (True, maintain.MENU_HIDE_WITH_SHIPPED)]
    assert maintain.shipped_menu([{"id": 1, "slug": "x", "status": "confirmed"}], slugs) == []
    assert (maintain.MENU_BACK_TO_SHIPPED, maintain.MENU_HIDE_WITH_SHIPPED) == ("退回随程序发的", "连随程序发的一起关")
    assert maintain.section_menu_name(False) == "放进行业通识" and maintain.section_menu_name(True) == "放回公司知识"


def test_the_desktop_panel_menu_calls_the_same_bll_and_passes_with_shipped(monkeypatch):
    """电脑版右键那两项改调 `maintain.shipped_menu`：名字一字不变，点了各自交对 `with_shipped`（不许被 triggered 的
    checked 参数顶掉）。"""
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QMenu

    from activity.dict_activity import DictActivity
    from bll.knowledge import maintain
    from bll.knowledge.model import Page

    _qt = QApplication.instance() or QApplication([])  # noqa: F841 - 建控件要有它
    _add_page(Page(slug=SHIPPED_SLUG, title="重复编号（本厂改法）", body="本厂写法。", feature="chat", kind="doc",
                   status="confirmed", source="db"))
    page = DictActivity()
    page._exec_dialogs = False                                                   # noqa: SLF001
    panel = page._pages                                                          # noqa: SLF001
    panel.refresh()
    i = next(i for i, p in enumerate(panel.rows) if p.slug == SHIPPED_SLUG and p.db_id is not None)
    seen = []
    monkeypatch.setattr(panel, "hide_selected", lambda *, with_shipped=False: seen.append(with_shipped))
    menu = QMenu()
    try:
        panel._menu_extra(menu, [panel.row_dict(i)])                             # noqa: SLF001
        # 2026-11-08 起公司知识的行右键还摆文件夹与标签那几项（`knowledge_classify_pane.add_row_menu`）：这里只比随包那两项
        shipped = (maintain.MENU_BACK_TO_SHIPPED, maintain.MENU_HIDE_WITH_SHIPPED)
        acts = [a for a in menu.actions() if a.text() in shipped]
        assert [a.text() for a in acts] == list(shipped)
        # 文件夹与标签那几项的名字两边同一份（网页版右键照 `classify_menu` 摆）
        from web.server.routers.knowledge import classify_menu

        names = {a.text() for a in menu.actions() if a.text()}
        web = classify_menu()
        assert {web["to_folder"], web["add_tag"], web["sort"]} <= names, names
        for a in acts:
            a.trigger()
        assert seen == [False, True]
    finally:
        menu.deleteLater()
        page.deleteLater()


# ---------------------------------------------------------------- 列表上那几样

def test_the_pages_list_marks_shipped_edits_and_carries_the_menu_names(app_users):
    from bll.knowledge import maintain
    from bll.knowledge.model import Page

    app, _fake = app_users
    _add_page(Page(slug=SHIPPED_SLUG, title="重复编号（本厂改法）", body="本厂写法。", feature="chat", kind="doc",
                   status="confirmed", source="db"))
    _add_page(Page(slug="own-note", title="本厂自己的一页", body="x", feature="chat", kind="doc",
                   status="confirmed", source="db"))
    rev, _h = _logged_in(app, "czrev")
    with rev:
        pages = _rows(rev, "pages")
        edit = next(r for r in pages["rows"] if r["title"] == "重复编号（本厂改法）")
        own = next(r for r in pages["rows"] if r["title"] == "本厂自己的一页")
        assert edit["shipped_edit"] is True and own["shipped_edit"] is False
        # 「设为内控标准 / 不再当内控标准」两格（2026-11-08）只在公司知识页签
        assert pages["menu"] == {"back_to_shipped": maintain.MENU_BACK_TO_SHIPPED,
                                 "hide_with_shipped": maintain.MENU_HIDE_WITH_SHIPPED,
                                 "section": maintain.MENU_TO_INDUSTRY,
                                 "internal_on": maintain.MENU_TO_INTERNAL,
                                 "internal_off": maintain.MENU_FROM_INTERNAL}
        assert _rows(rev, "industry")["menu"]["section"] == maintain.MENU_TO_COMPANY
        rules = _rows(rev, "skills")
        assert rules["menu"]["section"] == "" and not any(r["shipped_edit"] for r in rules["rows"]), \
            "AI 规矩不摆：程序规则关不掉"


def test_hide_with_shipped_reaches_the_store_only_for_pages(app_users, monkeypatch):
    from bll.knowledge import maintain
    from bll.knowledge.model import Page

    app, _fake = app_users
    _add_page(Page(slug=SHIPPED_SLUG, title="重复编号（本厂改法）", body="本厂写法。", feature="chat", kind="doc",
                   status="confirmed", source="db"))
    seen = []
    monkeypatch.setattr(maintain, "hide_pages", lambda conn, pages, **kw: seen.append(kw["with_shipped"]) or "已关掉。")
    rev, h = _logged_in(app, "czrev")
    with rev:
        row = _row(rev, "pages", "重复编号（本厂改法）")
        got = rev.post("/api/knowledge/hide", json={"tab": "pages", "ids": [row["id"]], "with_shipped": True},
                       headers=h).json()
        assert got["ok"] and seen == [True]
        rev.post("/api/knowledge/hide", json={"tab": "pages", "ids": [row["id"]]}, headers=h)
        assert seen == [True, False], "「退回随程序发的」= 缺省那一种"


# ---------------------------------------------------------------- 右键「从列表中删除」

def test_menu_delete_asks_the_desktop_question_then_deletes(app_users):
    from bll.knowledge.model import Page
    from bll.store.folder_actions import delete_rows_question

    app, _fake = app_users
    _add_page(Page(slug="to-go", title="要删的一页", body="x", feature="chat", kind="doc", status="confirmed", source="db"))
    rev, h = _logged_in(app, "czrev")
    with rev:
        row = _row(rev, "pages", "要删的一页")
        ask = rev.post("/api/knowledge/delete", json={"tab": "pages", "ids": [row["id"]], "menu": True},
                       headers=h).json()
        assert ask == {"ask": delete_rows_question(1, "知识页"), "title": "确认删除", "ok_text": "删除"}
        assert _row(rev, "pages", "要删的一页") is not None, "问过才删"
        done = rev.post("/api/knowledge/delete", json={"tab": "pages", "ids": [row["id"]], "menu": True,
                                                        "confirm": True}, headers=h).json()
        assert done["ok"] and _row(rev, "pages", "要删的一页") is None
        # 文件里的条目（随程序发的）：先问，问过照实说删不了
        shipped = next(r for r in _rows(rev, "pages")["rows"] if r["source"] == "shipped")
        ask = rev.post("/api/knowledge/delete", json={"tab": "pages", "ids": [shipped["id"]], "menu": True},
                       headers=h).json()
        assert ask["ask"] == delete_rows_question(1, "知识页")
        said = rev.post("/api/knowledge/delete", json={"tab": "pages", "ids": [shipped["id"]], "menu": True,
                                                        "confirm": True}, headers=h).json()
        assert not said["ok"] and said["result"].endswith("删不了。")
        # AI 规矩那一页的叫法是「规则」
        started = rev.post("/api/knowledge/save", json={"tab": "skills", "fields": {
            "title": "交货时间写法", "body": "写成几月几日。", "feature": "format"}}, headers=h).json()
        _wait(app, started["job"], "jxqc|czrev")
        rule = _row(rev, "skills", "交货时间写法")
        ask = rev.post("/api/knowledge/delete", json={"tab": "skills", "ids": [rule["id"]], "menu": True},
                       headers=h).json()
        assert ask["ask"] == delete_rows_question(1, "规则")
        done = rev.post("/api/knowledge/delete", json={"tab": "skills", "ids": [rule["id"]], "menu": True,
                                                        "confirm": True}, headers=h).json()
        assert done["ok"] and _row(rev, "skills", "交货时间写法") is None


def test_memory_menu_delete_asks_first_and_rows_carry_the_title():
    from bll.knowledge import memory
    from bll.store import db
    from bll.store.folder_actions import delete_rows_question

    app, _fake = testing.make_app()
    conn = db.connect()
    with _bound("czzs", caps=None):
        ok, said = memory.save(conn, body="称呼我张工", feature="chat")
        assert ok, said
    conn.close()
    client, h = _logged_in(app)
    with client:
        rows = client.get("/api/knowledge/memory").json()["rows"]
        assert len(rows) == 1 and rows[0]["title"], "右键「问 AI」认这一格"
        mid = rows[0]["id"]
        ask = client.post("/api/knowledge/memory/delete", json={"ids": [mid], "menu": True}, headers=h).json()
        assert ask == {"ask": delete_rows_question(1, "记忆")}
        assert len(client.get("/api/knowledge/memory").json()["rows"]) == 1, "问过才删"
        gone = client.post("/api/knowledge/memory/delete", json={"ids": [mid], "menu": True, "confirm": True},
                           headers=h).json()
        assert gone["rows"] == []
        q = client.post("/api/chat/ask-text", json={"kind": "table", "table": "memory",
                                                    "rows": [{"title": rows[0]["title"]}]}, headers=h).json()
        assert q["text"].startswith("关于记忆")


# ---------------------------------------------------------------- 编辑小窗：客户名册、报价那一档

def test_the_editor_gives_the_customer_names_and_the_quote_stage(app_users):
    from bll.knowledge.model import QUOTE_STAGE
    from bll.store import customer_overview, db

    app, _fake = app_users
    conn = db.connect()
    try:
        conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX900001', '甲玻璃厂')")
        conn.commit()
        want = list(customer_overview.customer_choices(conn))
    finally:
        conn.close()
    rev, _h = _logged_in(app, "czrev")
    with rev:
        pages = rev.get("/api/knowledge/editor", params={"tab": "pages"}).json()
        rules = rev.get("/api/knowledge/editor", params={"tab": "skills"}).json()
        industry = rev.get("/api/knowledge/editor", params={"tab": "industry"}).json()
    assert "甲玻璃厂" in pages["customers"] and pages["customers"] == want
    assert rules["customers"] == [] and industry["customers"] == [], "规则与行业通识没有「客户」那一格"
    assert pages["choices"]["quote_stage"] == QUOTE_STAGE and pages["choices"]["quote_feature"] == "quote"
    assert rules["skeleton"], "收件规则的六行骨架：换成收件核对时摆进空正文"


# ---------------------------------------------------------------- 权限管理：岗位「外协人员」

def _admin_app():
    app, fake = testing.make_app()
    fake.users["czadm"] = testing.FakeUser("pw9", membership="admin", name="管理员", caps=None)
    return app, fake


def test_role_outsourcer_goes_to_the_account_service_and_comes_back():
    from bll.auth import access_admin

    app, fake = _admin_app()
    admin, h = _logged_in(app, "czadm", "pw9")
    with admin:
        got = admin.get("/api/access").json()
        assert got["texts"]["role_outsourcer"] == access_admin.ROLE_OUTSOURCER == "外协人员"
        assert all("outsourcer" in r for r in got["roles"])
        made = admin.post("/api/access/roles", json={"name": "外协二组", "keys": ["orders"], "outsourcer": True},
                          headers=h).json()
        assert fake.role_calls[-1][0] == "POST" and fake.role_calls[-1][1]["outsourcer"] is True
        new = next(r for r in made["roles"] if r["name"] == "外协二组")
        assert new["outsourcer"] is True
        # 只改「外协人员」那一格：只发那一格
        off = admin.put(f"/api/access/roles/{new['id']}", json={"name": "外协二组", "keys": ["orders"], "outsourcer": False},
                        headers=h).json()
        assert fake.role_calls[-1] == ("PUT", new["id"], {"outsourcer": False})
        assert next(r for r in off["roles"] if r["id"] == new["id"])["outsourcer"] is False
        # 老页面不发它 = 那一格没动
        calls = len(fake.role_calls)
        same = admin.put(f"/api/access/roles/{new['id']}", json={"name": "外协二组", "keys": ["orders"]}, headers=h).json()
        assert same["role_note"] == access_admin.NO_CHANGE and len(fake.role_calls) == calls
        # 不勾：新建时发 false
        admin.post("/api/access/roles", json={"name": "制图", "keys": ["orders"]}, headers=h)
        assert fake.role_calls[-1][1]["outsourcer"] is False


def test_table_questions_for_roles_and_rules_use_the_desktop_labels(app_users):
    from bll.widgets.chat_text import default_question

    app, _fake = app_users
    client, h = _logged_in(app)
    with client:
        roles = client.post("/api/chat/ask-text", json={"kind": "table", "table": "roles", "rows": [{"name": "销售"}]},
                            headers=h).json()
        norm = client.post("/api/chat/ask-text", json={"kind": "table", "table": "normalize", "rows": [{}, {}]},
                           headers=h).json()
    assert roles["text"] == default_question("岗位", [{"name": "销售"}])
    assert norm["text"] == default_question("归一映射", [{}, {}])
