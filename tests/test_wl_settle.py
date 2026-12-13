"""中融订单处理 · 履约与结算层测试（2026-12-10）。

夹具全部内联、零联网。links.py 未改动（「补片」关联留待 DDL 窗口，
见 bll/parsers/wl_settle.py 模块底部注释），所以这里没有 links 语义锁定用例。
样例 xlsx 读回用例读的是仓库里的种子文件（同一笔改动一起落库）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bll.parsers.glass_takeoff import GlassTakeoff, TakeoffLine  # noqa: E402
from bll.parsers.wl_settle import (  # noqa: E402
    classify_takeoff,
    replace_tracking,
    settlement_checklist,
)


# ---------- 分类：补单 / 送检 / 常规 ----------

@pytest.mark.parametrize("no,app,disp,remark,want", [
    ("ZQWL-BLT-221", "", "", "", "补单"),           # 2A 系列
    ("BLT222", "", "", "", "补单"),                 # 编号写法不带连字符
    ("ZQWL-BLT-321", "", "", "", "补单"),           # 2B 系列
    ("ZQWL-BLT-326", "", "", "", "补单"),
    ("ZQWL-BLT-421", "", "", "", "补单"),           # 2C 系列
    ("ZQWL-BLT-422", "", "", "", "补单"),
    ("ZQWL-BLT-551", "1A#塔楼破损", "", "", "补单"),  # 1A 破损
    ("ZQWL-BLT-423", "2C#破损玻璃", "AZ", "", "补单"),  # 编号不在系列，靠应用部位
    ("ZQWL-BLT-424", "2C#工厂窗玻璃", "GC", "", "常规"),  # 工厂窗玻璃不是补单
    ("ZQWL-BLT-101", "1A#1F~6F", "AZ", "玻璃需均质处理", "常规"),
    ("ZQWL-BLT-202a", "2A#塔吊、人货梯", "AZ", "", "常规"),  # 202a 不是补单系列
    ("ZQWL-BLT-YT-003", "1A#塔楼阳台栏杆", "KF", "", "常规"),  # 阳台栏杆不是送检
    ("ZQWL-BLT003", "", "", "", "送检"),             # 送检样片
    ("ZQWL-BLT-003", "送检样片", "", "", "送检"),
    ("", "", "送检", "", "送检"),                    # 发运地格写送检
    ("", "", "", "送检", "送检"),                    # BLT003 的送检写在备注列
    ("", "", "", "", "常规"),                        # 什么都没有
])
def test_classify_takeoff(no, app, disp, remark, want):
    assert classify_takeoff(no, app, disp, remark) == want


def test_classify_supplement_before_sample():
    """补单系列优先于送检标记（锁顺序；同一单不会两个都中）。"""
    assert classify_takeoff("ZQWL-BLT-221", "", "", "送检") == "补单"


def test_classify_accepts_lists():
    """dispatch / remarks 传多行列表时拼起来判（冒烟统计逐行收集后整单判）。"""
    assert classify_takeoff("ZQWL-BLT003", "", ["", "送检"], ["", ""]) == "送检"
    assert classify_takeoff("ZQWL-BLT-101", "", ["AZ", "AZ"], ["", "玻璃需均质处理"]) == "常规"


def test_classify_broken_app_wins_over_normal_no():
    """应用部位写破损但编号不认识 → 补单（不瞎连到系列，但分类进补单）。"""
    assert classify_takeoff("ZQWL-BLT-999", "3A#破损玻璃", "AZ", "") == "补单"


# ---------- 结算清单 ----------

def test_checklist_all_present():
    names = ["正奇未来城项目材料采购合同（复印件）.pdf", "补充协议01（复印件）.pdf",
             "送货单20260413.pdf", "供货明细表202604.xlsx"]
    out = settlement_checklist(names)
    assert out["missing"] == []
    assert all(out["present"].values())
    assert "原件" in out["note"]


def test_checklist_nothing():
    out = settlement_checklist(["玻璃提料单.xls", "plot.log"])
    assert out["missing"] == ["材料合同", "增补协议", "送货单", "供货明细表"]
    assert not any(out["present"].values())


def test_checklist_partial_and_matched():
    out = settlement_checklist(["材料采购合同.pdf", "送货单原件.pdf", "别的.txt"])
    assert out["present"] == {"材料合同": True, "增补协议": False, "送货单": True, "供货明细表": False}
    assert out["missing"] == ["增补协议", "供货明细表"]
    assert out["matched"]["材料合同"] == ["材料采购合同.pdf"]
    assert out["matched"]["送货单"] == ["送货单原件.pdf"]


def test_checklist_keyword_variants():
    """增补协议 / 供货明细 两种写法都认；「原件」字样只算说明、不算判据。"""
    out = settlement_checklist(["增补协议(01).pdf", "供货明细202604.xlsx", "合同复印件.pdf"])
    assert out["present"]["增补协议"] and out["present"]["供货明细表"] and out["present"]["材料合同"]
    assert out["missing"] == ["送货单"]


# ---------- 补单追踪键 ----------

def _takeoff(no: str = "ZQWL-BLT-221", glass_nos=(("BL01",), ("BL05-1",), ("",))):
    return GlassTakeoff(source_file="x.xls", takeoff_no=no,
                        lines=[TakeoffLine(glass_no=g) for (g,) in glass_nos])


def test_replace_tracking_keys():
    out = replace_tracking(_takeoff())
    assert out["takeoff_no"] == "ZQWL-BLT-221"
    assert out["glass_nos"] == ["BL01", "BL05-1"]     # 空玻璃编号不算
    assert out["original_takeoff_nos"] == []          # 前缀无直接映射，不瞎连
    assert "反查" in out["note"] and "报缺" in out["note"]


def test_replace_tracking_empty_takeoff():
    out = replace_tracking(GlassTakeoff())
    assert out["takeoff_no"] == ""
    assert out["glass_nos"] == []
    assert out["original_takeoff_nos"] == []


# ---------- 出单模板种子：月份对账单样例 xlsx 读回 ----------

SAMPLE_XLSX = (ROOT / "docs" / "案例1-五局-正奇未来城" / "中融知识库种子"
               / "出单模板" / "月份对账单样例.xlsx")


def test_sample_statement_xlsx_reads_back():
    """openpyxl 读回样例：表头三样、29 行玻璃明细、合计 605 块 / 1563.28㎡、示例单价标注。"""
    assert SAMPLE_XLSX.is_file(), "样例 xlsx 没生成（docs/案例1-五局-正奇未来城/中融知识库种子/出单模板/）"
    wb = load_workbook(str(SAMPLE_XLSX), data_only=True)
    ws = wb["月份对账单"]
    # 表头：项目 / 供货单位 / 结算月
    assert "项目" in str(ws["A2"].value)
    assert "供货单位" in str(ws["C2"].value)
    assert "结算月" in str(ws["E2"].value)
    # 明细表头
    assert ws["A4"].value == "提料单编号"
    assert ws["F4"].value == "金额（元）"
    # 29 行玻璃明细（BLT-101 真值：32 行里序号 26~28 是空行，对账单只列 29 行玻璃）
    n = sum(1 for r in range(5, 34) if ws.cell(r, 1).value)
    assert n == 29
    # 首行真值：BL01 80 块、面积 161.295408、示例单价 120（6L+16A+6 卡槽原合同价）
    assert ws.cell(5, 1).value == "ZQWL-BLT-101"
    assert ws.cell(5, 3).value == 80
    assert ws.cell(5, 4).value == pytest.approx(161.295408)
    assert ws.cell(5, 5).value == 120
    # 合计：605 块、1563.28㎡
    assert ws.cell(34, 1).value == "合计"
    assert ws.cell(34, 3).value == 605
    assert ws.cell(34, 4).value == pytest.approx(1563.28, abs=0.01)
    # 说明区：示例单价待台账确认、发运 AZ
    notes = "".join(str(ws.cell(r, 1).value) for r in range(35, 40))
    assert "示例单价待台账确认" in notes
    assert "AZ" in notes
