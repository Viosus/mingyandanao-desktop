# -*- coding: utf-8 -*-
"""预览窗（PDF 与图片）上的几样名字与数据（2026-10-26 从 `ui/widgets/doc_viewer.py` 挪出来，网页版预览窗同一份）。

- 画笔的六种颜色（名字 → 墨色）：是墨水不是主题色，不随主题走；
- 「第 N / M 页」那一格（数据）；
- Word 看文字（2026-11-05 从 `activity/orders_activity._preview_docx` 挪来，网页版预览窗同一份）：抽全文、窗口标题、
  没读出文字那半句。
画笔、旋转、缩放只在视图上，文件一个字节都不动（`tests/test_pdf_highlight_readonly.py`）。
"""

from __future__ import annotations

#: 画笔的六种颜色（名字 → 墨色）。是墨水不是主题色，不随主题走
PEN_COLORS = (
    ("红", "#E0383E"),
    ("橙", "#F28C28"),
    ("黄", "#E8B923"),
    ("绿", "#2FA35B"),
    ("蓝", "#2F6FE0"),
    ("黑", "#1F2328"),
)


def highlight_said(needle: str, hits: int, done: bool = True) -> str:
    """跳到原件、要点亮一串字之后接在结果后面的那半句（没要点亮回空串）。

    只说这一下做成了什么（2026-09-28 铁律 12：不接「位置要你自己看一眼」）；2026-10-15 起「没有改这份 PDF」那半句也删了。
    **没找完不说找不到**：找字在线程里跑，当场读那个 0 会说出一句「没在这份 PDF 里找到」的假话。"""
    needle = str(needle or "")
    if not needle:
        return ""
    if int(hits or 0) > 0:
        return f"　已在页上点亮「{needle}」（{int(hits)} 处）。"
    if not done:
        return f"　还没找完「{needle}」，只停到了页。"
    return f"　没在这份 PDF 里找到「{needle}」，只停到了页。"


#: Word 看文字那扇窗的标题（电脑版资源页 `_show_text_dialog` 与网页版预览窗同一个样子）
DOCX_TITLE_SHAPE = "预览：{name}"


def docx_title(name: str) -> str:
    return DOCX_TITLE_SHAPE.format(name=str(name or ""))


def docx_empty(name: str) -> str:
    """一份 Word 里一个字都没读出来时那半句（原因；电脑版接着说改用系统程序打开，网页版接着摆「下载」）。"""
    return f"{name} 里没读出文字（可能整页是图片）"


def docx_previewed(name: str) -> str:
    return f"已预览 {name} 的文字内容。"


def docx_text_or_empty(path) -> str:
    """Word 预览要的全文（段落 + 表格按行拼，`bll.parsers.docx_io.docx_full_text`）；读不了给空串（预览那一步如实说）。
    只碰文件、不碰任何控件（电脑版在工作线程上调、网页版在接口里调）。"""
    from bll.parsers.docx_io import docx_full_text

    try:
        return str(docx_full_text(str(path)) or "")
    except Exception:  # noqa: BLE001 - 读不了如实说
        return ""


def page_label(current: int, total: int) -> str:
    """「第 N / M 页」；没有页时空串。"""
    if int(total) <= 0:
        return ""
    return f"第 {int(current)} / {int(total)} 页"
