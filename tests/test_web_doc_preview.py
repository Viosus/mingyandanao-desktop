# -*- coding: utf-8 -*-
"""网页版资源页文件夹「文件」页签下面那张合同预览（2026-11-05，跟上电脑版 2026-11-04 那一笔）。

钉的是：拼法、标红、版式名字全是电脑版 `bll/inbox/doc_preview` 那一份（交给浏览器的格子就是它的 `Cell`）；
人填一格存进公司库 `form_drafts(doc-preview)`、再拼一张时那一格就是填的字；交上来的那一格要在这个人最后拼的那一张里真能填，
对不上不存；没有看价权限的人那一张里没有价钱、单价不能填、「存进本单」403；「存进本单」把这个人最后拼的那一张登记进这一单；
拼出来的那一份每人一份（不同的人落不同的目录）；外协人员 403；岗位用不了「合同预览」的人 403。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from tests.test_web_format import _logged_in, _wait_job  # noqa: E402
from web.server import testing  # noqa: E402


@pytest.fixture()
def app():
    fake = testing.FakeGlassAuth(users={"czzs": testing.FakeUser("pw", name="张三"),
                                        "czjc": testing.FakeUser("pw", membership="basic", name="基础")})
    got, _fake = testing.make_app(fake)
    return got


def _seed_order() -> int:
    from bll.store import db

    conn = db.connect()
    oid = conn.execute("INSERT INTO orders(order_no, customer, status, project_name) VALUES(?,?,?,?)",
                       ("JX261105001", "山东冠鲁玻璃", "complete", "冠鲁A地块")).lastrowid
    conn.commit()
    conn.close()
    return int(oid)


def _build(app, client, h, oid, layout="", owner="jxqc|czzs", path="preview", **extra):
    started = client.post(f"/api/resources/folder/{oid}/{path}", json={"layout": layout, **extra}, headers=h)
    assert started.status_code == 200, started.text
    job = _wait_job(app, started.json()["job_id"], owner=owner)
    assert job.state == "done", job.error
    return job.result


def _cells(pv):
    return [c for s in pv["sheets"] for c in s["cells"]]


def _first_blank_key(pv):
    return next(c for c in _cells(pv) if c.get("kind") == "key" and c.get("blank"))


def test_a_preview_is_the_desktop_one_with_blanks_marked(app):
    from bll.inbox import doc_preview as dp

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        pv = _build(app, client, h, oid)
    assert pv["ok"] and pv["layout"] == dp.DEFAULT_LAYOUT
    # 版式名单 = 电脑版挂着订单的那一份（2026-11-22 多一项「外协单」）
    assert [tuple(x) for x in pv["layouts"]] == list(dp.order_layout_titles())
    assert pv["priced"] and pv["save_label"] == dp.SAVE_LABEL
    assert pv["blanks"] > 0 and pv["note"] == dp.blanks_said(pv["blanks"])
    sheet = pv["sheets"][0]
    assert sheet["n_rows"] > 0 and sheet["n_cols"] > 0 and sheet["merges"] and sheet["col_widths"]
    assert all(isinstance(px, int) for _c, px in sheet["col_widths"])
    blank = _first_blank_key(pv)
    assert blank["edit"] == "" and blank["key"] not in ("contract_no", "supplier", "summary")
    # 客户名称填进去了：需方那一格不是空的
    assert any("山东冠鲁玻璃" in c["t"] for c in _cells(pv))


def test_filling_a_cell_saves_it_and_shows_it(app):
    from bll.forms import load_draft
    from bll.inbox import doc_preview as dp
    from bll.store import db

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        pv = _build(app, client, h, oid)
        cell = _first_blank_key(pv)
        target = {k: cell[k] for k in ("kind", "key", "ref", "role")}
        again = _build(app, client, h, oid, path="preview/edit", target=target, text="青岛市城阳区")
    conn = db.connect()
    try:
        saved, _when = load_draft(conn, dp.FORM_KEY, order_id=oid)
    finally:
        conn.close()
    assert saved["keys"][cell["key"]] == "青岛市城阳区"
    filled = next(c for c in _cells(again) if c.get("kind") == "key" and c.get("key") == cell["key"])
    assert not filled["blank"] and filled["edit"] == "青岛市城阳区"


def test_a_target_that_is_not_in_the_last_preview_is_not_saved(app):
    from bll.forms import load_draft
    from bll.inbox import doc_preview as dp
    from bll.store import db

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        _build(app, client, h, oid)
        _build(app, client, h, oid, path="preview/edit",
               target={"kind": "key", "key": "made_up_key", "ref": "", "role": ""}, text="x")
    conn = db.connect()
    try:
        saved, _when = load_draft(conn, dp.FORM_KEY, order_id=oid)
    finally:
        conn.close()
    assert not (saved or {}).get("keys")


def test_a_number_cell_must_be_a_number(app):
    from bll.inbox import doc_preview as dp

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        pv = _build(app, client, h, oid)
        dep = next((c for c in _cells(pv) if c.get("kind") == "field" and c.get("key") == "deposit"), None)
        if dep is None:
            pytest.skip("这一份模板上没有预付定金那一格")
        target = {k: dep[k] for k in ("kind", "key", "ref", "role")}
        got = _build(app, client, h, oid, path="preview/edit", target=target, text="三千")
    assert got["result"] == dp.NOT_A_NUMBER.format(text="三千")


def test_without_price_permission_there_is_no_price_and_no_save(app):
    oid = _seed_order()
    client, h = _logged_in(app, username="czjc")
    with client:
        pv = _build(app, client, h, oid, owner="jxqc|czjc")
        save = client.post(f"/api/resources/folder/{oid}/preview/save", json={"layout": ""}, headers=h)
    assert pv["ok"] and not pv["priced"]
    assert not any(c.get("role") == "unit_price" for c in _cells(pv))
    assert save.status_code == 403


def test_save_puts_this_users_preview_into_the_order(app):
    from bll.store import db

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        none = client.post(f"/api/resources/folder/{oid}/preview/save", json={"layout": "order"}, headers=h).json()
        _build(app, client, h, oid)
        started = client.post(f"/api/resources/folder/{oid}/preview/save", json={"layout": ""}, headers=h).json()
        job = _wait_job(app, started["job_id"])
        assert job.state == "done", job.error
    from bll.inbox import doc_preview as dp

    assert none == {"said": dp.NOTHING_TO_SAVE, "ok": False}
    assert job.result["ok"] and job.result["said"].startswith("已存进本单")
    conn = db.connect()
    try:
        rows = conn.execute("SELECT src_path, doc_kind FROM files WHERE order_id = ?", (oid,)).fetchall()
    finally:
        conn.close()
    assert [r["doc_kind"] for r in rows] == ["converted"]
    assert Path(rows[0]["src_path"]).name.startswith("JX261105001_")


def test_each_user_gets_their_own_preview_folder(app):
    from bll import context
    from bll.inbox import doc_preview as dp

    a = context.RequestContext(identity=type("I", (), {"username": "czzs", "server_id": "jxqc"})())
    b = context.RequestContext(identity=type("I", (), {"username": "czjc", "server_id": "jxqc"})())
    with context.bind(a):
        pa = dp.preview_dir(7)
    with context.bind(b):
        pb = dp.preview_dir(7)
    plain = dp.preview_dir(7)
    assert pa != pb and pa.parent.parent == pb.parent.parent and pa.parent.parent.name == "web"
    assert "web" not in plain.parts and plain.name == "7"


def test_outsourcers_and_roles_without_the_feature_get_403(app, monkeypatch):
    from bll.auth import limits
    from web.server import features as fx

    oid = _seed_order()
    client, h = _logged_in(app)
    real = fx.allowed
    with client:
        monkeypatch.setattr(fx, "allowed", lambda key, ident=None: key != "orders.preview" and real(key, ident))
        no_role = client.post(f"/api/resources/folder/{oid}/preview", json={}, headers=h)
        monkeypatch.setattr(fx, "allowed", real)
        monkeypatch.setattr(limits, "is_outsourcer", lambda ident=None: True)
        outsourcer = client.post(f"/api/resources/folder/{oid}/preview", json={}, headers=h)
        hidden = client.get("/api/shell").json()["hidden"]
    assert no_role.status_code == 403 and outsourcer.status_code == 403
    assert outsourcer.json()["detail"] == limits.READ_ONLY_SAID + "。"
    assert "orders.preview" in hidden


def test_ask_ai_on_preview_rows_says_how_many(app):
    client, h = _logged_in(app)
    with client:
        got = client.post("/api/chat/ask-text", json={"kind": "doc_preview", "rows": [{"index": 3}, {"index": 4}]},
                          headers=h).json()
    assert got["text"] == "选中的这 2 条合同预览，帮我看看有没有问题？"


def test_the_outsource_sheet_comes_from_the_same_engine(app, monkeypatch):
    """外协单（2026-11-22）：版式键照认；没有逐片的工艺审核结论时照实说一句；它上面填的字存进它自己那一行。"""
    from types import SimpleNamespace

    from bll.forms import load_draft
    from bll.inbox import doc_preview as dp, outsource_doc as od
    from bll.inbox.capability import OUTSOURCE
    from bll.inbox.process_review import Review, RowReview
    from bll.store import db
    from web.server.routers import doc_preview as router

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        none = _build(app, client, h, oid, layout="outsource")
        assert not none["ok"] and none["layout"] == "outsource" and none["said"] == od.NO_ROWS
        assert ["outsource", "外协单"] in none["layouts"]
        assert none["outsource"]["rows"] == [] and none["adjust_label"] == od.ADJUST_LABEL
        row = RowReview(no="W-1", size="1000 × 2000", name="10mm超白弯钢化", qty="2", status=OUTSOURCE,
                        glass_no="W-1", width="1000", height="2000")
        res = SimpleNamespace(items=[], products=[], review=Review(rows=[row]))
        monkeypatch.setattr(router, "_inbox_result", lambda request, order_id, conn: res)
        pv = _build(app, client, h, oid, layout="outsource")
        assert pv["ok"] and any("W-1" in c["t"] for c in _cells(pv))
        assert ["outsource", "外协单（1 片）"] in pv["layouts"]
        cell = next(c for c in _cells(pv) if c.get("key") == "outsourcer")
        target = {k: cell[k] for k in ("kind", "key", "ref", "role")}
        again = _build(app, client, h, oid, layout="outsource", path="preview/edit", target=target, text="某某玻璃")
    assert any("外协厂家：某某玻璃" in c["t"] for c in _cells(again))
    conn = db.connect()
    try:
        own, _when = load_draft(conn, od.FORM_KEY, order_id=oid)
        shared, _when = load_draft(conn, dp.FORM_KEY, order_id=oid)
    finally:
        conn.close()
    assert own["keys"]["outsourcer"] == "某某玻璃" and not (shared or {}).get("keys")


def test_the_outsource_sheet_is_confirmed_before_it_is_saved(app, monkeypatch):
    """外协单能手工挑、先确认（2026-11-23）：拼出来的那一份带着确认窗要摆的；还没确认过「存进本单」先回 ask；
    确认窗交回来的只认这个人最后拼的那一张里有的行；确认了才存得进去，存的是人勾的那几片。"""
    from types import SimpleNamespace

    from bll.inbox import outsource_doc as od
    from bll.inbox.capability import OK, OUTSOURCE
    from bll.inbox.process_review import Review, RowReview
    from bll.store import db
    from web.server.routers import doc_preview as router

    oid = _seed_order()
    rows = [RowReview(no="W-1", size="", name="10mm超白弯钢化", qty="2", status=OUTSOURCE, glass_no="W-1",
                      width="1000", height="2000"),
            RowReview(no="W-2", size="", name="10mm超白钢化", qty="1", status=OK, glass_no="W-2",
                      width="800", height="900")]
    res = SimpleNamespace(items=[], products=[], review=Review(rows=rows))
    monkeypatch.setattr(router, "_inbox_result", lambda request, order_id, conn: res)
    client, h = _logged_in(app)
    with client:
        # 还没拼过外协单就交确认：什么都不存，照拼一张
        early = _build(app, client, h, oid, path="preview/outsource", picked=["r:W-2#0"], defaults=[])
        assert early["unconfirmed"] and [r["key"] for r in early["outsource"]["rows"] if r["picked"]] == ["r:W-1#0"]
        pv = _build(app, client, h, oid, layout="outsource")
        choice = pv["outsource"]
        assert pv["ok"] and pv["unconfirmed"] and pv["note"].endswith(od.UNCONFIRMED)
        assert choice["title"] == od.CONFIRM_TITLE and choice["labels"]["outsourcer"] == "外协厂家"
        assert [(r["key"], r["default"], r["picked"]) for r in choice["rows"]] == [
            ("r:W-1#0", True, True), ("r:W-2#0", False, False)]
        # 还没确认过：存进本单先问
        asked = client.post(f"/api/resources/folder/{oid}/preview/save", json={"layout": "outsource"}, headers=h).json()
        assert asked == {"said": "", "ok": False, "ask": "outsource"}
        # 人勾上 W-2、去掉 W-1，补外协厂家与价；不在那一张里的行键与产品不收
        done = _build(app, client, h, oid, path="preview/outsource",
                      picked=["r:W-2#0", "r:别人的#0"], defaults=["r:W-1#0"],
                      head={"outsourcer": "某某玻璃科技有限公司"},
                      prices={"10mm超白钢化": "150", "不在这一单里的产品": "1"})
        assert done["ok"] and not done["unconfirmed"] and od.UNCONFIRMED not in done["note"]
        text = "\n".join(c["t"] for c in _cells(done))
        assert "W-2" in text and "W-1" not in text and "外协厂家：某某玻璃科技有限公司" in text and "150.00" in text
        started = client.post(f"/api/resources/folder/{oid}/preview/save", json={"layout": "outsource"}, headers=h).json()
        job = _wait_job(app, started["job_id"])
        assert job.state == "done" and job.result["ok"], job.error
    conn = db.connect()
    try:
        from bll.inbox import doc_preview as dp

        stored = dp.load_edits(conn, oid, form_key=od.FORM_KEY)
        # 2026-12-07 起外协单存进这一单的「外协」页签（单据类型外协资料），不再登记成转格式产物
        files = conn.execute("SELECT src_path FROM files WHERE order_id = ? AND doc_kind = 'outsource_file'",
                             (oid,)).fetchall()
    finally:
        conn.close()
    assert stored["picks"] == {"on": ["r:W-2#0"], "off": ["r:W-1#0"]} and stored["prices"] == {"10mm超白钢化": "150"}
    assert len(files) == 1 and "某某玻璃科技有限公司外协单" in Path(files[0]["src_path"]).name


# ================================================================ 已存的单据摆进预览（2026-11-23，同电脑版 `bll/inbox/stored_docs`）

def _store_xlsx(tmp_path, oid: int, name: str, rows) -> int:
    from openpyxl import Workbook

    from bll.store import db, stores

    from bll.exports import export_root

    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    # 落导出目录（整理页、预览「存进本单」存出来的就在那儿）：网页服务端只认数据盘里程序自己放文件的那几处
    folder = Path(export_root())
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    wb.save(str(path))
    conn = db.connect()
    try:
        fid = stores.register_export(conn, str(path), order_id=oid, doc_kind="converted")
    finally:
        conn.close()
    assert fid is not None
    return int(fid)


def test_a_stored_document_leads_the_layout_list_and_shows_first(app, tmp_path):
    """文件夹里有已存的 Excel 单据：版式下拉最前面多一项「已存：文件名」；人还没挑过版式（`auto`）就先摆它——摆的是
    存着的文件本身（只读、没有能填的格子），那颗键叫「修改」、带着库里的编号；人挑了别的版式照人的。"""
    from bll.inbox import doc_preview as dp
    from bll.inbox import stored_docs as sd

    oid = _seed_order()
    fid = _store_xlsx(tmp_path, oid, "261123冠鲁合同.xlsx", [["需方：", "人改过的甲公司"], ["C001", 1200]])
    client, h = _logged_in(app)
    with client:
        auto = _build(app, client, h, oid, auto=True)
        picked = _build(app, client, h, oid, layout=dp.DEFAULT_LAYOUT)
        asked = _build(app, client, h, oid, layout=f"file:{fid}")
        saved = client.post(f"/api/resources/folder/{oid}/preview/save", json={"layout": f"file:{fid}"}, headers=h).json()
        edited = _build(app, client, h, oid, layout=f"file:{fid}", path="preview/edit",
                        target={"kind": "key", "key": "customer", "ref": "", "role": ""}, text="不该写进去")
    key = f"file:{fid}"
    assert auto["ok"] and auto["layout"] == key and auto["stored"] is True and auto["file_id"] == fid
    assert auto["edit_label"] == sd.EDIT_LABEL == "修改"
    assert [tuple(x) for x in auto["layouts"]] == [(key, "已存：261123冠鲁合同.xlsx"), *dp.order_layout_titles()]
    assert any("人改过的甲公司" in c["t"] for c in _cells(auto)), "摆的就是存着的那份文件"
    assert not any(c.get("kind") for c in _cells(auto)), "只读：没有能填的格子"
    # 人自己挑了合同：照人的（不带 auto），下拉里那一项照样在
    assert picked["layout"] == dp.DEFAULT_LAYOUT and not picked.get("stored") and picked["layouts"][0][0] == key
    assert asked["layout"] == key
    # 它已经在文件夹里：没有「存进本单」（别照缺省那一种另存一份）；它也不收填的字
    assert saved == {"said": dp.NOTHING_TO_SAVE, "ok": False}
    assert edited["layout"] == key and not any("不该写进去" in c["t"] for c in _cells(edited))


def test_a_stored_document_that_is_gone_falls_back_and_basic_accounts_do_not_see_it(app, tmp_path):
    from bll.inbox import doc_preview as dp
    from bll.store import db

    oid = _seed_order()
    fid = _store_xlsx(tmp_path, oid, "合同.xlsx", [["a", "b"]])
    client, h = _logged_in(app)
    with client:
        basic, hb = _logged_in(app, "czjc")
        hidden = _build(app, basic, hb, oid, auto=True, owner="jxqc|czjc")
        conn = db.connect()
        try:
            conn.execute("DELETE FROM files WHERE id = ?", (fid,))
            conn.commit()
        finally:
            conn.close()
        gone = _build(app, client, h, oid, layout=f"file:{fid}")
    # 没有看价权限的账号不摆（存着的单据带着价钱）
    assert hidden["layout"] == dp.DEFAULT_LAYOUT and not any(str(k).startswith("file:") for k, _t in hidden["layouts"])
    # 那一份不在了：退回缺省那一种
    assert gone["layout"] == dp.DEFAULT_LAYOUT and not any(str(k).startswith("file:") for k, _t in gone["layouts"])


def test_the_auto_quote_option_round_trips_like_on_the_desktop(app):
    """「自动报价」（2026-11-24，同电脑版）：拼出来的那一份带着摆不摆、勾没勾、名字；勾上交 `preview/edit`（那一格不是表上的
    格子、照样认），存进这一单那一行，下一张就勾着。基础账号看不到价：不摆。"""
    from bll.inbox import doc_preview as dp
    from bll.store import db

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        pv = _build(app, client, h, oid)
        assert pv["auto_quote_usable"] and not pv["auto_quote"] and pv["auto_quote_label"] == dp.AUTO_QUOTE_LABEL
        again = _build(app, client, h, oid, path="preview/edit",
                       target={"kind": "option", "key": dp.AUTO_QUOTE_KEY, "ref": "", "role": ""}, text="1")
        assert again["auto_quote"] is True
        out = _build(app, client, h, oid, layout=dp.OUTSOURCE)
        assert not out.get("auto_quote_usable"), "外协单那一张是进价，不摆"
    conn = db.connect()
    try:
        assert dp.auto_quote_on(dp.load_edits(conn, oid))
    finally:
        conn.close()


def test_a_basic_account_sees_no_auto_quote_box(app):
    oid = _seed_order()
    client, h = _logged_in(app, username="czjc")
    with client:
        seen = _build(app, client, h, oid, owner="jxqc|czjc")
    assert seen["ok"] and not seen.get("auto_quote_usable")
