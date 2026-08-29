"""单据导出：料单 / 提料分单（下车间版）/ 任务单 → xlsx 或 CSV。

价格口径（两道闸，别混）：
1. **视图属性**：提料分单是"下车间版"，按定义就不含单价与金额——不论谁导出、什么权限，
   一律不出价格列（真实业务里分单就是把带价料单删掉单价列做出来的）；
2. **账号权限**：带价版要求账号能看价格（bll.auth.service.can_see_price）；单机模式缺省可见。
调用方要显式指定 with_price，本模块不替调用方猜。

Excel 惯例（公司踩坑，见 CLAUDE.md 铁律 8）：
- 颜色值必须 8 位（FF 前缀），否则 WPS 渲染成透明；
- 列分组必须设 max_outline=1，否则 WPS/Excel 判文件损坏；
- openpyxl 不可用时降级 CSV（utf-8-sig，Excel/WPS 打开中文不乱码）。
"""

from __future__ import annotations

import csv
import io
import sqlite3
from datetime import datetime
from pathlib import Path

from bll.config import load_app_config

# 表头底色与字色（8 位 ARGB；工控绿黑的表头绿）
_HEADER_FILL = "FF0C1422"
_HEADER_FONT = "FF53E7A6"

_MATERIAL_COLUMNS_PRICED = (
    ("seq", "序号"), ("glass_no", "玻璃编号"), ("product_config", "玻璃配置"),
    ("width_mm", "宽度W(mm)"), ("height_mm", "高度H(mm)"), ("qty", "数量(块)"),
    ("piece_area_m2", "单件面积(m2)"), ("total_area_m2", "总面积(m2)"),
    ("unit_price", "单价"), ("drawing_no", "玻璃加工图编号"),
    ("frame_drawing_no", "副框加工图编号"), ("remark", "备注"),
)
# 下车间版：删掉单价列（与真实提料分单一致）
_MATERIAL_COLUMNS_PLAIN = tuple(
    c for c in _MATERIAL_COLUMNS_PRICED if c[0] != "unit_price"
)


def export_root() -> Path:
    """导出目录。设置页可改（用户反馈第 15 条），留空则用 `<data_root>/exports`。

    **全项目唯一的导出目录真值源**——`bll/exports_docx.py` 与格式页都调这个函数。
    2026-08-29 之前 exports_docx 里另写了一份同样的逻辑，改设置只会对一半导出生效。
    """
    from bll.config import load_paths_config

    try:
        custom = str((load_paths_config() or {}).get("export_root") or "").strip()
    except Exception:  # noqa: BLE001 - 配置坏了用默认，不让导出瘫掉
        custom = ""
    if custom:
        out = Path(custom)
    else:
        root = Path(str(load_app_config().get("data_root") or "D:/明之言ERPF系统_data"))
        out = root / "exports"
    out.mkdir(parents=True, exist_ok=True)
    return out


def export_root_writable() -> tuple[bool, str]:
    """导出目录当下能不能写。设置页保存前先问这个——选到断了的网络盘/只读 U 盘时
    要当场说清楚，而不是等用户点导出才失败（铁律 6）。"""
    try:
        out = export_root()
    except OSError as exc:
        return False, f"这个目录建不出来：{exc}"
    probe = out / ".erpf_write_test"
    try:
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        return False, f"这个目录写不进去（{exc}）。换一个本机目录试试。"
    return True, str(out)


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def export_material_list(
    conn: sqlite3.Connection,
    *,
    with_price: bool,
    material_list_id: int | None = None,
    out_path: str | Path | None = None,
) -> Path:
    """导出料单。with_price=False 即下车间提料分单（无单价列）。

    with_price=True 时调用方必须已确认账号有看价权限（本模块不做鉴权，只忠实执行）。
    """
    columns = _MATERIAL_COLUMNS_PRICED if with_price else _MATERIAL_COLUMNS_PLAIN
    sql = (
        "SELECT sheet_name, " + ", ".join(c[0] for c in columns) +
        " FROM material_lines"
    )
    params: list = []
    if material_list_id is not None:
        sql += " WHERE material_list_id = ?"
        params.append(material_list_id)
    sql += " ORDER BY id"
    rows = [dict(r) for r in conn.execute(sql, params)]
    if not rows:
        raise ValueError("库里没有料单明细可导出")

    kind = "料单带单价" if with_price else "提料单-分单"
    if out_path is None:
        out_path = export_root() / f"{kind}_{_stamp()}.xlsx"
    return _write_sheets(rows, columns, Path(out_path), title=kind)


def export_task_sheets(
    conn: sqlite3.Connection,
    *,
    keyword: str = "",
    out_path: str | Path | None = None,
) -> Path:
    """导出生产任务单单头清单（任务单本身不含价格，无权限分支）。"""
    columns = (
        ("task_no", "任务单号"), ("quality_grade", "质量等级"), ("customer", "客户名称"),
        ("project_name", "项目名称"), ("salesman", "业务员"), ("order_date", "制单日期"),
        ("delivery_date", "交货日期"), ("packaging", "包装方式"),
        ("product_name", "产品名称"), ("total_qty", "数量"), ("total_area_m2", "面积㎡"),
    )
    sql = "SELECT 'default' AS sheet_name, " + ", ".join(c[0] for c in columns) + " FROM task_sheets"
    params: list = []
    if keyword:
        sql += " WHERE task_no LIKE ? OR customer LIKE ? OR project_name LIKE ?"
        params = [f"%{keyword}%"] * 3
    sql += " ORDER BY task_no"
    rows = [dict(r) for r in conn.execute(sql, params)]
    if not rows:
        raise ValueError("没有匹配的任务单可导出")
    if out_path is None:
        out_path = export_root() / f"生产任务单_{_stamp()}.xlsx"
    return _write_sheets(rows, columns, Path(out_path), title="生产任务单")


def _write_sheets(rows: list[dict], columns: tuple, out_path: Path, *, title: str) -> Path:
    """按 sheet_name 分表写 xlsx；openpyxl 不可用则降级单文件 CSV。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        return _write_csv(rows, columns, out_path.with_suffix(".csv"))

    wb = Workbook()
    wb.remove(wb.active)
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(str(r.get("sheet_name") or title), []).append(r)

    header_fill = PatternFill("solid", fgColor=_HEADER_FILL)   # 8 位色值（铁律 8）
    header_font = Font(color=_HEADER_FONT, bold=True)
    for name, items in groups.items():
        ws = wb.create_sheet(_safe_sheet_name(name))
        ws.append([zh for _key, zh in columns])
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
        for item in items:
            ws.append([item.get(key) for key, _zh in columns])
        ws.freeze_panes = "A2"
        for i, (_key, zh) in enumerate(columns, start=1):
            width = max(10, min(42, len(zh) * 2 + 4))
            ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = width
        # 注：本导出不使用列分组（outline），故不涉及铁律 8 的 max_outline 坑。
        # 日后若给某几列加 outline_level 折叠，必须同时设 column_dimensions.max_outline = 1，
        # 否则 WPS/Excel 会判文件损坏。
    wb.save(str(out_path))
    return out_path


def _write_csv(rows: list[dict], columns: tuple, out_path: Path) -> Path:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["工作表", *[zh for _key, zh in columns]])
    for r in rows:
        writer.writerow([r.get("sheet_name", ""), *[r.get(key) for key, _zh in columns]])
    out_path.write_text(buf.getvalue(), encoding="utf-8-sig")   # 中文不乱码（铁律 7）
    return out_path


def _safe_sheet_name(name: str) -> str:
    """Excel 工作表名限制：≤31 字符且不含 : \\ / ? * [ ]。"""
    cleaned = "".join("_" if ch in r':\/?*[]' else ch for ch in name).strip() or "Sheet"
    return cleaned[:31]
