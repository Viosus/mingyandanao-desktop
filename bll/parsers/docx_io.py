"""docx 读取器：段落 + 表格的通用抽取（订单相关 Word 文档核对用）。

现有样例材料里没有 docx 单据，故先提供通用结构化抽取（段落文本、逐表二维单元格），
语义映射（哪列是什么字段）等真实 docx 单据到位后再按版式补——不预先猜格式（铁律 3）。
写 docx（正式订单 Word 版）在后续里程碑做，体例参照 D:\\Glass Agents\\fringe_scoring\\make_docx_versions.py。
"""

from __future__ import annotations

from pathlib import Path

from docx import Document


def read_docx(path: str | Path) -> dict:
    """读取 docx → {"paragraphs": [str], "tables": [[[cell,…],…]]}。

    段落只保留非空行；表格逐行逐格取纯文本（合并格按 python-docx 展开口径）。
    """
    doc = Document(str(path))
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    tables: list[list[list[str]]] = []
    for table in doc.tables:
        rows: list[list[str]] = []
        for row in table.rows:
            rows.append([cell.text.strip() for cell in row.cells])
        tables.append(rows)
    return {"paragraphs": paragraphs, "tables": tables}


def docx_images(path: str | Path) -> list[tuple[str, bytes]]:
    """正文里贴的图（2026-11-08）：按在正文里出现的先后交回 [(媒体文件名, 原样字节)]。永不抛，读不出就是空的。

    锦绣前程桶里有 3 份底单是截图贴进 Word 的（`word/media/image1.png`…），原先只读段落与表格，交回
    「这份 Word 里没读出文字（可能整页是图片）」。认的是正文 `word/document.xml` 里引用图的那几处
    （`a:blip` 的 `r:embed`、老式 VML 的 `v:imagedata` 的 `r:id`），照关系表找到媒体文件；同一张图引用两次只交一张。
    页眉页脚里的图（多半是 logo）不取。EMF / WMF 也照交（文件名带后缀，调用方认得出、程序画不了）。"""
    import re
    import zipfile
    from posixpath import join, normpath

    try:
        with zipfile.ZipFile(str(path)) as z:
            body = z.read("word/document.xml").decode("utf-8", errors="replace")
            try:
                rels = z.read("word/_rels/document.xml.rels").decode("utf-8", errors="replace")
            except KeyError:
                return []
            targets = {}
            for m in re.finditer(r"<Relationship\b([^>]*)/?>", rels):
                attrs = dict(re.findall(r'(\w+)="([^"]*)"', m.group(1)))
                if attrs.get("TargetMode") == "External":
                    continue
                if attrs.get("Id") and attrs.get("Target"):
                    targets[attrs["Id"]] = normpath(join("word", attrs["Target"]))
            out: list[tuple[str, bytes]] = []
            seen: set[str] = set()
            for m in re.finditer(r'(?:r:embed|r:id)="([^"]+)"', body):
                rid = m.group(1)
                target = targets.get(rid, "")
                if not target.startswith("word/media/") or target in seen:
                    continue
                seen.add(target)
                try:
                    out.append((target.rsplit("/", 1)[-1], z.read(target)))
                except KeyError:
                    continue
            return out
    except Exception:  # noqa: BLE001 - 读不出就当没有图（正文那边会如实说读不出）
        return []


def docx_full_text(path: str | Path) -> str:
    """全文拼接（备注话术检索/AI 摘要用）：段落 + 表格单元格按行拼。"""
    data = read_docx(path)
    parts = list(data["paragraphs"])
    for table in data["tables"]:
        for row in table:
            line = " | ".join(c for c in row if c)
            if line:
                parts.append(line)
    return "\n".join(parts)
