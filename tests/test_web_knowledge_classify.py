# -*- coding: utf-8 -*-
"""网页版知识库「公司知识」「行业通识」的文件夹、标签、原件与整理分类（2026-11-08，计划第六节）。

判据与写库在 bll（`bll/knowledge/classify.py` / `originals.py` / `sorting.py`，电脑版同一份），这里钉网页那一层：
- `GET knowledge/pages`：每一行带 tags / folder_id / folder / original（看得见的原件才交编号），整份带 tree（数含子文件夹）、
  tags、folders、classify；`node` / `tag` 只给明言AI 与测试；关键词按标签命中的页补查；
- 新 router `knowledge_classify` 每个写接口：岗位 `kb`、看不到这一段 403、外协 403（WRITABLE）、bll 那一道权限；
  删文件夹 / 从所有页去掉一个标签先回问句；
- 拖进来 / 从文件导入带上文件夹（「从文件导入」改成后台任务），导入任务尾巴上补传一轮原件；拖来的库里的文件看不见的 403，
  知识库原件按它自己那一句说；
- `knowledge/original`：暂存号 → 任务挂上原件；编辑小窗交文件夹选项、标签词表、原件那一格；只改分类不退回待确认；
- 还没上云、种子在这台服务器上的原件能预览、能下载（`blobs.materialize`）；别处的照旧取不到；
- 明言AI 跳到知识库带上文件夹，页面读 `route.query.folder` / `keyword`；
- 打开知识库隔 30 分钟才起一件补传任务，`lifespan` 里不跑。
零联网、零真模型：假账号服务（`web.server.testing`），OSS 没配（补传说没上云），整理分类的模型是打桩的。
"""

from __future__ import annotations

import json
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
REVIEWER = ("kb.edit", "rules.edit", "kb.review")
OWNER = "jxqc|czzs"


# ---------------------------------------------------------------- 夹具

@pytest.fixture
def app_users():
    app, fake = testing.make_app()
    fake.users["czrev"] = testing.FakeUser("pw", name="审核人", caps=REVIEWER)
    fake.users["czno"] = testing.FakeUser("pw5", name="没权限", caps=())
    fake.users["kbh"] = testing.FakeUser("pw2", name="看不到知识库", limits=("kb.hidden",))
    fake.users["wx"] = testing.FakeUser("pw4", membership="basic", name="外协王", caps=(),
                                        limits=("files.shared_only",), outsourcer=True)
    return app, fake


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _wait_job(app, job_id, owner=OWNER, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = app.state.brain.jobs.get(job_id, owner)
        if job is not None and job.state in ("done", "error", "stopped"):
            return job
        time.sleep(0.02)
    raise AssertionError("任务没在时限里做完")


def _bound(username="czrev", caps=REVIEWER):
    from bll import context
    from bll.auth import service

    ident = service.Identity(username=username, membership="pro", via="cloud", server_id=testing.COMPANY, caps=caps)
    return context.bind(context.RequestContext(identity=ident, session_token="t", gls1="g"))


def _add_page(title, *, owner="", body="正文一段。", status="confirmed", kind="doc", industry=False,
              username="czrev"):
    from bll.knowledge import store
    from bll.knowledge.model import Page, tag_industry
    from bll.store import db

    page = Page(slug="", title=title, body=body, feature="chat", kind=kind, owner=owner, status=status, source="db")
    if industry:
        page.kind = "reference"
        tag_industry(page)
    conn = db.connect()
    try:
        with _bound(username):
            ok, said = store.add_page(conn, page, updated_by="审核人（czrev）")
        assert ok, said
    finally:
        conn.close()
    return page


def _rows(client, tab="pages", **params):
    got = client.get("/api/knowledge/pages", params={"tab": tab, **params})
    assert got.status_code == 200, got.text
    return got.json()


def _row(client, title, tab="pages"):
    return next((r for r in _rows(client, tab)["rows"] if r["title"] == title), None)


def _post(client, h, url, body):
    got = client.post(url, json=body, headers=h)
    assert got.status_code == 200, (url, got.status_code, got.text)
    return got.json()


def _folder(client, h, name, parent_id=0, tab="pages") -> int:
    got = _post(client, h, "/api/knowledge/folders", {"tab": tab, "name": name, "parent_id": parent_id})
    assert got["ok"], got
    return int(got["id"])


def _upload(client, h, name, data):
    got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


def _kb_original(name: str, data: bytes) -> int:
    """登记一份知识库原件（种子落在这台服务器的数据盘 cache/kb 下、不上传）：回它的编号。"""
    from bll.config import data_root
    from bll.knowledge import originals
    from bll.store import db

    src = data_root() / "incoming" / name
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(data)
    conn = db.connect()
    try:
        with _bound():
            fid, said = originals.register(conn, src, name=name, send=False)
        assert fid is not None, said
        return int(fid)
    finally:
        conn.close()


def _attach(page, fid: int) -> None:
    from bll.knowledge import store
    from bll.store import db

    conn = db.connect()
    try:
        with _bound():
            n, said = store.set_file(conn, [page.db_id], fid, gate=False)
        assert n == 1, said
    finally:
        conn.close()


# ---------------------------------------------------------------- 列表那一份

def test_the_pages_payload_carries_the_tree_tags_folders_and_originals(app_users):
    from bll.knowledge import classify, listing, maintain

    app, _fake = app_users
    furnace = _add_page("钢化炉参数", body="钢化炉长 22000。")
    hollow = _add_page("中空玻璃常识", body="12A 是空气层。")
    _add_page("没放的一页")
    fid = _kb_original("钢化作业指导书.pdf", b"%PDF-1.4 tempered")
    _attach(furnace, fid)
    client, h = _logged_in(app)
    with client:
        craft = _folder(client, h, "工艺")
        temper = _folder(client, h, "钢化", parent_id=craft)
        furnace_id, hollow_id = f"db:{furnace.db_id}", f"db:{hollow.db_id}"
        put = _post(client, h, "/api/knowledge/labels", {"tab": "pages", "ids": [furnace_id], "folder_id": temper,
                                                         "add": ["钢化"]})
        assert put["ok"] and "工艺 / 钢化" in put["result"]
        _post(client, h, "/api/knowledge/labels", {"tab": "pages", "ids": [hollow_id], "add": ["保温"]})
        got = _rows(client)
        by_title = {r["title"]: r for r in got["rows"]}
        mine = [r for r in got["rows"] if r["id"].startswith("db:")]
        # 树：全部 / 未分类 / 工艺（含子文件夹）/ 钢化——数只数交进来的行
        tree = {n["key"]: n for n in got["tree"]}
        assert [n["key"] for n in got["tree"]][:2] == [classify.ALL_KEY, classify.NONE_KEY]
        assert tree[str(craft)]["count"] == 1 and tree[str(temper)]["count"] == 1
        assert tree[str(temper)]["parent"] == str(craft) and tree[str(temper)]["path"] == "工艺 / 钢化"
        assert tree[classify.ALL_KEY]["count"] == len(got["rows"])
        assert tree[classify.NONE_KEY]["count"] == len(got["rows"]) - 1
        assert {(t["tag"], t["count"]) for t in got["tags"]} == {("钢化", 1), ("保温", 1)}
        assert got["folders"] == [{"id": 0, "path": "未分类"}, {"id": craft, "path": "工艺"},
                                  {"id": temper, "path": "工艺 / 钢化"}]
        assert got["classify"] == {"ok": True, "can_edit": True, "can_sort": True, "said": ""}
        assert got["classify_menu"]["to_folder"] == maintain.MENU_TO_FOLDER
        assert got["classify_menu"]["sort"] == maintain.MENU_SORT
        assert set(got["empty_shapes"]) == {"folder", "tag", "both"} and "{folder}" in got["empty_shapes"]["folder"]
        # 每一行：文件夹、标签、标签那一列、原件（看得见才交编号）
        row = by_title["钢化炉参数"]
        assert (row["folder_id"], row["folder"], row["tags"]) == (temper, "工艺 / 钢化", ["钢化"])
        assert row["values"][got["columns"].index(listing.TAGS_COLUMN)] == "钢化"
        assert row["original"]["file_id"] == fid and row["original"]["name"] == "钢化作业指导书.pdf"
        assert row["original"]["preview"] == "pdf" and row["original"]["on_cloud"] is False
        assert by_title["中空玻璃常识"]["original"] is None and by_title["中空玻璃常识"]["folder"] == "未分类"
        assert all(r["labelable"] for r in mine)
        # node / tag（明言AI 与测试那两个参数）：按键、按路径、按标签筛；认不出的路径说一句
        assert [r["title"] for r in _rows(client, node=str(craft))["rows"]] == ["钢化炉参数"]
        assert [r["title"] for r in _rows(client, node="工艺/钢化")["rows"]] == ["钢化炉参数"]
        assert [r["title"] for r in _rows(client, tag="#保温")["rows"]] == ["中空玻璃常识"]
        unfiled = _rows(client, node="none")
        assert "钢化炉参数" not in [r["title"] for r in unfiled["rows"]] and unfiled["node"] == classify.NONE_KEY
        lost = _rows(client, node="包装/木箱")
        assert lost["node"] == classify.ALL_KEY and lost["note"] == "没有「包装/木箱」这个文件夹。"
        empty = _rows(client, node=str(temper), tag="保温")
        assert empty["rows"] == [] and empty["note"] == "「工艺 / 钢化」里没有标签是「保温」的页。"
        # 关键词按标签命中的页补查（标题正文里没有「保温」）
        assert [r["title"] for r in _rows(client, keyword="保温")["rows"]] == ["中空玻璃常识"]


def test_without_the_two_tables_the_tree_is_just_all_and_the_tags_column_is_gone(app_users, monkeypatch):
    from bll.knowledge import classify, listing

    app, _fake = app_users
    _add_page("一页公司知识")
    monkeypatch.setattr(classify, "load", lambda conn: classify.Shelf(ok=False, said=classify.MISSING_SAID,
                                                                       missing=True))
    client, h = _logged_in(app)
    with client:
        got = _rows(client)
        assert listing.TAGS_COLUMN not in got["columns"] and len(got["columns"]) == len(listing.columns(False)) - 1
        assert all(len(r["values"]) == len(got["columns"]) for r in got["rows"])
        assert [n["key"] for n in got["tree"]] == [classify.ALL_KEY] and got["tags"] == [] and got["folders"] == []
        assert got["classify"]["ok"] is False and got["classify"]["can_edit"] is True
        assert classify.MISSING_SAID not in got["note"], "刷新时不说话"
        assert got["classify"]["said"] == classify.MISSING_SAID, "人点新建文件夹 / 整理分类时浏览器照这一句说"
        made = _post(client, h, "/api/knowledge/folders", {"tab": "pages", "name": "工艺"})
        assert made == {"result": classify.MISSING_SAID, "ok": False, "id": None}, "点新建文件夹才说那一句"


def test_when_the_database_is_unreachable_the_classify_sentence_says_so_not_that_the_tables_are_missing(
        app_users, monkeypatch):
    """连不上库：两张分类表根本没读，人点「新建文件夹」「整理分类」时浏览器照 `classify.said` 说——说的是连不上库，
    不是「那两张表还没建」（没读过就不知道表在不在，铁律 6）。"""
    from bll.knowledge import classify
    from bll.store import db
    from bll.store.dbapi import DbUnavailable

    app, _fake = app_users
    client, _h = _logged_in(app)
    with client:
        def down(*_a, **_kw):
            raise DbUnavailable("公司数据库连不上。")

        monkeypatch.setattr(db, "connect", down)
        got = _rows(client)
        assert got["classify"]["ok"] is False
        assert got["classify"]["said"] == "打不开数据库：公司数据库连不上。"
        assert got["classify"]["said"] != classify.MISSING_SAID
        assert got["classify"]["said"] in got["note"]


# ---------------------------------------------------------------- 文件夹

def test_folders_are_made_renamed_and_deleted_with_the_question_first(app_users):
    from bll.knowledge import classify, maintain

    app, _fake = app_users
    page = _add_page("钢化炉参数")
    client, h = _logged_in(app)
    with client:
        craft = _folder(client, h, "工艺")
        temper = _folder(client, h, "钢化", parent_id=craft)
        again = _post(client, h, "/api/knowledge/folders", {"tab": "pages", "name": " 工 艺 "})
        assert again["ok"] is False and again["result"] == "同一层已经有「工艺」。"
        _post(client, h, "/api/knowledge/labels", {"tab": "pages", "ids": [f"db:{page.db_id}"], "folder_id": temper})
        renamed = _post(client, h, "/api/knowledge/folders/rename", {"tab": "pages", "id": craft, "name": "加工"})
        assert renamed == {"result": "已把文件夹「工艺」改名为「加工」。", "ok": True}
        # 浏览器那头空着 / 没改也照样交过来（2026-11-26，原先页上一个字不说）：说一句
        assert _post(client, h, "/api/knowledge/folders", {"tab": "pages", "name": "  "})["result"] == "文件夹名是空的。"
        assert _post(client, h, "/api/knowledge/folders/rename", {"tab": "pages", "id": craft,
                                                                  "name": "加工"})["result"] == "名字没有变。"
        empty_tag = _post(client, h, "/api/knowledge/labels", {"tab": "pages", "ids": [f"db:{page.db_id}"],
                                                               "add": [" "]})
        assert empty_tag == {"result": classify.EMPTY_TAG_SAID, "ok": False}
        ask = _post(client, h, "/api/knowledge/folders/delete", {"tab": "pages", "id": craft})
        # 窗题是动作的名字（同电脑版 `knowledge_classify_pane.delete_folder`：两边同一份名字）
        assert ask == {"ask": maintain.folder_delete_question("加工"), "title": maintain.MENU_DEL_FOLDER, "ok_text": "删除"}
        assert any(n["key"] == str(craft) for n in _rows(client)["tree"]), "问过才删"
        done = _post(client, h, "/api/knowledge/folders/delete", {"tab": "pages", "id": craft, "confirm": True})
        assert done["ok"] and done["result"] == "已删除文件夹「加工」（连同下面 1 个），里面的 1 页挪进了「未分类」。"
        assert [n["key"] for n in _rows(client)["tree"]] == [classify.ALL_KEY, classify.NONE_KEY]
        # 另一棵树上的文件夹、不在的文件夹：认不出（浏览器交来的编号不信）
        other = _folder(client, h, "国标", tab="industry")
        gone = client.post("/api/knowledge/folders/rename", json={"tab": "pages", "id": other, "name": "x"}, headers=h)
        assert gone.status_code == 404 and gone.json()["detail"] == classify.GONE_SAID
        assert client.post("/api/knowledge/folders/delete", json={"tab": "pages", "id": 999999},
                           headers=h).status_code == 404
        assert client.post("/api/knowledge/folders", json={"tab": "skills", "name": "x"}, headers=h).status_code == 400


def test_without_kb_edit_folders_stay_put_and_only_own_pages_take_labels(app_users):
    from bll.knowledge import classify

    app, _fake = app_users
    company = _add_page("公司的页")
    mine = _add_page("我的一页", owner="czno", username="czno")
    theirs = _add_page("别人的笔记", owner="czrev")
    client, h = _logged_in(app)
    with client:
        craft = _folder(client, h, "工艺")
    no, hn = _logged_in(app, "czno", "pw5")
    with no:
        got = _rows(no)
        assert got["classify"]["can_edit"] is False and got["classify"]["can_sort"] is True, "有自己的个人页就能整理"
        by_title = {r["title"]: r for r in got["rows"]}
        assert by_title["我的一页"]["labelable"] is True and by_title["公司的页"]["labelable"] is False
        assert "别人的笔记" not in by_title
        made = _post(no, hn, "/api/knowledge/folders", {"tab": "pages", "name": "包装"})
        assert made["ok"] is False and made["result"] == "没有「维护知识库」权限，没有新建文件夹。"
        refused = _post(no, hn, "/api/knowledge/folders/delete", {"tab": "pages", "id": craft})
        assert "ask" not in refused and refused == {"result": "没有「维护知识库」权限，没有删。", "ok": False}
        denied = _post(no, hn, "/api/knowledge/labels", {"tab": "pages", "ids": [f"db:{company.db_id}"],
                                                         "folder_id": craft})
        assert denied == {"result": "没有「维护知识库」权限，没有改。", "ok": False}
        own = _post(no, hn, "/api/knowledge/labels", {"tab": "pages", "ids": [f"db:{mine.db_id}"], "folder_id": craft,
                                                      "add": ["自己的"]})
        assert own["ok"] and own["result"] == "已把 1 页放进「工艺」。 已给 1 页加上标签「自己的」。"
        stolen = _post(no, hn, "/api/knowledge/labels", {"tab": "pages", "ids": [f"db:{theirs.db_id}"], "add": ["x"]})
        assert stolen == {"result": classify.NOTHING_SAID, "ok": False}, "别人的个人页认不出（不在他的列表里）"


# ---------------------------------------------------------------- 标签

def test_tags_rename_and_drop_from_all_pages_asks_first(app_users):
    from bll.knowledge import maintain

    app, _fake = app_users
    a = _add_page("钢化炉参数")
    b = _add_page("钢化工艺")
    client, h = _logged_in(app)
    with client:
        _post(client, h, "/api/knowledge/labels", {"tab": "pages", "ids": [f"db:{a.db_id}", f"db:{b.db_id}"],
                                                   "add": ["钢化", "炉子"]})
        renamed = _post(client, h, "/api/knowledge/tags/rename", {"tab": "pages", "tag": "炉子", "new": "设备"})
        assert renamed == {"result": "已把 2 页的标签「炉子」改成「设备」。", "ok": True}
        ask = _post(client, h, "/api/knowledge/tags/remove", {"tab": "pages", "tag": "钢化"})
        # 窗题与确认键同电脑版 `knowledge_classify_pane.drop_tag`（「去掉标签」/「去掉」）
        assert ask == {"ask": maintain.tag_drop_question("钢化"), "title": maintain.MENU_REMOVE_TAG, "ok_text": "去掉"}
        assert {t["tag"] for t in _rows(client)["tags"]} == {"钢化", "设备"}, "问过才去掉"
        done = _post(client, h, "/api/knowledge/tags/remove", {"tab": "pages", "tag": "钢化", "confirm": True})
        assert done == {"result": "已从 2 页去掉标签「钢化」。", "ok": True}
        assert [t["tag"] for t in _rows(client)["tags"]] == ["设备"]
        blank = _post(client, h, "/api/knowledge/tags/remove", {"tab": "pages", "tag": " "})
        assert blank == {"result": "没有选中标签。", "ok": False}


# ---------------------------------------------------------------- 闸：外协、看不到知识库

_WRITES = [
    ("/api/knowledge/folders", {"tab": "pages", "name": "工艺"}),
    ("/api/knowledge/folders/rename", {"tab": "pages", "id": 1, "name": "x"}),
    ("/api/knowledge/folders/delete", {"tab": "pages", "id": 1, "confirm": True}),
    ("/api/knowledge/labels", {"tab": "pages", "ids": ["db:1"], "folder_id": 0}),
    ("/api/knowledge/tags/rename", {"tab": "pages", "tag": "a", "new": "b"}),
    ("/api/knowledge/tags/remove", {"tab": "pages", "tag": "a", "confirm": True}),
    ("/api/knowledge/original", {"tab": "pages", "id": "db:1", "token": "0" * 24}),
    ("/api/knowledge/sort/suggest", {"tab": "pages", "ids": []}),
    ("/api/knowledge/sort/apply", {"tab": "pages", "items": [{"id": "db:1", "folder": 0}]}),
]


@pytest.mark.parametrize("url,body", _WRITES)
def test_an_outsourcer_cannot_touch_folders_tags_originals_or_sorting(app_users, url, body):
    from bll.auth import limits

    app, _fake = app_users
    client, h = _logged_in(app, "wx", "pw4")
    with client:
        r = client.post(url, json=body, headers=h)
    assert r.status_code == 403, (url, r.status_code, r.text)
    assert r.json()["detail"] == limits.READ_ONLY_SAID + "。"


@pytest.mark.parametrize("url,body", _WRITES)
def test_an_account_that_cannot_see_the_knowledge_base_gets_403_everywhere(app_users, url, body):
    from bll.auth import limits

    app, _fake = app_users
    client, h = _logged_in(app, "kbh", "pw2")
    with client:
        r = client.post(url, json=body, headers=h)
    assert r.status_code == 403, (url, r.status_code, r.text)
    assert r.json()["detail"] == limits.tab_hidden_said("pages") + "。"


def test_the_kb_feature_gate_covers_the_whole_router(app_users):
    """岗位用不了「知识库」这一页的人：整个 router 403（同 knowledge / knowledge_maintain）。"""
    from bll.auth import features

    app, fake = app_users
    fake.roles[9] = {"name": "只看资源", "features": ["orders"], "builtin": False}
    fake.users["czres"] = testing.FakeUser("pw6", name="只看资源", role=9)
    client, h = _logged_in(app, "czres", "pw6")
    with client:
        r = client.post("/api/knowledge/folders", json={"tab": "pages", "name": "工艺"}, headers=h)
    assert r.status_code == 403 and r.json()["detail"] == features.hidden_said("kb") + "。"


# ---------------------------------------------------------------- 拖进来 / 从文件导入：带上文件夹

def test_dropping_into_a_folder_asks_with_it_and_the_page_lands_there_with_its_original(app_users):
    from bll.knowledge import classify, maintain
    from bll.store import db

    app, _fake = app_users
    client, h = _logged_in(app)
    with client:
        craft = _folder(client, h, "工艺")
        temper = _folder(client, h, "钢化", parent_id=craft)
        ask = _post(client, h, "/api/knowledge/drop/ask", {"tab": "pages", "folder_id": temper,
                                                           "tokens": [{"name": "钢化说明.txt"}]})
        assert ask["body"] == maintain.import_question(["钢化说明.txt"], "公司知识", folder="工艺 / 钢化")[1]
        assert "公司知识「工艺 / 钢化」" in ask["body"]
        plain = _post(client, h, "/api/knowledge/drop/ask", {"tab": "pages", "folder_id": 999999,
                                                             "tokens": [{"name": "a.txt"}]})
        assert plain["body"] == maintain.import_question(["a.txt"], "公司知识")[1], "认不出的文件夹 = 没选"
        token = _upload(client, h, "钢化说明.txt", "钢化玻璃不能再切割。\n钢化之后不能打孔。".encode("utf-8"))
        started = _post(client, h, "/api/knowledge/drop", {"tab": "pages", "folder_id": temper,
                                                           "tokens": [{"token": token, "name": "钢化说明.txt"}]})
        job = _wait_job(app, started["job"])
        assert job.state == "done", job.error
        rows = [r for r in _rows(client)["rows"] if r["id"].startswith("db:")]
        assert rows and all(r["folder_id"] == temper for r in rows), rows
        assert all(r["original"] and r["original"]["name"] == "钢化说明.txt" for r in rows)
    conn = db.connect()
    try:
        shelf = classify.load(conn)
        refs = [ref for ref, lab in shelf.labels.items() if lab.orig_sha256]
        assert len(refs) == len(rows), "原件指纹写进了分类行"
    finally:
        conn.close()


def test_dropping_a_library_file_nobody_may_see_is_refused_with_its_own_reason(app_users):
    """拖来的库里的文件过「看不看得见」那一道：一份没人引用的知识库原件谁都看不见，按它自己那一句说（不说订单文件夹那一句）。"""
    from bll.store.customer_overview import KB_ORIGINAL_HIDDEN_SAID

    app, _fake = app_users
    fid = _kb_original("孤儿原件.pdf", b"%PDF-1.4 orphan")
    client, h = _logged_in(app)
    with client:
        r = client.post("/api/knowledge/drop", json={"tab": "pages", "files": [{"id": fid, "name": "孤儿原件.pdf"}]},
                        headers=h)
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == KB_ORIGINAL_HIDDEN_SAID + "，没有导入。"
    assert not [j for j in app.state.brain.jobs.list(OWNER) if j.kind == "knowledge_drop"]


def test_import_from_file_is_a_job_that_lands_in_the_folder_and_sweeps_originals(app_users, monkeypatch):
    from bll.knowledge import originals
    from bll.knowledge.model import Page
    from bll.knowledge.pagefile import export_text
    from web.server.routers import knowledge as kn

    app, _fake = app_users
    sweeps = []
    monkeypatch.setattr(originals, "upload_missing", lambda conn, **kw: sweeps.append(kw) or (0, 0, ""))
    text = export_text([Page(slug="paint-tip", title="彩釉常识", body="彩釉面朝室内。", feature="chat", kind="doc",
                             status="confirmed", source="db")], who="别家")
    client, h = _logged_in(app)
    with client:
        craft = _folder(client, h, "工艺")
        token = _upload(client, h, "公司知识.erpfkb.md", text.encode("utf-8"))
        started = _post(client, h, "/api/knowledge/import", {"tab": "pages", "tokens": [token], "folder_id": craft,
                                                             "owner": "czrev"})
        assert started["job"] and started["result"]
        job = _wait_job(app, started["job"])
        assert job.state == "done" and job.result["ok"] and "来历" not in job.result["result"]
        row = _row(client, "彩釉常识")
        assert row["folder_id"] == craft
        assert row["fields"]["owner"] == "", "浏览器交来别人的登录名不算：落公司共享"
        assert len(sweeps) == 1, "导入任务尾巴上补传一轮原件"
        assert getattr(app.state, "kb_original_sweep", {}).get("at") is not None, "记下了这一次的时间"
        busy_token = _upload(client, h, "b.erpfkb.md", text.encode("utf-8"))
        assert kn.ORIGINAL_SWEEP_S == 30 * 60
        assert _post(client, h, "/api/knowledge/import", {"tab": "pages", "tokens": [busy_token]})["job"]


# ---------------------------------------------------------------- 原件：补上 / 换一份；编辑小窗

def test_attaching_an_original_from_a_staged_file_and_the_editor_shows_it(app_users):
    from bll.knowledge import originals
    from bll.store import db

    app, _fake = app_users
    page = _add_page("中空玻璃国标摘录", body="### 1 范围\n适用于中空玻璃。", kind="reference")
    shipped = None
    client, h = _logged_in(app)
    with client:
        pid = f"db:{page.db_id}"
        editor = client.get("/api/knowledge/editor", params={"tab": "pages", "edit_id": pid}).json()
        assert editor["original"] is None and editor["original_cell"] == "未提供" and editor["can_attach"] is True
        token = _upload(client, h, "GB-T 11944-2025.pdf", b"%PDF-1.4 hollow glass")
        started = _post(client, h, "/api/knowledge/original", {"tab": "pages", "id": pid, "token": token,
                                                               "name": "GB-T 11944-2025.pdf"})
        job = _wait_job(app, started["job"])
        assert job.state == "done" and job.result["ok"], job.result
        assert job.result["result"].startswith("已给「中空玻璃国标摘录」挂上原件「GB-T 11944-2025.pdf」。")
        editor = client.get("/api/knowledge/editor", params={"tab": "pages", "edit_id": pid}).json()
        first = editor["original"]["file_id"]
        assert editor["original"]["name"] == "GB-T 11944-2025.pdf"
        assert editor["original_cell"].startswith("GB-T 11944-2025.pdf") and editor["original_tip"] == "还没上云"
        # 换一份：另登记一行，旧行不动
        token2 = _upload(client, h, "GB-T 11944-2025（新版）.pdf", b"%PDF-1.4 hollow glass v2")
        job2 = _wait_job(app, _post(client, h, "/api/knowledge/original", {"tab": "pages", "id": pid, "token": token2,
                                                                         "name": "GB-T 11944-2025（新版）.pdf"})["job"])
        assert job2.result["ok"]
        second = client.get("/api/knowledge/editor", params={"tab": "pages", "edit_id": pid}).json()["original"]
        assert second["file_id"] != first and second["name"] == "GB-T 11944-2025（新版）.pdf"
        shipped = next(r for r in _rows(client)["rows"] if r["id"].startswith("shipped:"))
        not_db = _post(client, h, "/api/knowledge/original", {"tab": "pages", "id": shipped["id"], "token": token2})
        assert not_db == {"job": "", "result": originals.NOT_DB_PAGE_SAID, "ok": False}
        assert client.post("/api/knowledge/original", json={"tab": "pages", "id": "db:999999", "token": token2},
                           headers=h).status_code == 404
        # 没有「维护知识库」的人给公司页补原件：bll 那一道拒（任务器要还开着：第二个账号不另进 lifespan）
        no, hn = _logged_in(app, "czno", "pw5")
        token3 = _upload(no, hn, "x.pdf", b"%PDF-1.4 someone else")
        job3 = _wait_job(app, _post(no, hn, "/api/knowledge/original", {"tab": "pages", "id": f"db:{page.db_id}",
                                                                        "token": token3})["job"], owner="jxqc|czno")
        assert job3.result == {"result": "没有「维护知识库」权限，原件没有挂上。", "ok": False}
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) AS n FROM files WHERE id = ?", (first,)).fetchone()["n"] == 1
    finally:
        conn.close()


def test_the_editor_offers_folders_and_tags_and_a_label_only_save_keeps_the_status(app_users):
    app, _fake = app_users
    page = _add_page("钢化常识", body="钢化之后不能切。")
    _add_page("另一页")
    rev, h = _logged_in(app, "czrev")
    with rev:
        craft = _folder(rev, h, "工艺")
        _post(rev, h, "/api/knowledge/labels", {"tab": "pages", "ids": [f"db:{page.db_id}"], "add": ["钢化"]})
        pid = f"db:{page.db_id}"
        editor = rev.get("/api/knowledge/editor", params={"tab": "pages", "edit_id": pid}).json()
        assert editor["classify_ok"] is True and editor["can_label"] is True
        assert editor["folders"] == [{"key": 0, "label": "未分类"}, {"key": craft, "label": "工艺"}]
        assert editor["vocabulary"] == ["钢化"] and editor["tags"] == ["钢化"] and editor["folder_id"] == 0
        blank = rev.get("/api/knowledge/editor", params={"tab": "pages"}).json()
        assert blank["can_label"] is True and blank["original"] is None
        assert rev.get("/api/knowledge/editor", params={"tab": "skills"}).json()["classify_ok"] is False
        row = _row(rev, "钢化常识")
        assert row["status"] == "confirmed"
        fields = row["fields"]
        started = _post(rev, h, "/api/knowledge/save", {"tab": "pages", "edit_id": pid, "fields": fields,
                                                        "folder_id": craft, "tags": ["钢化", "工艺卡"]})
        job = _wait_job(app, started["job"], owner="jxqc|czrev")
        assert job.result["ok"] and job.result["result"] == "已把「钢化常识」放进「工艺」，标签改成「钢化」「工艺卡」。"
        after = _row(rev, "钢化常识")
        assert after["status"] == "confirmed", "只改了分类：不退回待确认"
        assert (after["folder_id"], after["tags"]) == (craft, ["钢化", "工艺卡"])
        same = _wait_job(app, _post(rev, h, "/api/knowledge/save", {"tab": "pages", "edit_id": pid, "fields": fields,
                                                                     "folder_id": craft, "tags": ["钢化", "工艺卡"]})["job"],
                         owner="jxqc|czrev")
        assert same.result["result"] == "没有改动。"
        new = _wait_job(app, _post(rev, h, "/api/knowledge/save", {"tab": "pages", "folder_id": craft, "tags": ["新"],
                                                                    "fields": {"title": "新的一页", "body": "x",
                                                                               "feature": "chat"}})["job"],
                        owner="jxqc|czrev")
        assert new.result["ok"]
        fresh = _row(rev, "新的一页")
        assert (fresh["folder_id"], fresh["tags"]) == (craft, ["新"]), "新的一页一次写好分类"
        too_many = _wait_job(app, _post(rev, h, "/api/knowledge/save", {
            "tab": "pages", "edit_id": pid, "fields": fields, "tags": [f"标签{i}" for i in range(12)]})["job"],
            owner="jxqc|czrev")
        assert too_many.result["ok"] is False and too_many.result["result"] == "一页最多 8 个标签，没有存。"


# ---------------------------------------------------------------- 还没上云的原件：预览、下载

def _pdf_bytes() -> bytes:
    import io

    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(200, 200))
    c.drawString(20, 100, "kb original")
    c.showPage()
    c.save()
    return buf.getvalue()


def test_an_original_not_yet_on_the_cloud_previews_from_its_seed_on_this_server(app_users):
    from bll.store import db
    from web.server.routers.resources import NOT_UPLOADED

    app, _fake = app_users
    data = _pdf_bytes()
    page = _add_page("钢化作业指导书")
    fid = _kb_original("钢化作业指导书.pdf", data)
    _attach(page, fid)
    conn = db.connect()
    try:
        assert not conn.execute("SELECT oss_key FROM files WHERE id = ?", (fid,)).fetchone()["oss_key"]
        # 业务文件没上云：照旧取不到；一行原件的种子不在这台服务器上：照旧取不到
        business = int(conn.execute("INSERT INTO files(sha256, src_path, doc_kind, kind) VALUES(?,?,?,?)",
                                    ("ab" * 32, "D:/别的电脑/合同.pdf", "contract", "pdf")).lastrowid)
        elsewhere = int(conn.execute(
            "INSERT INTO files(sha256, src_path, doc_kind, kind, parse_status) VALUES(?,?,?,?,'registered')",
            ("cd" * 32, "D:/别的电脑/cache/kb/x/原件.pdf", "kb_original", "kb_original")).lastrowid)
        conn.commit()
    finally:
        conn.close()
    other = _add_page("别处的原件")
    _attach(other, elsewhere)
    client, h = _logged_in(app)
    with client:
        got = client.get(f"/api/files/{fid}/content", params={"inline": 1})
        assert got.status_code == 200, got.text
        assert got.content == data and got.headers["content-type"] == "application/pdf"
        pages = client.get(f"/api/files/{fid}/pages")
        assert pages.status_code == 200, pages.text
        assert len(pages.json()["pages"]) == 1
        assert client.get(f"/api/files/{fid}/content").status_code == 200, "下载那一路同样"
        miss = client.get(f"/api/files/{elsewhere}/content")
        assert miss.status_code == 404 and miss.json()["detail"] == NOT_UPLOADED
        assert client.get(f"/api/files/{elsewhere}/pages").status_code == 404
        assert client.get(f"/api/files/{business}/content").status_code == 404


def test_a_hidden_original_is_not_handed_out(app_users):
    from bll.store.customer_overview import KB_ORIGINAL_HIDDEN_SAID

    app, _fake = app_users
    fid = _kb_original("没人引用.pdf", _pdf_bytes())
    client, h = _logged_in(app)
    with client:
        got = client.get(f"/api/files/{fid}/content")
    assert got.status_code == 404 and got.json()["detail"] == KB_ORIGINAL_HIDDEN_SAID + "。"


def _business_file_in_a_collecting_order() -> int:
    """一份挂在「信息收集中」订单上的业务文件（2026-10-13 起从资源页拖来的老页挂着的就是这种）：
    只看收集完全的账号看不见它（`hidden_file_ids`）。"""
    from bll.store import db

    conn = db.connect()
    try:
        oid = int(conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date, status)"
                               " VALUES(?,?,?,?,?)", ("JX260101001", "某客户", "某项目", "2026-01-01",
                                                      "collecting")).lastrowid)
        fid = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind, customer, oss_key)"
                               " VALUES(?,?,?,?,?,?)", (oid, "ef" * 32, "D:/x/合同.pdf", "contract", "某客户",
                                                        "erpf/blobs/ef/" + "ef" * 32 + ".pdf")).lastrowid)
        conn.commit()
        return fid
    finally:
        conn.close()


def test_the_pages_payload_and_the_editor_withhold_an_original_the_viewer_cannot_see(app_users):
    """原件看不见的人：列表那一行、编辑小窗都不交它的编号与名字（「未提供」，悬停空着）——不只取件那一路 404。
    看得见那份业务文件的人照常看到它（同一页、同一个原件，只差看的人）。"""
    app, fake = app_users
    fake.users["czwds"] = testing.FakeUser("pw3", name="只看收集完全", caps=None, limits=("orders.confirmed_only",))
    page = _add_page("老页挂着业务文件")
    fid = _business_file_in_a_collecting_order()
    _attach(page, fid)
    rev, _h = _logged_in(app, "czrev", "pw")
    with rev:
        seen = _row(rev, "老页挂着业务文件")
        assert seen["original"] is not None and seen["original"]["file_id"] == fid
        assert seen["original"]["name"] == "合同.pdf"
        pid = seen["id"]
        ed = rev.get("/api/knowledge/editor", params={"tab": "pages", "edit_id": pid}).json()
        assert ed["original"]["file_id"] == fid and ed["original_cell"].startswith("合同.pdf")
    limited, _hl = _logged_in(app, "czwds", "pw3")
    with limited:
        row = _row(limited, "老页挂着业务文件")
        assert row is not None and row["original"] is None
        assert "合同.pdf" not in json.dumps(row, ensure_ascii=False), "原件的名字一处都不交"
        ed = limited.get("/api/knowledge/editor", params={"tab": "pages", "edit_id": pid}).json()
        assert ed["original"] is None and ed["original_cell"] == "未提供" and ed["original_tip"] == ""
        assert limited.get(f"/api/files/{fid}/content").status_code == 404


# ---------------------------------------------------------------- 整理分类

def _fake_model(monkeypatch, reply: dict):
    from bll.knowledge import sorting

    real = sorting.suggest
    calls: list = []

    class _Result:
        def __init__(self, content):
            self.content, self.stopped, self.truncated = content, False, False

    def fn(messages, **_kw):
        calls.append(messages[0]["content"])
        return _Result(json.dumps(reply, ensure_ascii=False))

    monkeypatch.setattr(sorting, "suggest", lambda conn, pages, **kw: real(conn, pages, chat_fn=fn, **kw))
    return calls


def test_sorting_suggests_in_a_job_and_apply_rechecks_everything(app_users, monkeypatch):
    from bll.knowledge import classify

    app, _fake = app_users
    furnace = _add_page("钢化炉参数")
    pack = _add_page("包装要求")
    filed = _add_page("放好了的")
    calls = _fake_model(monkeypatch, {"items": [{"id": 1, "folder": "工艺", "tags": ["钢化"]},
                                                {"id": 2, "folder": "包装/木箱", "tags": ["包装"]}]})
    client, h = _logged_in(app)
    with client:
        craft = _folder(client, h, "工艺")
        _post(client, h, "/api/knowledge/labels", {"tab": "pages", "ids": [f"db:{filed.db_id}"], "folder_id": craft})
        started = _post(client, h, "/api/knowledge/sort/suggest",
                        {"tab": "pages", "ids": [f"db:{furnace.db_id}", f"db:{pack.db_id}"]})
        job = _wait_job(app, started["job"])
        assert job.state == "done" and job.result["ok"], job.result
        assert calls and "钢化炉参数" in calls[0]
        items = {i["title"]: i for i in job.result["items"]}
        assert items["钢化炉参数"]["folder_id"] == craft and items["钢化炉参数"]["changed"]
        assert items["包装要求"]["new"] and items["包装要求"]["folder_text"] == "包装 / 木箱（新建）"
        keys = [f["key"] for f in job.result["folders"]]
        assert keys == ["id:0", f"id:{craft}", "new:包装 / 木箱"]
        assert job.result["folders"][-1]["label"] == "包装 / 木箱（新建）" and job.result["can_create"] is True
        # 应用：服务端整份重新核——看不见的编号、重复的丢掉；认不得的文件夹样子 400；太多 400
        applied = _post(client, h, "/api/knowledge/sort/apply", {"tab": "pages", "items": [
            {"id": f"db:{furnace.db_id}", "folder": craft, "tags": ["钢化"]},
            {"id": f"db:{pack.db_id}", "folder": "包装 / 木箱（新建）", "tags": ["包装"]},
            {"id": f"db:{pack.db_id}", "folder": 0, "tags": []},
            {"id": "db:999999", "folder": craft, "tags": []}]})
        assert applied == {"result": "已放好 2 页，新建 2 个文件夹。", "ok": True}
        shelf_rows = {r["title"]: r for r in _rows(client)["rows"]}
        assert shelf_rows["包装要求"]["folder"] == "包装 / 木箱" and shelf_rows["钢化炉参数"]["tags"] == ["钢化"]
        bad = client.post("/api/knowledge/sort/apply", json={"tab": "pages", "items": [
            {"id": f"db:{furnace.db_id}", "folder": {"x": 1}}]}, headers=h)
        assert bad.status_code == 400 and bad.json()["detail"] == "认不得这个文件夹。"
        assert client.post("/api/knowledge/sort/apply", json={"tab": "pages", "items": [
            {"id": f"db:{furnace.db_id}", "folder": True}]}, headers=h).status_code == 400
        cap = classify.settings()["sort_max_pages"]
        many = client.post("/api/knowledge/sort/apply", json={"tab": "pages", "items": [
            {"id": f"db:{furnace.db_id}", "folder": 0}] * (cap + 1)}, headers=h)
        assert many.status_code == 400 and many.json()["detail"] == f"一次最多整理 {cap} 页。"
        nobody = _post(client, h, "/api/knowledge/sort/suggest", {"tab": "pages", "ids": ["db:999999"]})
        assert nobody == {"job": "", "ok": False, "result": classify.NOTHING_SAID}


def test_sorting_the_unfiled_tab_scope_and_the_model_not_ready(app_users):
    """没选 = 这一页签「未分类」里的全部；模型没配齐（conftest 钉的是演示模式）照实说没整理成。"""
    app, _fake = app_users
    _add_page("没放的一页")
    client, h = _logged_in(app)
    with client:
        job = _wait_job(app, _post(client, h, "/api/knowledge/sort/suggest", {"tab": "pages"})["job"])
    assert job.state == "done" and job.result == {"ok": False, "result": "没整理成：模型是演示模式。", "stopped": False}


def test_a_running_sort_on_one_tree_does_not_stand_in_for_the_other(app_users, monkeypatch):
    """「行业通识」那一棵树正在整理（比如另一个浏览器标签页里点的），这边「公司知识」点整理分类：另起一件，
    不把那一件交回来（交回来的话审核窗按公司知识开、摆的却是行业通识的建议）。同一棵树上还是只跑一件。"""
    import threading

    from bll.knowledge import sorting
    from web.server.routers import knowledge_classify as kc

    app, _fake = app_users
    _add_page("没放的一页")
    _add_page("国标摘录", industry=True)
    gate = threading.Event()
    real = sorting.suggest

    class _Result:
        def __init__(self, content):
            self.content, self.stopped, self.truncated = content, False, False

    def slow(messages, **_kw):
        gate.wait(10)
        return _Result(json.dumps({"items": []}))

    monkeypatch.setattr(sorting, "suggest", lambda conn, pages, **kw: real(conn, pages, chat_fn=slow, **kw))
    client, h = _logged_in(app)
    with client:
        try:
            industry = _post(client, h, "/api/knowledge/sort/suggest", {"tab": "industry"})["job"]
            pages = _post(client, h, "/api/knowledge/sort/suggest", {"tab": "pages"})["job"]
            assert pages and pages != industry
            again = _post(client, h, "/api/knowledge/sort/suggest", {"tab": "pages"})["job"]
            assert again == pages, "同一棵树上还在跑的那一件照旧交回"
            kinds = {app.state.brain.jobs.get(j, OWNER).kind for j in (industry, pages)}
            assert kinds == {kc.sort_kind("industry"), kc.sort_kind("pages")}
        finally:
            gate.set()
        for job_id in (industry, pages):
            assert _wait_job(app, job_id).state == "done"


# ---------------------------------------------------------------- 明言AI 跳到知识库带上文件夹

def test_chat_navigation_into_the_knowledge_base_carries_the_folder():
    """明言AI 的 `focus_dict` 带文件夹（`ui_actions.resolve` 透传，计划第七节）：网页版原样交给浏览器，知识库那一页读
    `route.query.folder` 与 `keyword`（`load()` 先把树与标签复位，再停到那一格；认不出说一句）。"""
    from web.server import chat as hub

    events: list = []

    class _Job:
        def emit(self, kind, data):
            events.append((kind, data))

        def should_stop(self):
            return False

    relay = hub.Relay(_Job(), hub.UserChat(service=None), 1, built=["dict"])
    relay("ui_action", {"action": "focus_dict", "arguments": {"tab": "pages", "folder": "工艺 / 钢化",
                                                              "keyword": "钢化炉"}})
    nav = [d for kind, d in events if kind == "chat" and d.get("k") == "navigate"]
    assert nav == [{"k": "navigate", "page": "dict",
                    "params": {"focus": "pages", "keyword": "钢化炉", "folder": "工艺 / 钢化"}}]
    src = (ROOT / "web" / "client" / "src" / "pages" / "KnowledgePage.vue").read_text(encoding="utf-8")
    assert "route.query.folder" in src and "route.query.keyword" in src


# ---------------------------------------------------------------- 补传：隔 30 分钟、不在 lifespan 里

def test_opening_the_knowledge_base_sweeps_originals_every_30_minutes_and_never_at_startup(app_users, monkeypatch):
    from bll.knowledge import originals
    from web.server.routers import knowledge as kn

    app, _fake = app_users
    calls: list = []
    monkeypatch.setattr(originals, "upload_missing", lambda conn, **kw: calls.append(kw) or (0, 0, ""))
    page = _add_page("钢化作业指导书")
    _attach(page, _kb_original("钢化作业指导书.pdf", b"%PDF-1.4 unsent"))
    clock = [1000.0]
    monkeypatch.setattr(kn, "_now", lambda: clock[0])
    with TestClient(app, base_url=HTTPS) as client:
        assert calls == [], "lifespan 里不补传"
        resp = testing.login(client)
        assert resp.status_code == 200
        # 补传那一件交给重活那个池（一轮传很多份、每份整份在内存里：别占着轻活线程）
        runner = app.state.brain.jobs
        real_submit = runner.submit
        pools: list = []

        def spy(owner, kind, fn, *, heavy=False):
            pools.append((kind, heavy))
            return real_submit(owner, kind, fn, heavy=heavy)

        monkeypatch.setattr(runner, "submit", spy)

        def sweeps():
            return [j for j in app.state.brain.jobs.list(OWNER) if j.kind == kn.SWEEP_KIND]

        _rows(client, "skills")
        assert sweeps() == [], "AI 规矩那一页签不补传"
        _rows(client)
        (first,) = sweeps()
        assert _wait_job(app, first.id).state == "done" and len(calls) == 1
        _rows(client)
        _rows(client, "industry")
        assert len(sweeps()) == 1, "30 分钟里只补传一回"
        clock[0] += kn.ORIGINAL_SWEEP_S - 1
        _rows(client)
        assert len(sweeps()) == 1
        clock[0] += 2
        _rows(client)
        assert len(sweeps()) == 2
        for job in sweeps():
            _wait_job(app, job.id)
        assert len(calls) == 2
        assert [p for p in pools if p[0] == kn.SWEEP_KIND] == [(kn.SWEEP_KIND, True)] * 2


def test_no_sweep_job_when_every_original_is_already_on_the_cloud(app_users, monkeypatch):
    from bll.knowledge import originals
    from web.server.routers import knowledge as kn

    app, _fake = app_users
    monkeypatch.setattr(originals, "upload_missing", lambda conn, **kw: (0, 0, ""))
    _add_page("一页")
    client, _h = _logged_in(app)
    with client:
        _rows(client)
        assert not [j for j in app.state.brain.jobs.list(OWNER) if j.kind == kn.SWEEP_KIND]
        assert app.state.kb_original_sweep["at"] is not None, "看过了：30 分钟后再看"


# ---------------------------------------------------------------- 浏览器那一侧（源码里钉住接线：前端没有自己的单元测试）

_CLIENT = ROOT / "web" / "client" / "src"


def _src(*parts: str) -> str:
    return (_CLIENT.joinpath(*parts)).read_text(encoding="utf-8")


def _call(src: str, path: str, span: int = 500) -> str:
    """从这条接口那个字串起往后一段（看它交的那一份里带没带某一格）。"""
    at = src.index(path)
    return src[at:at + span]


def test_the_page_filters_in_the_browser_and_carries_the_folder_into_every_import():
    page = _src("pages", "KnowledgePage.vue")
    # 点树上一格、换标签在浏览器里筛：列表请求不带 node / tag（那两个参数只给明言AI 与测试）
    assert "q.set('node'" not in page and "q.set('tag'" not in page
    assert "shownRows" in page and ":rows=\"shownRows\"" in page
    # 拖进来、粘进来（同一个 importDropped）、从文件导入都带上树上选中的那个文件夹；「从文件导入」是任务（postAndWait）
    assert "folder_id" in _call(page, "'knowledge/drop/ask'")
    assert "folder_id" in _call(page, "'knowledge/drop', {")
    assert "postAndWait<{ result: string }>('knowledge/import'" in page and "folder_id" in _call(page, "'knowledge/import'")
    # 文件夹、标签、原件、整理分类各走自己那几条接口
    for path in ("'folders'", "'folders/rename'", "'folders/delete'", "'labels'", "'tags/rename'", "'tags/remove'",
                 "'knowledge/sort/suggest'", "'knowledge/sort/apply'"):
        assert path in page, path
    # 表里的行拖得出去（拖到树上 = 放进文件夹），树、标签下拉、审核窗都摆着
    assert "@dragout=\"onRowDrag\"" in page and "putRefs(" in page
    assert "<FolderTree" in page and "<SortDialog" in page and "zh.name.allTags" in page
    # 整理分类的建议回来时已经换到了别的段：不在这一段上摆审核窗
    started = page.index("async function startSort(")
    body = page[started:page.index("\n}\n", started)]
    awaited = body.index("postAndWait<KbSortResult>('knowledge/sort/suggest'")
    assert body.index("if (current.value !== tab) return", awaited) < body.index("sortDlg.value = {", awaited)


def test_the_tree_is_hand_drawn_and_takes_rows_only_from_its_own_section():
    tree = _src("components", "knowledge", "FolderTree.vue")
    refs = _src("components", "knowledge", "kbRefs.ts")
    assert "<a-tree" not in tree and "a-directory-tree" not in tree, "照 FormulaTree 写，不注册 a-tree"
    assert "refsIn(data, props.section)" in tree, "公司知识的行拖不进行业通识那棵树"
    assert "n.key === ALL" in tree, "「全部」不收东西"
    assert "application/x-brain-kb-refs" in refs and "effectAllowed = 'copy'" in refs


def test_the_editor_saves_folder_and_tags_and_attaches_an_original_through_a_staged_file():
    editor = _src("components", "knowledge", "PageEditor.vue")
    assert 'mode="tags"' in editor and "folder_id: fFolder.value" in editor
    assert "uploadFiles(" in editor and "'knowledge/original'" in editor
    assert "<FilePreview" in editor and "downloadFile(" in editor
    sort = _src("components", "knowledge", "SortDialog.vue")
    assert "emit('apply'" in sort and "zh.name.applySelected" in sort


# ---------------------------------------------------------------- 终审（2026-11-08）

@pytest.mark.parametrize("tab", ["memory", "", "x", "normalize"])
def test_an_unknown_tab_name_never_lists_company_knowledge(app_users, tab):
    """`GET knowledge/pages` 只认公司知识、行业通识、AI 规矩三页：认不得的页签名原先过了两道闸（认不得的名字都当看得见），
    再被当成公司知识整份列出来——看不到公司知识库的账号、岗位用不了「公司知识」的人换个页签名就拿到全部标题与正文。"""
    app, fake = app_users
    _add_page("机密工艺参数", body="只给本厂看的一段。")
    fake.roles[7] = {"name": "只看行业通识", "features": ["kb", "kb.industry", "kb.memory"], "builtin": False}
    fake.users["czind"] = testing.FakeUser("pw7", name="只看行业通识", role=7)
    for user, pw in (("kbh", "pw2"), ("czind", "pw7"), ("czrev", "pw")):
        client, _h = _logged_in(app, user, pw)
        with client:
            got = client.get("/api/knowledge/pages", params={"tab": tab})
        assert got.status_code == 400, (user, tab, got.status_code, got.text)
        assert got.json()["detail"] == "认不得这一页。"
        assert "机密工艺参数" not in got.text


def test_the_web_export_carries_folders_and_tags_and_they_come_back_on_import(app_users):
    """网页「导出给别人」同电脑版：文件头第二行带上文件夹、标签（`pagefile.labels_line`）；删掉页与文件夹再导回来，两样都回来。"""
    from bll.knowledge import classify, store
    from bll.store import db

    app, _fake = app_users
    page = _add_page("钢化工艺", body="钢化之后不能再切。")
    client, h = _logged_in(app, "czrev", "pw")
    owner = "jxqc|czrev"
    with client:
        craft = _folder(client, h, "工艺")
        temper = _folder(client, h, "钢化", parent_id=craft)
        _post(client, h, "/api/knowledge/labels", {"tab": "pages", "ids": [f"db:{page.db_id}"], "folder_id": temper,
                                                  "add": ["钢化"]})
        out = _post(client, h, "/api/knowledge/export", {"tab": "pages", "ids": [f"db:{page.db_id}"]})
        assert out["ok"] and "erpf-knowledge-labels" in out["text"].splitlines()[1], out["text"][:300]
        conn = db.connect()
        try:
            with _bound():
                store.delete_pages(conn, [page.db_id], updated_by="t")
                classify.delete_folder(conn, craft)
        finally:
            conn.close()
        token = _upload(client, h, "公司知识.erpfkb.md", out["text"].encode("utf-8"))
        started = _post(client, h, "/api/knowledge/import", {"tab": "pages", "tokens": [token]})
        job = _wait_job(app, started["job"], owner=owner)
        assert job.state == "done", job.error
        row = _row(client, "钢化工艺")
        assert row["folder"] == "工艺 / 钢化" and row["tags"] == ["钢化"], row


def test_an_industry_only_role_dropping_a_file_that_matches_a_company_page_learns_nothing_about_it(app_users):
    """只用得了「行业通识」的人往行业通识拖一份文件：它的内容指纹 / 来历文件名对得上一页公司知识——原先结果那一句说出
    那一页的标题与编号、还把原件挂到那一页上；现在当没认上，照常导进行业通识，公司那一页一个字不动。"""
    import hashlib

    from bll.knowledge import doc_digest, store
    from bll.knowledge.model import Page
    from bll.store import db

    app, fake = app_users
    fake.roles[7] = {"name": "只看行业通识", "features": ["kb", "kb.industry", "kb.memory"], "builtin": False}
    fake.users["czind"] = testing.FakeUser("pw7", name="只看行业通识", role=7)
    data = "中空玻璃的露点要求。\n露点低于零下四十度。".encode("utf-8")
    fp = hashlib.sha256(data).hexdigest()[:12]
    secret = Page(slug="", title="2026年内部成本价表（机密）", body="不给行业通识的人看。", feature="chat", kind="doc",
                  status="confirmed", source="db", source_ref=doc_digest.source_ref_of("成本价.txt", fp))
    by_name = Page(slug="", title="内部报价口径（机密）", body="也不给看。", feature="chat", kind="doc",
                   status="confirmed", source="db", source_ref="从文件导入：成本价2.txt")
    conn = db.connect()
    try:
        with _bound():
            for p in (secret, by_name):
                ok, said = store.add_page(conn, p, updated_by="t")
                assert ok, said
    finally:
        conn.close()
    client, h = _logged_in(app, "czind", "pw7")
    with client:
        assert client.get("/api/knowledge/pages", params={"tab": "pages"}).status_code == 403
        results = []
        for name in ("成本价.txt", "成本价2.txt"):
            token = _upload(client, h, name, data)
            started = _post(client, h, "/api/knowledge/drop", {"tab": "industry",
                                                               "tokens": [{"token": token, "name": name}]})
            job = _wait_job(app, started["job"], owner="jxqc|czind")
            assert job.state == "done", job.error
            results.append(job.result["result"])
    text = " ".join(results)
    for leaked in ("机密", f"编号 {secret.db_id}", f"编号 {by_name.db_id}"):
        assert leaked not in text, (leaked, text)
    conn = db.connect()
    try:
        rows = {int(r["id"]): r for r in conn.execute(
            "SELECT id, file_id, kind, doc_kind FROM knowledge_pages WHERE id IN (?, ?)",
            (secret.db_id, by_name.db_id)).fetchall()}
        industry = conn.execute("SELECT COUNT(*) AS n FROM knowledge_pages WHERE TRIM(doc_kind) = ?",
                                ("行业通识",)).fetchone()
    finally:
        conn.close()
    assert rows[secret.db_id]["file_id"] is None and rows[by_name.db_id]["file_id"] is None, "公司那几页不挂原件"
    assert int(industry["n"]) >= 1, "照常导进了行业通识"


def test_the_format_box_refuses_a_kb_original_given_by_a_crafted_library_id(app_users):
    """网页整理页「要转的文件」那个框不收知识库原件（界面上本来就拖不进去，按编号硬交的那一种）：「存进本单」会把转出来的
    东西登记成一单的业务文件，看得见那一单的人（看不到公司知识库的也算）就读得到原件的内容（同 `convert_file` 那一道）。"""
    from bll.ai.file_tools import KB_NOT_CONVERTED_SAID

    app, _fake = app_users
    page = _add_page("某工艺资料")
    fid = _kb_original("某工艺资料.pdf", _pdf_bytes())
    _attach(page, fid)
    client, h = _logged_in(app, "czrev", "pw")
    with client:
        assert client.get(f"/api/files/{fid}/content").status_code == 200, "他看得见这份原件"
        got = client.post("/api/format/add", json={"sources": [{"src": f"lib-{fid}"}]}, headers=h)
    assert got.status_code == 400, got.text
    assert got.json()["detail"] == KB_NOT_CONVERTED_SAID
    assert not [j for j in app.state.brain.jobs.list("jxqc|czrev") if j.kind.startswith("format")]
