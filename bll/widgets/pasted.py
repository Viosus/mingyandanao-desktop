# -*- coding: utf-8 -*-
"""粘贴的图片落在哪、叫什么（2026-10-26 从 `ui/widgets/paste_files.py` 挪出来，网页版服务端同一份）。

电脑版 2026-10-21（用户「给所有文件框加上可以粘贴图片的功能」）：剪贴板上只有一张图时存成
`<data_root>/cache/pasted/粘贴的图片_<北京时间>.png`，同一秒两张的后一张接 _2、_3。网页版浏览器交上来的
粘贴图片照同一个名字起（服务器上落在这个人自己的暂存目录里）。纯标准库 + `bll.clock`。
"""

from __future__ import annotations

from pathlib import Path

#: 电脑版粘贴的图片落在数据盘的哪一格（`<data_root>/cache/pasted/`）
PASTED_DIR = ("cache", "pasted")
#: 文件名的头一截
PASTED_STEM = "粘贴的图片"


def pasted_base() -> str:
    """「粘贴的图片_<北京时间>」（不带后缀）。"""
    from bll import clock

    return f"{PASTED_STEM}_{clock.stamp()}"


def free_name(folder: Path, base: str, suffix: str = ".png") -> Path:
    """`folder` 里一个还没被占的名字：`base.png`，占了就 `base_2.png`、`base_3.png`……"""
    target = Path(folder) / f"{base}{suffix}"
    n = 2
    while target.exists():
        target = Path(folder) / f"{base}_{n}{suffix}"
        n += 1
    return target
