# -*- coding: utf-8 -*-
"""底栏上传进度那一句的写法（2026-10-26 从 `ui/widgets/footer_bar.py` / `ring_progress.py` 挪出来，网页版底栏同一份）。

电脑版 2026-09-27 #13b（用户「上传的文件如果在上传中，给一个小的环形的进度条说明进度」）：底栏右半边一枚环 + 一句短字
「正在上传 料单.xls　35%」，全名与字节数在悬停里（数据）。几条口径照搬，别退回去：
- 文件名太长从中间省略，最多露 `LABEL_MAX` 个字（全名在悬停里，条上那句不许把整条底栏撑爆）；
- 动词跟这一趟走（`verb`）：取回云端文件时不许写「正在上传」；没给就是「正在上传」；
- 不知道总量（`total < 0`）时不写百分比，悬停里也不写字节数；
- 总量是 0 = 没东西可显示（调用方藏起来，不画一个满圈冒充传完了）。

**纯标准库**：网页版服务端在 Linux 上 import 它，浏览器那一侧用 `TEMPLATES` 照同样的样子填空。
"""

from __future__ import annotations

#: 底栏上文件名最多露几个字，再长从中间省略
LABEL_MAX = 18
#: 没给动词时的那一个
VERB_UPLOAD = "正在上传"
#: 不知道总量、也没给动词时
VERB_WORK = "正在处理"
#: 字节数换成 MB 的除数（悬停里那一段）
_MB = 1024.0 * 1024.0

#: 浏览器那一侧填空用的样子（`{verb}` / `{name}` / `{pct}` / `{done_mb}` / `{total_mb}`），逐字是下面几个函数拼出来的那一句
TEMPLATES = {
    "line": "{verb} {name}　{pct}%",
    "line_no_name": "{verb}　{pct}%",
    "line_unknown": "{verb} {name}",
    "line_unknown_no_name": "{verb}",
    "tip": "{verb} {name}（{done_mb} / {total_mb} MB）",
    "tip_unknown": "{verb} {name}",
    "verb_upload": VERB_UPLOAD,
    "verb_work": VERB_WORK,
    "label_max": LABEL_MAX,
}


def shorten(name: str) -> str:
    """文件名太长从中间省略（前一半 + 「…」 + 后一半，总共 `LABEL_MAX` 个字）。"""
    name = str(name or "")
    if len(name) <= LABEL_MAX:
        return name
    head = LABEL_MAX // 2
    tail = LABEL_MAX - head - 1
    return name[:head] + "…" + name[-tail:]


def mb(n) -> str:
    try:
        value = max(0, int(n))
    except (TypeError, ValueError):
        value = 0
    return f"{value / _MB:.1f}"


def percent(done, total) -> int:
    try:
        done, total = int(done), int(total)
    except (TypeError, ValueError):
        return 0
    if total <= 0:
        return 0
    return int(round(max(0, min(done, total)) / total * 100))


def ring_line(done, total, label: str = "", verb: str = "") -> str:
    """条上那一句。`total < 0` = 不知道总量（不写百分比）；`total == 0` 回空串（没东西可显示）。"""
    try:
        total = int(total)
    except (TypeError, ValueError):
        return ""
    name = shorten(label)
    if total < 0:
        word = str(verb or VERB_WORK)
        return f"{word} {name}" if name else word
    if total == 0:
        return ""
    word = str(verb or VERB_UPLOAD)
    pct = percent(done, total)
    return f"{word} {name}　{pct}%" if name else f"{word}　{pct}%"


def ring_tip(done, total, label: str = "", verb: str = "") -> str:
    """悬停里那一句（全名 + 字节数）：「正在上传 料单.xls（3.0 / 8.0 MB）」；不知道总量时没有括号那一段。"""
    head = f"{verb or VERB_UPLOAD} {label or ''}".rstrip()
    try:
        total = int(total)
    except (TypeError, ValueError):
        return head
    if total <= 0:
        return head
    return f"{head}（{mb(done)} / {mb(total)} MB）"
