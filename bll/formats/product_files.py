"""整理页「转出来的文件」改名（2026-11-23 用户：「在整理界面可以直接修改输出的文件，包括文件名，然后在保存的时候
可以直接把修改好的文件存进云文件夹」）。

只动本机那一份的名字（`<数据盘>/exports` 里转出来的那一份）；库里登记着的那一行这里不碰——页面把老路径记进
`to_folder.Made.was`，「存进文件夹」那一下按它认回那一行、把名字换成新的（`stores.update_export`）。
这样改名不连库、当场就成；改了名却没再存的，库里那一行照旧叫原来的名字（它存的就是那时候的那一份）。

口径
1. **后缀不许改**：人填的名字带不带后缀都行，带了原来的后缀就去掉再接回去；带的是别的后缀照字面当名字的一部分
   （「合同.pdf」改 xlsx 那一份 → 「合同.pdf.xlsx」），文件的格式不会因为改名变掉。
2. Windows 文件名里不许有的字（`format_text.RENAME_BAD_CHARS`）与控制字符：不改、说是哪几个字。末尾的空格与句点去掉
   （Windows 会悄悄吃掉它们，名字就和人填的不一样了）。
3. 已经有一份同名的：不改、不覆盖（只差大小写算同一份文件，照改）。
4. 那几句结果在 `bll/widgets/format_text.py`（铁律 12：只说结果与原因）。
"""

from __future__ import annotations

import os
from pathlib import Path

#: 文件名（带后缀）最长几个字：留出数据盘路径的余量（Windows 路径上限 260）
MAX_NAME_CHARS = 180


def clean_stem(path, new_name: str) -> str:
    """人填的名字 → 不带后缀的那一截（去掉首尾空白、原来的后缀、末尾的空格与句点）。"""
    suffix = Path(str(path)).suffix
    stem = str(new_name or "").strip()
    if suffix and stem.lower().endswith(suffix.lower()):
        stem = stem[:-len(suffix)]
    return stem.rstrip(" .").strip()


def rename(path, new_name: str) -> tuple[str, str]:
    """把 `path` 这一份改名成 `new_name`。成了交 (新路径, 结果那一句)；没成交 ("", 原因)。"""
    from bll import errtext
    from bll.widgets import format_text as ft

    old = Path(str(path))
    stem = clean_stem(old, new_name)
    if not stem:
        return "", ft.RENAME_EMPTY
    bad = [c for c in dict.fromkeys(stem) if c in ft.RENAME_BAD_CHARS or ord(c) < 32]
    if bad:
        return "", ft.rename_bad_chars(" ".join(c if ord(c) >= 32 else "控制字符" for c in bad))
    new = old.with_name(stem + old.suffix)
    if len(new.name) > MAX_NAME_CHARS:
        return "", ft.RENAME_TOO_LONG
    if new.name == old.name:
        return "", ft.RENAME_SAME
    if not old.is_file():
        return "", ft.product_gone(old.name)
    same_file = str(new).lower() == str(old).lower()       # 只差大小写：Windows 上是同一份
    if new.exists() and not same_file:
        return "", ft.RENAME_EXISTS
    try:
        os.rename(old, new)
    except OSError as exc:
        return "", ft.rename_failed(errtext.said(exc))
    return str(new), ft.renamed(new.name)
