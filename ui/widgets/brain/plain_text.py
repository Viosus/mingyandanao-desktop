# -*- coding: utf-8 -*-
"""服务器的字放进悬停提示时，强制按纯文字显示（2026-09-25 P8a，两页共用这一份）。

为什么单起一个小模块：会话记录页的列表先有了 `plain_tooltip`（第一轮复核 R3#6），客户页的卡片
提示与计数提示漏了（第二轮复核：管理员看得到全部销售的客户，销售起的客户名带一个 `<b>`，
在管理员的提示里就被当 HTML 画——跨账号的界面注入）。两页各写一份，修了一处另一处还错着，
本仓反复吃过这个亏，所以判据只此一处。

悬停提示没有 `setTextFormat` 可设，Qt 按 `Qt::mightBeRichText` 自己猜——服务器给的
「重点 <b>b</b>」会被猜成富文本，画成加粗的「重点 b」，`<a href>` 画成链接、换行塌成一行。所以反过来：
明确交一段 HTML，正文先过 `present.plain()` 再转义，`<b>` 就原样显示成字。
`white-space:pre-wrap` 保住换行与连续空格，长句照常折行。两个绑定都认（只用标准库 `html`）。
"""

from __future__ import annotations

import html
from typing import Any

from bll.brain import present


def plain_tooltip(text: Any) -> str:
    """服务器（或人填）的字 → 一段按字面显示的提示；空串返回空串（没有提示）。"""
    shown = present.plain(text)
    if not shown:
        return ""
    return "<p style='white-space:pre-wrap'>" + html.escape(shown, quote=False) + "</p>"
