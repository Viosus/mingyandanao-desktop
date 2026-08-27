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
