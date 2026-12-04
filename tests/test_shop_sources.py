# -*- coding: utf-8 -*-
"""车间草稿本的两个来源（2026-12-02）：ERP 直读（`bll/erp_api/tasks.py` → `bll/shop/sources.from_erp`）与
已导入的任务单 PDF（`sources.from_pdf`），都归一成 `model.ShopTask`。

钉着的几条：
- 一张订单两张任务单逐格对；ERP 的 Length 是宽、Width 是高，没读反；流程里有合片那一道；
- `finished` 三种：True / False / 读不出是 None（不许当成没走完）；照未完工片数判，不照 `IsFinished`；
- 流程卡对到行照 `/StepCard/Line` 的 `SoLineId`，不照卡号的先后；子卡 P01 并到它那一片；问过的卡不再问；
- **读不出抛 `ErpError`、不交回空**；订单不存在是 `missing`、没审到生效是 `not_placed`；
- 号被 ERP 重发给另一张订单之后 `order_uid` 变了；单价金额哪儿都不带；
- 明细行认不出是哪张任务单的不交；任务单清单翻页取全；
- PDF：380 页的样例是 365 张任务单、跨页的并成一张、行键唯一、1653 行里 548 行读得出图号；
  同一张任务单从 PDF 读、灌进假 ERP 再读，内容对得上。
ERP 那一半全在假 ERP（`tests/erp_fake.py`，照 2026-12-02 在真 ERP 上探到的样子）上跑，零联网。
"""

from __future__ import annotations

import dataclasses
import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import clock  # noqa: E402
from bll.erp_api import approve, processes, tasks  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.shop import model, sources  # noqa: E402
from bll.store import db, order_ops, stores  # noqa: E402
from schemas.order import TaskLine, TaskSheet  # noqa: E402
from tests.erp_fake import URL, FakeErp  # noqa: E402
from tools import erp_task_probe  # noqa: E402

ORDER = "JX261201001"
TEMPERED = "8mm超白钢化"
INSULATED = "12mm超白双银Low-e钢化+12Ar(结)+12mm超白钢化"
LAM_WIP = "切割,磨边,钢化,夹层合片,夹层下架,中空,包装"
CUSTOMER = "嘉林建设集团有限公司"
PDF = ROOT / "samples" / "ReportServer.pdf"
needs_pdf = pytest.mark.skipif(not PDF.is_file(), reason="samples/ReportServer.pdf 不在（真实客户数据，不进 git）")


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _fake() -> FakeErp:
    """一张生效的订单：两行 8mm 钢化 + 一行中空（工艺流程里有合片）→ ERP 拆成 .1、.2 两张任务单。"""
    fake = FakeErp()
    fake.add_order(ORDER, [
        {"Item": "BL-01", "ItemID": 310, "ItemName": TEMPERED, "Length": 1200, "Width": 2400, "Num": 2,
         "WorkCnt": "层一 图号：BLJG-201", "Price": 88.5},
        {"Item": "BL-02", "ItemID": 310, "ItemName": TEMPERED, "Length": 900, "Width": 1800, "Num": 3},
        {"Item": "ZK-01", "ItemID": 2001, "ItemName": INSULATED, "Length": 1500, "Width": 2600, "Num": 1,
         "Wip": LAM_WIP, "WorkCnt": "图号：飞边FKJG-106J"},
    ], ctno="01169", ctname=CUSTOMER, project="尊御府", JHDate="2026-12-15 00:00:00", PackType="标准木箱",
        QltyMem="磨边：精磨四边；&钢化：打CCC标+代码；", QltyLevel="B")
    return fake


def _keys_and_values(obj, keys: set, values: list) -> None:
    if isinstance(obj, dict):
        for key, value in obj.items():
            keys.add(str(key))
            _keys_and_values(value, keys, values)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _keys_and_values(item, keys, values)
    else:
        values.append(obj)


# ---------------------------------------------------------------- ERP：归一

def test_two_tasks_of_one_order_are_normalized_cell_by_cell():
    fake = _fake()
    with _session(fake) as s:
        got = sources.from_erp(s, ORDER)
    assert (got.order_no, got.state, got.order_uid) == (ORDER, "ok", "20001")
    assert got.said == f"{ORDER} 有 2 张生产任务单。"
    first, second = got.tasks
    assert (first.task_no, second.task_no) == (f"{ORDER}.1", f"{ORDER}.2")
    assert (first.erp_uid, second.erp_uid) == ("2000101", "2000102")
    for task in got.tasks:                                     # 任务单上没有的几格回订单表头取
        assert (task.order_no, task.order_uid, task.source) == (ORDER, "20001", model.SOURCE_ERP)
        assert (task.customer, task.project) == (CUSTOMER, "尊御府")
        assert (task.delivery_date, task.packaging, task.quality) == ("2026-12-15", "标准木箱", "B")
        assert task.remark == "磨边：精磨四边；\n钢化：打CCC标+代码；"
        assert task.missing == [] and task.finished is False
    assert first.product == TEMPERED and first.flow == ["切割", "磨边", "钢化", "中空", "包装"]
    assert second.product == INSULATED

    a, b = first.rows
    assert (a.seq, a.glass_no, a.qty, a.area_m2) == (1, "BL-01", 2, 5.76)
    assert (a.process_req, a.flow_card_text, a.flow_cards()) == ("层一 图号：BLJG-201", "001,002", ["001", "002"])
    assert a.drawing_refs == ["BLJG-201"] and a.line_uid == "809001"
    assert (b.seq, b.glass_no, b.width_mm, b.height_mm, b.qty, b.area_m2) == (2, "BL-02", 900.0, 1800.0, 3, 4.86)
    assert b.flow_cards() == ["003", "004", "005"] and b.drawing_refs == [] and b.process_req == ""
    [c] = second.rows
    assert (c.seq, c.glass_no, c.qty, c.area_m2, c.flow_card_text) == (3, "ZK-01", 1, 3.9, "006")
    assert c.drawing_refs == ["飞边FKJG-106J"]
    keys = [r.row_key for t in got.tasks for r in t.rows]
    assert all(keys) and len(set(keys)) == 3


def test_width_is_the_erp_length_and_height_is_the_erp_width():
    fake = _fake()
    line = fake.lines[ORDER][0]
    assert (line["Length"], line["Width"]) == (1200.0, 2400.0)            # ERP 里：Length 宽、Width 高
    with _session(fake) as s:
        row = sources.from_erp(s, ORDER).tasks[0].rows[0]
    assert (row.width_mm, row.height_mm) == (1200.0, 2400.0)
    assert tasks.FIELD_MAP["line"]["width_mm"][0] == "Length" and tasks.FIELD_MAP["line"]["height_mm"][0] == "Width"


def test_the_flow_keeps_the_laminating_step_in_order():
    with _session(_fake()) as s:
        flow = sources.from_erp(s, ORDER).tasks[1].flow
    assert flow == LAM_WIP.split(",") and "夹层合片" in flow
    assert flow.index("钢化") < flow.index("夹层合片") < flow.index("中空")


def test_finished_is_true_false_or_unknown_never_guessed():
    fake = _fake()
    with _session(fake) as s:
        assert [t.finished for t in sources.from_erp(s, ORDER).tasks] == [False, False]
        fake.finish_task(f"{ORDER}.1")                                    # 未完工片数 0、完工片数 5
        got = sources.from_erp(s, ORDER).tasks
        assert [t.finished for t in got] == [True, False]
        assert fake.tasks_of(ORDER)[0]["IsFinished"] == "F"              # 真 ERP 上它不是「走完了流程」，不许拿它判
        fake.hide_task_state = True                                       # 清单上没有完工 / 未完工片数：照流程卡判
        assert [t.finished for t in sources.from_erp(s, ORDER).tasks] == [True, False]
        fake.no_cards = True                                              # 也没开卡：读不出，不是没走完
        got = sources.from_erp(s, ORDER).tasks
        assert [t.finished for t in got] == [None, None] and got[0].step_progress == {}


def test_step_progress_counts_pieces_from_the_flow_cards():
    fake = _fake()
    fake.task_progress[f"{ORDER}.1"] = {"切割": (5, 5), "磨边": (2, 5)}  # 前 5 片切完、前 2 片磨完
    with _session(fake) as s:
        first, second = sources.from_erp(s, ORDER).tasks
    assert first.step_progress["切割"] == {"done": 5, "total": 5}
    assert first.step_progress["磨边"] == {"done": 2, "total": 5}
    assert first.step_progress["钢化"] == {"done": 0, "total": 5} and first.finished is False
    assert second.step_progress["夹层合片"] == {"done": 0, "total": 1}  # 子卡 P01 与它那一片算一片


def test_cards_go_to_rows_by_the_order_line_not_by_their_numbers():
    fake = FakeErp()
    fake.add_order(ORDER, [
        {"Item": "A-1", "ItemID": 310, "ItemName": TEMPERED, "Length": 1400, "Width": 4410, "Num": 1, "LCKNo": "003"},
        {"Item": "A-2", "ItemID": 310, "ItemName": TEMPERED, "Length": 1377, "Width": 4410, "Num": 2,
         "LCKNo": "001,004"},
        {"Item": "A-3", "ItemID": 310, "ItemName": TEMPERED, "Length": 1420, "Width": 4410, "Num": 1, "LCKNo": "002"},
    ])
    tasks._CARD_LINES.clear()
    with _session(fake) as s:
        [task] = sources.from_erp(s, ORDER).tasks
        asked = fake.paths().count("/StepCard/Line")
        assert [r.flow_card_text for r in task.rows] == ["003", "001,004", "002"]
        assert asked == 4                                                 # 一片问一次：子卡 P01 跟着它那一片
        sources.from_erp(s, ORDER)
        assert fake.paths().count("/StepCard/Line") == asked              # 问过的记着，下一轮不再问
    assert model.split_no(f"{ORDER}.004P01") == (ORDER, "", "004")       # 子卡号按它那一片的卡号找


def test_a_failed_card_read_raises_with_the_reason():
    fake = _fake()
    with _session(fake) as s:
        fake.fail_cards_once = True
        with pytest.raises(ErpError) as err:
            sources.from_erp(s, ORDER)
        assert err.value.said.startswith(f"读不出 {ORDER} 的流程卡：")
        assert len(sources.from_erp(s, ORDER).tasks) == 2


def test_the_flows_of_several_glass_layers_merge_in_order():
    assert tasks._flows("切割,磨边,钢化,中空,包装|切割,磨边,钢化,外协镀膜,中空,包装") == [
        "切割", "磨边", "钢化", "外协镀膜", "中空", "包装"]
    assert tasks._flows("切割,磨边,打孔,钢化,均质,夹层合片,夹层下架,包装") == [
        "切割", "磨边", "打孔", "钢化", "均质", "夹层合片", "夹层下架", "包装"]
    assert tasks._flows("") == [] and tasks._flows("镀膜,切割|切割") == ["镀膜", "切割"]
    assert tasks._wiping("切割|T|||,钢化|T|||11.29-兰迪雷霆,夹层合片|F|||,中空|B|||") == [
        ("切割", "T"), ("钢化", "T"), ("夹层合片", "F"), ("中空", "B")]
    assert tasks.card_tail(f"{ORDER}.082P01", ORDER) == "082P01" and tasks.card_base("082P01") == "082"
    assert tasks.card_tail("JX999999999.001", ORDER) == ""


# ---------------------------------------------------------------- ERP：读不出、没有、没审、号被重发

def test_a_failed_read_raises_and_is_never_an_empty_answer():
    fake = _fake()
    with _session(fake) as s:
        fake.fail_tasks_once()
        with pytest.raises(ErpError) as err:
            sources.from_erp(s, ORDER)
        assert err.value.code == "http"
        fake.fail_tasks_once()
        assert approve.tasks_of(s, ORDER) == []                           # 审核那条路照旧吞掉、只是说不出来
        fake.fail_task_lines_once = True
        with pytest.raises(ErpError) as err:
            sources.from_erp(s, ORDER)
        assert err.value.said.startswith(f"读不出 {ORDER} 的任务单明细：")
        assert len(sources.from_erp(s, ORDER).tasks) == 2                 # 下一次就读得到了


def test_tasks_of_keeps_its_old_shape_and_order():
    with _session(_fake()) as s:
        got = approve.tasks_of(s, ORDER)
    assert got == [{"djno": f"{ORDER}.1", "item": TEMPERED, "pieces": 5, "wip": "切割,磨边,钢化,中空,包装"},
                   {"djno": f"{ORDER}.2", "item": INSULATED, "pieces": 1, "wip": LAM_WIP}]


def test_a_missing_order_and_an_unapproved_order_are_states_not_errors():
    fake = _fake()
    with _session(fake) as s:
        gone = sources.from_erp(s, "JX999999999")
        assert (gone.state, gone.tasks, gone.order_uid) == ("missing", [], "")
        assert gone.said == "ERP 里没有 JX999999999。"
        fake.drop_tasks(ORDER)                                            # 反审：订单还在，任务单没了
        back = sources.from_erp(s, ORDER)
    assert (back.state, back.tasks, back.order_uid) == ("not_placed", [], "20001")
    assert "没审到生效" in back.said


def test_a_number_the_erp_gave_to_another_order_comes_back_with_another_order_uid():
    fake = _fake()
    with _session(fake) as s:
        before = sources.from_erp(s, ORDER)
        new_id = fake.reissue(ORDER)
        after = sources.from_erp(s, ORDER)
    assert before.order_uid == "20001" and after.order_uid == str(new_id) != before.order_uid
    assert after.tasks[0].task_no == before.tasks[0].task_no              # 号一样
    assert after.tasks[0].order_uid != before.tasks[0].order_uid          # 内码不一样：是另一张单
    assert after.tasks[0].customer == "另一家客户" and after.tasks[0].rows[0].glass_no == "别人的-1"


def test_prices_never_come_back():
    fake = _fake()
    assert fake.lines[ORDER][0]["Price"] == 88.5 and fake.task_lines_of(ORDER)[0]["Price"] == 88.5
    with _session(fake) as s:
        read = tasks.read_order(s, ORDER)
        head = tasks.order_head(s, ORDER)
        raw = tasks.order_task_rows(s, ORDER)
    keys, values = set(), []
    _keys_and_values([dataclasses.asdict(read), head, raw], keys, values)
    assert not [k for k in keys if tasks.is_price_key(k)] and 88.5 not in values
    assert "Length" in keys and "DJID" in keys                             # 别的格照旧在
    assert not [k for part in tasks.FIELD_MAP for ks in tasks.FIELD_MAP[part].values()
                for k in ks if tasks.is_price_key(k)]                      # 映射里也不许有价的键


def test_lines_that_name_no_task_are_only_taken_when_there_is_one_task():
    fake = _fake()
    fake.task_ref_on_lines = False                                        # 明细行上只有订单号
    with _session(fake) as s:
        with pytest.raises(ErpError) as err:
            sources.from_erp(s, ORDER)
        assert "认不出是哪张任务单" in err.value.said
        fake.add_order("JX261201002", [{"Item": "A-1", "ItemID": 310, "ItemName": TEMPERED, "Length": 500,
                                        "Width": 600, "Num": 1}])
        only = sources.from_erp(s, "JX261201002")
    assert [r.glass_no for r in only.tasks[0].rows] == ["A-1"]


def test_task_lines_can_be_read_for_one_task_on_its_own():
    with _session(_fake()) as s:
        second = tasks.list_tasks(s, ORDER)[1]
        rows = tasks.task_lines(s, second)
    assert [(r["glass_no"], r["width_mm"], r["height_mm"], r["qty"]) for r in rows] == [("ZK-01", 1500.0, 2600.0, 1)]


def test_tasks_are_read_past_the_first_page():
    fake = FakeErp()
    fake.add_order(ORDER, [{"Item": f"P-{i}", "ItemID": 5000 + i, "ItemName": f"产品{i}", "Length": 500, "Width": 600,
                            "Num": 1} for i in range(23)])
    with _session(fake) as s:
        assert len(tasks.list_tasks(s, ORDER)) == 23
        assert fake.paths().count("/ProduceTask/List") == 1               # 回了总数：一次就够
        fake.task_page_cap, fake.task_list_total = 10, False              # 服务器一页只给 10 条、不说总数
        got = tasks.list_tasks(s, ORDER)
        assert [t["task_no"] for t in got] == [f"{ORDER}.{n}" for n in range(1, 24)]
        fake.task_paging = False                                          # 服务器不认翻页，每次交回全部
        assert len(tasks.list_tasks(s, ORDER)) == 23
        assert len(approve.tasks_of(s, ORDER)) == 23


def test_step_names_follow_the_erp_dictionary():
    with _session(FakeErp()) as s:
        names = tasks.step_names(s)
        order = processes.wip_order(s)
    assert names[:len(order)] == sorted(order, key=order.get)
    assert names[:3] == ["切割", "磨边", "切边"] and names[-2:] == ["防火", "外协钢化单片"]   # 没有先后的排在最后


def test_recent_orders_are_the_ones_opened_in_the_last_days():
    today = clock.now().date()
    fake = FakeErp()
    line = [{"Item": "A", "ItemID": 310, "ItemName": TEMPERED, "Length": 500, "Width": 600, "Num": 1}]
    fake.add_order("JX261201001", line, day=str(today - timedelta(days=1)))
    fake.add_order("JX261201002", line, day=str(today - timedelta(days=3)), placed="1")
    fake.add_order("JX260901003", line, day=str(today - timedelta(days=90)))
    with _session(fake) as s:
        assert tasks.recent_orders(s, 30) == ["JX261201001", "JX261201002"]
        assert tasks.recent_orders(s, 30, placed_only=True) == ["JX261201001"]
        assert tasks.recent_orders(s, 0) == [] and tasks.recent_orders(s, "x") == []


# ---------------------------------------------------------------- 只读探查

def test_the_probe_shows_key_names_and_types_but_no_values(tmp_path, capsys):
    fake = _fake()
    with _session(fake) as s:
        got = tasks.probe(s, ORDER)
    calls = {c["name"]: c for c in got["calls"]}
    assert calls["任务单"]["hints"]["Wip"] == "像工艺流程" and calls["任务单"]["keys"]["WWGNum"] == "int"
    lines = calls["任务单明细（按订单号）"]
    assert lines["ok"] and lines["count"] == 3
    assert lines["keys"]["Price"] == "***" and lines["keys"]["Length"] == "float"
    assert lines["hints"]["DJNo"] == "任务单号" and lines["hints"]["WorkCnt"] == "带图号"
    assert calls["任务单"]["count"] == 2 and calls["任务单"]["keys"]["Wip"] == "str"
    assert calls["任务单"]["top"] == {"success": "bool", "records": "list", "total": "int"}
    assert calls["订单抬头"]["hints"] == {"DJNo": "订单号", "DJDate": "像日期", "JHDate": "像日期"}
    assert not calls["任务单自己的明细"]["ok"] and "404" in calls["任务单自己的明细"]["error"]
    assert calls["流程卡"]["ok"] and calls["流程卡"]["hints"]["DJNo"] == "像流程卡号"
    assert calls["流程卡在哪一行"]["count"] == 1
    assert got["mapping"]["task"]["erp_uid"] == "Id" and got["mapping"]["line"]["process_req"] == "WorkCnt"
    assert got["mapping"]["card"]["steps"] == "Wiping" and got["mapping"]["card"]["so_line"] == "SoLineId"
    assert "PtID" in got["guessed"]["line"] and "DJNo" not in got["guessed"]["task"]
    dumped = json.dumps(got, ensure_ascii=False)
    assert "88.5" not in dumped and CUSTOMER not in dumped and "BL-01" not in dumped

    out = tmp_path / "probe.json"
    assert erp_task_probe.main([ORDER, "--out", str(out), "--recent-days", "30"],
                               open_session=lambda: _session(fake)) == 0
    said = capsys.readouterr().out
    assert "任务单明细（按订单号）" in said and "WorkCnt: str" in said and "/ProduceTask/List" in said
    assert "近 30 天的订单" in said and "88.5" not in said and CUSTOMER not in said and "BL-01" not in said
    saved = json.loads(out.read_text(encoding="utf-8"))
    assert {hit["url"] for hit in saved["front"]["urls"]} == {"/ProduceTask/List", "/SellOrder/TaskLine"}


# ---------------------------------------------------------------- 已导入的任务单 PDF（造的）

def _file(conn, name: str, at: str) -> int:
    cur = conn.execute("INSERT INTO files(src_path, kind, created_at) VALUES(?,?,?)", (name, "task_sheet_pdf", at))
    return int(cur.lastrowid)


def test_pages_of_one_task_merge_and_the_newest_file_wins(tmp_path):
    conn = db.connect(str(tmp_path / "t.db"))
    try:
        old, new = _file(conn, "旧.pdf", "2026-11-01 08:00:00"), _file(conn, "新.pdf", "2026-11-20 08:00:00")
        stores.save_task_sheet(conn, TaskSheet(
            page_no=1, task_no="JX261101001.1", customer="旧客户", product_name="6mm钢化", process_flow=["切割"],
            lines=[TaskLine(seq=1, glass_no="旧", width_mm=1, height_mm=2, qty=1, area_m2=0.01)]), file_id=old)
        stores.save_task_sheet(conn, TaskSheet(
            page_no=1, task_no="JX261101001.1", customer="新客户", project_name="一期", product_name="6mm钢化",
            process_flow=["切割", "磨边", "钢化"], delivery_date="2026-11-30", packaging="铁架", quality_grade="B",
            lines=[TaskLine(seq=2, glass_no="B", width_mm=1000, height_mm=2000, qty=3, area_m2=2.0,
                            process_req="图号：T-01/T-02", flow_card="001-003"),
                   TaskLine(seq=1, glass_no="", width_mm=None, height_mm=2000, qty=None, area_m2=2.0)]), file_id=new)
        stores.save_task_sheet(conn, TaskSheet(page_no=2, task_no="JX261101001.1", remark_raw="包装：铁架",
                                               lines=[TaskLine(seq=3, glass_no="C", width_mm=7.5, height_mm=8,
                                                               qty=60, area_m2=7.35)]), file_id=new)
        stores.save_task_sheet(conn, TaskSheet(page_no=3, lines=[TaskLine(seq=1, glass_no="没有号的页")]),
                               file_id=new)
        conn.commit()
        [task] = sources.from_pdf(conn)                                   # 没有任务单号的那一页不是一张任务单
        assert sources.from_pdf(conn, task_no="JX261101001.01")[0].task_no == "JX261101001.1"
        assert sources.from_pdf(conn, task_no="JX261101001.1.002")[0].task_no == "JX261101001.1"   # 流程卡号也找得到
        assert sources.from_pdf(conn, order_no="jx261101001")[0].task_no == "JX261101001.1"
        assert sources.from_pdf(conn, order_no="JX261101009") == [] and sources.from_pdf(conn, order_id=7) == []
    finally:
        conn.close()
    assert (task.task_no, task.order_no, task.order_uid) == ("JX261101001.1", "JX261101001", "local:0")
    assert (task.source, task.finished, task.erp_uid) == (model.SOURCE_PDF, None, "")
    assert (task.customer, task.project, task.quality, task.remark) == ("新客户", "一期", "B", "包装：铁架")
    assert task.flow == ["切割", "磨边", "钢化"] and task.delivery_date == "2026-11-30"
    assert [r.seq for r in task.rows] == [2, 1, 3]                         # 照页序接起来，不照订序排
    first, blank, big = task.rows
    assert first.area_m2 == 6.0 and first.drawing_refs == ["T-01", "T-02"] and first.flow_cards() == ["001", "002", "003"]
    assert (blank.width_mm, blank.qty, blank.area_m2) == (None, None, None)   # 缺一样就不算，一个数都不编
    assert big.area_m2 == 441.0                                            # 每片 7.35 × 60
    assert task.missing == ["rows[2].width_mm", "rows[2].qty", "rows[2].area_m2"]
    assert len({r.row_key for r in task.rows}) == 3 and not any(r.line_uid for r in task.rows)


# ---------------------------------------------------------------- 已导入的任务单 PDF（真样例）

_PDF_DB: dict = {}


@pytest.fixture
def pdf_conn(tmp_path_factory, monkeypatch):
    """样例那 380 页照真的导入一次（约半分钟），这份库这一个文件里的用例共用、只读。"""
    from bll.sources import importer

    if "path" not in _PDF_DB:
        folder = tmp_path_factory.mktemp("shop_pdf")
        monkeypatch.setattr(importer, "_archive_root", lambda: folder / "archive")
        conn = db.connect(str(folder / "pdf.db"))
        try:
            res = importer.import_file(conn, PDF, parse=True)
            conn.commit()
        finally:
            conn.close()
        assert res.ok and res.parsed, res.message
        _PDF_DB["path"] = str(folder / "pdf.db")
    conn = db.connect(_PDF_DB["path"])
    yield conn
    conn.close()


@needs_pdf
def test_the_imported_sample_is_365_tasks_with_unique_row_keys(pdf_conn):
    got = sources.from_pdf(pdf_conn)
    assert len(got) == 365 and len({t.task_no for t in got}) == 365        # 380 页，跨页的并成一张
    rows = [r for t in got for r in t.rows]
    assert len(rows) == 1653
    assert sum(1 for r in rows if r.drawing_refs) == 548                    # 加工要求里写着「图号」的那些行
    for task in got:
        keys = [r.row_key for r in task.rows]
        assert all(keys) and len(set(keys)) == len(keys), task.task_no
        assert task.source == model.SOURCE_PDF and task.finished is None and task.erp_uid == ""
        assert model.norm_task_no(task.task_no) == task.task_no
        assert task.order_no == task.task_no.rpartition(".")[0]
        assert task.order_uid.startswith("local:") and task.order_uid != "local:0"
    assert [t.task_no for t in got] == sorted((t.task_no for t in got),
                                              key=lambda no: (no.rpartition(".")[0], model.task_seq(no)))

    gold = next(t for t in got if t.task_no == "JX260801004.1")            # 第 4 页
    oid = order_ops.find_order(pdf_conn, "JX260801004")["id"]
    assert gold.order_uid == f"local:{oid}"
    assert (gold.customer, gold.product, gold.packaging, gold.quality) == ("北京孙建峰", "19mm超白钢化", "不需包装", "C")
    assert gold.flow == ["切割", "磨边", "打孔", "钢化", "包装"] and gold.delivery_date == "2026-08-08"
    assert [(r.seq, r.width_mm, r.height_mm, r.qty, r.area_m2) for r in gold.rows] == [
        (2, 989.5, 3259.0, 1, 3.22), (1, 989.5, 3259.0, 1, 3.22)]


@needs_pdf
def test_a_task_printed_over_three_pages_is_one_task(pdf_conn):
    [task] = sources.from_pdf(pdf_conn, task_no="JX260814015.1")           # 第 205～207 页，备注只印在最后一页
    assert [r.seq for r in task.rows] == [4, 1, 8, 9, 10, 7, 6, 3, 2, 5]
    assert task.remark.startswith("膜系：") and "夹层合片" in task.flow
    assert task.flow.index("钢化") < task.flow.index("夹层合片") < task.flow.index("中空")
    big = next(r for r in task.rows if r.seq == 10)
    assert (big.qty, big.area_m2) == (60, 441.0) and len(big.flow_cards()) == 60
    assert all(r.drawing_refs for r in task.rows)

    oid = order_ops.find_order(pdf_conn, "JX260814015")["id"]
    by_no = sources.from_pdf(pdf_conn, order_no="JX260814015")
    by_id = sources.from_pdf(pdf_conn, order_id=oid)
    assert [t.task_no for t in by_no] == [t.task_no for t in by_id] and task.task_no in [t.task_no for t in by_no]
    assert all(t.order_no == "JX260814015" for t in by_no)


@needs_pdf
def test_a_pdf_task_fed_to_the_fake_erp_reads_back_the_same(pdf_conn):
    [pdf] = sources.from_pdf(pdf_conn, task_no="JX260814015.1")
    assert "&" not in pdf.remark
    fake = FakeErp()
    fake.base_wip = ",".join(pdf.flow)
    fake.add_order(pdf.order_no, [
        {"FLine": r.seq, "Item": r.glass_no, "ItemID": 7001, "ItemName": pdf.product, "Length": r.width_mm,
         "Width": r.height_mm, "Num": r.qty, "ZMJ": r.area_m2, "WorkCnt": r.process_req, "LCKNo": r.flow_card_text}
        for r in pdf.rows], ctname=pdf.customer, project=pdf.project, JHDate=pdf.delivery_date,
        PackType=pdf.packaging, QltyLevel=pdf.quality, QltyMem="&".join(pdf.remark.split("\n")))
    with _session(fake) as s:
        [erp] = sources.from_erp(s, pdf.order_no).tasks
    assert erp.source == model.SOURCE_ERP and all(r.line_uid for r in erp.rows)
    assert [r.drawing_refs for r in erp.rows] == [r.drawing_refs for r in pdf.rows]
    # 两个来源各自的身份（订单内码、行内码）本来就不一样；除此之外的内容要一字不差
    erp.order_uid = pdf.order_uid
    for row in erp.rows:
        row.line_uid = ""
    assert model.content_hash(erp) == model.content_hash(pdf)
