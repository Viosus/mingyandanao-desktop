# -*- coding: utf-8 -*-
"""车间草稿本的地基（2026-12-02）：单号怎么拆、行键与页键、标注格式、存取、谁看得见谁能写、标注日志。

用户拍板的几条在这里各有一条钉着：
- `.1` 是任务单、`.001` 是流程卡；按流程卡号找得到任务单与那一行；
- 任务单的身份 = 号 + ERP 订单内码（号被 ERP 重发给别的单时是两张单）；
- 排单的人 = 管理员，或名单里被管理员标成排单的账号——缺省岗位「全部功能」的工人账号不是排单的人；
- 下发后按工序自动分：流程里有他那道工序才看得见，只能写自己工序那一层；个别单可只给某几个人；
- 勾挂在「行 + 工序」上、笔迹挂在页上，只增不改；重发不重存；走完流程 / 撤回的单工人看不见、不能再勾。
库是临时 SQLite（conftest 隔离），身份直接造 `Identity` 传进去。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.auth.service import Identity  # noqa: E402
from bll.shop import access, find, ink, manifest as mf, marks, model, store, text  # noqa: E402
from bll.shop import config as shop_config  # noqa: E402
from bll.store import db  # noqa: E402

FLOW = ["切割", "磨边", "钢化", "夹层合片", "中空", "包装"]


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "shop.db"))
    yield c
    c.close()


def _who(name: str, membership: str = "pro", feats=None, lim=()) -> Identity:
    return Identity(name, membership, "cloud", "jxqc", caps=(), limits=tuple(lim), features=feats)


ADMIN = _who("boss", "admin")


def _task(task_no: str = "JX260801004.1", order_uid: str = "9001", flow=None, rows=3) -> model.ShopTask:
    order_no = task_no.split(".")[0]
    task = model.ShopTask(task_no=task_no, order_no=order_no, order_uid=order_uid, customer="某客户", project="某项目",
                          product="6mm钢化", flow=list(flow or FLOW))
    for i in range(rows):
        task.rows.append(model.TaskRow(seq=i + 1, glass_no=f"BL-{i + 1:02d}", width_mm=1000 + i, height_mm=2000,
                                       qty=2, flow_card_text=f"{i * 2 + 1:03d},{i * 2 + 2:03d}"))
    model.assign_row_keys(task.rows)
    return task


def _manifest(task: model.ShopTask, *, pending_drawing: bool = False) -> dict:
    conf = shop_config.settings({})
    rows = []
    for i, r in enumerate(task.rows):
        y0 = 100 + i * 34
        rows.append({"key": r.row_key, "seq": r.seq, "glass_no": r.glass_no, "w": r.width_mm, "h": r.height_mm,
                     "qty": r.qty, "cards": r.flow_cards(), "card_text": r.flow_card_text, "refs": [], "page": 0,
                     "y0": y0, "y1": y0 + 34,
                     "cells": {s: [500 + j * 40, y0, 540 + j * 40, y0 + 34] for j, s in enumerate(task.flow)},
                     "dwg": None, "drawings": ["dabcp1"] if i == 0 else []})
    return {"v": mf.VERSION, "task": {"task_no": task.task_no}, "flow": shop_config.flow_colors(task.flow, conf),
            "pages": [{"key": "spage1", "sha": "a" * 64, "w": 842, "h": 595, "px": [1754, 1240]}],
            "rows": rows,
            "drawings": [{"key": "dabcp1", "sha": "b" * 64, "w": 842, "h": 595, "px": [1754, 1240], "title": "BLJG-201",
                          "how": mf.HOW_GLASS if pending_drawing else mf.HOW_REF, "pending": pending_drawing}],
            "changed": [], "synced_at": "2026-12-02 10:00:00"}


def _released(conn, task=None, **kw):
    task = task or _task()
    sheet, _new = store.upsert_sheet(conn, task)
    conn.commit()
    assert store.add_rev(conn, sheet, _manifest(task, **kw), content_hash=model.content_hash(task), layout_ver=1) == 1
    assert store.set_state(conn, sheet, model.RELEASED, by="boss")
    return store.get_sheet(conn, sheet.id), task


def _stroke(layer: str, page: str = "spage1", pts=None) -> dict:
    return {"cid": ink.new_cid(), "op": "stroke", "layer": layer, "page": page, "color": "#D4380D", "w": 20,
            "pts": pts or [100, 100, 500, 500, 900, 300]}


def _tick(layer: str, row: str, op: str = "tick") -> dict:
    return {"cid": ink.new_cid(), "op": op, "layer": layer, "row": row}


# ---------------------------------------------------------------- 单号、流程卡、行键

def test_small_suffix_is_a_task_sheet_and_three_digits_is_a_flow_card() -> None:
    assert model.split_no("JX260801004") == ("JX260801004", "", "")
    assert model.split_no(" jx260801004.1 ") == ("JX260801004", "JX260801004.1", "")
    assert model.split_no("JX260801004.01") == ("JX260801004", "JX260801004.1", "")
    assert model.split_no("JX260801004.12") == ("JX260801004", "JX260801004.12", "")
    assert model.split_no("JX260801004.001") == ("JX260801004", "", "001")
    assert model.split_no("JX260801004.157") == ("JX260801004", "", "157")
    assert model.split_no("JX260801004.2.016") == ("JX260801004", "JX260801004.2", "016")
    assert model.split_no("ＪＸ２６０８０１００４．１") == ("JX260801004", "JX260801004.1", "")   # 全角照认
    assert model.split_no("") == ("", "", "")
    assert model.split_no("JX260801004.0") == ("JX260801004", "", "")
    assert model.norm_task_no("JX260801004.001") == ""
    assert model.task_seq("JX260801004.12") == 12


def test_flow_cards_expand_ranges_and_print_back_compactly() -> None:
    assert model.parse_cards("001") == ["001"]
    assert model.parse_cards("001,002") == ["001", "002"]
    assert model.parse_cards("157-216")[0] == "157" and len(model.parse_cards("157-216")) == 60
    assert model.parse_cards("008-010，012") == ["008", "009", "010", "012"]
    assert model.parse_cards("") == []
    assert model.parse_cards("9-3") == ["9-3"]                    # 写反的范围不猜，原样留着
    assert model.cards_said(model.parse_cards("157-216")) == "157-216"
    assert model.cards_said(["001", "002"]) == "001,002"
    assert model.cards_said(["001", "002", "003", "007"]) == "001-003,007"


def test_row_keys_tell_identical_rows_apart_and_change_with_size_or_quantity() -> None:
    a = model.TaskRow(glass_no="BL-01", width_mm=1000, height_mm=2000, qty=2)
    b = model.TaskRow(glass_no="BL-01", width_mm=1000, height_mm=2000, qty=2)
    blank1, blank2 = model.TaskRow(width_mm=500, height_mm=600, qty=1), model.TaskRow(width_mm=500, height_mm=600, qty=1)
    model.assign_row_keys([a, b, blank1, blank2])
    assert len({a.row_key, b.row_key, blank1.row_key, blank2.row_key}) == 4
    again = model.TaskRow(glass_no="bl-01 ", width_mm=1000.0, height_mm=2000, qty=2)      # 大小写空白不算不同
    model.assign_row_keys([again])
    assert again.row_key == a.row_key
    wider = model.TaskRow(glass_no="BL-01", width_mm=1001, height_mm=2000, qty=2)
    more = model.TaskRow(glass_no="BL-01", width_mm=1000, height_mm=2000, qty=3)
    model.assign_row_keys([wider])
    model.assign_row_keys([more])
    assert wider.row_key != a.row_key and more.row_key != a.row_key
    card = model.TaskRow(glass_no="BL-01", width_mm=1000, height_mm=2000, qty=2, flow_card_text="009")
    model.assign_row_keys([card])
    assert card.row_key == a.row_key                           # 流程卡号不进行键
    erp1 = model.TaskRow(glass_no="A", width_mm=1, height_mm=2, qty=1, line_uid="77")
    erp2 = model.TaskRow(glass_no="改了编号", width_mm=1, height_mm=2, qty=1, line_uid="77")
    model.assign_row_keys([erp1])
    model.assign_row_keys([erp2])
    assert erp1.row_key == erp2.row_key                        # 有 ERP 行内码时认内码


def test_content_hash_ignores_progress_and_reads_but_not_the_rows() -> None:
    one, two = _task(), _task()
    two.finished, two.step_progress, two.missing = True, {"切割": {"done": 3}}, ["交货日期"]
    assert model.content_hash(one) == model.content_hash(two)
    two.rows[0].qty = 5
    assert model.content_hash(one) != model.content_hash(two)
    assert model.ShopTask.from_dict(one.to_dict()).to_dict() == one.to_dict()


def test_page_keys() -> None:
    geo = {"w": 84200, "h": 59500, "header_h": 9000, "rows": [["r1", 100, 134]]}
    assert model.sheet_page_key(geo) == model.sheet_page_key(dict(geo)) and model.sheet_page_key(geo).startswith("s")
    assert model.sheet_page_key({**geo, "header_h": 9100}) != model.sheet_page_key(geo)
    assert model.drawing_page_key("AB" * 32, 3) == "d" + "ab" * 10 + "p3"


# ---------------------------------------------------------------- 配置

def test_template_equals_code_defaults_and_bad_values_fall_back() -> None:
    template = yaml.safe_load((ROOT / "config" / "shop.example.yaml").read_text(encoding="utf-8"))
    assert template == shop_config.DEFAULTS
    assert shop_config.settings({}) == shop_config.DEFAULTS
    got = shop_config.settings({"marks": {"max_points": 10 ** 9, "poll_s": "abc", "max_batch": float("nan")},
                                "sync": {"minutes": -5}, "layout": {"check_col_min": 70, "check_col_max": 30},
                                "layers": {"planner": "", "colors": ["red", "#abcdef"], "planner_color": "x"}})
    assert got["marks"]["max_points"] == 2000 and got["marks"]["poll_s"] == 4 and got["marks"]["max_batch"] == 100
    assert got["sync"]["minutes"] == 0
    assert got["layout"]["check_col_max"] >= got["layout"]["check_col_min"]
    assert got["layers"] == {"planner": "排单", "colors": ["#ABCDEF"], "planner_color": "#1F1F1F"}
    colors = shop_config.flow_colors(["切割", "磨边"], shop_config.settings({}))
    assert [c["name"] for c in colors] == ["切割", "磨边", "排单"] and colors[0]["color"] != colors[1]["color"]


# ---------------------------------------------------------------- 标注格式

def test_strokes_are_quantized_thinned_simplified_and_split() -> None:
    assert ink.quantize([(1.04, 2.05), (3, 4)]) == [10, 21, 30, 40]
    assert ink.quantize([1.04, 2.05, 3]) == [10, 21]                       # 落单的那个数丢掉
    line = [0, 0, 2, 1, 500, 0, 1000, 1, 1000, 1]
    assert ink.thin(line) == [0, 0, 500, 0, 1000, 1, 1000, 1]
    assert ink.simplify([0, 0, 500, 2, 1000, 0]) == [0, 0, 1000, 0]         # 离连线 0.2 点以内的中间点去掉
    assert ink.simplify([0, 0, 500, 300, 1000, 0]) == [0, 0, 500, 300, 1000, 0]
    zigzag = []
    for i in range(1200):
        zigzag.extend((i * 10, 0 if i % 2 else 400))
    parts = ink.split(zigzag, 500)
    assert [len(p) // 2 for p in parts] == [500, 500, 202]
    assert parts[0][-2:] == parts[1][:2] and parts[1][-2:] == parts[2][:2]   # 下一笔从上一笔的最后一个点接着
    assert ink.prepare([(0, 0), (50, 0.1), (100, 0)], max_points=500) == [[0, 0, 1000, 0]]
    assert ink.prepare([], max_points=500) == []


def test_tick_glyph_sits_in_the_cell() -> None:
    glyph = ink.tick_glyph([500, 100, 540, 134])
    assert len(glyph) == 6
    xs, ys = glyph[0::2], glyph[1::2]
    assert 5000 <= min(xs) and max(xs) <= 5400 and 1000 <= min(ys) and max(ys) <= 1340
    assert ink.tick_width([500, 100, 540, 134]) == 33


def test_bad_operations_are_refused_by_shape() -> None:
    ok, _ = ink.clean_op(_stroke("钢化"), max_points=500, max_bytes=32768)
    assert ok is not None and set(ok) == {"cid", "op", "layer", "page", "color", "w", "pts"}
    limits = dict(max_points=500, max_bytes=32768)
    assert ink.clean_op("x", **limits) == (None, ink.BAD_SHAPE)
    assert ink.clean_op({**_stroke("钢化"), "cid": "nope"}, **limits)[1] == ink.BAD_CID
    assert ink.clean_op({**_stroke("钢化"), "op": "paint"}, **limits)[1] == ink.BAD_OP
    assert ink.clean_op({**_stroke("钢化"), "layer": ""}, **limits)[1] == ink.BAD_LAYER
    assert ink.clean_op({**_stroke("钢化"), "w": 200}, **limits)[1] == ink.BAD_STROKE
    assert ink.clean_op({**_stroke("钢化"), "color": "red"}, **limits)[1] == ink.BAD_STROKE
    assert ink.clean_op({**_stroke("钢化"), "pts": [1, 2, 3]}, **limits)[1] == ink.BAD_STROKE
    assert ink.clean_op({**_stroke("钢化"), "pts": [1.5, 2]}, **limits)[1] == ink.BAD_STROKE
    assert ink.clean_op({**_stroke("钢化"), "pts": [0, 0] * 501}, **limits)[1] == ink.TOO_BIG
    assert ink.clean_op({"cid": ink.new_cid(), "op": "tick", "layer": "钢化"}, **limits)[1] == ink.BAD_TARGET
    assert ink.clean_op({"cid": ink.new_cid(), "op": "erase", "layer": "钢化", "target": "x"}, **limits)[1] == ink.BAD_TARGET
    dashed = "123e4567-e89b-12d3-a456-426614174000"
    assert ink.clean_op({"cid": dashed, "op": "tick", "layer": "钢化", "row": "r1"}, **limits)[0]["cid"] == dashed.replace("-", "")


def test_fold_takes_the_last_tick_and_drops_erased_strokes() -> None:
    log = [
        {"seq": 1, "cid": "a", "op": "tick", "layer": "钢化", "row": "r1", "by": "w1"},
        {"seq": 2, "cid": "b", "op": "tick", "layer": "磨边", "row": "r1"},
        {"seq": 3, "cid": "c", "op": "untick", "layer": "磨边", "row": "r1"},
        {"seq": 4, "cid": "s1", "op": "stroke", "layer": "钢化", "page": "p1"},
        {"seq": 5, "cid": "s2", "op": "stroke", "layer": "钢化", "page": "p1"},
        {"seq": 6, "cid": "e1", "op": "erase", "layer": "钢化", "target": "s1"},
        {"seq": 7, "cid": "e2", "op": "erase", "layer": "磨边", "target": "s2"},     # 不在同一层，不作数
    ]
    got = ink.fold(reversed(log))
    assert set(got["ticks"]) == {("r1", "钢化")} and got["ticks"][("r1", "钢化")]["by"] == "w1"
    assert [m["cid"] for m in got["strokes"]["p1"]] == ["s2"]


# ---------------------------------------------------------------- 存取

def test_four_tables_are_optional_and_missing_tables_say_so(conn) -> None:
    for name in store.TABLES:
        assert name in db._OPTIONAL_TABLES and name not in db._TABLES          # noqa: SLF001
    assert store.ready(conn) == (True, "")
    conn.execute("DROP TABLE shop_marks")
    conn.execute("DROP TABLE shop_sheets")
    ok, said = store.ready(conn)
    assert not ok and said == text.MISSING
    with pytest.raises(store.ShopUnavailable) as err:
        store.list_sheets(conn)
    assert str(err.value) == text.MISSING


def test_mysql_ddl_has_binary_collations_and_plain_unique_indexes() -> None:
    schema = db.mysql_schema()
    ddl = dict(schema["tables"])
    assert "order_uid VARCHAR(100) COLLATE utf8mb4_bin NOT NULL DEFAULT ''" in ddl["shop_sheets"]
    assert "client_id VARCHAR(64) COLLATE utf8mb4_bin NOT NULL DEFAULT ''" in ddl["shop_marks"]
    assert "username VARCHAR(64) COLLATE utf8mb4_bin NOT NULL DEFAULT ''" in ddl["shop_crew"]
    assert "manifest_json MEDIUMTEXT" in ddl["shop_revs"] and "data_json MEDIUMTEXT" in ddl["shop_marks"]
    assert "sort_no DOUBLE NOT NULL DEFAULT 0" in ddl["shop_sheets"]
    idx = {name: sql for name, _table, sql in schema["indexes"]}
    assert idx["idx_shopsheets_ident"] == "CREATE UNIQUE INDEX idx_shopsheets_ident ON erpf_shop_sheets (task_no, order_uid)"
    assert idx["idx_shopmarks_cid"] == "CREATE UNIQUE INDEX idx_shopmarks_cid ON erpf_shop_marks (sheet_id, client_id)"
    assert idx["idx_shopmarks_seq"].startswith("CREATE UNIQUE INDEX")
    assert idx["idx_shopcrew_user"].startswith("CREATE UNIQUE INDEX")


def test_a_reissued_number_is_a_different_sheet(conn) -> None:
    first, new = store.upsert_sheet(conn, _task(order_uid="9001"))
    assert new and first.state == model.DRAFT
    same, new = store.upsert_sheet(conn, _task(order_uid="9001"))
    assert not new and same.id == first.id
    other, new = store.upsert_sheet(conn, _task(order_uid="9777"))            # ERP 把这个号发给了另一张订单
    conn.commit()
    assert new and other.id != first.id
    assert [s.id for s in store.list_sheets(conn, task_no="JX260801004.1")] == [first.id, other.id]
    assert other.sort_no > first.sort_no


def test_revisions_only_grow_and_a_racing_writer_gets_nothing(conn) -> None:
    task = _task()
    sheet, _ = store.upsert_sheet(conn, task)
    conn.commit()
    stale = store.get_sheet(conn, sheet.id)
    assert store.add_rev(conn, sheet, _manifest(task), content_hash="h1", layout_ver=1, by="a") == 1
    assert store.add_rev(conn, stale, _manifest(task), content_hash="h1", layout_ver=1, by="b") is None
    assert store.get_sheet(conn, sheet.id).cur_rev == 1
    assert store.rev_meta(conn, sheet.id, 1) == {"content_hash": "h1", "layout_ver": 1}
    assert store.manifest_of(conn, sheet.id)["pages"][0]["key"] == "spage1"
    assert store.manifest_of(conn, sheet.id, 9) == {}
    assert conn.execute("SELECT COUNT(*) AS n FROM shop_revs").fetchone()["n"] == 1


def test_state_changes_are_conditional_and_logged_on_the_order(conn) -> None:
    sheet, _ = store.upsert_sheet(conn, _task(), order_id=None)
    conn.commit()
    stale = store.get_sheet(conn, sheet.id)
    assert store.set_state(conn, sheet, model.RELEASED, by="boss")
    assert not store.set_state(conn, stale, model.WITHDRAWN)                 # 手上的是旧状态：不改
    fresh = store.get_sheet(conn, sheet.id)
    assert fresh.state == model.RELEASED and fresh.released_by == "boss" and fresh.released_at
    assert store.set_state(conn, fresh, model.GONE)
    assert store.get_sheet(conn, sheet.id).prev_state == model.RELEASED
    log = [dict(r) for r in conn.execute("SELECT action, field, old_value, new_value FROM change_log ORDER BY id")]
    assert log[0] == {"action": "update_order_field", "field": "车间任务单 JX260801004.1", "old_value": "待下发",
                      "new_value": "已下发"}
    assert log[1]["new_value"] == "ERP 里撤了"


def test_crew_registers_itself_without_steps_and_pins_survive(conn) -> None:
    me = store.crew_hello(conn, "w1", "王师傅")
    assert (me.role, me.steps, me.active) == ("worker", [], True)
    assert store.crew_hello(conn, "w1", "王师傅").username == "w1"
    assert len(store.crew(conn)) == 1
    set_ = store.crew_set(conn, "w1", steps=["钢化", "钢化", "均质"], by="boss")
    assert set_.steps == ["钢化", "钢化", "均质"] or set_.steps == ["钢化", "均质"]
    assert store.crew_hello(conn, "w1", "王师傅").steps == set_.steps        # 再打开一次不冲掉工序
    assert conn.execute("SELECT action, field FROM change_log").fetchone()["action"] == "shop_crew_set"
    store.save_steps(conn, ["切割", "磨边", "切割"])
    assert store.load_steps(conn) == ["切割", "磨边"]
    store.upsert_sheet(conn, _task(flow=["切割", "打孔"]))
    conn.commit()
    assert store.known_steps(conn) == ["切割", "磨边", "打孔"]
    assert store.load_pins(conn, "JX260801004")["rows"] == {}
    store.save_pins(conn, "jx260801004", {"rows": {"JX260801004.1": {"r1": ["dabcp1"]}}, "all": True})
    pins = store.load_pins(conn, "JX260801004")
    assert pins["rows"] == {"JX260801004.1": {"r1": ["dabcp1"]}} and pins["all"] is True


# ---------------------------------------------------------------- 谁看得见、谁能写

def test_nobody_is_a_planner_by_default_except_admins(conn) -> None:
    sheet, _ = _released(conn)
    worker = _who("w1")                                         # 没岗位 = 全部功能（升级那天每个人都是这样）
    v = access.viewer(conn, worker, hello=True)
    assert v.ok and not v.planner and v.can_mark and v.steps == () and v.listed
    assert access.visible_sheets(conn, v) == [] and access.layers(v, sheet) == []
    assert access.need_planner(v) == text.NOT_PLANNER
    boss = access.viewer(conn, ADMIN)
    assert boss.planner and boss.admin and not boss.listed
    assert [s.id for s in access.visible_sheets(conn, boss)] == [sheet.id]
    assert access.layers(boss, sheet) == FLOW + ["排单"]
    alone = access.viewer(conn, Identity("本机", "admin", "standalone"))
    assert alone.ok and alone.planner


def test_only_an_admin_can_name_a_planner_and_then_the_role_feature_still_gates(conn) -> None:
    boss = access.viewer(conn, ADMIN)
    assert access.set_member(conn, boss, "p1", name="排单员", role=store.ROLE_PLANNER) == (True, "排单员：排单，没有工序。")
    planner = access.viewer(conn, _who("p1"))
    assert planner.planner and not planner.admin
    ok, said = access.set_member(conn, planner, "w1", steps=["钢化"], known_steps=FLOW)
    assert ok and said == "w1：钢化。"
    assert access.set_member(conn, planner, "w1", role=store.ROLE_PLANNER) == (False, text.NOT_ADMIN)
    assert access.set_member(conn, planner, "w1", steps=["抛光"], known_steps=FLOW) == (False, "「抛光」不是工序名。")
    assert access.set_member(conn, planner, "带 空格") == (False, text.CREW_BAD_USER)
    worker = access.viewer(conn, _who("w1"))
    assert access.set_member(conn, worker, "w2", steps=["钢化"]) == (False, text.NOT_PLANNER)
    no_plan = access.viewer(conn, _who("p1", feats=("shop", "shop.mark")))     # 岗位里没有「排单」那一项
    assert no_plan.ok and not no_plan.planner
    assert access.set_member(conn, boss, "p1", active=False)[0]
    assert not access.viewer(conn, _who("p1")).planner                         # 停用了就不是


def test_who_gets_in_at_all(conn) -> None:
    assert access.viewer(conn, Identity("", "basic", "cache", why_not="没登录")).why == text.NO_LOGIN
    assert access.viewer(conn, _who("out", lim=("files.shared_only",))).why == text.OUTSOURCER
    assert access.viewer(conn, _who("s1", feats=("orders",))).why == text.NO_FEATURE
    view_only = access.viewer(conn, _who("w3", feats=("shop",)), hello=True)
    assert view_only.ok and not view_only.can_mark


def test_released_sheets_reach_workers_by_step_or_by_name(conn) -> None:
    sheet, _ = _released(conn)
    boss = access.viewer(conn, ADMIN)
    for user, steps in (("cut", ["切割"]), ("temper", ["钢化", "均质"]), ("drill", ["打孔"])):
        store.crew_hello(conn, user, user)
        access.set_member(conn, boss, user, steps=steps)
    cut, temper, drill = (access.viewer(conn, _who(u)) for u in ("cut", "temper", "drill"))
    assert access.can_view(cut, sheet) and access.can_view(temper, sheet) and not access.can_view(drill, sheet)
    assert access.layers(cut, sheet) == ["切割"] and access.layers(temper, sheet) == ["钢化"]
    assert [s.id for s in access.visible_sheets(conn, temper)] == [sheet.id]
    store.set_only(conn, sheet.id, ["drill"])                                  # 个别单只给某几个人
    sheet = store.get_sheet(conn, sheet.id)
    assert access.can_view(drill, sheet) and not access.can_view(cut, sheet)
    assert access.layers(drill, sheet) == []                                   # 看得见，但流程里没有他的工序：只能看
    store.set_only(conn, sheet.id, [])
    sheet = store.get_sheet(conn, sheet.id)
    for state in (model.WITHDRAWN, model.DONE, model.GONE):
        sheet.state = state
        assert not access.can_view(cut, sheet) and access.can_follow(cut, sheet) and access.layers(cut, sheet) == []
        assert access.can_view(boss, sheet) and access.layers(boss, sheet) == []
    sheet.state = model.DRAFT
    assert not access.can_view(cut, sheet) and access.layers(boss, sheet) == FLOW + ["排单"]
    readonly = access.viewer(conn, _who("cut", feats=("shop",)))
    sheet.state = model.RELEASED
    assert access.can_view(readonly, sheet) and access.layers(readonly, sheet) == []
    assert access.why_not_writable(readonly, sheet) == text.MARK_NO_FEATURE


# ---------------------------------------------------------------- 标注日志

def _crew(conn, user: str, steps) -> access.Viewer:
    store.crew_hello(conn, user, user)
    access.set_member(conn, access.viewer(conn, ADMIN), user, steps=steps)
    return access.viewer(conn, _who(user))


def test_ticks_and_strokes_land_in_order_and_resends_are_not_stored_twice(conn) -> None:
    sheet, task = _released(conn)
    temper = _crew(conn, "temper", ["钢化"])
    row = task.rows[0].row_key
    first = [_tick("钢化", row), _stroke("钢化")]
    got = marks.append(conn, temper, sheet.id, first, device="平板1")
    assert [r["status"] for r in got.results] == ["ok", "ok"] and [r["seq"] for r in got.results] == [1, 2]
    assert got.head["mark_seq"] == 2 and got.head["state"] == model.RELEASED
    again = marks.append(conn, temper, sheet.id, first)
    assert [(r["status"], r["seq"]) for r in again.results] == [("dup", 1), ("dup", 2)]
    assert conn.execute("SELECT COUNT(*) AS n FROM shop_marks").fetchone()["n"] == 2
    batch, nxt, more = marks.since(conn, sheet.id, 0)
    assert [m["op"] for m in batch] == ["tick", "stroke"] and nxt == 2 and not more
    assert batch[0] == {"seq": 1, "cid": first[0]["cid"], "op": "tick", "layer": "钢化", "by": "temper",
                        "by_name": "temper", "at": batch[0]["at"], "row": row}
    assert batch[1]["pts"] == [100, 100, 500, 500, 900, 300] and batch[1]["page"] == "spage1" and batch[1]["w"] == 20
    assert marks.since(conn, sheet.id, 2) == ([], 2, False)
    assert marks.since(conn, sheet.id, 0, limit=1)[2] is True
    progress = store.get_sheet(conn, sheet.id).progress
    assert progress["rows"] == 3 and progress["ticks"]["钢化"] == 1 and progress["ticks"]["切割"] == 0
    assert progress["last"]["钢化"]["by_name"] == "temper"


def test_a_worker_cannot_write_another_layer_or_a_missing_row_or_page(conn) -> None:
    sheet, task = _released(conn)
    temper = _crew(conn, "temper", ["钢化"])
    row = task.rows[0].row_key
    got = marks.append(conn, temper, sheet.id, [
        _tick("磨边", row), _tick("抛光", row), _tick("钢化", "r-not-here"), _stroke("钢化", page="nope"),
        {"cid": "bad", "op": "tick"}, _tick("钢化", row), _tick("钢化", row), _tick("排单", row)])
    said = [(r["status"], r["said"]) for r in got.results]
    assert said[0] == ("rejected", "只能写「钢化」这一层。")
    assert said[1] == ("rejected", "这张任务单没有「抛光」这道工序。")
    assert said[2] == ("rejected", text.MARK_NO_ROW) and said[3] == ("rejected", text.MARK_NO_PAGE)
    assert said[4] == ("rejected", ink.BAD_CID)
    assert said[5][0] == "ok" and said[6] == ("noop", text.MARK_NOOP_TICKED)
    assert said[7] == ("rejected", "只能写「钢化」这一层。")
    assert conn.execute("SELECT COUNT(*) AS n FROM shop_marks").fetchone()["n"] == 1
    boss = access.viewer(conn, ADMIN)
    assert marks.append(conn, boss, sheet.id, [_stroke("排单"), _tick("磨边", row)]).results[1]["status"] == "ok"


def test_untick_erase_and_the_first_ticker_is_kept(conn) -> None:
    sheet, task = _released(conn)
    a, b = _crew(conn, "a", ["钢化"]), _crew(conn, "b", ["钢化", "磨边"])
    row = task.rows[1].row_key
    marks.append(conn, a, sheet.id, [_tick("钢化", row)])
    assert marks.append(conn, b, sheet.id, [_tick("钢化", row)]).results[0]["status"] == "noop"
    assert marks.tick_state(conn, sheet.id)[(row, "钢化")]["by"] == "a"
    stroke = _stroke("钢化")
    other = _stroke("磨边")
    marks.append(conn, b, sheet.id, [stroke, other])
    erase = {"cid": ink.new_cid(), "op": "erase", "layer": "钢化", "target": stroke["cid"]}
    wrong = {"cid": ink.new_cid(), "op": "erase", "layer": "钢化", "target": other["cid"]}
    missing = {"cid": ink.new_cid(), "op": "erase", "layer": "钢化", "target": ink.new_cid()}
    got = marks.append(conn, a, sheet.id, [erase, wrong, missing, {**erase, "cid": ink.new_cid()}])
    assert [r["status"] for r in got.results] == ["ok", "rejected", "rejected", "noop"]
    assert got.results[1]["said"] == "这一笔不在「钢化」这一层。" and got.results[2]["said"] == text.MARK_NO_STROKE
    folded = ink.fold(marks.all_marks(conn, sheet.id))
    assert [m["cid"] for m in folded["strokes"]["spage1"]] == [other["cid"]]
    assert marks.append(conn, a, sheet.id, [_tick("钢化", row, "untick")]).results[0]["status"] == "ok"
    assert marks.append(conn, a, sheet.id, [_tick("钢化", row, "untick")]).results[0]["said"] == text.MARK_NOOP_UNTICKED
    assert (row, "钢化") not in marks.tick_state(conn, sheet.id)
    assert store.get_sheet(conn, sheet.id).progress["ticks"]["钢化"] == 0


def test_no_marks_once_the_sheet_is_done_withdrawn_or_gone_and_unknown_sheets_are_not_found(conn) -> None:
    sheet, task = _released(conn)
    temper = _crew(conn, "temper", ["钢化"])
    drill = _crew(conn, "drill", ["打孔"])
    row = task.rows[0].row_key
    assert marks.append(conn, temper, 999, [_tick("钢化", row)]).found is False
    assert marks.append(conn, drill, sheet.id, [_tick("钢化", row)]).found is False       # 没分到他：不说有没有
    for state, why in ((model.DONE, text.DONE), (model.GONE, text.GONE)):
        current = store.get_sheet(conn, sheet.id)
        assert store.set_state(conn, current, state)
        got = marks.append(conn, temper, sheet.id, [_tick("钢化", row)])
        assert got.found and got.results[0] == {"cid": got.results[0]["cid"], "status": "rejected", "seq": 0,
                                                "said": f"这张任务单现在不能勾也不能写：{why}"}
        assert got.head["state"] == state
        store.set_state(conn, store.get_sheet(conn, sheet.id), model.RELEASED)
    too_many = [_tick("钢化", row) for _ in range(101)]
    assert marks.append(conn, temper, sheet.id, too_many).results[0]["said"] == "一次交来的标注太多（最多 100 条），没有记。"
    assert conn.execute("SELECT COUNT(*) AS n FROM shop_marks").fetchone()["n"] == 0


def test_workers_do_not_see_or_write_on_drawings_waiting_for_the_planner(conn) -> None:
    sheet, _task_ = _released(conn, pending_drawing=True)
    temper = _crew(conn, "temper", ["钢化"])
    boss = access.viewer(conn, ADMIN)
    full = store.manifest_of(conn, sheet.id)
    slim = mf.for_viewer(full, planner=False)
    assert slim["drawings"] == [] and slim["rows"][0]["drawings"] == [] and full["rows"][0]["drawings"] == ["dabcp1"]
    assert mf.shas(full, planner=False) == {"a" * 64} and mf.shas(full) == {"a" * 64, "b" * 64}
    assert marks.append(conn, temper, sheet.id, [_stroke("钢化", page="dabcp1")]).results[0]["said"] == text.MARK_NO_PAGE
    assert marks.append(conn, boss, sheet.id, [_stroke("排单", page="dabcp1")]).results[0]["status"] == "ok"


def test_strokes_are_clamped_to_the_page(conn) -> None:
    sheet, _task_ = _released(conn)
    boss = access.viewer(conn, ADMIN)
    marks.append(conn, boss, sheet.id, [_stroke("排单", pts=[0, 0, 99999, 99999])])
    assert marks.all_marks(conn, sheet.id)[0]["pts"] == [0, 0, 8420, 5950]


# ---------------------------------------------------------------- 按号找

def test_a_flow_card_finds_its_task_sheet_and_row(conn) -> None:
    sheet, task = _released(conn)
    other, _ = _released(conn, _task("JX260801004.2", rows=1))
    temper = _crew(conn, "temper", ["钢化"])
    hit = find.find(conn, temper, "jx260801004.004")
    assert hit.ok and hit.sheet_id == sheet.id and hit.row_key == task.rows[1].row_key and hit.page == 0
    assert hit.said == "JX260801004.004 在 JX260801004.1 第 2 行。"
    assert find.find(conn, temper, "JX260801004.2").sheet_id == other.id
    assert find.find(conn, temper, "JX260801004").sheet_id == sheet.id
    assert find.find(conn, temper, "JX260801004.099").said == "没找到流程卡 JX260801004.099。"
    assert find.find(conn, temper, "JX999999999.1").said == "没找到流程卡 JX999999999.1。"
    assert find.find(conn, temper, "  ").said == "「」不是订单号、任务单号或流程卡号。"
    drill = _crew(conn, "drill", ["打孔"])
    assert not find.find(conn, drill, "JX260801004.004").ok                  # 没分到他的单当没有


# ---------------------------------------------------------------- 界面与接口调的那一层

def test_release_withdraw_finish_and_reorder_are_for_planners_only(conn) -> None:
    from bll.shop import service

    boss = access.viewer(conn, ADMIN)
    worker = _crew(conn, "temper", ["钢化"])
    task = _task()
    sheet, _ = store.upsert_sheet(conn, task)
    conn.commit()
    assert service.release(conn, worker, sheet.id) == (False, text.NOT_PLANNER)
    assert service.release(conn, boss, sheet.id) == (False, "没下发 JX260801004.1：还没有排好的页。")
    store.add_rev(conn, sheet, _manifest(task), content_hash="h", layout_ver=1)
    assert service.list_sheets(conn, worker) == []
    assert service.release(conn, boss, sheet.id) == (True, "已下发 JX260801004.1，1 个账号看得到。")
    assert service.release(conn, boss, sheet.id) == (True, "JX260801004.1 本来就是已下发。")
    mine = service.list_sheets(conn, worker)
    assert [(s["task_no"], s["segment"], s["writable"]) for s in mine] == [("JX260801004.1", "released", ["钢化"])]
    marks.append(conn, worker, sheet.id, [_tick("钢化", task.rows[0].row_key)])
    assert service.withdraw(conn, boss, sheet.id) == (True, "已撤回 JX260801004.1，1 个勾留着。")
    assert service.list_sheets(conn, worker) == [] and service.open_sheet(conn, worker, sheet.id) is None
    gone = service.follow(conn, worker, sheet.id, 0)
    assert gone["head"]["state"] == model.WITHDRAWN and gone["marks"] == []      # 只给状态，不给内容
    assert service.release(conn, boss, sheet.id)[0]
    assert service.finish(conn, boss, sheet.id) == (True, "JX260801004.1 标成完工了。")
    assert [s["segment"] for s in service.list_sheets(conn, boss, segment="done")] == ["done"]
    assert service.list_sheets(conn, boss, segment="released") == []
    assert service.reopen(conn, boss, sheet.id) == (True, "JX260801004.1 回到已下发。")
    assert service.finish(conn, worker, sheet.id) == (False, text.NOT_PLANNER)
    assert service.release(conn, boss, 999) == (False, text.NO_SHEET)


def test_reordering_changes_one_row_and_only_lists_known_accounts(conn) -> None:
    from bll.shop import service

    boss = access.viewer(conn, ADMIN)
    ids = []
    for n in (1, 2, 3):
        sheet, _ = store.upsert_sheet(conn, _task(f"JX260801004.{n}"))
        conn.commit()
        ids.append(sheet.id)
    assert service.move(conn, boss, ids[2], -1) == (True, "JX260801004.3 排到第 2。")
    assert [s["id"] for s in service.list_sheets(conn, boss)] == [ids[0], ids[2], ids[1]]
    assert service.move(conn, boss, ids[0], -1) == (True, "JX260801004.1 排到第 1。")
    assert service.move(conn, boss, ids[0], +1)[1] == "JX260801004.1 排到第 2。"
    assert [s["id"] for s in service.list_sheets(conn, boss)] == [ids[2], ids[0], ids[1]]
    assert service.set_only(conn, boss, ids[0], ["nobody"]) == (False, text.CREW_NO_USER)
    _crew(conn, "temper", ["钢化"])
    assert service.set_only(conn, boss, ids[0], ["temper"]) == (True, "JX260801004.1 只给 temper。")
    assert service.set_only(conn, boss, ids[0], []) == (True, "JX260801004.1 回到按工序分。")


def test_opening_a_sheet_gives_the_manifest_layers_and_only_its_own_page_images(conn, tmp_path) -> None:
    from bll.shop import pages, service

    sheet, task = _released(conn, pending_drawing=True)
    boss = access.viewer(conn, ADMIN)
    worker = _crew(conn, "temper", ["钢化"])
    opened = service.open_sheet(conn, worker, sheet.id)
    assert opened["layers"] == FLOW + ["排单"] and opened["writable"] == ["钢化"]
    assert opened["manifest"]["drawings"] == [] and opened["head"]["rev"] == 1
    assert len(service.open_sheet(conn, boss, sheet.id)["manifest"]["drawings"]) == 1
    data = b"\x89PNG fake page"
    sha = pages.keep_local(data)
    assert pages.local_path(sha).read_bytes() == data and pages.keep_local(data) == sha
    assert service.page_path(conn, worker, sheet.id, sha) == (None, pages.NOT_HERE)        # 不在这张单的清单里
    assert service.page_path(conn, worker, sheet.id, "b" * 64) == (None, pages.NOT_HERE)   # 还等排单的人点过的图纸页
    assert service.page_path(conn, worker, 999, sha) == (None, text.NO_SHEET)
    assert pages.put(sha)[1] == pages.NO_CLOUD                                             # 测试里没有云存储
    who = service.me(conn, _who("temper"))
    assert who["enabled"] and who["ready"] and who["steps"] == ["钢化"] and who["poll_s"] == 4
    conn.execute("DROP TABLE shop_crew")
    assert service.me(conn, _who("temper")) == {"enabled": False, "ready": False, "why": text.MISSING}
