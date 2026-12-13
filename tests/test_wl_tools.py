"""中融订单处理 Agent 的四个明言AI 工具（2026-12-10，助手内走全流程的最后一批）。

- `wl_classify_package`：补单 / 送检 / 常规（纯函数，`bll/parsers/wl_settle.py`）；
- `wl_supplement_lookup`：补单按玻璃编号在一单的提料单快照里反查原单（只读，不瞎连）；
- `wl_settlement_check`：结算四样查缺（合同 6.2 条，按文件名）；
- `wl_price_draft`：按卓创 B 出《价格确认书（草案）》xlsx 到数据盘 exports（写文件不写库，不弹确认卡）。

全部零联网；db 用 `tests/inbox_builders` 的临时 SQLite。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
import yaml  # noqa: E402

from bll.ai import biz_tools  # noqa: E402
from bll.ai.tools import TOOL_GROUPS, TOOLS  # noqa: E402
from bll.ai.tool_names import tool_name_zh  # noqa: E402
from tests.inbox_builders import add_file, add_order, new_db  # noqa: E402

SNAP = json.dumps({"kind": "glass_takeoff", "fields": {}, "lines": [
    {"seq": 1, "glass_no": "BL01", "product_config": "6Low-E+16A+6mm钢化中空玻璃", "qty_total": 80},
    {"seq": 2, "glass_no": "BL02", "product_config": "6Low-E+16A+6mm钢化中空玻璃", "qty_total": 2},
]}, ensure_ascii=False)


# ---------------------------------------------------------------- 分类（纯函数）

def test_classify_supplement():
    assert biz_tools.wl_classify_package(None, {"takeoff_no": "ZQWL-BLT-321", "application": "2B#（破损玻璃补单）"}) and "补单" in biz_tools.wl_classify_package(None, {"takeoff_no": "ZQWL-BLT-321", "application": "2B#（破损玻璃补单）"})
    assert "补单" in biz_tools.wl_classify_package(None, {"takeoff_no": "ZQWL-BLT-423", "application": "2C#破损玻璃"})
    assert "送检" in biz_tools.wl_classify_package(None, {"takeoff_no": "ZQWL-BLT003", "application": "送检"})


def test_classify_regular():
    assert "常规" in biz_tools.wl_classify_package(None, {"takeoff_no": "ZQWL-BLT-101", "application": "1A#1F~6F"})
    # 阳台栏杆 BLT-YT-003 归一后不撞送检的 003
    assert "常规" in biz_tools.wl_classify_package(None, {"takeoff_no": "ZQWL-BLT-YT-003", "application": "1A#塔楼阳台栏杆"})


# ---------------------------------------------------------------- 结算清单

def test_settlement_check(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    add_file(conn, oid, "正奇未来城项目材料采购合同.pdf", doc_kind="contract")
    add_file(conn, oid, "玻璃提料单.xls", doc_kind="glass_takeoff")
    said = biz_tools.wl_settlement_check(conn, {"order_id": oid})
    assert "缺 增补协议、送货单、供货明细表" in said
    assert "原件与否" in said
    add_file(conn, oid, "补充协议01.pdf", doc_kind="contract")
    add_file(conn, oid, "送货单.xls", doc_kind="other")
    add_file(conn, oid, "供货明细表.xls", doc_kind="other")
    said = biz_tools.wl_settlement_check(conn, {"order_id": oid})
    assert "缺 无" in said


# ---------------------------------------------------------------- 补单反查

def test_supplement_lookup_hit_and_miss(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    fid = add_file(conn, oid, "ZQWL-BLT-101 提料单.xls", doc_kind="glass_takeoff")
    conn.execute("UPDATE files SET parsed_json = ? WHERE id = ?", (SNAP, fid))
    conn.commit()
    said = biz_tools.wl_supplement_lookup(conn, {"order_id": oid, "glass_nos": ["BL01"]})
    assert "BL01" in said and "80 块" in said
    said = biz_tools.wl_supplement_lookup(conn, {"order_id": oid, "glass_nos": ["BL99"]})
    assert "没找到" in said


# ---------------------------------------------------------------- 调价草案

@pytest.fixture
def pricing_cfg():
    cfg = yaml.safe_load((ROOT / "config" / "pricing.example.yaml").read_text(encoding="utf-8"))
    return cfg


def test_price_draft_writes_file(tmp_path, monkeypatch, pricing_cfg):
    from bll import config as config_mod
    from bll.ai import role_gate

    monkeypatch.setattr(config_mod, "load_pricing_config", lambda: pricing_cfg)
    monkeypatch.setattr(role_gate, "deny", lambda key, tail="": "")
    monkeypatch.setattr(biz_tools, "_price_allowed", lambda: "")

    said = biz_tools.wl_price_draft(None, {"order_date": "2025-11-18", "b_per_crate": 69})
    assert "触发调价" in said and "已存到" in said
    assert "需人工在卓创资讯网核对确认后生效" in said
    path = Path(said.split("已存到 ")[1].split("。")[0])
    assert path.is_file()
    from openpyxl import load_workbook

    ws = load_workbook(path).active
    assert [ws[f"{c}7"].value for c in "DEFGH"] == [328, -220, 18, -11.6471, 316.35]


def test_price_draft_not_triggered(tmp_path, monkeypatch, pricing_cfg):
    from bll import config as config_mod
    from bll.ai import role_gate

    monkeypatch.setattr(config_mod, "load_pricing_config", lambda: pricing_cfg)
    monkeypatch.setattr(role_gate, "deny", lambda key, tail="": "")
    monkeypatch.setattr(biz_tools, "_price_allowed", lambda: "")

    said = biz_tools.wl_price_draft(None, {"order_date": "2026-03-11", "b_per_crate": 76})
    assert "未触发调价" in said and "价格调回原合同价" in said


# ---------------------------------------------------------------- 登记与名册

def test_tools_registered_and_named():
    assert TOOLS["wl_classify_package"].readonly is True
    assert TOOLS["wl_supplement_lookup"].readonly is True
    assert TOOLS["wl_settlement_check"].readonly is True
    assert TOOLS["wl_price_draft"].readonly is False and TOOLS["wl_price_draft"].asks is False
    assert "wl_classify_package" in TOOL_GROUPS["orders"][2]
    assert "wl_supplement_lookup" in TOOL_GROUPS["orders"][2]
    assert "wl_settlement_check" in TOOL_GROUPS["orders"][2]
    assert "wl_price_draft" in TOOL_GROUPS["pricing"][2]
    for name in ("wl_classify_package", "wl_supplement_lookup", "wl_settlement_check", "wl_price_draft"):
        assert tool_name_zh(name) and "wl_" not in tool_name_zh(name), name
