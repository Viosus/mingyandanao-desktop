"""把表单值渲染成 docx（合同等正式单据）。

两条路：
1. **模板法优先**：`<data_root>/templates/合同模板.docx` 里用 `{{字段名}}` 占位，
   渲染时逐个替换。现场的合同模板有自家的排版、条款、章印位，比程序排出来的强。
   模板是现场文件，不进 git。
2. **找不到模板就降级**成朴素排版，并**如实告诉用户这是降级版**——不假装它就是
   正式合同（铁律 3、6）。

两个 python-docx 的坑（都踩过）：
- **中文字体要同时设 `w:eastAsia`**：只设 `font.name` 的话中文会回落到宋体，
  跟模板里其他文字不一致。
- **占位符会被 Word 拆进多个 run**：模板里 `{{customer}}` 在 XML 里常被拆成
  `{{cus` + `tomer}}` 好几段（Word 记录了编辑历史），逐 run 替换会漏。
  必须先把段落里的 run 合并再替换。
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from bll.config import load_app_config

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")


def templates_dir() -> Path:
    root = Path(str(load_app_config().get("data_root") or "D:/明之言ERPF系统_data"))
    d = root / "templates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def exports_dir() -> Path:
    """导出目录。**转调 `bll/exports.export_root()`**，不再自己算一遍——
    2026-08-29 之前这里是第二份独立实现，改设置页只会对 xlsx 生效、docx 还去老地方。"""
    from bll.exports import export_root

    return export_root()


def render_form_docx(
    values: dict,
    *,
    title: str = "加工承揽合同",
    template_name: str = "",
    labels: dict | None = None,
    out_path: str | Path | None = None,
) -> tuple[Path, str]:
    """渲染成 docx。返回 (文件路径, 中文说明)。

    说明里会写清楚**走的是模板还是降级排版**——用户得知道手上这份能不能直接用。
    生成成功后登记进文件档案（交付阶段的完成判定查的就是它）；
    登记用自己的短连接——本函数的调用方（对话页的表单卡片）手上没有连接。
    """
    try:
        from docx import Document
    except ImportError:
        raise RuntimeError("生成 Word 文件需要 python-docx，当前环境里没有装") from None

    if out_path is None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe = _safe_name(str(values.get("contract_no") or title))
        out_path = exports_dir() / f"{title}_{safe}_{stamp}.docx"
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    template = templates_dir() / template_name if template_name else None
    if template is not None and template.is_file():
        doc = Document(str(template))
        replaced, missed = _fill_template(doc, values)
        doc.save(str(out_path))
        _register(out_path)
        note = f"已按模板「{template.name}」生成，替换了 {replaced} 处。"
        if missed:
            note += (f" 模板里还有 {len(missed)} 个占位没有对应的值"
                     f"（{'、'.join(sorted(missed)[:5])}），已原样留着——"
                     f"请打开文件手工补上。")
        return out_path, note

    _plain_layout(doc := Document(), title, values, labels or {})
    doc.save(str(out_path))
    _register(out_path)
    where = templates_dir() / (template_name or "合同模板.docx")
    return out_path, (
        f"没找到合同模板，已按朴素排版生成——**这一份不能直接当正式合同用**，"
        f"请核对格式与条款。把现场的模板放到 {where} 之后，"
        f"以后就会按模板出。".replace("**", ""))


# ---------------------------------------------------------------- 模板法

def _fill_template(doc, values: dict) -> tuple[int, set[str]]:
    replaced = 0
    missed: set[str] = set()

    def handle(paragraph) -> None:
        nonlocal replaced
        text = paragraph.text
        if "{{" not in text:
            return
        new_text = text
        for m in _PLACEHOLDER_RE.finditer(text):
            key = m.group(1)
            if key in values and str(values[key] or "").strip():
                new_text = new_text.replace(m.group(0), str(values[key]))
                replaced += 1
            else:
                missed.add(key)
        if new_text != text:
            _set_paragraph_text(paragraph, new_text)

    for paragraph in doc.paragraphs:
        handle(paragraph)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    handle(paragraph)
    return replaced, missed


def _set_paragraph_text(paragraph, text: str) -> None:
    """整段重写。

    为什么不逐个 run 替换（踩过）：Word 会把 `{{customer}}` 拆进多个 run
    （它记录了编辑历史），逐 run 找占位符会找不全。合并成一个 run 最稳，
    代价是丢掉段内的混排格式——合同占位符所在的段落通常是纯文本，可以接受。
    """
    if not paragraph.runs:
        paragraph.add_run(text)
        return
    first = paragraph.runs[0]
    first.text = text
    for run in paragraph.runs[1:]:
        run.text = ""


# ---------------------------------------------------------------- 降级排版

def _plain_layout(doc, title: str, values: dict, labels: dict) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    heading = doc.add_paragraph()
    heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = heading.add_run(title)
    run.bold = True
    run.font.size = Pt(18)
    _set_cjk_font(run, "Microsoft YaHei")

    warn = doc.add_paragraph()
    wr = warn.add_run("（本文件由系统按朴素排版生成，非正式合同模板，"
                      "请核对格式与条款后再使用）")
    wr.font.size = Pt(9)
    _set_cjk_font(wr, "Microsoft YaHei")

    doc.add_paragraph("")
    for key, value in values.items():
        label = labels.get(key, key)
        text = str(value or "").strip()
        p = doc.add_paragraph()
        r = p.add_run(f"{label}：{text or '未提供'}")
        r.font.size = Pt(11)
        _set_cjk_font(r, "Microsoft YaHei")


def _set_cjk_font(run, name: str) -> None:
    """中文字体必须同时设 `w:eastAsia`。

    只设 `run.font.name` 的话，Word 只认它作西文字体，中文会回落到宋体——
    生成出来跟模板里其他文字不一致，一眼看得出是机器拼的。
    """
    from docx.oxml.ns import qn

    run.font.name = name
    rpr = run._element.get_or_add_rPr()   # noqa: SLF001 - python-docx 没有公开 API
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)


def _safe_name(text: str) -> str:
    bad = '<>:"/\\|?*'
    out = "".join("_" if ch in bad else ch for ch in (text or "").strip())
    return out.strip(". ")[:60] or "未命名"


def _register(path: Path) -> None:
    """登记导出产物。失败只进日志——文件已经写出去了，导出就是成功的。"""
    try:
        from bll.store import db
        from bll.store.stores import register_export

        conn = db.connect()
        try:
            register_export(conn, path)
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        import sys

        print(f"[export] 登记 docx 失败 {path}: {exc!r}", file=sys.stderr, flush=True)
