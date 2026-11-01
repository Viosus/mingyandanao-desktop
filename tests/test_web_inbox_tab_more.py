# -*- coding: utf-8 -*-
"""网页版 AI 收件箱页签补上的三样 + 整理页「转出来的文件」拖得出去（2026-11-01，第 5 / 7 期「没做的」）。

1. 组的收放：电脑版那棵树重摆时按组的名字记收放（`InboxPanel.show_result` 的 `expanded`，键是 `view.group_key`），
   服务端交的每一组 / 小组的 `key`、展开的那一行的 `fold_key` 就是那一个键；网页按它、按人记在浏览器上（`inbox/folds.ts`）。
2. 几列：工艺审核、工厂能不能做、客户标准对国标那几组每一行三格（同电脑版那三列），说明跨三列，客户标准那几行三格各有悬停与右键。
3. 右键「问 AI」：问句由服务端照 `view.ask_about` 拼（电脑版这一页签没有这一项，问句先放在 bll），看不见的那一单 404。
4. 「转出来的文件」拖到明言AI 上：`/api/chat/stage-copy` 另挂一份暂存号（整理页那一份照旧在），拖到桌面靠 DownloadURL。

零联网、零真模型（conftest 的会话级兜底），库与数据盘都在沙箱里（`web/server/testing.make_app`）。
"""

from __future__ import annotations

import shutil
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
CLIENT = ROOT / "web" / "client" / "src"


def _logged_in(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": resp.json()["csrf"]}


def _seed() -> dict:
    """两单：A（标过信息收集完全，一份合同）、B（信息收集中）。"""
    from bll.store import db

    conn = db.connect()
    ids: dict = {}
    for key, no, customer, status in (("A", "JX260910001", "山东冠鲁玻璃", "complete"),
                                      ("B", "JX260805001", "别家", "collecting")):
        ids[key] = int(conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date, status)"
                                    " VALUES(?,?,?,?,?)", (no, customer, "项目" + key, "2026-09-10", status)).lastrowid)
    ids["f"] = int(conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                                (ids["A"], "a" * 64, "C:/资料/合同.xls", "xls", "contract")).lastrowid)
    conn.execute("INSERT INTO contracts(order_id, file_id, customer, order_date, requirements_text) VALUES(?,?,?,?,?)",
                 (ids["A"], ids["f"], "山东冠鲁玻璃有限公司", "2026.9.10", "1、精磨四边\n2、客户自提"))
    conn.commit()
    conn.close()
    return ids


@pytest.fixture
def seeded():
    app, fake = testing.make_app()
    fake.users["czwds"] = testing.FakeUser("pw", limits=("orders.confirmed_only",))
    return app, fake, _seed()


def _full_result(oid: int):
    """这一单当场算出来的那一份，外加工艺审核 / 工厂能不能做 / 客户标准对国标 / 尺寸展开 / 说明各一点（结构照真的那几个类）。"""
    from bll.inbox import actions
    from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, GroupVerdict, Verdict
    from bll.inbox.process_review import Review, RowReview
    from bll.inbox.products import Piece
    from bll.inbox.standards import Diff

    res, _change = actions.evaluate_now(oid)
    assert res is not None
    res.review = Review(rows=[RowReview(no="BL-1", size="2000×1000", name="6钢化+12A+6钢化", qty="2", status=OUTSOURCE,
                                        reasons=["长边超过钢化炉"]),
                              RowReview(no="BL-2", size="900×600", name="6钢化", qty="1", status=OK)],
                        summary="1 片外协、1 片能做", missing=["钢化炉最大长边"], note="")
    res.capability = Verdict(status=CONFIRM, summary="1 种要确认",
                             groups=[GroupVerdict(config="6钢化+12A+6钢化", status=CONFIRM, lines=2, reasons=["要跟车间确认"])])
    res.standards = [Diff(file_id=7, file_name="客户标准.pdf", topic="弓形弯曲度", quote="弓形弯曲度不大于0.1%",
                          verdict="严于国标", cite="GB 15763.2 第 6.3 条", gb_quote="弓形弯曲度不大于0.3%", why="严 0.2%")]
    res.products = [Piece(name="6钢化", no="BL-1", width="1000", height="2000", qty="2", source="料单《a.xls》", file_id=9,
                          quote="BL-1 1000 2000 2", row=True)]
    res.notes = ["这一单的料单是扫描件"]
    return res


# ---------------------------------------------------------------- 1. 收放的键 = 电脑版那棵树记收放的键

def test_fold_keys_are_the_keys_the_desktop_tree_remembers(seeded):
    from bll.inbox import view

    _app, _fake, ids = seeded
    res = _full_result(ids["A"])
    body = view.payload(res)
    by_kind = {g["kind"]: g for g in body["groups"]}
    # 顶上几组：电脑版 `expanded.get("工艺审核" / "工厂能不能做" / "客户标准与国标不同" / 组名 / "说明", …)`
    assert by_kind["review"]["key"] == "工艺审核" and by_kind["capability"]["key"] == "工厂能不能做"
    assert by_kind["standards"]["key"] == "客户标准与国标不同" and by_kind["notes"]["key"] == "说明"
    for g in body["groups"]:
        assert g["key"] == view.group_key(g["title"]), "组的键就是名字去掉条数"
        for s in g["subs"]:
            assert s["key"] == view.group_key(s["title"]), "小组同一套（「外协（1 片）」记成「外协」）"
    assert [s["key"] for s in by_kind["review"]["subs"]] == ["外协", "能做", "知识库里没写的参数"]
    assert [s["open"] for s in by_kind["review"]["subs"]] == [True, False, False], "外协展开、能做收着（电脑版缺省）"
    sizes = next(it for g in body["groups"] for it in g.get("items") or () if it["key"] == "sizes")
    row = next(r for r in res.items if r.spec.key == "sizes")
    # 电脑版 `_product_rows`：it.setExpanded(expanded.get(_group_key(it.text(0)), False))，text(0) = row_label
    assert sizes["fold_key"] == view.group_key(view.row_label(row)) == view.piece_fold_key(row)
    items_groups = [g for g in body["groups"] if g["kind"] == "items"]
    assert all(g["open"] == (not res.folded(g["key"])) for g in items_groups)


def test_the_tab_component_remembers_folds_by_those_keys_per_person():
    tab = (CLIENT / "components" / "inbox" / "InboxTab.vue").read_text(encoding="utf-8")
    folds = (CLIENT / "inbox" / "folds.ts").read_text(encoding="utf-8")
    assert "foldOpen" in tab and "setFold" in tab and "fold_key" in tab
    assert "const closed" not in tab, "不再是组件里一份、换页就没的那一张"
    assert "localStorage" in folds and "session.me" in folds and "username" in folds, "按人记在这台浏览器上"
    assert folds.count("try {") >= 2, "读写都包着：读不出、存不了照缺省"


# ---------------------------------------------------------------- 2. 几列

def test_review_capability_and_standards_rows_come_in_the_desktop_columns(seeded):
    from bll.inbox import view

    app, _fake, ids = seeded
    res = _full_result(ids["A"])
    app.state.brain.inbox.put_result(ids["A"], res)
    client, _h = _logged_in(app)
    with client:
        tab = client.get(f"/api/inbox/{ids['A']}").json()
    assert tab["columns"] == list(view.COLUMNS)
    by_kind = {g["kind"]: g for g in tab["groups"]}
    out = by_kind["review"]["subs"][0]["rows"][0]
    want_cells, want_tip = view.review_cells(res.review.rows[0])
    assert out["cells"] == list(want_cells) and out["tooltip"] == want_tip, "工艺审核：编号 / 尺寸 × 数量与配置 / 理由"
    assert out["cells"][0] == "BL-1" and "× 2" in out["cells"][1] and out["cells"][2] == "长边超过钢化炉"
    cap = by_kind["capability"]["rows"][0]
    assert cap["cells"] == list(view.capability_cells(res.capability.groups[0])[0])
    std = by_kind["standards"]["rows"][0]
    assert std["cells"] == list(view.standard_cells(res.standards[0])[0])
    assert std["tips"] == list(view.standard_tips(res.standards[0])), "三格各自的悬停，同电脑版 _standard_row"
    assert [m["key"] for m in std["menu"]] == ["open"], "有出处文件：右键「打开出处文件」"
    note = by_kind["notes"]["rows"][0]
    assert note["span"] is True and note["cells"][0] == "这一单的料单是扫描件", "说明跨三列（电脑版 setFirstColumnSpanned）"
    sizes = next(it for g in tab["groups"] for it in g.get("items") or () if it["key"] == "sizes")
    assert sizes["pieces"][0]["menu"] == [{"key": "open", "label": "打开出处文件"}]


# ---------------------------------------------------------------- 3. 右键「问 AI」

def test_ask_about_uses_only_what_the_rows_show():
    from bll.inbox import view

    assert view.ask_about([]) == "" and view.ask_about([{"name": "", "cells": ["", ""]}]) == ""
    got = view.ask_about([{"name": "业务员姓名", "value": "未提供"}], order="订单号「JX1」")
    assert got == "订单号「JX1」的AI收件箱里「业务员姓名：未提供」，是什么意思？我该怎么处理？"
    row = view.ask_about([{"cells": ["BL-1", "2000×1000 × 2　6钢化", "长边超过钢化炉"], "where": ["工艺审核", "外协"]}])
    assert row == "AI收件箱里「工艺审核 · 外协」那一组的「BL-1　2000×1000 × 2　6钢化　长边超过钢化炉」，是什么意思？我该怎么处理？"
    long = view.ask_about([{"cells": ["长" * 200]}])
    assert "长" * 80 + "…" in long and "长" * 81 not in long
    many = view.ask_about([{"name": f"项{i}", "value": "x"} for i in range(5)])
    assert many.count("「项") == 3 and "等，" in many


def test_ask_text_for_the_inbox_names_the_order_and_hides_what_you_cannot_see(seeded):
    from bll.inbox import view

    app, _fake, ids = seeded
    client, h = _logged_in(app)
    rows = [{"name": "业务员姓名", "value": "未提供"}]
    with client:
        got = client.post("/api/chat/ask-text", json={"kind": "inbox", "order_id": ids["A"], "rows": rows}, headers=h)
        assert got.status_code == 200, got.text
        assert got.json()["text"] == view.ask_about(rows, order="订单号「JX260910001」")
        empty = client.post("/api/chat/ask-text", json={"kind": "inbox", "order_id": ids["A"], "rows": []}, headers=h)
        assert empty.json() == {"text": ""}
    other, h2 = _logged_in(app, "czwds")
    with other:
        hidden = other.post("/api/chat/ask-text", json={"kind": "inbox", "order_id": ids["B"], "rows": rows}, headers=h2)
        assert hidden.status_code == 404, "只看已确认的账号看不见那一单，同页签"


def test_the_tab_menu_adds_ask_ai_without_clashing_with_still_ask():
    tab = (CLIENT / "components" / "inbox" / "InboxTab.vue").read_text(encoding="utf-8")
    assert "askAi({ kind: 'inbox'" in tab and "isBuilt('chat')" in tab
    assert "const ASK_AI = 'ask-ai'" in tab, "服务端菜单里的 ask 是「这一单还是要问」，「问 AI」另起一个键"


# ---------------------------------------------------------------- 4. 转出来的文件拖出去

def _upload(client, h, name="合同.xlsx", data=b"PK-abc"):
    got = client.post("/api/uploads", params={"name": name}, content=data, headers=h)
    assert got.status_code == 200, got.text
    return got.json()["token"]


def test_stage_copy_hands_the_chat_its_own_copy_of_a_product(seeded):
    from bll.config import data_path

    app, fake, _ids = seeded
    fake.users["czls"] = testing.FakeUser("pw", name="李四")
    client, h = _logged_in(app)
    with client:
        tok = _upload(client, h)
        got = client.post("/api/chat/stage-copy", json={"src": f"staged-{tok}"}, headers=h)
        assert got.status_code == 200, got.text
        body = got.json()
        assert body["name"] == "合同.xlsx" and body["token"] != tok
        assert client.get(f"/api/preview/src/staged-{body['token']}/content").content == b"PK-abc"
        # 对话那边用完（上了云删暂存）删的是新的那一份，整理页那一份照旧在
        for folder in Path(data_path("web", "users")).glob(f"*/staged/{body['token']}"):
            shutil.rmtree(folder)
        assert client.get(f"/api/preview/src/staged-{tok}/content").content == b"PK-abc"
        assert client.post("/api/chat/stage-copy", json={"src": "lib-1"}, headers=h).status_code == 400, \
            "库里的文件走 …/library，不另挂"
        assert client.post("/api/chat/stage-copy", json={"src": "boom"}, headers=h).status_code == 400
    other, h2 = _logged_in(app, "czls")
    with other:
        assert other.post("/api/chat/stage-copy", json={"src": f"staged-{tok}"}, headers=h2).status_code == 400, \
            "只认这个人自己的暂存号"


def test_products_drag_out_as_a_download_and_into_the_chat():
    fmt = (CLIENT / "pages" / "FormatPage.vue").read_text(encoding="utf-8")
    files = (CLIENT / "files.ts").read_text(encoding="utf-8")
    chat = (CLIENT / "chat" / "ChatPanel.vue").read_text(encoding="utf-8")
    state = (CLIENT / "chat" / "chatState.ts").read_text(encoding="utf-8")
    assert "'DownloadURL'" in files and ".replace(/:/g, '_')" in files, "DownloadURL 三段靠冒号分，文件名里的冒号换掉"
    assert "drag-out" in fmt and "setDownloadUrl(ev.dataTransfer, sourceUrl(p.src), p.name)" in fmt
    assert "setData(LIBRARY_MIME" in fmt, "两样一起放：拖到桌面是下载、拖到明言AI 是放进对话"
    assert "stagedRows" in chat and "offerProducts" in chat and "'chat/stage-copy'" in state
