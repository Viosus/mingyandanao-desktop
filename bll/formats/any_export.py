"""格式页「任意文件 → 文字 / Excel」两条出口，以及「图片 / 扫描件 → CAD」的取图辅助。

三层的最后一层（2026-09-16）：`content.read_content`（省 token）→ `ai_convert`（qwen 主线 +
数字回查）→ 这里落文件并登记档案。产物一律写进 `<data_root>/exports`，登记走
`stores.register_export`，`doc_kind='converted'` 而不是缺省的 `export`——交付阶段数的是后者，
转一份 PDF 就把交付判成 done（同 `drawing_sheets` 那条教训）。**不入业务库**：
这两条出的是给人看的文件，不是料单 / 合同数据。

产物里必须把「怎么来的」写在明处：文字是抽的还是模型抄的、表是直接摆的还是 qwen 整理的、
数字回查查了什么**又没查什么**、哪几页没进来——读者拿到一份 xlsx，不该猜它可不可信。
**这里生成的话会原样印进产物与提示条，一律纯文字**（铁律 5）。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path

from bll import clock
from bll.formats.ai_convert import AiTable, AiText, extract_text, to_table
from bll.formats.content import Content, first_page_png, read_content
from bll.formats.excel_layouts import ExcelLayout, load_layout

#: 这两条出口登记用的单据类型。别改成 export（交付阶段数的是那个码）
DOC_KIND = "converted"


def _register(conn: sqlite3.Connection | None, path: Path | str) -> None:
    if conn is None or not path:
        return
    from bll.store.stores import register_export

    register_export(conn, str(path), doc_kind=DOC_KIND)


def _out_dir() -> Path:
    from bll.exports import export_root

    return export_root()


def export_text_file(src: str | Path, *, conn: sqlite3.Connection | None = None,
                     cfg: dict | None = None, out_path: str | Path | None = None,
                     progress: Callable[[str], None] | None = None,
                     should_stop=None, **_ignored) -> tuple[str, str]:
    """提取全部文字 → .txt（utf-8-sig，记事本直接打开不乱码）。返回 (路径, 中文说明)。"""
    content = read_content(src)
    if progress is not None:
        progress("已读出文件内容：" + (content.note or "")
                 + ("；正在让视觉模型逐字抄录……" if content.is_visual else ""))
    text = extract_text(content, cfg=cfg, should_stop=should_stop,
                        progress=(lambda n: progress(f"模型正在抄录：已收到 {n} 字……"))
                        if progress is not None else None)
    if not text.ok:
        return "", text.note or "没读出文字。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{exc}"
    out = Path(out_path) if out_path else folder / f"{Path(src).stem}_文字_{clock.stamp()}.txt"
    head = [f"来源：{Path(src).name}", f"这份文件是：{content.zh}",
            f"读取方式：{text.method}", f"说明：{text.note}"]
    if text.needs_review:
        head.append("注意：以下文字里有模型认出来的部分，属于识别件，逐字核对后才能采信。")
    head.extend(f"要注意的：{f}" for f in text.flags)
    body = "\n".join(head) + "\n" + "-" * 40 + "\n" + text.text
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(body, encoding="utf-8-sig")
    except OSError as exc:
        return "", f"文字写不进导出目录：{exc}"
    _register(conn, out)
    return str(out), f"已提取文字：{len(text.text)} 字，出到 {out.name}。{text.note}"


#: 版式 key → 渲染那种单据的函数名（都在 bll/exports_*，与接单页「导出合同 / 导出订单」同一份代码）
_SHEET_RENDERERS = {
    "contract": ("bll.exports_contract_xls", "render_contract_sheet"),
    "order": ("bll.exports_order_xls", "render_order_sheet"),
}


def export_doc_with_layout(src: str | Path, *, layout_key: str,
                           conn: sqlite3.Connection | None = None,
                           cfg: dict | None = None, out_path: str | Path | None = None,
                           progress: Callable[[str], None] | None = None,
                           should_stop=None, **_ignored) -> tuple[str, str]:
    """一份文件 → 厂里那种单据（**真模板，不是一张光秃秃的表**）。

    2026-09-16 用户：「转化出的 excel 的合同格式完全不对，导出这一步的填表你必须让 ai 来，
    模块理解不了内容。」在此之前选了版式也只是把模板的 7 个表头文字塞进提示词，
    落文件走的仍是通用两页工作簿——抬头、合同号、提货方式、加工要求、合计、条款、落款全没有，
    而且**选版式比不选还差**（钉死的 7 列里放不下玻璃配置，产品名称分组行被整段丢掉）。

    现在：qwen 把原文填成一份表单（`bll/formats/ai_form`），再交给接单页那条路**同一份**
    渲染代码（`render_contract_sheet` / `render_order_sheet`）。版式、算术、打勾、缺项如实报
    都归模块（铁律 1）。
    """
    from bll.formats.ai_form import fill_doc_form

    where = _SHEET_RENDERERS.get(layout_key)
    if where is None:
        # 「订货明细」那种没有独立文书，仍走通用表
        return export_content_as(src, fmt="xlsx", conn=conn, cfg=cfg, out_path=out_path,
                                 layout_key=layout_key, progress=progress,
                                 should_stop=should_stop)
    content = read_content(src)
    if progress is not None:
        progress(f"已读出文件内容：{content.note or ''}；正在让 qwen 把它填成单据……")
    form = fill_doc_form(content, layout_key, cfg=cfg, should_stop=should_stop,
                         progress=(lambda n: progress(f"qwen 正在填表：已收到 {n} 字……"))
                         if progress is not None else None)
    if not form.ok:
        return "", form.note or "没填出这份单据。"

    import importlib

    mod = importlib.import_module(where[0])
    render = getattr(mod, where[1])
    try:
        out, missing, note = render(form.data, form.values, out_path=out_path)
    except PermissionError as exc:
        return "", str(exc)
    except (ValueError, OSError) as exc:
        return "", str(exc)
    _register(conn, out)
    said = f"已按《{_LAYOUT_ZH.get(layout_key, layout_key)}》的版式出好：{note}"
    flags = list(form.flags) + list(missing)
    if flags:
        said += "　要注意的：" + "；".join(flags[:3]) + ("…" if len(flags) > 3 else "")
    said += ("　这份是模型从原文读出来再套版式的，**签字盖章之前逐格核对**"
             .replace("**", ""))
    return str(out), said


#: 版式 key → 中文名（说话用）
_LAYOUT_ZH = {"contract": "加工承揽合同", "order": "订单", "detail": "订货明细"}


def export_content_as(src: str | Path, *, fmt: str = "xlsx",
                      conn: sqlite3.Connection | None = None,
                      cfg: dict | None = None, out_path: str | Path | None = None,
                      layout_key: str = "",
                      progress: Callable[[str], None] | None = None,
                      should_stop=None, **_ignored) -> tuple[str, str]:
    """把文件内容整理成一张表 → xlsx / pdf / docx。

    `layout_key`：用户在第二个下拉里选的厂里单据版式（空 = 不指定，qwen 自己看着整理）。
    2026-09-16 用户「excel 转 pdf 的时候也需要可以选择导出的格式」——所以版式对三种产物都管用，
    不只 Excel。
    """
    content, table, err = _organize(src, cfg, layout_key, progress, "表", should_stop)
    if err:
        return "", err
    return export_table(table, fmt=fmt, source_name=Path(src).name, conn=conn,
                        out_path=out_path, content=content)


def _organize(src, cfg, layout_key: str, progress, doing: str, should_stop=None):
    """三条「整理成一张表」的出口共用的前半段：读内容 → qwen 整理（可带版式）。

    返回 (content, table, 出错时的中文说明)。
    """
    content = read_content(src)
    layout = load_layout(layout_key) if layout_key else None
    if progress is not None:
        which = f"，按《{layout.title}》的版式" if (layout is not None and layout.ok) else ""
        progress(f"已读出文件内容：{content.note or ''}；正在让 qwen 整理成{doing}{which}……")
    table = to_table(content, cfg=cfg, layout=layout, should_stop=should_stop,
                     progress=(lambda n: progress(f"qwen 正在整理：已收到 {n} 字……"))
                     if progress is not None else None)
    if not table.ok:
        return content, table, (table.note or "没整理出表。")
    return content, table, ""


def _note_lines(table: AiTable, content: Content, source_name: str) -> list[str]:
    """产物里那几句「怎么来的」。三种产物共用一份，免得三处说法不一致。"""
    lines = [f"来源：{source_name}", f"这份文件是：{content.zh}",
             f"整理方式：{table.method}", f"说明：{table.note}"]
    if table.needs_review:
        lines.append("这张表要人核对之后才能采信：数字回查只查了每个数字在不在原文里，"
                     "查不出它落在哪一列哪一行；行列对不对、有没有串行，要对着原件看一眼。")
    else:
        lines.append("这张表是逐格照搬原表摆出来的，没有经过模型。")
    lines.extend(table.flags)
    return lines


#: 三种产物的写法（转 Excel / 转 PDF / 转 Word 共用同一份表，只是落成不同文件）
TABLE_FORMATS = {"xlsx": "Excel", "pdf": "PDF", "docx": "Word"}


def export_table(table: AiTable, *, fmt: str, source_name: str,
                 conn: sqlite3.Connection | None = None,
                 out_path: str | Path | None = None,
                 content: Content | None = None) -> tuple[str, str]:
    """一张已经整理好的表 → xlsx / pdf / docx。三条出口共用，免得三处写法各走各的。"""
    if fmt not in TABLE_FORMATS:
        return "", f"还不会出「{fmt}」这种格式。"
    if not table.ok or not table.headers:
        return "", table.note or "没有可写的表。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{exc}"
    stem = Path(source_name).stem or "转换"
    out = Path(out_path) if out_path else folder / f"{stem}_整理_{clock.stamp()}.{fmt}"
    notes = (_note_lines(table, content, source_name) if content is not None
             else [f"来源：{source_name}", f"整理方式：{table.method}", f"说明：{table.note}",
                   *table.flags])
    if fmt == "xlsx":
        path = write_table_xlsx(table, out, source_name=source_name, content=content)
        if not path:
            return "", "表写不进导出目录。"
    elif fmt == "pdf":
        from bll.formats.pdf_cn import render_table_pdf

        path, said = render_table_pdf(out, title=f"{stem}（{table.method}）",
                                      headers=table.headers, rows=table.rows, footers=notes)
        if not path:
            return "", said
    else:
        try:
            from docx import Document
        except ImportError:
            return "", "没有安装 python-docx，出不了 Word；Excel / PDF / DXF 不受影响。"
        doc = Document()
        doc.add_heading(stem, level=1)
        t = doc.add_table(rows=1, cols=max(len(table.headers), 1))
        for i, head in enumerate(table.headers):
            t.rows[0].cells[i].text = head
        for row in table.rows:
            cells = t.add_row().cells
            for i, value in enumerate(row):
                cells[i].text = value
        for line in notes:
            doc.add_paragraph(line)
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            doc.save(str(out))
        except OSError as exc:
            return "", f"Word 写不出去：{exc}"
        path = str(out)
    _register(conn, path)
    said = (f"已整理成 {TABLE_FORMATS[fmt]}：{len(table.rows)} 行 {len(table.headers)} 列，"
            f"出到 {Path(path).name}。{table.note}")
    if table.flags:
        said += "　要注意的：" + "；".join(table.flags[:3]) + ("…" if len(table.flags) > 3 else "")
    return str(path), said


def export_scan_table_as(src: str | Path = "", *, scan_table=None, fmt: str = "xlsx",
                         layout_key: str = "", source_name: str = "",
                         conn: sqlite3.Connection | None = None,
                         out_path: str | Path | None = None,
                         **_ignored) -> tuple[str, str]:
    """**已经核对勾选过的料单表** + 选定的厂里版式 → xlsx / pdf / docx，零模型调用。

    2026-09-16：选了版式而手上已经有料单表时走这条，不再去问 qwen——料单表里每一格
    都是人核过的原值，再抄一遍既慢又可能和核过的那份对不上（同一份文件两个答案最糟）。
    """
    from bll.formats.excel_layouts import load_layout, rows_from_scan

    if scan_table is None:
        return "", "没有料单表，出不了这一份。"
    source_name = source_name or Path(src).name
    layout = load_layout(layout_key)
    if not layout.ok:
        return "", layout.why or f"版式「{layout_key}」用不了。"
    headers, rows, said = rows_from_scan(scan_table, layout)
    if not rows:
        return "", "一行都没勾上，没有可转的内容——有问题的行改好了才让勾。"
    table = AiTable(headers=headers, rows=rows, ok=True, needs_review=False,
                    layout=layout.key, flags=list(said),
                    method=f"按《{layout.title}》的版式逐格摆（没有经过模型）",
                    note=(f"料单表 {len(rows)} 行，按《{layout.title}》的表体版式摆。"
                          "值全是你核对勾选过的那一份，一个字没改"))
    return export_table(table, fmt=fmt, source_name=source_name, conn=conn, out_path=out_path)


def write_table_xlsx(table: AiTable, out: Path, *, source_name: str = "",
                     content: Content | None = None) -> str:
    """AiTable → xlsx：「内容」表按表头摆；「说明」表逐条印来源、方式、回查与截断提示。"""
    from bll.exports import _write_tables

    keys = [f"c{i}" for i in range(len(table.headers))]
    columns = tuple(zip(keys, [h or f"列{i + 1}" for i, h in enumerate(table.headers)]))
    items = [dict(zip(keys, row)) for row in table.rows]
    notes = (_note_lines(table, content, source_name) if content is not None
             else [f"来源：{source_name}", f"整理方式：{table.method}", f"说明：{table.note}",
                   *table.flags])
    note_items = [{"n": str(i), "t": t} for i, t in enumerate(notes, start=1)]
    try:
        written = _write_tables([("内容", columns, items),
                                 ("说明", (("n", "序"), ("t", "说明")), note_items)], out)
    except OSError:
        return ""
    return str(written)


def image_for_cad(src: str | Path) -> tuple[str, str]:
    """「图片转 CAD」那两条吃扫描件 PDF / gif / tif 时，先落一张 PNG 再交给原有出口。

    返回 (PNG 路径或原图路径, 错误说明)。**按内容判**（2026-09-16 用户「不要让后缀影响功能」）：
    原生就是 png / jpg 的原样返回，别的一律渲染 / 转码成 PNG。
    """
    from bll.formats.sniff import sniff

    p = Path(str(src))
    got = sniff(p)
    if not got.is_image_like:
        return "", (got.why or f"「{p.name}」是{got.zh}，不是图片也不是扫描件——"
                               "描图底与自动描线要的是一张图。")
    if got.kind == "image":
        try:
            head = p.open("rb").read(8)
        except OSError as exc:
            return "", f"这张图片读不了：{exc.strerror or '打不开'}"
        if head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff"):
            return str(p), ""          # png / jpg 原有出口本来就认，不用转一道
    data, err = first_page_png(p)
    if err:
        return "", err
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{exc}"
    out = folder / f"{p.stem}_底图_{clock.stamp()}.png"
    try:
        out.write_bytes(data)
    except OSError as exc:
        return "", f"底图写不进导出目录：{exc}"
    return str(out), ""


def export_content_xlsx(src, **kw):
    """老名字，转调 `export_content_as(fmt="xlsx")`（AI 工具与已有用例还在用）。"""
    return export_content_as(src, fmt="xlsx", **kw)


__all__ = ["AiTable", "AiText", "Content", "DOC_KIND", "ExcelLayout", "TABLE_FORMATS",
           "export_content_as", "export_content_xlsx", "export_doc_with_layout",
           "export_scan_table_as", "export_table", "export_text_file", "image_for_cad",
           "write_table_xlsx"]
