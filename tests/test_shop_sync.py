# -*- coding: utf-8 -*-
"""车间草稿本：同步与发布管线（`bll/shop/sync.py`，2026-12-02）。

来源这里用一个最小的假件（把 `sources.from_erp` 换掉，交回点名的那几张 `ShopTask`）——ERP 字段怎么归一另有
`tests/test_shop_sources.py`；排版用真的 `sheet_page`（要这台电脑上有中文字体，没有就整份跳过），
图纸索引与出图纸页打桩（真读图在 `tests/test_shop_drawing_index.py`）。钉住用户拍板的几条：

- 读不出不等于没有：来源出错这一单什么都不动；
- ERP 改了单就换新版并标出改过的行，勾按行接上、尺寸数量变了的行勾作废；
- ERP 里撤了的单留着标成撤了，又有了回原来那一种；号被重发给别的订单是另一张单；
- ERP 里走完流程的任务单自动转完工、工人那里不再有它；退回没走完又回来；排单的人手工定的不被 ERP 翻回去；
- 图号一字不差且只对上一张的图自动跟着下发，其余等排单的人点过；
- 页图没传上去这一版就不写；单机没配云存储照写、记着没上云。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth.service import Identity  # noqa: E402
from bll.shop import access, drawing_index, drawing_pages, ink, manifest as mf, marks, model, pages, refs  # noqa: E402
from bll.shop import service, sheet_page, sources, store, sync, text  # noqa: E402
from bll.store import db  # noqa: E402
from tests.every_row import every_row

FLOW = ["切割", "磨边", "钢化", "包装"]
ORDER = "JX260801004"
ADMIN = Identity("boss", "admin", "cloud", "jxqc", caps=(), limits=(), features=None)
WORKER = Identity("w1", "basic", "cloud", "jxqc", caps=(), limits=(), features=None)


def _has_font() -> bool:
    task = model.ShopTask(task_no=f"{ORDER}.1", order_no=ORDER, order_uid="1", flow=["切割"])
    task.rows.append(model.TaskRow(seq=1, glass_no="A", width_mm=1, height_mm=1, qty=1))
    model.assign_row_keys(task.rows)
    return bool(sheet_page.render(task).ok)


pytestmark = pytest.mark.skipif(not _has_font(), reason="这台电脑上没有可用的中文字体，任务单页排不出来")


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "shop.db"))
    sync.forget_indexes()
    yield c
    c.close()


def _task(n: int = 1, *, uid: str = "9001", rows: int = 3, qty: int = 2, req: str = "", finished=None,
          order_no: str = ORDER) -> model.ShopTask:
    task = model.ShopTask(task_no=f"{order_no}.{n}", order_no=order_no, order_uid=uid, customer="某客户",
                          project="某项目", product="6mm钢化", flow=list(FLOW), finished=finished)
    for i in range(rows):
        row = model.TaskRow(seq=i + 1, glass_no=f"BL-{i + 1:02d}", width_mm=1000 + i, height_mm=2000, qty=qty,
                            process_req=req if i == 0 else "", flow_card_text=f"{i + 1:03d}")
        row.drawing_refs = refs.refs_in(row.process_req)
        task.rows.append(row)
    model.assign_row_keys(task.rows)
    return task


class _Erp:
    """假来源：`orders[订单号] = (state, order_uid, [ShopTask…])`；`fail` 置上下一次读就抛。"""

    def __init__(self) -> None:
        self.orders: dict = {}
        self.fail = ""
        self.reads = 0

    def put(self, *tasks, state: str = "ok", uid: str = "9001", order_no: str = ORDER) -> None:
        self.orders[order_no] = (state, uid, list(tasks))

    def read(self, _session, order_no: str):
        from bll.erp_api.session import ErpError

        self.reads += 1
        if self.fail:
            raise ErpError(self.fail)
        state, uid, tasks = self.orders.get(order_no, ("missing", "", []))
        return SimpleNamespace(order_no=order_no, state=state, order_uid=uid, tasks=list(tasks), said="")


@pytest.fixture
def erp(monkeypatch):
    fake = _Erp()
    monkeypatch.setattr(sources, "from_erp", fake.read)
    return fake


def _sheets(conn) -> dict:
    return {(s.task_no, s.order_uid): s for s in store.list_sheets(conn)}


def _one(conn, n: int = 1, uid: str = "9001"):
    return _sheets(conn)[(f"{ORDER}.{n}", uid)]


def _crew(conn, steps=("钢化",)) -> access.Viewer:
    store.crew_set(conn, "w1", name="工人甲", steps=list(steps), by="boss")
    return access.viewer(conn, WORKER)


# ---------------------------------------------------------------- 第一次读入、没变、改单

def test_first_sync_makes_draft_sheets_with_a_first_version(conn, erp) -> None:
    erp.put(_task(1), _task(2, rows=1))
    out = sync.sync_order(conn, ORDER, session=object(), by="boss")
    assert out.ok and sorted(out.new) == [f"{ORDER}.1", f"{ORDER}.2"] and not out.failed
    assert out.line() == f"{ORDER}：新读入 2 张。"
    sheet = _one(conn)
    assert sheet.state == model.DRAFT and sheet.cur_rev == 1 and sheet.flow == FLOW and sheet.synced_at
    manifest = store.manifest_of(conn, sheet.id)
    assert manifest["v"] == mf.VERSION and len(manifest["pages"]) >= 1 and len(manifest["rows"]) == 3
    assert manifest["changed"] == [] and manifest["head_changed"] is False
    assert [f["name"] for f in manifest["flow"]] == FLOW + ["排单"]
    assert all(pages.local_path(p["sha"]) is not None for p in manifest["pages"])      # 页图留了底
    assert manifest["cloud"] is False and out.cloud_said == pages.NO_CLOUD             # 测试里没配云存储
    assert model.ShopTask.from_dict(manifest["src"]).task_no == f"{ORDER}.1"
    assert "src" not in mf.for_viewer(manifest, planner=True)                          # 源数据不交给任何客户端
    assert access.visible_sheets(conn, _crew(conn)) == []                              # 没下发，工人看不见


def test_nothing_changed_means_no_new_version_only_the_sync_time_moves(conn, erp, monkeypatch) -> None:
    erp.put(_task(1))
    sync.sync_order(conn, ORDER, session=object())
    first = _one(conn)
    calls = []
    monkeypatch.setattr(sheet_page, "render", lambda *a, **k: calls.append(1))
    monkeypatch.setattr("bll.clock.now_str", lambda: "2099-01-01 00:00:00")
    out = sync.sync_order(conn, ORDER, session=object())
    again = _one(conn)
    assert out.ok and out.same == [f"{ORDER}.1"] and not out.changed() and calls == []
    assert again.cur_rev == first.cur_rev == 1 and again.synced_at == "2099-01-01 00:00:00"


def test_a_changed_row_makes_a_new_version_and_only_that_rows_tick_is_dropped(conn, erp) -> None:
    erp.put(_task(1))
    sync.sync_order(conn, ORDER, session=object())
    sheet = _one(conn)
    boss = access.viewer(conn, ADMIN)
    assert service.release(conn, boss, sheet.id)[0]
    worker = _crew(conn)
    keys = [r["key"] for r in store.manifest_of(conn, sheet.id)["rows"]]
    got = marks.append(conn, worker, sheet.id, [
        {"cid": ink.new_cid(), "op": "tick", "layer": "钢化", "row": keys[0]},
        {"cid": ink.new_cid(), "op": "tick", "layer": "钢化", "row": keys[1]}])
    assert [r["status"] for r in got.results] == ["ok", "ok"]
    assert store.get_sheet(conn, sheet.id).progress["ticks"]["钢化"] == 2

    changed = _task(1)
    changed.rows[0].qty = 5                                   # 第一行数量变了：行键跟着变
    changed.rows[2].process_req = "精磨四边"                    # 第三行只改了字：行键不变
    model.assign_row_keys(changed.rows)
    erp.put(changed)
    out = sync.sync_order(conn, ORDER, session=object())
    assert out.revised == [f"{ORDER}.1"] and out.line() == f"{ORDER}：换新版 1 张。"
    after = store.get_sheet(conn, sheet.id)
    manifest = store.manifest_of(conn, sheet.id)
    new_keys = [r["key"] for r in manifest["rows"]]
    assert after.cur_rev == 2 and after.state == model.RELEASED          # 出新版不动状态
    assert new_keys[0] != keys[0] and new_keys[1:] == keys[1:]
    assert sorted(manifest["changed"]) == sorted([new_keys[0], new_keys[2]])
    assert after.progress["ticks"]["钢化"] == 1 and after.progress["rows"] == 3     # 数量变了的那一行的勾作废
    assert (keys[1], "钢化") in marks.tick_state(conn, sheet.id, set(new_keys))


def test_a_text_only_change_keeps_the_page_key_so_handwriting_stays(conn, erp) -> None:
    erp.put(_task(1))
    sync.sync_order(conn, ORDER, session=object())
    sheet = _one(conn)
    before = store.manifest_of(conn, sheet.id)
    renamed = _task(1)
    renamed.customer = "另客户"                                # 一样长短的另一串：格子不动
    erp.put(renamed)
    assert sync.sync_order(conn, ORDER, session=object()).revised == [f"{ORDER}.1"]
    after = store.manifest_of(conn, sheet.id)
    assert [p["key"] for p in after["pages"]] == [p["key"] for p in before["pages"]]
    assert [p["sha"] for p in after["pages"]] != [p["sha"] for p in before["pages"]]
    assert after["head_changed"] is True and after["changed"] == []


# ---------------------------------------------------------------- 读不出、撤了、又有了、号被重发

def test_a_failed_read_touches_nothing(conn, erp) -> None:
    erp.put(_task(1))
    sync.sync_order(conn, ORDER, session=object())
    sheet = _one(conn)
    service.release(conn, access.viewer(conn, ADMIN), sheet.id)
    erp.fail = "ERP 没有回音（超时）"
    out = sync.sync_order(conn, ORDER, session=object())
    assert not out.ok and out.said == f"没同步 {ORDER}：ERP 没有回音（超时）"
    after = store.get_sheet(conn, sheet.id)
    assert after.state == model.RELEASED and after.cur_rev == 1


def test_tasks_gone_from_erp_are_kept_and_marked_then_come_back(conn, erp) -> None:
    erp.put(_task(1), _task(2))
    sync.sync_order(conn, ORDER, session=object())
    one, two = _one(conn, 1), _one(conn, 2)
    service.release(conn, access.viewer(conn, ADMIN), one.id)
    worker = _crew(conn)
    erp.put(state="not_placed")                               # 反审：订单还在，任务单没了
    out = sync.sync_order(conn, ORDER, session=object())
    assert sorted(out.gone) == [f"{ORDER}.1", f"{ORDER}.2"]
    gone = store.get_sheet(conn, one.id)
    assert gone.state == model.GONE and gone.prev_state == model.RELEASED
    assert access.visible_sheets(conn, worker) == [] and access.can_follow(worker, gone)
    assert service.release(conn, access.viewer(conn, ADMIN), two.id) == (
        False, text.RELEASE_GONE.format(task_no=f"{ORDER}.2"))
    erp.put(_task(1), _task(2))                               # 又审了
    out = sync.sync_order(conn, ORDER, session=object())
    assert sorted(out.back) == [f"{ORDER}.1", f"{ORDER}.2"]
    assert store.get_sheet(conn, one.id).state == model.RELEASED          # 回撤之前那一种
    assert store.get_sheet(conn, two.id).state == model.DRAFT
    assert [s.id for s in access.visible_sheets(conn, worker)] == [one.id]


def test_an_order_missing_in_erp_marks_its_sheets_gone(conn, erp) -> None:
    erp.put(_task(1))
    sync.sync_order(conn, ORDER, session=object())
    erp.orders.clear()
    out = sync.sync_order(conn, ORDER, session=object())
    assert out.ok and out.gone == [f"{ORDER}.1"] and _one(conn).state == model.GONE
    again = sync.sync_order(conn, ORDER, session=object())
    assert again.said == text.SYNC_MISSING.format(order_no=ORDER)


def test_a_number_reissued_to_another_order_is_another_sheet(conn, erp) -> None:
    erp.put(_task(1))
    sync.sync_order(conn, ORDER, session=object())
    old = _one(conn)
    erp.put(_task(1, uid="9555", rows=1), uid="9555")          # 同一个号，ERP 订单内码变了
    out = sync.sync_order(conn, ORDER, session=object())
    assert out.new == [f"{ORDER}.1"] and out.gone == [f"{ORDER}.1"]
    assert store.get_sheet(conn, old.id).state == model.GONE
    new = _one(conn, uid="9555")
    assert new.id != old.id and new.state == model.DRAFT and new.cur_rev == 1


# ---------------------------------------------------------------- 走完流程

def test_finished_in_erp_means_done_and_gone_from_the_workers_list(conn, erp) -> None:
    erp.put(_task(1, finished=False))
    sync.sync_order(conn, ORDER, session=object())
    sheet = _one(conn)
    service.release(conn, access.viewer(conn, ADMIN), sheet.id)
    worker = _crew(conn)
    assert [s.id for s in access.visible_sheets(conn, worker)] == [sheet.id]
    erp.put(_task(1, finished=True))
    out = sync.sync_order(conn, ORDER, session=object())
    done = store.get_sheet(conn, sheet.id)
    assert out.done == [f"{ORDER}.1"] and done.state == model.DONE and done.extra["done_by"] == "erp"
    assert access.visible_sheets(conn, worker) == []
    assert access.why_not_writable(worker, done) == text.MARK_STATE.format(why=text.DONE)
    assert service.segment_of(done) == service.SEG_DONE
    erp.put(_task(1, finished=False))                          # ERP 又把它退回没走完
    out = sync.sync_order(conn, ORDER, session=object())
    assert out.undone == [f"{ORDER}.1"] and store.get_sheet(conn, sheet.id).state == model.RELEASED


def test_unknown_progress_never_changes_the_state(conn, erp) -> None:
    erp.put(_task(1, finished=None))
    sync.sync_order(conn, ORDER, session=object())
    sheet = _one(conn)
    boss = access.viewer(conn, ADMIN)
    service.release(conn, boss, sheet.id)
    assert service.finish(conn, boss, sheet.id)[0]             # ERP 读不出进度：排单的人手工标完工
    sync.sync_order(conn, ORDER, session=object())
    assert store.get_sheet(conn, sheet.id).state == model.DONE
    erp.put(_task(1, finished=False))                          # 手工定的完工不照 ERP 翻回去
    sync.sync_order(conn, ORDER, session=object())
    assert store.get_sheet(conn, sheet.id).state == model.DONE


def test_a_sheet_reopened_by_hand_is_not_closed_again_by_erp(conn, erp) -> None:
    erp.put(_task(1, finished=True))
    sync.sync_order(conn, ORDER, session=object())
    sheet = _one(conn)
    assert sheet.state == model.DONE                           # 没下发过、ERP 里早就走完的：直接进完工
    boss = access.viewer(conn, ADMIN)
    assert service.reopen(conn, boss, sheet.id)[0]
    sync.sync_order(conn, ORDER, session=object())
    assert store.get_sheet(conn, sheet.id).state == model.RELEASED
    erp.put(_task(1, finished=False))
    sync.sync_order(conn, ORDER, session=object())
    erp.put(_task(1, finished=True))                           # ERP 说没走完之后放开：再走完照常转完工
    sync.sync_order(conn, ORDER, session=object())
    assert store.get_sheet(conn, sheet.id).state == model.DONE


@every_row("state,prev,extra,finished,want", [
    (model.DRAFT, "", {}, None, model.DRAFT),
    (model.RELEASED, "", {}, True, model.DONE),
    (model.WITHDRAWN, "", {}, True, model.DONE),
    (model.DONE, "", {"done_by": "erp", "done_from": model.WITHDRAWN}, False, model.WITHDRAWN),
    (model.DONE, "", {"done_by": "planner"}, False, model.DONE),
    (model.DONE, "", {"done_by": "erp"}, None, model.DONE),
    (model.GONE, model.RELEASED, {}, None, model.RELEASED),
    (model.GONE, "", {}, None, model.DRAFT),
    (model.GONE, model.RELEASED, {}, True, model.DONE),
    (model.RELEASED, "", {"keep_open": True}, True, model.RELEASED),
], ids=str)
def test_next_state_table(state, prev, extra, finished, want) -> None:
    assert sync.next_state(state, prev, extra, finished)[0] == want


# ---------------------------------------------------------------- 图纸

PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
                    "0000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")


def _order_with_drawing(conn, tmp_path, monkeypatch, pages_of=(("BLJG-201", "加工图"),), name="加工图.dxf"):
    """建一张订单、挂一份图纸文件；图纸索引与出页图换成假的。交回 (order_id, file_id, [页键…])。"""
    from bll.store import order_ops

    order_id, _no = order_ops.create_order(conn, customer="某客户", order_no=ORDER)
    path = tmp_path / name
    path.write_bytes(b"0\nSECTION\n" + name.encode("utf-8"))
    sha = pages.sha_of(path.read_bytes())
    conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind, size_bytes) VALUES(?,?,?,?,?,?)",
                 (order_id, sha, str(path), "drawing", "drawing", path.stat().st_size))
    conn.commit()
    fid = int(conn.execute("SELECT id FROM files WHERE sha256 = ?", (sha,)).fetchone()["id"])
    index = drawing_index.DrawingIndex(file_id=fid, sha=sha, name=name, kind=drawing_index.KIND_DWG, ok=True)
    for i, (ref, title) in enumerate(pages_of, start=1):
        index.pages.append(drawing_index.DrawingPage(page_no=i, title=f"{ref} {title}".strip(), ref=refs.norm(ref),
                                                     name=title))
    drawn: list = []

    def fake_index(p, *, file_id, sha, name, **_kw):
        return index

    def fake_render(p, idx, page_nos, **_kw):
        out = {}
        for n in page_nos:
            drawn.append(n)
            out[n] = drawing_pages.DrawingPageOut(page_no=n, sha=pages.keep_local(PNG + bytes([n])), w=842.0,
                                                  h=595.0, px=(1, 1))
        return out, ""

    monkeypatch.setattr(drawing_index, "index_file", fake_index)
    monkeypatch.setattr(drawing_pages, "render_pages", fake_render)
    return order_id, fid, [index.page_key(i) for i in range(1, len(pages_of) + 1)], drawn


def test_a_drawing_matched_by_its_exact_number_follows_the_sheet(conn, erp, tmp_path, monkeypatch) -> None:
    order_id, fid, keys, _drawn = _order_with_drawing(conn, tmp_path, monkeypatch)
    erp.put(_task(1, req="钢化；图号：BLJG-201"))
    out = sync.sync_order(conn, ORDER, session=object())
    assert out.new == [f"{ORDER}.1"] and out.notes == []
    sheet = _one(conn)
    assert sheet.order_id == order_id
    manifest = store.manifest_of(conn, sheet.id)
    (page,) = manifest["drawings"]
    assert page["key"] == keys[0] and page["how"] == mf.HOW_REF and page["pending"] is False
    assert page["file_id"] == fid and page["page"] == 1 and page["title"].startswith("BLJG-201")
    assert manifest["rows"][0]["drawings"] == keys and manifest["rows"][1]["drawings"] == []
    assert page["sha"] in mf.shas(manifest, planner=False)             # 自动对上的工人也拿得到


def test_one_number_on_several_drawings_waits_for_the_planner(conn, erp, tmp_path, monkeypatch) -> None:
    _oid, _fid, keys, drawn = _order_with_drawing(conn, tmp_path, monkeypatch,
                                                  pages_of=(("BLJG-201", "加工图"), ("BLJG-201", "副框图")))
    erp.put(_task(1, req="图号：BLJG-201"))
    sync.sync_order(conn, ORDER, session=object())
    sheet = _one(conn)
    manifest = store.manifest_of(conn, sheet.id)
    assert [d["how"] for d in manifest["drawings"]] == [mf.HOW_REF_MANY] * 2
    assert all(d["pending"] for d in manifest["drawings"])
    assert mf.for_viewer(manifest, planner=False)["drawings"] == []
    assert mf.for_viewer(manifest, planner=False)["rows"][0]["drawings"] == []

    pins = store.load_pins(conn, ORDER)                        # 排单的人点了「核过」其中一张
    pins["checked"] = {f"{ORDER}.1": [keys[1]]}
    store.save_pins(conn, ORDER, pins)
    drawn.clear()
    before = store.get_sheet(conn, sheet.id)
    out = sync.rematch_order(conn, ORDER, by="boss")
    assert out.revised == [f"{ORDER}.1"] and out.said == text.PINS_SAVED.format(order_no=ORDER, n=1)
    assert erp.reads == 1 and drawn == []                      # 不读来源、出过的图纸页不重出
    after = store.get_sheet(conn, sheet.id)
    manifest2 = store.manifest_of(conn, sheet.id)
    assert after.cur_rev == 2 and after.synced_at == before.synced_at
    assert manifest2["synced_at"] == manifest["synced_at"]
    assert [p["sha"] for p in manifest2["pages"]] == [p["sha"] for p in manifest["pages"]]   # 任务单页沿用
    assert {d["key"]: d["pending"] for d in manifest2["drawings"]} == {keys[0]: True, keys[1]: False}
    assert [d["key"] for d in mf.for_viewer(manifest2, planner=False)["drawings"]] == [keys[1]]
    assert sync.rematch_order(conn, ORDER).said == text.PINS_SAME.format(order_no=ORDER)


def test_drawings_in_another_order_of_the_same_project_are_used_and_wait_for_the_planner(
        conn, erp, tmp_path, monkeypatch) -> None:
    """2026-12-07 用户：「一个项目可以挂多个订单。一个文件属于一个项目」。图放在同一个项目另一单的文件夹里，
    这一单同步时照样对上、只挂对上的那几页，借来的等排单的人核过；客户一样、项目不一样的，登记日期离得太远的不借。"""
    from bll.store import order_ops

    other = "JX260801005"
    lend_id, fid, keys, _drawn = _order_with_drawing(
        conn, tmp_path, monkeypatch, pages_of=(("G05-050", "外视图"), ("G05-051", "外视图")))
    conn.execute("UPDATE orders SET order_no = ?, project_name = ? WHERE id = ?", (other, "某项目", lend_id))
    my_id, _ = order_ops.create_order(conn, customer="某客户", project_name="某 项目", order_no=ORDER)
    stranger, _ = order_ops.create_order(conn, customer="某客户", project_name="另一个项目", order_no="JX260801006")
    conn.commit()
    conf = sync.shop_config.settings({})
    assert [no for _oid, no in sync._project_orders(conn, my_id, conf)] == [other], "折了空白之后项目名一样才算"  # noqa: SLF001
    assert sync._project_orders(conn, stranger, conf) == []                                                  # noqa: SLF001

    erp.put(_task(1, req="图号：G05-050"))
    out = sync.sync_order(conn, ORDER, session=object())
    assert out.new == [f"{ORDER}.1"]
    manifest = store.manifest_of(conn, _one(conn).id)
    (page,) = manifest["drawings"]
    assert (page["key"], page["how"], page["pending"], page["file_id"], page["from_order"]) ==         (keys[0], mf.HOW_REF, True, fid, other)
    assert mf.for_viewer(manifest, planner=False)["drawings"] == [], "别的订单的图：排单的人核过才给工人"

    conn.execute("UPDATE orders SET created_at = ? WHERE id = ?", ("2020-01-01 08:00:00", lend_id))
    conn.commit()
    assert sync._project_orders(conn, my_id, conf) == [], "登记日期离得超过 match.project_days 天的不算"  # noqa: SLF001
    unlimited = sync.shop_config.settings({"match": {"project_days": 0}})
    assert sync._project_orders(conn, my_id, unlimited) == [(lend_id, other)]  # noqa: SLF001
    assert sync._project_orders(conn, my_id, sync.shop_config.settings(  # noqa: SLF001
        {"match": {"project_days": 0, "project_max_orders": 0}})) == []


def test_a_task_sheet_pdf_in_the_folder_is_never_matched_as_a_drawing(conn) -> None:
    rows = [{"id": 1, "src_path": "a/生产任务单.pdf", "doc_kind": "task_sheet", "kind": "pdf"},
            {"id": 2, "src_path": "a/图.DWG", "doc_kind": "unknown", "kind": "other"},
            {"id": 3, "src_path": "a/立面.pdf", "doc_kind": "unknown", "kind": "pdf"},
            {"id": 4, "src_path": "a/照片.jpg", "doc_kind": "drawing", "kind": "image"},
            {"id": 5, "src_path": "a/照片2.jpg", "doc_kind": "unknown", "kind": "image"},
            {"id": 6, "src_path": "a/合同.dxf", "doc_kind": "contract", "kind": "other"}]
    got = sync.drawing_candidates(rows)
    assert [(r["id"], sure) for r, sure in got] == [(2, True), (3, False), (4, True)]


def test_pages_that_fail_to_upload_mean_no_version(conn, erp, monkeypatch) -> None:
    from bll.store import oss

    class _Broken:
        cfg = oss.OssConfig.from_dict({})

        def object_exists(self, _key):
            return False

        def put_object(self, *_a, **_k):
            raise OSError("连不上云存储")

    monkeypatch.setattr(oss, "load_client", lambda **_k: _Broken())
    erp.put(_task(1))
    out = sync.sync_order(conn, ORDER, session=object())
    assert out.failed == [(f"{ORDER}.1", "页图没传上去：连不上云存储")] and out.new == []
    sheet = _one(conn)
    assert sheet.cur_rev == 0 and store.manifest_of(conn, sheet.id) == {}
    assert service.release(conn, access.viewer(conn, ADMIN), sheet.id) == (
        False, text.RELEASE_NO_PAGES.format(task_no=f"{ORDER}.1"))


def test_pages_made_without_cloud_are_uploaded_once_cloud_is_there(conn, erp, monkeypatch) -> None:
    from bll.store import oss

    erp.put(_task(1))
    sync.sync_order(conn, ORDER, session=object())
    sheet = _one(conn)
    assert store.manifest_of(conn, sheet.id)["cloud"] is False

    class _Cloud:
        cfg = oss.OssConfig.from_dict({})
        put: list = []

        def object_exists(self, _key):
            return False

        def put_object(self, key, data, **_k):
            self.put.append(key)

    monkeypatch.setattr(oss, "load_client", lambda **_k: _Cloud())
    out = sync.sync_order(conn, ORDER, session=object())
    manifest = store.manifest_of(conn, sheet.id)
    assert out.revised == [f"{ORDER}.1"] and manifest["cloud"] is True and out.cloud_said == ""
    assert len(_Cloud.put) == len(manifest["pages"])
    assert sync.sync_order(conn, ORDER, session=object()).same == [f"{ORDER}.1"]


# ---------------------------------------------------------------- 已导入的任务单接到 ERP、停下、一轮

def test_a_sheet_built_from_an_imported_pdf_is_taken_over_by_erp(conn, erp, monkeypatch) -> None:
    local = _task(1, uid="local:7")
    local.source = model.SOURCE_PDF
    monkeypatch.setattr(sources, "from_pdf", lambda _c, **_k: [local])
    out = sync.sync_order(conn, ORDER, source=sync.SOURCE_PDF)
    assert out.new == [f"{ORDER}.1"]
    sheet = _one(conn, uid="local:7")
    erp.put(_task(1))
    out = sync.sync_order(conn, ORDER, session=object())
    assert out.gone == [] and out.new == []
    same = store.get_sheet(conn, sheet.id)
    assert same.order_uid == "9001" and len(store.list_sheets(conn)) == 1


def test_stopping_leaves_what_is_already_written(conn, erp) -> None:
    erp.put(_task(1), _task(2))
    seen = []

    def stop() -> bool:
        return len(seen) >= 2

    out = sync.sync_order(conn, ORDER, session=object(), should_stop=stop, progress=seen.append)
    assert out.stopped and out.said == text.SYNC_STOPPED.format(order_no=ORDER)
    assert len(store.list_sheets(conn)) >= 1


def test_scope_puts_released_orders_first_and_caps_the_rest(conn, erp, monkeypatch) -> None:
    from bll.erp_api import tasks as erp_tasks
    from bll.shop import config as shop_config

    for n, order_no in enumerate(("JX260801001", "JX260801002", "JX260801003")):
        erp.put(_task(1, uid=str(n), order_no=order_no), uid=str(n), order_no=order_no)
        sync.sync_order(conn, order_no, session=object())
    released = [s for s in store.list_sheets(conn) if s.order_no == "JX260801003"][0]
    service.release(conn, access.viewer(conn, ADMIN), released.id)
    monkeypatch.setattr(erp_tasks, "recent_orders", lambda _s, _d: ["JX260801009", "JX260801002"])
    conf = shop_config.settings({"sync": {"max_orders": 2}})
    got = sync.scope(conn, object(), conf=conf, extra=["jx260801008 "])
    # 本机还没有的 JX260801009（新审的）排在待下发的前面（2026-12-15：原先它被待下发的挤出去，永远进不来）
    assert got == ["JX260801008", "JX260801003", "JX260801009", "JX260801001"]


def test_a_run_stops_after_two_orders_in_a_row_cannot_be_read(conn, erp, monkeypatch) -> None:
    erp.fail = "连不上 ERP"
    got = sync.run(conn, object(), order_nos=["JX260801001", "JX260801002", "JX260801003"])
    assert erp.reads == 2 and got.said == "没同步 JX260801001：连不上 ERP" and not got.changed()
    erp.fail = ""
    erp.put(_task(1))
    got = sync.run(conn, object(), order_nos=[ORDER])
    assert got.changed() and got.said == "同步了 1 张订单：新读入 1 张。"


# ---------------------------------------------------------------- 排单的人手工定图纸对应（`bll/shop/pins.py`）

def test_the_planner_pins_drawings_by_hand_and_workers_cannot(conn, erp, tmp_path, monkeypatch) -> None:
    from bll.shop import pins

    _oid, fid, keys, _drawn = _order_with_drawing(conn, tmp_path, monkeypatch,
                                                  pages_of=(("FKJG-9", "副框图"), ("LM-01", "立面图")))
    erp.put(_task(1), _task(2, rows=1))
    sync.sync_order(conn, ORDER, session=object())
    boss, worker = access.viewer(conn, ADMIN), _crew(conn)
    one = _one(conn, 1)
    row = store.manifest_of(conn, one.id)["rows"][1]["key"]

    got = pins.choices(conn, boss, ORDER)
    assert got["ok"] and [(p["key"], p["file_id"], p["page"], p["unused"]) for p in got["pages"]] == [
        (keys[0], fid, 1, True), (keys[1], fid, 2, True)]
    assert got["pages"][0]["title"].startswith("FKJG-9") and got["pages"][0]["file"] == "加工图.dxf"
    assert pins.choices(conn, worker, ORDER)["said"] == text.NOT_PLANNER
    assert pins.set_row(conn, worker, ORDER, one.task_no, row, [keys[0]]) == (False, text.NOT_PLANNER)

    assert pins.set_row(conn, boss, ORDER, one.task_no, row, [keys[0]]) == (
        True, text.PINS_KEPT.format(order_no=ORDER))
    assert pins.set_row(conn, boss, ORDER, one.task_no, row, [keys[0]])[1] == text.PINS_SAME.format(order_no=ORDER)
    assert pins.set_sheet(conn, boss, ORDER, f"{ORDER}.2", [keys[1], keys[1]])[0]
    out = sync.rematch_order(conn, ORDER, by="boss")
    assert sorted(out.revised) == [f"{ORDER}.1", f"{ORDER}.2"]
    m1 = store.manifest_of(conn, one.id)
    assert [(d["key"], d["how"], d["pending"]) for d in m1["drawings"]] == [(keys[0], mf.HOW_PIN, False)]
    assert m1["rows"][1]["drawings"] == [keys[0]] and m1["rows"][0]["drawings"] == []
    m2 = store.manifest_of(conn, _one(conn, 2).id)
    assert [d["key"] for d in m2["drawings"]] == [keys[1]] and m2["rows"][0]["drawings"] == []
    assert [p["unused"] for p in pins.choices(conn, boss, ORDER)["pages"]] == [False, False]

    assert pins.set_none(conn, boss, ORDER, one.task_no, True)[0]              # 这张没有图：压过指定的
    sync.rematch_order(conn, ORDER)
    m1 = store.manifest_of(conn, one.id)
    assert m1["drawings"] == [] and m1["no_drawing"] is True
    assert pins.set_none(conn, boss, ORDER, one.task_no, False)[0]
    assert pins.set_row(conn, boss, ORDER, one.task_no, row, [])[0]            # 不再指定
    assert pins.set_all(conn, boss, ORDER, True)[0]                           # 这一单的图纸全给每张任务单
    sync.rematch_order(conn, ORDER)
    m1 = store.manifest_of(conn, one.id)
    assert sorted(d["key"] for d in m1["drawings"]) == sorted(keys)
    assert {d["how"] for d in m1["drawings"]} == {mf.HOW_ALL} and not any(d["pending"] for d in m1["drawings"])
    assert store.load_pins(conn, ORDER)["rows"] == {}                          # 空的那一格不留壳
