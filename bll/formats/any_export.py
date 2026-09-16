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
                     **_ignored) -> tuple[str, str]:
    """提取全部文字 → .txt（utf-8-sig，记事本直接打开不乱码）。返回 (路径, 中文说明)。"""
    content = read_content(src)
    if progress is not None:
        progress("已读出文件内容：" + (content.note or "")
                 + ("；正在让视觉模型逐字抄录……" if content.is_visual else ""))
    text = extract_text(content, cfg=cfg,
                        progress=(lambda n: progress(f"视觉模型正在抄录：已收到 {n} 字……"))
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


def export_content_xlsx(src: str | Path, *, conn: sqlite3.Connection | None = None,
                        cfg: dict | None = None, out_path: str | Path | None = None,
                        layout_key: str = "",
                        progress: Callable[[str], None] | None = None,
                        **_ignored) -> tuple[str, str]:
    """把文件内容整理成一张表 → .xlsx（第一张表是内容，第二张「说明」写来源与回查结果）。

    `layout_key`：用户在「导出 Excel 的格式」里选的厂里单据版式（空 = 不指定）。
    """
    content = read_content(src)
    layout = load_layout(layout_key) if layout_key else None
    if progress is not None:
        which = f"，按《{layout.title}》的版式" if (layout is not None and layout.ok) else ""
        progress("已读出文件内容：" + (content.note or "")
                 + (f"；正在让 qwen 整理成表{which}……" if content.kind not in ("sheet", "csv")
                    or (layout is not None and layout.ok) else ""))
    table = to_table(content, cfg=cfg, layout=layout,
                     progress=(lambda n: progress(f"qwen 正在整理：已收到 {n} 字……"))
                     if progress is not None else None)
    if not table.ok:
        return "", table.note or "没整理出表。"
    try:
        folder = _out_dir()
    except OSError as exc:
        return "", f"导出目录建不出来：{exc}"
    out = Path(out_path) if out_path else folder / f"{Path(src).stem}_整理_{clock.stamp()}.xlsx"
    path = write_table_xlsx(table, out, source_name=Path(src).name, content=content)
    if not path:
        return "", "表写不进导出目录。"
    _register(conn, path)
    said = (f"已整理成 Excel：{len(table.rows)} 行 {len(table.headers)} 列，"
            f"出到 {Path(path).name}。{table.note}")
    if table.flags:
        said += "　要注意的：" + "；".join(table.flags[:3]) + ("…" if len(table.flags) > 3 else "")
    return str(path), said


def write_table_xlsx(table: AiTable, out: Path, *, source_name: str = "",
                     content: Content | None = None) -> str:
    """AiTable → xlsx：「内容」表按表头摆；「说明」表逐条印来源、方式、回查与截断提示。"""
    from bll.exports import _write_tables

    keys = [f"c{i}" for i in range(len(table.headers))]
    columns = tuple(zip(keys, [h or f"列{i + 1}" for i, h in enumerate(table.headers)]))
    items = [dict(zip(keys, row)) for row in table.rows]
    notes = [f"来源：{source_name}"]
    if content is not None:
        notes.append(f"这份文件是：{content.zh}")
    notes.append(f"整理方式：{table.method}")
    notes.append(f"说明：{table.note}")
    if table.needs_review:
        notes.append("这张表要人核对之后才能采信：数字回查只查了每个数字在不在原文里，"
                     "查不出它落在哪一列哪一行；行列对不对、有没有串行，要对着原件看一眼。")
    else:
        notes.append("这张表是逐格照搬原表摆出来的，没有经过模型。")
    notes.extend(table.flags)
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


__all__ = ["AiTable", "AiText", "Content", "DOC_KIND", "ExcelLayout", "export_content_xlsx",
           "export_text_file", "image_for_cad", "write_table_xlsx"]
