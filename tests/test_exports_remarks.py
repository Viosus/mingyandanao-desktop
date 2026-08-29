"""导出必须带备注（用户反馈第 19 条的验收单）。

用户原话：「备注是整个环节中最重要的一环，所有的读表格、读图、核对很大程度上
就是为了备注不要出错」。而 2026-08-29 实测当时的导出：

- 任务单导出只有 11 列单头，**没有 remark_raw**——库里 380 张有 364 张带备注；
- `task_lines.process_req`（1653 行里 1169 行有加工要求）**一列都不导**；
- 料单导出有「备注」列但库里全空，且**表尾备注根本没入过库**——
  「待现场复尺、尺寸无误后方可下单!」这条**下生产的闸门条件**在交付件里消失了。

所以这份测试盯的不是「代码跑通了」，而是**打开导出的文件，备注在不在里面**。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import exports  # noqa: E402
from bll.store import db, stores  # noqa: E402
from schemas.order import MaterialLine, MaterialList, MaterialSheet, TaskLine, TaskSheet  # noqa: E402

openpyxl = pytest.importorskip("openpyxl")

_GATE = "备注：待现场复尺、尺寸无误后方可下单!"
_REMARK = "中空：充氩气、黑色结构胶。\n包装：木箱、竖片"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def _seed_task_sheet(conn) -> None:
    ts = TaskSheet(
        task_no="JX260813001.1", customer="山东冠鲁", project_name="歇甲庄村A地块",
        product_name="8超白+1.9PVB+8超白", remark_raw=_REMARK,
        process_flow=["切割", "磨边", "中空", "包装"],
        lines=[TaskLine(seq=1, glass_no="A-1", width_mm=1200, height_mm=2400, qty=2,
                        process_req="图号：BLJG-201，四角R10"),
               TaskLine(seq=2, glass_no="A-2", width_mm=900, height_mm=1800, qty=1)],
    )
    stores.save_task_sheet(conn, ts)
    conn.commit()


def _seed_material_list(conn) -> None:
    ml = MaterialList(
        project_name="歇甲庄村A地块", has_price=False,
        sheets=[MaterialSheet(
            sheet_name="1-玻璃单", notes=[_GATE],
            lines=[MaterialLine(seq=1, glass_no="A-1", product_config="8超白",
                                width_mm=1200, height_mm=2400, qty=2)])],
    )
    stores.save_material_list(conn, ml)
    conn.commit()


# ---------------------------------------------------------------- 任务单

def test_task_sheet_export_carries_remark_and_flow(conn, tmp_path) -> None:
    """单头必须有「备注/加工要求」与「工艺流程」两列，且内容是原文。"""
    _seed_task_sheet(conn)
    out = exports.export_task_sheets(conn, out_path=tmp_path / "任务单.xlsx")

    wb = openpyxl.load_workbook(out)
    ws = wb["任务单"]
    header = [c.value for c in ws[1]]
    assert "备注/加工要求" in header, f"任务单导出没有备注列：{header}"
    assert "工艺流程" in header

    row = {header[i]: ws.cell(row=2, column=i + 1).value for i in range(len(header))}
    assert row["备注/加工要求"] == _REMARK, "备注不是原文（一个字都不许改）"
    assert row["工艺流程"] == "切割→磨边→中空→包装"


def test_task_sheet_export_carries_line_process_req(conn, tmp_path) -> None:
    """逐片的加工要求（图号在这里）必须导出——它是任务单↔图纸的连接键。"""
    _seed_task_sheet(conn)
    out = exports.export_task_sheets(conn, out_path=tmp_path / "任务单.xlsx")

    wb = openpyxl.load_workbook(out)
    assert "明细" in wb.sheetnames, f"没有明细表：{wb.sheetnames}"
    ws = wb["明细"]
    header = [c.value for c in ws[1]]
    assert "加工要求" in header
    col = header.index("加工要求") + 1
    values = [ws.cell(row=r, column=col).value for r in range(2, ws.max_row + 1)]
    assert any("BLJG-201" in str(v) for v in values), "明细里没有图号"
    # 没有加工要求的那一片留空——不许拿上一行的内容填充
    assert values.count(None) + values.count("") == 1


# ---------------------------------------------------------------- 料单

def test_material_sheet_notes_reach_the_database(conn) -> None:
    """表尾备注必须入库。之前解析出来了、核对规则也用了，唯独入库那步丢掉。"""
    _seed_material_list(conn)
    raw = conn.execute("SELECT notes_json FROM material_lists").fetchone()[0]
    assert raw, "表尾备注没有入库"
    assert json.loads(raw)["1-玻璃单"] == [_GATE]


def test_material_export_prints_the_gate_note_at_sheet_foot(conn, tmp_path) -> None:
    """下车间的提料分单，表尾必须印着那条闸门备注（真实分单就是这么排的）。"""
    _seed_material_list(conn)
    out = exports.export_material_list(conn, with_price=False,
                                       out_path=tmp_path / "分单.xlsx")
    wb = openpyxl.load_workbook(out)
    ws = wb["1-玻璃单"]
    tail = [ws.cell(row=r, column=1).value for r in range(2, ws.max_row + 1)]
    assert _GATE in tail, f"表尾没有闸门备注，A 列尾部是：{tail}"


def test_shop_floor_export_still_hides_price(conn, tmp_path) -> None:
    """加了备注不能顺手把价格漏出去——下车间版一律无单价（既有口径不许破）。"""
    _seed_material_list(conn)
    out = exports.export_material_list(conn, with_price=False,
                                       out_path=tmp_path / "分单.xlsx")
    wb = openpyxl.load_workbook(out)
    header = [c.value for c in wb["1-玻璃单"][1]]
    assert "单价" not in header


# ---------------------------------------------------------------- 回填

def test_backfill_fills_slots_and_seeds_templates(conn) -> None:
    """老库补齐：槽位回填 + 话术库播种，且**幂等**（跑两遍不翻倍）。"""
    from bll.remarks.backfill import backfill_all, backfill_remark_slots

    _seed_task_sheet(conn)
    said = backfill_all(conn)
    assert "备注槽位" in said and "话术库" in said

    raw = conn.execute("SELECT remark_slots_json FROM task_sheets").fetchone()[0]
    entries = json.loads(raw)
    assert [e["process"] for e in entries] == ["中空", "包装"]
    assert entries[0]["slots"], "中空那条一个槽位都没抽出来"

    n1 = conn.execute("SELECT COUNT(*) FROM remark_templates").fetchone()[0]
    assert n1 >= 2
    backfill_all(conn)
    n2 = conn.execute("SELECT COUNT(*) FROM remark_templates").fetchone()[0]
    assert n2 == n1, "重复回填把话术库灌成两份了"

    # 人工改过的槽位不许被后来的回填冲掉
    conn.execute("UPDATE task_sheets SET remark_slots_json = ?", ('[{"人工":"改过"}]',))
    conn.commit()
    backfill_remark_slots(conn)
    kept = conn.execute("SELECT remark_slots_json FROM task_sheets").fetchone()[0]
    assert json.loads(kept) == [{"人工": "改过"}]


def test_backfill_reports_missing_source_files_honestly(conn) -> None:
    """料单原文件没了就如实计数，不静默留空当作补过了（铁律 3）。"""
    from bll.remarks.backfill import backfill_material_notes

    conn.execute("INSERT INTO files(src_path, sha256, kind) VALUES(?,?,?)",
                 ("D:/根本不存在/料单.xls", "x" * 8, "material_list"))
    fid = conn.execute("SELECT id FROM files").fetchone()[0]
    conn.execute("INSERT INTO material_lists(file_id, project_name) VALUES(?,?)",
                 (fid, "缺文件的单"))
    conn.commit()

    stats = backfill_material_notes(conn)
    assert stats["missing"] == 1 and stats["filled"] == 0
