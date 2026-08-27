"""导出模块测试：带价版 vs 下车间无价版、Excel 惯例、AI 工具的权限分支。"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.store import db


def _seed(tmp_path) -> "sqlite3.Connection":  # noqa: F821
    conn = db.connect(str(tmp_path / "export.db"))
    conn.execute("INSERT INTO material_lists(project_name, has_price, sheet_count)"
                 " VALUES('某项目', 1, 2)")
    rows = [
        ("1-玻璃单", 1, "BL-101", "8超白+1.9PVB", 1736.0, 4653.8, 1, 8.079, 8.079, 570.0,
         "BLJG-101", "FKJG-101", ""),
        ("1-玻璃单", 2, "BL-102", "8超白+1.9PVB", 1615.0, 4653.8, 2, 7.520, 15.040, 570.0,
         "BLJG-102", "-", "异形见图纸"),
        ("2-南楼首层", 1, "BL-201", "12超白彩釉", 1736.0, 3762.0, 1, 6.531, 6.531, 610.0,
         "BLJG-201", "BLJG-201", ""),
    ]
    for r in rows:
        conn.execute(
            "INSERT INTO material_lines(material_list_id, sheet_name, seq, glass_no,"
            " product_config, width_mm, height_mm, qty, piece_area_m2, total_area_m2,"
            " unit_price, drawing_no, frame_drawing_no, remark)"
            " VALUES(1,?,?,?,?,?,?,?,?,?,?,?,?,?)", r)
    conn.execute("INSERT INTO task_sheets(task_no, customer, project_name, total_qty,"
                 " total_area_m2) VALUES('JX260801004.1','某客户','某项目',2,6.44)")
    conn.commit()
    return conn


def _read_sheet(path: Path):
    from openpyxl import load_workbook

    wb = load_workbook(str(path))
    return wb


def test_priced_export_has_price_column(tmp_path) -> None:
    from bll.exports import export_material_list

    conn = _seed(tmp_path)
    out = export_material_list(conn, with_price=True, out_path=tmp_path / "带价.xlsx")
    conn.close()
    wb = _read_sheet(out)
    assert set(wb.sheetnames) == {"1-玻璃单", "2-南楼首层"}
    header = [c.value for c in wb["1-玻璃单"][1]]
    assert "单价" in header
    row2 = [c.value for c in wb["1-玻璃单"][2]]
    assert 570.0 in row2


def test_plain_export_never_has_price(tmp_path) -> None:
    """下车间提料分单：无论权限，恒不含单价列（视图属性）。"""
    from bll.exports import export_material_list

    conn = _seed(tmp_path)
    out = export_material_list(conn, with_price=False, out_path=tmp_path / "分单.xlsx")
    conn.close()
    wb = _read_sheet(out)
    for name in wb.sheetnames:
        header = [c.value for c in wb[name][1]]
        assert "单价" not in header
        for row in wb[name].iter_rows(min_row=2, values_only=True):
            assert 570.0 not in row and 610.0 not in row


def test_excel_conventions(tmp_path) -> None:
    """公司踩坑：色值必须 8 位（否则 WPS 渲染透明）、表头冻结、列宽已设。

    列分组（outline）本导出没用，故不涉及 max_outline 坑——实现里留了注释警示。
    """
    from bll.exports import export_material_list

    conn = _seed(tmp_path)
    out = export_material_list(conn, with_price=True, out_path=tmp_path / "惯例.xlsx")
    conn.close()
    wb = _read_sheet(out)
    ws = wb["1-玻璃单"]
    assert ws.freeze_panes == "A2"
    fill = ws["A1"].fill.fgColor.rgb
    assert isinstance(fill, str) and len(fill) == 8, f"色值必须 8 位，实得 {fill!r}"
    font_color = ws["A1"].font.color.rgb
    assert isinstance(font_color, str) and len(font_color) == 8
    assert ws.column_dimensions["A"].width >= 10


def test_export_empty_raises_chinese(tmp_path) -> None:
    from bll.exports import export_material_list

    conn = db.connect(str(tmp_path / "empty.db"))
    with pytest.raises(ValueError) as ei:
        export_material_list(conn, with_price=False, out_path=tmp_path / "空.xlsx")
    conn.close()
    assert "没有料单明细" in str(ei.value)


def test_sheet_name_sanitized(tmp_path) -> None:
    from bll.exports import _safe_sheet_name

    assert _safe_sheet_name("a/b:c*d?e[f]g") == "a_b_c_d_e_f_g"
    assert len(_safe_sheet_name("表" * 40)) == 31
    assert _safe_sheet_name("  ") == "Sheet"


def test_task_sheet_export(tmp_path) -> None:
    from bll.exports import export_task_sheets

    conn = _seed(tmp_path)
    out = export_task_sheets(conn, out_path=tmp_path / "任务单.xlsx")
    conn.close()
    wb = _read_sheet(out)
    header = [c.value for c in wb[wb.sheetnames[0]][1]]
    assert "任务单号" in header and "单价" not in header


def test_ai_tool_price_gate(tmp_path, monkeypatch) -> None:
    """AI 导出工具：无看价权限时拒绝带价版并给中文指引，无价版照常。"""
    import bll.ai.tools as tools_mod

    conn = _seed(tmp_path)
    monkeypatch.setattr("bll.exports.export_root", lambda: tmp_path)

    # 打桩一个"无看价权限"的账号模块
    import types

    fake = types.ModuleType("bll.auth.service")
    fake.can_see_price = lambda cfg=None: False
    monkeypatch.setitem(sys.modules, "bll.auth.service", fake)

    out = tools_mod.TOOLS["export_material_list"].handler(conn, {"with_price": True})
    assert "没有查看价格的权限" in out
    out2 = tools_mod.TOOLS["export_material_list"].handler(conn, {"with_price": False})
    assert "提料分单" in out2 and "不含价格" in out2

    fake.can_see_price = lambda cfg=None: True
    out3 = tools_mod.TOOLS["export_material_list"].handler(conn, {"with_price": True})
    assert "带单价料单" in out3
    conn.close()


def test_ai_tool_is_write_op() -> None:
    """导出会写文件 → 必须是写操作（走确认卡片）。"""
    from bll.ai.tools import TOOLS

    assert not TOOLS["export_material_list"].readonly
    assert not TOOLS["export_task_sheets_csv"].readonly
