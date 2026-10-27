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


def page_label(current: int, total: int) -> str:
    """「第 N / M 页」；没有页时空串。"""
    if int(total) <= 0:
        return ""
    return f"第 {int(current)} / {int(total)} 页"
