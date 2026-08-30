"""reportlab 的中文字体绑定与 A4 表格排版（格式页的 PDF 出口）。

与 ezdxf 的字体机制**完全不同**，别照抄 numbering_plan：ezdxf 只往 DXF 里写
字体文件名字符串（CAD 打开时自己找字体），reportlab 必须**在进程里真正注册
TTF** 才画得出中文——不注册的话中文全是黑方块，而且不报错。

字体查找顺序（每次现读 config/paths.yaml 的 pdf_font_path，铁律 4）：
1. 配置指定的字体文件；
2. Windows 自带的 simhei.ttf / msyh.ttc（开发机与厂里的机器都有）；
3. reportlab 内置的 STSong-Light CID 字体（不用外部文件，但笔画偏细）。
全都不行 → 返回 (空串, 中文原因)，**绝不 raise**——PDF 只是四条出口之一，
出不了 PDF 不该把整个格式页拖垮（铁律 6；范式照 exports.py 的 openpyxl 降级）。
"""

from __future__ import annotations

from pathlib import Path

#: 注册进 reportlab 的字体名（注册成功后排版用这个名字引用）
FONT_NAME = "ERPF-CJK"

#: Windows 常见中文字体的兜底位置
_WINDOWS_FONTS = (
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simsun.ttc",
)


def _configured_font() -> str:
    from bll import config as _cfg

    try:
        return str((_cfg.load_paths_config() or {}).get("pdf_font_path") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def register_cjk_font() -> tuple[str, str]:
    """注册一个能画中文的字体。返回 (字体名, 中文说明)；失败时字体名为空串。"""
    try:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.ttfonts import TTFont
    except ImportError:
        return "", ("没有安装 reportlab，出不了 PDF。请在这台机器上执行 "
                    ".venv\\Scripts\\pip install reportlab 后重试；"
                    "Excel/Word/DXF 三条出口不受影响。")

    if FONT_NAME in pdfmetrics.getRegisteredFontNames():
        return FONT_NAME, ""

    candidates = [c for c in (_configured_font(), *_WINDOWS_FONTS) if c]
    for cand in candidates:
        p = Path(cand)
        if not p.is_file():
            continue
        try:
            # .ttc 是字体集合，取第 0 个面
            if p.suffix.lower() == ".ttc":
                pdfmetrics.registerFont(TTFont(FONT_NAME, str(p), subfontIndex=0))
            else:
                pdfmetrics.registerFont(TTFont(FONT_NAME, str(p)))
            return FONT_NAME, ""
        except Exception:  # noqa: BLE001 - 坏字体换下一个
            continue

    # CID 兜底：不依赖外部文件
    try:
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont

        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        return "STSong-Light", "（没找到黑体/雅黑，PDF 用的是内置宋体，笔画会偏细）"
    except Exception:  # noqa: BLE001
        return "", ("找不到任何能画中文的字体。请在 config/paths.yaml 的"
                    " pdf_font_path 里指定一个 .ttf 字体文件的路径。")


def render_table_pdf(out_path: str | Path, *, title: str,
                     headers: list[str], rows: list[list[str]],
                     footers: list[str] | None = None) -> tuple[str, str]:
    """把一张表排成 A4 PDF。返回 (文件路径, 中文说明)；失败时路径为空串。

    版式与导出 xlsx 对齐：表头深底绿字（同一对 8 位色值的 RGB 部分）、
    表尾备注逐行排在表格下方——「待现场复尺」那类闸门条件不能丢（第 19 条口径）。
    """
    font, font_note = register_cjk_font()
    if not font:
        return "", font_note

    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib.units import mm
        from reportlab.platypus import (
            Paragraph,
            SimpleDocTemplate,
            Spacer,
            Table,
            TableStyle,
        )
        from reportlab.lib.styles import ParagraphStyle
    except ImportError:
        return "", "reportlab 装了一半，请重新安装后重试。"

    out = Path(str(out_path))
    out.parent.mkdir(parents=True, exist_ok=True)

    style_title = ParagraphStyle("t", fontName=font, fontSize=14, leading=18)
    style_note = ParagraphStyle("n", fontName=font, fontSize=9, leading=13)

    data = [headers] + [[str(c) for c in row] for row in rows]
    table = Table(data, repeatRows=1)
    table.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, -1), font),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#8a94a6")),
        # 表头配色与 xlsx 导出同源（_HEADER_FILL/_HEADER_FONT 去掉 FF 前缀）
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0C1422")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#53E7A6")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))

    story = [Paragraph(title, style_title), Spacer(1, 6 * mm), table]
    for note in footers or []:
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(note, style_note))

    try:
        SimpleDocTemplate(str(out), pagesize=landscape(A4),
                          topMargin=14 * mm, bottomMargin=14 * mm,
                          leftMargin=12 * mm, rightMargin=12 * mm).build(story)
    except OSError as exc:
        return "", f"PDF 写不出去:{exc}"
    said = f"已生成 PDF:{out.name}"
    if font_note:
        said += font_note
    return str(out), said
