# -*- coding: utf-8 -*-
"""预览窗（PDF 与图片）上的几样名字与数据（2026-10-26 从 `ui/widgets/doc_viewer.py` 挪出来，网页版预览窗同一份）。

- 画笔的六种颜色（名字 → 墨色）：是墨水不是主题色，不随主题走；
- 「第 N / M 页」那一格（数据）。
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


def page_label(current: int, total: int) -> str:
    """「第 N / M 页」；没有页时空串。"""
    if int(total) <= 0:
        return ""
    return f"第 {int(current)} / {int(total)} 页"
