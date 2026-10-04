"""手写/拍照料单的行级视觉识别器：图片 → ScanTable（喂给 selfcheck 自检）。

定位（用户反馈第 11 条的识别一环）。原先与认合同平铺字段的 `bll/parsers/pdf_scan.py` 并存，
那个文件 2026-10-04 已删；现在视觉识别那几道护栏就是这里、`scan_table.ScanCell`（每格置信度与
needs_review）和 `scan_selfcheck`（算术 / 量纲 / 唯一性 / 合计对账）这三处。
这里认料单的**逐行表格**。

识别质量口径（CLAUDE.md 2026-08-27 实测结论，别放宽）：
- qwen-vl 对扫描件 6 个字段最好只对 1 个、会编造不存在的公司名。手绘更难。
- 所以每格 confidence 只给 low/medium **永不 high**、needs_review 恒 True；
- 识别产物必须先过 `scan_selfcheck.selfcheck`（算术/量纲/唯一性/合计对账），
  再逐格人工核对，**永远没有「识别直接入库」的路径**；
- 识别失败返回空表 + 中文 note，不抛（辅助功能不挡主流程）。

厂里单据的私有约定走公司知识层（知识库「公司知识」里 feature=scan 的页，`_prompt` 末尾接上）。
原先还有一路：读图纠错页签里人工确认过的 `read_hints` 条目也拼进这份提示词——
2026-09-28 随读图纠错整个删掉（用户「把读图纠错的整个功能删掉」），共库里那张表留着、
代码不再读。这是那次删除唯一的行为变化：库里确认过的读图认知从此不再进识别提示词。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable

from pathlib import Path

from bll.parsers.scan_table import COLUMNS, ScanCell, ScanRow, ScanTable

#: 提示词里列名的说明（列集与 COLUMNS 对齐，别另抄一份）
_COLUMN_HINT = "、".join(f"{zh}({key})" for key, zh in COLUMNS)


def _prompt(conn: sqlite3.Connection | None) -> str:
    lines = [
        "这是一张手写或打印的钢化玻璃料单（可能是拍照件）。请逐行抽取表格内容，",
        "只输出一个 JSON 对象：",
        '{"rows": [{"glass_no": "...", "product_config": "...", "width_mm": "...",',
        ' "height_mm": "...", "qty": "...", "piece_area_m2": "...",',
        ' "total_area_m2": "...", "remark": "...", "is_total": false}, ...],',
        ' "note": "一句话说明这张单的整体情况"}',
        f"列的含义：{_COLUMN_HINT}。",
        "规则：",
        "1. 值必须是图上真实看到的字符，逐字抄录，数字不要改写单位；",
        "2. 看不清或没有的格一律填 null——填 null 永远比猜一个好；",
        "3. 「总计/合计」行照抄，并把 is_total 设为 true；",
        "4. 绝对不许编造编号、尺寸或数量。",
    ]
    # 规则与公司知识（2026-09-26 知识层，2026-09-30 规则并进来）：识图那一族的规则与页。
    # 有连接读库、没连接读本机快照；读不到就不接
    try:
        from bll.knowledge.assemble import Context as _KnowledgeContext, assemble as _assemble_knowledge

        got = _assemble_knowledge(_KnowledgeContext(feature="scan"), conn=conn)
        if got.text:
            lines.append(got.text)
    except Exception:       # noqa: BLE001 - 知识层出错不该拦住识图
        pass
    return "\n".join(lines)


def recognize_material_photo(image_bytes: bytes, *, source_file: str = "",
                             conn: sqlite3.Connection | None = None,
                             cfg: dict | None = None,
                             progress: Callable[[int, int], None] | None = None,
                             should_stop=None) -> ScanTable:
    """认一张料单照片。返回 ScanTable（**未经自检**，调用方接着跑 selfcheck）。

    **一律走流式**（2026-09-16）：非流式时 `request.timeout_s`（120 秒）盖住的是整次生成，
    而实测（40 行合成表、2560px、qwen3.8-max）模型看图就要 35 秒、之后每行明细约 1.5 秒
    ——40 行 96 秒，真实料单 60～75 行必然撞线，人等两分钟换来一句「超时」。流式之后
    那 120 秒只管「两段回传之间最长多久没有回音」，活多大都不会因为「太大」而超时。
    图缩到 2000px 首字仍是 34 秒（实测），图不是慢在这里的原因，2560 不动。

    progress(已收到字数, 大约到了第几行)：回传途中每收一段调一次，给界面写进度用；
    行数是数 `"glass_no"` 出现次数估的（只做进度提示，不是识别结果），不传就不报。
    """
    from bll.ai.llm_client import (
        LlmError,
        attach_images,
        bytes_image_data_uri,
        chat,
        extract_json_object,
    )

    table = ScanTable(source_path=source_file)
    received: list[str] = []

    def _on_piece(piece: str) -> None:
        received.append(piece)
        if progress is not None:
            text = "".join(received)
            progress(len(text), text.count('"glass_no"'))

    try:
        uri = bytes_image_data_uri(image_bytes, max_edge=2560, quality=90)
        messages = attach_images([{"role": "user", "content": _prompt(conn)}], [uri])
        result = chat(messages, cfg=cfg, use_vision=True, json_mode=True,
                      temperature=0.0, stream_cb=_on_piece, should_stop=should_stop)
    except LlmError as exc:
        table.note = str(exc)
        return table

    if result.stopped:
        table.note = "已停下来了，这一次没有识别出结果。"
        return table
    if result.truncated:
        # 截断 ≠ 没认出来（2026-09-23，判据在 llm_client.ChatResult.truncated 一处）
        table.note = result.truncated_note
        return table
    obj = extract_json_object(result.content) or {}
    raw_rows = obj.get("rows")
    if not isinstance(raw_rows, list) or not raw_rows:
        # 措辞只说查得到的事：这条路上的输入**一定**是图片或真扫描件（文字版 PDF 走不到这里，
        # 2026-09-16 起按内容分流），所以「糊 / 斜」是有可能的猜测，但不能只给这一个出路——
        # 「它根本不是料单」同样常见，那时候该去转格式那条路（铁律 6：说人话并指路）。
        table.note = ("模型没认出料单表格。可能这张图太糊、太斜，也可能它本来就不是料单——"
                      "是料单就拍正一点、光线亮一点再试；不是料单的话，"
                      "中间选「文件内容整理成 Excel」把它整理成表。")
        return table

    for i, raw in enumerate(raw_rows):
        if not isinstance(raw, dict):
            continue
        row = ScanRow(index=i, is_total=bool(raw.get("is_total")))
        for key, _zh in COLUMNS:
            value = raw.get(key)
            if value is None:
                continue
            # confidence 恒 low：模型自报的置信度不可信，这里连问都不问
            row.cells[key] = ScanCell(key=key, raw=str(value), confidence="low")
        if row.cells:
            table.rows.append(row)

    note = str(obj.get("note") or "").strip()
    table.note = (f"识别出 {len(table.detail_rows)} 行明细"
                  + (f"，1 行合计" if table.total_row else "")
                  + "。每一格都要人工核对之后才能入库。"
                  + (f"（模型说明：{note}）" if note else ""))
    return table


#: 能直接喂视觉模型的图片后缀
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".bmp", ".webp"})
#: 扫描件 PDF 渲染成图的分辨率（dpi）。A4 在 200dpi 是 1654×2339，再经 2560 上限缩放后细节够用
_PDF_RENDER_DPI = 200


def read_image_bytes(path: str | Path) -> tuple[bytes, str]:
    """读一份要识别的料单：图片直接读字节；扫描件 PDF 取第一页成图（2026-09-08：料单也常是扫描件）。

    **按内容认，不看后缀**（2026-09-16 用户「不要让后缀影响功能」）。
    中文路径必须走字节读取（铁律 7），返回 (字节, 错误说明)。
    """
    from bll.formats.sniff import sniff

    p = Path(str(path))
    if not p.is_file():
        return b"", f"找不到文件:{p}"
    got = sniff(p)
    if got.is_pdf:
        return pdf_first_page_image(p)
    if got.kind != "image":
        return b"", (f"这是{got.zh}，不是图片或扫描件。手写 / 拍照 / 扫描的料单请给图片或 PDF；"
                     "Excel 料单在资源页「导入资料」直接入库，不用识别。")
    try:
        return p.read_bytes(), ""
    except OSError as exc:
        return b"", f"读不了这个文件:{exc}"


def pdf_page_count(path: str | Path) -> int:
    """这份 PDF 有几页。读不出返回 0（不抛）。"""
    try:
        import pypdfium2 as pdfium

        from bll import pdfium_guard

        with pdfium_guard.held():        # 开、数、关一段（bll/pdfium_guard）
            doc = pdfium.PdfDocument(str(path))
            try:
                return len(doc)
            finally:
                pdfium_guard.close_quietly(doc)
    except Exception:  # noqa: BLE001 - 读不出就不说页数，别编一个
        return 0


def pdf_first_page_image(path: str | Path) -> tuple[bytes, str]:
    """扫描件 PDF 的**第一页** → PNG 字节。

    2026-09-16 修：原先先试 `extract_jpeg_from_pdf`——那个函数在**整份文件的字节流**里找
    JPEG 标记、取最大的一张。于是合同发出去的是里面那枚倒着的公章、价格表发出去的是车间照片，
    而模型当然「认不出表格内容」，界面还回一句「照片太糊、太斜」。那不是第一页，
    甚至不一定是页面。现在一律渲染第 1 页（pdfium，实测毫秒级），零猜。
    多页只渲第 1 页，页数由 `pdf_page_count` 另外报给用户（别再让它悄悄丢页）。
    """
    from bll.formats.content import first_page_png

    return first_page_png(path)
