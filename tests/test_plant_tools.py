# -*- coding: utf-8 -*-
"""明言AI「填设备参数」的三个工具（2026-11-15，`bll/ai/plant_tools.py`，工具组 `plant`）。

锁的：
- `plant_params` 列出哪几格还没填、第一批第二批、怎么问、path；记过的写「问卷」、知识库里写了的写「知识库」、
  答了「没有」的设备它的参数不再列；
- `plant_answer` 第一次新建那一页直接做（不弹卡）、之后改要弹卡，卡上逐格「原值 改成 新值」；
- `plant_backtest` 拿放了已制合同的单子按现在的参数逐片重判（刚记下、还没进存着的参数表的答案也算上），没有完单照实说；
- 组、中文名、岗位与「看不到公司知识库」那两道门都登记了。
库是临时 SQLite，不叫模型。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.ai import plant_tools as pt  # noqa: E402
from bll.ai import tools as T  # noqa: E402
from bll.ai.tool_names import tool_name_zh  # noqa: E402
from bll.inbox import plant_answers as pa  # noqa: E402
from bll.store.customer_overview import FINAL_CONTRACT_KIND  # noqa: E402
from tests.inbox_builders import add_file, add_material, add_order, new_db  # noqa: E402


def test_tools_are_registered_in_their_group_with_names_and_gates() -> None:
    names = ("plant_params", "plant_answer", "plant_backtest")
    assert T.TOOL_GROUPS["plant"][2] == names
    for n in names:
        assert n in T.TOOLS and T.group_of(n) == "plant"
        assert tool_name_zh(n) != n, "每个工具都要有中文名"
    assert T.TOOLS["plant_params"].readonly and T.TOOLS["plant_backtest"].readonly
    assert not T.TOOLS["plant_answer"].readonly
    assert T.TOOL_VIEW["plant_params"] == T.TOOL_VIEW["plant_answer"] == "kb.hidden"
    from bll.auth.features import GROUP_FEATURES

    assert GROUP_FEATURES["plant"] == "kb"


def test_params_list_what_is_missing_and_where_values_come_from(tmp_path) -> None:
    conn = new_db(tmp_path)
    got = json.loads(pt.plant_params(conn, {"batch": "1"}))
    assert got["问卷那一页"] == "还没建" and got["第一批还没填"] > 10
    rows = {r["path"]: r for r in got["参数"]}
    furnace = rows["equipment.temper_flat.params.max_long"]
    assert furnace["第几批"] == 1 and furnace["从哪来"] == "还没填" and furnace["怎么问"].endswith("？")
    assert "ccc.has_cert" in rows and "handling.max_weight_kg" in rows
    assert all(r["第几批"] == 1 for r in got["参数"])
    # 记两项：平钢化炉最长 22 米、没有水刀
    ok, _ = pa.save(conn, [{"path": "equipment.temper_flat.params.max_long", "value": "22米"},
                           {"path": "equipment.waterjet.present", "value": "没有"}])
    assert ok
    allrows = json.loads(pt.plant_params(conn, {"only_missing": False}))["参数"]
    by = {r["path"]: r for r in allrows}
    assert by["equipment.temper_flat.params.max_long"]["现在"] == "22000"
    assert by["equipment.temper_flat.params.max_long"]["从哪来"] == "问卷"
    assert by["equipment.waterjet.present"]["现在"] == "没有"
    assert not any(p.startswith("equipment.waterjet.params.") for p in by), "没有的设备不再问它的参数"
    only = json.loads(pt.plant_params(conn, {"device": "钢化", "only_missing": False}))["参数"]
    assert only and all("钢化" in r["名字"] for r in only)


def test_answer_creates_without_a_card_then_edits_need_one(tmp_path) -> None:
    conn = new_db(tmp_path)
    args = {"answers": [{"path": "equipment.laminating.params.max_weight_kg", "value": "10吨"}]}
    assert pt.plant_answer_asks(conn, args) is False, "第一次新建那一页：只新增，直接做"
    said = pt.plant_answer(conn, args)
    assert "夹胶线夹胶整片最重：10000 公斤" in said and said.endswith("已生效。")
    nxt = {"answers": [{"path": "equipment.laminating.params.max_weight_kg", "value": 8000}]}
    assert pt.plant_answer_asks(conn, nxt) is True, "那一页已经在了：改已有的要弹卡"
    told = pt.brief_plant_answer(conn, nxt)
    assert told.said == "往公司知识「本厂设备参数（问卷记下的）」里记 1 格。" and told.unit == "格"
    assert told.lines == ("夹胶线夹胶整片最重：10000 公斤 改成 8000 公斤",)
    assert pt.plant_answer(conn, {"answers": []}).startswith("参数缺失")


def test_backtest_without_done_orders_says_so(tmp_path) -> None:
    conn = new_db(tmp_path)
    assert pt.plant_backtest(conn, {}) == "最近 180 天没有放了已制合同的单子，没得回测。"


def test_backtest_rejudges_done_orders_with_fresh_answers(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn, order_no="JX260101001")
    fid = add_file(conn, oid, "料单.xls", doc_kind="material")
    add_material(conn, oid, fid, [("6钢", 1200, 2400), ("6钢", 2000, 8000)])
    add_file(conn, oid, "合同（已制）.xls", doc_kind=FINAL_CONTRACT_KIND)
    pa.save(conn, [{"path": "equipment.temper_flat.present", "value": "有"},
                   {"path": "equipment.temper_flat.params.max_long", "value": 6000},
                   {"path": "equipment.temper_flat.params.max_short", "value": 3000}])
    got = json.loads(pt.plant_backtest(conn, {}))
    assert got["看了几单"] == 1 and got["一共几片"] == 2
    flagged = got["判成外协、要确认、判断不了的片"]
    over = [r for r in flagged if "8000" in r["尺寸"]]
    assert over and over[0]["判成"] == "外协" and "平钢化炉：长边 8000 超过 6000" in over[0]["理由"]
    assert got["每种玻璃厂里做过的最大一片"]["钢化单片"]["最长边"] == 8000
    assert isinstance(got["缺的参数（几单用到了）"], dict)
