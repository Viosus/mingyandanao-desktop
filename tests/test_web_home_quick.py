# -*- coding: utf-8 -*-
"""网页版首页「你还可以」那一排（2026-11-01，跟上电脑版 2026-10-26 那一笔）：「管理」窗、卡片右键「不显示「X」」。

钉的是：
- 两张单子怎么合、管理窗交回来的怎么收、右键「不显示」怎么挪、那几个名字与那一句结果全是 `bll/widgets/quick_actions`
  （电脑版首页同一份；电脑版 `activity/home_actions.registry` 转调它，结果逐张相同）；
- 两张单子按人存进这个人的偏好（`<data_root>/web/users/<人>/prefs.json`），没存过照本厂 ui.yaml；
  `/api/shell` 的 `quick_actions` 照这个人的排；两个人互相不影响；
- 名册上没有的 key 浏览器交上来也不收；存外观偏好不会冲掉这两张单子（同一份文件）。
"""

from __future__ import annotations

import json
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


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


@pytest.fixture
def app():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czls": testing.FakeUser("pw", name="李四")})
    got, _fake = testing.make_app(fake)
    return got


def _keys(cards) -> list[str]:
    return [c["key"] for c in cards]


def test_default_is_the_factory_config_and_the_words_are_bll(app):
    from activity.home_actions import catalog, registry
    from activity.ui_actions import KNOWN_PAGES
    from bll.widgets import quick_actions as qa

    client, _h = _logged_in(app)
    with client:
        got = client.get("/api/home/quick").json()
        shell = client.get("/api/shell").json()
    assert _keys(got["cards"]) == [a.key for a in registry(KNOWN_PAGES)] == _keys(shell["quick_actions"])
    assert [(c["key"], c["shown"]) for c in got["catalog"]] == [(a.key, on) for a, on in catalog(KNOWN_PAGES)]
    words = got["words"]
    assert words["manage"] == qa.MANAGE and words["title"] == qa.MANAGE_TITLE == "管理「你还可以」"
    assert words["manage_menu"] == qa.MANAGE_MENU and (words["up"], words["down"]) == (qa.MOVE_UP, qa.MOVE_DOWN)
    assert (words["ok"], words["cancel"]) == (qa.OK, qa.CANCEL) and words["edges"] == qa.EDGE_NAMES
    assert words["hide"].replace("{title}", "导出合同") == qa.hide_label("导出合同") == "不显示「导出合同」"
    assert got["result"] == ""


def test_managing_is_remembered_per_person_and_the_shell_follows(app):
    from bll import config
    from bll.widgets import quick_actions as qa

    client, h = _logged_in(app)
    with client:
        got = client.put("/api/home/quick", json={
            "shown": ["new_quote", "export_contract", "check_files", "new_quote", "nope"],
            "hidden": ["drawing_extract", "add_customer", "new_order_folder", "check_files", "nope"]},
            headers=h).json()
        assert _keys(got["cards"]) == ["new_quote", "export_contract", "check_files"], "去重、名册上没有的不收"
        assert got["result"] == qa.shown_said(3) == "「你还可以」现在摆 3 张。"
        assert _keys(client.get("/api/shell").json()["quick_actions"]) == ["new_quote", "export_contract",
                                                                            "check_files"]
        # 外观偏好存在同一份文件里：存一次主题不会把这两张单子冲掉
        assert client.put("/api/prefs", json={"theme": "dark"}, headers=h).status_code == 200
        assert _keys(client.get("/api/home/quick").json()["cards"]) == ["new_quote", "export_contract",
                                                                         "check_files"]
        me = client.get("/api/me").json()
    users = Path(config.data_root()) / "web" / "users"
    prefs = [json.loads(p.read_text(encoding="utf-8")) for p in users.glob("*/prefs.json")]
    mine = next(p for p in prefs if p.get("quick_actions"))
    assert mine["quick_actions"] == ["new_quote", "export_contract", "check_files"]
    assert set(mine["quick_actions_hidden"]) == {"drawing_extract", "add_customer", "new_order_folder"}
    assert mine["theme"] == "dark" and me["username"] == "czzs"
    other, _h2 = _logged_in(app, "czls")
    with other:
        assert "drawing_extract" in _keys(other.get("/api/home/quick").json()["cards"]), "别人照本厂 ui.yaml"


def test_hiding_one_card_from_its_right_click_menu(app):
    from bll.widgets import quick_actions as qa

    client, h = _logged_in(app)
    with client:
        before = _keys(client.get("/api/home/quick").json()["cards"])
        got = client.post("/api/home/quick/hide", json={"key": before[0]}, headers=h).json()
        assert _keys(got["cards"]) == before[1:]
        assert got["result"] == qa.shown_said(len(before) - 1)
        assert not next(c for c in got["catalog"] if c["key"] == before[0])["shown"]
        # 全关掉了：一张都不摆，名册照样在（「管理」那颗键还能加回来）
        allk = [c["key"] for c in got["catalog"]]
        gone = client.put("/api/home/quick", json={"shown": [], "hidden": allk}, headers=h).json()
        assert gone["cards"] == [] and gone["result"] == qa.shown_said(0) == "「你还可以」一张都不摆了。"
        assert len(gone["catalog"]) == len(allk)
        back = client.put("/api/home/quick", json={"shown": ["add_todo"], "hidden": []}, headers=h).json()
        assert _keys(back["cards"])[0] == "add_todo"


# ---------------------------------------------------------------- 判据本身（电脑版首页同一份）

def test_bll_arrange_tidy_and_hide_one():
    from activity.home_actions import catalog, known_keys, registry
    from bll.widgets import quick_actions as qa

    pages = ("home", "orders", "format", "check", "customers", "pricing", "todos", "dict")
    assert [a.key for a in registry(pages, order=["check_files", "export_contract"], hidden=["drawing_extract"])] == \
        ["check_files", "export_contract", "add_customer", "new_order_folder"]
    assert qa.tidy(["a", "export_contract", "export_contract"], ["export_contract", "check_files", "b"],
                   known_keys()) == (["export_contract"], ["check_files"])
    entries = catalog(pages, order=["export_contract", "check_files"], hidden=[])
    shown, hidden = qa.hide_one(entries, "export_contract")
    assert "export_contract" not in shown and hidden[-1] == "export_contract"
    assert set(shown) | set(hidden) == {a.key for a, _on in entries}
    assert qa.key_list("x", ["y"]) == ["y"] and qa.key_list([" a ", "", None, 3]) == ["a", "3"]
