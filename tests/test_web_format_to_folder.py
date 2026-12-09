# -*- coding: utf-8 -*-
"""网页版整理页「存进文件夹」（2026-11-23，同电脑版 `format_activity._store_all`，判据 `bll/formats/to_folder.py`）。

2026-11-02 中间「放进云文件夹」与 2026-11-17 右栏「存进云文件夹」并成这一颗（用户：「整理功能里面只显示一个“存进文件夹”按钮，
默认存储所有页面上的文件（如果已经转出来了文件就一起存储，没转出来就只存储放进去的文件）」）。钉的是：
- 挑文件夹那一扇只有两种：`mode=existing` 只挑一单、`mode=new` 只交新建那几格（只看收集完全的账号没有新建）；
- `POST format/save_all` 把框里的全部文件加「转出来的文件」里的每一份存进挑的那一单 / 新建的那一单（后台），交回的话里
  没有服务器上的路径；页面上一份文件都没有、没挑文件夹时什么都不做；再存一次不多出一行；
- 「修改」（`products/{id}/edit`）交回库里的编号、没登记过的先登记一行不挂单；之后存进文件夹挂的是同一行，
  **内容以库里那一行为准**（人在 Excel 编辑页改的是它，不拿服务器上转出来时的那一份去换）；
- 「改名」（`products/{id}/rename`）后缀不动、库里登记着的那一行名字跟着换；「从列表里拿掉」只动那张表；
- 新建那一扇预填 = 这一趟要存的那几份转出来的单据上填过的客户与交期。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from tests.test_web_format import _add, _logged_in, _seed_order, _upload, _wait_job, _wait_queue, app  # noqa: E402,F401


def _rows_of(oid: int) -> list[dict]:
    from bll.store import db

    conn = db.connect()
    try:
        return [dict(r) for r in conn.execute(
            "SELECT id, src_path, doc_kind, sha256 FROM files WHERE order_id = ? ORDER BY id", (int(oid),))]
    finally:
        conn.close()


def _files_of(oid: int) -> list[str]:
    return sorted(Path(r["src_path"]).name for r in _rows_of(oid))


def _save_all(app, client, h, **body):
    started = client.post("/api/format/save_all", json=body, headers=h).json()
    assert "job_id" in started, started
    job = _wait_job(app, started["job_id"])
    assert job.state == "done", job.error
    return job.result


def _session(app):
    from web.server import format_work

    return format_work.session_of(app.state.brain, type("U", (), {"key": "jxqc|czzs"})())


def _xlsx(path: Path, rows) -> Path:
    from openpyxl import Workbook

    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    wb.save(str(path))
    return path


def _inject_product(app, client, h, path: Path, *, erp=None, doc_kind="converted"):
    """往这个人眼前那一份里放一份「转出来的文件」（挂一个真的暂存号，改名、拿掉都认得）。"""
    from web.server import format_work

    token = _upload(client, h, path.name, path.read_bytes())
    prod = format_work.Product(id=token, path=str(path), name=path.name, label="Excel", doc_kind=doc_kind,
                               time="2026-11-23 10:00:00", erp=erp)
    sess = _session(app)
    with sess.lock:
        sess.products.append(prod)
    return prod


# ================================================================ 挑文件夹那一扇

def test_the_folder_picker_modes_existing_and_new(app):
    """「存进已有文件夹」那一扇只挑一单、不摆第三颗键；「新建文件夹」不列订单、只交新建那几格。"""
    from bll.widgets import format_text as ft

    oid = _seed_order()
    client, _h = _logged_in(app)
    with client:
        existing = client.get("/api/format/folders", params={"mode": "existing", "current": oid}).json()
        new = client.get("/api/format/folders", params={"mode": "new"}).json()
        plain = client.get("/api/format/folders", params={"what": "导出合同"}).json()
    assert existing["title"] == ft.TO_FOLDER_TITLE and existing["confirm"] == ft.TO_FOLDER_CONFIRM
    assert existing["skip"] == "" and "new" not in existing
    assert [r["id"] for r in existing["rows"]] == [oid] and existing["current"] == oid
    assert new["rows"] == [] and new["new"]["title"] == ft.NEW_FOLDER_TITLE and new["new"]["ok"] == ft.NEW_FOLDER_CREATE
    # 2026-12-08 起登录了公司账号的人多一格「不公开」勾选框（`order_private.py`）
    from bll.widgets import folder_text as _fo

    assert [f["label"] for f in new["new"]["fields"]] == [label for _k, label in ft.NEW_FOLDER_FIELDS] + [_fo.PRIVATE_CHECK]
    assert new["new"]["fields"][-1].get("check") is True
    assert [f["key"] for f in new["new"]["fields"] if f["date"]] == ["order_date", "delivery_date"]
    # 不带 mode 的那一种（首页「导出合同」）照旧
    assert plain["skip"] == ft.FOLDER_SKIP and "new" not in plain


def test_a_confirmed_only_account_gets_no_new_folder(app, monkeypatch):
    from bll.auth import limits

    monkeypatch.setattr(limits, "confirmed_only", lambda *a, **k: True)
    client, _h = _logged_in(app)
    with client:
        meta = client.get("/api/format/meta").json()
        new = client.get("/api/format/folders", params={"mode": "new"}).json()
    assert [m["key"] for m in meta["products_folder_menu"]] == ["order", "existing"], "「存进文件夹」没有「新建文件夹」"
    assert "new" not in new


def test_meta_names_the_single_button_and_the_product_keys(app):
    from bll.widgets import format_text as ft

    client, _h = _logged_in(app)
    with client:
        meta = client.get("/api/format/meta").json()
    names = meta["names"]
    assert names["save_to_folder"] == ft.SAVE_TO_FOLDER == "存进文件夹"
    assert (names["product_edit"], names["product_rename"], names["product_drop"]) == ("修改", "改名", "从列表里拿掉")
    assert "to_folder" not in names and "products_to_folder" not in names and "box_folder_menu" not in meta
    assert [m["key"] for m in meta["products_folder_menu"]] == ["order", "existing", "new"]


# ================================================================ 存进文件夹

def test_the_box_alone_goes_into_a_picked_folder(app, tmp_path):
    """没转出东西：只存框里的。"""
    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        a = f"staged-{_upload(client, h, '下单资料.txt', '需方 冠鲁'.encode('utf-8'))}"
        b = f"staged-{_upload(client, h, '聊天记录.txt', b'7 days')}"
        _add(client, h, app, [a, b])
        out = _save_all(app, client, h, sources=[{"src": a}, {"src": b}], order_id=oid)
    assert out["ok"] and out["order"]["order_id"] == oid and out["products"] == []
    assert _files_of(oid) == ["下单资料.txt", "聊天记录.txt"]
    assert "已处理 2 份文件" in out["said"]
    assert str(tmp_path) not in str(out) and "\\web\\users\\" not in str(out) and "/web/users/" not in str(out)


def test_the_box_goes_into_a_new_folder(app):
    client, h = _logged_in(app)
    with client:
        a = f"staged-{_upload(client, h, '下单资料.txt', '需方 冠鲁'.encode('utf-8'))}"
        _add(client, h, app, [a])
        out = _save_all(app, client, h, sources=[{"src": a}], new_order={
            "customer": "网页新建客户", "order_no": "", "project_name": "五号楼",
            "order_date": "2026-11-02", "delivery_date": ""})
    assert out["ok"] and out["said"].startswith("已新建一单（订单号未提供）。")
    assert _files_of(out["order"]["order_id"]) == ["下单资料.txt"]


def test_nothing_happens_without_files_or_a_folder(app):
    from bll.widgets import format_text as ft

    client, h = _logged_in(app)
    with client:
        empty = client.post("/api/format/save_all", json={"sources": [], "order_id": 1}, headers=h).json()
        a = f"staged-{_upload(client, h, '甲.txt', b'x')}"
        _add(client, h, app, [a])
        nowhere = client.post("/api/format/save_all", json={"sources": [{"src": a}]}, headers=h).json()
    assert empty == {"said": ft.SAVE_NOTHING, "ok": False}
    assert nowhere == {"said": ft.TO_FOLDER_NO_TARGET, "ok": False}


def test_box_files_and_products_are_stored_together_and_not_twice(app, tmp_path):
    """框里的文件和转出来的那一份一起存进挑的那一单（产物按它自己的单据类型登记）；再点一次不多出一行。"""
    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        src = f"staged-{_upload(client, h, '说明.txt', '交期 9 月 30 日'.encode('utf-8'))}"
        _add(client, h, app, [src])
        out = client.post("/api/format/convert", json={"sources": [{"src": src}], "target": "text", "option": ""},
                          headers=h).json()
        q, job = _wait_queue(client, out["queued"])
        assert job["state"] == "done", job
        assert len(q["products"]) == 1 and q["products"][0]["src"].startswith("staged-")
        res = _save_all(app, client, h, sources=[{"src": src}], order_id=oid)
        rows = _rows_of(oid)
        again = _save_all(app, client, h, sources=[{"src": src}], order_id=oid)
    assert res["ok"] and res["order"]["order_id"] == oid
    assert len(rows) == 2 and [r["doc_kind"] for r in rows].count("converted") == 1, "框里那一份 + 转出来的那一份"
    assert "转出来的 1 份已存进" in res["said"]
    # 存进去之后那一份读的是库里那一行（人之后在 Excel 编辑页改的也是它）
    stored = next(r for r in rows if r["doc_kind"] == "converted")
    assert res["products"][0]["src"] == f"lib-{stored['id']}"
    assert again["ok"] and [r["id"] for r in _rows_of(oid)] == [r["id"] for r in rows], "再存一次不多出一行"
    assert "本来就在" in again["said"]
    assert str(tmp_path) not in str(res) and ("web" + chr(92) + "users") not in str(res)


# ================================================================ 修改 / 改名 / 从列表里拿掉

def test_edit_registers_the_product_once_and_saving_keeps_what_was_edited_in_the_library(app, tmp_path):
    from bll.store import db
    from bll.widgets import format_text as ft

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        prod = _inject_product(app, client, h, _xlsx(tmp_path / "261123冠鲁合同.xlsx", [["需方：", "冠鲁"]]))
        got = client.post(f"/api/format/products/{prod.id}/edit", json={}, headers=h).json()
        fid = got["file_id"]
        assert got["products"][0]["src"] == f"lib-{fid}" and got["products"][0]["xlsx"] is True
        twice = client.post(f"/api/format/products/{prod.id}/edit", json={}, headers=h).json()
        assert twice["file_id"] == fid, "再点一次认回同一行，不另登记"
        conn = db.connect()
        try:
            row = conn.execute("SELECT order_id, doc_kind FROM files WHERE id = ?", (fid,)).fetchone()
            assert row["order_id"] is None and row["doc_kind"] == "converted", "登记了、还没挂单"
            # 人在 Excel 编辑页改了、存回了库里那一行：库里的内容指纹换了，服务器上转出来的那一份还是老的
            conn.execute("UPDATE files SET sha256 = 'edited-in-excel-page' WHERE id = ?", (fid,))
            conn.commit()
        finally:
            conn.close()
        out = _save_all(app, client, h, sources=[], order_id=oid)
        txt = _inject_product(app, client, h, _write(tmp_path / "说明.txt", "x"))
        not_excel = client.post(f"/api/format/products/{txt.id}/edit", json={}, headers=h).json()
        missing = client.post("/api/format/products/aaaaaaaaaaaaaaaaaaaaaaaa/edit", json={}, headers=h).json()
    rows = _rows_of(oid)
    assert out["ok"] and [r["id"] for r in rows] == [fid], "挂到这一单上的就是登记的那一行"
    assert rows[0]["sha256"] == "edited-in-excel-page", "内容以库里那一行为准：没被转出来时的老内容换回去"
    assert not_excel == {"said": ft.EDIT_NOT_EXCEL} and missing == {"said": ft.PICK_ONE_PRODUCT}


def _write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def test_rename_keeps_the_suffix_and_renames_the_library_row(app, tmp_path):
    from bll.store import db
    from bll.widgets import format_text as ft

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        prod = _inject_product(app, client, h, _xlsx(tmp_path / "老名字.xlsx", [["a"]]))
        _save_all(app, client, h, sources=[], order_id=oid)
        bad = client.post(f"/api/format/products/{prod.id}/rename", json={"name": "a/b"}, headers=h).json()
        same = client.post(f"/api/format/products/{prod.id}/rename", json={"name": "老名字"}, headers=h).json()
        got = client.post(f"/api/format/products/{prod.id}/rename", json={"name": "261123冠鲁合同"}, headers=h).json()
        again = _save_all(app, client, h, sources=[], order_id=oid)
    assert bad["ok"] is False and same["ok"] is False and same["said"] == ft.RENAME_SAME
    assert got["ok"] and got["said"] == ft.renamed("261123冠鲁合同.xlsx")
    assert got["products"][0]["name"] == "261123冠鲁合同.xlsx", "后缀照旧"
    assert (tmp_path / "261123冠鲁合同.xlsx").is_file() and not (tmp_path / "老名字.xlsx").exists()
    assert _files_of(oid) == ["261123冠鲁合同.xlsx"], "库里登记着的那一行名字当场跟着换"
    assert again["ok"] and len(_rows_of(oid)) == 1, "改过名再存不多出一行"
    assert str(tmp_path) not in str(got)
    conn = db.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 1
    finally:
        conn.close()


def test_dropping_a_product_only_takes_it_off_the_list(app, tmp_path):
    from bll.widgets import format_text as ft

    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        prod = _inject_product(app, client, h, _xlsx(tmp_path / "合同.xlsx", [["a"]]))
        _save_all(app, client, h, sources=[], order_id=oid)
        none = client.post("/api/format/products/drop", json={"ids": []}, headers=h).json()
        got = client.post("/api/format/products/drop", json={"ids": [prod.id]}, headers=h).json()
        left = client.get("/api/format/queue").json()["products"]
    assert none["said"] == ft.PICK_ONE_PRODUCT and len(none["products"]) == 1
    assert got["said"] == ft.product_dropped(["合同.xlsx"]) and got["products"] == [] and left == []
    assert (tmp_path / "合同.xlsx").is_file() and _files_of(oid) == ["合同.xlsx"], "文件与文件夹里那一份都还在"


def test_a_product_stored_elsewhere_is_left_where_it_is(app, tmp_path):
    """早先存进了别的文件夹、之后没改过名的那一份，下一趟不带它。"""
    from bll.store import db

    first = _seed_order()
    conn = db.connect()
    second = int(conn.execute("INSERT INTO orders(order_no, customer, status, project_name) VALUES(?,?,?,?)",
                              ("JX261123002", "另一家", "complete", "另一个项目")).lastrowid)
    conn.commit()
    conn.close()
    client, h = _logged_in(app)
    with client:
        _inject_product(app, client, h, _xlsx(tmp_path / "合同.xlsx", [["a"]]))
        _save_all(app, client, h, sources=[], order_id=first)
        src = f"staged-{_upload(client, h, '说明.txt', b'x')}"
        _add(client, h, app, [src])
        out = _save_all(app, client, h, sources=[{"src": src}], order_id=second)
    assert out["ok"] and _files_of(second) == ["说明.txt"] and _files_of(first) == ["合同.xlsx"]
    assert "没有挪" not in out["said"], "不带它，也就不多一句「没有挪」"


# ================================================================ 新建那一扇的预填

def test_new_folder_prefill_from_what_the_conversion_printed(app, tmp_path):
    """新建那一扇预填（同电脑版 `_prefill_for_page`）：这一趟要存的那几份转出来的单据上填过的客户与交期；
    几份客户说法不一样的那一格空着。"""
    def form(customer, delivery):
        return {"layout": "contract", "data": {"customer": customer, "delivery_date": delivery}, "values": {}}

    client, h = _logged_in(app)
    with client:
        none = client.post("/api/format/folder_prefill", json={}, headers=h).json()
        _inject_product(app, client, h, _xlsx(tmp_path / "合同.xlsx", [["a"]]), erp=form("网页预填客户", "2026 年 09月 30日"))
        one = client.post("/api/format/folder_prefill", json={}, headers=h).json()
        _inject_product(app, client, h, _xlsx(tmp_path / "订单.xlsx", [["b"]]), erp=form("另一家", "2026-09-30"))
        both = client.post("/api/format/folder_prefill", json={}, headers=h).json()
    assert none == {"values": {"customer": "", "delivery_date": ""}}
    assert one == {"values": {"customer": "网页预填客户", "delivery_date": "2026-09-30"}}
    assert both == {"values": {"customer": "", "delivery_date": "2026-09-30"}}


def test_send_to_folder_stores_only_the_named_products(app, tmp_path):
    """「发送到 ▸ 云文件夹」（2026-12-07 第 9 条）：`products` 给了就只存那几份转出来的（框里的照 `sources` 交几份存几份）。"""
    oid = _seed_order()
    client, h = _logged_in(app)
    with client:
        keep = _inject_product(app, client, h, _xlsx(tmp_path / "要存的.xlsx", [["编号", "宽"], ["A", 1]]))
        _inject_product(app, client, h, _xlsx(tmp_path / "不存的.xlsx", [["编号", "宽"], ["B", 2]]))
        out = _save_all(app, client, h, sources=[], order_id=oid, products=[keep.id])
        assert out["ok"], out
        assert _files_of(oid) == ["要存的.xlsx"]
        nothing = client.post("/api/format/save_all", json={"sources": [], "order_id": oid, "products": []},
                              headers=h).json()
    assert nothing.get("ok") is False and "job_id" not in nothing
