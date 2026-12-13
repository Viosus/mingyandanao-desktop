"""格式页的导出路：核对完的 ScanTable → Excel / Word / PDF / DXF，外加两条「原件 → DXF」。

2026-09-14 新增第三条 DXF 出口 `export_pdf_dxf`：**矢量 PDF 图纸 → DXF**。
它与前面几条不同——输入不是识别结果也不是照片，而是一份已经画好的矢量图，
所以它是唯一不经过「识别」的一条：PDF 里存的就是精确坐标，抽出来是等价变换。
口径与闸门见 `bll/dwg/pdf_vector.py` 文件头。

四条口径：

1. **只导勾选的行**。有 issue 的行 `selected` 恒 False（scan_table 的闸门），
   这里再数一遍并如实报「导出了 N 行、跳过了 M 行没勾选的」。
2. 目录走 `bll.exports.export_root()`（全项目唯一真值源，第 15 条的设置对它生效）；
   Excel 复用 `bll.exports._write_tables`（8 位色值与 max_outline 的坑都在那里
   填过了，铁律 8 不再踩第二遍）。
3. 每条出口成功后 `register_export` 登记档案——交付阶段的完成判定数的就是它。
4. 全部返回 (路径, 中文说明)，失败路径为空串，**不抛**（铁律 6）。

2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——Word / PDF 产物上「本表由视觉识别 + 逐格人工核对
产生」「（手写件识别·人工核对后）」那种署名删了（标题就叫「料单」），结果句后面「——有问题的行核对完才能勾」
「先逐格核对并勾选要入库的行」这类下一步删了。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from bll import clock, errtext
from bll.parsers.scan_table import COLUMNS, ScanTable


def _stamp() -> str:
    return clock.stamp()


def _selected_rows(table: ScanTable) -> tuple[list[list[str]], int]:
    rows = []
    skipped = 0
    for r in table.detail_rows:
        if not r.selected:
            skipped += 1
            continue
        rows.append([r.get(key) for key, _zh in COLUMNS])
    return rows, skipped


def _tally(n: int, skipped: int) -> str:
    said = f"共 {n} 行"
    if skipped:
        said += f"（另有 {skipped} 行没勾选、没导出）"
    return said


def _register(conn: sqlite3.Connection | None, path: str) -> None:
    if conn is None or not path:
        return
    from bll.store.stores import register_export

    register_export(conn, path)


def export_scan_xlsx(table: ScanTable, *, conn: sqlite3.Connection | None = None,
                     out_path: str | Path | None = None) -> tuple[str, str]:
    rows, skipped = _selected_rows(table)
    if not rows:
        return "", "没有勾选任何行，没什么可导出的。"
    from bll.exports import _write_tables, export_root

    out = Path(out_path) if out_path else export_root() / f"格式转换_{_stamp()}.xlsx"
    columns = tuple((key, zh) for key, zh in COLUMNS)
    items = [dict(zip([k for k, _ in COLUMNS], row)) for row in rows]
    try:
        written = _write_tables([("识别核对后", columns, items)], out)
    except OSError as exc:
        return "", f"Excel 写不出去:{errtext.said(exc)}"
    _register(conn, str(written))
    return str(written), f"已导出 Excel:{written.name}，{_tally(len(rows), skipped)}。"


def export_scan_docx(table: ScanTable, *, conn: sqlite3.Connection | None = None,
                     out_path: str | Path | None = None) -> tuple[str, str]:
    rows, skipped = _selected_rows(table)
    if not rows:
        return "", "没有勾选任何行，没什么可导出的。"
    try:
        from docx import Document
    except ImportError:
        return "", "没有安装 python-docx，出不了 Word；Excel/PDF/DXF 不受影响。"
    from bll.exports import export_root

    out = Path(out_path) if out_path else export_root() / f"格式转换_{_stamp()}.docx"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    doc.add_heading("料单", level=1)
    t = doc.add_table(rows=1, cols=len(COLUMNS))
    for i, (_key, zh) in enumerate(COLUMNS):
        t.rows[0].cells[i].text = zh
    for row in rows:
        cells = t.add_row().cells
        for i, value in enumerate(row):
            cells[i].text = value
    src = Path(table.source_path).name if table.source_path else "（未记录）"
    doc.add_paragraph(f"来源:{src}。")
    try:
        doc.save(str(out))
    except OSError as exc:
        return "", f"Word 写不出去:{errtext.said(exc)}"
    _register(conn, str(out))
    return str(out), f"已导出 Word:{out.name}，{_tally(len(rows), skipped)}。"


def export_scan_pdf(table: ScanTable, *, conn: sqlite3.Connection | None = None,
                    out_path: str | Path | None = None) -> tuple[str, str]:
    rows, skipped = _selected_rows(table)
    if not rows:
        return "", "没有勾选任何行，没什么可导出的。"
    from bll.exports import export_root
    from bll.formats.pdf_cn import render_table_pdf

    out = Path(out_path) if out_path else export_root() / f"格式转换_{_stamp()}.pdf"
    path, said = render_table_pdf(
        out, title="料单",
        headers=[zh for _key, zh in COLUMNS], rows=rows,
        footers=[f"来源:{Path(table.source_path).name if table.source_path else '未记录'}"])
    if not path:
        return "", said
    _register(conn, path)
    return path, f"{said}，{_tally(len(rows), skipped)}。"


def export_scan_dxf(table: ScanTable, *, conn: sqlite3.Connection | None = None,
                    out_path: str | Path | None = None) -> tuple[str, str]:
    """校对后的数据 → 标准编号图 DXF（复用 numbering_plan 的全套排版与中文字体）。"""
    from schemas.order import MaterialLine

    lines = []
    skipped = 0
    for r in table.detail_rows:
        if not r.selected:
            skipped += 1
            continue
        lines.append(MaterialLine(
            seq=r.index + 1, glass_no=r.get("glass_no"),
            product_config=r.get("product_config"),
            width_mm=r.number("width_mm"), height_mm=r.number("height_mm"),
            qty=int(r.number("qty") or 0) or None, remark=r.get("remark")))
    if not lines:
        return "", "没有勾选任何行，没什么可导出的。"

    from bll.dwg.numbering_plan import (
        format_skipped,
        spec_from_material_lines,
        write_numbering_dxf,
    )
    from bll.exports import export_root

    out = Path(out_path) if out_path else export_root() / f"格式转换编号图_{_stamp()}.dxf"
    spec, dropped = spec_from_material_lines(lines, title="玻璃编号图（手写件转换）",
                                             drawing_no="")
    if not spec.pieces:
        return "", "勾选的行里没有尺寸完整的，画不了编号图。" + format_skipped(dropped)
    try:
        written = write_numbering_dxf(
            spec, out, generated_at=clock.now().strftime("%Y-%m-%d %H:%M"))
    except (ValueError, OSError) as exc:
        return "", f"DXF 生成失败:{errtext.said(exc)}"
    _register(conn, str(written))
    said = f"已导出编号图 DXF:{Path(written).name}（{len(spec.pieces)} 片）"
    if dropped:
        said += "　" + format_skipped(dropped)
    if skipped:
        said += f"　另有 {skipped} 行没勾选、没画。"
    return str(written), said


def export_underlay_dxf(image_path: str | Path, *,
                        conn: sqlite3.Connection | None = None,
                        out_path: str | Path | None = None) -> tuple[str, str]:
    """原图作光栅底图嵌进 DXF（描图用；见 bll/dwg/raster_underlay.py 头部口径）。"""
    from bll.dwg.raster_underlay import write_underlay_dxf
    from bll.exports import export_root

    out = Path(out_path) if out_path else export_root() / f"手写图打底_{_stamp()}.dxf"
    path, said = write_underlay_dxf(image_path, out)
    if path:
        _register(conn, path)
    return path, said


def export_pdf_dxf(pdf_path: str | Path, *,
                   conn: sqlite3.Connection | None = None,
                   out_path: str | Path | None = None,
                   page_no: int = 1,
                   mm_per_pt: float | None = None) -> tuple[str, str]:
    """矢量 PDF 图纸 → DXF（2026-09-14 用户「把 pdf 图转 CAD 做进我的应用」）。

    与另外三条 DXF 出口同一口径：返回 `(路径, 中文说明)`，失败路径为空串、**不抛**。
    真正的算法在 `bll/dwg/pdf_vector.py`（读几何）/ `pdf_classify.py`（这是不是图纸）/
    `pdf_scale.py`（比例）；本函数只管挑目录、登记档案、把说明拼成人话。

    `mm_per_pt=None` 时**不猜比例**：产物里 1 个图形单位 = 1 个 PDF 点，说明里让人自己缩放。
    图上写着比例注记时会把建议值附在说明里，但**不自动采用**——那要经确认卡回显给人点头
    （铁律 2），调用方拿到建议后再带着 `mm_per_pt` 调一次即可。

    转不了的情形（扫描件、扫描图上描过线、顶点太多）一律返回空路径 + 说清为什么的中文，
    界面据此置灰并显示 tooltip（erpf-5f 2026-09-14 提的要求：别只返回空路径）。
    """
    from bll.config import load_dwg_config
    from bll.dwg import pdf_scale, pdf_vector
    from bll.exports import export_root

    src = Path(str(pdf_path))
    if not src.is_file():
        return "", f"找不到文件：{src.name}"
    out = Path(out_path) if out_path else export_root() / f"PDF转CAD_{src.stem}_{_stamp()}.dxf"
    version = str((load_dwg_config() or {}).get("dxf_version") or "ACAD2018")
    path, said, _stats = pdf_vector.pdf_to_dxf(src, out, page_no=page_no,
                                               mm_per_pt=mm_per_pt, dxf_version=version)
    if not path:
        return "", said
    _register(conn, path)
    if mm_per_pt is None:
        hint = pdf_scale.recover_scale(src, page_no=page_no)
        if hint.found:
            said += f"　{hint.say}要按这个比例出图，在下拉里选「按图上的比例」再转一次。"
        elif hint.source == "conflict":
            said += f"　{hint.say}"
    return path, said


def can_convert_pdf(pdf_path: str | Path, *, page_no: int = 1) -> tuple[bool, str]:
    """「这份 PDF 转不转得了 CAD、为什么」——给界面置灰与 tooltip 用（只读，不写盘）。"""
    from bll.dwg import pdf_classify

    return pdf_classify.can_convert(pdf_path, page_no=page_no)


def export_redraw_dxf(spec, std: dict | None, *, conn: sqlite3.Connection | None = None,
                      out_path: str | Path | None = None, stem: str = "", info: dict | None = None,
                      marks: list | None = None) -> tuple[str, str]:
    """对内 / 对外绘图（2026-12-02 手画图转绘，2026-12-10 分两份）：照确认过的参数与这家公司那一份绘图标准画一张 DXF
    （`bll/dwg/draw`，画完自检）。`info`：标准里带图框时标题栏里的图名、图号、日期。
    `marks`：客户 CAD 上那一片的角点与孔心（人没改过参数时才给），画完再和它们对一遍（`verify.agrees`）。

    与另几条出口同一口径：返回 (路径, 中文说明)，不抛；没画成路径是空串、说明是原因（缺哪个数、哪里拼不成、
    自检哪里对不上）。"""
    from bll.dwg import draw
    from bll.exports import export_root, fresh_path

    out = Path(out_path) if out_path else fresh_path(export_root() / f"{stem or '对内绘图_' + _stamp()}.dxf")
    path, said = draw.write(spec, std, out, info, marks)
    if not path:
        return "", said
    _register(conn, path)
    return path, " ".join(s for s in (f"已画成 DXF：{Path(path).name}。", said) if s)


def export_sketch_dxf(image_path: str | Path, *,
                      conn: sqlite3.Connection | None = None,
                      out_path: str | Path | None = None) -> tuple[str, str]:
    """手画图自动描线成 DXF 参考稿（2026-09-08 用户「不用百分百准确」；见 bll/dwg/sketch_vector.py）。

    与 export_underlay_dxf 同一口径：返回 (路径, 中文说明)，不抛；OpenCV 没装就如实说并指向打底出口。
    DXF 版本跟 config/dwg.yaml 的 dxf_version 走，与 CAD 通道转出的图一致。
    """
    from bll.config import load_dwg_config
    from bll.dwg.sketch_vector import sketch_to_dxf
    from bll.exports import export_root

    out = Path(out_path) if out_path else export_root() / f"手画图自动描线_{_stamp()}.dxf"
    version = str((load_dwg_config() or {}).get("dxf_version") or "ACAD2018")
    path, said, _stats = sketch_to_dxf(image_path, out, dxf_version=version)
    if path:
        _register(conn, path)
    return path, said
